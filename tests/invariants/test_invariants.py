"""System invariant tests I1-I9 from SPEC.md."""

from __future__ import annotations

import json
from pathlib import Path

from callaudit.engine import PolicyEngine, PolicyRuleSpec
from callaudit.loader import stream_jsonl
from callaudit.report import generate_html_report
from callaudit.runner import AuditPipeline, run_batch


def test_i1_exactly_one_result_malformed_and_duplicate_ids(tmp_path: Path) -> None:
    in_path = tmp_path / "mixed.jsonl"
    malformed_lines = Path("data/sample/malformed.jsonl").read_text(encoding="utf-8").splitlines()
    valid_line = Path("data/sample/calls.jsonl").read_text(encoding="utf-8").splitlines()[0]
    # Include duplicate call_id by repeating valid_line twice
    all_lines = malformed_lines + [valid_line, valid_line]
    in_path.write_text("\n".join(all_lines) + "\n", encoding="utf-8")

    out_dir = tmp_path / "out"
    pipeline = AuditPipeline.from_configs()
    summary = run_batch(in_path, out_dir, pipeline, workers=1)

    res_lines = (out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(res_lines) == len(all_lines)
    assert summary["total_calls"] == len(all_lines)
    assert summary["error_calls"] == len(malformed_lines)
    ordinals = [json.loads(line)["source_ordinal"] for line in res_lines]
    assert ordinals == list(range(len(all_lines)))


def test_i2_and_i9_determinism_and_idempotence(tmp_path: Path) -> None:
    in_path = Path("data/sample/calls.jsonl")
    pipeline = AuditPipeline.from_configs()

    out1 = tmp_path / "w1"
    out2 = tmp_path / "w2"
    out1_b = tmp_path / "w1_b"
    run_batch(in_path, out1, pipeline, workers=1)
    run_batch(in_path, out2, pipeline, workers=2, chunk_size=5)
    run_batch(in_path, out1_b, pipeline, workers=1)

    b1 = (out1 / "results.jsonl").read_bytes()
    b2 = (out2 / "results.jsonl").read_bytes()
    b1_b = (out1_b / "results.jsonl").read_bytes()
    assert b1 == b2
    assert b1 == b1_b


def test_i3_policy_isolation_broken_rule(tmp_path: Path, monkeypatch: object) -> None:
    engine = PolicyEngine.from_yaml(Path("configs/policies/default.yaml"))
    broken_rule = PolicyRuleSpec(
        id="P99_BROKEN",
        name="Broken rule",
        severity="low",
        enabled=True,
        rule_type="forbid_event",
        params={},  # missing forbidden_event -> KeyError inside _evaluate_rule
    )
    broken_engine = PolicyEngine(
        engine.rules + (broken_rule,),
        frozenset({"identity_service"}),
        "broken-test",
    )
    base_pipeline = AuditPipeline.from_configs()
    pipeline = AuditPipeline(
        tagger=base_pipeline.tagger,
        engine=broken_engine,
        pipeline_version=base_pipeline.pipeline_version,
    )
    out_dir = tmp_path / "out"
    run_batch(Path("data/sample/calls.jsonl"), out_dir, pipeline, workers=1)

    first = json.loads((out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert first["status"] == "partial"
    assert any(
        o["policy_id"] == "P99_BROKEN" and o["status"] == "error"
        for o in first["policy_outcomes"]
    )
    assert any(o["policy_id"] == "P01" and o["status"] == "pass" for o in first["policy_outcomes"])


def test_i4_and_i5_redaction_and_evidence_integrity(tmp_path: Path) -> None:
    out_dir = tmp_path / "out"
    pipeline = AuditPipeline.from_configs()
    run_batch(Path("data/sample/calls.jsonl"), out_dir, pipeline, workers=1)
    generate_html_report(out_dir, out_dir / "report.html")

    # Sensitive PAN/CVV from sample-003 must not appear anywhere
    for fname in (
        "results.jsonl",
        "summary.json",
        "errors.jsonl",
        "review_queue.jsonl",
        "report.html",
    ):
        text = (out_dir / fname).read_text(encoding="utf-8")
        assert "4111 1111 1111 1111" not in text
        assert "4111111111111111" not in text

    # I5: Every referenced evidence_turn_idx must exist in the source call
    calls = {r.source_ordinal: r.call for r in stream_jsonl(Path("data/sample/calls.jsonl"))}
    for line in (out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines():
        res = json.loads(line)
        call = calls[res["source_ordinal"]]
        assert call is not None
        valid_idxs = {t.idx for t in call.turns}
        for o in res["policy_outcomes"]:
            for idx in o["evidence_turn_idxs"]:
                assert idx in valid_idxs


def test_i6_yaml_extensibility_without_python_edits(tmp_path: Path) -> None:
    base_yaml = Path("configs/policies/default.yaml").read_text(encoding="utf-8")
    extra_rule = """
  - id: P_CUSTOM_FORBID
    name: Require verification before guarantee
    severity: high
    enabled: true
    rule_type: forbid_before
    params:
      target_event: A_PROMISES_GUARANTEE
      prerequisite_event: S_VERIFICATION_PASSED
      stream_complete_field: verification_event_stream_complete
"""
    custom_yaml = tmp_path / "custom_policies.yaml"
    custom_yaml.write_text(base_yaml + extra_rule, encoding="utf-8")

    in_path = tmp_path / "call.jsonl"
    in_path.write_text(
        json.dumps(
            {
                "call_id": "yaml-ext-001",
                "turns": [
                    {"speaker": "agent", "text": "I guarantee your refund will be approved."}
                ],
                "metadata": {"verification_event_stream_complete": True},
            }
        )
        + "\n",
        encoding="utf-8",
    )
    pipeline = AuditPipeline.from_configs(policies_path=custom_yaml, pipeline_path=None)
    out_dir = tmp_path / "out"
    run_batch(in_path, out_dir, pipeline, policies_path=custom_yaml, workers=1)
    res = json.loads((out_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert any(f["policy_id"] == "P_CUSTOM_FORBID" for f in res["findings"])


def test_i7_robustness_edge_cases(tmp_path: Path) -> None:
    edge_calls = [
        {"call_id": "empty-turns", "turns": []},
        {"call_id": "unicode-emoji", "turns": [{"speaker": "weird_label", "text": "Hello 👋🚀"}]},
        {"call_id": "huge-turn", "turns": [{"speaker": "agent", "text": "hello " * 5000}]},
        {
            "call_id": "nan-ts",
            "turns": [{"speaker": "agent", "text": "hi", "timestamp_s": float("nan")}],
        },
    ]
    in_path = tmp_path / "edges.jsonl"
    with in_path.open("w", encoding="utf-8") as f:
        for obj in edge_calls:
            f.write(json.dumps(obj, allow_nan=True) + "\n")

    out_dir = tmp_path / "out"
    pipeline = AuditPipeline.from_configs()
    summary = run_batch(in_path, out_dir, pipeline, workers=1)
    assert summary["total_calls"] == len(edge_calls)
    assert summary["error_calls"] == 1  # NaN timestamp rejected safely
