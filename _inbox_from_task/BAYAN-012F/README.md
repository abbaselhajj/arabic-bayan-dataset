# BAYAN-012F — Corpus-Wide Component Precision and Completeness Audit

- **Isolated branch:** `audit/bayan-012f` (based on `cf8f6f3debb60177c0a578175b62a27c348f1967`)
- **Audit script:** [audit_bayan_012f.py](../../scripts/audit_bayan_012f.py)
- **Audit window (UTC):** `2026-12-03T20:52:08Z` – `2026-12-03T20:52:15Z` (7s)

## Measured Summary

- **Primary candidates audited:** `619` (`567` compiled annotations, `52` quarantined; `50` independent eval preserved separately)
- **Surface components measured:** `1,224`
- **Flagged candidates:** `204` (`66` in Wave 001 `BAYAN-011B`/`011C`, `138` in remaining workstreams)
- **Unflagged candidates:** `415` (`30`-record stratified quality sample in `unflagged_quality_sample.jsonl`)
- **Counts by highest priority:**
  - `CONFIRMED_STRUCTURAL_ERROR`: `52` (quarantined candidates)
  - `HIGH_PRIORITY_LINGUISTIC_REVIEW`: `1` (`BROAD_LAFZ_MUSTAAR_SPAN`)
  - `MEDIUM_PRIORITY_LINGUISTIC_REVIEW`: `3` (`BROAD_COMPONENT_SPAN_EQ_TARGET`)
  - `LOW_PRIORITY_HEURISTIC_FLAG`: `148` (`EMPTY_ISTIARA_EXTENSIONS`: 172 total occurrences, `TASHBIH_NA_WAJH`: 17, `NEGATIVE_WITH_LEXICAL_CUE`: 10)
- **Reviewer UI display audit:** `0` UI display issues; `tools/reviewer/bayan_bgrg_reviewer.html` faithfully highlights exact stored `BaseSlice` offsets with `0` console/page errors across all 5 families.

## Deliverables

- `component_precision_audit.jsonl`
- `wave001_priority_review_queue.jsonl`
- `remaining_workstreams_review_queue.jsonl`
- `unflagged_quality_sample.jsonl`
- `component_coverage_report.json`
- `reviewer_display_audit.json`
- `audit_summary.json`
- `README.md`
