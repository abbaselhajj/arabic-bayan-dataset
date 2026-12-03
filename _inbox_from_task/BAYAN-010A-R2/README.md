# BAYAN-010A-R2 — Large-Scale Authentic Arabic Corpus Acquisition

- **Branch:** `acquisition/bayan-010a-r2` (isolated from `phase2-raw-harvest` at `8e3258d906b712354ed5aff6726c74561a34c743`)
- **Acquisition script:** [acquire_bayan_010a_r2.py](../../scripts/acquire_bayan_010a_r2.py)
- **Retrieval window (UTC):** `2026-12-03T17:58:51Z` – `2026-12-03T17:59:36Z` (45s)

## Summary Metrics

- **Sources accessed:** 89 (`0` retrieval failures)
- **Distinct source works:** 107
- **Raw passages & unique target units acquired:** 1,060
  - `CLASSICAL_POETRY`: 420 (Wikisource pre-1920 Public Domain)
  - `CLASSICAL_PROSE`: 320 (Wikisource pre-1920 Public Domain)
  - `MSA_EXPOSITORY`: 268 (DOAJ `CC-BY-4.0`)
  - `MSA_LITERARY`: 32 (DOAJ `CC-BY-4.0`)
  - `MSA_JOURNALISTIC`: 20 (DOAJ `CC-BY-4.0`)
- **Sampling strata:** `NATURAL=653`, `CONTEXT_DEPENDENT=133`, `MULTI_LOCUS_CANDIDATE=103`, `FIGURATIVE_ENRICHED=77`, `RARE_FAMILY_CANDIDATE=74`, `POTENTIAL_HARD_NEGATIVE=20`
- **Duplicate exclusions:** 331 (checked against all 5 historical stores, `data/raw_pool/passages_raw.jsonl`, `gold_batch04`, `BAYAN-007A`, `BAYAN-009B`, and `BAYAN-010D`; `BAYAN-010B` and `BAYAN-010C` Drive folders were empty)
- **Verified rights (`COMMERCIAL_CORE`):** 1,060 (`Public-Domain` + `CC-BY-4.0`)
- **Pending rights:** 0
- **Annotation batches:** 22 disjoint batches (`annotation_batches/batch_001.jsonl` – `batch_022.jsonl`, ~50 records each, no heuristic rationales)
- **Checkpoints persisted:** 5 (`checkpoints/checkpoint_001.jsonl` – `checkpoint_005.jsonl`)

## Deliverables

- `acquisition_manifest.json`
- `source_registry.jsonl`
- `raw_candidates.jsonl`
- `rights_pending.jsonl`
- `duplicate_registry.jsonl`
- `annotation_batches/`
- `checkpoints/`
- `production_summary.json`
- `README.md`
