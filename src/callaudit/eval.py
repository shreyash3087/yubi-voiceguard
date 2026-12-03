"""Gold-label evaluation module (omitted policies remain unlabelled)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def evaluate_results(results_path: Path, gold_path: Path) -> dict[str, Any]:
    """Compare AuditResults against gold.jsonl for explicitly labelled pairs."""
    results_by_id: dict[str, dict[str, Any]] = {}
    with results_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                results_by_id.setdefault(obj["call_id"], obj)

    gold_records: list[dict[str, Any]] = []
    with gold_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                gold_records.append(json.loads(line))

    slice_name = gold_records[0].get("slice", "unknown") if gold_records else "empty"
    per_policy_counts: dict[str, dict[str, int]] = {}
    exact_matches = 0
    total_labelled = 0
    mismatches: list[dict[str, str]] = []

    for g in gold_records:
        cid = g["call_id"]
        res = results_by_id.get(cid)
        if res is None:
            continue
        pred_map = {o["policy_id"]: o["status"] for o in res.get("policy_outcomes", [])}

        for pid, expected_status in g.get("policy_labels", {}).items():
            total_labelled += 1
            pred_status = pred_map.get(pid, "missing")
            bucket = per_policy_counts.setdefault(
                pid, {"support": 0, "exact": 0, "tp": 0, "fp": 0, "fn": 0}
            )
            bucket["support"] += 1
            if pred_status == expected_status:
                exact_matches += 1
                bucket["exact"] += 1
            else:
                mismatches.append(
                    {
                        "call_id": cid,
                        "policy_id": pid,
                        "expected": str(expected_status),
                        "predicted": str(pred_status),
                    }
                )

            # Violation-class binary metrics
            if expected_status == "violation" and pred_status == "violation":
                bucket["tp"] += 1
            elif expected_status != "violation" and pred_status == "violation":
                bucket["fp"] += 1
            elif expected_status == "violation" and pred_status != "violation":
                bucket["fn"] += 1

    per_policy: dict[str, dict[str, Any]] = {}
    for pid in sorted(per_policy_counts):
        b = per_policy_counts[pid]
        tp, fp, fn = b["tp"], b["fp"], b["fn"]
        prec = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 1.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
        per_policy[pid] = {
            "support": b["support"],
            "exact": b["exact"],
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
        }

    return {
        "slice_name": slice_name,
        "total_labelled": total_labelled,
        "exact_matches": exact_matches,
        "exact_match_rate": round(exact_matches / max(total_labelled, 1), 4),
        "per_policy": per_policy,
        "mismatches": mismatches,
    }
