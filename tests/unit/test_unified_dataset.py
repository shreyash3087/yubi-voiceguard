"""Tests for unified dataset validation, deduplication, and leakage-resistant splits."""

from __future__ import annotations

from pathlib import Path

from callaudit.datasets.builder import assign_splits, validate_and_deduplicate
from callaudit.datasets.generator import generate_synthetic_suite
from callaudit.datasets.unified_schema import UnifiedRecord
from callaudit.schema import Call, CallMeta, Turn, compute_content_hash


def _dummy_unified(cid: str, turns: list[Turn], fam: str = "fam1") -> UnifiedRecord:
    t = tuple(turns)
    m = CallMeta()
    c = Call(
        call_id=cid,
        turns=t,
        metadata=m,
        system_events=(),
        tool_events=(),
        source_ordinal=0,
        content_hash=compute_content_hash(cid, t, m, (), ()),
    )
    return UnifiedRecord(
        canonical_call_id=cid,
        dataset_name="Yubi-Synthetic-GapFill",
        original_record_id=cid,
        source_url="local://test",
        dataset_version="1.0",
        licence="MIT",
        data_classification="generated",
        call=c,
        scenario_family=fam,
    )


def test_validation_rejects_empty_duplicate_and_bad_policy() -> None:
    good = _dummy_unified("id-1", [Turn(idx=0, speaker="agent", text="Hello world.")], "f1")
    dup_id = _dummy_unified("id-1", [Turn(idx=0, speaker="agent", text="Different text.")], "f2")
    near_dup = _dummy_unified("id-2", [Turn(idx=0, speaker="agent", text="hello world.")], "f3")
    empty = _dummy_unified("id-3", [], "f4")
    bad_pol = UnifiedRecord(
        **{
            **good.model_dump(),
            "canonical_call_id": "id-4",
            "mapped_policy_annotations": {"P99_INVALID": "pass"},
        }
    )

    accepted, rejected = validate_and_deduplicate([good, dup_id, near_dup, empty, bad_pol])
    assert [r.canonical_call_id for r in accepted] == ["id-1"]
    assert len(rejected) == 4
    reasons_all = [rsn for r in rejected for rsn in r["reasons"]]
    assert "DUPLICATE_CANONICAL_ID" in reasons_all
    assert "NEAR_DUPLICATE_TRANSCRIPT" in reasons_all
    assert "EMPTY_TRANSCRIPT" in reasons_all
    assert "INVALID_POLICY_ID:P99_INVALID" in reasons_all


def test_generated_suite_and_family_grouped_splits(tmp_path: Path) -> None:
    recs = generate_synthetic_suite(
        out_path=tmp_path / "authored.jsonl",
        manifest_path=tmp_path / "manifest.json",
        variants_per_template=5,
    )
    assert len(recs) == 22 * 5
    assert all(r.data_classification == "generated" for r in recs)
    assert all(r.gold_label_status == "synthetic_gold" for r in recs)

    splits = assign_splits(recs)
    assert len(splits) == len(recs)
    # Every scenario_family must map to exactly one split (no family leakage across train/val/test)
    fam_to_splits: dict[str, set[str]] = {}
    for r in recs:
        assert r.scenario_family is not None
        fam_to_splits.setdefault(r.scenario_family, set()).add(splits[r.canonical_call_id])
    assert all(len(s) == 1 for s in fam_to_splits.values())
