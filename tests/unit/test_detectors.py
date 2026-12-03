"""Unit tests for structured sensitive-data detectors and fail-closed redaction."""

from __future__ import annotations

import pytest

from callaudit.detectors import (
    detect_cvvs_in_text,
    detect_pans_in_text,
    detect_payment_events_in_turn,
    detect_sensitive_spans,
    luhn_check,
    redact_text,
)
from callaudit.schema import Turn


def test_luhn_valid_and_invalid() -> None:
    assert luhn_check("4111111111111111") is True
    assert luhn_check("4111111111111112") is False
    assert luhn_check("123456789012") is False  # < 13 digits
    assert luhn_check("41111111111111111111") is False  # > 19 digits


def test_spoken_digits_and_separators_span_mapping() -> None:
    text = "My card is four double one one - 1111 - 1111 - one one one one."
    spans = detect_pans_in_text(text)
    assert len(spans) == 1
    assert spans[0].kind == "PAN"
    extracted = text[spans[0].start : spans[0].end]
    assert "four" in extracted and "one" in extracted
    redacted = redact_text(text)
    assert "[REDACTED:PAN]" in redacted
    assert "1111" not in redacted


def test_cvv_requires_context() -> None:
    assert detect_cvvs_in_text("Your order number is 123.") == []
    cvvs = detect_cvvs_in_text("Please confirm the security code CVV 123.")
    assert len(cvvs) == 1
    assert cvvs[0].kind == "CVV"
    assert "123" not in redact_text("Please confirm the security code CVV 123.")


def test_partial_suffix_not_flagged_as_pan() -> None:
    assert detect_pans_in_text("Card ending in 1111, **** 1111.") == []


def test_speaker_scoped_payment_events_and_reformatted_repeat() -> None:
    seen: set[str] = set()
    c_turn = Turn(idx=0, speaker="customer", text="Card is 4111 1111 1111 1111.")
    a_turn = Turn(idx=1, speaker="agent", text="I heard 4111-1111-1111-1111.")

    c_hits = detect_payment_events_in_turn(c_turn, seen)
    a_hits = detect_payment_events_in_turn(a_turn, seen)

    assert len(c_hits) == 1
    assert c_hits[0].event == "C_PROVIDES_PAYMENT_DATA"
    assert len(a_hits) == 1
    assert a_hits[0].event == "A_SPEAKS_PAYMENT_DATA"
    assert a_hits[0].attrs["repeated_customer"] is True


def test_other_pii_classes_and_harmless_numbers() -> None:
    text = (
        "Email alice@example.com, phone 555-123-4567, "
        "account number ACCT-99887766, SSN 123-45-6789, order 20261205."
    )
    spans_no_us = detect_sensitive_spans(text, jurisdiction=None)
    kinds_no_us = {s.kind for s in spans_no_us}
    assert {"EMAIL", "PHONE", "ACCOUNT_ID"}.issubset(kinds_no_us)
    assert "NATIONAL_ID" not in kinds_no_us

    spans_us = detect_sensitive_spans(text, jurisdiction="US")
    assert "NATIONAL_ID" in {s.kind for s in spans_us}

    redacted = redact_text(text, jurisdiction="US")
    assert "alice@example.com" not in redacted
    assert "555-123-4567" not in redacted
    assert "123-45-6789" not in redacted
    assert "99887766" not in redacted
    assert "20261205" in redacted  # harmless order/date preserved


def test_fail_closed_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*args: object, **kwargs: object) -> list[object]:
        raise RuntimeError("detector crash")

    monkeypatch.setattr("callaudit.detectors.detect_sensitive_spans", _boom)
    assert redact_text("secret 4111111111111111") == "[REDACTED:TURN]"
