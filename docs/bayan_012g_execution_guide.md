# BAYAN-012G Insertion & Consolidation Execution Guide

Once `BAYAN-012G` linguistic remediation completes (supplying replacement versions for at most 100 existing non-Wave-001 targets), run the deterministic consolidation builder as follows:

## 1. Prerequisites
- Original 619-record snapshot: `BAYAN_provisional_snapshot.zip` (or extracted directory).
- Mandatory 200-record `BAYAN-012A` file: `remediated_candidates.jsonl`.
- Completed `BAYAN-012G` replacement JSONL file (<= 100 records, non-Wave-001 targets only).
- Ensure outputs are written to a local/private directory (do **not** commit rights-pending dataset content to the public repository).

## 2. Run Consolidation Builder

```bash
python3 scripts/consolidate_bayan.py \
  --snapshot /path/to/BAYAN_provisional_snapshot.zip \
  --bayan-012a /path/to/BAYAN-012A/remediated_candidates.jsonl \
  --bayan-012g /path/to/BAYAN-012G/remediated_candidates.jsonl \
  --out-dir /path/to/consolidated_output
```

## 3. Built-in Validation Guarantees
The script automatically enforces:
1. Exact 200-record `BAYAN-012A` + `<= 100`-record `BAYAN-012G` limits.
2. Zero duplicate, unmatched, or ambiguous `candidate_id` / `annotation_id` records.
3. Zero overlap between `BAYAN-012G` and `BAYAN-012A` / Wave 001 (`BAYAN-011B`/`BAYAN-011C`).
4. Exact preservation of Arabic `text_display`, `units`, `target_unit_id`, `doc_work_id`, `text_register`, and `computed_passage_id`.
5. Constant primary inventory size (`619`), full historical `revision_ledger.jsonl`, and separate preservation of the 50 `independent_evaluation_candidates.jsonl`.
6. Automatic refresh of `BAYAN_consolidated_snapshot.zip` with `bayan_bgrg_reviewer.html` and `store_validator` verification.

## 4. Outputs Produced in `--out-dir`
- `consolidation_validation_report.json`
- `revision_ledger.jsonl`
- `duplicate_groups.jsonl` & `duplicate_disposition_ledger.jsonl`
- `proposed_split_manifest.json` & `class_register_distribution_report.json`
- `exports/task1_*.jsonl` ... `exports/task5_*.jsonl`
- `BAYAN_consolidated_snapshot.zip` (ready for `bayan_bgrg_reviewer.html`)
