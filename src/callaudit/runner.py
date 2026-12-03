"""Deterministic batch runner, per-record isolation, and output writers."""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

from callaudit.detectors import detect_structured_events
from callaudit.engine import PolicyEngine
from callaudit.loader import LoadedRecord, stream_jsonl
from callaudit.schema import (
    AuditResult,
    AuditStatus,
    canonical_json,
    compute_pipeline_version,
    sha256_hex,
)
from callaudit.tagger import LexiconTagger


class Judge(Protocol):
    """Optional review judge protocol; default is NullJudge (offline, no LLM)."""

    @property
    def name(self) -> str: ...


class NullJudge:
    """Default offline no-op judge."""

    @property
    def name(self) -> str:
        return "NullJudge"


@dataclass(frozen=True)
class AuditPipeline:
    """Immutable pipeline configuration and compiled components."""

    tagger: LexiconTagger
    engine: PolicyEngine
    pipeline_version: str
    judge: Judge = NullJudge()

    @classmethod
    def from_configs(
        cls,
        lexicon_path: Path = Path("configs/lexicon.yaml"),
        policies_path: Path = Path("configs/policies/default.yaml"),
        pipeline_path: Path | None = Path("configs/pipeline.yaml"),
    ) -> AuditPipeline:
        if pipeline_path is not None and pipeline_path.exists():
            cfg = yaml.safe_load(pipeline_path.read_text(encoding="utf-8")) or {}
            if lexicon_path == Path("configs/lexicon.yaml") and "lexicon_path" in cfg:
                lexicon_path = Path(cfg["lexicon_path"])
            if policies_path == Path("configs/policies/default.yaml") and "policies_path" in cfg:
                policies_path = Path(cfg["policies_path"])

        tagger = LexiconTagger.from_yaml(lexicon_path)
        engine = PolicyEngine.from_yaml(policies_path)
        version = compute_pipeline_version(engine.config_hash, tagger.config_hash)
        return cls(tagger=tagger, engine=engine, pipeline_version=version)


def audit_call(
    record: LoadedRecord,
    pipeline: AuditPipeline,
) -> tuple[AuditResult, dict[str, Any]]:
    """Audit a single LoadedRecord with full exception isolation.

    Returns (AuditResult, safe_telemetry_dict).
    """
    t0 = time.perf_counter_ns()
    if record.call is None:
        err_code = record.error_code or "INVALID_RECORD"
        result = AuditResult(
            call_id=record.call_id,
            source_ordinal=record.source_ordinal,
            content_hash=record.raw_hash,
            pipeline_version=pipeline.pipeline_version,
            status="error",
            findings=(),
            policy_outcomes=(),
            errors=(err_code,),
        )
        telemetry = {
            "call_id": record.call_id,
            "source_ordinal": record.source_ordinal,
            "status": "error",
            "total_ms": round((time.perf_counter_ns() - t0) / 1_000_000, 4),
            "turn_count": 0,
        }
        return result, telemetry

    call = record.call
    try:
        t_det0 = time.perf_counter_ns()
        structured_hits = detect_structured_events(call)
        t_det1 = time.perf_counter_ns()

        lex_hits = pipeline.tagger.tag_call(call)
        t_tag1 = time.perf_counter_ns()

        all_hits = structured_hits + lex_hits
        outcomes, findings = pipeline.engine.evaluate_call(call, all_hits)
        t_eng1 = time.perf_counter_ns()

        rule_errors = tuple(
            f"{o.policy_id}:{o.error_code}"
            for o in outcomes
            if o.status == "error" and o.error_code
        )
        status: AuditStatus = "partial" if rule_errors else "ok"

        result = AuditResult(
            call_id=call.call_id,
            source_ordinal=call.source_ordinal,
            content_hash=call.content_hash,
            pipeline_version=pipeline.pipeline_version,
            status=status,
            findings=findings,
            policy_outcomes=outcomes,
            errors=rule_errors,
        )
        telemetry = {
            "call_id": call.call_id,
            "source_ordinal": call.source_ordinal,
            "trace_id": call.observability.get("trace_id"),
            "status": status,
            "turn_count": len(call.turns),
            "detect_ms": round((t_det1 - t_det0) / 1_000_000, 4),
            "tag_ms": round((t_tag1 - t_det1) / 1_000_000, 4),
            "policy_ms": round((t_eng1 - t_tag1) / 1_000_000, 4),
            "total_ms": round((t_eng1 - t0) / 1_000_000, 4),
        }
        return result, telemetry
    except Exception:
        result = AuditResult(
            call_id=call.call_id,
            source_ordinal=call.source_ordinal,
            content_hash=call.content_hash,
            pipeline_version=pipeline.pipeline_version,
            status="error",
            findings=(),
            policy_outcomes=(),
            errors=("RECORD_PROCESSING_ERROR",),
        )
        telemetry = {
            "call_id": call.call_id,
            "source_ordinal": call.source_ordinal,
            "status": "error",
            "total_ms": round((time.perf_counter_ns() - t0) / 1_000_000, 4),
            "turn_count": len(call.turns),
        }
        return result, telemetry


# Worker-local state for ProcessPoolExecutor
_WORKER_PIPELINE: AuditPipeline | None = None


def _init_worker(lexicon_path: str, policies_path: str) -> None:
    global _WORKER_PIPELINE
    _WORKER_PIPELINE = AuditPipeline.from_configs(
        lexicon_path=Path(lexicon_path),
        policies_path=Path(policies_path),
        pipeline_path=None,
    )


def _worker_audit_chunk(chunk: list[LoadedRecord]) -> list[tuple[AuditResult, dict[str, Any]]]:
    assert _WORKER_PIPELINE is not None
    return [audit_call(rec, _WORKER_PIPELINE) for rec in chunk]


def _chunked(records: Any, size: int) -> Any:
    batch: list[LoadedRecord] = []
    for rec in records:
        batch.append(rec)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def build_summary(results: list[AuditResult], pipeline_version: str) -> dict[str, Any]:
    """Compute deterministic summary dictionary (no wall-clock timestamps)."""
    total_calls = len(results)
    error_calls = sum(1 for r in results if r.status == "error")
    partial_calls = sum(1 for r in results if r.status == "partial")
    calls_with_violations = sum(1 for r in results if r.findings)
    critical_findings = sum(
        1 for r in results for f in r.findings if f.severity == "critical"
    )
    inconclusive_outcomes = sum(
        1 for r in results for o in r.policy_outcomes if o.status == "inconclusive"
    )
    review_items = sum(
        1
        for r in results
        if any(o.needs_review or o.status == "inconclusive" for o in r.policy_outcomes)
        or r.status == "error"
    )

    policy_counts: dict[str, dict[str, int]] = {}
    for r in results:
        for o in r.policy_outcomes:
            bucket = policy_counts.setdefault(
                o.policy_id,
                {"pass": 0, "violation": 0, "inconclusive": 0, "not_applicable": 0, "error": 0},
            )
            bucket[o.status] += 1

    sorted_policy_counts = {k: policy_counts[k] for k in sorted(policy_counts)}
    summary_core = {
        "pipeline_version": pipeline_version,
        "total_calls": total_calls,
        "error_calls": error_calls,
        "partial_calls": partial_calls,
        "calls_with_violations": calls_with_violations,
        "critical_findings": critical_findings,
        "inconclusive_outcomes": inconclusive_outcomes,
        "review_queue_count": review_items,
        "policy_status_counts": sorted_policy_counts,
    }
    summary_core["results_hash"] = sha256_hex(
        "\n".join(canonical_json(r) for r in results)
    )
    return summary_core


def run_batch(
    input_path: Path,
    out_dir: Path,
    pipeline: AuditPipeline,
    *,
    lexicon_path: Path = Path("configs/lexicon.yaml"),
    policies_path: Path = Path("configs/policies/default.yaml"),
    workers: int = 1,
    chunk_size: int = 250,
) -> dict[str, Any]:
    """Stream JSONL, audit all records, and write deterministic outputs + telemetry."""
    out_dir.mkdir(parents=True, exist_ok=True)
    run_t0 = time.perf_counter()

    results: list[AuditResult] = []
    timings: list[dict[str, Any]] = []

    if workers <= 1:
        for rec in stream_jsonl(input_path):
            res, tel = audit_call(rec, pipeline)
            results.append(res)
            timings.append(tel)
    else:
        with ProcessPoolExecutor(
            max_workers=workers,
            initializer=_init_worker,
            initargs=(str(lexicon_path), str(policies_path)),
        ) as pool:
            for chunk_out in pool.map(
                _worker_audit_chunk, _chunked(stream_jsonl(input_path), chunk_size)
            ):
                for res, tel in chunk_out:
                    results.append(res)
                    timings.append(tel)
        results.sort(key=lambda r: r.source_ordinal)
        timings.sort(key=lambda t: int(t["source_ordinal"]))

    run_elapsed_s = round(time.perf_counter() - run_t0, 6)

    results_path = out_dir / "results.jsonl"
    errors_path = out_dir / "errors.jsonl"
    review_path = out_dir / "review_queue.jsonl"
    timings_path = out_dir / "timings.jsonl"
    summary_path = out_dir / "summary.json"

    with (
        results_path.open("w", encoding="utf-8", newline="\n") as rf,
        errors_path.open("w", encoding="utf-8", newline="\n") as ef,
        review_path.open("w", encoding="utf-8", newline="\n") as qf,
        timings_path.open("w", encoding="utf-8", newline="\n") as tf,
    ):
        for res, tel in zip(results, timings, strict=True):
            rf.write(canonical_json(res) + "\n")
            tf.write(json.dumps(tel, sort_keys=True) + "\n")
            if res.errors:
                ef.write(
                    canonical_json(
                        {
                            "call_id": res.call_id,
                            "source_ordinal": res.source_ordinal,
                            "status": res.status,
                            "errors": list(res.errors),
                        }
                    )
                    + "\n"
                )
            review_reasons = [
                {
                    "policy_id": o.policy_id,
                    "status": o.status,
                    "reason_code": o.reason_code,
                    "turn_idxs": list(o.evidence_turn_idxs),
                }
                for o in res.policy_outcomes
                if o.needs_review or o.status == "inconclusive" or o.status == "error"
            ]
            if review_reasons or res.status == "error":
                qf.write(
                    canonical_json(
                        {
                            "call_id": res.call_id,
                            "source_ordinal": res.source_ordinal,
                            "status": res.status,
                            "review_items": review_reasons,
                            "errors": list(res.errors),
                        }
                    )
                    + "\n"
                )

    summary = build_summary(results, pipeline.pipeline_version)
    summary_path.write_text(canonical_json(summary) + "\n", encoding="utf-8")

    # Append run-level telemetry record
    with timings_path.open("a", encoding="utf-8", newline="\n") as tf:
        tf.write(
            json.dumps(
                {
                    "record_type": "run_summary",
                    "workers": workers,
                    "pid": os.getpid(),
                    "total_calls": len(results),
                    "elapsed_s": run_elapsed_s,
                    "calls_per_sec": round(len(results) / max(run_elapsed_s, 1e-9), 2),
                },
                sort_keys=True,
            )
            + "\n"
        )

    return summary
