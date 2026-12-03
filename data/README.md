# Data Directory Guide

- `data/sample/`: Committed 15-call synthetic smoke fixture (`calls.jsonl`, `gold.jsonl`, `malformed.jsonl`) used by `make run`.
- `data/evaluation/`: Frozen `developer_authored_holdout` (`independent_cases.jsonl`, `independent_gold.jsonl`), leakage-resistant `splits.json`, and `evaluation_manifest.json`.
- `data/generated/`: Deterministic synthetic gap-fill scenarios (`authored_cases.jsonl`, `generation_manifest.json`) for self-consistency regression across `P01`–`P10`.
- `data/sources/manifests/`: SHA-256 checksums and licence records for imported open text-only sources (`CallOpeningDetX`, `OpenVoiceCS-Bench`, `CX-Comply`, `AppTek-CallCenter-Dialogues`).
- `data/unified/`: Unified schema (`schema.json`), `label_mapping.yaml`, `manifest.json`, and `source_breakdown.json` (7,261 normalized records: 5,035 complete calls + 2,226 utterance/trace/control records; bulk `records.jsonl` is `.gitignore`d).

See [docs/DATA_AND_PRIVACY.md](../docs/DATA_AND_PRIVACY.md) for full licensing and privacy details.
