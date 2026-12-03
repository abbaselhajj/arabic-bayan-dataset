"""Regression tests for BAYAN-008C and BAYAN-008C1 deterministic evidence-preserving compiler."""

import json

import pytest

from bayan_dataset.compiler import (
    COMPILER_VERSION,
    INPUT_CONTRACT_VERSION,
    SIDECAR_VERSION,
    compile_candidate,
    compile_candidates,
    compile_jsonl_file,
)
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.store_validator import validate_store
from tests.conftest import REPO_ROOT


def _base_source(doc_work_id: str = "jawahir_test", register: str = "CLASSICAL_PROSE") -> dict:
    return {
        "doc_work_id": doc_work_id,
        "author_id": "auth_alhashimi",
        "split_cluster_id": f"cl_{doc_work_id}",
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "license_tier": "COMMERCIAL_CORE",
        "license_spdx": "Public-Domain",
        "source_provenance": "Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf",
        "page_locators": ["p.274 / pdf:274 / idx:273"],
        "text_register": register,
    }


def _primary_frame_evidence(status: str = "SOURCE_EXPLICIT", locator: str = "p.274") -> list[dict]:
    return [
        {
            "field_path": "interpretations[0].loci[0].analyses[0].frame",
            "status": status,
            "source_locator": locator,
        }
    ]


def test_simile_with_attached_kaf_and_sidecar_preservation():
    cand = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_c01",
        "annotation_id": "ann_c01_u0",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [
            {"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "اشتريت ثوبًا أحمر كالورد"}
        ],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "interpretation_rank": 1,
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "ثوبا أحمر كالورد", "granularity": "PHRASE"}],
                        "analyses": [
                            {
                                "rank": 1,
                                "frame": {
                                    "frame_type": "TASHBIH",
                                    "scope": "MUFRAD",
                                    "pairing_topology": "SINGLE",
                                    "adat_pos": "HARF",
                                    "pairings": [
                                        {
                                            "pair_id": "p1",
                                            "mushabbah": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"text": "ثوبا", "granularity": "WORD"}],
                                            },
                                            "mushabbah_bihi": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"text": "الورد", "granularity": "SUBWORD_STEM"}],
                                            },
                                            "pair_adat": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"text": "ك", "granularity": "SUBWORD_PROCLITIC", "occurrence": 1}],
                                            },
                                            "pair_wajh": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"text": "أحمر", "granularity": "WORD"}],
                                                "concept_gloss_ar": "الحمرة",
                                            },
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
        ],
        "field_evidence": [
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame.pairings[0].mushabbah",
                "status": "SOURCE_EXPLICIT",
                "source_locator": "p.274",
            },
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame.pairings[0].pair_adat",
                "status": "ANNOTATOR_INFERRED",
                "note": "Split ك from كالورد",
            },
        ],
    }

    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine
    assert res.passage is not None and res.annotation is not None
    assert res.passage.units[0].text_display == "اشتريت ثوبًا أحمر كالورد"
    assert res.passage.units[0].text_base == "اشتريت ثوبا أحمر كالورد"
    assert res.passage.passage_id == compute_passage_id(
        "jawahir_test", "CLASSICAL_PROSE", res.passage.units
    )

    frame = res.annotation.interpretations[0].loci[0].analyses[0].frame
    assert frame.computed_completeness == "MURSAL_MUFASSAL"
    assert frame.pairings[0].pair_adat.extent_slices[0].text == "ك"
    assert frame.pairings[0].pair_adat.extent_slices[0].start == 17
    assert frame.pairings[0].pair_adat.extent_slices[0].end == 18
    assert frame.pairings[0].mushabbah_bihi.extent_slices[0].text == "الورد"
    assert frame.pairings[0].pair_wajh.concept_gloss_ar == "الحمرة"

    assert res.sidecar["sidecar_version"] == SIDECAR_VERSION
    assert res.sidecar["compiler_version"] == COMPILER_VERSION
    assert res.sidecar["outcome"] == "ACCEPTED"
    assert res.sidecar["compiled_passage_id"] == res.passage.passage_id
    assert res.sidecar["compiled_annotation_id"] == res.annotation.annotation_id
    assert res.sidecar["original_candidate"] == cand
    assert len(res.sidecar["field_evidence"]) == 2
    default_fields = {d["field"] for d in res.sidecar["mechanical_defaults"]}
    assert "loc_1.analysis[1].school_basis" in default_fields
    assert "loc_1.analysis[1].novelty_tier" in default_fields
    assert "loc_1.single_sentence_fallback" in default_fields


def test_implicit_conceptual_component_without_surface_span_and_nullable_kinaya():
    cand_c02 = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_c02",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "الأرض ياقوتة"}],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "الأرض ياقوتة", "granularity": "CLAUSE"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "TASHBIH",
                                    "scope": "MUFRAD",
                                    "pairings": [
                                        {
                                            "pair_id": "p1",
                                            "mushabbah": {"realization": "SURFACE", "extent_selectors": [{"text": "الأرض", "granularity": "WORD"}]},
                                            "mushabbah_bihi": {"realization": "SURFACE", "extent_selectors": [{"text": "ياقوتة", "granularity": "WORD"}]},
                                            "pair_wajh": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "الخضرة"},
                                            "baligh_syntax": "MUBTADA_KHABAR",
                                        }
                                    ],
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(locator="p.275"),
    }
    res2 = compile_candidate(cand_c02)
    assert res2.outcome == "ACCEPTED", res2.quarantine
    f2 = res2.annotation.interpretations[0].loci[0].analyses[0].frame
    assert f2.computed_completeness == "BALIGH"
    assert f2.pairings[0].pair_wajh.realization == "ELIDED_CONCEPT"
    assert f2.pairings[0].pair_wajh.extent_slices == []
    assert f2.pairings[0].pair_wajh.concept_gloss_ar == "الخضرة"

    # Kinaya with null inference_tier and qarina + UNSPECIFIED optional evidence status
    cand_c08 = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_c08",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أبناء النيل"}],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "أبناء النيل", "granularity": "PHRASE"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "KINAYA",
                                    "inference_tier": None,
                                    "makni_bihi_surface": {
                                        "realization": "SURFACE",
                                        "extent_selectors": [{"text": "أبناء النيل", "granularity": "PHRASE"}],
                                    },
                                    "target": {
                                        "target_kind": "MAWSUF",
                                        "implied_mawsuf_gloss_ar": "المصريون",
                                    },
                                    "qarina": None,
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": [
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame.target",
                "status": "SOURCE_EXPLICIT",
                "source_locator": "p.345",
            },
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame.inference_tier",
                "status": "UNSPECIFIED",
                "note": "Legitimately unspecified optional field",
            },
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame.qarina",
                "status": "UNSPECIFIED",
                "note": "Legitimately unspecified optional field",
            },
        ],
    }
    res8 = compile_candidate(cand_c08)
    assert res8.outcome == "ACCEPTED", res8.quarantine
    f8 = res8.annotation.interpretations[0].loci[0].analyses[0].frame
    assert f8.inference_tier is None
    assert f8.qarina is None


def test_multiple_loci_and_alternative_analyses_preserved():
    cand = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_multi_alt",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [
            {
                "unit_id": "u0",
                "unit_kind": "PROSE_SENTENCE",
                "text_display": "المَجْدُ بَيْنَ ثَوْبَيْهِ وَالكَرَمُ مِلْءُ بُرْدَيْهِ",
            }
        ],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "interpretation_rank": 1,
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "المجد بين ثوبيه", "granularity": "CLAUSE"}],
                        "analyses": [
                            {
                                "rank": 1,
                                "school_basis": "JUMHUR_QAZWINI_CANON",
                                "frame": {
                                    "frame_type": "KINAYA",
                                    "inference_tier": "QARIBA",
                                    "makni_bihi_surface": {"realization": "SURFACE", "extent_selectors": [{"text": "المجد بين ثوبيه", "granularity": "CLAUSE"}]},
                                    "target": {
                                        "target_kind": "NISBA",
                                        "explicit_sifa": {"realization": "SURFACE", "extent_selectors": [{"text": "المجد", "granularity": "WORD"}]},
                                        "explicit_locus_container": {"realization": "SURFACE", "extent_selectors": [{"text": "ثوبي", "granularity": "SUBWORD_STEM"}]},
                                        "mawsuf_anchor": {"realization": "SURFACE", "extent_selectors": [{"text": "ه", "granularity": "SUBWORD_ENCLITIC", "occurrence": 1}]},
                                        "proposition_gloss_ar": "ثبوت المجد للممدوح",
                                    },
                                    "qarina": {
                                        "clue_nature": "TARKIBIYYA_DAKHILIYYA",
                                        "blocks_literal_meaning": False,
                                        "explanation_ar": "إسناد المجد إلى ما يحيط بالممدوح من ثوبين",
                                    },
                                },
                            },
                            {
                                "rank": 2,
                                "school_basis": "PRAGMATIC_MAJAZ_KINAYA_DUALITY",
                                "frame": {
                                    "frame_type": "KINAYA",
                                    "makni_bihi_surface": {"realization": "SURFACE", "extent_selectors": [{"text": "المجد بين ثوبيه", "granularity": "CLAUSE"}]},
                                    "target": {"target_kind": "MAWSUF", "implied_mawsuf_gloss_ar": "الممدوح"},
                                    "qarina": {
                                        "clue_nature": "TARKIBIYYA_DAKHILIYYA",
                                        "blocks_literal_meaning": False,
                                        "explanation_ar": "توجيه ثانٍ يبرز الموصوف من مجموع القول",
                                    },
                                },
                            },
                        ],
                    },
                    {
                        "locus_id": "loc_2",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "الكرم ملء برديه", "granularity": "CLAUSE"}],
                        "analyses": [
                            {
                                "rank": 1,
                                "frame": {
                                    "frame_type": "KINAYA",
                                    "inference_tier": "QARIBA",
                                    "makni_bihi_surface": {"realization": "SURFACE", "extent_selectors": [{"text": "الكرم ملء برديه", "granularity": "CLAUSE"}]},
                                    "target": {
                                        "target_kind": "NISBA",
                                        "explicit_sifa": {"realization": "SURFACE", "extent_selectors": [{"text": "الكرم", "granularity": "SUBWORD_STEM"}]},
                                        "explicit_locus_container": {"realization": "SURFACE", "extent_selectors": [{"text": "بردي", "granularity": "SUBWORD_STEM"}]},
                                        "mawsuf_anchor": {"realization": "SURFACE", "extent_selectors": [{"text": "ه", "granularity": "SUBWORD_ENCLITIC", "occurrence": 2}]},
                                        "proposition_gloss_ar": "ثبوت الكرم للممدوح",
                                    },
                                    "qarina": {"clue_nature": "TARKIBIYYA_DAKHILIYYA", "blocks_literal_meaning": False},
                                },
                            }
                        ],
                    },
                ],
                "inter_locus_relations": [
                    {"source_locus_id": "loc_2", "target_locus_id": "loc_1", "relation": "COORDINATED_PARALLEL"}
                ],
            }
        ],
        "field_evidence": _primary_frame_evidence(locator="p.347"),
    }

    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED", res.quarantine
    interp = res.annotation.interpretations[0]
    assert len(interp.loci) == 2
    assert len(interp.loci[0].analyses) == 2
    assert interp.loci[0].analyses[1].school_basis == "PRAGMATIC_MAJAZ_KINAYA_DUALITY"
    assert len(interp.inter_locus_relations) == 1


def test_repeated_surface_expressions_ambiguous_quarantined_and_explicit_occurrence_accepted():
    def make_cand(occ):
        sel = {"text": "أسدا", "granularity": "WORD"}
        if occ is not None:
            sel["occurrence"] = occ
        return {
            "input_schema_version": INPUT_CONTRACT_VERSION,
            "candidate_id": f"cand_occ_{occ}",
            "review_status": "APPROVED",
            "source": _base_source(),
            "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "رأيت أسدا يخاطب أسدا"}],
            "target_unit_id": "u0",
            "interpretations": [
                {
                    "loci": [
                        {
                            "locus_id": "loc_1",
                            "context_sufficiency": "SELF_CONTAINED",
                            "locus_selectors": [sel],
                            "analyses": [
                                {
                                    "frame": {
                                        "frame_type": "ISTIARA",
                                        "mention_mode": "TASRIHIYYA",
                                        "locus_morphology": "ISM_JAMID_ASLIYYA",
                                        "lafz_mustaar": {"realization": "SURFACE", "extent_selectors": [sel]},
                                        "mustaar_lahu": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "رجل شجاع"},
                                        "mustaar_minhu": {"realization": "SURFACE", "extent_selectors": [sel]},
                                        "jami": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "الشجاعة"},
                                        "qarina": {
                                            "clue_nature": "LAFZIYYA",
                                            "blocks_literal_meaning": True,
                                            "anchor_selectors": [{"text": "يخاطب", "granularity": "WORD"}],
                                        },
                                    }
                                }
                            ],
                        }
                    ]
                }
            ],
            "field_evidence": _primary_frame_evidence(),
        }

    ambig = compile_candidate(make_cand(None))
    assert ambig.outcome == "QUARANTINED"
    assert any("explicit 'occurrence' is required" in r for r in ambig.quarantine["reasons"])

    explicit = compile_candidate(make_cand(2))
    assert explicit.outcome == "ACCEPTED", explicit.quarantine
    sl = explicit.annotation.interpretations[0].loci[0].locus_slices[0]
    assert sl.start == 16 and sl.end == 20 and sl.text == "أسدا"


def test_contextual_evidence_valid_and_missing_cases():
    def make_ctx_cand(anchor_unit_id: str):
        return {
            "input_schema_version": INPUT_CONTRACT_VERSION,
            "candidate_id": f"cand_ctx_{anchor_unit_id}",
            "review_status": "APPROVED",
            "source": _base_source(),
            "units": [
                {"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "اصطف الجند لتحية القائد."},
                {"unit_id": "u1", "unit_kind": "PROSE_SENTENCE", "text_display": "ودخل الأسد الساحة."},
            ],
            "target_unit_id": "u1",
            "interpretations": [
                {
                    "loci": [
                        {
                            "locus_id": "loc_1",
                            "context_sufficiency": "CONTEXT_DEPENDENT",
                            "locus_selectors": [{"text": "الأسد", "granularity": "WORD"}],
                            "analyses": [
                                {
                                    "frame": {
                                        "frame_type": "ISTIARA",
                                        "mention_mode": "TASRIHIYYA",
                                        "locus_morphology": "ISM_JAMID_ASLIYYA",
                                        "lafz_mustaar": {"realization": "SURFACE", "extent_selectors": [{"text": "الأسد", "granularity": "WORD"}]},
                                        "mustaar_lahu": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "القائد"},
                                        "mustaar_minhu": {"realization": "SURFACE", "extent_selectors": [{"text": "الأسد", "granularity": "WORD"}]},
                                        "jami": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "الشجاعة"},
                                        "qarina": {
                                            "clue_nature": "SIYAQIYYA_KHARIJIYYA",
                                            "blocks_literal_meaning": True,
                                            "anchor_selectors": [
                                                {"unit_id": anchor_unit_id, "text": "القائد" if anchor_unit_id == "u0" else "الساحة", "granularity": "WORD"}
                                            ],
                                            "explanation_ar": "القرينة في الوحدة المجاورة",
                                        },
                                    }
                                }
                            ],
                        }
                    ]
                }
            ],
            "field_evidence": _primary_frame_evidence(),
        }

    ok = compile_candidate(make_ctx_cand("u0"))
    assert ok.outcome == "ACCEPTED", ok.quarantine
    assert ok.annotation.interpretations[0].loci[0].analyses[0].frame.qarina.anchor_slices[0].unit_id == "u0"

    missing_ext = compile_candidate(make_ctx_cand("u1"))
    assert missing_ext.outcome == "QUARANTINED"
    assert missing_ext.annotation is None


def test_schema_aligned_enums_itibar_ma_yakunu_tamthiliyya_and_majaz_aqli():
    # 1. Majaz Mursal: ITIBAR_MA_YAKUNU
    cand_mm = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_itibar_yakunu",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أوقدت نارا"}],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "نارا", "granularity": "WORD"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "MAJAZ_MURSAL",
                                    "alaqa": "ITIBAR_MA_YAKUNU",
                                    "lafz_majazi": {"realization": "SURFACE", "extent_selectors": [{"text": "نارا", "granularity": "WORD"}]},
                                    "mana_haqiqi_murad": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "حطبا يؤول إلى نار"},
                                    "qarina": {"clue_nature": "LAFZIYYA", "blocks_literal_meaning": True, "anchor_selectors": [{"text": "أوقدت", "granularity": "WORD"}]},
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(locator="p.300"),
    }
    res_mm = compile_candidate(cand_mm)
    assert res_mm.outcome == "ACCEPTED", res_mm.quarantine
    assert res_mm.annotation.interpretations[0].loci[0].analyses[0].frame.alaqa == "ITIBAR_MA_YAKUNU"

    # 2. Istiara: TAMTHILIYYA + TARKIB_TAMTHILIYYA
    cand_tam = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_tamthiliyya",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أراك تقدم رجلا وتؤخر أخرى في هذا الأمر."}],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "تقدم رجلا وتؤخر أخرى", "granularity": "CLAUSE"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "ISTIARA",
                                    "mention_mode": "TAMTHILIYYA",
                                    "locus_morphology": "TARKIB_TAMTHILIYYA",
                                    "lafz_mustaar": {"realization": "SURFACE", "extent_selectors": [{"text": "تقدم رجلا وتؤخر أخرى", "granularity": "CLAUSE"}]},
                                    "mustaar_lahu": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "التردد في الإقدام والإحجام"},
                                    "mustaar_minhu": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "حيرة السائر المقدم رجلا والمؤخر أخرى"},
                                    "jami": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "الحيرة والاضطراب بين الإقدام والإحجام"},
                                    "qarina": {"clue_nature": "LAFZIYYA", "blocks_literal_meaning": True, "anchor_selectors": [{"text": "في هذا الأمر", "granularity": "PHRASE"}]},
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(locator="p.318"),
    }
    res_tam = compile_candidate(cand_tam)
    assert res_tam.outcome == "ACCEPTED", res_tam.quarantine
    f_tam = res_tam.annotation.interpretations[0].loci[0].analyses[0].frame
    assert f_tam.mention_mode == "TAMTHILIYYA"
    assert f_tam.locus_morphology == "TARKIB_TAMTHILIYYA"

    # 3. MajazAqli: isnad_alaqa
    cand_ma = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_majaz_aqli",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "بنى الأمير المدينة"}],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "بنى الأمير", "granularity": "PHRASE"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "MAJAZ_AQLI",
                                    "isnad_alaqa": "SABABIYYA",
                                    "musnad": {"realization": "SURFACE", "extent_selectors": [{"text": "بنى", "granularity": "WORD"}]},
                                    "musnad_ilayhi_zahir": {"realization": "SURFACE", "extent_selectors": [{"text": "الأمير", "granularity": "WORD"}]},
                                    "musnad_ilayhi_haqiqi": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "العمال والبناؤون بأمره"},
                                    "qarina": {"clue_nature": "TARKIBIYYA_DAKHILIYYA", "blocks_literal_meaning": True},
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(locator="p.325"),
    }
    res_ma = compile_candidate(cand_ma)
    assert res_ma.outcome == "ACCEPTED", res_ma.quarantine
    assert res_ma.annotation.interpretations[0].loci[0].analyses[0].frame.isnad_alaqa == "SABABIYYA"


def test_evidence_integrity_negative_safeguards_and_context_quarantine():
    # 1. Nonexistent / relative evidence path -> quarantined
    bad_path = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_bad_ev_path",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أبناء النيل"}],
        "target_unit_id": "u0",
        "confirmed_literal_negative": True,
        "field_evidence": [{"field_path": "nonexistent_field.x", "status": "SOURCE_EXPLICIT"}],
    }
    assert compile_candidate(bad_path).outcome == "QUARANTINED"

    # 2. Contradictory duplicate field_evidence statuses -> quarantined
    contra_ev = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_contra_ev",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أبناء النيل"}],
        "target_unit_id": "u0",
        "confirmed_literal_negative": True,
        "field_evidence": [
            {"field_path": "confirmed_literal_negative", "status": "SOURCE_EXPLICIT"},
            {"field_path": "confirmed_literal_negative", "status": "DISPUTED"},
        ],
    }
    assert compile_candidate(contra_ev).outcome == "QUARANTINED"

    # 3. Contradictory confirmed_literal_negative=True with figurative loci -> quarantined
    contra_neg = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_contra_neg",
        "review_status": "APPROVED",
        "confirmed_literal_negative": True,
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "الأرض ياقوتة"}],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "الأرض ياقوتة", "granularity": "CLAUSE"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "TASHBIH",
                                    "scope": "MUFRAD",
                                    "pairings": [
                                        {
                                            "pair_id": "p1",
                                            "mushabbah": {"realization": "SURFACE", "extent_selectors": [{"text": "الأرض", "granularity": "WORD"}]},
                                            "mushabbah_bihi": {"realization": "SURFACE", "extent_selectors": [{"text": "ياقوتة", "granularity": "WORD"}]},
                                            "baligh_syntax": "MUBTADA_KHABAR",
                                        }
                                    ],
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(),
    }
    assert compile_candidate(contra_neg).outcome == "QUARANTINED"

    # 4. Valid confirmed_literal_negative=True with SOURCE_EXPLICIT evidence -> ACCEPTED
    valid_neg = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_valid_neg",
        "review_status": "APPROVED",
        "confirmed_literal_negative": True,
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "جلس الطالب في القاعة."}],
        "target_unit_id": "u0",
        "interpretations": [],
        "field_evidence": [{"field_path": "confirmed_literal_negative", "status": "ANNOTATOR_INFERRED"}],
    }
    r_neg = compile_candidate(valid_neg)
    assert r_neg.outcome == "ACCEPTED", r_neg.quarantine
    assert r_neg.annotation.interpretations[0].loci == []

    # 5. External non-qarina span on CONTEXT_DEPENDENT Tashbih -> quarantined without relocation
    ext_tashbih = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_ext_tashbih",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [
            {"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "القائد الفاتح."},
            {"unit_id": "u1", "unit_kind": "PROSE_SENTENCE", "text_display": "بحر في عطائه."},
        ],
        "target_unit_id": "u1",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "CONTEXT_DEPENDENT",
                        "locus_selectors": [{"text": "بحر", "granularity": "WORD"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "TASHBIH",
                                    "scope": "MUFRAD",
                                    "pairings": [
                                        {
                                            "pair_id": "p1",
                                            "mushabbah": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"unit_id": "u0", "text": "القائد", "granularity": "WORD"}],
                                            },
                                            "mushabbah_bihi": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"text": "بحر", "granularity": "WORD"}],
                                            },
                                            "baligh_syntax": "MUBTADA_KHABAR",
                                        }
                                    ],
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(),
    }
    r_ext = compile_candidate(ext_tashbih)
    assert r_ext.outcome == "QUARANTINED"
    assert any("External non-qarina selector" in r for r in r_ext.quarantine["reasons"])


def test_output_safety_incompatible_passage_overwrite_guard_and_malformed_jsonl(tmp_path):
    # 1. Incompatible metadata on shared passage_id -> second candidate quarantined
    c1 = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_shared_1",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [
            {"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "رعت الماشية الغيث"},
            {"unit_id": "u1", "unit_kind": "PROSE_SENTENCE", "text_display": "جلس الطالب في القاعة."},
        ],
        "target_unit_id": "u0",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "context_sufficiency": "SELF_CONTAINED",
                        "locus_selectors": [{"text": "الغيث", "granularity": "WORD"}],
                        "analyses": [
                            {
                                "frame": {
                                    "frame_type": "MAJAZ_MURSAL",
                                    "alaqa": "SABABIYYA",
                                    "lafz_majazi": {"realization": "SURFACE", "extent_selectors": [{"text": "الغيث", "granularity": "WORD"}]},
                                    "mana_haqiqi_murad": {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": "النبات"},
                                    "qarina": {"clue_nature": "LAFZIYYA", "blocks_literal_meaning": True, "anchor_selectors": [{"text": "رعت", "granularity": "WORD"}]},
                                }
                            }
                        ],
                    }
                ]
            }
        ],
        "field_evidence": _primary_frame_evidence(),
    }
    c2_incompat = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_shared_2",
        "review_status": "APPROVED",
        "confirmed_literal_negative": True,
        "source": {**_base_source(), "split_cluster_id": "cl_DIFFERENT"},
        "units": c1["units"],
        "target_unit_id": "u1",
        "field_evidence": [{"field_path": "confirmed_literal_negative", "status": "ANNOTATOR_INFERRED"}],
    }
    batch_res = compile_candidates([c1, c2_incompat])
    assert len(batch_res["passages"]) == 1
    assert len(batch_res["annotations"]) == 1
    assert len(batch_res["quarantined"]) == 1
    assert "Incompatible passage metadata" in batch_res["quarantined"][0]["reasons"][0]

    # 2. Malformed JSONL line is quarantined, and overwrite=False refuses existing output dir
    in_path = tmp_path / "candidates.jsonl"
    in_path.write_text(
        json.dumps(c1, ensure_ascii=False) + "\n{not valid json\n",
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    lex_path = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"

    s1 = compile_jsonl_file(in_path, out_dir, lexicon_path=lex_path)
    assert s1["accepted_passages"] == 1
    assert s1["accepted_annotations"] == 1
    assert s1["quarantined"] == 1
    assert s1["sidecars"] == 2

    with pytest.raises(FileExistsError, match="Refusing to overwrite"):
        compile_jsonl_file(in_path, out_dir, lexicon_path=lex_path, overwrite=False)

    s2 = compile_jsonl_file(in_path, out_dir, lexicon_path=lex_path, overwrite=True)
    assert s2["accepted_annotations"] == 1

    rep = validate_store(
        passages_path=out_dir / "passages.jsonl",
        annotations_path=out_dir / "annotations.jsonl",
        lexicon_path=lex_path,
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert rep.is_valid, rep.format_summary()
