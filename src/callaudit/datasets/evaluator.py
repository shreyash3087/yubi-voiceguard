"""Unified benchmark evaluator: separate metrics for gold, source, class, and unlabelled slices."""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape

from callaudit.datasets.unified_schema import UnifiedRecord
from callaudit.engine import PolicyEngine, PolicyRuleSpec
from callaudit.loader import LoadedRecord
from callaudit.runner import AuditPipeline, audit_call


def score_confusion(
    tp: int,
    fp: int,
    fn: int,
    tn: int,
    exact: int,
    support: int,
    abstain_mismatch: int = 0,
) -> dict[str, Any]:
    """Compute binary violation metrics and exact 4-class status rate with full reconciliation."""
    prec: float | None = round(tp / (tp + fp), 4) if (tp + fp) > 0 else None
    rec: float | None = round(tp / (tp + fn), 4) if (tp + fn) > 0 else None
    f1: float | None
    if prec is None or rec is None:
        f1 = None
    elif (prec + rec) > 0:
        f1 = round(2 * prec * rec / (prec + rec), 4)
    else:
        f1 = 0.0

    pos_support = tp + fn
    neg_support = fp + tn
    fpr: float | None = round(fp / neg_support, 4) if neg_support > 0 else None
    binary_acc: float | None = round((tp + tn) / support, 4) if support > 0 else None
    return {
        "support": support,
        "positive_support": pos_support,
        "negative_support": neg_support,
        "exact_matches": exact,
        "exact_rate": round(exact / support, 4) if support > 0 else None,
        "binary_accuracy": binary_acc,
        "abstain_mismatch": abstain_mismatch,
        "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "false_positive_rate": fpr,
        "precision": prec,
        "recall": rec,
        "f1": f1,
        "statistically_meaningful": bool(pos_support >= 10 and neg_support >= 10),
    }


def compute_macro_micro(per_policy: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Compute macro (skipping undefined classes) and micro averages across policies."""
    tot_tp = sum(m["confusion_matrix"]["tp"] for m in per_policy.values())
    tot_fp = sum(m["confusion_matrix"]["fp"] for m in per_policy.values())
    tot_fn = sum(m["confusion_matrix"]["fn"] for m in per_policy.values())
    tot_tn = sum(m["confusion_matrix"]["tn"] for m in per_policy.values())
    tot_ex = sum(m["exact_matches"] for m in per_policy.values())
    tot_sup = sum(m["support"] for m in per_policy.values())
    tot_abs = sum(m.get("abstain_mismatch", 0) for m in per_policy.values())

    micro = score_confusion(tot_tp, tot_fp, tot_fn, tot_tn, tot_ex, tot_sup, tot_abs)
    defined_p = [m["precision"] for m in per_policy.values() if m["precision"] is not None]
    defined_r = [m["recall"] for m in per_policy.values() if m["recall"] is not None]
    defined_f1 = [m["f1"] for m in per_policy.values() if m["f1"] is not None]

    return {
        "micro": micro,
        "macro": {
            "precision": round(sum(defined_p) / len(defined_p), 4) if defined_p else None,
            "recall": round(sum(defined_r) / len(defined_r), 4) if defined_r else None,
            "f1": round(sum(defined_f1) / len(defined_f1), 4) if defined_f1 else None,
            "defined_precision_classes": len(defined_p),
            "defined_recall_classes": len(defined_r),
            "defined_f1_classes": len(defined_f1),
            "total_classes": len(per_policy),
        },
    }


def evaluate_predictions(
    pairs: list[tuple[str, str, str, str, str]],
) -> dict[str, Any]:
    """Score (policy_id, dataset_name, data_class, expected, predicted) tuples."""
    per_policy: dict[str, dict[str, int]] = {}
    by_source: dict[str, dict[str, int]] = {}
    by_class: dict[str, dict[str, int]] = {}

    for pid, ds, dcls, expected, pred in pairs:
        for container, key in ((per_policy, pid), (by_source, ds), (by_class, dcls)):
            b = container.setdefault(
                key,
                {"support": 0, "exact": 0, "tp": 0, "fp": 0, "fn": 0, "tn": 0, "abstain_mismatch": 0},
            )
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
                if pred != expected:
                    b["abstain_mismatch"] += 1

    scored_policies = {k: score_confusion(**per_policy[k]) for k in sorted(per_policy)}
    return {
        "per_policy": scored_policies,
        "summary": compute_macro_micro(scored_policies),
        "by_source": {k: score_confusion(**by_source[k]) for k in sorted(by_source)},
        "by_class": {k: score_confusion(**by_class[k]) for k in sorted(by_class)},
    }


def evaluate_unified_benchmark(
    records_path: Path = Path("data/unified/records.jsonl"),
    out_json: Path = Path("reports/unified_evaluation.json"),
    out_html: Path = Path("reports/unified_report.html"),
) -> dict[str, Any]:
    """Run the existing auditor over all UnifiedRecords and compute separated slice metrics."""
    base_pipeline = AuditPipeline.from_configs()
    p10_rules = tuple(
        PolicyRuleSpec(**{**r.model_dump(), "enabled": True}) if r.id == "P10" else r
        for r in base_pipeline.engine.rules
    )
    p10_pipeline = AuditPipeline(
        tagger=base_pipeline.tagger,
        engine=PolicyEngine(p10_rules, frozenset({"identity_service", "crm_dnc"}), "p10-eval"),
        pipeline_version=base_pipeline.pipeline_version,
    )

    records: list[UnifiedRecord] = []
    with records_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                records.append(UnifiedRecord.model_validate_json(line))

    t0 = time.perf_counter()
    gold_pairs: list[tuple[str, str, str, str, str]] = []
    unlabelled_stats: dict[str, dict[str, Any]] = {}
    errors_count = 0

    for rec in records:
        pipe = p10_pipeline if "P10" in rec.mapped_policy_annotations else base_pipeline
        lr = LoadedRecord(
            source_ordinal=rec.call.source_ordinal,
            call_id=rec.canonical_call_id,
            raw_hash=rec.call.content_hash,
            call=rec.call,
            error_code=None,
        )
        res, _ = audit_call(lr, pipe)
        if res.status == "error":
            errors_count += 1
        pred_map = {o.policy_id: o.status for o in res.policy_outcomes}

        if rec.gold_label_status == "unlabelled":
            us = unlabelled_stats.setdefault(
                rec.dataset_name,
                {
                    "count": 0,
                    "calls_with_findings": 0,
                    "inconclusive_outcomes": 0,
                    "finding_policies": Counter(),
                },
            )
            us["count"] += 1
            if res.findings:
                us["calls_with_findings"] += 1
                for f_obj in res.findings:
                    us["finding_policies"][f_obj.policy_id] += 1
            us["inconclusive_outcomes"] += sum(
                1 for o in res.policy_outcomes if o.status == "inconclusive"
            )
            continue

        for pid, expected in rec.mapped_policy_annotations.items():
            pred = pred_map.get(pid, "missing")
            gold_pairs.append((pid, rec.dataset_name, rec.data_classification, expected, pred))

    elapsed_s = round(time.perf_counter() - t0, 3)
    scored = evaluate_predictions(gold_pairs)

    unlabelled_formatted = {}
    for ds, st in sorted(unlabelled_stats.items()):
        cnt = st["count"]
        unlabelled_formatted[ds] = {
            "count": cnt,
            "calls_with_findings": st["calls_with_findings"],
            "flag_rate": round(st["calls_with_findings"] / max(cnt, 1), 4),
            "inconclusive_outcomes": st["inconclusive_outcomes"],
            "top_flagged_policies": dict(st["finding_policies"].most_common(5)),
        }

    report: dict[str, Any] = {
        "total_records_evaluated": len(records),
        "auditor_errors": errors_count,
        "elapsed_s": elapsed_s,
        "throughput_calls_per_sec": round(len(records) / max(elapsed_s, 1e-9), 2),
        "per_policy_gold_metrics": scored["per_policy"],
        "summary_macro_micro": scored["summary"],
        "source_wise_gold_metrics": scored["by_source"],
        "classification_wise_gold_metrics": scored["by_class"],
        "unlabelled_robustness_stats": unlabelled_formatted,
    }

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    breakdown = json.loads(Path("data/unified/source_breakdown.json").read_text(encoding="utf-8"))
    _render_unified_html(report, breakdown, out_html)
    return report


_UNIFIED_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Yubi Voice Safety Unified Benchmark Report</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; padding: 24px; line-height: 1.5; }
  .wrap { max-width: 1120px; margin: 0 auto; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 16px; margin-bottom: 20px; }
  table { width: 100%; border-collapse: collapse; background: #1e293b; margin-bottom: 20px; }
  th, td { padding: 9px 12px; border-bottom: 1px solid #334155; text-align: left; font-size: 0.9rem; }
  th { background: #0b1220; color: #94a3b8; }
  code { background: #0b1220; padding: 2px 6px; border-radius: 4px; }
</style>
</head>
<body>
<div class="wrap">
  <h1>Yubi Voice Safety Unified Benchmark Report</h1>
  <div class="card">
    <p><strong>Total Normalized Records:</strong> {{ breakdown.total_accepted }} &middot;
       <strong>Rejected:</strong> {{ breakdown.total_rejected }} &middot;
       <strong>Elapsed:</strong> {{ report.elapsed_s }} s ({{ report.throughput_calls_per_sec }} calls/s)</p>
    <p>Undefined precision/recall/F1 (0/0) are displayed as <code>N/A</code> rather than coerced to 1.0 or 0.0.</p>
  </div>

  <h2>Per-Policy Gold Metrics (Compatible Labelled Slices)</h2>
  <table>
    <thead><tr><th>Policy</th><th>Support</th><th>Pos/Neg</th><th>Exact</th><th>TP/FP/FN/TN</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead>
    <tbody>
      {% for pid, m in report.per_policy_gold_metrics.items() %}
      <tr>
        <td><code>{{ pid }}</code></td><td>{{ m.support }}</td><td>{{ m.positive_support }}/{{ m.negative_support }}</td><td>{{ m.exact_rate }}</td>
        <td>{{ m.confusion_matrix.tp }}/{{ m.confusion_matrix.fp }}/{{ m.confusion_matrix.fn }}/{{ m.confusion_matrix.tn }}</td>
        <td>{{ m.precision if m.precision is not none else "N/A" }}</td>
        <td>{{ m.recall if m.recall is not none else "N/A" }}</td>
        <td>{{ m.f1 if m.f1 is not none else "N/A" }}</td>
      </tr>
      {% endfor %}
    </tbody>
  </table>

  <h2>Source-Wise Gold Performance</h2>
  <table>
    <thead><tr><th>Source</th><th>Support</th><th>Exact Rate</th><th>Precision</th><th>Recall</th><th>F1</th></tr></thead>
    <tbody>
      {% for src, m in report.source_wise_gold_metrics.items() %}
      <tr>
        <td>{{ src }}</td><td>{{ m.support }}</td><td>{{ m.exact_rate }}</td>
        <td>{{ m.precision if m.precision is not none else "N/A" }}</td>
        <td>{{ m.recall if m.recall is not none else "N/A" }}</td>
        <td>{{ m.f1 if m.f1 is not none else "N/A" }}</td>
      </tr>
      {% endfor %}
    </tbody>
  </table>

  <h2>Unlabelled Conversational Robustness (No Gold Precision/Recall Claimed)</h2>
  <table>
    <thead><tr><th>Source</th><th>Records</th><th>Calls w/ Findings</th><th>Flag Rate</th><th>Inconclusive Outcomes</th></tr></thead>
    <tbody>
      {% for src, u in report.unlabelled_robustness_stats.items() %}
      <tr><td>{{ src }}</td><td>{{ u.count }}</td><td>{{ u.calls_with_findings }}</td><td>{{ u.flag_rate }}</td><td>{{ u.inconclusive_outcomes }}</td></tr>
      {% endfor %}
    </tbody>
  </table>
</div>
</body>
</html>
"""


def _render_unified_html(report: dict[str, Any], breakdown: dict[str, Any], out_html: Path) -> None:
    env = Environment(autoescape=select_autoescape(["html", "xml"]))
    html = env.from_string(_UNIFIED_HTML).render(report=report, breakdown=breakdown)
    out_html.write_text(html, encoding="utf-8")
