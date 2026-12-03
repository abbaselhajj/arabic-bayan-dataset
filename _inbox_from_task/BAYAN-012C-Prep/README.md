# BAYAN-012C-Prep — Unified Corpus Preparation

- **Branch:** `prep/bayan-012c-prep` (isolated from `phase2-raw-harvest` at `8e3258d906b712354ed5aff6726c74561a34c743`)
- **Preparation script:** [prepare_bayan_012c.py](../../scripts/prepare_bayan_012c.py)

## Inventory & Deduplication Summary

- **Primary & revision records:** `569` (`569` unique normalized targets)
  - `BAYAN-010C`: `119` (`104` historical revisions + `15` new targets)
  - `BAYAN-010D`: `100`
  - `BAYAN-010B`: `150`
  - `BAYAN-011B`: `100`
  - `BAYAN-011C`: `100`
- **Independent evaluation records (`BAYAN-011D`):** `50` (overlapping Wave 001; `20` substantive disagreements recorded in `annotation_conflicts.jsonl`)
- **Excluded duplicate Google Docs conversions:** `9`
- **Overlap & duplicate registry (`274` entries):**
  - `EXPECTED_HISTORICAL_REVISION_MATCH`: `104`
  - `EXISTING_POOL_OR_STORE_OVERLAP`: `115`
  - `EXPECTED_INDEPENDENT_EVAL_OVERLAP`: `50`
  - `BENCHMARK_OR_CALIBRATION_OVERLAP`: `5`

## Compiler & Quality Review Summary

- **Isolated test-approval compilation (non-commercial, restricted test artifacts):** `555 ACCEPTED`, `64 QUARANTINED` (`147` `BAYAN-010B` licensing-only unresolved records flagged as restricted test artifacts)
- **Commercial-release gate:** `185 ACCEPTED`, `434 QUARANTINED`
- **Existing production combined-store validation:** `PASS` (`100` passages, `139` units, `104` annotations, `150` raw pool passages)
- **Quality review queue:** `592` records (`202` with confirmed technical failures, `592` with heuristic linguistic review flags)

## Deliverables

- `input_manifest.json`
- `unified_candidate_inventory.jsonl`
- `historical_revision_mapping.jsonl`
- `duplicate_registry.jsonl`
- `annotation_conflicts.jsonl`
- `technical_validation_report.json`
- `quality_review_queue.jsonl`
- `experimental_grouping_manifest.json`
- `production_summary.json`
- `README.md`
