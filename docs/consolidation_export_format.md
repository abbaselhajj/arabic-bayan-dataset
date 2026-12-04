# BAYAN-012C-R1 Experimental Export Format Documentation

> **Internal Research Use Only** — Compiled exports use isolated temporary test approval for `NEEDS_REVIEW` candidates without linguistic `unresolved_fields` or `OUT_OF_SCHEMA` evidence. They do **not** constitute human gold-standard truth or commercial-release clearance.

## Common Header Fields (All 5 Task Exports)

Every JSONL record in `exports/task1_*.jsonl` through `exports/task5_*.jsonl` includes:

- `candidate_id` (`str`): Primary candidate identifier.
- `annotation_id` (`str`): Compiled `UnitAnnotationRecord` identifier.
- `passage_id` (`str`): Deterministic `compute_passage_id` hash.
- `target_unit_id` (`str`): Target unit identifier within the passage.
- `text_display` (`str`): Original Arabic display text (preserved verbatim).
- `text_base` (`str`): Base-grapheme projected Arabic text (`project_to_base`).
- `text_register` (`str`): Register (`CLASSICAL_POETRY`, `CLASSICAL_PROSE`, `MSA_EXPOSITORY`, `MSA_JOURNALISTIC`, `MSA_LITERARY`, `QURAN_IMLAI_STANDARD`, `HADITH`).
- `source_origin_class` (`str`): `SCHOLARLY_TEXTBOOK_REFERENCE` (`CANONICAL_SHAWAAHID_TRAIN_ONLY`) vs `NATURALLY_OCCURRING_TEXT`.
- `leakage_group_id` (`str`): Connected-component leakage group (`LG-XXXX`).
- `proposed_split` (`str`): `train`, `dev`, or `test_provisional`.
- `uncertainty_metadata` (`object`):
  - `original_review_status`: Original `NEEDS_REVIEW` / `UNRESOLVED` / `APPROVED`.
  - `temporary_test_approval` (`bool`): Whether isolated test approval was applied.
  - `rights_restricted` (`bool`): Whether commercial-release gate or licensing restrictions apply.
  - `reserved_from_independent_eval` (`bool`): Whether record or leakage group overlaps benchmark/calibration/independent-eval sets.
  - `interpretation_count` (`int`): Number of alternative interpretations.
  - `non_explicit_evidence` (`list`): Any `DISPUTED`, `UNSPECIFIED`, or `ANNOTATOR_INFERRED` field evidence entries.

## Task-Specific Schemas

### 1. `task1_figurative_vs_literal.jsonl` — Figurative vs. Literal Detection
- `label`: `"FIGURATIVE"` (total loci > 0) or `"LITERAL_NEGATIVE"` (total loci == 0 with `confirmed_literal_negative=True`). Unresolved cases are **never** exported as `LITERAL_NEGATIVE`.
- `hard_negative_cues`: List of `HardNegativeCue` objects when present.

### 2. `task2_rhetorical_family_multilabel.jsonl` — Five-Family Multi-Label Classification
- `families`: Sorted unique list from `["TASHBIH", "ISTIARA", "MAJAZ_MURSAL", "MAJAZ_AQLI", "KINAYA"]` (empty `[]` for `LITERAL_NEGATIVE`).
- `subtype_dimensions`: List of subtype objects per analysis (e.g. Tashbih `scope`, `pairing_topology`, `adat_pos`; Istiara `mention_mode`, `locus_morphology`; Majaz Mursal `alaqa`; Majaz Aqli `isnad_alaqa`; Kinaya `target_kind`, `inference_tier`).
- `alternative_interpretations`: Full structured `interpretations` array.

### 3. `task3_typed_locus_extraction.jsonl` — Typed Figurative Locus Extraction
- `loci`: List of locus objects preserving **nested and overlapping spans** (never flattened to a single BIO sequence):
  - `interpretation_id`, `locus_id`, `unit_id`
  - `locus_spans`: List of `BaseSlice` (`start`, `end`, `text_base`)
  - `context_sufficiency`
  - `analyses`: All ranked analyses with `analysis_id`, `rank`, `frame_type`, and `subtype_dimensions`.
- `alternative_interpretations`: Full structured `interpretations` array.

### 4. `task4_explicit_surface_components.jsonl` — Explicit Surface Component Extraction
- `explicit_components`: List of explicitly realized arguments (`realization == "SURFACE"`, or `"COVERT_PRONOUN"` when surface-anchored, plus `qarina_anchor` spans):
  - `interpretation_id`, `locus_id`, `analysis_id`, `frame_type`, `role`, `realization`
  - `head_span`, `extent_spans`, `coref_clitic_spans`, `governor_span` (nested/overlapping `BaseSlice` objects preserved).
- `alternative_interpretations`: Full structured `interpretations` array.

### 5. `task5_implicit_conceptual_components.jsonl` — Implicit Conceptual Component Prediction
- `implicit_components`: List of non-surface arguments (`realization == "ELIDED_CONCEPT"`, or `"COVERT_PRONOUN"` without surface spans):
  - `interpretation_id`, `locus_id`, `analysis_id`, `frame_type`, `role`, `realization`
  - `category` (`OntologicalCategory`), `concept_gloss_ar`, `nested_locus_id`
  - **No** `head_span` or `extent_spans` are ever fabricated for implicit concepts.
- `alternative_interpretations`: Full structured `interpretations` array.
