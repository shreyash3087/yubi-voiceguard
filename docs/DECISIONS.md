# Architecture Decisions Log

Record significant decisions as they are made. Keep entries short and factual. Include rejected alternatives where useful.

## Accepted starting decisions

| Decision | Choice | Reason | Revisit trigger |
|---|---|---|---|
| D-001 | Transcript-only input | Organiser task is auditing voice-agent calls; ASR/audio are upstream and out of scope | Organiser clarifies need for audio evidence |
| D-002 | Perception separated from deterministic policy judgement | Makes event extraction replaceable and rule traces explainable | A measured requirement needs a different boundary |
| D-003 | YAML rules use a small allowlisted DSL | Allows live configuration changes without arbitrary code execution | A required policy cannot be expressed safely |
| D-004 | Trusted tool/system verification events are authoritative | Customer-provided identifiers and agent claims do not prove backend verification | Trusted event source contract changes |
| D-005 | Default output contains safe descriptors, not transcript excerpts | Reduces leakage risk for names/addresses and unrecognized personal content | A reviewer workflow requires snippets and privacy review approves it |
| D-006 | `inconclusive` is distinct from `pass` | Missing observability must not create false compliance | Never; this is a core semantic guarantee |
| D-007 | Default execution has no LLM/network dependency | Cost, determinism, reproducibility, and <3-minute one-command demo | Explicit approved optional review experiment |
| D-008 | Small synthetic sample fixtures are committed; external data is optional | `make run` must work offline and be reproducible | New permitted dataset materially improves evaluation |
| D-009 | Start serial; benchmark before multiprocessing | Worker overhead can exceed benefit on small batches | Measured scaling demonstrates improvement |

### D-010 — Omit optional TF-IDF/LogisticRegression classifier for core submission
- **Status:** accepted
- **Context:** Phase 4 allows an optional TF-IDF + LogisticRegression classifier only if enough reviewed positive and hard-negative examples exist and held-out metrics justify it.
- **Decision:** Omit the optional ML classifier and ship the deterministic structured + YAML lexicon baseline.
- **Alternatives considered:** Training TF-IDF + LogisticRegression on synthetic mutator phrases.
- **Reason/trade-off:** The committed sample corpus (15 calls) is too small for calibrated held-out ML training, and the deterministic baseline already provides full explainability, zero training-data leakage risk, and 1.00 exact-match on the sample fixture.
- **Evidence/tests:** `tests/regression/test_sample_and_adversarial.py` (27/27 tests passing).
- **Date:** 2026-12-05

## Decision entry template

### D-XXX — [short title]
- **Status:** proposed / accepted / rejected
- **Context:**
- **Decision:**
- **Alternatives considered:**
- **Reason/trade-off:**
- **Evidence/tests:**
- **Date:**
