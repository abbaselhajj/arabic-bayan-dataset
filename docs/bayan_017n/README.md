# BAYAN-017N: Controlled BGRG Architectural Extensions

This directory documents the controlled `BGRG v2.2-exp` (`2.2.0-exp`) architectural extensions developed on isolated branch `experiment/bayan-017n-bgrg-extensions` from checkpoint `30a1822c387c33215d1f5bc0e8edd880b19229c7`.

## Contents
- `architectural_limitation_assessment.md`: Reconciliation of 5-vs-6 Wave 001 counts and 4-way classification of all investigated targets.
- `versioned_architecture_specification.md`: Exact specification of `2.2.0-exp` additive extensions and preserved `2.1.0` invariants.
- `revised_annotation_guidelines.md`: Authoring rules for cross-unit `TASHBIH`, extra-textual `qarina`, and `KINAYA/NISBA` `الواسطة`.
- `adoption_and_migration_plan.md`: Parallel safety, lossless migration, and consolidation plan.

## Verification Summary
- `pytest -q`: **105 passed, 7 skipped** (including `tests/test_bayan_017n_v22_exp.py`).
- Historical `v2.1-Core` compatibility (`BAYAN_internal_enriched_v0.8.0-rc1`): **1,552 passages, 1,599 annotations, 0 issues**.
- Isolated lossless migration (`2.1.0` -> `2.2.0-exp`): **1,552 passages, 1,599 annotations, 0 issues, 100% `passage_id` preservation**.
