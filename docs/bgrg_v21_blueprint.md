# Base-Grapheme Rhetorical Graph (BGRG v2.1 — Frozen Specification)

**BGRG v2.1** freezes the model-independent, strictly-*Fuṣḥā* dataset contract for **Arabic *ʿIlm al-Bayān*** across normalized two-layer storage (`passages.jsonl` + `annotations.jsonl`). Every positive record and 20+ negative boundary invariants are programmatically verified in [bgrg_v21.py](file:///C:/Users/HP/.gemini/antigravity/brain/5ced2ae9-b2b6-4e9c-a438-9b1f20e177cf/scratch/bgrg_v21.py) and [test_bgrg_v21.py](file:///C:/Users/HP/.gemini/antigravity/brain/5ced2ae9-b2b6-4e9c-a438-9b1f20e177cf/scratch/test_bgrg_v21.py) (with validated outputs in [passages_v21.jsonl](file:///C:/Users/HP/.gemini/antigravity/brain/5ced2ae9-b2b6-4e9c-a438-9b1f20e177cf/scratch/passages_v21.jsonl) and [annotations_v21.jsonl](file:///C:/Users/HP/.gemini/antigravity/brain/5ced2ae9-b2b6-4e9c-a438-9b1f20e177cf/scratch/annotations_v21.jsonl)).

---

## 1. Summary of v2.1 Patches & Enforced Invariants

| Area | Frozen BGRG v2.1 Rule & Validator Enforcement |
| :--- | :--- |
| **1. Unicode-Safe `project_to_base`** | • `sanitize_display_text` strips invisible bidi/zero-width chars (`\u200b`–`\u200f`, `\u061c`, `\ufeff`, `\u202a`–`\u202e`, `\u2066`–`\u2069`) and normalizes to **Unicode `NFC`**.<br>• `ARABIC_TASHKIL_AND_MARKS` strips **only** `0x064B..0x0652`, `0x0656..0x0658`, `0x0670`, `0x0640`, and `0x06D6..0x06E4`/`0x06E7..0x06ED`—**never** `U+0653` (madda above), `U+0654` (hamza above), or `U+0655` (hamza below), preserving all hamzas/maddas even on decomposed NFD inputs (`أ، إ، آ، ؤ، ئ`).<br>• Stored `PassageUnit.text_display` rejects non-NFC strings and invisible formatting characters. |
| **2. Strict Frame & Graph Invariants** | • `blocks_literal_meaning == True` enforced on `IstiaraFrame`, `MajazMursalFrame`, and `MajazAqliFrame`; `False` enforced on `KinayaFrame`.<br>• `TashbihFrame` validates `pairing_topology` against `len(pairings)` **and** surface word order (`MALFUF` requires all tenors before all vehicles; `MAFRUQ` requires alternating `(M_i, MB_i)` order), and enforces `baligh_syntax != None` $\iff$ `computed_completeness == "BALIGH"`.<br>• `head_slice` must lie strictly inside `extent_slices`; `locus_id`s are unique; `inter_locus_relations` and `nested_locus_id` are referentially checked with 3-color DFS **cycle rejection**. |
| **3. Qazwīnian Disjointness & Pair Matching** | • `IstiaraFrame` enforces zero character overlap between `extensions` (`TARSHIH | TAJRID`) and **all** slices in `qarina.anchor_slices`.<br>• `InterLocusRelation` separates `"COORDINATED_PARALLEL"` (`المجد بين ثوبيه والكرم ملء برديه`) from true single-bearer `"EXTENDS_MUMTADDA"` (`صورة ممتدة`), `"SHARED_PIVOT_MURAKKABA"`, and `"CONTRASTIVE_MUQABALA"`.<br>• **Pair-Matching Metric Rule**: Because compound similes (`تشبيه ملفوف` / `جمع` / `تسوية`) can share the same `head_slice` across pairs (`"قلوب"` `[4, 8]` in `قلوب الطير رطبا ويابسا`), Hungarian bipartite matching over `pairings[]` scores **joint `(head_slice + extent_slices)` character-set IoU** across `(mushabbah, mushabbah_bihi)`. |
| **4. Two-Layer Normalized Storage & Deep Composition** | • **Layer 1 (`passages.jsonl`)**: Stores intact multi-sentence passages or poems once (`units[]` with `unit_id`, `unit_index`, and poetic `hemistich_spans: {sadr, ajuz}`). Eliminates 3x string duplication.<br>• **Layer 2 (`annotations.jsonl`)**: References `passage_id` + `target_unit_id`; `BaseSlice.unit_id` can point to neighboring passage units (`u0`, `u3`) for `SIYAQIYYA_KHARIJIYYA` clues.<br>• **`RhetoricalArgument.nested_locus_id`**: Allows an inner figure (e.g. `مجاز مرسل` in `القاهرة`) to directly fill a syntactic/rhetorical role (`mustaar_lahu`) inside an outer figure (`ابتسمت القاهرة`).<br>• **`UnitAnnotationRecord.interpretations[]`**: Supports competing classical readings that segment the unit into different locus boundaries, complementing intra-locus `analyses[]`. |
| **5. 16-Class Ontology & Low-Friction Authoring** | • Expanded `OntologicalCategory` (16 closed enums) with **`MUASSASA_JAMA_A`** (states, institutions, collectives) and **`GHAYBI_ROUHANI`** (unseen/spiritual entities).<br>• `concept_gloss_ar` is required **only** on `ELIDED_CONCEPT`; `qarina.explanation_ar` is required **only** on `CONTEXT_DEPENDENT` or multi-reading loci; `HardNegativeCue.reason_ar` is optional when `lexicon_entry_id` is present. |
| **6. Clean Commercial Licensing** | • **OpenITI (`CC-BY-NC-SA 4.0`) removed completely** (enforced in validator).<br>• Physical & schema-enforced split between `license_tier: "COMMERCIAL_CORE"` (`Public-Domain | CC0-1.0 | CC-BY-4.0`) and `license_tier: "SHAREALIKE_ISOLATED"` (`CC-BY-SA-4.0 | CC-BY-SA-3.0-IGO`). |

---

## 2. Normalized Two-Layer Architecture Diagram

```mermaid
flowchart LR
    subgraph L1["Layer 1: passages.jsonl (Write-Once Text Store)"]
        P["PassageRecord\npassage_id, split_cluster_id\nstream_pool, license_tier, license_spdx"] --> U0["Unit u0 (PROSE_SENTENCE / POETIC_BAYT)\ntext_display (NFC), text_base, hemistich_spans?"]
        P --> U1["Unit u1 ... uN"]
    end

    subgraph L2["Layer 2: annotations.jsonl (Standoff BGRG v2.1)"]
        A["UnitAnnotationRecord\npassage_id + target_unit_id"] --> I["interpretations: UnitInterpretation[]\n(Rank 1..m boundary segmentations)"]
        A --> HN["hard_negative_cues[]\n(lexicon_entry_id -> frozen_urfiyya_lexicon)"]
        I --> Loc["loci: RhetoricalLocus[] (AND)\n+ inter_locus_relations[]"]
        Loc --> Cand["analyses: CandidateAnalysis[] (OR)\nRank 1..k classical tawjīhāt"]
        Cand --> Args["RhetoricalArgument\nhead_slice + extent_slices (unit_id, start, end)\nnested_locus_id? (DAG-checked)\n16-class OntologicalCategory"]
    end

    Args -. "BaseSlice.unit_id (target or context unit)" .-> U0 & U1
```

---

## 3. Validated BGRG v2.1 Records (Passages + Torture Tests + Nested Composition)

````carousel
```json
{
  "layer_1_passage": {
    "schema_version": "2.1.0",
    "passage_id": "psg_torture_01",
    "doc_work_id": "diwan_hudhaliyyin_abu_dhuayb",
    "author_id": "auth_abu_dhuayb_hudhali",
    "split_cluster_id": "cluster_hudhali_maniyya_azfar",
    "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
    "license_tier": "COMMERCIAL_CORE",
    "license_spdx": "Public-Domain",
    "source_provenance": "Wikisource-PD-Classical-Edition-Pre1920",
    "text_register": "CLASSICAL_POETRY",
    "units": [
      {
        "unit_id": "u0",
        "unit_index": 0,
        "unit_kind": "POETIC_BAYT",
        "text_display": "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا",
        "text_base": "أنشبت المنية أظفارها"
      }
    ]
  },
  "layer_2_annotation": {
    "schema_version": "2.1.0",
    "annotation_id": "ann_torture_01",
    "passage_id": "psg_torture_01",
    "target_unit_id": "u0",
    "interpretations": [
      {
        "interpretation_rank": 1,
        "loci": [
          {
            "locus_id": "loc_1",
            "context_sufficiency": "SELF_CONTAINED",
            "single_sentence_fallback": "SAME_AS_PRIMARY",
            "locus_slices": [
              {"unit_id": "u0", "start": 0, "end": 5, "text": "أنشبت", "granularity": "WORD"},
              {"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"},
              {"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"},
              {"unit_id": "u0", "start": 18, "end": 20, "text": "ها", "granularity": "SUBWORD_ENCLITIC"}
            ],
            "analyses": [
              {
                "rank": 1,
                "school_basis": "JUMHUR_QAZWINI_CANON",
                "novelty_tier": "CONVENTIONAL_ACTIVE",
                "frame": {
                  "frame_type": "ISTIARA",
                  "rhetorical_science": "ILM_AL_BAYAN",
                  "mention_mode": "MAKNIYYA",
                  "locus_morphology": "ISM_JAMID_ASLIYYA",
                  "lafz_mustaar": {"realization": "NOT_APPLICABLE", "extent_slices": [], "coref_clitic_slices": []},
                  "mustaar_lahu": {
                    "realization": "SURFACE",
                    "head_slice": {"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"},
                    "extent_slices": [{"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"}],
                    "coref_clitic_slices": [{"unit_id": "u0", "start": 18, "end": 20, "text": "ها", "granularity": "SUBWORD_ENCLITIC"}],
                    "category": "MANA_DHUHNI_MUJARRAD"
                  },
                  "mustaar_minhu": {
                    "realization": "ELIDED_CONCEPT",
                    "extent_slices": [],
                    "coref_clitic_slices": [],
                    "category": "HAYAWAN",
                    "concept_gloss_ar": "سبع مفترس ذو مخالب"
                  },
                  "lazima_takhyiliyya": {
                    "realization": "SURFACE",
                    "head_slice": {"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"},
                    "extent_slices": [{"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}],
                    "coref_clitic_slices": [],
                    "category": "UDW_JASADI"
                  },
                  "jami": {
                    "realization": "ELIDED_CONCEPT",
                    "extent_slices": [],
                    "coref_clitic_slices": [],
                    "category": "MANA_DHUHNI_MUJARRAD",
                    "concept_gloss_ar": "الاغتيال القسري الذي لا يفلت منه الحي"
                  },
                  "qarina": {
                    "clue_nature": "LAFZIYYA",
                    "blocks_literal_meaning": true,
                    "anchor_slices": [{"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}],
                    "explanation_ar": "إضافة الأظفار إلى ضمير المنية (ها) هي القرينة التخييلية المانعة، والإنشاب زائد عليها للترشيح"
                  },
                  "extensions": [
                    {
                      "kind": "TARSHIH",
                      "slices": [{"unit_id": "u0", "start": 0, "end": 5, "text": "أنشبت", "granularity": "WORD"}],
                      "gloss_ar": "غرز المخالب ملائم للمستعار منه (السبع) منفصل تماماً عن لفظ القرينة (أظفار)"
                    }
                  ]
                }
              },
              {
                "rank": 2,
                "school_basis": "JUMHUR_QAZWINI_CANON",
                "novelty_tier": "CONVENTIONAL_ACTIVE",
                "frame": {
                  "frame_type": "ISTIARA",
                  "rhetorical_science": "ILM_AL_BAYAN",
                  "mention_mode": "MAKNIYYA",
                  "locus_morphology": "ISM_JAMID_ASLIYYA",
                  "lafz_mustaar": {"realization": "NOT_APPLICABLE", "extent_slices": [], "coref_clitic_slices": []},
                  "mustaar_lahu": {
                    "realization": "SURFACE",
                    "head_slice": {"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"},
                    "extent_slices": [{"unit_id": "u0", "start": 6, "end": 12, "text": "المنية", "granularity": "WORD"}],
                    "coref_clitic_slices": [{"unit_id": "u0", "start": 18, "end": 20, "text": "ها", "granularity": "SUBWORD_ENCLITIC"}],
                    "category": "MANA_DHUHNI_MUJARRAD"
                  },
                  "mustaar_minhu": {
                    "realization": "ELIDED_CONCEPT",
                    "extent_slices": [],
                    "coref_clitic_slices": [],
                    "category": "HAYAWAN",
                    "concept_gloss_ar": "سبع مفترس ذو مخالب"
                  },
                  "lazima_takhyiliyya": {
                    "realization": "SURFACE",
                    "head_slice": {"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"},
                    "extent_slices": [
                      {"unit_id": "u0", "start": 0, "end": 5, "text": "أنشبت", "granularity": "WORD"},
                      {"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}
                    ],
                    "coref_clitic_slices": [],
                    "category": "UDW_JASADI"
                  },
                  "jami": {
                    "realization": "ELIDED_CONCEPT",
                    "extent_slices": [],
                    "coref_clitic_slices": [],
                    "category": "MANA_DHUHNI_MUJARRAD",
                    "concept_gloss_ar": "الاغتيال القسري الذي لا يفلت منه الحي"
                  },
                  "qarina": {
                    "clue_nature": "LAFZIYYA",
                    "blocks_literal_meaning": true,
                    "anchor_slices": [
                      {"unit_id": "u0", "start": 0, "end": 5, "text": "أنشبت", "granularity": "WORD"},
                      {"unit_id": "u0", "start": 13, "end": 18, "text": "أظفار", "granularity": "SUBWORD_STEM"}
                    ],
                    "explanation_ar": "توجيه ثانٍ يجعل المركب المتقطع (أنشبت ... أظفار) بجملته قرينة واحدة فتكون الاستعارة مطلقة بلا ترشيح"
                  },
                  "extensions": []
                }
              }
            ]
          }
        ],
        "inter_locus_relations": []
      }
    ],
    "hard_negative_cues": []
  }
}
```
<!-- slide -->
```json
{
  "layer_1_passage": {
    "schema_version": "2.1.0",
    "passage_id": "psg_torture_02",
    "doc_work_id": "diwan_imru_alqays_lammiyya",
    "author_id": "auth_imru_alqays",
    "split_cluster_id": "cluster_imru_alqays_qulub_altayr",
    "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
    "license_tier": "COMMERCIAL_CORE",
    "license_spdx": "Public-Domain",
    "source_provenance": "Wikisource-PD-Diwan-Imru-al-Qays",
    "text_register": "CLASSICAL_POETRY",
    "units": [
      {
        "unit_id": "u0",
        "unit_index": 0,
        "unit_kind": "POETIC_BAYT",
        "text_display": "كَأَنَّ قُلُوبَ الطَّيْرِ رَطْبًا وَيَابِسًا لَدَى وَكْرِهَا العُنَّابُ وَالحَشَفُ البَالِي",
        "text_base": "كأن قلوب الطير رطبا ويابسا لدى وكرها العناب والحشف البالي",
        "hemistich_spans": {"sadr": [0, 26], "ajuz": [27, 57]}
      }
    ]
  },
  "layer_2_annotation": {
    "schema_version": "2.1.0",
    "annotation_id": "ann_torture_02",
    "passage_id": "psg_torture_02",
    "target_unit_id": "u0",
    "interpretations": [
      {
        "interpretation_rank": 1,
        "loci": [
          {
            "locus_id": "loc_1",
            "context_sufficiency": "SELF_CONTAINED",
            "single_sentence_fallback": "SAME_AS_PRIMARY",
            "locus_slices": [
              {"unit_id": "u0", "start": 0, "end": 19, "text": "كأن قلوب الطير رطبا", "granularity": "PHRASE"},
              {"unit_id": "u0", "start": 21, "end": 26, "text": "يابسا", "granularity": "SUBWORD_STEM"},
              {"unit_id": "u0", "start": 37, "end": 43, "text": "العناب", "granularity": "WORD"},
              {"unit_id": "u0", "start": 45, "end": 57, "text": "الحشف البالي", "granularity": "PHRASE"}
            ],
            "analyses": [
              {
                "rank": 1,
                "school_basis": "JUMHUR_QAZWINI_CANON",
                "novelty_tier": "CREATIVE_NOVEL",
                "frame": {
                  "frame_type": "TASHBIH",
                  "rhetorical_science": "ILM_AL_BAYAN",
                  "scope": "MUFRAD",
                  "pairing_topology": "MALFUF",
                  "shared_adat": {
                    "realization": "SURFACE",
                    "head_slice": {"unit_id": "u0", "start": 0, "end": 3, "text": "كأن", "granularity": "WORD"},
                    "extent_slices": [{"unit_id": "u0", "start": 0, "end": 3, "text": "كأن", "granularity": "WORD"}],
                    "coref_clitic_slices": []
                  },
                  "adat_pos": "HARF",
                  "shared_wajh": {"realization": "NOT_APPLICABLE", "extent_slices": [], "coref_clitic_slices": []},
                  "pairings": [
                    {
                      "pair_id": "pair_1_fresh",
                      "mushabbah": {
                        "realization": "SURFACE",
                        "head_slice": {"unit_id": "u0", "start": 4, "end": 8, "text": "قلوب", "granularity": "WORD"},
                        "extent_slices": [{"unit_id": "u0", "start": 4, "end": 19, "text": "قلوب الطير رطبا", "granularity": "PHRASE"}],
                        "coref_clitic_slices": [],
                        "category": "UDW_JASADI"
                      },
                      "mushabbah_bihi": {
                        "realization": "SURFACE",
                        "head_slice": {"unit_id": "u0", "start": 37, "end": 43, "text": "العناب", "granularity": "WORD"},
                        "extent_slices": [{"unit_id": "u0", "start": 37, "end": 43, "text": "العناب", "granularity": "WORD"}],
                        "coref_clitic_slices": [],
                        "category": "NABAT"
                      },
                      "pair_wajh": {
                        "realization": "ELIDED_CONCEPT",
                        "extent_slices": [],
                        "coref_clitic_slices": [],
                        "category": "SIFA_HISSIYYA",
                        "concept_gloss_ar": "الحمرة القانية والطراوة واستدارة المقدار"
                      }
                    },
                    {
                      "pair_id": "pair_2_dried",
                      "mushabbah": {
                        "realization": "SURFACE",
                        "head_slice": {"unit_id": "u0", "start": 4, "end": 8, "text": "قلوب", "granularity": "WORD"},
                        "extent_slices": [
                          {"unit_id": "u0", "start": 4, "end": 14, "text": "قلوب الطير", "granularity": "PHRASE"},
                          {"unit_id": "u0", "start": 21, "end": 26, "text": "يابسا", "granularity": "SUBWORD_STEM"}
                        ],
                        "coref_clitic_slices": [],
                        "category": "UDW_JASADI"
                      },
                      "mushabbah_bihi": {
                        "realization": "SURFACE",
                        "head_slice": {"unit_id": "u0", "start": 45, "end": 50, "text": "الحشف", "granularity": "SUBWORD_STEM"},
                        "extent_slices": [{"unit_id": "u0", "start": 45, "end": 57, "text": "الحشف البالي", "granularity": "PHRASE"}],
                        "coref_clitic_slices": [],
                        "category": "NABAT"
                      },
                      "pair_wajh": {
                        "realization": "ELIDED_CONCEPT",
                        "extent_slices": [],
                        "coref_clitic_slices": [],
                        "category": "SIFA_HISSIYYA",
                        "concept_gloss_ar": "السواد والانكماش واليبوسة"
                      }
                    }
                  ]
                }
              }
            ]
          }
        ],
        "inter_locus_relations": []
      }
    ],
    "hard_negative_cues": []
  }
}
```
<!-- slide -->
```json
{
  "layer_1_passage": {
    "schema_version": "2.1.0",
    "passage_id": "psg_torture_03",
    "doc_work_id": "classical_bayan_compendium_pd",
    "split_cluster_id": "cluster_classical_praise_nisba_011",
    "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
    "license_tier": "COMMERCIAL_CORE",
    "license_spdx": "Public-Domain",
    "source_provenance": "Wikisource-PD-Talkhis-Al-Miftah",
    "text_register": "CLASSICAL_PROSE",
    "units": [
      {
        "unit_id": "u0",
        "unit_index": 0,
        "unit_kind": "PROSE_SENTENCE",
        "text_display": "المَجْدُ بَيْنَ ثَوْبَيْهِ وَالكَرَمُ مِلْءُ بُرْدَيْهِ",
        "text_base": "المجد بين ثوبيه والكرم ملء برديه"
      }
    ]
  },
  "layer_2_annotation": {
    "schema_version": "2.1.0",
    "annotation_id": "ann_torture_03",
    "passage_id": "psg_torture_03",
    "target_unit_id": "u0",
    "interpretations": [
      {
        "interpretation_rank": 1,
        "loci": [
          {
            "locus_id": "loc_1_majd",
            "context_sufficiency": "SELF_CONTAINED",
            "single_sentence_fallback": "SAME_AS_PRIMARY",
            "locus_slices": [{"unit_id": "u0", "start": 0, "end": 15, "text": "المجد بين ثوبيه", "granularity": "CLAUSE"}],
            "analyses": [
              {
                "rank": 1,
                "school_basis": "JUMHUR_QAZWINI_CANON",
                "novelty_tier": "CONVENTIONAL_ACTIVE",
                "frame": {
                  "frame_type": "KINAYA",
                  "rhetorical_science": "ILM_AL_BAYAN",
                  "inference_tier": "QARIBA",
                  "makni_bihi_surface": {
                    "realization": "SURFACE",
                    "extent_slices": [{"unit_id": "u0", "start": 0, "end": 15, "text": "المجد بين ثوبيه", "granularity": "CLAUSE"}],
                    "coref_clitic_slices": []
                  },
                  "target": {
                    "target_kind": "NISBA",
                    "explicit_sifa": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u0", "start": 0, "end": 5, "text": "المجد", "granularity": "WORD"},
                      "extent_slices": [{"unit_id": "u0", "start": 0, "end": 5, "text": "المجد", "granularity": "WORD"}],
                      "coref_clitic_slices": [],
                      "category": "SIFA_KHULUQIYYA_IJTIMAIYYA"
                    },
                    "explicit_locus_container": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u0", "start": 10, "end": 14, "text": "ثوبي", "granularity": "SUBWORD_STEM"},
                      "extent_slices": [{"unit_id": "u0", "start": 6, "end": 14, "text": "بين ثوبي", "granularity": "PHRASE"}],
                      "coref_clitic_slices": [],
                      "category": "MASNU_MADDI"
                    },
                    "mawsuf_anchor": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u0", "start": 14, "end": 15, "text": "ه", "granularity": "SUBWORD_ENCLITIC"},
                      "extent_slices": [{"unit_id": "u0", "start": 14, "end": 15, "text": "ه", "granularity": "SUBWORD_ENCLITIC"}],
                      "coref_clitic_slices": [],
                      "category": "INSAN"
                    },
                    "polarity": "AFFIRM_ATTRIBUTION",
                    "proposition_gloss_ar": "ثبوت المجد للممدوح واختصاصه به"
                  },
                  "qarina": {
                    "clue_nature": "TARKIBIYYA_DAKHILIYYA",
                    "blocks_literal_meaning": false,
                    "anchor_slices": [{"unit_id": "u0", "start": 6, "end": 14, "text": "بين ثوبي", "granularity": "PHRASE"}]
                  }
                }
              }
            ]
          },
          {
            "locus_id": "loc_2_karam",
            "context_sufficiency": "SELF_CONTAINED",
            "single_sentence_fallback": "SAME_AS_PRIMARY",
            "locus_slices": [{"unit_id": "u0", "start": 17, "end": 32, "text": "الكرم ملء برديه", "granularity": "CLAUSE"}],
            "analyses": [
              {
                "rank": 1,
                "school_basis": "JUMHUR_QAZWINI_CANON",
                "novelty_tier": "CONVENTIONAL_ACTIVE",
                "frame": {
                  "frame_type": "KINAYA",
                  "rhetorical_science": "ILM_AL_BAYAN",
                  "inference_tier": "QARIBA",
                  "makni_bihi_surface": {
                    "realization": "SURFACE",
                    "extent_slices": [{"unit_id": "u0", "start": 17, "end": 32, "text": "الكرم ملء برديه", "granularity": "CLAUSE"}],
                    "coref_clitic_slices": []
                  },
                  "target": {
                    "target_kind": "NISBA",
                    "explicit_sifa": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u0", "start": 17, "end": 22, "text": "الكرم", "granularity": "SUBWORD_STEM"},
                      "extent_slices": [{"unit_id": "u0", "start": 17, "end": 22, "text": "الكرم", "granularity": "SUBWORD_STEM"}],
                      "coref_clitic_slices": [],
                      "category": "SIFA_KHULUQIYYA_IJTIMAIYYA"
                    },
                    "explicit_locus_container": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u0", "start": 27, "end": 31, "text": "بردي", "granularity": "SUBWORD_STEM"},
                      "extent_slices": [{"unit_id": "u0", "start": 23, "end": 31, "text": "ملء بردي", "granularity": "PHRASE"}],
                      "coref_clitic_slices": [],
                      "category": "MASNU_MADDI"
                    },
                    "mawsuf_anchor": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u0", "start": 31, "end": 32, "text": "ه", "granularity": "SUBWORD_ENCLITIC"},
                      "extent_slices": [{"unit_id": "u0", "start": 31, "end": 32, "text": "ه", "granularity": "SUBWORD_ENCLITIC"}],
                      "coref_clitic_slices": [],
                      "category": "INSAN"
                    },
                    "polarity": "AFFIRM_ATTRIBUTION",
                    "proposition_gloss_ar": "ثبوت الكرم للممدوح واختصاصه به"
                  },
                  "qarina": {
                    "clue_nature": "TARKIBIYYA_DAKHILIYYA",
                    "blocks_literal_meaning": false,
                    "anchor_slices": [{"unit_id": "u0", "start": 23, "end": 31, "text": "ملء بردي", "granularity": "PHRASE"}]
                  }
                }
              }
            ]
          }
        ],
        "inter_locus_relations": [
          {
            "source_locus_id": "loc_2_karam",
            "target_locus_id": "loc_1_majd",
            "relation": "COORDINATED_PARALLEL"
          }
        ]
      }
    ],
    "hard_negative_cues": []
  }
}
```
<!-- slide -->
```json
{
  "layer_1_passage": {
    "schema_version": "2.1.0",
    "passage_id": "psg_torture_04",
    "doc_work_id": "doaj_ccby4_econ_review_2025_08",
    "split_cluster_id": "cluster_msa_econ_news_881",
    "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
    "license_tier": "COMMERCIAL_CORE",
    "license_spdx": "CC-BY-4.0",
    "source_provenance": "DOAJ-Arabic-Economic-Review-CC-BY-4.0",
    "text_register": "MSA_JOURNALISTIC",
    "units": [
      {
        "unit_id": "u0",
        "unit_index": 0,
        "unit_kind": "PROSE_SENTENCE",
        "text_display": "تَتَصَدَّرُ قَضَايَا كَحِمَايَةِ رَأْسِ المَالِ جَدْوَلَ الأَعْمَالِ وَكَأَنَّ الأَزْمَةَ وَشِيكَةٌ",
        "text_base": "تتصدر قضايا كحماية رأس المال جدول الأعمال وكأن الأزمة وشيكة"
      }
    ]
  },
  "layer_2_annotation": {
    "schema_version": "2.1.0",
    "annotation_id": "ann_torture_04",
    "passage_id": "psg_torture_04",
    "target_unit_id": "u0",
    "interpretations": [
      {"interpretation_rank": 1, "loci": [], "inter_locus_relations": []}
    ],
    "hard_negative_cues": [
      {
        "trap_type": "TRAP_HAQIQA_URFIYYA_DEAD",
        "slices": [{"unit_id": "u0", "start": 0, "end": 5, "text": "تتصدر", "granularity": "WORD"}],
        "lexicon_entry_id": "urf_lex_0192_tasaddara"
      },
      {
        "trap_type": "TRAP_TAXONOMIC_KAF",
        "slices": [{"unit_id": "u0", "start": 12, "end": 13, "text": "ك", "granularity": "SUBWORD_PROCLITIC"}],
        "reason_ar": "كاف التمثيل لإيراد فرد حقيقي من الجنس"
      },
      {
        "trap_type": "TRAP_HAQIQA_URFIYYA_DEAD",
        "slices": [{"unit_id": "u0", "start": 19, "end": 28, "text": "رأس المال", "granularity": "PHRASE"}],
        "lexicon_entry_id": "urf_lex_0004_ras_almal"
      },
      {
        "trap_type": "TRAP_HAQIQA_URFIYYA_DEAD",
        "slices": [{"unit_id": "u0", "start": 29, "end": 41, "text": "جدول الأعمال", "granularity": "PHRASE"}],
        "lexicon_entry_id": "urf_lex_0031_jadwal_amal"
      },
      {
        "trap_type": "TRAP_EPISTEMIC_KAANNA",
        "slices": [{"unit_id": "u0", "start": 43, "end": 46, "text": "كأن", "granularity": "SUBWORD_STEM"}],
        "reason_ar": "كأن للظن والتوقع الحقيقي لا للتشبيه البياني"
      }
    ]
  }
}
```
<!-- slide -->
```json
{
  "multi_unit_passage_and_nested_composition_proof": {
    "passage_unit_u1": "وَابْتَسَمَتِ القَاهِرَةُ لِضُيُوفِهَا",
    "note": "Demonstrates Patch 4 & 5: Majaz Mursal (loc_majaz_qahira -> MUASSASA_JAMA_A) nested directly inside Isti'ara Makniyya (mustaar_lahu.nested_locus_id = 'loc_majaz_qahira'), plus Interpretation Rank 2 segmenting the whole clause as a single Kinaya 'an Sifa",
    "annotation_u1": {
      "schema_version": "2.1.0",
      "annotation_id": "ann_multi_05_u1",
      "passage_id": "psg_multi_unit_05",
      "target_unit_id": "u1",
      "interpretations": [
        {
          "interpretation_rank": 1,
          "interpretation_note_ar": "تحليل تركيبي يجمع المجاز المرسل المحلي في (القاهرة) مضمَّناً كفاعل مستعار له داخل الاستعارة المكنية (ابتسمت)",
          "loci": [
            {
              "locus_id": "loc_majaz_qahira",
              "context_sufficiency": "SELF_CONTAINED",
              "single_sentence_fallback": "SAME_AS_PRIMARY",
              "locus_slices": [{"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"}],
              "analyses": [
                {
                  "rank": 1,
                  "school_basis": "JUMHUR_QAZWINI_CANON",
                  "novelty_tier": "CONVENTIONAL_ACTIVE",
                  "frame": {
                    "frame_type": "MAJAZ_MURSAL",
                    "rhetorical_science": "ILM_AL_BAYAN",
                    "alaqa": "MAHALLIYYA",
                    "lafz_majazi": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"},
                      "extent_slices": [{"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"}],
                      "coref_clitic_slices": [],
                      "category": "MAKAN"
                    },
                    "mana_haqiqi_murad": {
                      "realization": "ELIDED_CONCEPT",
                      "extent_slices": [],
                      "coref_clitic_slices": [],
                      "category": "MUASSASA_JAMA_A",
                      "concept_gloss_ar": "أهل القاهرة وقيادتها المستضيفة"
                    },
                    "qarina": {
                      "clue_nature": "LAFZIYYA",
                      "blocks_literal_meaning": true,
                      "anchor_slices": [{"unit_id": "u1", "start": 1, "end": 7, "text": "ابتسمت", "granularity": "SUBWORD_STEM"}]
                    }
                  }
                }
              ]
            },
            {
              "locus_id": "loc_istiara_ibtasamat",
              "context_sufficiency": "SELF_CONTAINED",
              "single_sentence_fallback": "SAME_AS_PRIMARY",
              "locus_slices": [{"unit_id": "u1", "start": 1, "end": 15, "text": "ابتسمت القاهرة", "granularity": "CLAUSE"}],
              "analyses": [
                {
                  "rank": 1,
                  "school_basis": "JUMHUR_QAZWINI_CANON",
                  "novelty_tier": "CONVENTIONAL_ACTIVE",
                  "frame": {
                    "frame_type": "ISTIARA",
                    "rhetorical_science": "ILM_AL_BAYAN",
                    "mention_mode": "MAKNIYYA",
                    "locus_morphology": "ISM_JAMID_ASLIYYA",
                    "lafz_mustaar": {"realization": "NOT_APPLICABLE", "extent_slices": [], "coref_clitic_slices": []},
                    "mustaar_lahu": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"},
                      "extent_slices": [{"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"}],
                      "coref_clitic_slices": [],
                      "nested_locus_id": "loc_majaz_qahira",
                      "category": "MUASSASA_JAMA_A"
                    },
                    "mustaar_minhu": {
                      "realization": "ELIDED_CONCEPT",
                      "extent_slices": [],
                      "coref_clitic_slices": [],
                      "category": "INSAN",
                      "concept_gloss_ar": "مضيف كريم طلق المحيا"
                    },
                    "lazima_takhyiliyya": {
                      "realization": "SURFACE",
                      "head_slice": {"unit_id": "u1", "start": 1, "end": 7, "text": "ابتسمت", "granularity": "SUBWORD_STEM"},
                      "extent_slices": [{"unit_id": "u1", "start": 1, "end": 7, "text": "ابتسمت", "granularity": "SUBWORD_STEM"}],
                      "coref_clitic_slices": [],
                      "category": "HADATH_HISSI"
                    },
                    "jami": {
                      "realization": "ELIDED_CONCEPT",
                      "extent_slices": [],
                      "coref_clitic_slices": [],
                      "category": "SIFA_KHULUQIYYA_IJTIMAIYYA",
                      "concept_gloss_ar": "البشر والترحاب"
                    },
                    "qarina": {
                      "clue_nature": "LAFZIYYA",
                      "blocks_literal_meaning": true,
                      "anchor_slices": [{"unit_id": "u1", "start": 1, "end": 7, "text": "ابتسمت", "granularity": "SUBWORD_STEM"}]
                    },
                    "extensions": []
                  }
                }
              ]
            }
          ],
          "inter_locus_relations": []
        },
        {
          "interpretation_rank": 2,
          "interpretation_note_ar": "توجيه كلي يجعل الجملة بأسرها موضعاً كنائياً واحداً عن حفاوة الاستقبال",
          "loci": [
            {
              "locus_id": "loc_whole_kinaya",
              "context_sufficiency": "SELF_CONTAINED",
              "single_sentence_fallback": "SAME_AS_PRIMARY",
              "locus_slices": [{"unit_id": "u1", "start": 1, "end": 23, "text": "ابتسمت القاهرة لضيوفها", "granularity": "CLAUSE"}],
              "analyses": [
                {
                  "rank": 1,
                  "school_basis": "PRAGMATIC_MAJAZ_KINAYA_DUALITY",
                  "novelty_tier": "CONVENTIONAL_ACTIVE",
                  "frame": {
                    "frame_type": "KINAYA",
                    "rhetorical_science": "ILM_AL_BAYAN",
                    "inference_tier": "QARIBA",
                    "makni_bihi_surface": {
                      "realization": "SURFACE",
                      "extent_slices": [{"unit_id": "u1", "start": 1, "end": 23, "text": "ابتسمت القاهرة لضيوفها", "granularity": "CLAUSE"}],
                      "coref_clitic_slices": []
                    },
                    "target": {
                      "target_kind": "SIFA",
                      "implied_sifa_category": "SIFA_KHULUQIYYA_IJTIMAIYYA",
                      "implied_sifa_gloss_ar": "الحفاوة والترحيب الرسمي والشعبي",
                      "mawsuf_bearer": {
                        "realization": "SURFACE",
                        "head_slice": {"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"},
                        "extent_slices": [{"unit_id": "u1", "start": 8, "end": 15, "text": "القاهرة", "granularity": "WORD"}],
                        "coref_clitic_slices": [],
                        "category": "MUASSASA_JAMA_A"
                      }
                    },
                    "qarina": {
                      "clue_nature": "TARKIBIYYA_DAKHILIYYA",
                      "blocks_literal_meaning": false,
                      "anchor_slices": [{"unit_id": "u1", "start": 16, "end": 23, "text": "لضيوفها", "granularity": "WORD"}]
                    }
                  }
                }
              ]
            }
          ],
          "inter_locus_relations": []
        }
      ],
      "hard_negative_cues": []
    }
  }
}
```
````

---

## 4. Proposed Repository Layout (`arabic-bayan-dataset/`)

Phase 1 focuses strictly on the **Canonical Validator**, **Seed Registries (`v0.1`)**, **Multi-Reference Evaluation & Pilot IAA Scorer**, and **Custom RTL Decision-Tree Web Annotator**—deferring model-specific training-view compilers until the 200-passage pilot clears IAA thresholds.

```text
C:/Users/HP/.gemini/antigravity/scratch/arabic-bayan-dataset/
├── pyproject.toml                       # Python >=3.11, pydantic>=2.6, fastapi, uvicorn, scipy (Hungarian matching)
├── README.md                            # Quickstart, BGRG v2.1 contract, pilot workflow
├── docs/
│   ├── annotation_guidelines_ar.md      # Operational Balāgha manual, 4 clitic-snapping rules, Qazwīnī precedence
│   └── schema/                          # Auto-exported JSON Schema files (passage_v21.schema.json, annotation_v21.schema.json)
├── lexicons/
│   ├── frozen_urfiyya_lexicon.json      # v0.1 dead-metaphor registry anchored to Muʿjam al-Lugha al-ʿArabiyya al-Muʿāṣira
│   └── canonical_shawaahid_index.json   # Textbook shawāhid rasm fingerprints routed to CANONICAL_SHAWAAHID_TRAIN_ONLY
├── data/
│   ├── pilot_200/                       # 200-passage double-annotated IAA calibration gate
│   │   ├── passages.jsonl
│   │   ├── annotator_a.jsonl
│   │   ├── annotator_b.jsonl
│   │   └── adjudicated_gold.jsonl
│   ├── commercial_core/                 # Strictly Public-Domain | CC0-1.0 | CC-BY-4.0 (zero OpenITI / zero NC / zero SA)
│   │   ├── passages.jsonl
│   │   └── annotations.jsonl
│   └── sharealike_isolated/             # Physically isolated CC-BY-SA-4.0 / CC-BY-SA-3.0-IGO pool
│       ├── passages_sa.jsonl
│       └── annotations_sa.jsonl
├── src/
│   └── bayan_dataset/
│       ├── __init__.py
│       ├── projection.py                # NFC sanitization, hamza-safe project_to_base, base<->display cluster mapper
│       ├── schema.py                    # Frozen BGRG v2.1 Pydantic models & frame/DAG validators
│       ├── store_validator.py           # Cross-layer validator (passages <-> annotations <-> lexicons) & JSON Schema exporter
│       ├── clitic_snapper.py            # Deterministic RTL boundary helper (الـ inclusion, و/ف/ب/ل strip, clitic split)
│       ├── clustering.py                # 4-signal anti-leakage connected-components splitter (rasm MinHash + provenance + OOD)
│       └── scoring/
│           ├── matcher.py               # Multi-reference & Hungarian bipartite matcher (joint head+extent IoU on pairings[])
│           ├── metrics.py               # Model evaluation suite (Natural-Stream P@R=0.80, FP/1k words, Frame/Pillar/Ontology F1)
│           └── iaa.py                   # Pilot IAA calculator (Krippendorff's α, Cohen's κ, disagreement diff generator)
├── annotator_web/                       # Lightweight Custom RTL Decision-Tree Web Annotator
│   ├── app.py                           # FastAPI backend wired directly to schema.py, clitic_snapper.py & frozen_urfiyya_lexicon
│   └── static/                          # Zero-build RTL HTML/CSS/JS UI:
│       ├── index.html                   #   1) Rapid Triage Mode  2) Conditional Qarīna/Frame Wizard  3) Side-by-Side Adjudicator
│       ├── styles.css
│       └── annotator.js
├── scripts/
│   ├── validate_store.py                # CLI: validate JSONL store + verify zero license/offset/lexicon drift
│   ├── score_predictions.py             # CLI: run multi-reference scorer on model outputs
│   └── compute_pilot_iaa.py             # CLI: compute 200-passage IAA report & export adjudication queue
└── tests/
    ├── test_projection_unicode.py       # NFD/NFC hamzas, maddas, invisible bidi/ZW chars, display projection
    ├── test_schema_positive.py          # Torture tests 1–4 + multi-unit external context + nested_locus_id + interpretations[]
    ├── test_schema_negative.py          # 20+ negative ValidationError assertions
    └── test_scorer_and_iaa.py           # Multi-reference OR-credit, Malfūf shared-head Hungarian matching, IAA edge cases
```
