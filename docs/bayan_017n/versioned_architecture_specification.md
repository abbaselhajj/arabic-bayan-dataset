# BGRG v2.2-exp Versioned Architecture Specification

**Status**: Experimental (`schema_version = "2.2.0-exp"`, input contract `"bayan-review-candidate/v2.2-exp"`).  
**Baseline**: Backward-compatible additive extension of BGRG v2.1-Core (`"2.1.0"`).

## 1. Preserved Invariants
- All 5 rhetorical families (`TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `MAJAZ_AQLI`, `KINAYA`) and all subtypes.
- Structured explicit/implicit roles, `RealizationKind`, exact Unicode `BaseSlice` standoff offsets on `text_base`, `SurfaceSelector`, ranked `interpretations[]` and `analyses[]`, `single_sentence_fallback`, `hard_negative_cues`, and Tasks A–F.
- Deterministic `compute_passage_id` (`bgrg-passage-id/v1`) is invariant across `"2.1.0"` and `"2.2.0-exp"`.
- Historical `"2.1.0"` records are validated under strict v2.1-Core rules.

## 2. Additive Extensions in `2.2.0-exp`

1. **Schema Versioning**:
   - `PassageRecord.schema_version` and `UnitAnnotationRecord.schema_version` accept `Literal["2.1.0", "2.2.0-exp"]`.
   - `ReviewedCandidateRecord.input_schema_version` accepts `"bayan-review-candidate/v1"` (compiles to `"2.1.0"`) and `"bayan-review-candidate/v2.2-exp"` (compiles to `"2.2.0-exp"`).
2. **Extra-Textual `QarinaSpec.clue_nature` Values** (`2.2.0-exp` only):
   - `"HALIYYA_MAQAMIYYA"`: Situational/proverbial *qarīna* (`القرينة الحالية / المقامية`), e.g. proverbial `ISTIARA/TAMTHILIYYA`.
   - `"URFIYYA_SHARIYYA"`: Extra-textual conventional/legal *qarīna* (`القرينة العرفية / الشرعية`).
   - Both allow `anchor_slices = []`, require non-empty `explanation_ar`, and require `context_sufficiency == "CONTEXT_DEPENDENT"`.
3. **Cross-Unit `CONTEXT_DEPENDENT` Components & `TashbihFrame`** (`2.2.0-exp` only):
   - `RhetoricalLocus.context_dependency_kind`: Optional `Literal["CROSS_UNIT_COTEXT", "EXTERNAL_OMITTED_COTEXT", "MAQAMI_SITUATIONAL", "SHARI_URFI_EXTRA_TEXTUAL"]`.
   - `CONTEXT_DEPENDENT` loci in `2.2.0-exp` may reference neighboring `PassageUnit`s in `extent_slices`, `coref_clitic_slices`, and secondary `locus_slices`, provided at least one `locus_slice` remains anchored in `target_unit_id`.
   - `CONTEXT_DEPENDENT` `TashbihFrame` is permitted when grounded by external-unit slices or `context_dependency_kind`.
   - `SELF_CONTAINED` loci remain strictly confined to `target_unit_id`.
4. **Optional `KinayaNisbaTarget.relational_predicate`** (`2.2.0-exp` only):
   - Optional `RhetoricalArgument` capturing the relational/prepositional predicate linking `explicit_locus_container` (`الواسطة`) to `mawsuf_anchor`, exported as `target.relational_predicate` in `consolidation._iter_frame_arguments`.
