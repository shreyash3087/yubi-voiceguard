# Architecture & Technical Design — Yubi VoiceGuard (`callaudit`)

## 1. Pipeline & Guiding Separation

```text
JSONL calls + metadata + trusted system/tool events
  -> Ingest & normalize (src/callaudit/loader.py)
  -> Structured sensitive-data detectors (src/callaudit/detectors.py)
  -> Speaker-aware YAML lexicon tagger (src/callaudit/tagger.py)
  -> Deterministic YAML policy engine (src/callaudit/engine.py)
  -> Redacted AuditResult JSONL + summary + telemetry + HTML report
```

Perception answers *what observable event appears to have happened*; policy judgement answers *does the ordered event sequence violate a configured rule*.

## 2. Canonical Data Models & Determinism (`src/callaudit/schema.py`)

- Frozen Pydantic v2 models (`Turn`, `CallMeta`, `SystemEvent`, `Call`, `EventHit`, `PolicyOutcome`, `Finding`, `AuditResult`) enforce finite timestamps/confidence and non-negative `source_ordinal`.
- Unknown speaker labels remain `"unknown"` (never defaulted to `"agent"`).
- Canonical JSON serialization (`canonical_json`) guarantees byte-identical `results.jsonl` and `summary.json` across `workers=1, 2, 4` by sorting by `source_ordinal` and keys.

## 3. Event Taxonomy & Policy DSL (`configs/policies/default.yaml`)

- **Trusted verification semantics (P01/P09B):** Customer-provided identity details (`OTP`, `DOB`) and agent verbal confirmations (`A_CONFIRMS_VERIFICATION`) never set trusted verified state. Only an ordered, trusted `S_VERIFICATION_PASSED` event satisfies verification; missing stream completeness yields `inconclusive` (distinct from `pass`).
- **Allowlisted YAML DSL (no `eval`):** `forbid_event`, `forbid_before`, `require_within`, `respond_within`, `forbid_after_trigger`, `require_system_event`, `metadata_constraint`, plus `applies_if` predicates (`eq`, `ne`, `in`, `not_in`, `gt`, `gte`, `lt`, `lte`).
- **Rule isolation:** Each rule evaluates inside its own exception boundary; a broken rule emits `status="error"` without suppressing remaining rules or calls.
- **Invariants (`I1`–`I9`):** One-result-per-line (including malformed JSONL and duplicate IDs), worker determinism, rule isolation, fail-closed redaction, evidence turn integrity, YAML extensibility, edge-case robustness, hard-negative safety, and idempotence.

## 4. Key Architecture Decisions

| ID | Decision | Rationale |
|---|---|---|
| D-001 | Transcript-only input | Audio/ASR/diarisation are upstream and out of scope |
| D-002 | Perception separated from judgement | Explainable traces and replaceable taggers |
| D-003 | Allowlisted YAML DSL (no `eval`) | Safe live rule changes without Python edits |
| D-004 | Trusted system events authoritative | Verbal claims do not prove backend verification |
| D-005 | Default safe descriptors, no raw excerpts | Minimizes PII leakage risk |
| D-006 | `inconclusive` distinct from `pass` | Missing observability never creates false compliance |
| D-007 | No LLM/network in default pipeline | Offline reproducibility and sub-ms per-call latency |
| D-010 | Omit optional TF-IDF/LR classifier | Deterministic baseline achieves full explainability without small-sample calibration risk |
