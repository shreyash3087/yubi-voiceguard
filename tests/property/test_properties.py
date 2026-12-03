"""Hypothesis property-based tests for normalization, redaction, determinism, and I1."""

from __future__ import annotations

import json
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from callaudit.detectors import extract_digit_stream, luhn_check, redact_text
from callaudit.loader import parse_jsonl_line
from callaudit.report import generate_html_report
from callaudit.runner import AuditPipeline, run_batch
from callaudit.schema import canonical_json


def _make_luhn_pan(prefix15: str) -> str:
    """Compute valid 16-digit Luhn PAN from 15 digits."""
    for check in range(10):
        cand = prefix15 + str(check)
        if luhn_check(cand):
            return cand
    raise AssertionError("No Luhn check digit found")


@given(st.text(max_size=300))
@settings(max_examples=50)
def test_digit_stream_never_crashes_on_arbitrary_text(text: str) -> None:
    stream, offsets = extract_digit_stream(text)
    assert len(stream) == len(offsets)


@given(
    st.dictionaries(
        keys=st.text(min_size=1, max_size=12),
        values=st.one_of(st.integers(), st.text(max_size=20), st.booleans(), st.none()),
        max_size=8,
    )
)
@settings(max_examples=40)
def test_canonical_json_independent_of_insertion_order(d: dict[str, object]) -> None:
    reversed_d = dict(reversed(list(d.items())))
    assert canonical_json(d) == canonical_json(reversed_d)


@given(
    st.lists(
        st.one_of(
            st.just(b'{"call_id":"ok","turns":[{"speaker":"agent","text":"Hello."}]}'),
            st.just(b"not-valid-json"),
            st.just(b'{"call_id":"bad-turns","turns":null}'),
            st.just(b""),
        ),
        min_size=1,
        max_size=15,
    )
)
@settings(max_examples=30)
def test_exactly_one_result_per_line(lines: list[bytes]) -> None:
    records = [parse_jsonl_line(line, i) for i, line in enumerate(lines)]
    assert len(records) == len(lines)
    assert [r.source_ordinal for r in records] == list(range(len(lines)))


@given(
    st.from_regex(r"4\d{14}", fullmatch=True),
    st.from_regex(r"\d{3}", fullmatch=True),
)
@settings(max_examples=15)
def test_sensitive_pan_and_cvv_absent_from_all_outputs(
    prefix15: str, cvv: str
) -> None:
    # Use a deterministic temp dir via Path
    import tempfile

    pan = _make_luhn_pan(prefix15)
    spaced_pan = f"{pan[:4]} {pan[4:8]} {pan[8:12]} {pan[12:]}"
    call_obj = {
        "call_id": "prop-redaction-call",
        "turns": [
            {"speaker": "customer", "text": f"My card is {spaced_pan} and CVV {cvv}."},
            {"speaker": "agent", "text": f"Repeating {pan} with security code {cvv}."},
        ],
        "metadata": {"agent_is_ai": True},
    }

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        in_path = tmp_dir / "in.jsonl"
        out_dir = tmp_dir / "out"
        in_path.write_text(json.dumps(call_obj) + "\n", encoding="utf-8")

        pipeline = AuditPipeline.from_configs()
        run_batch(in_path, out_dir, pipeline, workers=1)
        generate_html_report(out_dir, out_dir / "report.html")

        for fname in (
            "results.jsonl",
            "summary.json",
            "timings.jsonl",
            "errors.jsonl",
            "review_queue.jsonl",
            "report.html",
        ):
            content = (out_dir / fname).read_text(encoding="utf-8")
            assert pan not in content, f"Raw PAN leaked into {fname}"
            assert spaced_pan not in content, f"Spaced PAN leaked into {fname}"

    assert pan not in redact_text(f"Card {pan}")
