# BAYAN Provisional Unified Dataset Snapshot (BAYAN-012E)

> **PROVISIONAL INTERNAL INSPECTION SNAPSHOT ONLY** — Not commercial-release cleared and not human-approved gold truth. `BAYAN-012A` linguistic remediation is pending.

## How to Inspect on Windows (No Python or Terminal Required)

1. Extract `BAYAN_provisional_snapshot.zip` to a local folder on your computer.
2. Double-click **`bayan_bgrg_reviewer.html`** to open it directly in Edge, Chrome, or Firefox.
3. Click the **Upload / Load Custom Files** button (or drag-and-drop all four files at once onto the dropzone):
   - `passages.jsonl`
   - `annotations.jsonl`
   - `evidence_sidecars.jsonl`
   - `quarantined.jsonl`
4. Use the sidebar filters to inspect:
   - All five rhetorical families (`التشبيه`, `الاستعارة`, `المجاز المرسل`, `الكناية`, `المجاز العقلي`)
   - Literal-negative units (`0 مواضع`) and Hard Negative Cues
   - Unlabeled contextual units (`UNLABELED`)
   - Quarantined candidates (`QUARANTINED`) with their original evidence and compiler reasons
   - Sidecar provenance, field-level evidence, and provisional test-approval warnings

## Included Files

- `bayan_bgrg_reviewer.html` — Unmodified existing BGRG v2.1-Core Reviewer
- `passages.jsonl` — Compiled passages
- `annotations.jsonl` — Compiled annotations
- `evidence_sidecars.jsonl` — Compiler evidence sidecars (preserving original `NEEDS_REVIEW` candidates)
- `quarantined.jsonl` — Unresolved / unrepresentable / conflicting candidates with original evidence
- `original_candidates.jsonl` — All 619 original primary candidates untouched
- `independent_evaluation_candidates.jsonl` — 50 overlapping `BAYAN-011D` independent evaluation records
- `snapshot_manifest.json` — Provisional snapshot counts & provenance summary
- `validation_report.json` — `store_validator` & `validate_combined_stores` results
