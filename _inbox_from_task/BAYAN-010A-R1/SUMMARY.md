# BAYAN-010A-R1 — Production Engineering Recovery Summary

- **Start (UTC):** 2026-12-03T17:35:36Z
- **End (UTC):** 2026-12-03T17:41:40Z
- **Duration:** ~6m 04s
- **Remote:** `https://github.com/abbaselhajj/arabic-bayan-dataset`
- **Active branch before integration:** `phase2-raw-harvest` (`90764297c48f3da0a87be589aec83b3f9af799ea`)
- **Engineering recovery checkpoint:** `recovery/bayan-008d-arabic-reviewer` (`f5eafa849d169c7486cde98741f87992d15cab95`)
- **Drive calibration input:** https://drive.google.com/file/d/1idCSqsRifxFgAcuqZsASB7h_-1sb3T6Z/view (`BAYAN-009B_internal_calibration_candidates.jsonl`, 8 candidates)
- **Drive shared verified inputs folder:** https://drive.google.com/drive/folders/1dVe6xqs66K0lPLzvMbMV9xTUeV_dqTsR

## Calibration Compilation Results (Isolated Output)

- **Internal compilation (`compile_candidates.py`):**
  - Input candidates: `8`
  - Internally accepted passages: `6`
  - Internally accepted annotations: `6` (frames: `ISTIARA=1`, `KINAYA=2`, `MAJAZ_MURSAL=1`, `TASHBIH=2`)
  - Quarantined: `2` (`cand_cal_c04`, `cand_cal_c06` — `review_status='UNRESOLVED'`, `unresolved_fields`, `OUT_OF_SCHEMA` evidence)
  - Sidecars: `8`
  - Store validation (`validate_store.py --require-non-empty`): `PASS`
- **Commercial-release gate (`compile_candidates.py --commercial-release`):**
  - Input candidates: `8`
  - Accepted: `0`
  - Quarantined: `8` (all 8 blocked from commercial-release outputs due to `INTERNAL_CALIBRATION_ONLY | RELEASE_CLEARANCE_PENDING` provenance and `DISPUTED` `source.license_tier`)

> Note: Technical compilation of the 6 internal calibration records does not constitute scientific or human approval, nor commercial release clearance.

## Regression Suite & Combined-Store Validation

- **Pytest (`python3 -m pytest -q`):** `71 passed in 9.49s` (68 existing + 3 new tests in `tests/test_bayan_010a_r1_safeguards.py`)
- **Combined-store validator (`validate_combined_stores` with `expected_license_tier="COMMERCIAL_CORE"`):** `PASS`
  - Stores: `data/samples`, `data/pilot_50`, `data/wild_batch_01`, `data/wild_batch_02`, `data/gold_batch_03`
  - Annotated totals: `100` passages, `139` units, `104` annotations
  - Raw pool: `150` passages (`data/raw_pool/passages_raw.jsonl`), `25` overlap with annotated stores
  - Issues: `0`
- **Existing dataset immutability:** `data/` and `lexicons/` unchanged (`git status -s data/ lexicons/` clean).

## Focused Corrections Applied

1. **Unlabeled units inside partially annotated passages (`tools/reviewer/bayan_bgrg_reviewer.html`):**
   - `buildUnifiedRecords` now tracks `pairedUnits` by `${ann.passage_id}__${ann.target_unit_id}` instead of `pairedPassages` by `passage_id`, emitting an `UNLABELED` record with `targetUnitId` for every unannotated unit in multi-unit passages and rendering that unit's text/highlight in sidebar and detail views.
2. **Evidence-sidecar matching by annotation and target identity (`tools/reviewer/bayan_bgrg_reviewer.html`):**
   - `buildSidecarLookup` and `buildUnifiedRecords` now match sidecars by `compiled_annotation_id` or `${compiled_passage_id}__${target_unit_id}`, removing the unsafe `passage_id`-only fallback that could attach another unit's sidecar to sibling or unlabeled units.
3. **Unresolved & alternative-positive records not treated as literal negatives (`tools/reviewer/bayan_bgrg_reviewer.html`, `src/bayan_dataset/store_validator.py`):**
   - `store_validator.py` now classifies an annotation as figurative if `any(it.loci for it in ann.interpretations)` is true rather than checking only `interpretations[0].loci`.
   - `bayan_bgrg_reviewer.html` now checks `allLoci` across all `interpretations` and checks `sidecar.outcome === "QUARANTINED"` / `sidecar.unresolved_fields` so alternative-positive and unresolved records get `recordKind` `"FIGURATIVE"` / `"UNRESOLVED"` with `isHardNeg: false` and distinct detail banners.
4. **Prevention of pending-rights records entering commercial-release outputs (`src/bayan_dataset/compiler.py`, `src/bayan_dataset/store_validator.py`):**
   - Added `--commercial-release` / `commercial_release=True` mode to `compiler.py` to quarantine `COMMERCIAL_CORE` candidates with `DISPUTED`/`UNSPECIFIED` rights/license evidence or pending-rights / `INTERNAL_CALIBRATION_ONLY` / `RELEASE_CLEARANCE_PENDING` provenance.
   - Updated `store_validator.py` (`expected_license_tier="COMMERCIAL_CORE"`) to reject any `PassageRecord` with pending-rights or internal-calibration-only provenance.
