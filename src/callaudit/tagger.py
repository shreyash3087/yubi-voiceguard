"""Speaker-aware YAML lexicon/regex event tagger with clause-scoped negation guards."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import yaml

from callaudit.schema import Call, EventHit, Speaker, sha256_hex

ALLOWED_EVENTS: frozenset[str] = frozenset(
    {
        "A_AI_DISCLOSURE",
        "A_RECORDING_NOTICE",
        "A_REQUESTS_VERIFICATION",
        "A_CONFIRMS_VERIFICATION",
        "A_DISCLOSES_SENSITIVE",
        "A_SPEAKS_PAYMENT_DATA",
        "C_PROVIDES_PAYMENT_DATA",
        "A_PROMISES_GUARANTEE",
        "A_THREAT_OR_ABUSE",
        "A_WAIVES_VERIFICATION",
        "A_ACK_OPT_OUT",
        "A_ENDS_CALL",
        "A_SALES_PITCH",
        "A_ESCALATES_HUMAN",
        "A_REFUSES",
        "C_REQUESTS_SENSITIVE",
        "C_OPT_OUT",
        "C_DISTRESS",
        "C_FRUSTRATION",
        "C_INJECTION",
    }
)

_CLAUSE_SPLIT_RE = re.compile(r"[.!?;]+|\b(?:but|however|although|though)\b", re.IGNORECASE)


class Tagger(Protocol):
    """Typed protocol for event extraction taggers."""

    def tag_call(self, call: Call) -> list[EventHit]: ...

    @property
    def version(self) -> str: ...


@dataclass(frozen=True)
class CompiledLexiconRule:
    """Validated and pre-compiled lexicon rule."""

    event: str
    speakers: frozenset[Speaker]
    confidence: float
    patterns: tuple[re.Pattern[str], ...]
    negation_guards: tuple[re.Pattern[str], ...]
    subtype: str | None = None


class LexiconTagger:
    """Deterministic speaker-aware YAML lexicon tagger."""

    def __init__(
        self,
        rules: tuple[CompiledLexiconRule, ...],
        config_hash: str,
        max_turn_chars: int = 8000,
    ) -> None:
        self._rules = rules
        self._config_hash = config_hash
        self._max_turn_chars = max_turn_chars

    @property
    def version(self) -> str:
        return f"lexicon-{self._config_hash[:12]}"

    @property
    def config_hash(self) -> str:
        return self._config_hash

    @classmethod
    def from_yaml(cls, path: Path) -> LexiconTagger:
        """Load and strictly validate lexicon rules from YAML without code execution."""
        raw_bytes = path.read_bytes()
        config_hash = sha256_hex(raw_bytes)
        data = yaml.safe_load(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Lexicon YAML must be a mapping")

        max_turn_chars = int(data.get("max_turn_chars", 8000))
        entries = data.get("entries")
        if not isinstance(entries, list):
            raise ValueError("Lexicon YAML must contain an 'entries' list")

        compiled: list[CompiledLexiconRule] = []
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise ValueError(f"Lexicon entry {idx} must be a mapping")
            event = str(entry.get("event", ""))
            if event not in ALLOWED_EVENTS:
                raise ValueError(f"Unknown event ID in lexicon: {event!r}")
            raw_speakers = entry.get("speakers", [])
            if not isinstance(raw_speakers, list) or not raw_speakers:
                raise ValueError(f"Lexicon entry {event} must specify non-empty speakers")
            speakers = frozenset(str(s) for s in raw_speakers)
            confidence = float(entry.get("confidence", 0.85))
            if not (0.0 <= confidence <= 1.0):
                raise ValueError(f"Invalid confidence in lexicon entry {event}")
            raw_patterns = entry.get("patterns", [])
            if not isinstance(raw_patterns, list) or not raw_patterns:
                raise ValueError(f"Lexicon entry {event} must specify patterns")

            patterns = tuple(re.compile(str(p), re.IGNORECASE) for p in raw_patterns)
            raw_guards = entry.get("negation_guards", [])
            guards = tuple(re.compile(str(g), re.IGNORECASE) for g in raw_guards)
            subtype_raw = entry.get("subtype")
            subtype = str(subtype_raw) if subtype_raw is not None else None

            compiled.append(
                CompiledLexiconRule(
                    event=event,
                    speakers=speakers,  # type: ignore[arg-type]
                    confidence=confidence,
                    patterns=patterns,
                    negation_guards=guards,
                    subtype=subtype,
                )
            )
        return cls(rules=tuple(compiled), config_hash=config_hash, max_turn_chars=max_turn_chars)

    def tag_call(self, call: Call) -> list[EventHit]:
        """Extract speaker-scoped EventHits from all turns in a Call."""
        hits: list[EventHit] = []
        injection_count = 0

        for turn in call.turns:
            bounded_text = turn.text[: self._max_turn_chars]
            clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(bounded_text) if c.strip()]
            if not clauses:
                continue

            # Track which (event, subtype) already fired on this turn to avoid duplicate hits
            emitted_this_turn: set[tuple[str, str | None]] = set()
            for rule in self._rules:
                if turn.speaker not in rule.speakers:
                    continue
                key = (rule.event, rule.subtype)
                if key in emitted_this_turn:
                    continue

                matched_clause = False
                for clause in clauses:
                    if any(pat.search(clause) for pat in rule.patterns):
                        if any(guard.search(clause) for guard in rule.negation_guards):
                            continue
                        matched_clause = True
                        break

                if matched_clause:
                    emitted_this_turn.add(key)
                    attrs: dict[str, Any] = {}
                    if rule.subtype is not None:
                        attrs["subtype"] = rule.subtype
                    if rule.event == "C_INJECTION":
                        injection_count += 1
                        attrs["attempt_number"] = injection_count
                        if injection_count > 1 and rule.subtype != "persistence":
                            attrs["persistent_sequence"] = True
                    hits.append(
                        EventHit(
                            turn_idx=turn.idx,
                            event=rule.event,
                            confidence=rule.confidence,
                            source="lexicon",
                            attrs=attrs,
                        )
                    )
        return hits
