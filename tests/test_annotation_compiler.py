"""Regression tests for BAYAN-008C deterministic evidence-preserving annotation compiler."""

import json
from pathlib import Path

from bayan_dataset.compiler import (
    COMPILER_VERSION,
    INPUT_CONTRACT_VERSION,
    SIDECAR_VERSION,
    compile_candidate,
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
            {"field_path": "pairings[0].mushabbah", "status": "SOURCE_EXPLICIT", "source_locator": "p.274"},
            {"field_path": "pairings[0].pair_adat", "status": "ANNOTATOR_INFERRED", "note": "Split ك from كالورد"},
        ],
    }

    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED"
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

    # Evidence sidecar preserves original candidate, evidence, and mechanical defaults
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
    # 1. Simile with implicit ELIDED_CONCEPT ground (no surface span)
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
    }
    res2 = compile_candidate(cand_c02)
    assert res2.outcome == "ACCEPTED"
    f2 = res2.annotation.interpretations[0].loci[0].analyses[0].frame
    assert f2.computed_completeness == "BALIGH"
    assert f2.pairings[0].pair_wajh.realization == "ELIDED_CONCEPT"
    assert f2.pairings[0].pair_wajh.extent_slices == []
    assert f2.pairings[0].pair_wajh.concept_gloss_ar == "الخضرة"

    # 2. Kinaya with null inference_tier and qarina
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
    }
    res8 = compile_candidate(cand_c08)
    assert res8.outcome == "ACCEPTED"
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
    }

    res = compile_candidate(cand)
    assert res.outcome == "ACCEPTED"
    interp = res.annotation.interpretations[0]
    assert len(interp.loci) == 2
    assert len(interp.loci[0].analyses) == 2
    assert interp.loci[0].analyses[1].school_basis == "PRAGMATIC_MAJAZ_KINAYA_DUALITY"
    assert len(interp.inter_locus_relations) == 1


def test_repeated_surface_expressions_ambiguous_quarantined_and_explicit_occurrence_accepted():
    # "أسدا" appears twice in "رأيت أسدا يخاطب أسدا" -> ambiguous without occurrence!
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
        }

    ambig = compile_candidate(make_cand(None))
    assert ambig.outcome == "QUARANTINED"
    assert any("explicit 'occurrence' is required" in r for r in ambig.quarantine["reasons"])

    explicit = compile_candidate(make_cand(2))
    assert explicit.outcome == "ACCEPTED"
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
        }

    ok = compile_candidate(make_ctx_cand("u0"))
    assert ok.outcome == "ACCEPTED"
    assert ok.annotation.interpretations[0].loci[0].analyses[0].frame.qarina.anchor_slices[0].unit_id == "u0"

    missing_ext = compile_candidate(make_ctx_cand("u1"))
    assert missing_ext.outcome == "QUARANTINED"
    assert missing_ext.annotation is None


def test_unsupported_relation_unknown_field_and_unresolved_never_become_negatives():
    # 1. Unsupported Majaz Mursal relation ("المصدرية") -> quarantined, never substituted
    bad_rel = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_bad_rel",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "رعت الماشية الغيث"}],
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
                                    "alaqa": "المصدرية",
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
    }
    r_rel = compile_candidate(bad_rel)
    assert r_rel.outcome == "QUARANTINED"
    assert r_rel.annotation is None

    # 2. Unknown extra field rejected/quarantined
    extra_field = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_extra",
        "review_status": "APPROVED",
        "unexpected_extra": "should_fail",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أبناء النيل"}],
        "target_unit_id": "u0",
        "confirmed_literal_negative": True,
    }
    r_extra = compile_candidate(extra_field)
    assert r_extra.outcome == "QUARANTINED"

    # 3. Unresolved or empty candidate WITHOUT confirmed_literal_negative=True NEVER becomes loci=[]
    empty_unconfirmed = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_empty_unconfirmed",
        "review_status": "APPROVED",
        "confirmed_literal_negative": False,
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أبناء النيل"}],
        "target_unit_id": "u0",
        "interpretations": [],
    }
    r_empty = compile_candidate(empty_unconfirmed)
    assert r_empty.outcome == "QUARANTINED"
    assert r_empty.annotation is None

    unresolved = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_unresolved",
        "review_status": "UNRESOLVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "أبناء النيل"}],
        "target_unit_id": "u0",
        "unresolved_fields": ["inference_tier"],
    }
    r_unres = compile_candidate(unresolved)
    assert r_unres.outcome == "QUARANTINED"
    assert r_unres.sidecar["outcome"] == "QUARANTINED"
    assert r_unres.sidecar["unresolved_fields"] == ["inference_tier"]


def test_compile_jsonl_file_is_deterministic_and_passes_store_validator(tmp_path):
    in_path = tmp_path / "candidates.jsonl"
    cand_ok = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_det_01",
        "review_status": "APPROVED",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "رعت الماشية الغيث"}],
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
    }
    cand_q = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_det_q",
        "review_status": "NEEDS_REVIEW",
        "source": _base_source(),
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "شربت ماء النيل"}],
        "target_unit_id": "u0",
        "unresolved_fields": ["qarina.blocks_literal_meaning"],
    }
    in_path.write_text(
        json.dumps(cand_ok, ensure_ascii=False) + "\n" + json.dumps(cand_q, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    lex_path = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"

    s1 = compile_jsonl_file(in_path, out1, lexicon_path=lex_path)
    s2 = compile_jsonl_file(in_path, out2, lexicon_path=lex_path)

    assert s1["accepted_passages"] == 1
    assert s1["accepted_annotations"] == 1
    assert s1["quarantined"] == 1
    assert s1["sidecars"] == 2

    for fname in ("passages.jsonl", "annotations.jsonl", "evidence_sidecars.jsonl", "quarantined.jsonl"):
        assert (out1 / fname).read_bytes() == (out2 / fname).read_bytes()

    rep = validate_store(
        passages_path=out1 / "passages.jsonl",
        annotations_path=out1 / "annotations.jsonl",
        lexicon_path=lex_path,
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert rep.is_valid, rep.format_summary()
