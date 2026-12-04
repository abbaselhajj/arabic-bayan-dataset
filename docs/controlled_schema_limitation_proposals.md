# Controlled Schema Limitation Proposals (BAYAN-017H)

> **Governance Note**: This document is a **controlled architectural proposal** only. No schema redesign is implemented in `BAYAN-017H` (`src/bayan_dataset/schema.py` and `src/bayan_dataset/compiler.py` remain frozen at BGRG v2.1-Core).

## 1. Exact Reconciliation of Wave 001 Schema-Limitation Count (5 vs 6)
In `BAYAN-017G`:
- `wave001_consolidation_summary.json` reported `GENUINE_SCHEMA_LIMITATION: 5` (counting targets whose primary `canonical_disposition` was `GENUINE_SCHEMA_LIMITATION`: `enr_w001_005`, `enr_w001_052`, `enr_w001_071`, `enr_w001_077`, `enr_w001_087`).
- `proposed_next_pilot_plan.md` wrote `"5 genuine schema limitations"` while listing **6** IDs (`enr_w001_005, 052, 071, 077, 087, 095`).
- **Audit Resolution against Canonical Records**:
  - **All 6 targets genuinely exhibit schema limitations**:
    1. `enr_w001_005` (`cand_b04_cls_073`) — `BAYAN-017F` hold `OUT_OF_SCHEMA_EXTERNAL_TENOR` (`canonical_disposition = GENUINE_SCHEMA_LIMITATION`).
    2. `enr_w001_052` (`BAYAN-014J-04-17`) — `BAYAN-017E` `overall_verdict = OUT_OF_SCHEMA`, `out_of_schema = true`, `review_status = UNRESOLVED`, `unresolved_fields = ['interpretations']`.
    3. `enr_w001_071` (`BAYAN-011C-P03-26`) — `BAYAN-017E` `overall_verdict = OUT_OF_SCHEMA`, `out_of_schema = true`, `review_status = UNRESOLVED`, `unresolved_fields = ['interpretations']`.
    4. `enr_w001_077` (`BAYAN-011C-P03-08`) — `BAYAN-017E` `overall_verdict = OUT_OF_SCHEMA`, `out_of_schema = true`, `review_status = UNRESOLVED`, `unresolved_fields = ['interpretations']`.
    5. `enr_w001_087` (`cand_b10b_w2_044`) — `BAYAN-017E` `overall_verdict = OUT_OF_SCHEMA`, `out_of_schema = true`, `review_status = UNRESOLVED`, `unresolved_fields = ['interpretations', 'source.license_tier']`.
    6. `enr_w001_095` (`BAYAN-016D-P05-003`) — `BAYAN-017E` `overall_verdict = MULTIPLE_DEFENSIBLE_READINGS`, **AND** `out_of_schema = true`, `review_status = UNRESOLVED`, `unresolved_fields = ['interpretations']`, `actual_disagreement_categories` includes `UNSUPPORTED_SCHEMA_RELATIONSHIP`.
  - Thus, **6** Wave 001 targets have verified schema limitations (`5` with primary disposition `GENUINE_SCHEMA_LIMITATION` + `1` [`enr_w001_095`] with `MULTIPLE_DEFENSIBLE_READINGS` and `out_of_schema = true`).

---

## 2. Architectural Limitation Categories & Proposals

### Proposal A — Cross-Unit / Discourse-Anchored Non-Qarina Tenors (`TASHBIH` & Pronoun-Anchored `MUFRAD`/`TAMTHILI`)
- **Affected Targets**: `enr_w001_005` (`cand_b04_cls_073`), `enr_w001_052` (`BAYAN-014J-04-17`), `enr_w001_071` (`BAYAN-011C-P03-26`), `enr_w001_077` (`BAYAN-011C-P03-08`).
- **Observed Gap**:
  - BGRG v2.1-Core `compiler.py` restricts non-`qarina` `SurfaceSelector`s (such as `mushabbah` in `TashbihFrame`) to `target_unit_id`, and rejects `CONTEXT_DEPENDENT` when required cotext is external or unlinked.
  - In classical poetry (`أبو تمام` in `005`, `052`, `071`, `077`), a `TASHBIH/TAMTHILI` or `TASHBIH/MUFRAD` inside `u_target` compares an entity or scene whose `mushabbah` (or pronominal antecedent) appears in `u_prev_0` (preceding bayt), while `u_target` carries the vehicle (`المشبّه به`) or continuation (`مكفهراً على الحوادث...`).
- **Representational Requirement**:
  - Allow `SurfaceSelector` / `BaseSlice` on `mushabbah` (and `coref_clitic_slices`) to reference `u_prev_*` when `u_prev_*` is present in `PassageRecord.units`, **with** `locus_slices` remaining anchored on `target_unit_id` (or an explicit `cross_unit_role_refs` flag) and allowing `CONTEXT_DEPENDENT` on `TashbihFrame` when an accompanying `u_prev` unit supplies the antecedent.
- **Backward Compatibility**:
  - Fully additive (`Optional` cross-unit reference permission when `len(units) > 1`); existing single-unit `v2.1` records remain 100% valid unchanged.

### Proposal B — Situational / Proverbial `Qarina` Representation for `ISTIARA/TAMTHILIYYA` (الاستعارة التمثيلية المثلية)
- **Affected Target**: `enr_w001_087` (`cand_b10b_w2_044`: `مَتَى يَبْلُغُ الْبُنْيَانُ يَوْمًا تَمَامَهُ إِذَا كُنْتَ تَبْنِيهِ وَغَيْرُكَ يَهْدِمُ`).
- **Observed Gap**:
  - Proverbial `استعارة تمثيلية` (as cited by al-Hāshimī in *Jawāhir al-Balāgha*) applies a complete literal scene to an external situational context (`المقام` / `القرينة الحالية`) without any lexical `qarina` word inside the bayt itself.
  - Current `QarinaSpec` allows `HALIYYA_CONTEXT` with `anchor_slices=[]`, **yet** requires `explanation_ar` and lacks a structured `proverbial_application` / `tamthil_istiara` subtype on `IstiaraFrame` (currently `mention_mode` only has `TASRIHIYYA | MAKNIYYA`, not `TAMTHILIYYA`, and `QarinaSpec` for `HALIYYA_CONTEXT` needs verified discourse-situation grounding when `units` has only 1 unit).
- **Representational Requirement**:
  - Add `TAMTHILIYYA` (or `scene_level_istiara: bool`) to `IstiaraFrame`, and allow `HALIYYA_CONTEXT` with `maqam_note_ar` / verified `situational_context_ar` without fabricating `anchor_slices` inside `u_target`.
- **Backward Compatibility**:
  - Additive enum value + optional `situational_context_ar`; existing `TASRIHIYYA` and `MAKNIYYA` records remain unaffected.

### Proposal C — Truncated/Scoped Qur'anic or Discourse Clause `Qarina` & Interpretive Polysemy Scope
- **Affected Target**: `enr_w001_095` (`BAYAN-016D-P05-003`: `وَالسَّارِقُ وَالسَّارِقَةُ فَاقْطَعُوا أَيْدِيَهُمَا`).
- **Observed Gap**:
  - Also involves a truncated/short target where `القرينة` determining `مجاز مرسل علاقته الكلية` (`أيديهما` -> الكف/الرسغ) is **extra-textual legal/tafsir consensus** (`القرينة الشرعية/العرفية` outside the ayah excerpt) rather than an in-unit lexical anchor, alongside a competing literal lexical-scope reading (`الحقيقة العرفية`/`الشرعية`).
- **Representational Requirement**:
  - Allow `QarinaSpec.clue_nature` to represent `MAQAMIYYA_SHARIYYA_OR_URFIYYA` (contextual/legal/conventional clue external to the unit text) with structured `evidence_provenance` citation rather than forcing a dummy `anchor_slice` or `UNRESOLVED`.
- **Backward Compatibility**:
  - Additive enum option in `QarinaSpec.clue_nature`; no breaking changes to `v2.1` records.

### Proposal D — Compound `KINAYA/NISBA` Multi-Word Intermediary (`الواسطة`) & Relational Attachment (Review Flag Reference)
- **Motivating Target**: `enr_w001_015` (`BAYAN-014V-P03-003`: `بنى المجد بيتًا فاستقر عماده علينا فأعيا الناس أن يتحولا` — pending human-observed specialist adjudication; **not** yet classified as an unrepresentable schema limitation).
- **Potential Requirement (pending specialist verdict)**:
  - `KinayaNisbaTarget` has `explicit_sifa`, `explicit_locus_container` (`الواسطة`), and `mawsuf_anchor`. If specialist adjudication confirms that `الواسطة` requires distinguishing the *entity* (`بيتًا` / `عماده`) from the *relational predicate* (`فاستقر عماده علينا`) or `prepositional_attachment` (`علينا`), a future schema revision may add an optional `relational_predicate_selectors` field to `KinayaNisbaTarget`.

---

## 3. Governance Rule
Any future BGRG schema update (`v2.2`) addressing Proposals A–D MUST be proposed in a dedicated schema RFC branch, accompanied by full migration/compatibility tests, and explicitly authorized by the project coordinator before implementation.
