# Privacy and Safe Evidence Contract

## 1. Core rule

Raw transcript text is transient processing input. It must never be written to generated logs, exception messages, telemetry, `results.jsonl`, `summary.json`, `errors.jsonl`, `review_queue.jsonl`, or `report.html`.

The safe default is to emit a policy/event descriptor, turn index, and reason code rather than a transcript excerpt. If a snippet is ever necessary, run it through the configured redactor before serialization and fall back to redacting the entire turn if the span cannot be confidently localised.

## 2. Minimum supported masking classes

The implementation must explicitly document and test its supported detection contract:

| Data class | Default handling | Limit |
|---|---|---|
| Payment card PAN | Normalize separators/spoken digits; detect candidate 13–19 digit strings; require Luhn for PAN classification; mask full candidate | Only supported formats; false positives/negatives remain possible |
| CVV/CVC | Mask plausible short digit run when nearby configured security-code context exists | Contextual detector; cannot identify every isolated 3–4 digit sequence |
| Email | Mask address-shaped pattern | Unusual international/local formats may be missed |
| Phone | Mask configured region/format candidates | Region assumptions must be explicit; ambiguous numeric strings are not automatically phones |
| SSN/national identifier | Enable only configured jurisdiction-specific patterns | Do not apply US SSN patterns as a universal global ID detector |
| Account/member identifier | Mask configured field or context-qualified long identifier | Avoid masking every order/reference/timestamp indiscriminately |
| Names, addresses, DOB, health details | Do not promise universal regex coverage; suppress raw excerpts by default | Requires a separately evaluated recognizer/source schema for broader detection |

## 3. Evidence policy

- Findings use safe generated descriptions such as “agent turn contained a full payment-card candidate” rather than quoting the number.
- Event traces use IDs and turn indices, not raw text.
- Logs contain error codes, never exception representations that may contain input strings.
- Trace/span names and metric labels must not contain user text or identifiers.
- Report viewer must never expose a complete raw transcript. A bounded view of safe event descriptors is sufficient.
- If the redactor throws, times out, or cannot validate output, fail closed: omit the excerpt and mark review/error as appropriate.

## 4. Redaction invariants

Test that supported patterns do not appear in:

- audit JSONL and summary;
- error and review-queue JSONL;
- HTML source and rendered report;
- application logs and captured exceptions;
- telemetry/traces and benchmark metadata.

Include tests for contiguous, separated, and spoken-digit payment data; contextual CVV; emails; configured phone/national-ID patterns; and context-qualified account IDs. Tests should assert both that sensitive values are absent and that harmless lookalike strings remain usable where required.

## 5. Data retention and external datasets

- No raw real-call records are committed unless the licence/terms explicitly permit redistribution and privacy review approves it.
- Gated/non-commercial data remains local and ignored.
- `data/ATTRIBUTION.md` records terms and provenance; it must not include credentials or access tokens.
- Delete temporary raw downloads when no longer needed and document any retained transformed sample.

## 6. Scope limitations

This is not a complete PII discovery product. Names, addresses, free-text health information, and novel identifiers may not be recognized by the baseline. The strongest mitigation in this project is not to serialize raw transcript text at all. Do not claim compliance with a particular privacy law or certify that the system is legally compliant.
