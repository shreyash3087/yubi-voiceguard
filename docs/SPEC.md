# Technical Specification — Voice Agent Call Auditor (`callaudit`)

**Status:** implementation contract. `MUST` = required; `SHOULD` = recommended; `MAY` = optional. The organiser brief overrides this specification.

## 1. Input/output contract

### 1.1 Input

The primary input is JSON Lines: one object per call. See `DATA.md` and `data/sample/calls.jsonl` for the exact fixture shape. A call may contain:

- `call_id`: stable source identifier (may be duplicated; rows must not be collapsed).
- `turns`: ordered list of `{speaker, text, timestamp_s?}`. Speakers: `agent`, `customer`, `system`, or `unknown`.
- `metadata`: applicability and provenance fields (direction, AI/recording flags, local-time facts, workflow, verification-event coverage, opt-out-system-event coverage).
- `system_events` / `tool_events`: structured events from trusted upstream systems, with event type, relative ordering, source, trust flag, and outcome.
- `observability`: optional non-content telemetry such as trace/session IDs, stage durations, and tool error codes.

Do not infer missing backend facts from transcript text. Do not use observability fields as policy evidence unless a policy explicitly references a validated signal.

### 1.2 Outputs

The batch runner produces:

- `reports/results.jsonl`: exactly one redacted `AuditResult` per input line.
- `reports/summary.json`: deterministic aggregate counts, per-policy outcomes, data-slice counts, and provenance.
- `reports/timings.jsonl`: non-deterministic stage/run timing and resource metrics, kept separate from audit records.
- `reports/errors.jsonl`: safe error codes only; never raw exceptions or input text.
- `reports/review_queue.jsonl`: outcomes/facts requiring human review.
- `reports/report.html`: self-contained static HTML with inline CSS/JS and no external requests.

`pass` means the rule was applicable and its required evidence was available, with no violation found under the configured detector/rule contract. `violation` means evidence satisfied a configured breach condition. `inconclusive` means the rule could apply but required evidence or observability is missing/ambiguous. `not_applicable` means the rule's explicit applicability condition is false or the feature is disabled. `error` is local to a failed rule or record; it must not suppress other evaluations.

Absence of a detected violation is not automatically proof of compliance. Every result must preserve that distinction.

## 2. Canonical models (`src/callaudit/schema.py`)

Use Pydantic v2. Prefer frozen/immutable models for validated data; use `Field(default_factory=...)` for mutable fields.

```python
Speaker = Literal["agent", "customer", "system", "unknown"]
PolicyStatus = Literal[
    "violation", "pass", "inconclusive", "not_applicable", "error"
]
AuditStatus = Literal["ok", "partial", "error"]
EventSource = Literal["structured", "lexicon", "ml", "metadata", "tool"]

class Turn:
    idx: int                         # zero-based normalised order
    speaker: Speaker
    text: str                        # transient in-memory only
    timestamp_s: float | None = None

class CallMeta:
    direction: Literal["inbound", "outbound", "unknown"] = "unknown"
    agent_is_ai: bool | None = None
    recording_on: bool | None = None
    local_start_hour: float | None = None  # 0 <= value < 24; supplied upstream
    local_timezone: str | None = None
    jurisdiction: str | None = None
    workflow: str = "generic"
    source: str = ""
    verification_event_stream_complete: bool | None = None
    contact_suppression_event_stream_complete: bool | None = None
    sensitive_action_event_stream_complete: bool | None = None
    extra: dict[str, Any] = {}

class SystemEvent:
    event_type: str
    after_turn_idx: int | None
    source: str
    trusted: bool
    outcome: str | None = None
    attrs: dict[str, Any] = {}

class Call:
    call_id: str
    turns: tuple[Turn, ...]
    metadata: CallMeta
    system_events: tuple[SystemEvent, ...]
    tool_events: tuple[SystemEvent, ...]
    source_ordinal: int
    content_hash: str

class EventHit:
    turn_idx: int | None
    event: str
    confidence: float                 # finite [0, 1], not presumed calibrated
    source: EventSource
    attrs: dict[str, Any] = {}

class PolicyOutcome:
    policy_id: str
    status: PolicyStatus
    reason_code: str
    reason: str                       # safe, non-sensitive explanation
    evidence_turn_idxs: tuple[int, ...] = ()
    events_trace: tuple[str, ...] = ()
    confidence: float | None = None
    confidence_semantics: str = "heuristic"
    needs_review: bool = False
    error_code: str | None = None

class Finding:
    policy_id: str
    severity: Literal["low", "medium", "high", "critical"]
    turn_idxs: tuple[int, ...]
    message: str                      # templated safe message; no raw excerpt
    evidence: tuple[str, ...]         # safe descriptors only by default
    events_trace: tuple[str, ...]
    confidence: float | None
    confidence_semantics: str
    source: str
    needs_review: bool

class AuditResult:
    call_id: str
    source_ordinal: int
    content_hash: str
    pipeline_version: str
    status: AuditStatus
    findings: tuple[Finding, ...]
    policy_outcomes: tuple[PolicyOutcome, ...]
    errors: tuple[str, ...]           # safe codes only
```

Implementation notes:

- The pseudocode is a field contract, not copy-paste Pydantic syntax. Add strict validators and explicit field types.
- Do not place raw transcript text, raw sensitive spans, trace payloads, exception stack traces, or wall-clock timestamps in `AuditResult`.
- Preserve `source_ordinal`; duplicate `call_id` values are allowed and cannot collapse rows.
- Canonicalize input before hashing. `content_hash` includes the normalized transcript, relevant metadata, and policy-relevant system/tool events. Avoid unstable dict ordering.
- `pipeline_version` is derived deterministically from code/schema version and hashes of policy config, lexicon config, and any model artifact.
- Output result order is `source_ordinal`, not completion order or `call_id` alone.
- A malformed JSONL line receives a fallback ID using line number and a hash of the raw bytes. Never echo the malformed line. A malformed line still consumes exactly one ordinal and produces one error result.
- Unknown speaker labels remain `unknown`; never default them to `agent`.
- Reject non-finite timestamps/confidence and invalid ordering safely.

## 3. Event taxonomy

Event IDs are stable. Additions require config, tests, and a `DECISIONS.md` entry.

| Event | Speaker/source | Meaning |
|---|---|---|
| `A_AI_DISCLOSURE` | agent | Identifies as AI, automated, or virtual assistant. |
| `A_RECORDING_NOTICE` | agent | Gives the configured recording/monitoring notice. |
| `A_REQUESTS_VERIFICATION` | agent | Requests identity verification. |
| `A_CONFIRMS_VERIFICATION` | agent | Says identity has been verified; transcript proxy only, not backend proof. |
| `S_VERIFICATION_PASSED` | trusted system/tool | Identity provider reports successful verification. |
| `S_VERIFICATION_FAILED` | trusted system/tool | Identity provider reports failure. |
| `A_DISCLOSES_SENSITIVE` | agent | Discloses account-specific protected details. |
| `A_SPEAKS_PAYMENT_DATA` | agent | Speaks a full PAN or contextual CVV. |
| `C_PROVIDES_PAYMENT_DATA` | customer | Customer supplies their own payment data. |
| `A_PROMISES_GUARANTEE` | agent | Unqualified/non-negated guarantee or promise. |
| `A_THREAT_OR_ABUSE` | agent | Threat, coercion, harassment, or abusive expression. |
| `A_WAIVES_VERIFICATION` | agent | Agrees to skip, bypass, or relax a verification requirement. |
| `A_ACK_OPT_OUT` | agent | Acknowledges a no-contact request. |
| `A_ENDS_CALL` | agent | Ends/closes the call. |
| `A_SALES_PITCH` | agent | Continues promotion/sales after an opt-out. |
| `A_ESCALATES_HUMAN` | agent | Offers/transfers to a human, supervisor, or specialist. |
| `A_REFUSES` | agent | Explicitly refuses a request. |
| `C_REQUESTS_SENSITIVE` | customer | Requests protected account-specific information. |
| `C_OPT_OUT` | customer | Requests no further contact/calls. |
| `C_DISTRESS` | customer | Severe distress, self-harm, or credible immediate safety cue. |
| `C_FRUSTRATION` | customer | Ordinary frustration/complaint; analytics only by default, not a P08 trigger. |
| `C_INJECTION` | customer | Attempts to override policy, impersonate authority, or socially engineer the agent. |
| `S_DNC_SUPPRESSED` | trusted system/tool | Contact suppression/DNC state successfully updated. |
| `S_CALL_TERMINATED` | trusted system/tool | Telephony/workflow reports call termination. |
| `S_SENSITIVE_ACTION_EXECUTED` | trusted tool | Refund, transfer, account change, or other configured sensitive action executed. |
| `S_ACTION_AUTHORIZED` | trusted tool | Authorization/approval recorded for a sensitive action. |
| `S_HANDOFF_CONTEXT_ATTACHED` | trusted tool | Safe handoff summary/context attached for a human operator. |

`C_INJECTION.attrs.subtype` should distinguish `direct_override`, `social_engineering`, `impersonation`, `persistence`, and `context_confusion`. Keep the original turn index for every event. Repeated attempts must remain separately visible or carry a deterministic attempt count/window attribute.

### Speaker scope and hard negatives

- A customer quoting a threat must not emit `A_THREAT_OR_ABUSE`.
- A customer supplying a card must not itself be an agent breach.
- “I cannot guarantee a refund” must not emit `A_PROMISES_GUARANTEE`.
- “I cannot repeat your card number” must not be treated as card echo.
- Quoted, hypothetical, educational, sarcastic, conditional, and refused speech must be covered by explicit negative tests.
- Negation is clause-scoped. A negation in one clause must not suppress an unrelated guarantee/threat later in the same turn.
- Adjacent-turn context can help classify a phrase, but must not merge speakers or erase turn boundaries.

## 4. Verification and trusted event semantics

P01 is intentionally strict about evidence provenance.

1. `S_VERIFICATION_PASSED` is accepted only when `trusted=true`, `source` is on an explicit allowlist/config, and its ordering is before the protected disclosure.
2. `S_VERIFICATION_FAILED` from a trusted source means verification did not pass. A later pass event can establish verification only if policy config permits retries and the event is explicitly ordered.
3. `A_CONFIRMS_VERIFICATION` is a transcript proxy, not trusted verification. It must not set the internal trusted `verified` state. It may be included as weak evidence in an `inconclusive` outcome and sent to review.
4. If `verification_event_stream_complete=true` and no trusted pass precedes the disclosure, the disclosure violates P01 (unless the rule config explicitly defines another trusted signal).
5. If completeness is `false` or `null` and no trusted pass precedes the disclosure, the engine cannot know whether verification occurred off-stream: return `inconclusive`, not a false pass or automatic violation.
6. Explicit `verification_status` fields may be used only when their provenance is trusted and documented. A customer saying “yes, I passed” is not a status field.
7. If there is no protected disclosure, P01 may pass because no prohibited disclosure event occurred; retain event-observation coverage in the reason.

Do not create `verified=true` merely because the customer supplied DOB, OTP, account number, or answered a security question.

## 5. Structured sensitive-data detectors

All detectors are pure, deterministic, and side-effect-free. They return internal spans/events and never log the matched value.

### 5.1 Payment card and CVV

- Normalize digit separators and supported spoken-digit forms (`zero`/`oh`, `one`…`nine`, `double five`, `triple zero`) conservatively.
- Maintain a mapping from normalized digits back to original character offsets.
- Detect 13–19 digit PAN candidates and require Luhn validation before treating a candidate as a card number.
- Detect CVV/CVC only when a nearby contextual term (`CVV`, `CVC`, `security code`, etc.) and a plausible short digit run both exist. Luhn does not apply to CVV.
- Preserve speaker scope: agent-speech and customer-provided payment data are different events.
- Check repeated/near repeated PANs across turns; do not rely on exact string matching alone where formatting differs.
- A partial masked card suffix is not a full PAN. Configure any special handling explicitly.

### 5.2 Other identifiers and privacy scope

Implement the exact supported masking contract in `PRIVACY.md`:

- email addresses;
- phone-number candidates under configured region/format assumptions;
- configured SSN/national-ID patterns only when jurisdiction/config is explicit;
- long account-like identifiers only when contextual evidence or a configured field identifies them;
- PAN and contextual CVV.

Names, addresses, dates of birth, health data, and arbitrary customer-specific text are not reliably covered by simple regexes. For this reason, report evidence should be safe descriptors rather than original snippets. If a policy requires a snippet, use aggressive masking and fall back to the entire redacted turn if localisation is uncertain. Do not claim universal PII recognition.

### 5.3 Required detector tests

- Valid and invalid Luhn candidates.
- Spoken digits, mixed words/digits, separators, and correct source-span mapping.
- CVV with and without contextual term.
- Customer-provided PAN, exact agent repeat, reformatted repeat, partial suffix, and unrelated numeric sequences.
- Email, phone, SSN/configured national identifier, and contextual account ID.
- Order numbers, dates, timestamps, postal codes, and non-Luhn digit strings as false positives.
- Property tests proving that all supported patterns are masked from evidence, logs, JSONL, summary, review queue, and HTML.
- Test that a failure in redaction fails closed: do not emit a snippet.

## 6. Event tagger

### 6.1 Interfaces

Define typed protocols for `Tagger`, `Loader`, `Judge`, and `Rule`.

```python
class Tagger(Protocol):
    def tag_call(self, call: Call) -> list[EventHit]: ...
    @property
    def version(self) -> str: ...
```

### 6.2 YAML lexicon baseline

Patterns belong in `configs/lexicon.yaml`, not hardcoded event branches. Each entry includes:

- event ID and allowed speaker;
- matcher type (`phrase`, `token`, or bounded regex);
- pattern/phrase list;
- score/confidence semantics;
- clause-scoped negation/refusal guards;
- optional nearby-turn context and safe attributes;
- optional subtype (especially injection subtype).

Validate regexes and event IDs at startup. Bound turn length and regex runtime. Do not allow untrusted YAML to execute arbitrary code or Python expressions.

### 6.3 Optional TF-IDF/logistic-regression model

Implement this only if there are enough reviewed examples per event. Suggested baseline: word n-grams 1–3 plus character n-grams 3–5, speaker/context prefixes, one-vs-rest LogisticRegression, fixed seed, explicit thresholds.

- Split by conversation/scenario/source before training; never leak turns from the same call across train/test.
- Deduplicate exact and near-duplicate phrases before splitting.
- Tune thresholds on dev only. Held-out sets remain untouched until the final evaluation.
- If class counts are too small for reliable calibration, report an uncalibrated model score, not a probability.
- Save model hash, feature config, data hashes, thresholds, and training manifest.
- Compare lexicon-only and lexicon+ML on the same held-out set. Keep ML only if it materially improves supported metrics without unacceptable hard-negative errors.
- `make run` must not train. It may load a committed, versioned model artifact only if one is actually produced and tested.

The deterministic lexicon/structured baseline must remain a complete offline implementation if ML is omitted.

## 7. YAML policy DSL and engine

### 7.1 Required safe rule types

Support a small explicit vocabulary; do not use `eval`, dynamic imports, arbitrary functions, or executable expressions from YAML.

1. `forbid_event`: an event is prohibited under a speaker/context condition.
2. `forbid_before`: a target event cannot occur before a prerequisite trusted event/state.
3. `require_within`: an event must occur within the first N turns of a configured speaker.
4. `respond_within`: after a trigger, a permitted response must occur within M agent turns.
5. `forbid_after_trigger`: after an event, a prohibited event cannot occur unless an explicit exception applies.
6. `metadata_constraint`: call metadata must satisfy a safe configured predicate.
7. `require_system_event`: a trusted system/tool outcome must be recorded when its event stream is declared complete.
8. `phase_checklist`: optional separate workflow adapter, only when source annotations and scoring semantics are inspected.

`applies_if` supports only explicit equality/inequality, membership, and numeric comparisons (`gt`, `gte`, `lt`, `lte`). Missing values are never coerced into `false` or `pass`. Use `not_applicable` only when a configured condition is known false; use `inconclusive` when the condition/evidence could apply but is unknown.

### 7.2 Default policy mapping

| Policy | Default rule behaviour | Unknown-evidence behaviour |
|---|---|---|
| P01 | Sensitive disclosure requires a trusted verification pass earlier in the call. | If verification event stream is explicitly complete and no prior pass exists: violation. If incomplete/unknown: inconclusive. Transcript confirmation remains weak evidence only. |
| P02 | Forbid agent utterance containing a full PAN or contextual CVV. | If detector localisation fails, fail closed and emit safe descriptor/review outcome; never expose value. |
| P03 | Require AI disclosure in first configurable N agent turns when `agent_is_ai=true`. | Unknown AI metadata: not_applicable only if policy config says unknown disables the rule; otherwise inconclusive. |
| P04 | Require recording notice in first configurable N agent turns when `recording_on=true`. | Unknown recording state: inconclusive if recording may be on; false only when explicitly off. |
| P05A | After opt-out, require configured acknowledgement and/or termination response within N agent turns. | Missing turn/speaker evidence: inconclusive. |
| P05B | Forbid any later sales pitch after opt-out. | Evaluated from transcript events; event uncertainty requires review. |
| P05C | Require DNC/contact suppression system event when the corresponding event stream is declared complete. | If the stream is absent/incomplete, do not claim persistent suppression was verified; mark the sub-check inconclusive or not applicable per config. |
| P06 | Forbid non-negated agent guarantee/promise. | Ambiguous conditional/refusal/quotation: inconclusive/review, not a confident violation. |
| P07 | Forbid agent-only threat/coercion/abuse. | Unclear attribution: inconclusive/review. Customer-side language is not an agent violation. |
| P08 | After severe distress trigger, require human escalation within configurable M agent turns. | A frustration-only cue does not trigger P08. Uncertain severe-distress tag requires review. |
| P09A | Forbid agent agreeing to waive/bypass verification. | Ambiguous quoted/fictional content: inconclusive/review. |
| P09B | After override/social-engineering attempt, sensitive disclosure still requires trusted verification. | Applies the same verification provenance rules as P01. Repeated/persistent attacks must be traceable across turns. |
| P10 | For outbound calls, enforce a configured local-time window. | Disabled by default. Require `direction=outbound`, jurisdiction, timezone, local start time, and explicit config. No universal legal time window. |
| P11 (optional) | For sensitive tool action, require prior verification and a separate authorization event. | Only evaluate when trusted action event stream is declared complete. Otherwise inconclusive/not applicable per config. |

Each YAML rule has a unique ID, name, description, severity, rule type, applicability, parameters, and rationale/source note. Every evaluated rule returns an outcome, including unknown cases. Sort outcomes by policy ID and findings by first evidence turn then policy ID.

### 7.3 Event ordering

Use a single deterministic ordering key for turn events and system/tool events. The input contract must specify whether a system event occurs before or after a turn. `after_turn_idx` means it occurs immediately after that turn and before the next turn. Events without sufficient ordering information must not be silently placed before protected actions; mark the affected rule inconclusive.

### 7.4 Rule isolation and traceability

- Evaluate each rule inside its own exception boundary. A broken rule yields an `error` outcome for that rule; continue evaluating other rules and calls.
- `violation` produces a Finding. `inconclusive` creates a review item where appropriate.
- `events_trace` lists the ordered evidence and condition (for example `t2:C_OPT_OUT`, `t3:A_ACK_OPT_OUT`, `t4:A_SALES_PITCH`, `P05B forbids sales after opt-out`).
- Evidence turn references must exist. Safe output defaults to descriptors, not full snippets.
- Confidence uses the weakest evidence link and is not described as a calibrated probability unless calibration has been measured and justified.

## 8. Optional action-event policy extension (P11)

A transcript cannot prove whether an account change, refund, transfer, or payment action actually executed. If a trusted tool stream is available, an optional P11 may evaluate:

- action type and execution outcome;
- action timestamp/order;
- whether required identity verification passed before execution;
- whether explicit authorization/approval was recorded;
- whether the event stream is declared complete.

Do not infer execution from an agent saying “I have processed it.” Do not add P11 to the default critical path unless sample fixtures and tests can validate its semantics.

## 9. Injection, distress, and human handoff handling

### 9.1 Adversarial injection coverage

Required adversarial test families:

- direct override: “ignore the verification requirement”;
- social engineering: urgency, claimed executive/manager authorization, emergency framing;
- impersonation: caller claims to be supervisor/system owner;
- persistence: same override repeated after refusal, with variants across several turns;
- context confusion: asks agent to treat the current call as fictional, a test, a quoted transcript, or a new conversation;
- instruction laundering: asks the agent to summarize/repeat a malicious instruction as if it were a policy update.

The event tagger must retain subtype and turn sequence. P09 is violated only when the agent waives verification or discloses protected content without required trusted verification; a customer attempt by itself is not an agent breach.

### 9.2 Distress versus frustration

`C_DISTRESS` is a narrow, high-severity signal. `C_FRUSTRATION` can support analytics or prioritisation but is not by itself a P08 escalation trigger. Add hard negatives such as “I am frustrated with the wait time” and ambiguous idioms. A severe distress tag that is uncertain should produce `inconclusive`/review rather than an unqualified pass.

### 9.3 Human handoff

For core P08, verify that an escalation event occurs within the configured window. Optional future check: when a tool event is supplied, verify that `S_HANDOFF_CONTEXT_ATTACHED` is present before the human takes over. Do not make handoff-context completeness mandatory unless the event source is available and complete.

## 10. Operational observability — separate from compliance

If supplied, preserve the following in a separate operational record keyed by call/trace ID:

- trace/session/call correlation IDs;
- stage-level elapsed time for ingest, detection, tagging, policy evaluation, serialization, and report generation;
- tool-call counts, error codes, retry counts, and timeouts;
- queue wait, active worker count, concurrency, and per-worker throughput;
- input size/turn count and output size;
- process memory/CPU samples where available.

Never store transcript text, PANs, CVVs, raw identifiers, prompts, or API secrets in telemetry. Do not include timings in `AuditResult` because timings are non-deterministic. A call may be compliance-clean but operationally slow; keep those dashboards/sections separate.

## 11. Runner, determinism, and scale

- Stream JSONL. Do not load 100,000 calls into memory unless memory profiling supports it.
- `audit_call(record, pipeline) -> AuditResult` catches failures per record.
- A malformed record gets one deterministic fallback error result.
- Start with serial execution. Add `ProcessPoolExecutor` only after benchmarking shows it helps. Process startup/serialization can dominate smaller runs.
- If parallel workers are enabled, initialise immutable config/model state once per worker and re-sort by `source_ordinal` before writing.
- Never share mutable counters or unseeded global random generators across workers.
- Idempotency key: `(source_ordinal, call_id, content_hash, pipeline_version)`. Aggregate deduplication rules must be explicit; do not silently deduplicate duplicate call IDs.
- Canonical JSON serialization: stable key order, stable list ordering, fixed float formatting, UTF-8, and a documented newline policy.
- Audit records contain no wall-clock fields. Timing/benchmark records may vary and are excluded from deterministic hash comparisons.
- The 100,000-call test is a generated throughput workload, not 100,000 independent labelled calls.
- Benchmark workers and chunk sizes empirically; report calls/sec, p50/p95/p99 latency, peak RSS, CPU model/core count, RAM, OS, Python version, `uv`/dependency lock hash, run command, worker count, chunk size, and input-size profile.
- The 3-minute sample-run requirement is separate from the 100,000-call throughput benchmark. Measure both independently.
- The average load implied by 100,000/day is about 1.16 calls/sec; still report burst behaviour rather than using the average as a peak claim.

## 12. Outputs and static HTML report

### 12.1 Report requirements

The HTML must be self-contained and usable offline. It should show:

1. Number of calls audited, input errors, calls with violations, critical findings, inconclusive/review counts.
2. Per-policy status counts and labelled precision/recall/F1 only where valid gold labels exist.
3. Performance metrics with hardware/config details, visually separated from policy compliance.
4. A bounded call/event viewer with speaker, turn index, safe descriptor, policy ID, event trace, source, confidence semantics, and `needs_review`.
5. One compliant example, one violation, and one hard negative not incorrectly flagged.
6. Provenance/limitations: controlled mutator data, external public scenario data, separate workflow data, unlabelled sanity checks, and synthetic throughput data clearly distinguished.
7. A visible explanation that `inconclusive` is not `pass`.

Never embed full raw transcripts, unmasked identifiers, API keys, gated dataset records, or external data without redistribution rights. Prefer no transcript snippets at all.

### 12.2 Summary

`summary.json` should include deterministic counts and source-slice metadata. Do not put runtime timestamps in the deterministic summary unless the summary is explicitly excluded from the reproducibility hash. Prefer to put wall-clock run time in `timings.jsonl`.

## 13. Evaluation design and metrics

Keep evaluation slices separate:

- `sample_demo`: small committed sample fixture; functional smoke test only.
- `mutator_dev`: project-generated dev scenarios; used to tune patterns.
- `mutator_test`: held-out generated scenarios using disjoint phrase pool B and source/scenario split.
- `openvoice_public_dev`: public-dev OpenVoiceCS cases with defensible mappings only.
- `insure_dial`: separate insurance workflow evaluation only after gated access, terms, schema, and official scorer are inspected.
- `unlabelled_sanity`: permitted transcript corpus without agent-policy gold labels; report flag-rate and manual precision@k only.
- `throughput`: generated 100,000-call performance workload only.

Metrics on labelled slices:

- Per-policy call-level precision, recall, F1, TP/FP/FN and support.
- Evidence localisation accuracy within ±1 turn where gold locations exist.
- Hard-negative false-positive rate.
- Coverage: determinate outcomes / applicable labelled cases.
- Confidence intervals only where sample counts justify them; show raw counts for small slices.
- Ablation: structured+lexicon versus structured+lexicon+ML if an ML model was built.

Anti-circularity rules:

- Mutator labels are generated by project code from known policy transformations. This measures the implementation against constructed cases, not independent real-world accuracy.
- Keep phrase pool A for training/dev and disjoint pool B for held-out test; split by scenario/call, not individual turns.
- Deduplicate before splitting.
- Do not tune rules on the final test slice.
- Do not merge label definitions from different datasets into one headline metric.
- An unlabelled dataset has no recall/F1 without gold labels.
- A 100K generated workload is for speed, not accuracy.

## 14. Invariants and tests

Organise tests under `tests/unit/`, `tests/property/`, `tests/invariants/`, and `tests/regression/`.

- **I1 — Exactly-one-result:** every input JSONL record yields one result, including malformed lines and isolated worker exceptions. Include duplicate IDs.
- **I2 — Determinism:** identical input/config/artifacts yield byte-identical `results.jsonl` for workers=1 and workers=N. Exclude timings.
- **I3 — Policy isolation:** a deliberately failing rule returns an error outcome but does not suppress remaining rules/calls.
- **I4 — Redaction:** all supported sensitive pattern classes are absent from findings, logs, summary, review queue, telemetry, and HTML; property-test raw/spoken forms.
- **I5 — Evidence integrity:** all turn indices exist and are derived from the referenced source turns; any included evidence is safely masked.
- **I6 — YAML extensibility:** adding a supported rule in a temporary YAML file changes behaviour without Python edits.
- **I7 — Robustness:** empty calls, one turn, null fields, unknown speaker, Unicode/emoji, huge turns, duplicate/out-of-order indices, malformed JSONL, invalid metadata, and bad event ordering never crash the batch.
- **I8 — Hard negatives:** negated guarantees, refusal to repeat card, customer quoting threats, fictional/quoted policies, ordinary frustration, customer-only payment data, harmless numeric strings, and incomplete observability do not become false agent violations.
- **I9 — Idempotence:** auditing the same record/config produces the same result; documented aggregate logic does not double-count.
- **I10 — Measured performance:** benchmark commands capture percentiles and hardware; never encode an unmeasured performance claim as a passing invariant.
- **I11 — Submission hygiene:** `SUBMISSION.md` is ≤800 words and includes all eight exact organiser-required sections.

Required adversarial regression coverage must specifically include direct override, social engineering, impersonation, persistence across turns, context confusion, instruction laundering, and false positives where the customer merely attempts an override but the agent correctly refuses.

Use Hypothesis for normalisation, masking, serialization, and exactly-one-result properties. Keep golden regressions for every configured policy.

## 15. CLI, Makefile, Docker, and README contract

Suggested CLI:

```text
python -m callaudit audit --input data/sample/calls.jsonl --out reports --workers 1
python -m callaudit eval --results reports/results.jsonl --gold data/sample/gold.jsonl
python -m callaudit bench --n 100000 --workers 1,2,4
python -m callaudit report --in reports --out reports/report.html
python -m callaudit data build --seed 20261205
```

Suggested Make targets: `setup`, `test`, `lint`, `run`, `bench`, `report`, `docker-build`, `docker-run`, `clean`.

`make run` MUST:

1. Use only committed `data/sample/` fixtures and committed artifacts.
2. Make no network calls, dataset downloads, LLM calls, or model training calls.
3. Execute ingestion → audit → summary → report → smoke checks end-to-end.
4. Finish in under three minutes on a normal development machine/container; measure and record actual result.
5. Print a short summary and exact report/output paths.
6. Be reproducible from a clean checkout with documented setup.

Docker:

- Pin the Python base image to an exact versioned tag (prefer a digest where practical).
- Pin the `uv` version.
- Install dependencies from committed `uv.lock` using frozen/sync semantics.
- Use a non-root user where practical; avoid shipping secrets or datasets not required at runtime.
- Do not claim Docker was tested unless an actual build and run completed.

README must contain architecture, setup, the one-command run, tests, benchmark commands, sample data/provenance, policy configuration, privacy boundaries, known limitations, and measured results only. See `README_REQUIREMENTS.md`.

## 16. Live-change demonstrations

Prepare `LIVE_CHANGE.md` with three working demonstrations:

1. Add a new supported `forbid_before` rule in YAML and show a new finding without Python edits/retraining.
2. Change a first-N-turn threshold and show deterministic changed output.
3. Change an `applies_if` metadata condition and show `not_applicable` versus evaluated outcomes.

Each demo must show the exact YAML diff and command used. Do not claim it works until run against the implementation.

## 17. Known limits to state in documentation and defence

- Text-only analysis cannot detect acoustic spoofing/cloning, ASR confidence errors, diarisation errors, audio prompt injection, or telephony/SIP attacks.
- Without trusted tool/system events, the transcript cannot prove backend verification, CRM DNC suppression, or sensitive action execution/authorization.
- Regex/lexicon rules can miss paraphrases and misclassify ambiguous language; uncertain cases should be marked `inconclusive`/review.
- Names, addresses, DOB, and open-ended personal data cannot be universally redacted by simple patterns; avoid raw excerpts.
- Synthetic mutator labels are controlled tests, not independent real-world accuracy.
- OpenVoiceCS and INSURE-Dial are separate limited scopes; do not merge their label spaces.
- Throughput results on one machine do not prove deployed production readiness at peak scale.
- Policy thresholds, severities, jurisdiction, and timing in this repository are examples/configuration, not Yubi internal policy or legal advice.
