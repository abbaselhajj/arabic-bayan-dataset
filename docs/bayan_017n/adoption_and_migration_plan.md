# Adoption and Migration Plan (BGRG v2.1-Core -> v2.2-exp)

## 1. Parallel Execution Safety
- `BAYAN-017I`, `017J`, `017L`, and `017M` continue against frozen `v2.1-Core` (`main`).
- All `v2.2-exp` changes are isolated on branch `experiment/bayan-017n-bgrg-extensions` and do not alter `main` or frozen `v0.7.1`/`v0.8.0-rc1` artifacts.

## 2. Backward Compatibility & Zero-Loss Migration
- Existing `"2.1.0"` stores validate unchanged (`1,552` passages, `1,599` annotations, `0` issues in `BAYAN_internal_enriched_v0.8.0-rc1`).
- `compute_passage_id` is invariant across `"2.1.0"` and `"2.2.0-exp"`.
- Migrating a `"2.1.0"` store to `"2.2.0-exp"` requires only updating `schema_version` (validated losslessly on all `1,599` records).

## 3. Consolidation Sequence
1. Complete active `v2.1-Core` waves (`017I`, `017J`, `017L`, `017M`).
2. Review and approve `experiment/bayan-017n-bgrg-extensions` PR via coordinator sign-off.
3. Re-compile the 5 genuine Wave 001 schema-limitation targets (`enr_w001_052`, `071`, `077`, `087` [once rights resolved], `095`) and `enr_w001_005` (once `u_prev` is supplied) using `bayan-review-candidate/v2.2-exp`.
4. Promote `2.2.0-exp` to `2.2.0` in a dedicated consolidation wave after specialist sign-off.
