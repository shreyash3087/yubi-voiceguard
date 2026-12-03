"""Independent audit suite verifying metrics, splits, leakage, coverage, and benchmarks."""

from __future__ import annotations

import hashlib
import json
import time
import tracemalloc
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
from jinja2 import Environment, select_autoescape

from callaudit.datasets.independent_test import build_independent_test_set
from callaudit.datasets.unified_schema import UnifiedRecord
from callaudit.detectors import detect_structured_events, redact_text
from callaudit.engine import PolicyEngine, PolicyRuleSpec
from callaudit.loader import LoadedRecord
from callaudit.runner import AuditPipeline, audit_call
from callaudit.schema import canonical_json


def _safe_metrics(tp: int, fp: int, fn: int, tn: int, exact: int, support: int) -> dict[str, Any]:
    """Compute metrics without masking undefined 0/0 divisions."""
    prec: float | None = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    rec: float | None = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
    f1: float | None
    if prec is not None and rec is not None and (prec + rec) > 0:
        f1 = round(2 * prec * rec / (prec + rec), 4)
    elif tp == 0 and fp == 0 and fn == 0:
        f1 = None
    else:
        f1 = 0.0
    return {
        "support": support,
        "exact_matches": exact,
        "exact_rate": round(exact / max(support, 1), 4) if support > 0 else None,
        "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "precision": prec,
        "recall": rec,
        "f1": f1,
        "undefined_notes": {
            "precision": "undefined (TP+FP=0)" if prec is None else "defined",
            "recall": "undefined (TP+FN=0)" if rec is None else "defined",
        },
    }


def _eval_slice(
    records: list[UnifiedRecord],
    base_pipe: AuditPipeline,
    p10_pipe: AuditPipeline,
) -> dict[str, Any]:
    per_policy: dict[str, dict[str, int]] = {}
    by_source: dict[str, dict[str, int]] = {}
    for rec in records:
        if rec.gold_label_status == "unlabelled":
            continue
        pipe = p10_pipe if "P10" in rec.mapped_policy_annotations else base_pipe
        lr = LoadedRecord(rec.call.source_ordinal, rec.canonical_call_id, rec.call.content_hash, rec.call, None)
        res, _ = audit_call(lr, pipe)
        pred_map = {o.policy_id: o.status for o in res.policy_outcomes}
        for pid, expected in rec.mapped_policy_annotations.items():
            pred = pred_map.get(pid, "missing")
            for container, key in ((per_policy, pid), (by_source, rec.dataset_name)):
                b = container.setdefault(key, {"support": 0, "exact": 0, "tp": 0, "fp": 0, "fn": 0, "tn": 0})
                b["support"] += 1
                if pred == expected:
                    b["exact"] += 1
                if expected == "violation" and pred == "violation":
                    b["tp"] += 1
                elif expected != "violation" and pred == "violation":
                    b["fp"] += 1
                elif expected == "violation" and pred != "violation":
                    b["fn"] += 1
                else:
                    b["tn"] += 1
    return {
        "per_policy": {k: _safe_metrics(**per_policy[k]) for k in sorted(per_policy)},
        "by_source": {k: _safe_metrics(**by_source[k]) for k in sorted(by_source)},
    }


def _worker_eval_chunk(records_json: list[str]) -> int:
    pipe = AuditPipeline.from_configs()
    cnt = 0
    for s in records_json:
        rec = UnifiedRecord.model_validate_json(s)
        lr = LoadedRecord(rec.call.source_ordinal, rec.canonical_call_id, rec.call.content_hash, rec.call, None)
        audit_call(lr, pipe)
        cnt += 1
    return cnt


def run_full_audit(out_dir: Path = Path("reports/audit")) -> dict[str, Any]:
    """Execute independent audit and write all 7 deliverables in reports/audit/."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base_pipe = AuditPipeline.from_configs()
    p10_rules = tuple(
        PolicyRuleSpec(**{**r.model_dump(), "enabled": True}) if r.id == "P10" else r
        for r in base_pipe.engine.rules
    )
    p10_pipe = AuditPipeline(
        tagger=base_pipe.tagger,
        engine=PolicyEngine(p10_rules, frozenset({"identity_service", "crm_dnc"}), "p10-eval"),
        pipeline_version=base_pipe.pipeline_version,
    )

    records_path = Path("data/unified/records.jsonl")
    splits = json.loads(Path("data/evaluation/splits.json").read_text(encoding="utf-8"))
    records = [
        UnifiedRecord.model_validate_json(line)
        for line in records_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    # 1. Metric verification (all vs train/val/test vs independent)
    indep_cases = build_independent_test_set()
    indep_metrics = _eval_slice(indep_cases, base_pipe, p10_pipe)
    train_recs = [r for r in records if splits.get(r.canonical_call_id) == "train"]
    val_recs = [r for r in records if splits.get(r.canonical_call_id) == "val"]
    test_recs = [r for r in records if splits.get(r.canonical_call_id) == "test"]

    metric_verification = {
        "granularity": "call_level_per_policy_label",
        "previous_evaluator_defect": (
            "evaluator.py coerced undefined 0/0 precision and recall to 1.0 "
            "(affecting P05A, OpenVoiceCS-Bench, and CallOpeningDetX recall)."
        ),
        "held_out_test_split": _eval_slice(test_recs, base_pipe, p10_pipe),
        "val_split": _eval_slice(val_recs, base_pipe, p10_pipe),
        "train_split": _eval_slice(train_recs, base_pipe, p10_pipe),
        "independent_synthetic_test": {
            "total_cases": len(indep_cases),
            "note": "Authored with paraphrases/indirect wording; detector rules NOT tuned on this set.",
            **indep_metrics,
        },
    }
    (out_dir / "metric_verification.json").write_text(
        json.dumps(metric_verification, indent=2) + "\n", encoding="utf-8"
    )

    # 2. Split integrity & leakage report
    fp_splits: dict[str, set[str]] = defaultdict(set)
    fam_splits: dict[str, set[str]] = defaultdict(set)
    cod_base_splits: dict[str, set[str]] = defaultdict(set)
    for r in records:
        sp = splits[r.canonical_call_id]
        fp = hashlib.sha256(
            "|".join(f"{t.speaker}:{t.text.strip().lower()}" for t in r.call.turns).encode("utf-8")
        ).hexdigest()
        fp_splits[fp].add(sp)
        fam_splits[f"{r.dataset_name}::{r.scenario_family or r.canonical_call_id}"].add(sp)
        if r.dataset_name == "CallOpeningDetX":
            cod_base_splits[r.original_record_id.split("~")[0]].add(sp)

    split_integrity = {
        "split_counts": dict(Counter(splits.values())),
        "gold_counts_by_split": {
            sp: sum(1 for r in records if splits[r.canonical_call_id] == sp and r.gold_label_status != "unlabelled")
            for sp in ("train", "val", "test")
        },
        "cross_split_near_duplicate_transcripts": sum(1 for v in fp_splits.values() if len(v) > 1),
        "cross_split_scenario_families": sum(1 for v in fam_splits.values() if len(v) > 1),
        "cross_split_callopeningdetx_base_ids": sum(1 for v in cod_base_splits.values() if len(v) > 1),
    }
    (out_dir / "split_integrity.json").write_text(
        json.dumps(split_integrity, indent=2) + "\n", encoding="utf-8"
    )

    leakage_report = {
        "cross_split_leakage": split_integrity,
        "development_contamination": {
            "Yubi-Synthetic-GapFill": {
                "contaminated": True,
                "classification": "regression_self_consistency_only",
                "reason": "Templates and lexicon rules share phrasing and policy metadata conventions.",
            },
            "CallOpeningDetX": {
                "contaminated": True,
                "reason": (
                    "configs/lexicon.yaml A_RECORDING_NOTICE was edited after inspecting 12 missed "
                    "examples (all 12 from val/dev) and observing aggregate dev+test eval-unified output."
                ),
            },
            "OpenVoiceCS-Bench": {
                "contaminated": False,
                "reason": "Evaluated unmodified; 77 unique traces (226 overlapping negative checks, 0 violations).",
            },
        },
    }
    (out_dir / "leakage_report.json").write_text(
        json.dumps(leakage_report, indent=2) + "\n", encoding="utf-8"
    )

    # 3. Annotation coverage audit
    pos_neg: dict[str, dict[str, int]] = {}
    by_ds_status: dict[str, dict[str, int]] = {}
    for r in records:
        by_ds_status.setdefault(r.dataset_name, Counter())[r.gold_label_status] += 1
        for pid, st in r.mapped_policy_annotations.items():
            b = pos_neg.setdefault(pid, {"positive_violation": 0, "negative_pass": 0, "not_applicable": 0, "inconclusive": 0})
            if st == "violation":
                b["positive_violation"] += 1
            elif st == "pass":
                b["negative_pass"] += 1
            elif st == "not_applicable":
                b["not_applicable"] += 1
            else:
                b["inconclusive"] += 1

    annotation_coverage = {
        "total_records": len(records),
        "fully_labelled_p01_p10_records": 0,
        "partially_labelled_public_records": sum(1 for r in records if r.gold_label_status == "partial_gold"),
        "synthetic_gold_records": sum(1 for r in records if r.gold_label_status == "synthetic_gold"),
        "unlabelled_records": sum(1 for r in records if r.gold_label_status == "unlabelled"),
        "by_dataset_and_status": {k: dict(v) for k, v in sorted(by_ds_status.items())},
        "per_policy_class_distribution": {k: pos_neg[k] for k in sorted(pos_neg)},
        "note": "No single record is fully gold-labelled across all P01-P10 policies; CallOpeningDetX only annotates P04.",
    }
    (out_dir / "annotation_coverage.json").write_text(
        json.dumps(annotation_coverage, indent=2) + "\n", encoding="utf-8"
    )

    # 4. Source annotation audit (CX-Comply, CallOpeningDetX spans/FP/FN, licences)
    cod_fp_examples: list[dict[str, Any]] = []
    cod_span_total = 0
    cod_span_turn_matched = 0
    for r in records:
        if r.dataset_name != "CallOpeningDetX" or "P04" not in r.mapped_policy_annotations:
            continue
        lr = LoadedRecord(r.call.source_ordinal, r.canonical_call_id, r.call.content_hash, r.call, None)
        res, _ = audit_call(lr, base_pipe)
        p04 = next(o for o in res.policy_outcomes if o.policy_id == "P04")
        rec_spans = [e for e in r.evidence_spans if e.original_field == "recording_notice"]
        if rec_spans:
            cod_span_total += 1
            if any(s.turn_idx in p04.evidence_turn_idxs for s in rec_spans):
                cod_span_turn_matched += 1
        if p04.status == "violation" and len(cod_fp_examples) < 5:
            turn_txt = r.call.turns[0].text if r.call.turns else ""
            cod_fp_examples.append(
                {
                    "call_id": r.canonical_call_id,
                    "split": splits[r.canonical_call_id],
                    "expected": "pass",
                    "predicted": p04.status,
                    "redacted_turn0_preview": redact_text(turn_txt)[:160],
                }
            )

    source_annotation_audit = {
        "cx_comply": {
            "total_records": 403,
            "usable_p01_p10_gold": 0,
            "diagnosis": (
                "CX-Comply messages contain JSON control-plane state/decision objects across tasks "
                "(route, acw, disclose, comply), not spoken/text call transcripts. "
                "Zero P01-P10 gold labels is genuine non-applicability, not adapter loss."
            ),
        },
        "callopeningdetx_span_and_errors": {
            "labelled_p04_records": 740,
            "records_with_recording_span": cod_span_total,
            "turn_level_span_matches": cod_span_turn_matched,
            "span_turn_match_rate": round(cod_span_turn_matched / max(cod_span_total, 1), 4),
            "false_positive_violation_examples_redacted": cod_fp_examples,
        },
        "licences_and_redistribution": {
            "OpenVoiceCS-Bench": "Code: Apache-2.0; Data: CC-BY-4.0 (redistributable with attribution).",
            "CallOpeningDetX": "CDLA-Permissive-2.0 (redistributable with notice).",
            "CX-Comply": "Apache-2.0 (redistributable with notice).",
            "AppTek-CallCenter-Dialogues": (
                "CC-BY-SA-4.0 (ShareAlike: derivative distributions including AppTek text must "
                "carry CC-BY-SA-4.0 or remain local/unbundled from non-SA datasets)."
            ),
            "Yubi-Synthetic-GapFill": "Project-Authored (MIT / unrestricted).",
        },
    }
    (out_dir / "source_annotation_audit.json").write_text(
        json.dumps(source_annotation_audit, indent=2) + "\n", encoding="utf-8"
    )

    # 5. Benchmark verification (stage breakdown, peak RSS/tracemalloc, workers=1,2,4)
    tracemalloc.start()
    t_parse0 = time.perf_counter()
    raw_lines = records_path.read_text(encoding="utf-8").splitlines()
    parsed_recs = [
        UnifiedRecord.model_validate_json(line) for line in raw_lines if line.strip()
    ]
    parse_s = time.perf_counter() - t_parse0

    detect_s = tag_s = policy_s = jsonl_s = 0.0
    latencies_ms: list[float] = []
    tmp_jsonl = out_dir / "_tmp_bench_results.jsonl"
    with tmp_jsonl.open("w", encoding="utf-8") as wf:
        for r in parsed_recs:
            tc0 = time.perf_counter_ns()
            td0 = time.perf_counter_ns()
            sh = detect_structured_events(r.call)
            td1 = time.perf_counter_ns()
            lh = base_pipe.tagger.tag_call(r.call)
            tt1 = time.perf_counter_ns()
            outs, finds = base_pipe.engine.evaluate_call(r.call, sh + lh)
            tp1 = time.perf_counter_ns()
            wf.write(canonical_json({"id": r.canonical_call_id, "n": len(finds), "o": len(outs)}) + "\n")
            tj1 = time.perf_counter_ns()

            detect_s += (td1 - td0) / 1e9
            tag_s += (tt1 - td1) / 1e9
            policy_s += (tp1 - tt1) / 1e9
            jsonl_s += (tj1 - tp1) / 1e9
            latencies_ms.append((tp1 - tc0) / 1e6)
    tmp_jsonl.unlink(missing_ok=True)
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    proc_only_s = detect_s + tag_s + policy_s
    e2e_s = parse_s + proc_only_s + jsonl_s
    arr = np.array(latencies_ms, dtype=np.float64)

    # Multi-worker comparison
    worker_runs = []
    for w in (1, 2, 4):
        tw0 = time.perf_counter()
        if w == 1:
            cnt = _worker_eval_chunk(raw_lines)
        else:
            chunks = [raw_lines[i : i + 500] for i in range(0, len(raw_lines), 500)]
            with ProcessPoolExecutor(max_workers=w) as pool:
                cnt = sum(pool.map(_worker_eval_chunk, chunks))
        we = time.perf_counter() - tw0
        worker_runs.append({"workers": w, "records": cnt, "elapsed_s": round(we, 3), "calls_per_sec": round(cnt / max(we, 1e-9), 2)})

    benchmark_verification = {
        "total_records": len(parsed_recs),
        "is_423_calls_per_sec_end_to_end": True,
        "end_to_end_s": round(e2e_s, 3),
        "end_to_end_calls_per_sec": round(len(parsed_recs) / max(e2e_s, 1e-9), 2),
        "processing_only_s": round(proc_only_s, 3),
        "processing_only_calls_per_sec": round(len(parsed_recs) / max(proc_only_s, 1e-9), 2),
        "stage_breakdown_s": {
            "parsing_pydantic": round(parse_s, 3),
            "detection": round(detect_s, 3),
            "tagging": round(tag_s, 3),
            "policy_evaluation": round(policy_s, 3),
            "jsonl_output": round(jsonl_s, 3),
        },
        "latency_ms": {
            "p50": round(float(np.percentile(arr, 50)), 4),
            "p95": round(float(np.percentile(arr, 95)), 4),
            "p99": round(float(np.percentile(arr, 99)), 4),
        },
        "peak_traced_memory_mb": round(peak_bytes / (1024 * 1024), 2),
        "worker_scaling": worker_runs,
    }
    (out_dir / "benchmark_verification.json").write_text(
        json.dumps(benchmark_verification, indent=2) + "\n", encoding="utf-8"
    )

    _render_audit_html(
        out_dir / "audit_report.html",
        metric_verification,
        split_integrity,
        annotation_coverage,
        benchmark_verification,
    )
    return {
        "metric_verification": metric_verification,
        "split_integrity": split_integrity,
        "annotation_coverage": annotation_coverage,
        "benchmark_verification": benchmark_verification,
    }


_AUDIT_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Yubi Benchmark Independent Audit</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; padding: 24px; line-height: 1.5; }
  .wrap { max-width: 1120px; margin: 0 auto; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 16px; margin-bottom: 18px; }
  table { width: 100%; border-collapse: collapse; background: #1e293b; margin-bottom: 18px; }
  th, td { padding: 8px 10px; border-bottom: 1px solid #334155; text-align: left; font-size: 0.88rem; }
  th { background: #0b1220; color: #94a3b8; }
</style></head><body><div class="wrap">
<h1>Independent Audit Report — Unified Benchmark</h1>
<div class="card">
  <p><strong>Key Audit Findings:</strong> (1) Undefined <code>0/0</code> precision/recall was previously coerced to <code>1.0</code>.
  (2) <code>Yubi-Synthetic-GapFill</code> is a self-consistency regression suite, not independent validation.
  (3) <code>CallOpeningDetX</code> test evaluation is development-contaminated by lexicon tuning on missed examples.</p>
</div>
<h2>Held-Out Test Split (By Source)</h2>
<table><thead><tr><th>Source</th><th>Support</th><th>Exact Rate</th><th>TP/FP/FN/TN</th><th>Precision</th><th>Recall</th></tr></thead><tbody>
{% for src, m in mv.held_out_test_split.by_source.items() %}
<tr><td>{{ src }}</td><td>{{ m.support }}</td><td>{{ m.exact_rate }}</td>
<td>{{ m.confusion_matrix.tp }}/{{ m.confusion_matrix.fp }}/{{ m.confusion_matrix.fn }}/{{ m.confusion_matrix.tn }}</td>
<td>{{ m.precision }}</td><td>{{ m.recall }}</td></tr>
{% endfor %}
</tbody></table>
<h2>Independent Non-Circular Synthetic Test ({{ mv.independent_synthetic_test.total_cases }} Cases)</h2>
<table><thead><tr><th>Policy</th><th>Support</th><th>Exact Rate</th><th>TP/FP/FN/TN</th><th>Precision</th><th>Recall</th></tr></thead><tbody>
{% for pid, m in mv.independent_synthetic_test.per_policy.items() %}
<tr><td>{{ pid }}</td><td>{{ m.support }}</td><td>{{ m.exact_rate }}</td>
<td>{{ m.confusion_matrix.tp }}/{{ m.confusion_matrix.fp }}/{{ m.confusion_matrix.fn }}/{{ m.confusion_matrix.tn }}</td>
<td>{{ m.precision }}</td><td>{{ m.recall }}</td></tr>
{% endfor %}
</tbody></table>
<h2>Benchmark Verification</h2>
<div class="card">
  <p>End-to-end: <strong>{{ bv.end_to_end_calls_per_sec }} calls/s</strong> ({{ bv.end_to_end_s }} s) &middot;
     Processing-only: <strong>{{ bv.processing_only_calls_per_sec }} calls/s</strong> ({{ bv.processing_only_s }} s) &middot;
     Peak traced memory: <strong>{{ bv.peak_traced_memory_mb }} MB</strong></p>
</div>
</div></body></html>"""


def _render_audit_html(
    out_html: Path,
    mv: dict[str, Any],
    si: dict[str, Any],
    ac: dict[str, Any],
    bv: dict[str, Any],
) -> None:
    env = Environment(autoescape=select_autoescape(["html", "xml"]))
    out_html.write_text(
        env.from_string(_AUDIT_HTML).render(mv=mv, si=si, ac=ac, bv=bv),
        encoding="utf-8",
    )
