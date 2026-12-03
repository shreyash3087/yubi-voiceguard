"""Deterministic importer for open, permitted text-only public datasets."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from typing import Any

from callaudit.schema import sha256_hex

OPEN_SOURCES: dict[str, dict[str, Any]] = {
    "callopeningdetx": {
        "dataset_name": "CallOpeningDetX",
        "source_url": "https://huggingface.co/datasets/CobuildX-AI/CallOpeningDetX",
        "licence": "CDLA-Permissive-2.0",
        "version": "main",
        "files": {
            "dev.jsonl": "https://huggingface.co/datasets/CobuildX-AI/CallOpeningDetX/resolve/main/data/dev.jsonl",
            "test.jsonl": "https://huggingface.co/datasets/CobuildX-AI/CallOpeningDetX/resolve/main/data/test.jsonl",
        },
    },
    "openvoicecs_bench": {
        "dataset_name": "OpenVoiceCS-Bench",
        "source_url": "https://github.com/0daycloud/openvoicecs-bench",
        "licence": "CC-BY-4.0 (data) / Apache-2.0 (code)",
        "version": "main-v0.2",
        "files": {
            "oracle_text.json": "https://raw.githubusercontent.com/0daycloud/openvoicecs-bench/main/data/openvoicecs/baselines/oracle_text.json",
            "noop_text.json": "https://raw.githubusercontent.com/0daycloud/openvoicecs-bench/main/data/openvoicecs/baselines/noop_text.json",
        },
    },
    "cx_comply": {
        "dataset_name": "CX-Comply",
        "source_url": "https://huggingface.co/datasets/Immortalis/cx-comply",
        "licence": "Apache-2.0",
        "version": "main",
        "files": {
            "train.jsonl": "https://huggingface.co/datasets/Immortalis/cx-comply/resolve/main/data/train.jsonl",
            "valid.jsonl": "https://huggingface.co/datasets/Immortalis/cx-comply/resolve/main/data/valid.jsonl",
            "test.jsonl": "https://huggingface.co/datasets/Immortalis/cx-comply/resolve/main/data/test.jsonl",
        },
    },
    "apptek_callcenter": {
        "dataset_name": "AppTek-CallCenter-Dialogues",
        "source_url": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues",
        "licence": "CC-BY-SA-4.0",
        "version": "main",
        "files": {
            "metadata.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/metadata.jsonl",
            "diar_en-AU.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-AU/metadata.jsonl",
            "diar_en-CA.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-CA/metadata.jsonl",
            "diar_en-CN.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-CN/metadata.jsonl",
            "diar_en-GB.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-GB/metadata.jsonl",
            "diar_en-GB_SCT.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-GB_SCT/metadata.jsonl",
            "diar_en-GB_WLS.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-GB_WLS/metadata.jsonl",
            "diar_en-IE.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-IE/metadata.jsonl",
            "diar_en-IN.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-IN/metadata.jsonl",
            "diar_en-MX.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-MX/metadata.jsonl",
            "diar_en-SG.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-SG/metadata.jsonl",
            "diar_en-US_Aave.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-US_Aave/metadata.jsonl",
            "diar_en-US_General.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-US_General/metadata.jsonl",
            "diar_en-US_Southern.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-US_Southern/metadata.jsonl",
            "diar_en-ZA.jsonl": "https://huggingface.co/datasets/apptek-com/apptek_callcenter_dialogues/resolve/main/diarization/en-ZA/metadata.jsonl",
        },
    },
}

RESTRICTED_OR_GATED_SOURCES: dict[str, dict[str, str]] = {
    "insure_dial": {
        "source_url": "https://huggingface.co/datasets/dataframer/insure-dial",
        "status": "gated_auth_required",
        "reason": "HuggingFace gated:auto; requires user authentication and terms acceptance.",
    },
    "icfd_31k": {
        "source_url": "https://huggingface.co/datasets/rishia2220/icfd-31k",
        "status": "gated_auth_and_large",
        "reason": "HuggingFace gated:auto, custom licence, and 1M-10M scale (>500 MB).",
    },
    "healthcall": {
        "source_url": "https://github.com/nikolalackovic/HealthCall",
        "status": "restricted_licence",
        "reason": "Significant use and redistribution restrictions.",
    },
    "vartalaap": {
        "source_url": "https://huggingface.co/datasets/kapturecx/Vartalaap",
        "status": "restricted_licence",
        "reason": "Significant use and redistribution restrictions.",
    },
}


def import_open_sources(
    raw_dir: Path = Path("data/sources/raw"),
    manifest_path: Path = Path("data/sources/manifests/sources_manifest.json"),
) -> dict[str, Any]:
    """Download open text-only source files if not already cached and record SHA-256 manifest."""
    manifest: dict[str, Any] = {
        "imported_sources": {},
        "skipped_gated_or_restricted": RESTRICTED_OR_GATED_SOURCES,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    for key, spec in OPEN_SOURCES.items():
        src_dir = raw_dir / key
        src_dir.mkdir(parents=True, exist_ok=True)
        file_records: dict[str, Any] = {}
        for fname, url in spec["files"].items():
            dest = src_dir / fname
            if not dest.exists():
                last_err: Exception | None = None
                for attempt in range(3):
                    try:
                        req = urllib.request.Request(
                            url, headers={"User-Agent": "callaudit-importer"}
                        )
                        with urllib.request.urlopen(req, timeout=180) as resp:
                            data = resp.read()
                        break
                    except Exception as exc:
                        last_err = exc
                        import time
                        time.sleep(2 * (attempt + 1))
                else:
                    raise RuntimeError(f"Failed to download {url}: {last_err}")
                dest.write_bytes(data)
                print(f"Downloaded {key}/{fname} ({len(data)} bytes)", flush=True)
            else:
                data = dest.read_bytes()
            file_records[fname] = {
                "url": url,
                "bytes": len(data),
                "sha256": sha256_hex(data),
            }
        manifest["imported_sources"][key] = {
            "dataset_name": spec["dataset_name"],
            "source_url": spec["source_url"],
            "licence": spec["licence"],
            "version": spec["version"],
            "files": file_records,
        }

    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest
