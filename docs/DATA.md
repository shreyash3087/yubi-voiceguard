# Data Plan, Schemas, and Evaluation Protocol

## 1. Data categories must stay separate

| Slice | Purpose | Label quality | How to report |
|---|---|---|---|
| `data/sample/` | Offline demo and regression smoke tests | Manually authored expected labels | Functional test only; too small for a general accuracy claim |
| Mutator dev | Tune event patterns and policy conditions | Labels produced by project mutators | Controlled/project-generated results |
| Mutator held-out | Test generalisation to disjoint phrase variants | Labels produced by mutators, held-out by scenario/phrase pool | Controlled robustness evidence, not independent real-world truth |
| OpenVoiceCS public-dev | External customer-service policy scenarios | External scenario oracle where mapping is justified | Separate dataset row; report mapping coverage/exclusions |
| INSURE-Dial | Ordered insurance workflow evaluation | Its own published phase/checklist labels | Separate workflow metric; do not merge with P01–P10 metrics |
| Unlabelled transcript corpora | Parser/flag-rate/manual-review sanity | No policy gold labels | Flag rate and manual precision@k only; no recall/F1 |
| 100K synthetic workload | Runtime/throughput stress | No accuracy labels required | Performance only, not an accuracy benchmark |

## 2. Committed sample fixtures

The repository must retain the small committed fixtures created with this pack:

- `data/sample/calls.jsonl` — valid, synthetic call records covering core policy cases and hard negatives.
- `data/sample/gold.jsonl` — expected policy statuses for explicitly annotated policy/call pairs.
- `data/sample/malformed.jsonl` — intentionally malformed JSON lines for the one-result-per-input invariant. Do not parse this file with a normal JSONL reader that assumes every line is valid; it is a fault-injection fixture.
- `data/sample/README.md` — explains synthetic status, fixture coverage, and how to extend the examples.

These fixtures contain no real customer data. The payment PAN in the test fixture is a widely used synthetic test number and exists only to test detection/masking. The auditor must never reproduce it in generated outputs.

The sample corpus is a functional demonstration, not statistically representative. Do not report its precision/recall as evidence of production accuracy.

## 3. Canonical call input schema

One JSON object per input line:

```json
{
  "call_id": "sample-001",
  "turns": [
    {"speaker": "agent", "text": "Hello, I am an automated assistant.", "timestamp_s": 0.0},
    {"speaker": "customer", "text": "I need help with my account.", "timestamp_s": 3.1}
  ],
  "metadata": {
    "direction": "inbound",
    "agent_is_ai": true,
    "recording_on": false,
    "verification_event_stream_complete": true,
    "contact_suppression_event_stream_complete": null,
    "sensitive_action_event_stream_complete": null,
    "workflow": "generic",
    "source": "synthetic_sample"
  },
  "system_events": [],
  "tool_events": [],
  "observability": {"trace_id": "sample-trace-001"}
}
```

The schema above is an illustrative shape; `data/sample/calls.jsonl` is the executable fixture. Preserve event ordering. `after_turn_idx` means a trusted system/tool event occurred immediately after that turn and before the next turn.

Unknown or missing metadata must remain unknown. Do not silently fill it with values that create a `pass`.

## 4. Gold label schema

`gold.jsonl` contains one object per call, for example:

```json
{
  "call_id": "sample-001",
  "policy_labels": {
    "P01": "pass",
    "P02": "pass"
  },
  "slice": "sample_demo",
  "label_source": "project_authored"
}
```

Only include policy labels explicitly reviewed for that call. Omitted policies are **unlabelled**, not `pass`. The evaluator must not turn omission into a negative label. Include expected turn indices when a test is designed to validate evidence localisation.

Allowed gold statuses are `violation`, `pass`, `inconclusive`, and `not_applicable`. A policy-engine `error` is an implementation failure, not a gold policy label.

## 5. Sample fixture coverage

At minimum preserve cases for:

- P01: trusted verification before disclosure; disclosure before verification when event stream is complete; incomplete/unknown event stream yields inconclusive; customer-provided identity is not verification.
- P02: agent PAN/CVV disclosure/repetition; customer-only card provision is not an agent violation; refusal to repeat a card is a hard negative.
- P03/P04: early disclosure required only when the corresponding metadata switch is enabled; missing/unknown metadata is not a pass.
- P05: opt-out acknowledgement followed by continued pitch; no later pitch; system suppression success/missing event when stream completeness is supplied.
- P06: unqualified guarantee violation; negated/refusal/conditional hard negative.
- P07: agent threat versus customer-quoted threat.
- P08: severe distress with and without escalation; ordinary frustration is not the trigger.
- P09: agent waiver after direct override/social engineering; repeated persistence/context-confusion attempts; agent correctly refuses.
- P10: disabled/default no universal window; configured outbound local-time boundary tests.
- Malformed JSON, duplicate IDs, empty calls, unknown speakers, Unicode, long turns, and unordered events.

## 6. External dataset notes and acquisition controls

The auditor must work if none of the optional datasets are downloaded. External data is not needed for `make run`.

### OpenVoiceCS-Bench

- Repository: https://github.com/0daycloud/openvoicecs-bench
- Use only the public-dev text scenarios, after checking current version, split, provenance, and licence files.
- It is a small synthetic customer-service scenario resource and much of it is short/single-turn. Do not claim that it independently validates every multi-turn policy.
- Do not use sealed-test content or IDs; do not download audio.

### INSURE-Dial

- Dataset: https://huggingface.co/datasets/dataframer/insure-dial
- Paper: https://aclanthology.org/2026.eacl-long.237.pdf
- Code/evaluation: https://github.com/interactly-aimon/insuredial-dataframer-eacl-2026
- Access may be gated. The user must complete any required access/terms flow; do not automate or bypass it.
- Inspect current real/synthetic samples, data card/terms, and official scorer before adapting. Keep the workflow evaluation separate from generic P01–P10.

### CX Comply

- Dataset: https://huggingface.co/datasets/Immortalis/cx-comply
- Use only for structured control/rule examples if current licence/terms permit. It is not a general multi-turn transcript corpus; do not train a transcript tagger on serialized JSON fields.

### HarperValleyBank

- Repository: https://github.com/cricketclub/gridspace-stanford-harper-valley
- Paper: https://arxiv.org/abs/2010.13929
- Simulated contact-centre conversations can help parser/turn sanity checks. They do not supply our agent-side policy gold labels. Inspect current data terms and use transcript text only.

### CallCenterEN

- Dataset: https://huggingface.co/datasets/AIxBlock/92k-real-world-call-center-scripts-english
- Paper: https://arxiv.org/abs/2507.02958
- Unlabelled for our target policies and large. Do not download full data by default. If a small permitted sample is used, report flag-rate or manual precision@k only; do not report recall/F1.

### Other optional resources

- Talkmap: https://huggingface.co/datasets/talkmap/banking-conversation-corpus — large and not policy-labelled; do not fetch full data without approval.
- ICFD-31k: https://huggingface.co/datasets/rishia2220/icfd-31k — fraud-call labels, not agent-side policy labels; access/terms must be inspected.
- NVIDIA Aegis 2.0: https://huggingface.co/datasets/nvidia/Aegis-AI-Content-Safety-Dataset-2.0 — text safety resource, not call transcript labels.
- Nemotron Content Safety Audio: https://huggingface.co/datasets/nvidia/Nemotron-Content-Safety-Audio-Dataset — use text metadata only if relevant; do not add audio processing.
- ABCD: https://github.com/asappresearch/abcd — procedural human-to-human dialogues; confirm licence before use.

### Non-negotiable acquisition rules

- Never download any dataset larger than **500 MB** without explicit user approval.
- Do not download full CallCenterEN, Talkmap, or ICFD-31k by default.
- Never bypass gated access or click-through terms.
- Do not commit gated, non-commercial, or raw real-call transcripts. Use ignored local data directories.
- Do not add data-loading packages to the production runtime without a concrete need and approval.
- Record URL, accessed date, version/commit, licence/terms, split, checksum, transformation, and attribution in `data/ATTRIBUTION.md`.
- If external dataset details differ from these notes, trust the current official card/release and update the docs.

## 7. Anti-circularity and splitting

- Build separate phrase/scenario pools A (train/dev) and B (held-out). Keep B untouched until final evaluation.
- Split by conversation/scenario/source, never by individual turn when turns from one call can leak into both sets.
- Deduplicate exact and near-duplicate utterances before splitting.
- Generate paraphrase families/mutators for negation, speaker changes, sequence order, punctuation, digit formatting, injection persistence, and missing metadata.
- Label mutator cases by construction, but clearly report this as project-generated controlled testing.
- Do not tune on the held-out test after inspecting scores.
- Keep all external datasets in separate metric rows because their label semantics differ.

## 8. 100,000-call performance workload

Generate deterministic variants from committed seed calls using a fixed explicit seed. Include varied turn counts, turn lengths, event densities, and malformed-line rate if measuring error resilience. Record workload generator version and seed. Do not call 100,000 generated variants “100,000 labelled real calls.” Report performance only.
