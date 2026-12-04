# BAYAN Mandatory Adjudication, BGRG Conversion & Sidecar Appendix (Self-Contained)

This appendix is embedded directly in every BAYAN Wave package and follow-up review package so adjudicators and annotators never depend on an external missing appendix.

## 1. Authoritative Output Contracts
Every completed target MUST emit:
1. A structured candidate conforming strictly to `bayan-review-candidate/v1` (`src/bayan_dataset/schema.py` + `src/bayan_dataset/compiler.py`).
2. A linked Task F interpretation sidecar conforming strictly to `bayan-source-grounded-interpretation/v1` (`docs/task_f/interpretation_sidecar_schema.json`).
3. Canonical `analysis_id` alignment: every entry in `locus_interpretations[]` MUST use `analysis_id = f"{locus_id}_a{rank}"` matching `interpretations[*].loci[*].analyses[*]`.

## 2. Non-Fabrication & Unresolved Rules
- **NEVER** invent missing selectors, ontological categories, `qarina` anchors, or scholarly citations.
- If a genuine schema limitation prevents lossless BGRG v2.1-Core encoding (e.g., external-unit `TASHBIH` tenor, cross-clause `KINAYA/NISBA` intermediary, missing contextual unit), set `review_status = "UNRESOLVED"`, add the affected path to `unresolved_fields`, attach a `field_evidence` entry with `status = "OUT_OF_SCHEMA"`, and document the exact gap in `review_notes` and `uncertainty_notes_ar`.
- If source text truncation or witness corruption prevents verification, set `review_status = "UNRESOLVED"` and record a `source_context_correction_proposals` entry.
- If licensing/rights clearance is disputed or pending (`source.license_tier`), retain `"source.license_tier"` in `unresolved_fields` and log in `source_verification_ledger`.

## 3. Recovered-Format Conversion Rules (for Wave 001 `017F` Follow-Ups)
When converting a recovered adjudication record (`adjudication_decisions.jsonl`) into `bayan-review-candidate/v1`:
1. Preserve `candidate_id`, `annotation_id`, `passage_id`, `target_unit_id`, and exact `units[].text_display`.
2. Explicitly recover `SliceGranularity`, `head_selector` vs `extent_selectors`, 16-class `OntologicalCategory`, `qarina.clue_nature` + `anchor_selectors`, `school_basis`, `novelty_tier`, and subtype enums (`scope`, `mention_mode`, `locus_morphology`, `alaqa`, `isnad_alaqa`, `target_kind`, `inference_tier`, `polarity`).
3. Ensure `explicit_component_explanations` and `implicit_component_explanations` in the Task F sidecar correspond 1:1 to the `SURFACE` and `ELIDED_CONCEPT` roles in the BGRG frame.
4. Keep all Arabic explanations compliant with `ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md` (zero English schema identifiers inside Arabic prose).

## 4. Literal Negative & Alternative Reading Rules
- Confirmed literal negatives MUST have `confirmed_literal_negative: true`, zero figurative loci, and explicit Arabic literal/non-Bayan justification (`الحقيقة اللغوية` / `الحقيقة العرفية` / `الإسناد الحقيقي` / `الدلالة الأصلية`).
- Multiple defensible classical readings (`توجيهات بلاغية`) MUST be preserved via ranked `analyses[]` (`rank: 1, 2, ...`) or ranked `interpretations[]` (`interpretation_rank: 1, 2, ...`) rather than silently collapsed.
