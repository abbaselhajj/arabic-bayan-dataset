"""Regression, backward-compatibility, and lossless migration tests for BGRG v2.2-exp (BAYAN-017N)."""

import json
from pathlib import Path
import shutil

import pytest

from bayan_dataset.compiler import compile_candidate
from bayan_dataset.consolidation import _iter_frame_arguments
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base
from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord
from bayan_dataset.store_validator import (
    load_urfiyya_lexicon,
    validate_annotation_against_passage,
    validate_store,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _base_source(**overrides):
    src = {
        "doc_work_id": "test_work_017n",
        "author_id": "auth_test",
        "split_cluster_id": "cl_017n",
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "license_tier": "COMMERCIAL_CORE",
        "license_spdx": "Public-Domain",
        "source_provenance": "Classical Balagha Corpus",
        "page_locators": ["p. 1"],
        "text_register": "CLASSICAL_POETRY",
    }
    src.update(overrides)
    return src


def _approved_candidate(cid: str, units: list, target_unit_id: str, interpretations: list, **kwargs):
    return {
        "input_schema_version": kwargs.pop("input_schema_version", "bayan-review-candidate/v2.2-exp"),
        "candidate_id": cid,
        "review_status": "APPROVED",
        "confirmed_literal_negative": False,
        "source": _base_source(**kwargs.pop("source_overrides", {})),
        "units": units,
        "target_unit_id": target_unit_id,
        "interpretations": interpretations,
        "hard_negative_cues": [],
        "field_evidence": [
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame",
                "status": "SOURCE_EXPLICIT",
                "note": "Verified against classical Balagha source.",
                "source_locator": "classical_source:p.1",
            }
        ],
        "unresolved_fields": [],
        "review_notes": [],
        **kwargs,
    }


def test_enr_w001_052_cross_unit_tashbih_v22_exp_and_v21_rejected():
    """enr_w001_052 (BAYAN-014J-04-17): CONTEXT_DEPENDENT Tashbih with u_prev antecedent."""
    units = [
        {
            "unit_id": "u_prev",
            "unit_kind": "POETIC_BAYT",
            "text_display": "فَتَنَوَّرتُ نَارَهَا مِن بَعِيدٍ بِخَزَازى هَيهَاتَ مِنكَ الصَّلاءُ",
        },
        {
            "unit_id": "u_target",
            "unit_kind": "POETIC_BAYT",
            "text_display": "أَوقَدتها بَينَ العَقِيقِ فَشَخصَينِ بِعُودٍ كَمَا يَلُوحُ الضِياءُ",
        },
    ]
    interps = [
        {
            "interpretation_rank": 1,
            "interpretation_note_ar": "مرجع الضمير في أوقدتها يعود إلى النار في البيت السابق.",
            "loci": [
                {
                    "locus_id": "loc_1",
                    "context_sufficiency": "CONTEXT_DEPENDENT",
                    "context_dependency_kind": "CROSS_UNIT_COTEXT",
                    "locus_selectors": [
                        {"unit_id": "u_target", "text": "أوقدتها", "granularity": "WORD"},
                        {"unit_id": "u_target", "text": "كما يلوح الضياء", "granularity": "PHRASE"},
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "TASHBIH",
                                "scope": "TAMTHILI",
                                "pairing_topology": "SINGLE",
                                "adat_pos": "HARF",
                                "pairings": [
                                    {
                                        "pair_id": "p1",
                                        "mushabbah": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_target", "text": "أوقدتها", "granularity": "WORD"}
                                            ],
                                            "coref_clitic_selectors": [
                                                {"unit_id": "u_prev", "text": "نار", "granularity": "SUBWORD_STEM"},
                                                {"unit_id": "u_target", "text": "ها", "granularity": "SUBWORD_ENCLITIC", "occurrence": 1},
                                            ],
                                            "concept_gloss_ar": "ظهور ضوء النار الموقدة للمتكلم",
                                        },
                                        "mushabbah_bihi": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_target", "text": "يلوح الضياء", "granularity": "PHRASE"}
                                            ],
                                        },
                                        "pair_adat": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_target", "text": "ك", "granularity": "SUBWORD_PROCLITIC", "occurrence": 1}
                                            ],
                                        },
                                        "pair_wajh": {
                                            "realization": "ELIDED_CONCEPT",
                                            "concept_gloss_ar": "ظهور نور ينبثق للناظر من مسافة",
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ]

    cand_v22 = _approved_candidate("BAYAN-014J-04-17", units, "u_target", interps)
    res = compile_candidate(cand_v22)
    assert res.outcome == "ACCEPTED", res.quarantine
    assert res.passage.schema_version == "2.2.0-exp"
    assert res.annotation.schema_version == "2.2.0-exp"
    assert res.annotation.interpretations[0].loci[0].single_sentence_fallback == "LITERAL_DEFAULT_INSUFFICIENT_QARINA"

    # v1 must still reject CONTEXT_DEPENDENT Tashbih / external non-qarina slice
    cand_v1 = _approved_candidate(
        "BAYAN-014J-04-17",
        units,
        "u_target",
        [{
            "interpretation_rank": 1,
            "loci": [{
                **interps[0]["loci"][0],
                "context_dependency_kind": None,
            }],
        }],
        input_schema_version="bayan-review-candidate/v1",
    )
    del cand_v1["interpretations"][0]["loci"][0]["context_dependency_kind"]
    res_v1 = compile_candidate(cand_v1)
    assert res_v1.outcome == "QUARANTINED"


def test_enr_w001_071_covert_pronoun_external_tashbih():
    """enr_w001_071 (BAYAN-011C-P03-26): CONTEXT_DEPENDENT Tashbih with COVERT_PRONOUN."""
    units = [
        {
            "unit_id": "u_target",
            "unit_kind": "PROSE_SENTENCE",
            "text_display": "مثل هِلالِ الُأفقِ حين فترا *** وقد عرا فِناءِكُم معترا",
        }
    ]
    interps = [
        {
            "interpretation_rank": 1,
            "interpretation_note_ar": "المشبه ضمير مستتر يعود إلى الموصوف في البيت السابق غير المورد.",
            "loci": [
                {
                    "locus_id": "loc_1",
                    "context_sufficiency": "CONTEXT_DEPENDENT",
                    "context_dependency_kind": "EXTERNAL_OMITTED_COTEXT",
                    "locus_selectors": [
                        {"unit_id": "u_target", "text": "مثل هلال الأفق حين فترا", "granularity": "PHRASE"}
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "TASHBIH",
                                "scope": "MUFRAD",
                                "pairing_topology": "SINGLE",
                                "adat_pos": "ISM",
                                "pairings": [
                                    {
                                        "pair_id": "p1",
                                        "mushabbah": {
                                            "realization": "COVERT_PRONOUN",
                                            "governor_selector": {"unit_id": "u_target", "text": "عرا", "granularity": "WORD"},
                                            "concept_gloss_ar": "المسافر الطالب للقرى، عائد إلى الموصوف في البيت السابق",
                                        },
                                        "mushabbah_bihi": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_target", "text": "هلال الأفق حين فترا", "granularity": "PHRASE"}
                                            ],
                                        },
                                        "pair_adat": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_target", "text": "مثل", "granularity": "WORD"}
                                            ],
                                        },
                                        "pair_wajh": {
                                            "realization": "ELIDED_CONCEPT",
                                            "concept_gloss_ar": "تقوس الهيئة وضعف الإشراق",
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ]
    cand = _approved_candidate(
        "BAYAN-011C-P03-26",
        units,
        "u_target",
        interps,
        source_overrides={"text_register": "CLASSICAL_PROSE"},
    )
    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine
    assert res.annotation.schema_version == "2.2.0-exp"


def test_enr_w001_077_multi_unit_tashbih_and_nested_istiara():
    """enr_w001_077 (BAYAN-011C-P03-08): Multi-unit Tashbih spanning u_prev and u_target."""
    units = [
        {
            "unit_id": "u_prev",
            "unit_kind": "POETIC_BAYT",
            "text_display": "فَكَأَنَّ المَنونَ تَردِي بِنَا أَرعَنَ جَوناً يَنجَابُ عَنهُ العَماءُ",
        },
        {
            "unit_id": "u_target",
            "unit_kind": "POETIC_BAYT",
            "text_display": "مُكفَهِراً عَلَى الحَوَادِثِ لا تَرتُوهُ للدَهرِ مُؤَيِّدٌ صَمَّاءُ",
        },
    ]
    interps = [
        {
            "interpretation_rank": 1,
            "interpretation_note_ar": "التشبيه التمثيلي يبدأ في البيت السابق وتتم فيه صفة الجبل في البيت الهدف.",
            "loci": [
                {
                    "locus_id": "loc_tashbih",
                    "context_sufficiency": "CONTEXT_DEPENDENT",
                    "context_dependency_kind": "CROSS_UNIT_COTEXT",
                    "locus_selectors": [
                        {"unit_id": "u_prev", "text": "فكأن المنون تردي بنا أرعن جونا", "granularity": "CLAUSE"},
                        {"unit_id": "u_target", "text": "مكفهرا على الحوادث", "granularity": "PHRASE"},
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "TASHBIH",
                                "scope": "TAMTHILI",
                                "pairing_topology": "SINGLE",
                                "adat_pos": "HARF",
                                "pairings": [
                                    {
                                        "pair_id": "p1",
                                        "mushabbah": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_prev", "text": "المنون تردي بنا", "granularity": "CLAUSE"}
                                            ],
                                        },
                                        "mushabbah_bihi": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_prev", "text": "أرعن جونا ينجاب عنه العماء", "granularity": "CLAUSE"},
                                                {"unit_id": "u_target", "text": "مكفهرا على الحوادث", "granularity": "PHRASE"},
                                            ],
                                        },
                                        "pair_adat": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [
                                                {"unit_id": "u_prev", "text": "كأن", "granularity": "WORD"}
                                            ],
                                        },
                                        "pair_wajh": {
                                            "realization": "ELIDED_CONCEPT",
                                            "concept_gloss_ar": "الرسوخ والثبات أمام تقلب الحوادث",
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                },
                {
                    "locus_id": "loc_istiara",
                    "context_sufficiency": "SELF_CONTAINED",
                    "locus_selectors": [
                        {"unit_id": "u_target", "text": "مؤيد صماء", "granularity": "PHRASE"}
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "ISTIARA",
                                "mention_mode": "MAKNIYYA",
                                "locus_morphology": "ISM_JAMID_ASLIYYA",
                                "qarina": {
                                    "clue_nature": "TARKIBIYYA_DAKHILIYYA",
                                    "blocks_literal_meaning": True,
                                    "anchor_selectors": [
                                        {"unit_id": "u_target", "text": "للدهر", "granularity": "WORD"},
                                        {"unit_id": "u_target", "text": "مؤيد", "granularity": "WORD"},
                                    ],
                                    "explanation_ar": "النازلة من حوادث الدهر لا حاسة لها، فالصمم وصف مصور لعدم الاستجابة.",
                                },
                                "lafz_mustaar": {"realization": "NOT_APPLICABLE"},
                                "mustaar_lahu": {
                                    "realization": "SURFACE",
                                    "extent_selectors": [{"unit_id": "u_target", "text": "مؤيد", "granularity": "WORD"}],
                                },
                                "mustaar_minhu": {
                                    "realization": "ELIDED_CONCEPT",
                                    "concept_gloss_ar": "شخص أصم لا يسمع الاستعطاف",
                                },
                                "lazima_takhyiliyya": {
                                    "realization": "SURFACE",
                                    "extent_selectors": [{"unit_id": "u_target", "text": "صماء", "granularity": "WORD"}],
                                },
                                "jami": {
                                    "realization": "ELIDED_CONCEPT",
                                    "concept_gloss_ar": "تعذر الاستجابة للاسترحام",
                                },
                            },
                        }
                    ],
                },
            ],
            "inter_locus_relations": [
                {
                    "source_locus_id": "loc_istiara",
                    "target_locus_id": "loc_tashbih",
                    "relation": "SHARED_PIVOT_MURAKKABA",
                }
            ],
        }
    ]
    cand = _approved_candidate("BAYAN-011C-P03-08", units, "u_target", interps)
    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine


def test_enr_w001_087_proverbial_tamthiliyya_haliyya_maqamiya():
    """enr_w001_087 (cand_b10b_w2_044): ISTIARA/TAMTHILIYYA with HALIYYA_MAQAMIYYA qarina."""
    units = [
        {
            "unit_id": "u0",
            "unit_kind": "POETIC_BAYT",
            "text_display": "مَتَى يَبْلُغُ الْبُنْيَانُ يَوْمًا تَمَامَهُ إِذَا كُنْتَ تَبْنِيهِ وَغَيْرُكَ يَهْدِمُ",
        }
    ]
    interps = [
        {
            "interpretation_rank": 1,
            "loci": [
                {
                    "locus_id": "L1",
                    "context_sufficiency": "CONTEXT_DEPENDENT",
                    "context_dependency_kind": "MAQAMI_SITUATIONAL",
                    "locus_selectors": [
                        {
                            "unit_id": "u0",
                            "text": "متى يبلغ البنيان يوما تمامه إذا كنت تبنيه وغيرك يهدم",
                            "granularity": "CLAUSE",
                        }
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "ISTIARA",
                                "mention_mode": "TAMTHILIYYA",
                                "locus_morphology": "TARKIB_TAMTHILIYYA",
                                "lafz_mustaar": {
                                    "realization": "SURFACE",
                                    "extent_selectors": [
                                        {
                                            "unit_id": "u0",
                                            "text": "متى يبلغ البنيان يوما تمامه إذا كنت تبنيه وغيرك يهدم",
                                            "granularity": "CLAUSE",
                                        }
                                    ],
                                    "category": "MASHHAD_TARKIBI",
                                },
                                "mustaar_lahu": {
                                    "realization": "ELIDED_CONCEPT",
                                    "concept_gloss_ar": "حال المصلح يسعى في الإصلاح ويأتي غيره فيبطل عمله",
                                    "category": "MASHHAD_TARKIBI",
                                },
                                "mustaar_minhu": {
                                    "realization": "ELIDED_CONCEPT",
                                    "concept_gloss_ar": "حال من يشيد بنيانا وغيره يهدمه فلا يتم أبدا",
                                    "category": "MASHHAD_TARKIBI",
                                },
                                "lazima_takhyiliyya": {"realization": "NOT_APPLICABLE"},
                                "jami": {
                                    "realization": "ELIDED_CONCEPT",
                                    "concept_gloss_ar": "عدم الوصول إلى الغاية لوجود ما يفسد العمل",
                                },
                                "qarina": {
                                    "clue_nature": "HALIYYA_MAQAMIYYA",
                                    "blocks_literal_meaning": True,
                                    "anchor_slices": [],
                                    "anchor_selectors": [],
                                    "explanation_ar": "القرينة حالية مقامية عند الاستشهاد بالبيت في الإصلاح الاجتماعي أو السياسي.",
                                },
                            },
                        }
                    ],
                }
            ],
        }
    ]
    # Remove anchor_slices key from candidate qarina input
    del interps[0]["loci"][0]["analyses"][0]["frame"]["qarina"]["anchor_slices"]
    cand = _approved_candidate(
        "cand_b10b_w2_044",
        units,
        "u0",
        interps,
        source_overrides={"maqam_note_ar": "يضرب مثلا لمن يعمل على إصلاح أمر يقوضه غيره."},
    )
    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine


def test_enr_w001_095_urfiyya_shariyya_qarina_with_alternative_reading():
    """enr_w001_095 (BAYAN-016D-P05-003): MAJAZ_MURSAL/KULLIYYA with URFIYYA_SHARIYYA + literal alt."""
    units = [
        {
            "unit_id": "u_target",
            "unit_kind": "QURANIC_AYA",
            "text_display": "وَالسَّارِقُ وَالسَّارِقَةُ فَاقْطَعُوا أَيْدِيَهُمَا",
        }
    ]
    interps = [
        {
            "interpretation_rank": 1,
            "interpretation_note_ar": "قراءة الكلية بالبيان الفقهي مقابل الحقيقة العرفية.",
            "loci": [
                {
                    "locus_id": "loc_1",
                    "context_sufficiency": "CONTEXT_DEPENDENT",
                    "context_dependency_kind": "SHARI_URFI_EXTRA_TEXTUAL",
                    "locus_selectors": [
                        {"unit_id": "u_target", "text": "فاقطعوا أيديهما", "granularity": "PHRASE"}
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "MAJAZ_MURSAL",
                                "alaqa": "KULLIYYA",
                                "lafz_majazi": {
                                    "realization": "SURFACE",
                                    "extent_selectors": [
                                        {"unit_id": "u_target", "text": "أيدي", "granularity": "SUBWORD_STEM"}
                                    ],
                                },
                                "mana_haqiqi_murad": {
                                    "realization": "ELIDED_CONCEPT",
                                    "concept_gloss_ar": "الجزء المقصود من يد كل واحد (الكف من الرسغ)",
                                },
                                "qarina": {
                                    "clue_nature": "URFIYYA_SHARIYYA",
                                    "blocks_literal_meaning": True,
                                    "anchor_selectors": [],
                                    "explanation_ar": "إرادة الجزء تتوقف على حد القطع المعروف من البيان الشرعي والفقهي.",
                                },
                            },
                        }
                    ],
                }
            ],
        },
        {
            "interpretation_rank": 2,
            "interpretation_note_ar": "حقيقة لغوية أو عرفية إن كانت اليد اسما للجزء المخصوص.",
            "loci": [],
        },
    ]
    cand = _approved_candidate(
        "BAYAN-016D-P05-003",
        units,
        "u_target",
        interps,
        source_overrides={"text_register": "QURAN_IMLAI_STANDARD"},
    )
    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine
    assert len(res.annotation.interpretations) == 2


def test_enr_w001_015_kinaya_nisba_optional_relational_predicate():
    """enr_w001_015 (BAYAN-014V-P03-003): KINAYA/NISBA with optional relational_predicate."""
    units = [
        {
            "unit_id": "u_target",
            "unit_kind": "POETIC_BAYT",
            "text_display": "بنى المجد بيتا فاستقر عماده علينا فأعيا الناس أن يتحولا",
        }
    ]
    interps = [
        {
            "interpretation_rank": 1,
            "loci": [
                {
                    "locus_id": "loc_1",
                    "context_sufficiency": "SELF_CONTAINED",
                    "locus_selectors": [
                        {"unit_id": "u_target", "text": "بنى المجد بيتا فاستقر عماده علينا", "granularity": "CLAUSE"}
                    ],
                    "analyses": [
                        {
                            "rank": 1,
                            "frame": {
                                "frame_type": "KINAYA",
                                "inference_tier": "QARIBA",
                                "makni_bihi_surface": {
                                    "realization": "SURFACE",
                                    "extent_selectors": [
                                        {"unit_id": "u_target", "text": "بنى المجد بيتا فاستقر عماده علينا", "granularity": "CLAUSE"}
                                    ],
                                },
                                "target": {
                                    "target_kind": "NISBA",
                                    "explicit_sifa": {
                                        "realization": "SURFACE",
                                        "extent_selectors": [{"unit_id": "u_target", "text": "المجد", "granularity": "WORD"}],
                                    },
                                    "explicit_locus_container": {
                                        "realization": "SURFACE",
                                        "extent_selectors": [{"unit_id": "u_target", "text": "بيتا", "granularity": "WORD"}],
                                    },
                                    "mawsuf_anchor": {
                                        "realization": "SURFACE",
                                        "extent_selectors": [
                                            {"unit_id": "u_target", "text": "نا", "granularity": "SUBWORD_ENCLITIC", "occurrence": 1}
                                        ],
                                    },
                                    "relational_predicate": {
                                        "realization": "SURFACE",
                                        "extent_selectors": [
                                            {"unit_id": "u_target", "text": "فاستقر عماده على", "granularity": "PHRASE"}
                                        ] if False else [
                                            {"unit_id": "u_target", "text": "فاستقر عماده", "granularity": "CLAUSE"},
                                            {"unit_id": "u_target", "text": "على", "granularity": "SUBWORD_PROCLITIC"},
                                        ],
                                    },
                                    "polarity": "AFFIRM_ATTRIBUTION",
                                    "proposition_gloss_ar": "ثبوت المجد والشرف لنا واستقراره الدائم فينا",
                                },
                            },
                        }
                    ],
                }
            ],
        }
    ]
    # Note: in 'علينا', base text has 'علينا' -> 'على' is not a substring of 'علينا' (alif maqsura vs ya).
    # Use exact base substring 'فاستقر عماده' + 'علينا' or 'فاستقر عماده علين'.
    interps[0]["loci"][0]["analyses"][0]["frame"]["target"]["relational_predicate"]["extent_selectors"] = [
        {"unit_id": "u_target", "text": "فاستقر عماده", "granularity": "CLAUSE"}
    ]
    cand = _approved_candidate("BAYAN-014V-P03-003", units, "u_target", interps)
    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine

    # Verify export iterator includes target.relational_predicate
    frame_dict = res.annotation.model_dump(mode="json", exclude_none=True)["interpretations"][0]["loci"][0]["analyses"][0]["frame"]
    arg_names = [name for name, _, _ in _iter_frame_arguments(frame_dict)]
    assert "target.relational_predicate" in arg_names


def test_identity_preservation_and_lossless_migration_in_isolated_copy(tmp_path):
    """Verify passage_id identity preservation and lossless 2.1.0 -> 2.2.0-exp migration."""
    src_dir = REPO_ROOT / "data" / "samples"
    dst_dir = tmp_path / "isolated_samples_v22"
    shutil.copytree(src_dir, dst_dir)

    passages = [json.loads(l) for l in (dst_dir / "passages.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    anns = [json.loads(l) for l in (dst_dir / "annotations.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    # Verify passage_id invariance across schema_version
    for p in passages:
        p_v21 = PassageRecord.model_validate(p)
        p_v22 = PassageRecord.model_validate({**p, "schema_version": "2.2.0-exp"})
        pid_v21 = compute_passage_id(p_v21.doc_work_id, p_v21.text_register, p_v21.units)
        pid_v22 = compute_passage_id(p_v22.doc_work_id, p_v22.text_register, p_v22.units)
        assert pid_v21 == pid_v22 == p_v21.passage_id

    # Migrate isolated copy to 2.2.0-exp
    (dst_dir / "passages.jsonl").write_text(
        "\n".join(json.dumps({**p, "schema_version": "2.2.0-exp"}, ensure_ascii=False) for p in passages) + "\n",
        encoding="utf-8",
    )
    (dst_dir / "annotations.jsonl").write_text(
        "\n".join(json.dumps({**a, "schema_version": "2.2.0-exp"}, ensure_ascii=False) for a in anns) + "\n",
        encoding="utf-8",
    )

    report = validate_store(
        dst_dir / "passages.jsonl",
        dst_dir / "annotations.jsonl",
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
    )
    assert not report.issues, report.issues
    assert report.passage_count == len(passages)
    assert report.annotation_count == len(anns)
