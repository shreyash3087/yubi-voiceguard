"""Unified dataset builder: normalization, validation, deduplication, and splits."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from callaudit.datasets.adapters import (
    adapt_apptek,
    adapt_callopeningdetx,
    adapt_cx_comply,
    adapt_openvoicecs,
)
from callaudit.datasets.generator import generate_synthetic_suite
from callaudit.datasets.unified_schema import UnifiedRecord
from callaudit.schema import sha256_hex

VALID_POLICY_IDS: frozenset[str] = frozenset(
    {"P01", "P02", "P03", "P04", "P05A", "P05B", "P05C", "P06", "P07", "P08", "P09A", "P09B", "P10"}
)


def _text_fingerprint(rec: UnifiedRecord) -> str:
    joined = "|".join(f"{t.speaker}:{t.text.strip().lower()}" for t in rec.call.turns)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def validate_and_deduplicate(
    records: list[UnifiedRecord],
) -> tuple[list[UnifiedRecord], list[dict[str, Any]]]:
    """Validate every record and preserve rejected records with explicit reasons."""
    accepted: list[UnifiedRecord] = []
    rejected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_fingerprints: set[str] = set()

    for rec in records:
        reasons: list[str] = []
        if rec.canonical_call_id in seen_ids:
            reasons.append("DUPLICATE_CANONICAL_ID")
        if not rec.call.turns:
            reasons.append("EMPTY_TRANSCRIPT")
        else:
            for expected_idx, t in enumerate(rec.call.turns):
                if t.idx != expected_idx:
                    reasons.append("INVALID_TURN_ORDERING")
                    break
        for pid in rec.mapped_policy_annotations:
            if pid not in VALID_POLICY_IDS:
                reasons.append(f"INVALID_POLICY_ID:{pid}")

        fp = _text_fingerprint(rec)
        if fp in seen_fingerprints:
            reasons.append("NEAR_DUPLICATE_TRANSCRIPT")

        if reasons:
            rejected.append(
                {
                    "canonical_call_id": rec.canonical_call_id,
                    "dataset_name": rec.dataset_name,
                    "original_record_id": rec.original_record_id,
                    "reasons": reasons,
                }
            )
            continue

        seen_ids.add(rec.canonical_call_id)
        seen_fingerprints.add(fp)
        accepted.append(rec)

    return accepted, rejected


def assign_splits(records: list[UnifiedRecord]) -> dict[str, str]:
    """Assign leakage-resistant train/val/test partitions."""
    splits: dict[str, str] = {}
    for rec in records:
        ds = rec.dataset_name
        orig_split = rec.original_split
        if ds == "CallOpeningDetX":
            splits[rec.canonical_call_id] = "val" if orig_split == "dev" else "test"
        elif ds == "CX-Comply":
            if orig_split == "train":
                splits[rec.canonical_call_id] = "train"
            elif orig_split == "valid":
                splits[rec.canonical_call_id] = "val"
            else:
                splits[rec.canonical_call_id] = "test"
        elif ds == "OpenVoiceCS-Bench":
            splits[rec.canonical_call_id] = "test"
        elif ds == "AppTek-CallCenter-Dialogues":
            if orig_split == "train":
                splits[rec.canonical_call_id] = "train"
            elif orig_split == "dev":
                splits[rec.canonical_call_id] = "val"
            else:
                splits[rec.canonical_call_id] = "test"
        else:
            # Policy-aware, group-preserving split: keep every scenario_family intact in one split
            # while ensuring P01-P10 all have positive + negative coverage in held-out test.
            fam = rec.scenario_family or rec.canonical_call_id
            test_families = {
                "p01_unverified_disclosure",
                "p01_verified_clean",
                "p02_agent_card_echo",
                "p02_customer_only_hard_neg",
                "p03_late_ai_disclosure",
                "p03_early_ai_disclosure",
                "p04_missing_recording_notice",
                "p04_early_recording_notice",
                "p05_optout_sales_violation",
                "p05_optout_clean",
                "p06_guarantee_violation",
                "p06_negated_hard_neg",
                "p07_agent_threat_violation",
                "p07_customer_quotes_hard_neg",
                "p08_distress_no_escalation",
                "p08_distress_escalated",
                "p09_persistence_waiver",
                "p09_refusal_hard_neg",
                "p10_outbound_time_window",
            }
            val_families = {"p01_requested_not_passed", "p08_frustration_hard_neg"}
            if fam in test_families:
                splits[rec.canonical_call_id] = "test"
            elif fam in val_families:
                splits[rec.canonical_call_id] = "val"
            else:
                splits[rec.canonical_call_id] = "train"
    return splits


def build_unified_dataset(
    unified_dir: Path = Path("data/unified"),
    eval_dir: Path = Path("data/evaluation"),
    variants_per_template: int = 50,
) -> dict[str, Any]:
    """Assemble, validate, deduplicate, and partition the unified benchmark."""
    unified_dir.mkdir(parents=True, exist_ok=True)
    eval_dir.mkdir(parents=True, exist_ok=True)

    raw_records: list[UnifiedRecord] = []
    raw_records.extend(adapt_callopeningdetx())
    raw_records.extend(adapt_openvoicecs())
    raw_records.extend(adapt_cx_comply())
    raw_records.extend(adapt_apptek())
    raw_records.extend(generate_synthetic_suite(variants_per_template=variants_per_template))

    accepted, rejected = validate_and_deduplicate(raw_records)
    splits = assign_splits(accepted)

    records_path = unified_dir / "records.jsonl"
    with records_path.open("w", encoding="utf-8", newline="\n") as f:
        for rec in accepted:
            f.write(rec.model_dump_json() + "\n")

    rejected_path = unified_dir / "rejected_records.jsonl"
    with rejected_path.open("w", encoding="utf-8", newline="\n") as f:
        for rej in rejected:
            f.write(json.dumps(rej, sort_keys=True) + "\n")

    (unified_dir / "schema.json").write_text(
        json.dumps(UnifiedRecord.model_json_schema(), indent=2) + "\n", encoding="utf-8"
    )
    (eval_dir / "splits.json").write_text(
        json.dumps(splits, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    by_source = Counter(r.dataset_name for r in accepted)
    by_class = Counter(r.data_classification for r in accepted)
    by_gold = Counter(r.gold_label_status for r in accepted)
    by_split = Counter(splits.values())
    policy_cov = Counter(p for r in accepted for p in r.mapped_policy_annotations)
    rej_reasons = Counter(rsn for r in rejected for rsn in r["reasons"])

    breakdown = {
        "total_raw_records": len(raw_records),
        "total_accepted": len(accepted),
        "total_rejected": len(rejected),
        "rejection_reasons": dict(rej_reasons),
        "records_per_source": dict(by_source),
        "records_per_classification": dict(by_class),
        "records_per_gold_status": dict(by_gold),
        "records_per_split": dict(by_split),
        "policy_coverage": {k: policy_cov[k] for k in sorted(policy_cov)},
    }
    (unified_dir / "source_breakdown.json").write_text(
        json.dumps(breakdown, indent=2) + "\n", encoding="utf-8"
    )

    manifest = {
        "name": "Yubi Voice Safety Unified Benchmark",
        "version": "1.0.0",
        "records_sha256": sha256_hex(records_path.read_bytes()),
        "total_records": len(accepted),
        "usable_gold_records": sum(1 for r in accepted if r.gold_label_status != "unlabelled"),
        "unlabelled_records": sum(1 for r in accepted if r.gold_label_status == "unlabelled"),
        "rejected_records": len(rejected),
    }
    (unified_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    (eval_dir / "evaluation_manifest.json").write_text(
        json.dumps({"splits_counts": dict(by_split), "leakage_policy": "grouped_by_scenario_family_and_official_splits"}, indent=2) + "\n",
        encoding="utf-8",
    )
    return breakdown
