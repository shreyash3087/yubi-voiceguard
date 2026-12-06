<p align="center">
  <img src="assets/yubi-logo.png" alt="Yubi" width="480">
</p>

# Yubi VoiceGuard

**A deterministic, policy-driven auditing framework for validating autonomous AI voice-agent conversations at scale.**

- **What it does:** Audits autonomous AI voice-agent transcripts, metadata, and trusted system/tool events against configurable YAML safety and compliance policies (`P01`–`P10`).
- **How to run it:** `make run`
- **Where to see results:** [reports/final_report.html](reports/final_report.html) (authoritative evaluation) and `build/sample_run/report.html` (sample smoke output)

| Field | Value |
|---|---|
| **Candidate** | Shreyash Srivastava |
| **Institution & Registration No.** | VIT Bhopal \| `23BCE10931` |
| **Challenge Track** | Problem 4 — AI Voice Agent Safety & Invariant Verification |
| **Repository** | https://github.com/shreyash3087/yubi-voiceguard |

## Key Capabilities

- **Configurable YAML policy engine** (`configs/policies/default.yaml`) with 7 allowlisted rule types and `applies_if` predicates (no `eval`).
- **Deterministic auditing** yielding byte-identical `results.jsonl` and `summary.json` across `workers=1, 2, 4`.
- **Speaker-aware evaluation** separating `agent`, `customer`, `system`, and `unknown` turns with clause-scoped negation guards.
- **Sensitive-data detection & masking** for contiguous/spaced/spoken Luhn-valid PANs, contextual CVVs, emails, phones, configured US SSNs, and contextual account IDs (fail-closed `[REDACTED:TURN]`).
- **Automated invariant suite** (`I1`–`I9`, Hypothesis property tests, evaluator edge cases, and multi-turn adversarial injections).
- **Self-contained offline HTML reporting** with zero external network requests.

## Architecture & Execution Flow

```text
JSONL calls + metadata + trusted system/tool events
  -> Stream & normalize (src/callaudit/loader.py)
  -> Structured sensitive-data detectors (src/callaudit/detectors.py)
  -> Speaker-aware YAML lexicon tagger (src/callaudit/tagger.py)
  -> Deterministic YAML policy engine (src/callaudit/engine.py)
  -> Redacted JSONL results, summary, timings, review queue & HTML report
```

## Quick Start

```bash
make run
```

`make run` executes the 15-call offline smoke pipeline (`data/sample/calls.jsonl`) in under 2 seconds and writes smoke artifacts to `build/sample_run/`.

### Docker Alternative (Verified Offline)

```bash
docker build -t callaudit:latest .
docker run --rm --network=none callaudit:latest
```

## Expected Outputs

- **Authoritative Benchmark Report:** [reports/final_report.html](reports/final_report.html) and JSON artifacts in `reports/final_evaluation/`
- **Sample Smoke Outputs (`make run`):** `build/sample_run/results.jsonl`, `summary.json`, `timings.jsonl`, `errors.jsonl`, `review_queue.jsonl`, `report.html`

## Final Evaluation Results

- **Developer-Authored Holdout** (`220` frozen cases / `264` checks): Micro `Precision = 0.9744`, `Recall = 0.9421`, `F1 = 0.9580` (`TP=114, FP=3, FN=7, TN=140`).
- **Public Partially Labelled (negative-only):** `CallOpeningDetX` (`P04` test, `358` calls) `exact_rate = 0.4804`, `FPR = 0.5196` (`Recall/F1 = N/A`); `OpenVoiceCS-Bench` (`226` checks) `1.0000` exact (`TN=226`, `P/R/F1 = N/A`).
- **Unlabelled Robustness:** `AppTek` (`2,619` records, `0.0034` flag rate); `CallOpeningDetX` unlabelled (`2,322` records, `0.0013` flag rate).
- **Operational Throughput:** `445.51 records/s` (`workers=1`) to `1,050.81 records/s` (`workers=4`) on `7,261` records (`5,035` complete calls); `1,243.82 calls/s` (`workers=1`) on the 100K synthetic workload.

## Tests & Verification

```bash
uv run pytest -q
uv run ruff check src tests
uv run mypy src
```

## Repository Structure

```text
├── README.md                 # Project overview and quick start
├── SUBMISSION.md             # 8-section official technical write-up
├── Dockerfile / Makefile     # Reproducible build and offline execution
├── pyproject.toml / uv.lock  # Pinned Python 3.12 dependencies
├── assets/yubi-logo.png      # Yubi logo
├── configs/                  # YAML lexicon and policy definitions
├── data/                     # Sample smoke fixtures and evaluation slices
├── docs/                     # ARCHITECTURE.md and DATA_AND_PRIVACY.md
├── reports/                  # final_report.html and final_evaluation/ JSONs
├── src/callaudit/            # Core auditor and dataset evaluators
└── tests/                    # Unit, property, invariant, and regression tests
```

## Documentation

- [SUBMISSION.md](SUBMISSION.md) — Official 8-section engineering report & AI Assistance Audit Log
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Pipeline design, DSL, invariants, and decisions
- [docs/DATA_AND_PRIVACY.md](docs/DATA_AND_PRIVACY.md) — Dataset provenance, licensing, and privacy scope
- [data/README.md](data/README.md) — Data directory guide
