# Yubi Voice Safety Unified Benchmark — Data Documentation

## 1. Overview & Separation of Slices

- `data/sample/`: 15 committed synthetic regression calls used by `make run` (offline, <1 s).
- `data/sources/raw/` & `data/sources/manifests/`: Imported open text-only public sources and their SHA-256 manifests.
- `data/generated/`: Deterministically generated multi-turn synthetic scenarios (`authored_cases.jsonl`, seed `20261205`) filling policy gaps across **P01–P10** and adversarial hard negatives.
- `data/unified/`: Normalized canonical dataset (`records.jsonl`), `manifest.json`, `schema.json`, `label_mapping.yaml`, `source_breakdown.json`, and `rejected_records.jsonl`.
- `data/evaluation/`: Leakage-resistant `splits.json` (`train`/`val`/`test`) and `evaluation_manifest.json`.

## 2. Integrated Open Sources vs. Gated/Restricted Sources

| Source | Status | Licence | Classification | Normalized Records | Usable Gold |
|---|---|---|---|---:|---:|
| **CallOpeningDetX** | Integrated | CDLA-Permissive-2.0 | role-played | 3,062 | 740 (`P04`) |
| **OpenVoiceCS-Bench** | Integrated | CC-BY-4.0 / Apache-2.0 | synthetic | 77 | 77 (`P01`,`P02`,`P07`) |
| **CX-Comply** | Integrated | Apache-2.0 | synthetic | 403 | 0 (unlabelled) |
| **AppTek Call-Center Dialogues** | Integrated (text only) | CC-BY-SA-4.0 | role-played | 2,619 | 0 (unlabelled) |
| **Yubi-Synthetic-GapFill** | Generated | Project-Authored | generated | 1,050 | 1,050 (`P01`–`P10`) |
| **INSURE-Dial** | Skipped (gated:auto) | — | — | 0 | 0 |
| **ICFD-31k** | Skipped (gated:auto, >500 MB) | — | — | 0 | 0 |
| **HealthCall / Vartalaap** | Skipped (restricted licence) | — | — | 0 | 0 |

**Total:** 7,590 raw records → **7,211** accepted normalized records + **379** rejected near-duplicates preserved in `data/unified/rejected_records.jsonl`.

## 3. Commands

```bash
make data-import      # Download open text-only sources & write SHA-256 manifest
make data-normalize   # Adapt, generate, validate, deduplicate, and split into data/unified/
make evaluate-unified # Run auditor over 7,211 unified records -> reports/unified_evaluation.json & unified_report.html
```
