# Data Provenance, Evaluation Protocol & Privacy Contract

## 1. Dataset Slices & Licensing

| Slice | Location | Licence | Classification | Records | Label Status |
|---|---|---|---|---:|---|
| Sample smoke | `data/sample/` | Project-Authored (MIT) | `synthetic` | 15 | Smoke/regression only (19 gold labels) |
| CallOpeningDetX | `data/sources/manifests/` | CDLA-Permissive-2.0 | `role-played` | 3,062 | 740 `partial_gold` (`P04` only); 2,322 unlabelled |
| OpenVoiceCS-Bench | `data/sources/manifests/` | CC-BY-4.0 (data) / Apache-2.0 | `synthetic` | 77 | 77 `partial_gold` (226 negative-only checks) |
| CX-Comply | `data/sources/manifests/` | Apache-2.0 | `synthetic` | 403 | Unlabelled for P01–P10 (JSON control state) |
| AppTek Call-Center | `data/sources/manifests/` | CC-BY-SA-4.0 | `role-played` | 2,619 | Unlabelled (873 diarized calls + 1,746 utterances) |
| Yubi-Synthetic-GapFill | `data/generated/` | Project-Authored (MIT) | `generated` | 1,100 | `synthetic_gold` (self-consistency regression) |
| Developer-Authored Holdout | `data/evaluation/` | Project-Authored (MIT) | `synthetic` | 220 | Frozen (`developer_authored_holdout`, 264 checks) |

- **Skipped gated/restricted sources:** `INSURE-Dial` (`gated:auto`), `ICFD-31k` (`gated:auto`, `>500 MB`), `HealthCall`, and `Vartalaap` (restricted licence) were not downloaded or redistributed.
- **Call-level integrity:** Of `7,261` normalized unified records, **`5,035`** are complete multi-turn calls (`CallOpeningDetX` 3,062 + `Yubi-Synthetic-GapFill` 1,100 + `AppTek diarization` 873) and `2,226` are single-channel/trace/control records.
- **Redistribution note:** `AppTek` (`CC-BY-SA-4.0` ShareAlike) raw/derived bulk records (`data/sources/raw/`, `data/unified/records.jsonl`) are `.gitignore`d and not redistributed in the repository.

## 2. Privacy & Safe Evidence Contract

- **Transient text rule:** Raw transcript text is never written to `results.jsonl`, `summary.json`, `errors.jsonl`, `review_queue.jsonl`, `timings.jsonl`, or generated HTML reports.
- **Supported masking classes (`src/callaudit/detectors.py`):**
  - Payment card PAN (13–19 digits, separator/spoken-digit normalization, Luhn validation)
  - Contextual CVV/CVC (3–4 digits near security-code keywords)
  - Email addresses, configured phone formats, configured US SSNs (`jurisdiction="US"`), and context-qualified account IDs
- **Fail-closed redaction:** Any error during detection/redaction returns `"[REDACTED:TURN]"`.
- **Scope limitation:** Names, addresses, DOBs, and free-text health details are not universally caught by regexes; suppressing raw excerpts from all outputs is the primary safeguard.
