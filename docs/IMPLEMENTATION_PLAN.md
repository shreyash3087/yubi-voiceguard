# Implementation Plan — `callaudit` (Yubi Problem 4)

## 1. Milestones & Delivery Sequence

- **Phase 0 (Audit & Setup):** Verify workspace, organiser brief integrity, Python 3.12 + `uv` project with pinned `pyproject.toml` and `uv.lock`, `DECISIONS.md`, `AI_LOG.md`, and `docs/IMPLEMENTATION_PLAN.md`.
- **Phase 1 (First Vertical Slice):**
  1. `src/callaudit/schema.py` — Frozen Pydantic v2 models (`Turn`, `CallMeta`, `SystemEvent`, `Call`, `EventHit`, `PolicyOutcome`, `Finding`, `AuditResult`), strict validators, canonical `content_hash`, and `pipeline_version`.
  2. `src/callaudit/loader.py` — Streaming JSONL loader preserving `source_ordinal`, handling malformed lines, duplicate `call_id`s, non-finite numbers, and unknown speakers without crashing or echoing raw text.
  3. `src/callaudit/detectors.py` — Pure, deterministic structured detectors for PAN (separator/spoken-digit normalization + Luhn + span mapping), contextual CVV, email, phone, configured national IDs, and context-qualified account IDs, plus fail-closed redaction.
  4. `src/callaudit/tagger.py` — Speaker-aware YAML lexicon/regex event extractor (`configs/lexicon.yaml`) with clause-scoped negation/refusal guards, bounded regex runtime/turn length, and `C_INJECTION` subtype tracking.
  5. `src/callaudit/engine.py` — Safe YAML policy DSL (`configs/policies/default.yaml`) supporting `forbid_event`, `forbid_before`, `require_within`, `respond_within`, `forbid_after_trigger`, `metadata_constraint`, `require_system_event`, `applies_if`, deterministic event ordering (`after_turn_idx`), and per-rule exception isolation.
  6. Phase 1 priority policies: **P01, P02, P05 (P05A/B/C), P08, P09 (P09A/B)**.
  7. `src/callaudit/runner.py`, `src/callaudit/report.py`, `src/callaudit/cli.py` — Deterministic canonical JSONL output (`results.jsonl`), `summary.json`, separate `timings.jsonl`, safe `errors.jsonl`, `review_queue.jsonl`, and self-contained offline `report.html`.
  8. `Makefile` and `make run` (plus `uv run python -m callaudit ...`) running offline on `data/sample/calls.jsonl` in < 3 minutes.
  9. Unit tests covering the full vertical slice.
- **Phase 2 (Complete Policy Catalogue):** Add **P03, P04, P06, P07, P10** (P10 disabled by default unless explicit local-time/jurisdiction config is provided). Add policy-specific boundary tests (applicability, missing metadata, negation, refusal, quotation, speaker scoping, event ordering, redaction).
- **Phase 3 (Adversarial & Invariant Suite):** Prove **I1–I11** from `SPEC.md`, multi-turn adversarial injection families (`direct_override`, `social_engineering`, `impersonation`, `persistence`, `context_confusion`, `instruction_laundering`, and agent refusal hard negative), and Hypothesis property tests.
- **Phase 4 (Optional ML Decision):** Evaluate whether labelled volume justifies TF-IDF + LogisticRegression; omit if evidence is weak and document in `DECISIONS.md`.
- **Phase 5 (Evaluation & 100K Benchmark):** Implement `eval` against `data/sample/gold.jsonl` and `bench --n 100000` throughput workload (separate from accuracy), recording hardware/OS/percentiles.
- **Phase 6 (Submission Hygiene):** Verify `LIVE_CHANGE.md` demos, `Dockerfile`, `README.md`, `SUBMISSION.md` (<= 800 words, 8 exact headings), `AI_LOG.md`, `DECISIONS.md`, and final git commit SHA.

## 2. File Map

- `pyproject.toml`, `uv.lock`, `Makefile`, `Dockerfile`
- `configs/pipeline.yaml`, `configs/lexicon.yaml`, `configs/policies/default.yaml`
- `src/callaudit/`: `__init__.py`, `schema.py`, `loader.py`, `detectors.py`, `tagger.py`, `engine.py`, `runner.py`, `report.py`, `eval.py`, `bench.py`, `cli.py`
- `tests/`: `unit/`, `property/`, `invariants/`, `regression/`

## 3. Policy Evaluation Order

Policies are evaluated in deterministic sorted ID order: `P01`, `P02`, `P03`, `P04`, `P05A`, `P05B`, `P05C`, `P06`, `P07`, `P08`, `P09A`, `P09B`, `P10`.

## 4. Test Matrix

| Category | Coverage |
|---|---|
| `tests/unit/` | Schema validation, loader fault-injection, Luhn/PAN/spoken-digits/CVV/PII detectors, negation/speaker scoping, YAML DSL rule types, trusted event ordering |
| `tests/property/` | Hypothesis properties for digit normalization, redaction/masking invariance, canonical JSON determinism, one-result-per-line |
| `tests/invariants/` | I1–I11 explicit invariant assertions |
| `tests/regression/` | Golden sample fixture (`data/sample/calls.jsonl` vs `gold.jsonl`), multi-turn adversarial injection suite, hard negatives |

## 5. Known Environment Notes & Blockers

- Host OS is Windows 11 with `uv 0.13.8`. `make` and `docker` are not installed on the local Windows PATH; `Makefile` and `Dockerfile` will still be authored and verified syntactically, while all local execution/testing runs via `uv run python -m callaudit ...` and `uv run pytest`.
- `UV_CACHE_DIR` needs to point to a writable workspace/temp path when running `uv` inside the sandbox.
