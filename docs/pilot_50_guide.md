# BGRG v2.1-Core — Pilot-50 Authoring Quick-Reference

Fast operational guide for hand-authoring our first 50 real passages in `data/pilot_50/` (`passages.jsonl` + `annotations.jsonl`).

---

## 1. Fast 3-Step Workflow & v2.1-Core Profile

1. **Sanitize & slice on `text_base`** (never count offsets on vocalized `text_display`):
   ```bash
   python3 -c '
   import re
   from bayan_dataset import sanitize_display_text, project_to_base
   d = sanitize_display_text("العِلْمُ نُورٌ.")
   b, _ = project_to_base(d)
   print("display:", d, "\nbase   :", b)
   print([(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", b)])
   '
   ```
2. **Append JSON lines** to `data/pilot_50/passages.jsonl` (once per passage) and `data/pilot_50/annotations.jsonl` (one record per annotated unit).
3. **Validate continuously**: `python scripts/validate_store.py data/pilot_50/`

**BGRG v2.1-Core Low-Friction Defaults (omit unless needed):**
- **Omit** `head_slice` (`extent_slices` is the primary required surface anchor).
- **Omit** `category` / `implied_*_category` (`OntologicalCategory` is optional everywhere, including on `ELIDED_CONCEPT` when `concept_gloss_ar` is given).
- **Omit** `single_sentence_fallback` (auto-derived from `context_sufficiency`), `NOT_APPLICABLE` pillars (`shared_adat`, `shared_wajh`, `lafz_mustaar` on `MAKNIYYA`, `lazima_takhyiliyya` on `TASRIHIYYA`), `nested_locus_id`, `inter_locus_relations`, `MAJAZ_AQLI`, and secondary `interpretations[]` / `analyses[]`.

---

## 2. The 4 Clitic Boundary Rules (قواعد حدود اللواصق على `text_base`)

| # | Rule | Convention & `granularity` | Example on `text_base` |
| :- | :--- | :--- | :--- |
| **1** | **Definite Article (`الـ`)** | **Keep attached** to the noun (`WORD`, or `SUBWORD_STEM` only if another clitic was stripped). | `المنية` `[6, 12]` (`WORD`); in `والكرم` strip `و` -> `الكرم` (`SUBWORD_STEM`) |
| **2** | **Proclitics (`و، ف، ب، ك، ل، س`)** | **Strip** discourse/conjunction prefixes (`و، ف`) and future `سـ` on verbs (`سيبتسم` -> `يبتسم` `SUBWORD_STEM`). **Strip** prepositional `بـ`/`لـ` when governing a single-word `lafz_mustaar`/`lafz_majazi` (`بحبل` -> `حبل` `SUBWORD_STEM`; note orthographic `لـ + الـ -> للـ`, e.g. `للنور` -> stem `لنور` after initial `ل`). **Split** `كـ` when it is `أداة التشبيه` or `TRAP_TAXONOMIC_KAF`. | `وابتسمت` -> `ابتسمت` `[1, 7]` (`SUBWORD_STEM`)<br>`كالنور` -> `ك` (`SUBWORD_PROCLITIC`) + `النور` (`SUBWORD_STEM`) |
| **3** | **Pronominal Enclitics (`ـه، ـها، ـهم، ـك، ـي، ـنا`)** | **Split** into `SUBWORD_STEM` + `SUBWORD_ENCLITIC` whenever the pronoun fills a distinct role (`coref_clitic_slices`, `mawsuf_anchor`). Keep whole (`WORD`) if undifferentiated. | `أظفارها` -> `أظفار` `[13, 18]` (`SUBWORD_STEM`) + `ها` `[18, 20]` (`SUBWORD_ENCLITIC` in `mustaar_lahu.coref_clitic_slices`) |
| **4** | **Multi-Word & Discontinuous Spans** | Use `PHRASE` for noun/prep phrases, `CLAUSE` for predicative clauses. For discontinuous constituents, pass **ordered, non-overlapping slices**—omit intervening words/conjunctions. | `قلوب الطير رطبا ويابسا` -> pair 2 `extent_slices`: `["قلوب الطير" (PHRASE), "يابسا" (SUBWORD_STEM)]` |

---

## 3. Qazwīnī Tie-Breakers (ضوابط الحسم على مذهب الجمهور والقزويني)

1. **`Majāz` vs `Kināya` (`قرينة مانعة` Gate):**
   - Literal truth **impossible** in context (`blocks_literal_meaning: true`) -> **`ISTIARA`** (similarity relation `المشابهة`) or **`MAJAZ_MURSAL`** (non-similarity relation: `JUZIYYA`, `MAHALLIYYA`, `SABABIYYA`, etc.).
   - Literal truth **possible** alongside intended implication (`blocks_literal_meaning: false`, e.g. `نظيف اليد`, `المجد بين ثوبيه`) -> **`KINAYA`** (`SIFA`, `MAWSUF`, or `NISBA`).
2. **`Tashbīh Balīgh` vs `Istiʿāra` (Both Poles vs One Pole):**
   - **Both** `mushabbah` and `mushabbah_bihi` appear on the surface (`العلم نور`, `نور العلم`) -> **`TASHBIH`** (`BALIGH` with `baligh_syntax`), **never** `ISTIARA`. Note: `baligh_syntax: "MUBTADA_KHABAR"` covers *المبتدأ والخبر وما أصلهما ذلك* (including `إنّ وأخواتها`, `كان وأخواتها`, and `ظنّ وأخواتها`).
   - **Only vehicle** (`المشبه به`) surfaced (`رأيت أسدا يخطب`) -> **`ISTIARA` (`TASRIHIYYA`)**.
   - **Only tenor** (`المشبه`) surfaced + attribute of elided vehicle (`أنشبت المنية أظفارها`) -> **`ISTIARA` (`MAKNIYYA`)**.
3. **Qarīna vs Tarshīḥ Disjointness (عدم التداخل):**
   - Put only the minimal literal-blocking clue in `qarina.anchor_slices` (`أظفار`). Put extra vehicle-aligned extensions (`أنشبت`) in `extensions: [{"kind": "TARSHIH", ...}]` with **0 character overlap** against `qarina.anchor_slices`.
4. **Dead Metaphors (`حقيقة عرفية`) vs Active Bayān:**
   - Conventionalized MSA terms in `lexicons/frozen_urfiyya_lexicon.json` (`رأس المال`, `جدول الأعمال`, `خارطة طريق`, `تتصدر`) get **0 loci**; log them in `hard_negative_cues` (`TRAP_HAQIQA_URFIYYA_DEAD` + `lexicon_entry_id`) unless freshly revived by novel `TARSHIH` (`novelty_tier: "REVIVED_BY_TARSHIH"`).
5. **Context Gate (`SELF_CONTAINED` vs `CONTEXT_DEPENDENT`):**
   - Default to `SELF_CONTAINED`—including single-unit passages that carry situational metadata in `maqam_note_ar`. Reserve `CONTEXT_DEPENDENT` + `clue_nature: "SIYAQIYYA_KHARIJIYYA"` + `explanation_ar` **strictly** for multi-unit passages where an anchored slice lies in a neighboring `PassageUnit` (`u0`, `u2`, etc.).
   - For `KINAYA`, `CONTEXT_DEPENDENT` loci still require a non-null `qarina` with `clue_nature: "SIYAQIYYA_KHARIJIYYA"`, `blocks_literal_meaning: false`, an external-unit anchor slice, and `explanation_ar`—missing external context must not be downgraded to `SELF_CONTAINED`.
6. **Unknown vs Inapplicable vs Confirmed Absent (`KinayaFrame` & Missing Evidence):**
   - **Unknown / unspecified (`null` / omitted):** On `KinayaFrame`, `inference_tier` (`QARIBA` / `BAIDA_TALWIH`) and `qarina` are optional (`None` by default). Omit them whenever the source or evidence does not establish them—never fabricate an inference tier or cue, and never convert missing evidence into a negative/literal (`loci: []`) record. When `qarina` is supplied on `KinayaFrame`, `blocks_literal_meaning: false` remains mandatory.
   - **Inapplicable (`NOT_APPLICABLE`):** Used on structural frame roles that cannot occur in a subtype (e.g., `lafz_mustaar` in `MAKNIYYA`, `lazima_takhyiliyya` in `TASRIHIYYA`), not for missing evidence.
   - **Confirmed absent / literal (`loci: []`):** Reserved strictly for verified literal units after full review.

---

## 4. Copy-Paste BGRG v2.1-Core JSON Templates

### A. Layer 1 Passage (`passages.jsonl`)
```json
{"passage_id": "psg_pilot_001", "doc_work_id": "work_001", "split_cluster_id": "cluster_001", "stream_pool": "NATURAL_PREVALENCE_BENCHMARK", "license_tier": "COMMERCIAL_CORE", "license_spdx": "CC-BY-4.0", "source_provenance": "Source-Citation-CC-BY-4.0", "text_register": "MSA_EXPOSITORY", "units": [{"unit_id": "u0", "unit_index": 0, "unit_kind": "PROSE_SENTENCE", "text_display": "العِلْمُ نُورٌ.", "text_base": "العلم نور."}]}
```

### B. `TASHBIH` (`annotations.jsonl` — unambiguous `BALIGH` on `"العِلْمُ نُورٌ."` / `"العلم نور."`)
```json
{"annotation_id": "ann_pilot_001_u0", "passage_id": "psg_pilot_001", "target_unit_id": "u0", "interpretations": [{"loci": [{"locus_id": "loc_1", "context_sufficiency": "SELF_CONTAINED", "locus_slices": [{"unit_id": "u0", "start": 0, "end": 9, "text": "العلم نور", "granularity": "CLAUSE"}], "analyses": [{"frame": {"frame_type": "TASHBIH", "scope": "MUFRAD", "pairings": [{"pair_id": "p1", "mushabbah": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 0, "end": 5, "text": "العلم", "granularity": "WORD"}]}, "mushabbah_bihi": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 6, "end": 9, "text": "نور", "granularity": "WORD"}]}, "pair_wajh": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "الهداية وكشف الجهالة"}, "baligh_syntax": "MUBTADA_KHABAR"}]}}]}]}]}
```

### C. `ISTIARA` (`MAKNIYYA` on `"أنشبت المنية أظفارها"` — for `TASRIHIYYA`, set `lafz_mustaar` & `mustaar_minhu` to `SURFACE`, set `mustaar_lahu` to `ELIDED_CONCEPT`, **omit** `lazima_takhyiliyya` (`NOT_APPLICABLE`), and set `locus_morphology` to match the borrowed word: `ISM_JAMID_ASLIYYA`, `FIL_TABAIYYA`, `MUSHTAQ_TABAIYYA`, or `HARF_TABAIYYA`)
```json
{"annotation_id": "ann_pilot_002_u0", "passage_id": "psg_pilot_002", "target_unit_id": "u0", "interpretations": [{"loci": [{"locus_id": "loc_1", "context_sufficiency": "SELF_CONTAINED", "locus_slices": [{"unit_id": "u0", "start": 0, "end": 5, "text": "أنشبت", "granularity": "WORD"}, {"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"}, {"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}, {"unit_id": "u0", "start": 18, "end": 20, "text": "ها", "granularity": "SUBWORD_ENCLITIC"}], "analyses": [{"frame": {"frame_type": "ISTIARA", "mention_mode": "MAKNIYYA", "locus_morphology": "ISM_JAMID_ASLIYYA", "mustaar_lahu": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"}], "coref_clitic_slices": [{"unit_id": "u0", "start": 18, "end": 20, "text": "ها", "granularity": "SUBWORD_ENCLITIC"}]}, "mustaar_minhu": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "سبع مفترس"}, "lazima_takhyiliyya": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}]}, "jami": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "الاغتيال القسري"}, "qarina": {"clue_nature": "LAFZIYYA", "blocks_literal_meaning": true, "anchor_slices": [{"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}]}, "extensions": [{"kind": "TARSHIH", "slices": [{"unit_id": "u0", "start": 0, "end": 5, "text": "أنشبت", "granularity": "WORD"}]}]}}]}]}]}
```

### D. `MAJAZ_MURSAL` (`"ألقى الخطيب كلمة مؤثرة"`) & `KINAYA` (`"القاضي نظيف اليد"`)
```json
{"annotation_id": "ann_pilot_003_u0", "passage_id": "psg_pilot_003", "target_unit_id": "u0", "interpretations": [{"loci": [{"locus_id": "loc_1", "context_sufficiency": "SELF_CONTAINED", "locus_slices": [{"unit_id": "u0", "start": 12, "end": 16, "text": "كلمة", "granularity": "WORD"}], "analyses": [{"frame": {"frame_type": "MAJAZ_MURSAL", "alaqa": "JUZIYYA", "lafz_majazi": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 12, "end": 16, "text": "كلمة", "granularity": "WORD"}]}, "mana_haqiqi_murad": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "خطبة كاملة"}, "qarina": {"clue_nature": "LAFZIYYA", "blocks_literal_meaning": true, "anchor_slices": [{"unit_id": "u0", "start": 0, "end": 4, "text": "ألقى", "granularity": "WORD"}]}}}]}]}]}
```
```json
{"annotation_id": "ann_pilot_004_u0", "passage_id": "psg_pilot_004", "target_unit_id": "u0", "interpretations": [{"loci": [{"locus_id": "loc_1", "context_sufficiency": "SELF_CONTAINED", "locus_slices": [{"unit_id": "u0", "start": 7, "end": 16, "text": "نظيف اليد", "granularity": "PHRASE"}], "analyses": [{"frame": {"frame_type": "KINAYA", "inference_tier": "QARIBA", "makni_bihi_surface": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 7, "end": 16, "text": "نظيف اليد", "granularity": "PHRASE"}]}, "target": {"target_kind": "SIFA", "implied_sifa_gloss_ar": "النزاهة والعفة عن الرشوة", "mawsuf_bearer": {"realization": "SURFACE", "extent_slices": [{"unit_id": "u0", "start": 0, "end": 6, "text": "القاضي", "granularity": "WORD"}]}}, "qarina": {"clue_nature": "TARKIBIYYA_DAKHILIYYA", "blocks_literal_meaning": false}}}]}]}]}
```

### E. Literal / Hard-Negative Unit (`"وضعت اللجنة خارطة طريق كإطار عملي"`)
```json
{"annotation_id": "ann_pilot_005_u0", "passage_id": "psg_pilot_005", "target_unit_id": "u0", "hard_negative_cues": [{"trap_type": "TRAP_HAQIQA_URFIYYA_DEAD", "slices": [{"unit_id": "u0", "start": 12, "end": 22, "text": "خارطة طريق", "granularity": "PHRASE"}], "lexicon_entry_id": "urf_lex_0007_kharitat_tariq"}, {"trap_type": "TRAP_TAXONOMIC_KAF", "slices": [{"unit_id": "u0", "start": 23, "end": 24, "text": "ك", "granularity": "SUBWORD_PROCLITIC"}], "reason_ar": "كاف التمثيل والتوصيف الحقيقي"}, {"trap_type": "TRAP_HAQIQA_URFIYYA_DEAD", "slices": [{"unit_id": "u0", "start": 24, "end": 28, "text": "إطار", "granularity": "SUBWORD_STEM"}], "lexicon_entry_id": "urf_lex_0041_itar"}]}
```
