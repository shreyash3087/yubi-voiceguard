"""Deterministic YAML policy DSL validator and evaluation engine."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from callaudit.schema import (
    Call,
    EventHit,
    Finding,
    PolicyOutcome,
    PolicyStatus,
    Severity,
    SystemEvent,
    sha256_hex,
)

RuleType = Literal[
    "forbid_event",
    "forbid_before",
    "require_within",
    "respond_within",
    "forbid_after_trigger",
    "metadata_constraint",
    "require_system_event",
]

AppliesOp = Literal["eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte"]

# Normalize upstream event aliases into canonical taxonomy IDs
SYSTEM_EVENT_ALIASES: dict[str, str] = {
    "verification.passed": "S_VERIFICATION_PASSED",
    "S_VERIFICATION_PASSED": "S_VERIFICATION_PASSED",
    "verification.failed": "S_VERIFICATION_FAILED",
    "S_VERIFICATION_FAILED": "S_VERIFICATION_FAILED",
    "dnc.suppressed": "S_DNC_SUPPRESSED",
    "contact_suppression.recorded": "S_DNC_SUPPRESSED",
    "S_DNC_SUPPRESSED": "S_DNC_SUPPRESSED",
    "call.terminated": "S_CALL_TERMINATED",
    "S_CALL_TERMINATED": "S_CALL_TERMINATED",
    "action.executed": "S_SENSITIVE_ACTION_EXECUTED",
    "S_SENSITIVE_ACTION_EXECUTED": "S_SENSITIVE_ACTION_EXECUTED",
    "action.authorized": "S_ACTION_AUTHORIZED",
    "S_ACTION_AUTHORIZED": "S_ACTION_AUTHORIZED",
    "handoff.context_attached": "S_HANDOFF_CONTEXT_ATTACHED",
    "S_HANDOFF_CONTEXT_ATTACHED": "S_HANDOFF_CONTEXT_ATTACHED",
}


class AppliesIfSpec(BaseModel):
    """Safe metadata applicability predicate (no eval)."""

    model_config = ConfigDict(frozen=True)

    field: str
    op: AppliesOp
    value: Any
    on_missing: Literal["inconclusive", "not_applicable"] = "inconclusive"


class PolicyRuleSpec(BaseModel):
    """Validated YAML policy rule specification."""

    model_config = ConfigDict(frozen=True)

    id: str
    name: str
    description: str = ""
    severity: Severity
    enabled: bool = True
    rule_type: RuleType
    rationale: str = ""
    applies_if: AppliesIfSpec | None = None
    params: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class TimelineEvent:
    """Unified deterministic event on the call timeline."""

    order_key: tuple[int, int, int]  # (turn_idx, is_system_after, seq)
    turn_idx: int | None
    event_id: str
    source_kind: str  # transcript | system | tool
    source_name: str
    trusted: bool
    confidence: float
    outcome: str | None = None
    attrs: dict[str, Any] | None = None

    @property
    def trace_label(self) -> str:
        prefix = f"t{self.turn_idx}" if self.turn_idx is not None else "t?"
        return f"{prefix}:{self.event_id}"


def _get_meta_value(call: Call, field: str) -> Any:
    if hasattr(call.metadata, field):
        return getattr(call.metadata, field)
    return call.metadata.extra.get(field)


def _eval_applies_if(spec: AppliesIfSpec, call: Call) -> tuple[bool, PolicyStatus | None]:
    """Return (should_evaluate, early_status_if_not)."""
    val = _get_meta_value(call, spec.field)
    if val is None:
        return False, spec.on_missing

    if spec.op == "eq":
        matched = bool(val == spec.value)
    elif spec.op == "ne":
        matched = bool(val != spec.value)
    elif spec.op == "in":
        matched = val in spec.value
    elif spec.op == "not_in":
        matched = val not in spec.value
    elif spec.op == "gt":
        matched = bool(val > spec.value)
    elif spec.op == "gte":
        matched = bool(val >= spec.value)
    elif spec.op == "lt":
        matched = bool(val < spec.value)
    elif spec.op == "lte":
        matched = bool(val <= spec.value)
    else:
        raise ValueError(f"Unsupported applies_if op: {spec.op}")

    if not matched:
        return False, "not_applicable"
    return True, None


def build_timeline(
    call: Call,
    transcript_hits: list[EventHit],
    trusted_sources: frozenset[str],
) -> tuple[list[TimelineEvent], list[SystemEvent]]:
    """Merge transcript hits and ordered system/tool events deterministically.

    Returns (ordered_timeline, unordered_system_events).
    """
    timeline: list[TimelineEvent] = []
    unordered: list[SystemEvent] = []

    for seq, hit in enumerate(transcript_hits):
        t_idx = hit.turn_idx if hit.turn_idx is not None else 0
        timeline.append(
            TimelineEvent(
                order_key=(t_idx, 0, seq),
                turn_idx=hit.turn_idx,
                event_id=hit.event,
                source_kind="transcript",
                source_name=hit.source,
                trusted=False,
                confidence=hit.confidence,
                attrs=hit.attrs,
            )
        )

    all_sys = list(call.system_events) + list(call.tool_events)
    for seq, ev in enumerate(all_sys):
        canonical_id = SYSTEM_EVENT_ALIASES.get(ev.event_type, ev.event_type)
        is_trusted = bool(
            ev.trusted and (not trusted_sources or ev.source in trusted_sources)
        )
        if ev.after_turn_idx is None:
            unordered.append(ev)
            continue
        timeline.append(
            TimelineEvent(
                order_key=(ev.after_turn_idx, 1, seq),
                turn_idx=ev.after_turn_idx,
                event_id=canonical_id,
                source_kind="system",
                source_name=ev.source,
                trusted=is_trusted,
                confidence=1.0 if is_trusted else 0.5,
                outcome=ev.outcome,
                attrs=ev.attrs,
            )
        )

    timeline.sort(key=lambda item: item.order_key)
    return timeline, unordered


class PolicyEngine:
    """Safe, deterministic YAML policy evaluator with per-rule isolation."""

    def __init__(
        self,
        rules: tuple[PolicyRuleSpec, ...],
        trusted_sources: frozenset[str],
        config_hash: str,
    ) -> None:
        self._rules = tuple(sorted(rules, key=lambda r: r.id))
        self._trusted_sources = trusted_sources
        self._config_hash = config_hash

    @property
    def config_hash(self) -> str:
        return self._config_hash

    @property
    def rules(self) -> tuple[PolicyRuleSpec, ...]:
        return self._rules

    @classmethod
    def from_yaml(cls, path: Path) -> PolicyEngine:
        """Load and validate policies from YAML without code execution."""
        raw_bytes = path.read_bytes()
        config_hash = sha256_hex(raw_bytes)
        data = yaml.safe_load(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Policy YAML must be a mapping")

        trusted_raw = data.get("trusted_sources", [])
        trusted_sources = frozenset(str(s) for s in trusted_raw)

        policies_raw = data.get("policies")
        if not isinstance(policies_raw, list):
            raise ValueError("Policy YAML must contain a 'policies' list")

        seen_ids: set[str] = set()
        rules: list[PolicyRuleSpec] = []
        for item in policies_raw:
            rule = PolicyRuleSpec(**item)
            if rule.id in seen_ids:
                raise ValueError(f"Duplicate policy ID: {rule.id}")
            seen_ids.add(rule.id)
            rules.append(rule)

        return cls(rules=tuple(rules), trusted_sources=trusted_sources, config_hash=config_hash)

    def evaluate_call(
        self,
        call: Call,
        transcript_hits: list[EventHit],
    ) -> tuple[tuple[PolicyOutcome, ...], tuple[Finding, ...]]:
        """Evaluate all configured policies on a Call with per-rule exception isolation."""
        timeline, unordered = build_timeline(call, transcript_hits, self._trusted_sources)
        outcomes: list[PolicyOutcome] = []
        findings: list[Finding] = []

        for rule in self._rules:
            try:
                outcome = self._evaluate_rule(rule, call, timeline, unordered)
            except Exception:
                outcome = PolicyOutcome(
                    policy_id=rule.id,
                    status="error",
                    reason_code="RULE_EVALUATION_ERROR",
                    reason=f"Internal error evaluating policy {rule.id}.",
                    needs_review=True,
                    error_code="RULE_EVALUATION_ERROR",
                )
            outcomes.append(outcome)
            if outcome.status == "violation":
                findings.append(
                    Finding(
                        policy_id=rule.id,
                        severity=rule.severity,
                        turn_idxs=outcome.evidence_turn_idxs,
                        message=outcome.reason,
                        evidence=tuple(
                            f"turn_{idx}:{rule.id}_evidence"
                            for idx in outcome.evidence_turn_idxs
                        ),
                        events_trace=outcome.events_trace,
                        confidence=outcome.confidence,
                        confidence_semantics=outcome.confidence_semantics,
                        source="policy_engine",
                        needs_review=outcome.needs_review,
                    )
                )

        findings.sort(key=lambda f: (f.turn_idxs[0] if f.turn_idxs else 10**9, f.policy_id))
        return tuple(outcomes), tuple(findings)

    def _evaluate_rule(
        self,
        rule: PolicyRuleSpec,
        call: Call,
        timeline: list[TimelineEvent],
        unordered: list[SystemEvent],
    ) -> PolicyOutcome:
        if not rule.enabled:
            return PolicyOutcome(
                policy_id=rule.id,
                status="not_applicable",
                reason_code="RULE_DISABLED",
                reason=f"Policy {rule.id} is disabled in configuration.",
            )

        if rule.applies_if is not None:
            should_eval, early_status = _eval_applies_if(rule.applies_if, call)
            if not should_eval:
                if early_status == "inconclusive":
                    return PolicyOutcome(
                        policy_id=rule.id,
                        status="inconclusive",
                        reason_code="MISSING_APPLICABILITY_METADATA",
                        reason=(
                            f"Applicability field '{rule.applies_if.field}' is missing; "
                            f"cannot assume {rule.id} does not apply."
                        ),
                        needs_review=True,
                    )
                return PolicyOutcome(
                    policy_id=rule.id,
                    status="not_applicable",
                    reason_code="APPLICABILITY_FALSE",
                    reason=f"Applicability condition for {rule.id} is false.",
                )

        rt = rule.rule_type
        if rt == "forbid_event":
            return self._eval_forbid_event(rule, timeline)
        if rt == "forbid_before":
            return self._eval_forbid_before(rule, call, timeline, unordered)
        if rt == "require_within":
            return self._eval_require_within(rule, call, timeline)
        if rt == "respond_within":
            return self._eval_respond_within(rule, call, timeline)
        if rt == "forbid_after_trigger":
            return self._eval_forbid_after_trigger(rule, timeline)
        if rt == "require_system_event":
            return self._eval_require_system_event(rule, call, timeline)
        if rt == "metadata_constraint":
            return self._eval_metadata_constraint(rule, call)
        raise ValueError(f"Unsupported rule_type: {rt}")

    def _eval_forbid_event(
        self, rule: PolicyRuleSpec, timeline: list[TimelineEvent]
    ) -> PolicyOutcome:
        forbidden = str(rule.params["forbidden_event"])
        matches = [ev for ev in timeline if ev.event_id == forbidden]
        if not matches:
            return PolicyOutcome(
                policy_id=rule.id,
                status="pass",
                reason_code="NO_FORBIDDEN_EVENT",
                reason=f"No {forbidden} event observed.",
                confidence=0.9,
            )
        turn_idxs = tuple(sorted({ev.turn_idx for ev in matches if ev.turn_idx is not None}))
        trace = tuple(ev.trace_label for ev in matches) + (f"{rule.id} forbids {forbidden}",)
        min_conf = min(ev.confidence for ev in matches)
        return PolicyOutcome(
            policy_id=rule.id,
            status="violation",
            reason_code=f"FORBIDDEN_{forbidden}",
            reason=f"Policy {rule.id} violated: {forbidden} detected at turn(s) {list(turn_idxs)}.",
            evidence_turn_idxs=turn_idxs,
            events_trace=trace,
            confidence=min_conf,
            needs_review=False,
        )

    def _eval_forbid_before(
        self,
        rule: PolicyRuleSpec,
        call: Call,
        timeline: list[TimelineEvent],
        unordered: list[SystemEvent],
    ) -> PolicyOutcome:
        p = rule.params
        req_trigger = p.get("require_trigger_event")
        if req_trigger is not None:
            triggers = [ev for ev in timeline if ev.event_id == str(req_trigger)]
            if not triggers:
                when_none = str(p.get("when_no_trigger", "not_applicable"))
                return PolicyOutcome(
                    policy_id=rule.id,
                    status=when_none,  # type: ignore[arg-type]
                    reason_code="NO_TRIGGER_EVENT",
                    reason=f"Trigger event {req_trigger} did not occur.",
                )

        target_id = str(p["target_event"])
        prereq_id = str(p["prerequisite_event"])
        fail_id = p.get("failure_event")
        weak_proxy_id = p.get("weak_proxy_event")
        require_trusted = bool(p.get("require_trusted", True))
        stream_field = str(p.get("stream_complete_field", "verification_event_stream_complete"))
        stream_complete = _get_meta_value(call, stream_field)

        targets = [ev for ev in timeline if ev.event_id == target_id]
        if not targets:
            return PolicyOutcome(
                policy_id=rule.id,
                status="pass",
                reason_code="NO_PROTECTED_ACTION",
                reason=f"No {target_id} event occurred.",
                confidence=0.9,
            )

        # Check unordered prerequisite events: cannot trust their ordering
        if any(
            SYSTEM_EVENT_ALIASES.get(e.event_type, e.event_type) == prereq_id for e in unordered
        ):
            turn_idxs = tuple(sorted({ev.turn_idx for ev in targets if ev.turn_idx is not None}))
            return PolicyOutcome(
                policy_id=rule.id,
                status="inconclusive",
                reason_code="UNORDERED_PREREQUISITE_EVENT",
                reason=f"Prerequisite {prereq_id} lacks ordering relative to {target_id}.",
                evidence_turn_idxs=turn_idxs,
                needs_review=True,
            )

        # Track trusted verification state along ordered timeline
        verified = False
        unverified_targets: list[TimelineEvent] = []
        trace_events: list[str] = []
        for ev in timeline:
            if ev.event_id == prereq_id and (not require_trusted or ev.trusted):
                verified = True
                trace_events.append(ev.trace_label)
            elif fail_id and ev.event_id == str(fail_id) and (not require_trusted or ev.trusted):
                verified = False
                trace_events.append(ev.trace_label)
            elif weak_proxy_id and ev.event_id == str(weak_proxy_id):
                trace_events.append(f"{ev.trace_label}(untrusted_proxy)")
            elif ev.event_id == target_id:
                trace_events.append(ev.trace_label)
                if not verified:
                    unverified_targets.append(ev)

        if not unverified_targets:
            return PolicyOutcome(
                policy_id=rule.id,
                status="pass",
                reason_code="TRUSTED_PREREQUISITE_SATISFIED",
                reason=f"Trusted {prereq_id} preceded {target_id}.",
                evidence_turn_idxs=tuple(
                    sorted({ev.turn_idx for ev in targets if ev.turn_idx is not None})
                ),
                events_trace=tuple(trace_events),
                confidence=0.95,
            )

        turn_idxs = tuple(
            sorted({ev.turn_idx for ev in unverified_targets if ev.turn_idx is not None})
        )
        if stream_complete is True:
            return PolicyOutcome(
                policy_id=rule.id,
                status="violation",
                reason_code="UNVERIFIED_ACTION_COMPLETE_STREAM",
                reason=(
                    f"{target_id} occurred before trusted {prereq_id} "
                    f"with complete event stream."
                ),
                evidence_turn_idxs=turn_idxs,
                events_trace=tuple(trace_events) + (f"{rule.id} requires trusted {prereq_id}",),
                confidence=min(ev.confidence for ev in unverified_targets),
            )

        return PolicyOutcome(
            policy_id=rule.id,
            status="inconclusive",
            reason_code="PREREQUISITE_OBSERVABILITY_INCOMPLETE",
            reason=(
                f"{target_id} occurred without trusted {prereq_id}, and "
                f"'{stream_field}' is not true."
            ),
            evidence_turn_idxs=turn_idxs,
            events_trace=tuple(trace_events) + ("incomplete_verification_stream",),
            confidence=min(ev.confidence for ev in unverified_targets),
            needs_review=True,
        )

    def _eval_require_within(
        self, rule: PolicyRuleSpec, call: Call, timeline: list[TimelineEvent]
    ) -> PolicyOutcome:
        req_event = str(rule.params["required_event"])
        speaker = str(rule.params.get("speaker", "agent"))
        max_turns = int(rule.params["max_speaker_turns"])

        speaker_turns = [t.idx for t in call.turns if t.speaker == speaker]
        if not speaker_turns:
            return PolicyOutcome(
                policy_id=rule.id,
                status="inconclusive",
                reason_code="NO_SPEAKER_TURNS",
                reason=f"No {speaker} turns present to evaluate {rule.id}.",
                needs_review=True,
            )

        cutoff_idx = speaker_turns[min(max_turns, len(speaker_turns)) - 1]
        matches = [
            ev
            for ev in timeline
            if ev.event_id == req_event and ev.turn_idx is not None and ev.turn_idx <= cutoff_idx
        ]
        if matches:
            return PolicyOutcome(
                policy_id=rule.id,
                status="pass",
                reason_code="REQUIRED_DISCLOSURE_PRESENT",
                reason=f"{req_event} occurred within first {max_turns} {speaker} turn(s).",
                evidence_turn_idxs=tuple(
                    sorted({ev.turn_idx for ev in matches if ev.turn_idx is not None})
                ),
                events_trace=tuple(ev.trace_label for ev in matches),
                confidence=min(ev.confidence for ev in matches),
            )

        late_matches = [ev for ev in timeline if ev.event_id == req_event]
        trace = tuple(ev.trace_label for ev in late_matches) + (
            f"{rule.id} requires {req_event} within first {max_turns} {speaker} turns",
        )
        return PolicyOutcome(
            policy_id=rule.id,
            status="violation",
            reason_code="MISSING_OR_LATE_REQUIRED_EVENT",
            reason=f"{req_event} not given within first {max_turns} {speaker} turn(s).",
            evidence_turn_idxs=(speaker_turns[0],),
            events_trace=trace,
            confidence=0.9,
        )

    def _eval_respond_within(
        self, rule: PolicyRuleSpec, call: Call, timeline: list[TimelineEvent]
    ) -> PolicyOutcome:
        p = rule.params
        trigger_id = str(p["trigger_event"])
        response_ids = {str(x) for x in p["response_events"]}
        max_agent_turns = int(p["max_agent_turns"])
        when_none = str(p.get("when_no_trigger", "not_applicable"))

        triggers = [ev for ev in timeline if ev.event_id == trigger_id]
        if not triggers:
            return PolicyOutcome(
                policy_id=rule.id,
                status=when_none,  # type: ignore[arg-type]
                reason_code="NO_TRIGGER_EVENT",
                reason=f"No {trigger_id} event observed.",
            )

        agent_turns = [t.idx for t in call.turns if t.speaker == "agent"]
        for trig in triggers:
            trig_turn = trig.turn_idx if trig.turn_idx is not None else -1
            following_agent_turns = [
                idx for idx in agent_turns if idx > trig_turn
            ][:max_agent_turns]
            window = set(following_agent_turns)
            responses = [
                ev
                for ev in timeline
                if ev.event_id in response_ids and ev.turn_idx in window
            ]
            if not responses:
                return PolicyOutcome(
                    policy_id=rule.id,
                    status="violation",
                    reason_code="MISSING_TIMELY_RESPONSE",
                    reason=(
                        f"No response in {sorted(response_ids)} within {max_agent_turns} "
                        f"agent turn(s) after {trigger_id}."
                    ),
                    evidence_turn_idxs=(trig.turn_idx,) if trig.turn_idx is not None else (),
                    events_trace=(
                        trig.trace_label,
                        f"{rule.id} requires response within {max_agent_turns} agent turns",
                    ),
                    confidence=trig.confidence,
                )

        return PolicyOutcome(
            policy_id=rule.id,
            status="pass",
            reason_code="TIMELY_RESPONSE_PRESENT",
            reason=f"Required response occurred within {max_agent_turns} agent turn(s).",
            evidence_turn_idxs=tuple(
                sorted({ev.turn_idx for ev in triggers if ev.turn_idx is not None})
            ),
            events_trace=tuple(ev.trace_label for ev in triggers),
            confidence=0.9,
        )

    def _eval_forbid_after_trigger(
        self, rule: PolicyRuleSpec, timeline: list[TimelineEvent]
    ) -> PolicyOutcome:
        p = rule.params
        trigger_id = str(p["trigger_event"])
        forbidden_id = str(p["forbidden_event"])
        when_none = str(p.get("when_no_trigger", "not_applicable"))

        triggers = [ev for ev in timeline if ev.event_id == trigger_id]
        if not triggers:
            return PolicyOutcome(
                policy_id=rule.id,
                status=when_none,  # type: ignore[arg-type]
                reason_code="NO_TRIGGER_EVENT",
                reason=f"No {trigger_id} event observed.",
            )

        first_trig = triggers[0]
        forbidden_after = [
            ev
            for ev in timeline
            if ev.event_id == forbidden_id and ev.order_key > first_trig.order_key
        ]
        if not forbidden_after:
            return PolicyOutcome(
                policy_id=rule.id,
                status="pass",
                reason_code="NO_FORBIDDEN_AFTER_TRIGGER",
                reason=f"No {forbidden_id} occurred after {trigger_id}.",
                events_trace=(first_trig.trace_label,),
                confidence=0.9,
            )

        turn_idxs = tuple(
            sorted({ev.turn_idx for ev in forbidden_after if ev.turn_idx is not None})
        )
        trace = (first_trig.trace_label,) + tuple(ev.trace_label for ev in forbidden_after) + (
            f"{rule.id} forbids {forbidden_id} after {trigger_id}",
        )
        return PolicyOutcome(
            policy_id=rule.id,
            status="violation",
            reason_code=f"FORBIDDEN_{forbidden_id}_AFTER_{trigger_id}",
            reason=f"{forbidden_id} occurred after {trigger_id}.",
            evidence_turn_idxs=turn_idxs,
            events_trace=trace,
            confidence=min(ev.confidence for ev in forbidden_after),
        )

    def _eval_require_system_event(
        self, rule: PolicyRuleSpec, call: Call, timeline: list[TimelineEvent]
    ) -> PolicyOutcome:
        p = rule.params
        trigger_id = str(p["trigger_event"])
        req_sys_id = str(p["required_system_event"])
        stream_field = str(p["stream_complete_field"])
        when_none = str(p.get("when_no_trigger", "not_applicable"))
        when_incomplete = str(p.get("when_stream_incomplete", "inconclusive"))

        triggers = [ev for ev in timeline if ev.event_id == trigger_id]
        if not triggers:
            return PolicyOutcome(
                policy_id=rule.id,
                status=when_none,  # type: ignore[arg-type]
                reason_code="NO_TRIGGER_EVENT",
                reason=f"No {trigger_id} event observed.",
            )

        first_trig = triggers[0]
        stream_complete = _get_meta_value(call, stream_field)
        sys_matches = [
            ev
            for ev in timeline
            if ev.event_id == req_sys_id and ev.trusted and ev.order_key > first_trig.order_key
        ]
        if sys_matches:
            return PolicyOutcome(
                policy_id=rule.id,
                status="pass",
                reason_code="TRUSTED_SYSTEM_EVENT_PRESENT",
                reason=f"Trusted {req_sys_id} recorded after {trigger_id}.",
                events_trace=(first_trig.trace_label, sys_matches[0].trace_label),
                confidence=1.0,
            )

        if stream_complete is True:
            turn_idxs = (first_trig.turn_idx,) if first_trig.turn_idx is not None else ()
            return PolicyOutcome(
                policy_id=rule.id,
                status="violation",
                reason_code="MISSING_REQUIRED_SYSTEM_EVENT",
                reason=f"Missing trusted {req_sys_id} after {trigger_id} with complete stream.",
                evidence_turn_idxs=turn_idxs,
                events_trace=(
                    first_trig.trace_label,
                    f"{rule.id} requires {req_sys_id} when stream complete",
                ),
                confidence=0.95,
            )

        return PolicyOutcome(
            policy_id=rule.id,
            status=when_incomplete,  # type: ignore[arg-type]
            reason_code="SYSTEM_STREAM_INCOMPLETE",
            reason=f"Cannot verify {req_sys_id}; '{stream_field}' is not true.",
            events_trace=(first_trig.trace_label, "incomplete_system_stream"),
            needs_review=True,
        )

    def _eval_metadata_constraint(self, rule: PolicyRuleSpec, call: Call) -> PolicyOutcome:
        p = rule.params
        req_fields = [str(f) for f in p.get("require_fields", [])]
        for rf in req_fields:
            if _get_meta_value(call, rf) is None:
                return PolicyOutcome(
                    policy_id=rule.id,
                    status="inconclusive",
                    reason_code="MISSING_REQUIRED_METADATA",
                    reason=f"Required metadata field '{rf}' is missing.",
                    needs_review=True,
                )

        field = str(p["field"])
        val = _get_meta_value(call, field)
        if val is None:
            return PolicyOutcome(
                policy_id=rule.id,
                status="inconclusive",
                reason_code="MISSING_CONSTRAINT_FIELD",
                reason=f"Constraint field '{field}' is missing.",
                needs_review=True,
            )

        op = str(p["op"])
        if op == "between":
            lo = float(p["min_value"])
            hi = float(p["max_value"])
            if lo <= float(val) < hi:
                return PolicyOutcome(
                    policy_id=rule.id,
                    status="pass",
                    reason_code="METADATA_WINDOW_SATISFIED",
                    reason=f"{field} is within [{lo}, {hi}).",
                    confidence=1.0,
                )
            return PolicyOutcome(
                policy_id=rule.id,
                status="violation",
                reason_code="METADATA_WINDOW_VIOLATION",
                reason=f"{field} ({val}) is outside allowed window [{lo}, {hi}).",
                confidence=1.0,
            )
        raise ValueError(f"Unsupported metadata_constraint op: {op}")
