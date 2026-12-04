"""Generate final corrected evaluation reports in reports/final_evaluation/."""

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

from callaudit.datasets.evaluator import evaluate_predictions
from callaudit.datasets.independent_test import build_independent_test_set
from callaudit.datasets.unified_schema import UnifiedRecord
from callaudit.detectors import detect_structured_events, redact_text
from callaudit.engine import PolicyEngine, PolicyRuleSpec
from callaudit.loader import LoadedRecord
from callaudit.runner import AuditPipeline, audit_call
from callaudit.schema import canonical_json, sha256_hex


def _worker_audit_batch(raw_lines: list[str]) -> list[tuple[int, str]]:
    pipe = AuditPipeline.from_configs()
    out: list[tuple[int, str]] = []
    for line in raw_lines:
        rec = UnifiedRecord.model_validate_json(line)
        lr = LoadedRecord(rec.call.source_ordinal, rec.canonical_call_id, rec.call.content_hash, rec.call, None)
        res, _ = audit_call(lr, pipe)
        out.append((rec.call.source_ordinal, canonical_json(res)))
    return out


def run_final_evaluation(out_dir: Path = Path("reports/final_evaluation")) -> dict[str, Any]:
    """Run separated evaluations (Public, Independent, Synthetic Regression, Unlabelled, Perf)."""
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
    indep_cases = build_independent_test_set()

    # A. Public labelled (test split) + C. Synthetic regression (test split) + D. Unlabelled
    pub_pairs: list[tuple[str, str, str, str, str]] = []
    syn_reg_pairs: list[tuple[str, str, str, str, str]] = []
    unlabelled_stats: dict[str, dict[str, Any]] = {}
    cod_fp_cats: Counter[str] = Counter()
    cod_fp_samples: list[dict[str, Any]] = []

    for rec in records:
        sp = splits.get(rec.canonical_call_id, "unknown")
        pipe = p10_pipe if "P10" in rec.mapped_policy_annotations else base_pipe
        lr = LoadedRecord(rec.call.source_ordinal, rec.canonical_call_id, rec.call.content_hash, rec.call, None)
        res, _ = audit_call(lr, pipe)
        pred_map = {o.policy_id: o.status for o in res.policy_outcomes}

        if rec.gold_label_status == "unlabelled":
            us = unlabelled_stats.setdefault(
                rec.dataset_name,
                {
                    "count": 0,
                    "policy_evaluations": 0,
                    "calls_with_findings": 0,
                    "inconclusive_outcomes": 0,
                    "finding_policies": Counter(),
                },
            )
            us["count"] += 1
            us["policy_evaluations"] += len(res.policy_outcomes)
            if res.findings:
                us["calls_with_findings"] += 1
                for f_obj in res.findings:
                    us["finding_policies"][f_obj.policy_id] += 1
            us["inconclusive_outcomes"] += sum(1 for o in res.policy_outcomes if o.status == "inconclusive")
            continue

        if sp != "test":
            continue

        for pid, expected in rec.mapped_policy_annotations.items():
            pred = pred_map.get(pid, "missing")
            tup = (pid, rec.dataset_name, rec.data_classification, expected, pred)
            if rec.dataset_name == "Yubi-Synthetic-GapFill":
                syn_reg_pairs.append(tup)
            else:
                pub_pairs.append(tup)

        if rec.dataset_name == "CallOpeningDetX" and pred_map.get("P04") == "violation":
            evs = [e for e in rec.evidence_spans if e.original_field == "recording_notice"]
            ev_t = evs[0].turn_idx if evs else 0
            txt = rec.call.turns[ev_t].text if 0 <= ev_t < len(rec.call.turns) else ""
            cat = "late_after_first_2_agent_turns" if ev_t > 2 else "unmatched_or_customer_turn"
            cod_fp_cats[cat] += 1
            if len(cod_fp_samples) < 10:
                cod_fp_samples.append({"call_id": rec.canonical_call_id, "category": cat, "turn": ev_t, "redacted_text": redact_text(txt)[:140]})

    # B. Independent authored evaluation (220 cases)
    indep_pairs: list[tuple[str, str, str, str, str]] = []
    for rec in indep_cases:
        pipe = p10_pipe if "P10" in rec.mapped_policy_annotations else base_pipe
        lr = LoadedRecord(0, rec.canonical_call_id, rec.call.content_hash, rec.call, None)
        res, _ = audit_call(lr, pipe)
        pred_map = {o.policy_id: o.status for o in res.policy_outcomes}
        for pid, expected in rec.mapped_policy_annotations.items():
            indep_pairs.append((pid, rec.dataset_name, rec.data_classification, expected, pred_map.get(pid, "missing")))

    pub_eval = evaluate_predictions(pub_pairs)
    indep_eval = evaluate_predictions(indep_pairs)
    syn_eval = evaluate_predictions(syn_reg_pairs)

    unlabelled_fmt = {
        ds: {
            "records_count": st["count"],
            "total_policy_evaluations": st["policy_evaluations"],
            "records_with_findings": st["calls_with_findings"],
            "record_flag_rate": round(st["calls_with_findings"] / max(st["count"], 1), 4),
            "inconclusive_policy_outcomes": st["inconclusive_outcomes"],
            "inconclusive_outcome_rate": round(st["inconclusive_outcomes"] / max(st["policy_evaluations"], 1), 4),
            "top_flagged_policies": dict(st["finding_policies"].most_common(5)),
        }
        for ds, st in sorted(unlabelled_stats.items())
    }

    # Split integrity
    fam_splits: dict[str, set[str]] = defaultdict(set)
    fp_splits: dict[str, set[str]] = defaultdict(set)
    for r in records:
        sp = splits[r.canonical_call_id]
        fam_splits[f"{r.dataset_name}::{r.scenario_family or r.canonical_call_id}"].add(sp)
        fp = hashlib.sha256("|".join(f"{t.speaker}:{t.text.strip().lower()}" for t in r.call.turns).encode("utf-8")).hexdigest()
        fp_splits[fp].add(sp)

    split_integrity = {
        "split_counts": dict(Counter(splits.values())),
        "cross_split_scenario_families": sum(1 for v in fam_splits.values() if len(v) > 1),
        "cross_split_near_duplicates": sum(1 for v in fp_splits.values() if len(v) > 1),
    }

    # Performance verification (workers 1, 2, 4 + determinism hash + memory)
    raw_lines = [line for line in records_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    tracemalloc.start()
    t_p0 = time.perf_counter()
    parsed = [UnifiedRecord.model_validate_json(line) for line in raw_lines]
    parse_s = time.perf_counter() - t_p0
    t_proc0 = time.perf_counter()
    lat_ms: list[float] = []
    for r in parsed:
        tc0 = time.perf_counter_ns()
        sh = detect_structured_events(r.call)
        lh = base_pipe.tagger.tag_call(r.call)
        base_pipe.engine.evaluate_call(r.call, sh + lh)
        lat_ms.append((time.perf_counter_ns() - tc0) / 1e6)
    proc_s = time.perf_counter() - t_proc0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    arr = np.array(lat_ms, dtype=np.float64)

    worker_runs: list[dict[str, Any]] = []
    baseline_hash = ""
    for w in (1, 2, 4):
        tw0 = time.perf_counter()
        if w == 1:
            out_pairs = _worker_audit_batch(raw_lines)
            out_pairs.sort(key=lambda x: (x[0], x[1]))
        else:
            chunks = [raw_lines[i : i + 500] for i in range(0, len(raw_lines), 500)]
            out_pairs = []
            with ProcessPoolExecutor(max_workers=w) as pool:
                for chunk_res in pool.map(_worker_audit_batch, chunks):
                    out_pairs.extend(chunk_res)
            out_pairs.sort(key=lambda x: (x[0], x[1]))
        el = time.perf_counter() - tw0
        h = sha256_hex("\n".join(x[1] for x in out_pairs))
        if w == 1:
            baseline_hash = h
        worker_runs.append(
            {
                "workers": w,
                "output_records": len(out_pairs),
                "complete": len(out_pairs) == len(raw_lines),
                "deterministic_match_w1": h == baseline_hash,
                "end_to_end_s": round(el, 3),
                "calls_per_sec": round(len(out_pairs) / max(el, 1e-9), 2),
            }
        )

    bench_res = {
        "total_records": len(raw_lines),
        "traced_parse_s": round(parse_s, 3),
        "traced_processing_only_s": round(proc_s, 3),
        "peak_traced_memory_mb": round(peak_bytes / (1024 * 1024), 2),
        "traced_latency_ms": {
            "p50": round(float(np.percentile(arr, 50)), 4),
            "p95": round(float(np.percentile(arr, 95)), 4),
            "p99": round(float(np.percentile(arr, 99)), 4),
        },
        "worker_runs": worker_runs,
    }

    # Write all 8 deliverables
    ds_summary = {
        "unified_records": len(records),
        "independent_test_cases": len(indep_cases),
        "sources": dict(Counter(r.dataset_name for r in records)),
        "gold_status": dict(Counter(r.gold_label_status for r in records)),
    }
    (out_dir / "dataset_summary.json").write_text(json.dumps(ds_summary, indent=2) + "\n", encoding="utf-8")
    (out_dir / "per_policy_metrics.json").write_text(
        json.dumps(
            {
                "A_public_labelled_test": pub_eval["per_policy"],
                "B_independent_authored": indep_eval["per_policy"],
                "C_synthetic_regression_test": syn_eval["per_policy"],
            },
            indent=2,
            allow_nan=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (out_dir / "confusion_matrices.json").write_text(
        json.dumps(
            {
                "A_public_labelled_test": {k: v["confusion_matrix"] for k, v in pub_eval["per_policy"].items()},
                "B_independent_authored": {k: v["confusion_matrix"] for k, v in indep_eval["per_policy"].items()},
                "C_synthetic_regression_test": {k: v["confusion_matrix"] for k, v in syn_eval["per_policy"].items()},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (out_dir / "false_positive_analysis.json").write_text(
        json.dumps(
            {
                "callopeningdetx_test_fp_categories": dict(cod_fp_cats),
                "redacted_examples": cod_fp_samples,
                "unlabelled_robustness": unlabelled_fmt,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (out_dir / "split_integrity.json").write_text(json.dumps(split_integrity, indent=2) + "\n", encoding="utf-8")
    (out_dir / "independent_test_results.json").write_text(
        json.dumps({"authoring_status": "developer_authored", "total_cases": len(indep_cases), **indep_eval}, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (out_dir / "benchmark_results.json").write_text(json.dumps(bench_res, indent=2) + "\n", encoding="utf-8")

    _render_final_html(out_dir.parent / "final_report.html", ds_summary, pub_eval, indep_eval, syn_eval, unlabelled_fmt, bench_res)
    return {"public": pub_eval, "independent": indep_eval, "synthetic_regression": syn_eval, "benchmark": bench_res}


_FINAL_HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Yubi VoiceGuard — Final Evaluation Report</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; padding: 24px; line-height: 1.5; }
  .wrap { max-width: 1180px; margin: 0 auto; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 16px; margin-bottom: 18px; }
  table { width: 100%; border-collapse: collapse; background: #1e293b; margin-bottom: 18px; }
  th, td { padding: 8px 10px; border-bottom: 1px solid #334155; text-align: left; font-size: 0.86rem; }
  th { background: #0b1220; color: #94a3b8; }
  code { background: #0b1220; padding: 2px 6px; border-radius: 4px; }
</style></head><body><div class="wrap">
<h1>Yubi VoiceGuard — Final Separated Evaluation Report</h1>
<div class="card">
  <p><strong>Summary:</strong> <code>callaudit</code> audits voice-agent transcripts against YAML safety policies (P01–P10). Run <code>make run</code> for the 15-call smoke check (<code>build/sample_run/report.html</code>). This report summarizes the <strong>7,261</strong> unified records (<strong>5,035</strong> complete multi-turn calls + <strong>2,226</strong> utterance/trace/control records) and the <strong>220-case</strong> frozen developer-authored challenge set.</p>
  <p><strong>Reconciliation Note:</strong> <code>Binary Acc = (TP + TN) / Support</code> (violation vs. non-violation). <code>Exact Status</code> requires exact 4-class equality (<code>pass</code>, <code>violation</code>, <code>inconclusive</code>, <code>not_applicable</code>); <code>Abstain Mismatch</code> counts non-violation cases where the auditor returned <code>inconclusive</code>/<code>not_applicable</code> instead of <code>pass</code>, so <code>Exact Matches + Abstain Mismatch = TP + TN</code>. Undefined <code>0/0</code> metrics appear as <code>N/A</code>.</p>
</div>
<h2>A. Public Labelled Evaluation (Held-Out Test Split — Negative-Only)</h2>
<p style="color:#94a3b8">Both public test subsets contain zero positive violations (<code>positive_support = 0</code>) and therefore do not validate positive violation detection.</p>
<table><thead><tr><th>Source</th><th>Support</th><th>Pos/Neg</th><th>Exact Status</th><th>TP/FP/FN/TN</th><th>FPR</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead><tbody>
{% for s, m in pub.by_source.items() %}
<tr><td>{{ s }}</td><td>{{ m.support }}</td><td>{{ m.positive_support }}/{{ m.negative_support }}</td><td>{{ m.exact_rate }}</td>
<td>{{ m.confusion_matrix.tp }}/{{ m.confusion_matrix.fp }}/{{ m.confusion_matrix.fn }}/{{ m.confusion_matrix.tn }}</td>
<td>{{ m.false_positive_rate if m.false_positive_rate is not none else "N/A" }}</td>
<td>{{ m.precision if m.precision is not none else "N/A" }}</td><td>{{ m.recall if m.recall is not none else "N/A" }}</td><td>{{ m.f1 if m.f1 is not none else "N/A" }}</td></tr>
{% endfor %}</tbody></table>

<h2>B. Developer-Authored Challenge Evaluation (220 Frozen Cases, 264 Checks — Not Externally Human-Reviewed)</h2>
<p style="color:#94a3b8">Micro Summary: Support=<strong>{{ indep.summary.micro.support }}</strong>, Binary Acc=<strong>{{ indep.summary.micro.binary_accuracy }}</strong>, Exact Status=<strong>{{ indep.summary.micro.exact_rate }}</strong>, Precision=<strong>{{ indep.summary.micro.precision }}</strong>, Recall=<strong>{{ indep.summary.micro.recall }}</strong>, F1=<strong>{{ indep.summary.micro.f1 }}</strong>.</p>
<table><thead><tr><th>Policy</th><th>Support</th><th>Pos/Neg</th><th>Binary Acc</th><th>Exact Status</th><th>Abstain Mismatch</th><th>TP/FP/FN/TN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead><tbody>
{% for p, m in indep.per_policy.items() %}
<tr><td>{{ p }}</td><td>{{ m.support }}</td><td>{{ m.positive_support }}/{{ m.negative_support }}</td><td>{{ m.binary_accuracy }}</td><td>{{ m.exact_rate }}</td><td>{{ m.abstain_mismatch }}</td>
<td>{{ m.confusion_matrix.tp }}/{{ m.confusion_matrix.fp }}/{{ m.confusion_matrix.fn }}/{{ m.confusion_matrix.tn }}</td>
<td>{{ m.precision if m.precision is not none else "N/A" }}</td><td>{{ m.recall if m.recall is not none else "N/A" }}</td><td>{{ m.f1 if m.f1 is not none else "N/A" }}</td></tr>
{% endfor %}</tbody></table>

<h2>C. Synthetic Regression Suite (Yubi-Synthetic-GapFill Test Split — Self-Consistency Only)</h2>
<table><thead><tr><th>Policy</th><th>Support</th><th>Pos/Neg</th><th>Binary Acc</th><th>Exact Status</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead><tbody>
{% for p, m in syn.per_policy.items() %}
<tr><td>{{ p }}</td><td>{{ m.support }}</td><td>{{ m.positive_support }}/{{ m.negative_support }}</td><td>{{ m.binary_accuracy }}</td><td>{{ m.exact_rate }}</td>
<td>{{ m.precision if m.precision is not none else "N/A" }}</td><td>{{ m.recall if m.recall is not none else "N/A" }}</td><td>{{ m.f1 if m.f1 is not none else "N/A" }}</td></tr>
{% endfor %}</tbody></table>

<h2>D. Unlabelled Robustness Checks (No Gold Labels — No Accuracy/P/R/F1 Claimed)</h2>
<table><thead><tr><th>Source</th><th>Records</th><th>Records w/ Findings</th><th>Record Flag Rate</th><th>Total Policy Evals (N×13)</th><th>Inconclusive Policy Outcomes</th><th>Inconclusive Outcome Rate</th></tr></thead><tbody>
{% for s, u in unlab.items() %}
<tr><td>{{ s }}</td><td>{{ u.records_count }}</td><td>{{ u.records_with_findings }}</td><td>{{ u.record_flag_rate }}</td><td>{{ u.total_policy_evaluations }}</td><td>{{ u.inconclusive_policy_outcomes }}</td><td>{{ u.inconclusive_outcome_rate }}</td></tr>
{% endfor %}</tbody></table>

<h2>E. Operational Performance (7,261 Normalized Records — Separate from Compliance)</h2>
<p style="color:#94a3b8">Traced memory (1 worker): <strong>{{ bench.peak_traced_memory_mb }} MB</strong> &middot; Traced latency: p50=<strong>{{ bench.traced_latency_ms.p50 }} ms</strong>, p95=<strong>{{ bench.traced_latency_ms.p95 }} ms</strong>, p99=<strong>{{ bench.traced_latency_ms.p99 }} ms</strong>.</p>
<table><thead><tr><th>Workers</th><th>Records Processed</th><th>Complete</th><th>Deterministic Match</th><th>End-to-End (s)</th><th>Records/s</th></tr></thead><tbody>
{% for w in bench.worker_runs %}
<tr><td>{{ w.workers }}</td><td>{{ w.output_records }}</td><td>{{ w.complete }}</td><td>{{ w.deterministic_match_w1 }}</td><td>{{ w.end_to_end_s }}</td><td>{{ w.calls_per_sec }}</td></tr>
{% endfor %}</tbody></table>
</div></body></html>"""


def _render_final_html(
    out_html: Path,
    ds: dict[str, Any],
    pub: dict[str, Any],
    indep: dict[str, Any],
    syn: dict[str, Any],
    unlab: dict[str, Any],
    bench: dict[str, Any],
) -> None:
    env = Environment(autoescape=select_autoescape(["html", "xml"]))
    out_html.write_text(
        env.from_string(_FINAL_HTML).render(ds=ds, pub=pub, indep=indep, syn=syn, unlab=unlab, bench=bench),
        encoding="utf-8",
    )
