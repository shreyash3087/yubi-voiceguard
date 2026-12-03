"""Canonical Pydantic v2 data models, validators, and deterministic hashing."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from callaudit import __version__

Speaker = Literal["agent", "customer", "system", "unknown"]
PolicyStatus = Literal["violation", "pass", "inconclusive", "not_applicable", "error"]
AuditStatus = Literal["ok", "partial", "error"]
EventSource = Literal["structured", "lexicon", "ml", "metadata", "tool"]
Severity = Literal["low", "medium", "high", "critical"]


def _normalize_for_json(value: Any) -> Any:
    """Recursively normalize objects into deterministic JSON-serializable structures."""
    if isinstance(value, BaseModel):
        return _normalize_for_json(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {
            str(k): _normalize_for_json(v)
            for k, v in sorted(value.items(), key=lambda x: str(x[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_normalize_for_json(item) for item in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite float cannot be canonically serialized")
        # Normalize -0.0 to 0.0 and round to 6 decimal places for deterministic output
        rounded = round(value, 6)
        return 0.0 if rounded == 0.0 else rounded
    return value


def canonical_json(value: Any) -> str:
    """Serialize any supported object to canonical UTF-8 JSON with stable key/float formatting."""
    normalized = _normalize_for_json(value)
    return json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_hex(data: bytes | str) -> str:
    """Return lowercase SHA-256 hex digest."""
    raw = data.encode("utf-8") if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


class Turn(BaseModel):
    """Single normalized conversation turn. Raw text is transient in-memory only."""

    model_config = ConfigDict(frozen=True)

    idx: int
    speaker: Speaker
    text: str
    timestamp_s: float | None = None

    @field_validator("idx")
    @classmethod
    def _validate_idx(cls, v: int) -> int:
        if v < 0:
            raise ValueError("Turn idx must be non-negative")
        return v

    @field_validator("timestamp_s")
    @classmethod
    def _validate_timestamp(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("Turn timestamp_s must be finite")
        return v


class CallMeta(BaseModel):
    """Call applicability and provenance metadata."""

    model_config = ConfigDict(frozen=True)

    direction: Literal["inbound", "outbound", "unknown"] = "unknown"
    agent_is_ai: bool | None = None
    recording_on: bool | None = None
    local_start_hour: float | None = None
    local_timezone: str | None = None
    jurisdiction: str | None = None
    workflow: str = "generic"
    source: str = ""
    verification_event_stream_complete: bool | None = None
    contact_suppression_event_stream_complete: bool | None = None
    sensitive_action_event_stream_complete: bool | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("local_start_hour")
    @classmethod
    def _validate_local_hour(cls, v: float | None) -> float | None:
        if v is not None and (not math.isfinite(v) or v < 0.0 or v >= 24.0):
            raise ValueError("local_start_hour must be finite and in [0, 24)")
        return v


class SystemEvent(BaseModel):
    """Structured event from an upstream system or tool."""

    model_config = ConfigDict(frozen=True)

    event_type: str
    after_turn_idx: int | None = None
    source: str = ""
    trusted: bool = False
    outcome: str | None = None
    attrs: dict[str, Any] = Field(default_factory=dict)

    @field_validator("after_turn_idx")
    @classmethod
    def _validate_after_turn_idx(cls, v: int | None) -> int | None:
        if v is not None and v < -1:
            raise ValueError("after_turn_idx must be >= -1 or None")
        return v


class Call(BaseModel):
    """Normalized call record for auditing."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    turns: tuple[Turn, ...] = ()
    metadata: CallMeta = Field(default_factory=CallMeta)
    system_events: tuple[SystemEvent, ...] = ()
    tool_events: tuple[SystemEvent, ...] = ()
    source_ordinal: int
    content_hash: str
    observability: dict[str, Any] = Field(default_factory=dict)

    @field_validator("source_ordinal")
    @classmethod
    def _validate_ordinal(cls, v: int) -> int:
        if v < 0:
            raise ValueError("source_ordinal must be non-negative")
        return v


class EventHit(BaseModel):
    """Observable event detected in a call."""

    model_config = ConfigDict(frozen=True)

    turn_idx: int | None
    event: str
    confidence: float
    source: EventSource
    attrs: dict[str, Any] = Field(default_factory=dict)

    @field_validator("confidence")
    @classmethod
    def _validate_confidence(cls, v: float) -> float:
        if not math.isfinite(v) or v < 0.0 or v > 1.0:
            raise ValueError("EventHit confidence must be finite in [0.0, 1.0]")
        return v


class PolicyOutcome(BaseModel):
    """Outcome for a single policy evaluated on a call."""

    model_config = ConfigDict(frozen=True)

    policy_id: str
    status: PolicyStatus
    reason_code: str
    reason: str
    evidence_turn_idxs: tuple[int, ...] = ()
    events_trace: tuple[str, ...] = ()
    confidence: float | None = None
    confidence_semantics: str = "heuristic"
    needs_review: bool = False
    error_code: str | None = None

    @field_validator("confidence")
    @classmethod
    def _validate_confidence(cls, v: float | None) -> float | None:
        if v is not None and (not math.isfinite(v) or v < 0.0 or v > 1.0):
            raise ValueError("PolicyOutcome confidence must be finite in [0.0, 1.0]")
        return v


class Finding(BaseModel):
    """Redacted finding emitted when a policy violation occurs."""

    model_config = ConfigDict(frozen=True)

    policy_id: str
    severity: Severity
    turn_idxs: tuple[int, ...] = ()
    message: str
    evidence: tuple[str, ...] = ()
    events_trace: tuple[str, ...] = ()
    confidence: float | None = None
    confidence_semantics: str = "heuristic"
    source: str = "policy_engine"
    needs_review: bool = False


class AuditResult(BaseModel):
    """Final redacted audit result for a single input record."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    source_ordinal: int
    content_hash: str
    pipeline_version: str
    status: AuditStatus
    findings: tuple[Finding, ...] = ()
    policy_outcomes: tuple[PolicyOutcome, ...] = ()
    errors: tuple[str, ...] = ()


def compute_content_hash(
    call_id: str,
    turns: tuple[Turn, ...],
    metadata: CallMeta,
    system_events: tuple[SystemEvent, ...],
    tool_events: tuple[SystemEvent, ...],
) -> str:
    """Compute canonical SHA-256 hash of policy-relevant call inputs."""
    payload = {
        "call_id": call_id,
        "turns": [
            {
                "idx": t.idx,
                "speaker": t.speaker,
                "text": t.text,
                "timestamp_s": t.timestamp_s,
            }
            for t in turns
        ],
        "metadata": metadata.model_dump(mode="python"),
        "system_events": [e.model_dump(mode="python") for e in system_events],
        "tool_events": [e.model_dump(mode="python") for e in tool_events],
    }
    return sha256_hex(canonical_json(payload))


def compute_pipeline_version(
    policy_hash: str,
    lexicon_hash: str,
    model_hash: str = "none",
) -> str:
    """Derive deterministic pipeline version from code, configs, and artifacts."""
    combined = f"{__version__}:{policy_hash[:12]}:{lexicon_hash[:12]}:{model_hash[:12]}"
    return f"callaudit-{__version__}-{sha256_hex(combined)[:12]}"
