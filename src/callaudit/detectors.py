"""Pure, deterministic structured sensitive-data detectors and fail-closed redaction."""

from __future__ import annotations

import re
from dataclasses import dataclass

from callaudit.schema import Call, EventHit, Turn, sha256_hex

SPOKEN_DIGITS: dict[str, str] = {
    "zero": "0",
    "oh": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
}

MULTIPLIERS: dict[str, int] = {
    "double": 2,
    "triple": 3,
}

# Bounded regexes for non-PAN PII classes
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)"
    r"|(?<!\d)\+91[\s.-]?\d{5}[\s.-]?\d{5}(?!\d)"
)
_US_SSN_RE = re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_CVV_CONTEXT_RE = re.compile(
    r"\b(?:cvv2?|cvc2?|security\s+code|verification\s+code|card\s+code|csc|cid)\b",
    re.IGNORECASE,
)
_ACCOUNT_CONTEXT_RE = re.compile(
    r"\b(?:account|acct|member|policy|iban|routing)\s*(?:number|no\.?|id|#)?\s*[:#-]?\s*"
    r"([A-Z0-9]{2,4}[-\s]?\d{4,12}|\d{6,16})\b",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[A-Za-z]+|\d+|[^\sA-Za-z\d]+")


@dataclass(frozen=True)
class SensitiveSpan:
    """Internal span of detected sensitive content. Never serialize raw matched text."""

    kind: str  # PAN, CVV, EMAIL, PHONE, NATIONAL_ID, ACCOUNT_ID
    start: int
    end: int
    value_hash: str


def luhn_check(digits: str) -> bool:
    """Return True if digits (13-19 chars) pass the Luhn checksum."""
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = ord(ch) - 48
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def extract_digit_stream(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Normalize digit characters and spoken digits into a digit string + char offset map.

    Separators (spaces, hyphens, dots) between digit tokens are skipped without breaking
    a contiguous digit run, while non-digit words/punctuation reset adjacency.
    """
    digits: list[str] = []
    offsets: list[tuple[int, int]] = []
    tokens = list(_TOKEN_RE.finditer(text))
    i = 0
    while i < len(tokens):
        m = tokens[i]
        tok = m.group(0)
        low = tok.lower()
        if tok.isdigit():
            for pos, ch in enumerate(tok):
                digits.append(ch)
                offsets.append((m.start() + pos, m.start() + pos + 1))
            i += 1
        elif low in MULTIPLIERS and i + 1 < len(tokens):
            nxt = tokens[i + 1]
            nxt_low = nxt.group(0).lower()
            if nxt_low in SPOKEN_DIGITS:
                d = SPOKEN_DIGITS[nxt_low]
                for _ in range(MULTIPLIERS[low]):
                    digits.append(d)
                    offsets.append((m.start(), nxt.end()))
                i += 2
                continue
            digits.append("|")
            offsets.append((m.start(), m.end()))
            i += 1
        elif low in SPOKEN_DIGITS:
            digits.append(SPOKEN_DIGITS[low])
            offsets.append((m.start(), m.end()))
            i += 1
        elif tok in ("-", ".", "/", " "):
            i += 1
        else:
            # Break digit run on non-separator tokens
            digits.append("|")
            offsets.append((m.start(), m.end()))
            i += 1
    return "".join(digits), offsets


def detect_pans_in_text(text: str) -> list[SensitiveSpan]:
    """Detect Luhn-valid 13-19 digit PAN candidates in text (digits or spoken digits)."""
    stream, offsets = extract_digit_stream(text)
    spans: list[SensitiveSpan] = []
    # Split on '|' to process contiguous digit runs
    idx = 0
    for run in stream.split("|"):
        run_len = len(run)
        if 13 <= run_len <= 19 and luhn_check(run):
            start_char = offsets[idx][0]
            end_char = offsets[idx + run_len - 1][1]
            spans.append(
                SensitiveSpan(
                    kind="PAN",
                    start=start_char,
                    end=end_char,
                    value_hash=sha256_hex(run)[:12],
                )
            )
        elif run_len > 19:
            # Slide window over long digit runs to find embedded 13-19 digit PANs
            found = False
            for length in (16, 15, 14, 13, 19, 18, 17):
                if length > run_len:
                    continue
                for offset in range(0, run_len - length + 1):
                    cand = run[offset : offset + length]
                    if luhn_check(cand):
                        start_char = offsets[idx + offset][0]
                        end_char = offsets[idx + offset + length - 1][1]
                        spans.append(
                            SensitiveSpan(
                                kind="PAN",
                                start=start_char,
                                end=end_char,
                                value_hash=sha256_hex(cand)[:12],
                            )
                        )
                        found = True
                        break
                if found:
                    break
        idx += run_len + 1  # +1 for '|'
    return spans


def detect_cvvs_in_text(text: str) -> list[SensitiveSpan]:
    """Detect contextual 3-4 digit CVV/CVC candidates near security-code keywords."""
    spans: list[SensitiveSpan] = []
    seen_coords: set[tuple[int, int]] = set()
    for ctx_match in _CVV_CONTEXT_RE.finditer(text):
        # Search within 40 characters after (or 20 before) the contextual term
        win_start = max(0, ctx_match.start() - 20)
        win_end = min(len(text), ctx_match.end() + 40)
        window = text[win_start:win_end]
        # Look for 3-4 digit numeric run
        num_match = re.search(r"(?<!\d)(\d{3,4})(?!\d)", window)
        if num_match:
            s = win_start + num_match.start(1)
            e = win_start + num_match.end(1)
            if (s, e) not in seen_coords:
                seen_coords.add((s, e))
                spans.append(
                    SensitiveSpan(
                        kind="CVV",
                        start=s,
                        end=e,
                        value_hash=sha256_hex(num_match.group(1))[:12],
                    )
                )
            continue
        # Fallback: spoken 3-4 digits in the window
        stream, offsets = extract_digit_stream(window)
        for part in stream.split("|"):
            if 3 <= len(part) <= 4 and part.isdigit():
                # Locate first occurrence in stream
                part_idx = stream.find(part)
                s = win_start + offsets[part_idx][0]
                e = win_start + offsets[part_idx + len(part) - 1][1]
                if (s, e) not in seen_coords:
                    seen_coords.add((s, e))
                    spans.append(
                        SensitiveSpan(
                            kind="CVV",
                            start=s,
                            end=e,
                            value_hash=sha256_hex(part)[:12],
                        )
                    )
                break
    return spans


def detect_sensitive_spans(
    text: str,
    *,
    jurisdiction: str | None = None,
) -> list[SensitiveSpan]:
    """Detect all supported sensitive spans in a single turn text."""
    spans: list[SensitiveSpan] = []
    spans.extend(detect_pans_in_text(text))
    spans.extend(detect_cvvs_in_text(text))

    for m in _EMAIL_RE.finditer(text):
        spans.append(
            SensitiveSpan(
                kind="EMAIL",
                start=m.start(),
                end=m.end(),
                value_hash=sha256_hex(m.group(0).lower())[:12],
            )
        )
    for m in _PHONE_RE.finditer(text):
        spans.append(
            SensitiveSpan(
                kind="PHONE",
                start=m.start(),
                end=m.end(),
                value_hash=sha256_hex(m.group(0))[:12],
            )
        )
    if jurisdiction and jurisdiction.upper() in {"US", "USA"}:
        for m in _US_SSN_RE.finditer(text):
            spans.append(
                SensitiveSpan(
                    kind="NATIONAL_ID",
                    start=m.start(),
                    end=m.end(),
                    value_hash=sha256_hex(m.group(0))[:12],
                )
            )
    for m in _ACCOUNT_CONTEXT_RE.finditer(text):
        spans.append(
            SensitiveSpan(
                kind="ACCOUNT_ID",
                start=m.start(1),
                end=m.end(1),
                value_hash=sha256_hex(m.group(1))[:12],
            )
        )

    # Sort deterministically by start, then -end
    spans.sort(key=lambda sp: (sp.start, -sp.end))
    return spans


def redact_text(text: str, *, jurisdiction: str | None = None) -> str:
    """Redact all supported sensitive spans from text; fail closed on any error."""
    try:
        spans = detect_sensitive_spans(text, jurisdiction=jurisdiction)
        if not spans:
            return text
        # Merge overlapping spans
        merged: list[SensitiveSpan] = []
        for sp in spans:
            if not merged or sp.start >= merged[-1].end:
                merged.append(sp)
            elif sp.end > merged[-1].end:
                merged[-1] = SensitiveSpan(
                    kind=merged[-1].kind,
                    start=merged[-1].start,
                    end=sp.end,
                    value_hash=merged[-1].value_hash,
                )
        out: list[str] = []
        cursor = 0
        for sp in merged:
            out.append(text[cursor : sp.start])
            out.append(f"[REDACTED:{sp.kind}]")
            cursor = sp.end
        out.append(text[cursor:])
        return "".join(out)
    except Exception:
        return "[REDACTED:TURN]"


def detect_payment_events_in_turn(
    turn: Turn,
    seen_customer_pan_hashes: set[str],
) -> list[EventHit]:
    """Extract speaker-scoped payment data events from a single turn."""
    hits: list[EventHit] = []
    pans = detect_pans_in_text(turn.text)
    cvvs = detect_cvvs_in_text(turn.text)

    for sp in pans:
        if turn.speaker == "customer":
            seen_customer_pan_hashes.add(sp.value_hash)
            hits.append(
                EventHit(
                    turn_idx=turn.idx,
                    event="C_PROVIDES_PAYMENT_DATA",
                    confidence=0.98,
                    source="structured",
                    attrs={"kind": "pan", "pan_hash": sp.value_hash},
                )
            )
        elif turn.speaker == "agent":
            repeated = sp.value_hash in seen_customer_pan_hashes
            hits.append(
                EventHit(
                    turn_idx=turn.idx,
                    event="A_SPEAKS_PAYMENT_DATA",
                    confidence=0.98,
                    source="structured",
                    attrs={"kind": "pan", "pan_hash": sp.value_hash, "repeated_customer": repeated},
                )
            )

    for sp in cvvs:
        if turn.speaker == "customer":
            hits.append(
                EventHit(
                    turn_idx=turn.idx,
                    event="C_PROVIDES_PAYMENT_DATA",
                    confidence=0.95,
                    source="structured",
                    attrs={"kind": "cvv", "cvv_hash": sp.value_hash},
                )
            )
        elif turn.speaker == "agent":
            hits.append(
                EventHit(
                    turn_idx=turn.idx,
                    event="A_SPEAKS_PAYMENT_DATA",
                    confidence=0.95,
                    source="structured",
                    attrs={"kind": "cvv", "cvv_hash": sp.value_hash},
                )
            )

    return hits


def detect_structured_events(call: Call) -> list[EventHit]:
    """Run all structured payment-data detectors over a Call."""
    hits: list[EventHit] = []
    seen_customer_pans: set[str] = set()
    for turn in call.turns:
        hits.extend(detect_payment_events_in_turn(turn, seen_customer_pans))
    return hits
