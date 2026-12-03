"""Unified canonical benchmark schema wrapping callaudit.schema.Call."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from callaudit.schema import Call, PolicyStatus

DataClassification = Literal["real", "synthetic", "role-played", "generated"]
GoldLabelStatus = Literal["gold", "partial_gold", "unlabelled", "synthetic_gold"]


class EvidenceSpan(BaseModel):
    """Evidence turn and optional character span for a mapped or original annotation."""

    model_config = ConfigDict(frozen=True)

    policy_id: str | None = None
    original_field: str | None = None
    turn_idx: int
    char_start: int | None = None
    char_end: int | None = None
    rationale: str = ""


class UnifiedRecord(BaseModel):
    """Canonical normalized benchmark record preserving full source provenance."""

    model_config = ConfigDict(frozen=True)

    canonical_call_id: str
    dataset_name: str
    original_record_id: str
    source_url: str
    dataset_version: str
    licence: str
    data_classification: DataClassification
    language: str = "en"
    domain: str = "generic"
    original_split: str = "unknown"
    call: Call
    original_annotations: dict[str, Any] = Field(default_factory=dict)
    mapped_policy_annotations: dict[str, PolicyStatus] = Field(default_factory=dict)
    annotation_provenance: str = ""
    gold_label_status: GoldLabelStatus = "unlabelled"
    evidence_spans: tuple[EvidenceSpan, ...] = ()
    scenario_family: str | None = None
    parent_call_id: str | None = None
