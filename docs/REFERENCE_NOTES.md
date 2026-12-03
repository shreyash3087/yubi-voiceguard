# Reference Notes — Design Coverage from Voice-Agent Guidance

These pages informed the threat model and optional observability guidance. They are design references, not Yubi internal policy documents and not legal advice. Re-check the live pages before relying on a specific product feature or legal claim.

## 1. Fin — AI voice-agent security and compliance

https://fin.ai/learn/ai-voice-agent-security-compliance

Design implications included in this project:

- Protect sensitive information and avoid exposing full payment credentials or account-specific data before trusted verification.
- Treat consent/recording notices, opt-out handling, data minimisation, and retention as explicit configured controls rather than universal assumptions.
- Keep logs, traces, reports, and evidence outputs free of raw personal/payment data.
- Recognise that audio spoofing, voice cloning, and telephony-layer threats need upstream controls; transcript text alone is not enough.
- Use an optional trusted tool/action event stream when auditing privileged backend changes; a spoken claim that an action happened is not proof of execution.

## 2. Hamming — AI voice-agent compliance and security

https://hamming.ai/blog/ai-voice-agent-compliance-and-security

Design implications included in this project:

- Test social engineering and verification-bypass attempts, not just ordinary policy phrases.
- Include repeated/persistent override attempts, impersonation, and context-confusion in adversarial scenarios.
- Preserve multi-turn ordering: the policy breach may happen several turns after the original attack.
- Audit continuously with reproducible regression scenarios instead of relying only on a one-time happy-path test.

## 3. Zoom — AI voice agents

https://www.zoom.com/en/blog/ai-voice-agents/

Design implications included in this project:

- Treat conversation context, topic changes, escalation, and handoff as lifecycle events, not only isolated keyword matches.
- Distinguish ordinary frustration from severe distress requiring a safety escalation.
- Where upstream events exist, consider whether a handoff included sufficient safe context for the human operator.
- Barge-in, interruptions, and turn-taking timing require audio/telephony or platform events. Do not claim to infer them from ordinary text transcripts unless the input explicitly includes those signals.

These quality/lifecycle checks are optional extensions; they must not distract from the core invariant/policy engine.

## 4. Microsoft — voice-agent observability

https://learn.microsoft.com/en-us/azure/foundry/agents/concepts/voice-agent-observability

Design implications included in this project:

- Preserve correlation IDs and trace/session identity when supplied by the upstream voice-agent platform.
- Capture stage-level timings, tool-call outcomes/errors, retries, and concurrency/queue signals in a separate operational telemetry stream.
- Separate operational reliability from policy compliance. Latency is not itself a policy breach; a policy breach is not excused by low latency.
- Avoid putting raw transcript/PII into traces or span attributes.

## 5. How this maps to the implementation

| Concern | Where addressed | Scope |
|---|---|---|
| Sensitive disclosure and card/CVV leakage | P01/P02, structured detectors, `PRIVACY.md` | Core |
| Recording notice/consent configuration | P04 and jurisdiction-specific YAML applicability | Core baseline; legal interpretation out of scope |
| Opt-out and DNC side effect | P05A/P05B/P05C plus optional trusted system events | Core transcript checks; system check when supplied |
| Verification bypass/social engineering | P09A/P09B and multi-turn adversarial tests | Core |
| Unauthorized backend actions | Optional P11 with trusted tool events | Optional extension |
| Severe distress and escalation | P08; separate frustration signal | Core |
| Handoff context completeness | `S_HANDOFF_CONTEXT_ATTACHED` | Optional extension |
| Topic changes / interruptions / barge-in | Upstream metadata/event hook only | Optional; not inferred from text alone |
| Trace IDs, latency, tool errors, concurrency | Operational telemetry in `timings.jsonl`/separate records | Core where input telemetry exists |
| Voice spoofing/cloning, SIP, audio prompt injection | Documented upstream/out of scope | Not implemented |

