<p align="center">
  <img src="assets/yubi-logo.png" alt="Yubi" width="180">
</p>

# AI Voice Agent Safety & Invariant Verification

**A deterministic, policy-driven auditing framework for validating autonomous voice-agent conversations at scale.**

`callaudit` ingests call transcripts, call metadata, and trusted system/tool events, evaluates configurable YAML safety and compliance policies (`P01`–`P10`), and generates structured, privacy-redacted audit findings.

| Field | Value |
|---|---|
| **Candidate** | Shreyash Srivastava |
| **Institution & Roll No.** | VIT Bhopal \| `23BCE10931` |
| **Challenge Track** | Problem 4 — AI Voice Agent Safety & Invariant Verification |
| **Repository** | https://github.com/shreyash3087/yubi-voiceguard |

## Key Capabilities

- **Configurable YAML policy engine** (`configs/policies/default.yaml`) with 7 allowlisted rule types and `applies_if` predicates (no `eval`).
- **Deterministic transcript auditing** yielding byte-identical `results.jsonl` across `workers=1, 2, 4` and canonical `content_hash` / `pipeline_version`.
- **Speaker-aware policy evaluation** separating `agent`, `customer`, `system`, and `unknown` turns with clause-scoped negation guards.
- **Sensitive-information detection and masking** for contiguous/spaced/spoken Luhn-valid PANs, contextual CVVs, emails, phones, configured US SSNs, and contextual account IDs (fail-closed `[REDACTED:TURN]`).
- **Automated invariant testing** covering `I1`–`I9`, Hypothesis property tests, evaluator edge cases, and multi-turn adversarial injection suites.
- **Explainable violation evidence** with turn indices, `events_trace`, and explicit `inconclusive` vs `pass` semantics.
- **Structured JSONL results & self-contained HTML reporting** with zero external network dependencies.
- **Reproducible Docker execution** (`python:3.12.8-slim-bookworm` + `uv:0.13.8`, non-root user, frozen `uv.lock`).
- **Parallel processing** via `ProcessPoolExecutor` with deterministic `source_ordinal` re-sorting.

## Architecture & Execution Flow

```text
JSONL calls + metadata + trusted system/tool events
  -> Stream & normalize (src/callaudit/loader.py)
  -> Structured sensitive-data detectors (src/callaudit/detectors.py)
  -> Speaker-aware YAML lexicon tagger (src/callaudit/tagger.py)
  -> Deterministic YAML policy engine (src/callaudit/engine.py)
  -> Redacted JSONL results, summary, timings, errors, review queue
  -> Self-contained offline HTML report (src/callaudit/report.py)
```

## Quick Start

Run the complete offline sample pipeline in under one second:

```bash
make run
```

`make run` executes `uv run python -m callaudit smoke --input data/sample/calls.jsonl --gold data/sample/gold.jsonl --out reports` (zero network or LLM calls) and writes all audit outputs and the HTML report to `reports/`.

### Docker Alternative (Verified Offline)

```bash
docker build -t callaudit:latest .
docker run --rm --network=none callaudit:latest
```

## Expected Outputs

| Artifact | Path | Description |
|---|---|---|
| Per-call audit results | `reports/results.jsonl` | One redacted `AuditResult` per input line |
| Summary metrics | `reports/summary.json` | Deterministic aggregate and per-policy counts |
| Timing telemetry | `reports/timings.jsonl` | Stage-level latency and run throughput |
| Safe error log | `reports/errors.jsonl` | Error codes only (never raw transcript text) |
| Human review queue | `reports/review_queue.jsonl` | `inconclusive` and review-flagged outcomes |
| Offline HTML report | `reports/report.html` | Self-contained visual audit report |
| Final evaluation report | `reports/final_evaluation/final_report.html` | Separated benchmark evaluation & confusion matrices |

## Test and Verification Commands

```bash
uv run pytest -q
uv run ruff check src tests
uv run mypy src
```

## Performance & Evaluation Summary

- **Sample smoke (`make run`):** `15` calls in **0.98 s** (`1.00` exact match across `19` gold labels).
- **Docker offline (`--network=none`):** `2.34 s` (`exit=0`, non-root `uid=1000(callaudit)`).
- **100,000-call synthetic throughput workload** (seed `20261205`, Windows 11, Python 3.12.16, 12-core AMD64):
  - `workers=1`: **1,243.82 calls/s** (`80.398 s`, p50 `0.215 ms`, p99 `0.773 ms`)
  - `workers=4`: **1,372.09 calls/s** (`72.881 s`)
- **Unified benchmark (`7,261` normalized records / `5,035` complete multi-turn calls):** `445.51 records/s` (`workers=1`), `729.49` (`workers=2`), `1,050.81` (`workers=4`), `peak_traced_memory = 131.01 MB`.
- **Separated evaluation slices** (see [reports/final_evaluation/final_report.html](reports/final_evaluation/final_report.html)):
  - **Developer-authored holdout** (`developer_authored_holdout`, `220` frozen cases / `264` checks): Micro `Precision = 0.9744`, `Recall = 0.9421`, `F1 = 0.9580` (not an external human-reviewed benchmark).
  - **Public partially labelled** (`CallOpeningDetX` `P04` test, `358` negative-only calls): `exact_rate = 0.4804`, `FPR = 0.5196` (`Recall/F1 = null`); `OpenVoiceCS-Bench` (`226` negative-only checks): `1.0000` exact (`P/R/F1 = null`).
  - **Unlabelled robustness:** `AppTek` (`2,619` records, `0.0034` flag rate); `CallOpeningDetX` unlabelled (`2,322` records, `0.0013` flag rate).

## Repository Structure

```text
├── README.md
├── SUBMISSION.md
├── Dockerfile
├── Makefile
├── pyproject.toml
├── uv.lock
├── assets/yubi-logo.png
├── configs/
├── data/
│   ├── sample/           # Committed 15-call offline smoke & gold fixtures
│   ├── evaluation/       # Splits and frozen developer_authored_holdout
│   ├── generated/        # Deterministic synthetic gap-fill scenarios
│   ├── sources/manifests/# Open-source checksums and restricted-source list
│   └── unified/          # Unified schema, label mapping, breakdown
├── docs/                 # Consolidated specs, privacy, data, decisions, AI log
├── reports/              # Runtime outputs and final_evaluation/ evidence
├── src/callaudit/        # Core auditor + dataset adapters/evaluators
└── tests/                # Unit, property, invariant (I1-I9), regression
```

## Technical Documentation

- [docs/SPEC.md](docs/SPEC.md) — Canonical data models, event taxonomy, YAML DSL, and invariants
- [docs/DATA.md](docs/DATA.md) & [data/README.md](data/README.md) — Dataset provenance, licensing, and split strategy
- [docs/PRIVACY.md](docs/PRIVACY.md) — Supported masking contract and scope limitations
- [docs/DECISIONS.md](docs/DECISIONS.md) — Architecture decision log (`D-001`–`D-010`)
- [docs/LIVE_CHANGE.md](docs/LIVE_CHANGE.md) — Live YAML configuration demonstrations
- [docs/AI_LOG.md](docs/AI_LOG.md) — AI assistance audit log
