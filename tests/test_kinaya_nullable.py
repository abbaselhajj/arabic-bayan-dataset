"""Regression tests for BAYAN-008B nullable KinayaFrame.inference_tier and KinayaFrame.qarina."""

import pytest
from pydantic import ValidationError

from bayan_dataset import (
    CandidateAnalysis,
    KinayaFrame,
    KinayaMawsufTarget,
    KinayaSifaTarget,
    PassageRecord,
    PassageUnit,
    QarinaSpec,
    RhetoricalArgument,
    RhetoricalLocus,
    UnitAnnotationRecord,
    UnitInterpretation,
    project_to_base,
    validate_annotation_against_passage,
)
from tests.conftest import mk_slice


def _make_single_unit_passage(pid: str, disp: str) -> tuple[PassageRecord, str]:
    base, _ = project_to_base(disp)
    p = PassageRecord(
        passage_id=pid,
        doc_work_id="jawahir_albalagha_test",
        split_cluster_id="cl_jawahir_test",
        stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Hindawi-2019-PD | p.345",
        text_register="CLASSICAL_PROSE",
        units=[
            PassageUnit(
                unit_id="u0",
                unit_index=0,
                unit_kind="PROSE_SENTENCE",
                text_display=disp,
                text_base=base,
            )
        ],
    )
    return p, base


def test_kinaya_with_unspecified_inference_tier_and_missing_qarina_validates():
    # C08-style case: أبناء النيل (MAWSUF, inference_tier=None, qarina=None)
    p_mawsuf, b_mawsuf = _make_single_unit_passage("psg_kin_c08", "أبناء النيل")
    ann_mawsuf = UnitAnnotationRecord(
        annotation_id="ann_kin_c08",
        passage_id="psg_kin_c08",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1",
                        context_sufficiency="SELF_CONTAINED",
                        locus_slices=[mk_slice(b_mawsuf, "أبناء النيل", "PHRASE")],
                        analyses=[
                            CandidateAnalysis(
                                frame=KinayaFrame(
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(b_mawsuf, "أبناء النيل", "PHRASE")],
                                    ),
                                    target=KinayaMawsufTarget(
                                        implied_mawsuf_gloss_ar="المصريون"
                                    ),
                                )
                            )
                        ],
                    )
                ]
            )
        ],
    )
    validate_annotation_against_passage(ann_mawsuf, p_mawsuf)
    frame = ann_mawsuf.interpretations[0].loci[0].analyses[0].frame
    assert frame.inference_tier is None
    assert frame.qarina is None

    # C07-style case: فلان كثير الرماد (SIFA, inference_tier="BAIDA_TALWIH", qarina=None)
    p_sifa, b_sifa = _make_single_unit_passage("psg_kin_c07", "فلان كثير الرماد")
    ann_sifa = UnitAnnotationRecord(
        annotation_id="ann_kin_c07",
        passage_id="psg_kin_c07",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1",
                        context_sufficiency="SELF_CONTAINED",
                        locus_slices=[mk_slice(b_sifa, "كثير الرماد", "PHRASE")],
                        analyses=[
                            CandidateAnalysis(
                                frame=KinayaFrame(
                                    inference_tier="BAIDA_TALWIH",
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(b_sifa, "كثير الرماد", "PHRASE")],
                                    ),
                                    target=KinayaSifaTarget(
                                        implied_sifa_gloss_ar="المضياف الكريم",
                                        mawsuf_bearer=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(b_sifa, "فلان", "WORD")],
                                        ),
                                    ),
                                )
                            )
                        ],
                    )
                ]
            )
        ],
    )
    validate_annotation_against_passage(ann_sifa, p_sifa)
    assert ann_sifa.interpretations[0].loci[0].analyses[0].frame.inference_tier == "BAIDA_TALWIH"
    assert ann_sifa.interpretations[0].loci[0].analyses[0].frame.qarina is None


def test_invalid_non_null_kinaya_qarina_and_tier_remain_rejected():
    b = "أبناء النيل"
    with pytest.raises(ValidationError, match="blocks_literal_meaning == False"):
        KinayaFrame(
            makni_bihi_surface=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b, "أبناء النيل", "PHRASE")],
            ),
            target=KinayaMawsufTarget(implied_mawsuf_gloss_ar="المصريون"),
            qarina=QarinaSpec(
                clue_nature="TARKIBIYYA_DAKHILIYYA",
                blocks_literal_meaning=True,
            ),
        )

    with pytest.raises(ValidationError):
        KinayaFrame(
            inference_tier="UNKNOWN_TIER",  # type: ignore[arg-type]
            makni_bihi_surface=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b, "أبناء النيل", "PHRASE")],
            ),
            target=KinayaMawsufTarget(implied_mawsuf_gloss_ar="المصريون"),
        )


def test_context_dependent_kinaya_requires_external_qarina_evidence():
    u0_d = "تحدث الخطيب عن ضفاف النهر الخالد."
    u1_d = "وأشاد بفضل أبناء النيل."
    u0_b, _ = project_to_base(u0_d)
    u1_b, _ = project_to_base(u1_d)
    passage = PassageRecord(
        passage_id="psg_kin_ctx",
        doc_work_id="test_ctx",
        split_cluster_id="cl_ctx",
        stream_pool="ENRICHED_TRAIN_DIAGNOSTIC",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC0-1.0",
        source_provenance="Test-CC0",
        text_register="MSA_EXPOSITORY",
        units=[
            PassageUnit(unit_id="u0", unit_index=0, unit_kind="PROSE_SENTENCE", text_display=u0_d, text_base=u0_b),
            PassageUnit(unit_id="u1", unit_index=1, unit_kind="PROSE_SENTENCE", text_display=u1_d, text_base=u1_b),
        ],
    )

    # 1. CONTEXT_DEPENDENT KinayaFrame with qarina=None MUST fail
    with pytest.raises(ValidationError, match="requires qarina.clue_nature == 'SIYAQIYYA_KHARIJIYYA'"):
        UnitAnnotationRecord(
            annotation_id="ann_kin_ctx_bad1",
            passage_id="psg_kin_ctx",
            target_unit_id="u1",
            interpretations=[
                UnitInterpretation(
                    loci=[
                        RhetoricalLocus(
                            locus_id="loc_1",
                            context_sufficiency="CONTEXT_DEPENDENT",
                            locus_slices=[mk_slice(u1_b, "أبناء النيل", "PHRASE", unit_id="u1")],
                            analyses=[
                                CandidateAnalysis(
                                    frame=KinayaFrame(
                                        makni_bihi_surface=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(u1_b, "أبناء النيل", "PHRASE", unit_id="u1")],
                                        ),
                                        target=KinayaMawsufTarget(implied_mawsuf_gloss_ar="المصريون"),
                                        qarina=None,
                                    )
                                )
                            ],
                        )
                    ]
                )
            ],
        )

    # 2. CONTEXT_DEPENDENT KinayaFrame with SIYAQIYYA_KHARIJIYYA pointing only to u1 (missing external unit) MUST fail
    with pytest.raises(ValidationError, match="neighboring passage unit"):
        UnitAnnotationRecord(
            annotation_id="ann_kin_ctx_bad2",
            passage_id="psg_kin_ctx",
            target_unit_id="u1",
            interpretations=[
                UnitInterpretation(
                    loci=[
                        RhetoricalLocus(
                            locus_id="loc_1",
                            context_sufficiency="CONTEXT_DEPENDENT",
                            locus_slices=[mk_slice(u1_b, "أبناء النيل", "PHRASE", unit_id="u1")],
                            analyses=[
                                CandidateAnalysis(
                                    frame=KinayaFrame(
                                        makni_bihi_surface=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(u1_b, "أبناء النيل", "PHRASE", unit_id="u1")],
                                        ),
                                        target=KinayaMawsufTarget(implied_mawsuf_gloss_ar="المصريون"),
                                        qarina=QarinaSpec(
                                            clue_nature="SIYAQIYYA_KHARIJIYYA",
                                            blocks_literal_meaning=False,
                                            anchor_slices=[mk_slice(u1_b, "بفضل", "WORD", unit_id="u1")],
                                            explanation_ar="محاولة غير صالحة داخل نفس الوحدة",
                                        ),
                                    )
                                )
                            ],
                        )
                    ]
                )
            ],
        )

    # 3. Valid CONTEXT_DEPENDENT KinayaFrame with external-unit SIYAQIYYA_KHARIJIYYA passes
    ann_ok = UnitAnnotationRecord(
        annotation_id="ann_kin_ctx_ok",
        passage_id="psg_kin_ctx",
        target_unit_id="u1",
        interpretations=[
            UnitInterpretation(
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1",
                        context_sufficiency="CONTEXT_DEPENDENT",
                        locus_slices=[mk_slice(u1_b, "أبناء النيل", "PHRASE", unit_id="u1")],
                        analyses=[
                            CandidateAnalysis(
                                frame=KinayaFrame(
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(u1_b, "أبناء النيل", "PHRASE", unit_id="u1")],
                                    ),
                                    target=KinayaMawsufTarget(implied_mawsuf_gloss_ar="المصريون"),
                                    qarina=QarinaSpec(
                                        clue_nature="SIYAQIYYA_KHARIJIYYA",
                                        blocks_literal_meaning=False,
                                        anchor_slices=[mk_slice(u0_b, "ضفاف النهر", "PHRASE", unit_id="u0")],
                                        explanation_ar="القرينة السياقية في الوحدة السابقة (u0) تعين المقصود",
                                    ),
                                )
                            )
                        ],
                    )
                ]
            )
        ],
    )
    validate_annotation_against_passage(ann_ok, passage)
