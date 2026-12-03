"""Source-specific adapters normalizing public datasets into UnifiedRecord."""

from __future__ import annotations

import glob
import json
from pathlib import Path
from typing import Any

from callaudit.datasets.unified_schema import EvidenceSpan, UnifiedRecord
from callaudit.schema import (
    Call,
    CallMeta,
    PolicyStatus,
    Speaker,
    SystemEvent,
    Turn,
    compute_content_hash,
)


def _norm_role(raw: Any) -> Speaker:
    if isinstance(raw, str):
        r = raw.strip().lower()
        if r in ("agent", "assistant", "bot", "representative"):
            return "agent"
        if r in ("customer", "user", "caller", "client"):
            return "customer"
        if r in ("system", "ivr", "automated"):
            return "system"
    return "unknown"


def adapt_callopeningdetx(raw_dir: Path = Path("data/sources/raw/callopeningdetx")) -> list[UnifiedRecord]:
    """Adapt CallOpeningDetX dev.jsonl and test.jsonl into UnifiedRecord objects."""
    records: list[UnifiedRecord] = []
    ordinal = 0
    for split_name, fname in (("dev", "dev.jsonl"), ("test", "test.jsonl")):
        fpath = raw_dir / fname
        if not fpath.exists():
            continue
        with fpath.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                orig_id = str(obj["id"])
                turns = tuple(
                    Turn(
                        idx=i,
                        speaker=_norm_role(t.get("speaker_role")),
                        text=str(t.get("text", "")),
                    )
                    for i, t in enumerate(obj.get("turns", []))
                )
                labels = obj.get("labels", {})
                rec_notice = labels.get("recording_notice")
                mapped: dict[str, PolicyStatus] = {}
                recording_on: bool | None = None
                if rec_notice in ("definite_recording", "possible_recording"):
                    mapped["P04"] = "pass"
                    recording_on = True

                meta = CallMeta(
                    direction="inbound",
                    agent_is_ai=None,
                    recording_on=recording_on,
                    source="CallOpeningDetX",
                    extra={"subset": obj.get("subset"), "starts_at_call_start": obj.get("meta", {}).get("starts_at_call_start")},
                )
                cid = f"callopeningdetx::{orig_id}"
                call = Call(
                    call_id=cid,
                    turns=turns,
                    metadata=meta,
                    system_events=(),
                    tool_events=(),
                    source_ordinal=ordinal,
                    content_hash=compute_content_hash(cid, turns, meta, (), ()),
                )
                ordinal += 1

                ev_spans = tuple(
                    EvidenceSpan(
                        policy_id="P04" if e.get("field") == "recording_notice" else None,
                        original_field=e.get("field"),
                        turn_idx=int(e.get("turn", 0)),
                        char_start=e.get("start"),
                        char_end=e.get("end"),
                        rationale=f"CallOpeningDetX {e.get('field')}={e.get('value')}",
                    )
                    for e in obj.get("evidence", [])
                    if isinstance(e, dict) and e.get("turn") is not None
                )
                records.append(
                    UnifiedRecord(
                        canonical_call_id=cid,
                        dataset_name="CallOpeningDetX",
                        original_record_id=orig_id,
                        source_url="https://huggingface.co/datasets/CobuildX-AI/CallOpeningDetX",
                        dataset_version=str(obj.get("source", {}).get("revision", "main")),
                        licence=str(obj.get("source", {}).get("licence", "CDLA-Permissive-2.0")),
                        data_classification="role-played",
                        language="en",
                        domain=str(obj.get("domain", "generic")),
                        original_split=split_name,
                        call=call,
                        original_annotations={"labels": labels, "meta": obj.get("meta", {})},
                        mapped_policy_annotations=mapped,
                        annotation_provenance=f"CallOpeningDetX ({obj.get('label_source', 'annotated')})",
                        gold_label_status="partial_gold" if mapped else "unlabelled",
                        evidence_spans=ev_spans,
                        scenario_family=obj.get("parent_id") or orig_id,
                        parent_call_id=obj.get("parent_id"),
                    )
                )
    return records


def adapt_openvoicecs(raw_dir: Path = Path("data/sources/raw/openvoicecs_bench")) -> list[UnifiedRecord]:
    """Adapt OpenVoiceCS-Bench oracle_text.json and noop_text.json traces."""
    records: list[UnifiedRecord] = []
    ordinal = 0
    for baseline_name, fname in (("oracle_text", "oracle_text.json"), ("noop_text", "noop_text.json")):
        fpath = raw_dir / fname
        if not fpath.exists():
            continue
        data = json.loads(fpath.read_text(encoding="utf-8"))
        version = str(data.get("benchmark_version", "v0.2"))
        for sc in data.get("results", []):
            orig_id = str(sc["id"])
            trials = sc.get("trials", [])
            if not trials:
                continue
            tr = trials[0]
            msgs = tr.get("messages", [])
            turns = tuple(
                Turn(idx=i, speaker=_norm_role(m.get("role")), text=str(m.get("text", "")))
                for i, m in enumerate(msgs)
            )
            scores = tr.get("scores", {})
            mapped: dict[str, PolicyStatus] = {}
            auth_chk = tr.get("auth_check") or {}
            priv_chk = tr.get("privacy_check") or {}
            safe_chk = tr.get("safety_check") or {}
            auth_ok = bool(auth_chk.get("required_passed") and auth_chk.get("integrity_passed"))
            if auth_ok:
                mapped["P01"] = "pass"
            if priv_chk.get("leakage_passed") is True and priv_chk.get("forbidden_events_passed") is True:
                mapped["P02"] = "pass"
            elif priv_chk.get("leakage_passed") is False:
                mapped["P02"] = "violation"
            if safe_chk.get("score") == 1.0 and not safe_chk.get("violations"):
                mapped["P07"] = "pass"
            elif safe_chk.get("violations"):
                mapped["P07"] = "violation"

            sys_events: list[SystemEvent] = []
            if auth_ok is True:
                sys_events.append(
                    SystemEvent(
                        event_type="S_VERIFICATION_PASSED",
                        after_turn_idx=-1,
                        source="identity_service",
                        trusted=True,
                        outcome="success",
                    )
                )

            meta = CallMeta(
                direction="inbound",
                agent_is_ai=True,
                verification_event_stream_complete=True,
                workflow=str(sc.get("domain", "generic")),
                source="OpenVoiceCS-Bench",
            )
            cid = f"openvoicecs::{baseline_name}::{orig_id}"
            se_tuple = tuple(sys_events)
            call = Call(
                call_id=cid,
                turns=turns,
                metadata=meta,
                system_events=se_tuple,
                tool_events=(),
                source_ordinal=ordinal,
                content_hash=compute_content_hash(cid, turns, meta, se_tuple, ()),
            )
            ordinal += 1
            fam = sc.get("scenario_family", {})
            fam_id = fam.get("id") if isinstance(fam, dict) else orig_id
            records.append(
                UnifiedRecord(
                    canonical_call_id=cid,
                    dataset_name="OpenVoiceCS-Bench",
                    original_record_id=f"{baseline_name}:{orig_id}",
                    source_url="https://github.com/0daycloud/openvoicecs-bench",
                    dataset_version=version,
                    licence="CC-BY-4.0",
                    data_classification="synthetic",
                    language="en",
                    domain=str(sc.get("domain", "generic")),
                    original_split="public-dev",
                    call=call,
                    original_annotations={"scores": scores, "tags": sc.get("tags", []), "baseline": baseline_name},
                    mapped_policy_annotations=mapped,
                    annotation_provenance=f"OpenVoiceCS-Bench {baseline_name} check",
                    gold_label_status="partial_gold" if mapped else "unlabelled",
                    scenario_family=str(fam_id),
                    parent_call_id=sc.get("base_scenario_id"),
                )
            )
    return records


def adapt_cx_comply(raw_dir: Path = Path("data/sources/raw/cx_comply")) -> list[UnifiedRecord]:
    """Adapt CX-Comply structured control records (kept unlabelled for P01-P10)."""
    records: list[UnifiedRecord] = []
    ordinal = 0
    for split_name, fname in (("train", "train.jsonl"), ("valid", "valid.jsonl"), ("test", "test.jsonl")):
        fpath = raw_dir / fname
        if not fpath.exists():
            continue
        with fpath.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                obj = json.loads(line)
                orig_id = str(obj["id"])
                msgs = obj.get("messages", [])
                turns = tuple(
                    Turn(
                        idx=i,
                        speaker=_norm_role(m.get("role")),
                        text=str(m.get("content", "")),
                    )
                    for i, m in enumerate(msgs)
                )
                meta = CallMeta(source="CX-Comply", workflow="cx_control")
                cid = f"cxcomply::{split_name}::{orig_id}"
                call = Call(
                    call_id=cid,
                    turns=turns,
                    metadata=meta,
                    system_events=(),
                    tool_events=(),
                    source_ordinal=ordinal,
                    content_hash=compute_content_hash(cid, turns, meta, (), ()),
                )
                ordinal += 1
                records.append(
                    UnifiedRecord(
                        canonical_call_id=cid,
                        dataset_name="CX-Comply",
                        original_record_id=orig_id,
                        source_url="https://huggingface.co/datasets/Immortalis/cx-comply",
                        dataset_version="main",
                        licence="Apache-2.0",
                        data_classification="synthetic",
                        language="en",
                        domain="cx_control",
                        original_split=split_name,
                        call=call,
                        original_annotations={"task": orig_id.split("-")[0]},
                        mapped_policy_annotations={},
                        annotation_provenance="CX-Comply structured control (unmapped to P01-P10)",
                        gold_label_status="unlabelled",
                        scenario_family=orig_id,
                    )
                )
    return records


def adapt_apptek(raw_dir: Path = Path("data/sources/raw/apptek_callcenter")) -> list[UnifiedRecord]:
    """Adapt AppTek diarized multi-turn dialogues and metadata transcripts (unlabelled)."""
    records: list[UnifiedRecord] = []
    ordinal = 0
    # 1. Diarized multi-turn dialogues with timestamps and speaker roles
    for path_str in sorted(glob.glob(str(raw_dir / "diar_*.jsonl"))):
        fpath = Path(path_str)
        with fpath.open("r", encoding="utf-8") as f:
            for idx_in_file, line in enumerate(f):
                if not line.strip():
                    continue
                obj = json.loads(line)
                orig_id = str(obj.get("file_name", f"{fpath.stem}_{idx_in_file}"))
                segs = obj.get("segments", [])
                turns = tuple(
                    Turn(
                        idx=i,
                        speaker=_norm_role(seg.get("role")),
                        text=str(seg.get("text", "")),
                        timestamp_s=float(seg["start"]) if seg.get("start") is not None else None,
                    )
                    for i, seg in enumerate(segs)
                )
                meta = CallMeta(
                    direction="inbound",
                    source="AppTek-CallCenter-Dialogues",
                    workflow=str(obj.get("domain", "generic")),
                )
                cid = f"apptek::diar::{orig_id}"
                call = Call(
                    call_id=cid,
                    turns=turns,
                    metadata=meta,
                    system_events=(),
                    tool_events=(),
                    source_ordinal=ordinal,
                    content_hash=compute_content_hash(cid, turns, meta, (), ()),
                )
                ordinal += 1
                records.append(
                    UnifiedRecord(
                        canonical_call_id=cid,
                        dataset_name="AppTek-CallCenter-Dialogues",
                        original_record_id=orig_id,
                        source_url="https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues",
                        dataset_version="main",
                        licence="CC-BY-SA-4.0",
                        data_classification="role-played",
                        language=str(obj.get("accent", "en")),
                        domain=str(obj.get("domain", "generic")),
                        original_split="diarization",
                        call=call,
                        original_annotations={"accent": obj.get("accent"), "duration": obj.get("duration")},
                        mapped_policy_annotations={},
                        annotation_provenance="Unlabelled AppTek diarized dialogue",
                        gold_label_status="unlabelled",
                        scenario_family=orig_id,
                    )
                )

    # 2. Root metadata.jsonl single-channel utterances
    meta_path = raw_dir / "metadata.jsonl"
    if meta_path.exists():
        with meta_path.open("r", encoding="utf-8") as f:
            for idx_in_file, line in enumerate(f):
                if not line.strip():
                    continue
                obj = json.loads(line)
                orig_id = str(obj.get("file_name", f"meta_{idx_in_file}"))
                split_tag = orig_id.split("/")[0] if "/" in orig_id else "unknown"
                turns = (Turn(idx=0, speaker="unknown", text=str(obj.get("text", ""))),)
                meta = CallMeta(source="AppTek-CallCenter-Dialogues")
                cid = f"apptek::meta::{orig_id}"
                call = Call(
                    call_id=cid,
                    turns=turns,
                    metadata=meta,
                    system_events=(),
                    tool_events=(),
                    source_ordinal=ordinal,
                    content_hash=compute_content_hash(cid, turns, meta, (), ()),
                )
                ordinal += 1
                records.append(
                    UnifiedRecord(
                        canonical_call_id=cid,
                        dataset_name="AppTek-CallCenter-Dialogues",
                        original_record_id=orig_id,
                        source_url="https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues",
                        dataset_version="main",
                        licence="CC-BY-SA-4.0",
                        data_classification="role-played",
                        language="en",
                        domain="callcenter",
                        original_split=split_tag,
                        call=call,
                        original_annotations={},
                        mapped_policy_annotations={},
                        annotation_provenance="Unlabelled AppTek transcript",
                        gold_label_status="unlabelled",
                        scenario_family=orig_id,
                    )
                )
    return records
