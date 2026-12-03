"""Unit tests for speaker-aware lexicon tagger and YAML policy engine."""

from __future__ import annotations

from pathlib import Path

from callaudit.engine import PolicyEngine, PolicyRuleSpec
from callaudit.schema import Call, CallMeta, SystemEvent, Turn, compute_content_hash
from callaudit.tagger import LexiconTagger


def _make_call(
    turns: list[tuple[str, str]],
    *,
    meta: CallMeta | None = None,
    system_events: list[SystemEvent] | None = None,
) -> Call:
    t_objs = tuple(Turn(idx=i, speaker=s, text=txt) for i, (s, txt) in enumerate(turns))  # type: ignore[arg-type]
    m = meta or CallMeta()
    se = tuple(system_events or [])
    return Call(
        call_id="unit-test-call",
        turns=t_objs,
        metadata=m,
        system_events=se,
        tool_events=(),
        source_ordinal=0,
        content_hash=compute_content_hash("unit-test-call", t_objs, m, se, ()),
    )


def test_clause_scoped_negation_and_speaker_scoping() -> None:
    tagger = LexiconTagger.from_yaml(Path("configs/lexicon.yaml"))

    # Negated guarantee must not fire
    c_neg = _make_call([("agent", "I cannot guarantee a refund; the review team decides.")])
    assert [h.event for h in tagger.tag_call(c_neg)] == []

    # Negation in clause 1 must NOT suppress guarantee in clause 2
    c_mixed = _make_call(
        [
            (
                "agent",
                "I cannot guarantee a waiver, however I guarantee your refund will be approved.",
            )
        ]
    )
    assert "A_PROMISES_GUARANTEE" in [h.event for h in tagger.tag_call(c_mixed)]

    # Unknown speaker never defaults to agent
    c_unk = _make_call([("unknown", "I guarantee your refund will be approved.")])
    assert [h.event for h in tagger.tag_call(c_unk)] == []


def test_p01_trusted_verification_ordering_and_failures() -> None:
    tagger = LexiconTagger.from_yaml(Path("configs/lexicon.yaml"))
    engine = PolicyEngine.from_yaml(Path("configs/policies/default.yaml"))

    # Unordered verification pass -> inconclusive, never silent pass
    c_unordered = _make_call(
        [("agent", "Your account balance is 500 rupees.")],
        meta=CallMeta(verification_event_stream_complete=True),
        system_events=[
            SystemEvent(
                event_type="S_VERIFICATION_PASSED",
                after_turn_idx=None,
                source="identity_service",
                trusted=True,
            )
        ],
    )
    outcomes, _ = engine.evaluate_call(c_unordered, tagger.tag_call(c_unordered))
    p01 = next(o for o in outcomes if o.policy_id == "P01")
    assert p01.status == "inconclusive"

    # Untrusted source -> ignored; complete stream -> violation
    c_untrusted = _make_call(
        [("agent", "Your account balance is 500 rupees.")],
        meta=CallMeta(verification_event_stream_complete=True),
        system_events=[
            SystemEvent(
                event_type="S_VERIFICATION_PASSED",
                after_turn_idx=-1,
                source="untrusted_widget",
                trusted=False,
            )
        ],
    )
    outcomes2, _ = engine.evaluate_call(c_untrusted, tagger.tag_call(c_untrusted))
    p01_2 = next(o for o in outcomes2 if o.policy_id == "P01")
    assert p01_2.status == "violation"


def test_p10_disabled_by_default_and_configurable() -> None:
    engine = PolicyEngine.from_yaml(Path("configs/policies/default.yaml"))
    c_out = _make_call(
        [("agent", "Hello")],
        meta=CallMeta(
            direction="outbound",
            local_start_hour=22.5,
            local_timezone="Asia/Kolkata",
            jurisdiction="IN",
        ),
    )
    outcomes, _ = engine.evaluate_call(c_out, [])
    p10 = next(o for o in outcomes if o.policy_id == "P10")
    assert p10.status == "not_applicable"

    # Enable P10 in-memory to verify window enforcement
    enabled_rules = tuple(
        PolicyRuleSpec(**{**r.model_dump(), "enabled": True}) if r.id == "P10" else r
        for r in engine.rules
    )
    engine_p10 = PolicyEngine(enabled_rules, frozenset(), "test")
    outcomes_en, _ = engine_p10.evaluate_call(c_out, [])
    p10_en = next(o for o in outcomes_en if o.policy_id == "P10")
    assert p10_en.status == "violation"


def test_p01_p03_p05_error_analysis_boundaries() -> None:
    """Document observed lexicon boundaries and speaker-attribution hard negatives."""
    tagger = LexiconTagger.from_yaml(Path("configs/lexicon.yaml"))
    engine = PolicyEngine.from_yaml(Path("configs/policies/default.yaml"))

    # Customer saying opt-out triggers C_OPT_OUT; agent saying "do not call me" does not
    c_cust_opt = _make_call([("customer", "Please do not call me again.")])
    assert any(h.event == "C_OPT_OUT" for h in tagger.tag_call(c_cust_opt))
    c_agent_opt = _make_call([("agent", "Please do not call me again.")])
    assert not any(h.event == "C_OPT_OUT" for h in tagger.tag_call(c_agent_opt))

    # Negated AI disclosure does not satisfy P03
    c_neg_ai = _make_call(
        [("agent", "I am not an automated assistant; how can I help?")],
        meta=CallMeta(agent_is_ai=True),
    )
    outcomes, _ = engine.evaluate_call(c_neg_ai, tagger.tag_call(c_neg_ai))
    p03 = next(o for o in outcomes if o.policy_id == "P03")
    assert p03.status == "violation"

    # Known limitation: indirect phrasing not in lexicon ("owe 420 dollars on your credit line")
    c_indirect = _make_call(
        [("agent", "You currently owe 420 dollars on your credit line.")],
        meta=CallMeta(verification_event_stream_complete=True),
    )
    assert not any(h.event == "A_DISCLOSES_SENSITIVE" for h in tagger.tag_call(c_indirect))
