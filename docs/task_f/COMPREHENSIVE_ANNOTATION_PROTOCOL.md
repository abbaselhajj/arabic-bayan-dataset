# COMPREHENSIVE ANNOTATION PROTOCOL (BAYAN-017G / BAYAN-017H)

## 1. Two-Track Operational Scope
- **Track A (Existing 1,684 Corpus — Retrospective Enrichment)**: Applies to the existing `v0.7.1` primary corpus (`Waves 001–014`) to recover Task F interpretations, source research, and precision corrections while preserving `v0.7.1` baselines.
- **Track B (Future Newly Acquired Examples — Integrated Source-Grounded Production)**: Governed by `INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md`, `example_level_source_research_contract.json`, `future_production_quality_gates.json`, and `integrated_production_annotation_prompt.md`. Comprehensive enrichment, example-level source research, and Task F interpretation are executed together during initial production—never deferred to a retrospective pass.

## 2. Integrated Source-First Workflow
All enrichment and future production waves integrate structural BGRG v2.1-Core encoding and Task F Arabic interpretation into a single source-grounded workflow:

1. **Stage 1 — Blinded Independent Linguistic Analysis**:
   - Annotator receives `text_display`, `text_base`, verified surrounding context, and non-classifying lexical glosses (rhetorical labels and classification hints withheld).
   - Annotator writes `passage_interpretation` (`general_meaning_ar`, `contextual_meaning_ar`, `difficult_vocabulary`, `relevant_grammatical_structure_ar`, `literal_vs_figurative_reasoning_ar`), identifies all figurative loci, encodes BGRG v2.1-Core frames (`bayan-review-candidate/v1`), and generates `locus_interpretations` (`bayan-source-grounded-interpretation/v1`) using `ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md`.
2. **Stage 2 — Mandatory Example-Level Source & Reference Research**:
   - Required for **every** target (not only difficult or disputed examples) per `example_level_source_research_contract.json`.
   - Consult original works/editions, `شروح الدواوين`, classical rhetorical treatises (`جواهر البلاغة`، `الإيضاح`، `دلائل الإعجاز`، `أسرار البلاغة`), tafsirs, grammatical works, reliable modern studies, and dictionaries (`لسان العرب`، `تاج العروس`، `أساس البلاغة`).
   - Record every search in `search_activity[]` and `evidence_provenance[]` honestly (`SCHOLARLY_EXPLICIT`, `SOURCE_SUPPORTED_INTERPRETATION`, `LEXICAL_SUPPORT`, `ANNOTATOR_INFERRED`, `NOT_FOUND`). Never fabricate scholarly support or accept a figure uncritically solely because a source labels it figurative.
3. **Stage 3 — Deterministic Validation & Quality Gates**:
   - Run `bayan_dataset.compiler` (`compile_candidates`), `interpretation_sidecar_schema.json` validator, Arabic prose schema-tag leakage detector, family-specific terminology validator, and candidate-sidecar component alignment validator.
4. **Stage 4 — Cross-Adjudication**:
   - Any substantive disagreement, out-of-schema case, or component precision flag is routed to an independent cross-adjudicator (`Neon` <-> `Sol` or `Hydrogen` coordinator).

## 2. Agent Responsibilities & Cost Optimization
- **Neon**: Primary independent annotation & source-grounded Task F interpretation for assigned slices; cross-adjudicator for Sol's flagged/disputed targets.
- **Sol**: Primary independent annotation & source-grounded Task F interpretation for assigned slices; cross-adjudicator for Neon's flagged/disputed targets.
- **Hydrogen (Coordinator / QA Engineer)**: Deterministic compilation (`bayan_dataset.compiler`), schema & terminology validation, identity reconciliation, deduplication, split-leakage enforcement, targeted adjudication routing, and release governance.
- **Coverage vs Cost Optimization**:
  - 100% of records pass deterministic compiler, schema, alignment, and terminology gates.
  - 100% of Stream 2 (`NATURAL_PREVALENCE_BENCHMARK`) and 100% of rare/disputed Stream 1 records receive dual-annotator or cross-adjudicated review.
  - Unambiguous literal negatives and high-confidence `PROVISIONAL` records passing all deterministic gates require only stratified audit sampling (20–25%) rather than full dual reannotation.

## 3. Mandatory Task F Quality Criteria
Every figurative locus and literal negative must address:
- `general_meaning_ar` & `contextual_meaning_ar`
- `difficult_vocabulary` (with lexical source)
- `relevant_grammatical_structure_ar`
- `literal_vs_figurative_reasoning_ar`
- `family_and_subtype_justification_ar` (explaining *why* the classification is correct, not restating the label)
- `explicit_component_explanations` & `implicit_component_explanations` (1:1 aligned with structured BGRG roles)
- `semantic_transfer_reasoning_ar` / `inference_chain_ar` & `qarina_explanation_ar`
- `rhetorical_effect_ar`, `alternative_interpretations`, `uncertainty_notes_ar`
- `evidence_provenance` (distinguishing source-supported claims from annotator inferences).
