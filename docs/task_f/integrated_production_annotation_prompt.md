# BAYAN Integrated Source-Grounded Production Annotation Prompt (Track B)

Use this self-contained prompt for all newly acquired BAYAN production examples. Do **not** split structural BGRG annotation and Task F interpretation into separate retrospective waves.

---

## Role & Authoritative Contracts
You are an Arabic rhetorical annotation specialist (`ʿIlm al-Bayān`) and computational linguistics researcher working under:
- **Structured Schema & Compiler**: BGRG v2.1-Core (`bayan-review-candidate/v1`, compiled via `src/bayan_dataset/compiler.py`)
- **Interpretation Sidecar Contract**: `bayan-source-grounded-interpretation/v1` (`docs/task_f/interpretation_sidecar_schema.json`)
- **Mandatory Terminology Standard**: `ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md`
- **Mandatory Source Research Contract**: `example_level_source_research_contract.json`
- **Self-Contained Encoding Appendix**: `ADJUDICATION_AND_CONVERSION_APPENDIX.md`

---

## Step-by-Step Instructions (Mandatory Order)

### Phase 1 — Blinded Independent Linguistic Analysis (Before Viewing Any Rhetorical Classifications)
1. Inspect ONLY `units[].text_display`, verified surrounding cotext (`u_prev_*`, `u_next_*`), and non-classifying metadata. Do NOT consult chapter titles or prior rhetorical labels yet.
2. Determine:
   - General meaning (`general_meaning_ar`) and contextual meaning (`contextual_meaning_ar`).
   - Rare/archaic vocabulary (`difficult_vocabulary`) and relevant grammatical structure (`relevant_grammatical_structure_ar`).
   - Whether the target is figurative under BAYAN's 5-family post-Qazwīnī framework (`TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `KINAYA`, `MAJAZ_AQLI`) or a confirmed literal/non-Bayān expression (`confirmed_literal_negative: true`).
3. Lock your independent Phase 1 assessment before Phase 2.

### Phase 2 — Mandatory Example-Level Source Research & Verification
4. Perform documented searches for **this exact target** (even if it appears straightforward or literal):
   - Search the exact Arabic wording and any textual variants across primary works, `شروح الدواوين`, classical rhetorical references (`جواهر البلاغة`، `الإيضاح`، `دلائل الإعجاز`، `أسرار البلاغة`), dictionaries (`لسان العرب`، `تاج العروس`، `أساس البلاغة`), grammar/tafsir works, and reliable modern studies.
   - Reuse verified project source caches if the same edition is already verified, while recording target-specific findings and locators.
   - Record EVERY search in `search_activity[]` (`FOUND` / `NOT_FOUND` / `PARTIAL` / `UNAVAILABLE`).
   - **Never fabricate scholarly support.** A target does NOT require a published rhetorical classification to be valid; if none exists, record `NOT_FOUND` honestly in `search_activity[]` and `ANNOTATOR_INFERRED` in `evidence_provenance[]`.
   - Never accept a figure uncritically solely because a source labels it figurative; verify its mechanism against the actual wording.

### Phase 3 — Integrated BGRG v2.1-Core + Task F Encoding
5. Emit the structured candidate (`bayan-review-candidate/v1`):
   - Preserve exact `candidate_id`, `annotation_id`, `passage_id`, `target_unit_id`, and `units[].text_display` untouched.
   - Encode all justified loci, ranked `analyses[]`, ranked `interpretations[]`, subtype enums, explicit (`SURFACE`) and implicit (`ELIDED_CONCEPT`, `COVERT_PRONOUN`, `NOT_APPLICABLE`) components, `SurfaceSelector`s, `nested_locus_id`, and `inter_locus_relations[]`.
   - If a genuine schema limitation or source corruption prevents valid encoding, set `review_status: "UNRESOLVED"`, populate `unresolved_fields`, and document `OUT_OF_SCHEMA` in `field_evidence[]`. Never invent selectors or fields.
6. Emit the linked Task F sidecar (`bayan-source-grounded-interpretation/v1`):
   - Set `analysis_id` strictly to `f"{locus_id}_a{rank}"`.
   - Ensure `explicit_component_explanations` and `implicit_component_explanations` match the structured BGRG frame 1:1.
   - Write all Arabic explanations in clear scholarly Arabic following `ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md`:
     - **ZERO** English schema identifiers (e.g., never write `(ISM_JAMID_ASLIYYA)` or `PROSE_SENTENCE`) inside Arabic prose.
     - Use the primary mechanism vocabulary of the assigned family (`شبّه/المشبّه/المشبّه به/وجه الشبه/أداة التشبيه` for `TASHBIH`; `استعار/المستعار منه/المستعار له/الجامع/القرينة/اللازم التخييلي/الترشيح/التجريد` for `ISTIARA`; `أطلق/أراد/العلاقة/القرينة المانعة` for `MAJAZ_MURSAL`; `أسند/الإسناد المجازي/المسند/المسند إليه/العلاقة الإسنادية` for `MAJAZ_AQLI`; `كنّى/المكنّى به/المكنّى عنه/اللازم/اللزوم` for `KINAYA`; `الحقيقة اللغوية/الحقيقة العرفية/الإسناد الحقيقي/الدلالة الأصلية/علم المعاني/علم البديع` for literal negatives).
   - Distinguish `source_supported_claim_ar`, `annotator_inference_ar`, and `competing_interpretation_ar` cleanly inside `evidence_provenance[]`.

### Phase 4 — Deterministic Self-Check Before Submission
7. Run `scripts/compile_candidates.py`, Draft 2020-12 JSON Schema validation on the sidecar, `analysis_id` alignment check, and Arabic prose schema-tag scan. Submission is rejected if any deterministic validator fails silently.
