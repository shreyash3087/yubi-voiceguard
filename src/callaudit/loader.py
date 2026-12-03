"""Streaming JSONL loader with strict normalization and fault isolation."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from callaudit.schema import (
    Call,
    CallMeta,
    Speaker,
    SystemEvent,
    Turn,
    compute_content_hash,
    sha256_hex,
)

VALID_SPEAKERS: frozenset[str] = frozenset({"agent", "customer", "system", "unknown"})


@dataclass(frozen=True)
class LoadedRecord:
    """Result of streaming one JSONL line: either a normalized Call or a safe error."""

    source_ordinal: int
    call_id: str
    raw_hash: str
    call: Call | None
    error_code: str | None


def _reject_non_finite_constant(val: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {val}")


def _normalize_speaker(raw: Any) -> Speaker:
    if isinstance(raw, str):
        cleaned = raw.strip().lower()
        if cleaned in VALID_SPEAKERS:
            return cleaned  # type: ignore[return-value]
    return "unknown"


def _normalize_turns(raw_turns: Any) -> tuple[Turn, ...]:
    if not isinstance(raw_turns, list):
        raise ValueError("INVALID_TURNS_TYPE")
    turns: list[Turn] = []
    for idx, item in enumerate(raw_turns):
        if not isinstance(item, dict):
            raise ValueError("INVALID_TURN_ITEM")
        speaker = _normalize_speaker(item.get("speaker"))
        text_raw = item.get("text")
        if text_raw is None:
            text = ""
        elif isinstance(text_raw, str):
            text = text_raw
        else:
            text = str(text_raw)
        ts_raw = item.get("timestamp_s")
        ts: float | None = None
        if ts_raw is not None:
            ts = float(ts_raw)
            if not math.isfinite(ts):
                raise ValueError("NON_FINITE_TIMESTAMP")
        turns.append(Turn(idx=idx, speaker=speaker, text=text, timestamp_s=ts))
    return tuple(turns)


def _normalize_metadata(raw_meta: Any) -> CallMeta:
    if raw_meta is None:
        return CallMeta()
    if not isinstance(raw_meta, dict):
        raise ValueError("INVALID_METADATA_TYPE")
    known_keys = set(CallMeta.model_fields.keys()) - {"extra"}
    kwargs: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for k, v in raw_meta.items():
        if k in known_keys:
            kwargs[k] = v
        elif k == "extra" and isinstance(v, dict):
            extra.update(v)
        else:
            extra[str(k)] = v
    if "direction" in kwargs and kwargs["direction"] not in ("inbound", "outbound", "unknown"):
        kwargs["direction"] = "unknown"
    kwargs["extra"] = extra
    return CallMeta(**kwargs)


def _normalize_events(raw_events: Any) -> tuple[SystemEvent, ...]:
    if raw_events is None:
        return ()
    if not isinstance(raw_events, list):
        raise ValueError("INVALID_EVENTS_TYPE")
    events: list[SystemEvent] = []
    for item in raw_events:
        if not isinstance(item, dict):
            raise ValueError("INVALID_EVENT_ITEM")
        event_type = item.get("event_type")
        if not isinstance(event_type, str) or not event_type.strip():
            raise ValueError("MISSING_EVENT_TYPE")
        events.append(
            SystemEvent(
                event_type=event_type.strip(),
                after_turn_idx=item.get("after_turn_idx"),
                source=str(item.get("source") or ""),
                trusted=bool(item.get("trusted", False)),
                outcome=str(item["outcome"]) if item.get("outcome") is not None else None,
                attrs=dict(item.get("attrs") or {}),
            )
        )
    return tuple(events)


def parse_jsonl_line(raw_bytes: bytes, source_ordinal: int) -> LoadedRecord:
    """Parse and normalize a single JSONL line without leaking raw content on error."""
    raw_hash = sha256_hex(raw_bytes)
    fallback_id = f"malformed-line-{source_ordinal + 1}-{raw_hash[:8]}"

    stripped = raw_bytes.strip()
    if not stripped:
        return LoadedRecord(
            source_ordinal=source_ordinal,
            call_id=fallback_id,
            raw_hash=raw_hash,
            call=None,
            error_code="EMPTY_LINE",
        )

    try:
        text = stripped.decode("utf-8")
    except UnicodeDecodeError:
        return LoadedRecord(
            source_ordinal=source_ordinal,
            call_id=fallback_id,
            raw_hash=raw_hash,
            call=None,
            error_code="INVALID_UTF8",
        )

    try:
        obj = json.loads(text, parse_constant=_reject_non_finite_constant)
    except (json.JSONDecodeError, ValueError):
        return LoadedRecord(
            source_ordinal=source_ordinal,
            call_id=fallback_id,
            raw_hash=raw_hash,
            call=None,
            error_code="INVALID_JSON",
        )

    if not isinstance(obj, dict):
        return LoadedRecord(
            source_ordinal=source_ordinal,
            call_id=fallback_id,
            raw_hash=raw_hash,
            call=None,
            error_code="NOT_JSON_OBJECT",
        )

    raw_call_id = obj.get("call_id")
    call_id = (
        raw_call_id.strip()
        if isinstance(raw_call_id, str) and raw_call_id.strip()
        else fallback_id
    )

    try:
        turns = _normalize_turns(obj.get("turns"))
        metadata = _normalize_metadata(obj.get("metadata"))
        system_events = _normalize_events(obj.get("system_events"))
        tool_events = _normalize_events(obj.get("tool_events"))
        obs_raw = obj.get("observability")
        observability = dict(obs_raw) if isinstance(obs_raw, dict) else {}
        content_hash = compute_content_hash(
            call_id=call_id,
            turns=turns,
            metadata=metadata,
            system_events=system_events,
            tool_events=tool_events,
        )
        call = Call(
            call_id=call_id,
            turns=turns,
            metadata=metadata,
            system_events=system_events,
            tool_events=tool_events,
            source_ordinal=source_ordinal,
            content_hash=content_hash,
            observability=observability,
        )
        return LoadedRecord(
            source_ordinal=source_ordinal,
            call_id=call_id,
            raw_hash=raw_hash,
            call=call,
            error_code=None,
        )
    except (ValidationError, ValueError, TypeError) as exc:
        code = "SCHEMA_VALIDATION_ERROR"
        msg = str(exc)
        for known in (
            "INVALID_TURNS_TYPE",
            "INVALID_TURN_ITEM",
            "NON_FINITE_TIMESTAMP",
            "INVALID_METADATA_TYPE",
            "INVALID_EVENTS_TYPE",
            "INVALID_EVENT_ITEM",
            "MISSING_EVENT_TYPE",
        ):
            if known in msg:
                code = known
                break
        return LoadedRecord(
            source_ordinal=source_ordinal,
            call_id=call_id,
            raw_hash=raw_hash,
            call=None,
            error_code=code,
        )


def stream_jsonl(path: Path) -> Iterator[LoadedRecord]:
    """Stream JSONL records from disk one line at a time."""
    with path.open("rb") as f:
        for ordinal, raw_line in enumerate(f):
            yield parse_jsonl_line(raw_line, ordinal)
