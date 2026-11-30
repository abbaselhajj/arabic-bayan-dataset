"""Shared test helpers and gold BGRG v2.1 suite builder."""

from pathlib import Path
from typing import List, Tuple
import pytest

from bayan_dataset import (
    BaseSlice,
    CandidateAnalysis,
    HardNegativeCue,
    HemistichSpans,
    InterLocusRelation,
    IstiaraExtension,
    IstiaraFrame,
    KinayaFrame,
    KinayaNisbaTarget,
    KinayaSifaTarget,
    MajazMursalFrame,
    PassageRecord,
    PassageUnit,
    QarinaSpec,
    RhetoricalArgument,
    RhetoricalLocus,
    SliceGranularity,
    TashbihFrame,
    TashbihPair,
    UnitAnnotationRecord,
    UnitInterpretation,
    project_to_base,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def mk_slice(
    unit_base: str,
    sub: str,
    granularity: SliceGranularity,
    unit_id: str = "u0",
    start_from: int = 0,
) -> BaseSlice:
    idx = unit_base.index(sub, start_from)
    return BaseSlice(
        unit_id=unit_id,
        start=idx,
        end=idx + len(sub),
        text=sub,
        granularity=granularity,
    )


def build_gold_v21_suite() -> Tuple[List[PassageRecord], List[UnitAnnotationRecord]]:
    """Construct the canonical BGRG v2.1 torture-test & multi-unit reference suite."""
    passages: List[PassageRecord] = []
    annotations: List[UnitAnnotationRecord] = []

    # 1. Torture Test 1: أنشبت المنية أظفارها (Qazwinian disjointness + 2 candidate analyses)
    d1 = "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا"
    b1, _ = project_to_base(d1)
    p1 = PassageRecord(
        passage_id="psg_torture_01",
        doc_work_id="diwan_hudhaliyyin_abu_dhuayb",
        author_id="auth_abu_dhuayb_hudhali",
        split_cluster_id="cluster_hudhali_maniyya_azfar",
        stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Wikisource-PD-Classical-Edition-Pre1920",
        text_register="CLASSICAL_POETRY",
        units=[
            PassageUnit(
                unit_id="u0",
                unit_index=0,
                unit_kind="POETIC_BAYT",
                text_display=d1,
                text_base=b1,
            )
        ],
    )
    a1 = UnitAnnotationRecord(
        annotation_id="ann_torture_01",
        passage_id="psg_torture_01",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[
                            mk_slice(b1, "أنشبت", "WORD"),
                            mk_slice(b1, "المنية", "WORD"),
                            mk_slice(b1, "أظفار", "SUBWORD_STEM"),
                            mk_slice(b1, "ها", "SUBWORD_ENCLITIC", start_from=18),
                        ],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=IstiaraFrame(
                                    mention_mode="MAKNIYYA",
                                    locus_morphology="ISM_JAMID_ASLIYYA",
                                    lafz_mustaar=RhetoricalArgument(realization="NOT_APPLICABLE"),
                                    mustaar_lahu=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(b1, "المنية", "WORD"),
                                        extent_slices=[mk_slice(b1, "المنية", "WORD")],
                                        coref_clitic_slices=[
                                            mk_slice(b1, "ها", "SUBWORD_ENCLITIC", start_from=18)
                                        ],
                                        category="MANA_DHUHNI_MUJARRAD",
                                    ),
                                    mustaar_minhu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="HAYAWAN",
                                        concept_gloss_ar="سبع مفترس ذو مخالب",
                                    ),
                                    lazima_takhyiliyya=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(b1, "أظفار", "SUBWORD_STEM"),
                                        extent_slices=[mk_slice(b1, "أظفار", "SUBWORD_STEM")],
                                        category="UDW_JASADI",
                                    ),
                                    jami=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="MANA_DHUHNI_MUJARRAD",
                                        concept_gloss_ar="الاغتيال القسري الذي لا يفلت منه الحي",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="LAFZIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[mk_slice(b1, "أظفار", "SUBWORD_STEM")],
                                        explanation_ar="إضافة الأظفار إلى ضمير المنية (ها) هي القرينة التخييلية المانعة، والإنشاب زائد عليها للترشيح",
                                    ),
                                    extensions=[
                                        IstiaraExtension(
                                            kind="TARSHIH",
                                            slices=[mk_slice(b1, "أنشبت", "WORD")],
                                            gloss_ar="غرز المخالب ملائم للمستعار منه (السبع) منفصل تماماً عن لفظ القرينة (أظفار)",
                                        )
                                    ],
                                ),
                            ),
                            CandidateAnalysis(
                                rank=2,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=IstiaraFrame(
                                    mention_mode="MAKNIYYA",
                                    locus_morphology="ISM_JAMID_ASLIYYA",
                                    lafz_mustaar=RhetoricalArgument(realization="NOT_APPLICABLE"),
                                    mustaar_lahu=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(b1, "المنية", "WORD"),
                                        extent_slices=[mk_slice(b1, "المنية", "WORD")],
                                        coref_clitic_slices=[
                                            mk_slice(b1, "ها", "SUBWORD_ENCLITIC", start_from=18)
                                        ],
                                        category="MANA_DHUHNI_MUJARRAD",
                                    ),
                                    mustaar_minhu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="HAYAWAN",
                                        concept_gloss_ar="سبع مفترس ذو مخالب",
                                    ),
                                    lazima_takhyiliyya=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(b1, "أظفار", "SUBWORD_STEM"),
                                        extent_slices=[
                                            mk_slice(b1, "أنشبت", "WORD"),
                                            mk_slice(b1, "أظفار", "SUBWORD_STEM"),
                                        ],
                                        category="UDW_JASADI",
                                    ),
                                    jami=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="MANA_DHUHNI_MUJARRAD",
                                        concept_gloss_ar="الاغتيال القسري الذي لا يفلت منه الحي",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="LAFZIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[
                                            mk_slice(b1, "أنشبت", "WORD"),
                                            mk_slice(b1, "أظفار", "SUBWORD_STEM"),
                                        ],
                                        explanation_ar="توجيه ثانٍ يجعل المركب المتقطع (أنشبت ... أظفار) بجملته قرينة واحدة فتكون الاستعارة مطلقة بلا ترشيح",
                                    ),
                                    extensions=[],
                                ),
                            ),
                        ],
                    )
                ],
            )
        ],
    )
    passages.append(p1)
    annotations.append(a1)

    # 2. Torture Test 2: تشبيه ملفوف (Imru' al-Qays) with Poetic Hemistich Spans
    d2 = "كَأَنَّ قُلُوبَ الطَّيْرِ رَطْبًا وَيَابِسًا لَدَى وَكْرِهَا العُنَّابُ وَالحَشَفُ البَالِي"
    b2, _ = project_to_base(d2)
    p2 = PassageRecord(
        passage_id="psg_torture_02",
        doc_work_id="diwan_imru_alqays_lammiyya",
        author_id="auth_imru_alqays",
        split_cluster_id="cluster_imru_alqays_qulub_altayr",
        stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Wikisource-PD-Diwan-Imru-al-Qays",
        text_register="CLASSICAL_POETRY",
        units=[
            PassageUnit(
                unit_id="u0",
                unit_index=0,
                unit_kind="POETIC_BAYT",
                text_display=d2,
                text_base=b2,
                hemistich_spans=HemistichSpans(sadr=(0, 26), ajuz=(27, 57)),
            )
        ],
    )
    a2 = UnitAnnotationRecord(
        annotation_id="ann_torture_02",
        passage_id="psg_torture_02",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[
                            mk_slice(b2, "كأن قلوب الطير رطبا", "PHRASE"),
                            mk_slice(b2, "يابسا", "SUBWORD_STEM"),
                            mk_slice(b2, "العناب", "WORD"),
                            mk_slice(b2, "الحشف البالي", "PHRASE"),
                        ],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CREATIVE_NOVEL",
                                frame=TashbihFrame(
                                    scope="MUFRAD",
                                    pairing_topology="MALFUF",
                                    shared_adat=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(b2, "كأن", "WORD"),
                                        extent_slices=[mk_slice(b2, "كأن", "WORD")],
                                    ),
                                    adat_pos="HARF",
                                    shared_wajh=RhetoricalArgument(realization="NOT_APPLICABLE"),
                                    pairings=[
                                        TashbihPair(
                                            pair_id="pair_1_fresh",
                                            mushabbah=RhetoricalArgument(
                                                realization="SURFACE",
                                                head_slice=mk_slice(b2, "قلوب", "WORD"),
                                                extent_slices=[mk_slice(b2, "قلوب الطير رطبا", "PHRASE")],
                                                category="UDW_JASADI",
                                            ),
                                            mushabbah_bihi=RhetoricalArgument(
                                                realization="SURFACE",
                                                head_slice=mk_slice(b2, "العناب", "WORD"),
                                                extent_slices=[mk_slice(b2, "العناب", "WORD")],
                                                category="NABAT",
                                            ),
                                            pair_wajh=RhetoricalArgument(
                                                realization="ELIDED_CONCEPT",
                                                category="SIFA_HISSIYYA",
                                                concept_gloss_ar="الحمرة القانية والطراوة واستدارة المقدار",
                                            ),
                                        ),
                                        TashbihPair(
                                            pair_id="pair_2_dried",
                                            mushabbah=RhetoricalArgument(
                                                realization="SURFACE",
                                                head_slice=mk_slice(b2, "قلوب", "WORD"),
                                                extent_slices=[
                                                    mk_slice(b2, "قلوب الطير", "PHRASE"),
                                                    mk_slice(b2, "يابسا", "SUBWORD_STEM"),
                                                ],
                                                category="UDW_JASADI",
                                            ),
                                            mushabbah_bihi=RhetoricalArgument(
                                                realization="SURFACE",
                                                head_slice=mk_slice(b2, "الحشف", "SUBWORD_STEM"),
                                                extent_slices=[mk_slice(b2, "الحشف البالي", "PHRASE")],
                                                category="NABAT",
                                            ),
                                            pair_wajh=RhetoricalArgument(
                                                realization="ELIDED_CONCEPT",
                                                category="SIFA_HISSIYYA",
                                                concept_gloss_ar="السواد والانكماش واليبوسة",
                                            ),
                                        ),
                                    ],
                                ),
                            )
                        ],
                    )
                ],
            )
        ],
    )
    passages.append(p2)
    annotations.append(a2)

    # 3. Torture Test 3: كناية عن نسبة + COORDINATED_PARALLEL
    d3 = "المَجْدُ بَيْنَ ثَوْبَيْهِ وَالكَرَمُ مِلْءُ بُرْدَيْهِ"
    b3, _ = project_to_base(d3)
    p3 = PassageRecord(
        passage_id="psg_torture_03",
        doc_work_id="classical_bayan_compendium_pd",
        split_cluster_id="cluster_classical_praise_nisba_011",
        stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Wikisource-PD-Talkhis-Al-Miftah",
        text_register="CLASSICAL_PROSE",
        units=[
            PassageUnit(
                unit_id="u0",
                unit_index=0,
                unit_kind="PROSE_SENTENCE",
                text_display=d3,
                text_base=b3,
            )
        ],
    )
    a3 = UnitAnnotationRecord(
        annotation_id="ann_torture_03",
        passage_id="psg_torture_03",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1_majd",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[mk_slice(b3, "المجد بين ثوبيه", "CLAUSE")],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=KinayaFrame(
                                    inference_tier="QARIBA",
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(b3, "المجد بين ثوبيه", "CLAUSE")],
                                    ),
                                    target=KinayaNisbaTarget(
                                        explicit_sifa=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(b3, "المجد", "WORD"),
                                            extent_slices=[mk_slice(b3, "المجد", "WORD")],
                                            category="SIFA_KHULUQIYYA_IJTIMAIYYA",
                                        ),
                                        explicit_locus_container=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(b3, "ثوبي", "SUBWORD_STEM"),
                                            extent_slices=[mk_slice(b3, "بين ثوبي", "PHRASE")],
                                            category="MASNU_MADDI",
                                        ),
                                        mawsuf_anchor=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(b3, "ه", "SUBWORD_ENCLITIC", start_from=14),
                                            extent_slices=[mk_slice(b3, "ه", "SUBWORD_ENCLITIC", start_from=14)],
                                            category="INSAN",
                                        ),
                                        polarity="AFFIRM_ATTRIBUTION",
                                        proposition_gloss_ar="ثبوت المجد للممدوح واختصاصه به",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="TARKIBIYYA_DAKHILIYYA",
                                        blocks_literal_meaning=False,
                                        anchor_slices=[mk_slice(b3, "بين ثوبي", "PHRASE")],
                                    ),
                                ),
                            )
                        ],
                    ),
                    RhetoricalLocus(
                        locus_id="loc_2_karam",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[mk_slice(b3, "الكرم ملء برديه", "CLAUSE")],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=KinayaFrame(
                                    inference_tier="QARIBA",
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(b3, "الكرم ملء برديه", "CLAUSE")],
                                    ),
                                    target=KinayaNisbaTarget(
                                        explicit_sifa=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(b3, "الكرم", "SUBWORD_STEM"),
                                            extent_slices=[mk_slice(b3, "الكرم", "SUBWORD_STEM")],
                                            category="SIFA_KHULUQIYYA_IJTIMAIYYA",
                                        ),
                                        explicit_locus_container=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(b3, "بردي", "SUBWORD_STEM"),
                                            extent_slices=[mk_slice(b3, "ملء بردي", "PHRASE")],
                                            category="MASNU_MADDI",
                                        ),
                                        mawsuf_anchor=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(b3, "ه", "SUBWORD_ENCLITIC", start_from=31),
                                            extent_slices=[mk_slice(b3, "ه", "SUBWORD_ENCLITIC", start_from=31)],
                                            category="INSAN",
                                        ),
                                        polarity="AFFIRM_ATTRIBUTION",
                                        proposition_gloss_ar="ثبوت الكرم للممدوح واختصاصه به",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="TARKIBIYYA_DAKHILIYYA",
                                        blocks_literal_meaning=False,
                                        anchor_slices=[mk_slice(b3, "ملء بردي", "PHRASE")],
                                    ),
                                ),
                            )
                        ],
                    ),
                ],
                inter_locus_relations=[
                    InterLocusRelation(
                        source_locus_id="loc_2_karam",
                        target_locus_id="loc_1_majd",
                        relation="COORDINATED_PARALLEL",
                    )
                ],
            )
        ],
    )
    passages.append(p3)
    annotations.append(a3)

    # 4. Torture Test 4: Multi-Cue Hard-Negative Trap (MSA Journalistic)
    d4 = "تَتَصَدَّرُ قَضَايَا كَحِمَايَةِ رَأْسِ المَالِ جَدْوَلَ الأَعْمَالِ وَكَأَنَّ الأَزْمَةَ وَشِيكَةٌ"
    b4, _ = project_to_base(d4)
    p4 = PassageRecord(
        passage_id="psg_torture_04",
        doc_work_id="doaj_ccby4_econ_review_2025_08",
        split_cluster_id="cluster_msa_econ_news_881",
        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC-BY-4.0",
        source_provenance="DOAJ-Arabic-Economic-Review-CC-BY-4.0",
        text_register="MSA_JOURNALISTIC",
        units=[
            PassageUnit(
                unit_id="u0",
                unit_index=0,
                unit_kind="PROSE_SENTENCE",
                text_display=d4,
                text_base=b4,
            )
        ],
    )
    a4 = UnitAnnotationRecord(
        annotation_id="ann_torture_04",
        passage_id="psg_torture_04",
        target_unit_id="u0",
        interpretations=[UnitInterpretation(interpretation_rank=1, loci=[])],
        hard_negative_cues=[
            HardNegativeCue(
                trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
                slices=[mk_slice(b4, "تتصدر", "WORD")],
                lexicon_entry_id="urf_lex_0192_tasaddara",
            ),
            HardNegativeCue(
                trap_type="TRAP_TAXONOMIC_KAF",
                slices=[mk_slice(b4, "ك", "SUBWORD_PROCLITIC", start_from=12)],
                reason_ar="كاف التمثيل لإيراد فرد حقيقي من الجنس",
            ),
            HardNegativeCue(
                trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
                slices=[mk_slice(b4, "رأس المال", "PHRASE")],
                lexicon_entry_id="urf_lex_0004_ras_almal",
            ),
            HardNegativeCue(
                trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
                slices=[mk_slice(b4, "جدول الأعمال", "PHRASE")],
                lexicon_entry_id="urf_lex_0031_jadwal_amal",
            ),
            HardNegativeCue(
                trap_type="TRAP_EPISTEMIC_KAANNA",
                slices=[mk_slice(b4, "كأن", "SUBWORD_STEM", start_from=42)],
                reason_ar="كأن للظن والتوقع الحقيقي لا للتشبيه البياني",
            ),
        ],
    )
    passages.append(p4)
    annotations.append(a4)

    # 5. Multi-unit Passage 5: Nested locus + interpretations[] + SIYAQIYYA_KHARIJIYYA
    u0_d = "تَوَافَدَتِ الوُفُودُ الدَّوْلِيَّةُ إِلَى مَقَرِّ القِمَّةِ صَبَاحًا."
    u0_b, _ = project_to_base(u0_d)
    u1_d = "وَابْتَسَمَتِ القَاهِرَةُ لِضُيُوفِهَا"
    u1_b, _ = project_to_base(u1_d)
    u2_d = "دَخَلَ الأَسَدُ السَّاحَةَ عِنْدَ الظَّهِيرَةِ"
    u2_b, _ = project_to_base(u2_d)
    u3_d = "بَعْدَ أَنِ اصْطَفَّ الجُنْدُ لِتَحِيَّةِ القَائِدِ الفَاتِحِ."
    u3_b, _ = project_to_base(u3_d)

    p5 = PassageRecord(
        passage_id="psg_multi_unit_05",
        doc_work_id="commissioned_msa_cc0_batch_01",
        split_cluster_id="cluster_commissioned_019",
        stream_pool="ENRICHED_TRAIN_DIAGNOSTIC",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC0-1.0",
        source_provenance="Commissioned-InHouse-Fusha-CC0-1.0",
        text_register="MSA_JOURNALISTIC",
        units=[
            PassageUnit(unit_id="u0", unit_index=0, unit_kind="PROSE_SENTENCE", text_display=u0_d, text_base=u0_b),
            PassageUnit(unit_id="u1", unit_index=1, unit_kind="PROSE_SENTENCE", text_display=u1_d, text_base=u1_b),
            PassageUnit(unit_id="u2", unit_index=2, unit_kind="PROSE_SENTENCE", text_display=u2_d, text_base=u2_b),
            PassageUnit(unit_id="u3", unit_index=3, unit_kind="PROSE_SENTENCE", text_display=u3_d, text_base=u3_b),
        ],
    )
    a5_u1 = UnitAnnotationRecord(
        annotation_id="ann_multi_05_u1",
        passage_id="psg_multi_unit_05",
        target_unit_id="u1",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                interpretation_note_ar="تحليل تركيبي يجمع المجاز المرسل المحلي في (القاهرة) مضمَّناً كفاعل مستعار له داخل الاستعارة المكنية (ابتسمت)",
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_majaz_qahira",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1")],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=MajazMursalFrame(
                                    alaqa="MAHALLIYYA",
                                    lafz_majazi=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1"),
                                        extent_slices=[mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1")],
                                        category="MAKAN",
                                    ),
                                    mana_haqiqi_murad=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="MUASSASA_JAMA_A",
                                        concept_gloss_ar="أهل القاهرة وقيادتها المستضيفة",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="LAFZIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[mk_slice(u1_b, "ابتسمت", "SUBWORD_STEM", unit_id="u1")],
                                    ),
                                ),
                            )
                        ],
                    ),
                    RhetoricalLocus(
                        locus_id="loc_istiara_ibtasamat",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[mk_slice(u1_b, "ابتسمت القاهرة", "CLAUSE", unit_id="u1")],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=IstiaraFrame(
                                    mention_mode="MAKNIYYA",
                                    locus_morphology="ISM_JAMID_ASLIYYA",
                                    lafz_mustaar=RhetoricalArgument(realization="NOT_APPLICABLE"),
                                    mustaar_lahu=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1"),
                                        extent_slices=[mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1")],
                                        nested_locus_id="loc_majaz_qahira",
                                        category="MUASSASA_JAMA_A",
                                    ),
                                    mustaar_minhu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="INSAN",
                                        concept_gloss_ar="مضيف كريم طلق المحيا",
                                    ),
                                    lazima_takhyiliyya=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(u1_b, "ابتسمت", "SUBWORD_STEM", unit_id="u1"),
                                        extent_slices=[mk_slice(u1_b, "ابتسمت", "SUBWORD_STEM", unit_id="u1")],
                                        category="HADATH_HISSI",
                                    ),
                                    jami=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="SIFA_KHULUQIYYA_IJTIMAIYYA",
                                        concept_gloss_ar="البشر والترحاب",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="LAFZIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[mk_slice(u1_b, "ابتسمت", "SUBWORD_STEM", unit_id="u1")],
                                    ),
                                    extensions=[],
                                ),
                            )
                        ],
                    ),
                ],
            ),
            UnitInterpretation(
                interpretation_rank=2,
                interpretation_note_ar="توجيه كلي يجعل الجملة بأسرها موضعاً كنائياً واحداً عن حفاوة الاستقبال بعد جريان المجاز",
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_whole_kinaya",
                        context_sufficiency="SELF_CONTAINED",
                        single_sentence_fallback="SAME_AS_PRIMARY",
                        locus_slices=[mk_slice(u1_b, "ابتسمت القاهرة لضيوفها", "CLAUSE", unit_id="u1")],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="PRAGMATIC_MAJAZ_KINAYA_DUALITY",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=KinayaFrame(
                                    inference_tier="QARIBA",
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[
                                            mk_slice(u1_b, "ابتسمت القاهرة لضيوفها", "CLAUSE", unit_id="u1")
                                        ],
                                    ),
                                    target=KinayaSifaTarget(
                                        implied_sifa_category="SIFA_KHULUQIYYA_IJTIMAIYYA",
                                        implied_sifa_gloss_ar="الحفاوة والترحيب الرسمي والشعبي",
                                        mawsuf_bearer=RhetoricalArgument(
                                            realization="SURFACE",
                                            head_slice=mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1"),
                                            extent_slices=[mk_slice(u1_b, "القاهرة", "WORD", unit_id="u1")],
                                            category="MUASSASA_JAMA_A",
                                        ),
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="TARKIBIYYA_DAKHILIYYA",
                                        blocks_literal_meaning=False,
                                        anchor_slices=[mk_slice(u1_b, "لضيوفها", "WORD", unit_id="u1")],
                                    ),
                                ),
                            )
                        ],
                    )
                ],
            ),
        ],
    )
    a5_u2 = UnitAnnotationRecord(
        annotation_id="ann_multi_05_u2",
        passage_id="psg_multi_unit_05",
        target_unit_id="u2",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_asad",
                        context_sufficiency="CONTEXT_DEPENDENT",
                        single_sentence_fallback="LITERAL_DEFAULT_INSUFFICIENT_QARINA",
                        locus_slices=[mk_slice(u2_b, "الأسد", "WORD", unit_id="u2")],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                school_basis="JUMHUR_QAZWINI_CANON",
                                novelty_tier="CONVENTIONAL_ACTIVE",
                                frame=IstiaraFrame(
                                    mention_mode="TASRIHIYYA",
                                    locus_morphology="ISM_JAMID_ASLIYYA",
                                    lafz_mustaar=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(u2_b, "الأسد", "WORD", unit_id="u2"),
                                        extent_slices=[mk_slice(u2_b, "الأسد", "WORD", unit_id="u2")],
                                        category="HAYAWAN",
                                    ),
                                    mustaar_lahu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="INSAN",
                                        concept_gloss_ar="القائد الفاتح",
                                    ),
                                    mustaar_minhu=RhetoricalArgument(
                                        realization="SURFACE",
                                        head_slice=mk_slice(u2_b, "الأسد", "WORD", unit_id="u2"),
                                        extent_slices=[mk_slice(u2_b, "الأسد", "WORD", unit_id="u2")],
                                        category="HAYAWAN",
                                    ),
                                    lazima_takhyiliyya=RhetoricalArgument(realization="NOT_APPLICABLE"),
                                    jami=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="SIFA_KHULUQIYYA_IJTIMAIYYA",
                                        concept_gloss_ar="الشجاعة والمهابة",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="SIYAQIYYA_KHARIJIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[
                                            mk_slice(u3_b, "لتحية القائد الفاتح", "PHRASE", unit_id="u3")
                                        ],
                                        explanation_ar="القرينة المانعة واقعة في الوحدة اللاحقة (u3) من الفقرة دون تكرار النص",
                                    ),
                                    extensions=[],
                                ),
                            )
                        ],
                    )
                ],
            )
        ],
    )
    passages.append(p5)
    annotations.extend([a5_u1, a5_u2])

    return passages, annotations


@pytest.fixture
def gold_v21_suite():
    return build_gold_v21_suite()
