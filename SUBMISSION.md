**Submission Header:** Problem 4 – AI Voice Agent Safety & Invariant Verification  
**Candidate Name:** Shreyash Srivastava  
**Institution & Roll Identifier:** VIT Bhopal | 23BCE10931  
**GitHub Repository Link:** https://github.com/shreyash3087/yubi-voiceguard  
**Target Commit Hash:** 888e69e16e9c0bcabfb46d849f48db6988d73fe7  
**Submission Timestamp:** 2026-12-06 09:50:00 +0530

## 1. Problem Definition
Autonomous voice agents handling 100,000 calls/day (~1.16 calls/s average, with higher bursts) require continuous, auditable verification against safety and compliance policies. We built `callaudit`, a deterministic offline transcript auditor (not a voice-agent runtime) that evaluates text transcripts, call metadata, and trusted system/tool events, producing one explainable, privacy-redacted `AuditResult` per input record.

## 2. Solution Approach with usecase
Each JSONL record streams through five stages: (1) strict normalization and canonical SHA-256 hashing; (2) structured sensitive-data detection (Luhn-validated PANs including spoken digits, contextual CVVs, emails, phones, configured US SSNs, contextual account IDs); (3) speaker-aware YAML lexicon event extraction with clause-scoped negation guards; (4) deterministic YAML policy evaluation (`pass`, `violation`, `inconclusive`, `not_applicable`, `error`); and (5) redacted JSONL/summary/review-queue/telemetry output plus a static HTML report.

**Key trade-off:** We omitted the optional TF-IDF/LogisticRegression classifier (`DECISIONS.md` D-010) in favor of the deterministic structured + YAML lexicon baseline to guarantee full explainability, zero network/LLM cost, and sub-millisecond per-call latency.

## 3. User Interface Design wherever applicable
`src/callaudit/report.py` and `final_eval.py` generate self-contained static HTML reports (`build/sample_run/report.html` for smoke checks and `reports/final_report.html` for the authoritative evaluation) with inline CSS, zero external requests, and no raw transcript text. They display aggregate counts, an explicit notice that `inconclusive` is not `pass`, per-policy confusion matrices (`N/A` for undefined `0/0` metrics), separate operational telemetry, and a bounded event-trace viewer.

## 4. System Architecture & Technical Approach
Canonical frozen Pydantic v2 models (`schema.py`) enforce finite numbers, non-negative ordinals, and canonical JSON serialization (`results_hash`, `content_hash`, `pipeline_version`). `detectors.py` normalizes digit separators and spoken digits (`zero`/`oh`, `double`, `triple`) with exact character-offset mapping and fail-closed redaction (`[REDACTED:TURN]`). `tagger.py` splits turns into clauses so negation in one clause never suppresses a violation in another. `engine.py` merges transcript events `(turn_idx, 0, seq)` with trusted system events `(after_turn_idx, 1, seq)` and evaluates seven allowlisted YAML rule types (`forbid_event`, `forbid_before`, `require_within`, `respond_within`, `forbid_after_trigger`, `require_system_event`, `metadata_constraint`) without `eval`.

## 5. Invariants, Concurrency & Edge Conditions
Our 36-test suite (`pytest`) verifies I1–I9, evaluator reconciliation, unified dataset integrity, and adversarial boundaries:
- **I1/I7:** Every line—including malformed JSON, `NaN` timestamps, empty calls, unknown speakers, 30K-char turns, and duplicate `call_id`s—yields one `AuditResult` ordered by `source_ordinal`.
- **I2/I9:** `workers=1`, `2`, and `4` produce byte-identical `results.jsonl` and `summary.json`.
- **I3:** A broken YAML rule yields `status="error"` without suppressing other rules or calls.
- **I4/I5:** Hypothesis property tests confirm raw/spaced PANs and CVVs never appear in any output file or HTML.
- **I6/I8 & Adversarial:** 6 multi-turn injection families (`direct_override`, `social_engineering`, `impersonation`, `persistence`, `context_confusion`, `instruction_laundering`) plus refusal and negated-guarantee hard negatives pass.

## 6. Empirical Benchmarks & Performance Metrics
Measured on Windows 11 (Python 3.12.16, 12-core AMD64) and Docker (`29.10.1`, `python:3.12.8-slim-bookworm`):
- **Sample smoke (`make run` / Docker `--network=none`):** `15` calls in **0.98 s** (`make run`) and **2.34 s** (Docker), `1.00` exact match on `19` gold labels.
- **Developer-authored holdout (`developer_authored_holdout`, `220` frozen cases / `264` checks):** `binary_accuracy = 0.9621`, `exact_rate = 0.9280`, micro `Precision = 0.9744`, `Recall = 0.9421`, **`F1 = 0.9580`** (`TP=114, FP=3, FN=7, TN=140`). Weakest policies: `P01` (`Recall = 0.7273`, `F1 = 0.8421`) and `P05B/C` (`Recall = 0.8182`, `F1 = 0.9000`). Not an external human-validated benchmark.
- **Public partially labelled (negative-only):** `CallOpeningDetX` (`P04` test, `358` calls): `exact_rate = 0.4804` (`TN=172, FP=186, FPR=0.5196, P=0.0, R/F1=null`), driven by late-turn notices (`t>2`) vs `P04`'s `max_speaker_turns=2`. `OpenVoiceCS-Bench` (`226` checks): `1.0000` exact (`TN=226, P/R/F1=null`). Neither validates overall P01–P10.
- **Unified 7,261-record (`5,035` complete calls) throughput:** `445.51 records/s` (`workers=1`, `16.298 s`), `729.49` (`workers=2`), `1,050.81` (`workers=4`), `peak_traced_memory = 131.01 MB`.
- **100K synthetic throughput workload (seed `20261205`):** `1,243.82 calls/s` (`workers=1`, `80.398 s`, p50 `0.215 ms`, p99 `0.773 ms`); `1,372.09 calls/s` (`workers=4`, `72.881 s`).

## 7. Trade-Off Analysis & Scalability Limits
On the 7,261-record unified corpus (`p50=3.03 ms`), 4-worker multiprocessing scaled `2.36x` (`445 -> 1,051 records/s`), whereas on short synthetic calls (`p50=0.22 ms`), Windows `ProcessPoolExecutor` IPC pickling limited 4-worker speedup to `1.10x`. At 10× scale, stateless horizontal shard workers and Aho-Corasick pre-filtering would remove regex/IPC bottlenecks. Text-only auditing cannot detect acoustic spoofing, ASR errors, or unlogged backend state.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools used:** Antigravity (Gemini 4 Hydrogen Medium) for architecture, implementation, and test authoring.
- **Observed defect:** `src/callaudit/datasets/evaluator.py` initially coerced undefined `0/0` precision/recall divisions to `1.0`, masking zero-positive support on `OpenVoiceCS-Bench` and `P05A`.
- **Diagnosis & fix:** Caught during the independent metric audit; fixed `score_confusion` to return `None` (`null` in JSON, `N/A` in HTML) and added `tests/unit/test_evaluator.py`.
