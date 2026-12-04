# Revised Annotation Guidelines (BGRG v2.2-exp Addendum)

1. **Cross-Unit `TASHBIH` & Coreferential Clitics**:
   - When a target bayt or sentence relies on an antecedent or tenor in `u_prev` / `u_next` present in `PassageRecord.units`, set `context_sufficiency = "CONTEXT_DEPENDENT"`, `context_dependency_kind = "CROSS_UNIT_COTEXT"`, and keep at least one `locus_selector` anchored in `target_unit_id`.
   - If the antecedent unit is omitted from `units`, use `context_dependency_kind = "EXTERNAL_OMITTED_COTEXT"` and `COVERT_PRONOUN` / `ELIDED_CONCEPT` with `concept_gloss_ar`; never fabricate external `SurfaceSelector`s for unincluded units.
2. **Situational & Extra-Textual `Qarina`**:
   - For proverbial `ISTIARA/TAMTHILIYYA` without an in-text lexical *qarīna*, use `clue_nature = "HALIYYA_MAQAMIYYA"` with `anchor_selectors = []`, `context_sufficiency = "CONTEXT_DEPENDENT"`, `context_dependency_kind = "MAQAMI_SITUATIONAL"`, and a clear `explanation_ar` (plus `source.maqam_note_ar` when available).
   - For excerpted legal/conventional readings (`القرينة الشرعية / العرفية`), use `clue_nature = "URFIYYA_SHARIYYA"` with `context_dependency_kind = "SHARI_URFI_EXTRA_TEXTUAL"` and preserve competing literal/figurative readings as ranked `interpretations[]`.
3. **`KINAYA/NISBA` & `الواسطة`**:
   - `explicit_locus_container` encodes the intermediary entity (`الواسطة`, e.g., `بيتا` or `عماده`).
   - `mawsuf_anchor` encodes the attributed pronoun/noun (`نا` in `علينا`).
   - Use optional `relational_predicate` only when a compound clause/predicate (`فاستقر عماده`) mediates the attribution and needs explicit separation from `explicit_locus_container`.
   - Co-occurring figures sharing a pivot (e.g., `ISTIARA/MAKNIYYA` inside `KINAYA/NISBA`) should be linked via `InterLocusRelation(relation="SHARED_PIVOT_MURAKKABA")`.
