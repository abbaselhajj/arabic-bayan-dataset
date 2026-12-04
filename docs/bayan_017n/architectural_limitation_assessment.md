# BAYAN-017N: Architectural Limitation Assessment

## 1. Reconciliation of Wave 001 Schema-Limitation Counts (5 vs 6)

Inspection of `BAYAN-017G` (`wave001_consolidation_summary.json`, `proposed_next_pilot_plan.md`), `BAYAN-017H` (`controlled_schema_limitation_proposals.md`, `wave001_remaining_blocker_inventory.jsonl`), and `BAYAN_internal_enriched_v0.8.0-rc1` confirms:
- `wave001_consolidation_summary.json` reported **`GENUINE_SCHEMA_LIMITATION: 5`**, counting only targets whose primary `canonical_disposition` was `GENUINE_SCHEMA_LIMITATION` (`enr_w001_005`, `enr_w001_052`, `enr_w001_071`, `enr_w001_077`, `enr_w001_087`).
- `proposed_next_pilot_plan.md` wrote `"5 genuine schema limitations"` while listing **6** target IDs (`enr_w001_005`, `052`, `071`, `077`, `087`, `095`).
- The 6th target, `enr_w001_095` (`BAYAN-016D-P05-003`), has primary `canonical_disposition = MULTIPLE_DEFENSIBLE_READINGS` **and** `genuine_schema_limitation = true` (`out_of_schema = true`, `UNSUPPORTED_SCHEMA_RELATIONSHIP`).

## 2. Four-Way Classification of Investigated Targets

We audited all 6 reconciled schema-limitation targets plus 4 related blocker/precision targets (`enr_w001_015`, `035`, `075`, `097`), distinguishing:
1. **Incorrect linguistic annotations**
2. **Incorrect usage of existing schema capabilities**
3. **Missing source context**
4. **Genuine architectural limitations** *(only this category warrants schema extension)*

| Target ID | Candidate ID | Primary Disposition | Audit Classification | Summary & Architectural Verdict |
| :--- | :--- | :--- | :--- | :--- |
| `enr_w001_052` | `BAYAN-014J-04-17` | `GENUINE_SCHEMA_LIMITATION` | **Genuine Architectural Limitation** | `TASHBIH/TAMTHILI` in `u_target` (`أوقدتها ... كما يلوح الضياء`) with `CONTEXT_DEPENDENT` and enclitic `ها` coreferent with `نارها` in `u_prev` (present in `units`). Blocked by `CONTEXT_DEPENDENT_TASHBIH_UNSUPPORTED` and `EXTERNAL_NON_QARINA_SPAN_UNSUPPORTED`. |
| `enr_w001_071` | `BAYAN-011C-P03-26` | `GENUINE_SCHEMA_LIMITATION` | **Genuine Architectural Limitation** + Missing Source Context | `TASHBIH/MUFRAD` with `COVERT_PRONOUN` `mushabbah` (`عرا`) whose antecedent is in omitted `u_prev`. Even without `u_prev`, `CONTEXT_DEPENDENT` on `TashbihFrame` is blocked by v2.1-Core. |
| `enr_w001_077` | `BAYAN-011C-P03-08` | `GENUINE_SCHEMA_LIMITATION` | **Genuine Architectural Limitation** | Multi-unit `TASHBIH/TAMTHILI` spanning `u_prev` (`فكأن المنون تردي بنا أرعن...`) and `u_target` (`مكفهرا على الحوادث...`). Blocked by `EXTERNAL_NON_QARINA_SPAN_UNSUPPORTED` and `CONTEXT_DEPENDENT_TASHBIH_UNSUPPORTED`. |
| `enr_w001_087` | `cand_b10b_w2_044` | `GENUINE_SCHEMA_LIMITATION` | **Genuine Architectural Limitation** (+ Independent Rights Hold) | Proverbial `ISTIARA/TAMTHILIYYA` (`متى يبلغ البنيان...`) in single-unit `u0` with situational `qarina` (`المقام`). Blocked because `SIYAQIYYA_KHARIJIYYA` requires non-empty `anchor_slices` in a neighboring `PassageUnit`. (`source.license_tier` remains a separate rights hold.) |
| `enr_w001_095` | `BAYAN-016D-P05-003` | `MULTIPLE_DEFENSIBLE_READINGS` | **Genuine Architectural Limitation** | `MAJAZ_MURSAL/KULLIYYA` (`فاقطعوا أيديهما`) with extra-textual legal/conventional `qarina` (`القرينة الشرعية/العرفية`), alongside literal reading (`interpretation_rank=2`). Blocked by `SIYAQIYYA_KHARIJIYYA` requiring neighboring-unit `anchor_slices`. |
| `enr_w001_005` | `cand_b04_cls_073` | `GENUINE_SCHEMA_LIMITATION` | **Missing Source Context** (triggers **Genuine Limitation** once `u_prev` is added) | Current record has only `u0` (`وكذاك لم تفرط كآبة عاطل...`); local `MAJAZ_AQLI` / `ISTIARA` is already valid in v2.1-Core. The extended `TASHBIH` across `u_prev`+`u0` lacks `u_prev` in `units`; once supplied, it uses the same cross-unit `TASHBIH` extension as `052`/`077`. |
| `enr_w001_015` | `BAYAN-014V-P03-003` | `UNRESOLVED_ANALYSIS` | **Linguistic Verification / Guideline Clarification** (+ Optional `relational_predicate`) | `KINAYA/NISBA` (`بنى المجد بيتا فاستقر عماده علينا`) + `ISTIARA/MAKNIYYA`. `explicit_locus_container` (`الواسطة`) and `SHARED_PIVOT_MURAKKABA` already exist in v2.1-Core; optional `relational_predicate` on `KinayaNisbaTarget` cleanly separates the relational predicate (`فاستقر عماده`) from the container (`بيتا`) without settling the scholarly choice. |
| `enr_w001_075` | `BAYAN-016D-P05-011` | `ADJUDICATED_CORRECTED_ANALYSIS` | **Missing Source Context** | Needs full poem from Dīwān al-'Azāzī to adjudicate `ISTIARA` vs `MAJAZ_AQLI` vs `MAJAZ_MURSAL`. No schema gap. |
| `enr_w001_097` | `BAYAN-014E-06-004` | `SOURCE_CORRECTION_REQUIRED` | **Missing/Truncated Source Text** | Truncated excerpt (`أن وراء الفدام` missing `صفو المدام` and apodosis). No schema gap. |
| `enr_w001_035` | `BAYAN-014J-02-13` | `UNRESOLVED_ANALYSIS` | **Disputed Linguistic Reading** | Viable figurative vs literal readings of `أسدلت`. No schema gap. |

## 3. Specific Architectural Findings

1. **Explicit rhetorical components outside `target_unit_id`**: Genuine limitation for `CONTEXT_DEPENDENT` figures (especially `TASHBIH`) whose components or coreferent clitics span `u_prev`/`u_target`/`u_next`. Resolved in `2.2.0-exp` by permitting cross-unit slices inside `CONTEXT_DEPENDENT` loci while requiring at least one `locus_slice` in `target_unit_id`.
2. **Context-dependent figures & `single_sentence_fallback`**: `single_sentence_fallback` (`SAME_AS_PRIMARY` vs `LITERAL_DEFAULT_INSUFFICIENT_QARINA`) remains preserved. `CONTEXT_DEPENDENT` `TashbihFrame` is now permitted in `2.2.0-exp` when grounded by external-unit slices or `context_dependency_kind`.
3. **Extra-textual `qarina` (`HALIYYA_MAQAMIYYA`, `URFIYYA_SHARIYYA`)**: Genuine limitation for single-unit proverbial `ISTIARA/TAMTHILIYYA` and excerpted `MAJAZ_MURSAL`. Resolved by adding these two `clue_nature` values (requiring non-empty `explanation_ar`, allowing `anchor_slices = []`) without altering `SIYAQIYYA_KHARIJIYYA`.
4. **`KINAYA/NISBA` & `الواسطة`**: Existing `explicit_locus_container` handles `الواسطة`; an optional `relational_predicate` field on `KinayaNisbaTarget` (`2.2.0-exp`) supports compound relational predicates without breaking v2.1-Core.
5. **Discontinuous & multi-unit components**: Intra-unit discontinuous spans are already supported via `List[BaseSlice]` (`72` multi-slice loci in `annotations.jsonl`). Multi-unit components are now supported in `2.2.0-exp` under `CONTEXT_DEPENDENT`.
6. **`InterLocusRelation`**: Existing relations (`COORDINATED_PARALLEL`, `EXTENDS_MUMTADDA`, `SHARED_PIVOT_MURAKKABA`, `CONTRASTIVE_MUQABALA`) plus `nested_locus_id` are sufficient; no new relation enum values are warranted.
