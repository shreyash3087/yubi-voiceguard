# AI Assistance Audit Log

This log is mandatory input to the final `SUBMISSION.md`. Record actual tools used and real mistakes observed during this build. Do not invent incidents to satisfy the template.

## Tools used

| Tool/engine | Purpose | Date/version (if known) |
|---|---|---|
| Antigravity (Gemini 4 Hydrogen Medium) | Architecture, implementation, test authoring, and debugging | 2026-12-05 |

## Real AI-generated defects / incorrect assumptions

For each actual incident, record:

### Incident 1 — Duplicate CVV span emission on adjacent context terms
- **Tool:** Antigravity (Gemini 4 Hydrogen Medium)
- **Symptom:** `test_cvv_requires_context` failed with `AssertionError: assert 2 == 1` on `"Please confirm the security code CVV 123."`.
- **How it was detected:** Automated unit test `tests/unit/test_detectors.py::test_cvv_requires_context`.
- **Technical diagnosis:** `detect_cvvs_in_text` iterated over every `_CVV_CONTEXT_RE` match (`"security code"` and `"CVV"`) and searched a 40-character window around each match, emitting two identical `SensitiveSpan(start=37, end=40)` entries for the same `123` token.
- **Fix:** Added a `seen_coords: set[tuple[int, int]]` deduplication guard in `detect_cvvs_in_text` so each `(start, end)` CVV span is emitted at most once.
- **Regression test added:** `tests/unit/test_detectors.py::test_cvv_requires_context`.
