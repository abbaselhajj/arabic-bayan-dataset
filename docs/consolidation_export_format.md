# BAYAN-012C-FINAL Experimental Export Format Documentation

> **Internal Research Use Only** — Compiled exports use isolated temporary test approval for `NEEDS_REVIEW` candidates without linguistic `unresolved_fields` or `OUT_OF_SCHEMA` evidence. They do **not** constitute human gold-standard truth or commercial-release clearance.

## Common Header Fields (All 5 Task Exports)

Every JSONL record in `exports/task1_*.jsonl` through `exports/task5_*.jsonl` includes:

- `candidate_id` (`str`): Primary candidate identifier.
- `annotation_id` (`str`): Compiled `UnitAnnotationRecord` identifier.
- `passage_id` (`str`): Deterministic `compute_passage_id` hash.
- `target_unit_id` (`str`): Target unit identifier within the passage.
- `text_display` (`str`): Original Arabic display text (preserved verbatim).
- `text_base` (`str`): Base-grapheme projected Arabic text (`project_to_base`).
- `units` (`list[PassageUnit]`): All contextual units in the parent passage so external unit references (`u1`, etc.) are always resolvable.
- `text_register` (`str`): Register (`CLASSICAL_POETRY`, `CLASSICAL_PROSE`, `MSA_EXPOSITORY`, `MSA_JOURNALISTIC`, `MSA_LITERARY`, `QURAN_IMLAI_STANDARD`, `HADITH`).
- `source_origin_class` (`str`): `SCHOLARLY_TEXTBOOK_REFERENCE` (`CANONICAL_SHAWAAHID_TRAIN_ONLY`) vs `NATURALLY_OCCURRING_TEXT`.
- `leakage_group_id` (`str`): Connected-component leakage group (`LG-XXXX`).
- `proposed_split` (`str`): `train`, `dev`, or `test_provisional`.
- `representative_weight` (`float`): `1.0 / exact_normalized_target_group_size` to prevent duplicate overweighting in training while keeping all archival records intact.
- `uncertainty_metadata` (`object`):
  - `original_review_status`: Original `NEEDS_REVIEW` / `UNRESOLVED` / `APPROVED`.
  - `temporary_test_approval` (`bool`): Whether isolated test approval was applied.
  - `rights_restricted` (`bool`): Whether commercial-release gate or licensing restrictions apply.
  - `reserved_from_independent_eval` (`bool`): Whether record or leakage group overlaps benchmark/calibration/independent-eval sets.
  - `interpretation_count` (`int`): Number of alternative interpretations.
  - `non_explicit_evidence` (`list`): Any `DISPUTED`, `UNSPECIFIED`, or `ANNOTATOR_INFERRED` field evidence entries.

## Primary-Analysis Training View vs. Alternatives

In Tasks 2–5, mutually exclusive alternative interpretations (`interpretation_rank > 1`) and alternative analyses (`rank > 1`) are **never** merged into mandatory simultaneous training labels:
- `primary_view`: Deterministic rank-1 training view (`interpretation_rank == 1` and `analysis.rank == 1`).
- `alternative_interpretations` / `alternative_analyses` / `full_interpretations`: Preserved separately.

## Task-Specific Schemas

### 1. `task1_figurative_vs_literal.jsonl` — Figurative vs. Literal Detection
- `label`: `"FIGURATIVE"` (total loci > 0) or `"LITERAL_NEGATIVE"` (total loci == 0 with `confirmed_literal_negative=True`). Unresolved cases are **never** exported as `LITERAL_NEGATIVE`.
- `hard_negative_cues`: List of `HardNegativeCue` objects when present.

### 2. `task2_rhetorical_family_multilabel.jsonl` — Five-Family Multi-Label Classification
- `primary_view.families`: Sorted unique list from `["TASHBIH", "ISTIARA", "MAJAZ_MURSAL", "MAJAZ_AQLI", "KINAYA"]` (empty `[]` for `LITERAL_NEGATIVE`).
- `primary_view.subtype_dimensions`: Includes `computed_completeness` (`BALIGH`, `MURSAL_MUFASSAL`, etc.), `baligh_syntaxes`, `computed_extension_class` (`MUTLAQA`, `MURASHSHAHA`, `MUJARRADA`, etc.), `mana_haqiqi_murad_gloss_ar`, `implied_gloss_ar`, `target_kind`, `inference_tier`, `alaqa`, `isnad_alaqa`.
- `all_families`, `alternative_interpretations`, `alternative_analyses`, `full_interpretations`.

### 3. `task3_typed_locus_extraction.jsonl` — Typed Figurative Locus Extraction
- `primary_view.loci` / `all_loci`: List of locus objects preserving **nested and overlapping `BaseSlice` spans** (never collapsed to a single BIO sequence):
  - `interpretation_rank`, `interpretation_id`, `locus_id`, `unit_ids`
  - `locus_slices`: List of `BaseSlice` (`unit_id`, `start`, `end`, `text`, `granularity`)
  - `context_sufficiency`, `single_sentence_fallback`
  - `analyses`: `analysis_id`, `rank`, `school_basis`, `novelty_tier`, `frame_type`, `subtype_dimensions`.

### 4. `task4_explicit_surface_components.jsonl` — Explicit Surface Component Extraction
- `primary_view.explicit_components` / `all_explicit_components`:
  - `SURFACE` arguments (`head_slice`, `extent_slices`, `coref_clitic_slices`), `pair_id` (for multi-pairing Tashbih), `qarina_anchor` (`extent_slices`, `clue_nature`, `explanation_ar`), and `extension_tarshih` / `extension_tajrid` (`extent_slices`, `gloss_ar`).
  - `COVERT_PRONOUN` arguments (`governor_slice`, `coref_clitic_slices`, `category`, `concept_gloss_ar`).
  - `NOT_APPLICABLE` roles are omitted.

### 5. `task5_implicit_conceptual_components.jsonl` — Implicit Conceptual Component Prediction
- `primary_view.implicit_components` / `all_implicit_components`:
  - `ELIDED_CONCEPT` arguments (`category`, `concept_gloss_ar`, `nested_locus_id`, `pair_id`).
  - **No** `head_slice`, `extent_slices`, `coref_clitic_slices`, or `governor_slice` are ever fabricated for `ELIDED_CONCEPT` components.
