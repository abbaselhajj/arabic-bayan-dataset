"""Negative invariant tests for BGRG v2.1-Core schema, cross-layer validator, and CLI."""

import json
import pytest
from pydantic import ValidationError

from bayan_dataset import (
    BaseSlice,
    CandidateAnalysis,
    HardNegativeCue,
    InterLocusRelation,
    IstiaraExtension,
    IstiaraFrame,
    KinayaFrame,
    KinayaMawsufTarget,
    KinayaSifaTarget,
    MajazAqliFrame,
    MajazMursalFrame,
    PassageRecord,
    PassageUnit,
    QarinaSpec,
    RhetoricalArgument,
    RhetoricalLocus,
    TashbihFrame,
    TashbihPair,
    UnitAnnotationRecord,
    UnitInterpretation,
    validate_annotation_against_passage,
    validate_store,
)
from bayan_dataset.store_validator import cli_main
from tests.conftest import REPO_ROOT, mk_slice


def test_reject_qazwini_tarshih_or_tajrid_qarina_overlap():
    b = "أنشبت المنية أظفارها"
    with pytest.raises(ValidationError, match="Qazwini disjointness violation"):
        IstiaraFrame(
            mention_mode="MAKNIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            mustaar_lahu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "المنية", "WORD")]
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="سبع"
            ),
            lazima_takhyiliyya=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "أظفار", "SUBWORD_STEM")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[
                    mk_slice(b, "أنشبت", "WORD"),
                    mk_slice(b, "أظفار", "SUBWORD_STEM"),
                ],
            ),
            extensions=[
                IstiaraExtension(kind="TARSHIH", slices=[mk_slice(b, "أنشبت", "WORD")])
            ],
        )


def test_reject_wrong_qarina_polarity_across_all_families():
    b_ist = "رأيت أسدا يخطب"
    with pytest.raises(ValidationError, match="blocks_literal_meaning == True"):
        IstiaraFrame(
            mention_mode="TASRIHIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            lafz_mustaar=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_ist, "أسدا", "WORD")]
            ),
            mustaar_lahu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="شجاع"
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_ist, "أسدا", "WORD")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=False,
                anchor_slices=[mk_slice(b_ist, "يخطب", "WORD")],
            ),
        )

    b_mm = "أعلنت القاهرة الموقف"
    with pytest.raises(ValidationError, match="blocks_literal_meaning == True"):
        MajazMursalFrame(
            alaqa="MAHALLIYYA",
            lafz_majazi=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_mm, "القاهرة", "WORD")]
            ),
            mana_haqiqi_murad=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="الحكومة المصرية"
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=False,
                anchor_slices=[mk_slice(b_mm, "أعلنت", "WORD")],
            ),
        )

    b_aqli = "بنى الأمير المدينة"
    with pytest.raises(ValidationError, match="blocks_literal_meaning == True"):
        MajazAqliFrame(
            isnad_alaqa="SABABIYYA",
            musnad=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_aqli, "بنى", "WORD")]
            ),
            musnad_ilayhi_zahir=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_aqli, "الأمير", "WORD")]
            ),
            musnad_ilayhi_haqiqi=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="العمال"
            ),
            qarina=QarinaSpec(
                clue_nature="TARKIBIYYA_DAKHILIYYA", blocks_literal_meaning=False
            ),
        )

    b_kin = "فلان نظيف اليد"
    with pytest.raises(ValidationError, match="blocks_literal_meaning == False"):
        KinayaFrame(
            inference_tier="QARIBA",
            makni_bihi_surface=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_kin, "نظيف اليد", "PHRASE")]
            ),
            target=KinayaSifaTarget(
                implied_sifa_gloss_ar="الأمانة",
                mawsuf_bearer=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b_kin, "فلان", "WORD")]
                ),
            ),
            qarina=QarinaSpec(
                clue_nature="TARKIBIYYA_DAKHILIYYA", blocks_literal_meaning=True
            ),
        )


def test_reject_istiara_and_majaz_mursal_pillar_realization_violations():
    b = "رأيت أسدا يخطب"
    # TASRIHIYYA missing SURFACE lafz_mustaar
    with pytest.raises(ValidationError, match="TASRIHIYYA requires SURFACE lafz_mustaar"):
        IstiaraFrame(
            mention_mode="TASRIHIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            mustaar_lahu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="فارس"
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "أسدا", "WORD")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[mk_slice(b, "يخطب", "WORD")],
            ),
        )

    # MAKNIYYA with SURFACE mustaar_minhu
    with pytest.raises(ValidationError, match="ELIDED_CONCEPT"):
        IstiaraFrame(
            mention_mode="MAKNIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            mustaar_lahu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "أسدا", "WORD")]
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "أسدا", "WORD")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[mk_slice(b, "يخطب", "WORD")],
            ),
        )

    # MajazMursal with SURFACE mana_haqiqi_murad
    b_mm = "ألقى الخطيب كلمة"
    with pytest.raises(ValidationError, match="ELIDED_CONCEPT mana_haqiqi_murad"):
        MajazMursalFrame(
            alaqa="JUZIYYA",
            lafz_majazi=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_mm, "كلمة", "WORD")]
            ),
            mana_haqiqi_murad=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_mm, "كلمة", "WORD")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[mk_slice(b_mm, "ألقى", "WORD")],
            ),
        )


def test_reject_tashbih_topology_order_and_baligh_syntax_mismatches():
    b = "العلم كالنور"
    # 1. MALFUF with only 1 pair
    with pytest.raises(ValidationError, match="MALFUF requires len"):
        TashbihFrame(
            scope="MUFRAD",
            pairing_topology="MALFUF",
            shared_adat=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b, "ك", "SUBWORD_PROCLITIC", start_from=6)],
            ),
            adat_pos="HARF",
            pairings=[
                TashbihPair(
                    pair_id="p1",
                    mushabbah=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b, "العلم", "WORD")]
                    ),
                    mushabbah_bihi=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b, "النور", "SUBWORD_STEM")]
                    ),
                )
            ],
        )

    # 2. baligh_syntax set when adat is SURFACE (MURSAL_MUJMAL != BALIGH)
    with pytest.raises(ValidationError, match="baligh_syntax"):
        TashbihFrame(
            scope="MUFRAD",
            pairing_topology="SINGLE",
            shared_adat=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b, "ك", "SUBWORD_PROCLITIC", start_from=6)],
            ),
            adat_pos="HARF",
            pairings=[
                TashbihPair(
                    pair_id="p1",
                    mushabbah=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b, "العلم", "WORD")]
                    ),
                    mushabbah_bihi=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b, "النور", "SUBWORD_STEM")]
                    ),
                    baligh_syntax="MUBTADA_KHABAR",
                )
            ],
        )

    # 3. Missing baligh_syntax when simile IS MUFRAD BALIGH
    b_baligh = "العلم نور"
    with pytest.raises(ValidationError, match="must specify baligh_syntax"):
        TashbihFrame(
            scope="MUFRAD",
            pairing_topology="SINGLE",
            pairings=[
                TashbihPair(
                    pair_id="p1",
                    mushabbah=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b_baligh, "العلم", "WORD")]
                    ),
                    mushabbah_bihi=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b_baligh, "نور", "WORD")]
                    ),
                    baligh_syntax=None,
                )
            ],
        )

    # 4. MALFUF on interleaved MAFRUQ word order
    b_mafruq = "النشر مسك والوجوه دنانير"
    with pytest.raises(ValidationError, match="MALFUF requires all Mushabbah spans"):
        TashbihFrame(
            scope="MUFRAD",
            pairing_topology="MALFUF",
            pairings=[
                TashbihPair(
                    pair_id="p1",
                    mushabbah=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b_mafruq, "النشر", "WORD")]
                    ),
                    mushabbah_bihi=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b_mafruq, "مسك", "WORD")]
                    ),
                    baligh_syntax="MUBTADA_KHABAR",
                ),
                TashbihPair(
                    pair_id="p2",
                    mushabbah=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b_mafruq, "الوجوه", "SUBWORD_STEM")]
                    ),
                    mushabbah_bihi=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b_mafruq, "دنانير", "WORD")]
                    ),
                    baligh_syntax="MUBTADA_KHABAR",
                ),
            ],
        )

    # 5. DIMNI simile with explicit surface adat
    with pytest.raises(ValidationError, match="DIMNI simile cannot contain"):
        TashbihFrame(
            scope="DIMNI",
            shared_adat=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b, "ك", "SUBWORD_PROCLITIC", start_from=6)],
            ),
            adat_pos="HARF",
            pairings=[
                TashbihPair(
                    pair_id="p1",
                    mushabbah=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b, "العلم", "WORD")]
                    ),
                    mushabbah_bihi=RhetoricalArgument(
                        realization="SURFACE", extent_slices=[mk_slice(b, "النور", "SUBWORD_STEM")]
                    ),
                )
            ],
        )


def test_reject_missing_elided_gloss_bad_head_slice_and_bad_slice_bounds():
    b = "قلوب الطير رطبا"

    # Even though category is optional in v2.1-Core, concept_gloss_ar on ELIDED_CONCEPT MUST be present!
    with pytest.raises(ValidationError, match="concept_gloss_ar"):
        RhetoricalArgument(realization="ELIDED_CONCEPT")
    with pytest.raises(ValidationError, match="concept_gloss_ar"):
        RhetoricalArgument(realization="ELIDED_CONCEPT", concept_gloss_ar="   ")

    # Blank Kinaya gloss MUST fail
    with pytest.raises(ValidationError, match="implied_mawsuf_gloss_ar"):
        KinayaMawsufTarget(implied_mawsuf_gloss_ar="  ")

    # head_slice outside extent_slices MUST fail
    with pytest.raises(ValidationError, match="must lie inside extent_slices"):
        RhetoricalArgument(
            realization="SURFACE",
            head_slice=mk_slice(b, "رطبا", "WORD"),
            extent_slices=[mk_slice(b, "قلوب الطير", "PHRASE")],
        )

    # SURFACE without extent_slices MUST fail
    with pytest.raises(ValidationError, match="non-empty extent_slices"):
        RhetoricalArgument(realization="SURFACE", extent_slices=[])

    # Non-SURFACE with surface slices MUST fail
    with pytest.raises(ValidationError, match="cannot carry surface"):
        RhetoricalArgument(
            realization="ELIDED_CONCEPT",
            concept_gloss_ar="سبع",
            extent_slices=[mk_slice(b, "قلوب", "WORD")],
        )

    # COVERT_PRONOUN without governor_slice MUST fail
    with pytest.raises(ValidationError, match="governor_slice"):
        RhetoricalArgument(realization="COVERT_PRONOUN")

    # Bad BaseSlice length / bounds
    with pytest.raises(ValidationError, match="Slice length"):
        BaseSlice(unit_id="u0", start=0, end=5, text="قلوب", granularity="WORD")
    with pytest.raises(ValidationError, match="Invalid slice bounds"):
        BaseSlice(unit_id="u0", start=5, end=3, text="قل", granularity="WORD")


def test_reject_duplicate_locus_ids_dangling_relations_and_nested_cycles(gold_v21_suite):
    _, annotations = gold_v21_suite
    loc_template = annotations[2].interpretations[0].loci[0]

    # 1. Duplicate locus_id
    with pytest.raises(ValidationError, match="Duplicate locus_ids"):
        UnitInterpretation(interpretation_rank=1, loci=[loc_template, loc_template])

    # 2. Dangling InterLocusRelation
    with pytest.raises(ValidationError, match="unknown locus_id"):
        UnitInterpretation(
            interpretation_rank=1,
            loci=[loc_template],
            inter_locus_relations=[
                InterLocusRelation(
                    source_locus_id=loc_template.locus_id,
                    target_locus_id="nonexistent_loc",
                    relation="COORDINATED_PARALLEL",
                )
            ],
        )

    # 3. Cyclic nested_locus_id (loc_a -> loc_b -> loc_a)
    b = "العلم نور"
    frame_a = TashbihFrame(
        scope="MUFRAD",
        pairings=[
            TashbihPair(
                pair_id="p1",
                mushabbah=RhetoricalArgument(
                    realization="SURFACE",
                    extent_slices=[mk_slice(b, "العلم", "WORD")],
                    nested_locus_id="loc_b",
                ),
                mushabbah_bihi=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b, "نور", "WORD")]
                ),
                baligh_syntax="MUBTADA_KHABAR",
            )
        ],
    )
    frame_b = TashbihFrame(
        scope="MUFRAD",
        pairings=[
            TashbihPair(
                pair_id="p1",
                mushabbah=RhetoricalArgument(
                    realization="SURFACE",
                    extent_slices=[mk_slice(b, "العلم", "WORD")],
                    nested_locus_id="loc_a",
                ),
                mushabbah_bihi=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b, "نور", "WORD")]
                ),
                baligh_syntax="MUBTADA_KHABAR",
            )
        ],
    )
    with pytest.raises(ValidationError, match="Cyclic nested_locus_id"):
        UnitInterpretation(
            interpretation_rank=1,
            loci=[
                RhetoricalLocus(
                    locus_id="loc_a",
                    context_sufficiency="SELF_CONTAINED",
                    locus_slices=[mk_slice(b, "العلم نور", "CLAUSE")],
                    analyses=[CandidateAnalysis(rank=1, frame=frame_a)],
                ),
                RhetoricalLocus(
                    locus_id="loc_b",
                    context_sufficiency="SELF_CONTAINED",
                    locus_slices=[mk_slice(b, "العلم نور", "CLAUSE")],
                    analyses=[CandidateAnalysis(rank=1, frame=frame_b)],
                ),
            ],
        )


def test_reject_license_contamination():
    with pytest.raises(ValidationError, match="SHAREALIKE_ISOLATED"):
        PassageRecord(
            passage_id="psg_bad_lic",
            doc_work_id="wiki_01",
            split_cluster_id="c1",
            stream_pool="NATURAL_PREVALENCE_BENCHMARK",
            license_tier="COMMERCIAL_CORE",
            license_spdx="CC-BY-SA-4.0",
            source_provenance="Arabic-Wikipedia",
            text_register="MSA_EXPOSITORY",
            units=[
                PassageUnit(
                    unit_id="u0",
                    unit_index=0,
                    unit_kind="PROSE_SENTENCE",
                    text_display="العِلْمُ نَافِعٌ",
                    text_base="العلم نافع",
                )
            ],
        )

    with pytest.raises(ValidationError, match="forbidden sources"):
        PassageRecord(
            passage_id="psg_openiti",
            doc_work_id="openiti_01",
            split_cluster_id="c2",
            stream_pool="ENRICHED_TRAIN_DIAGNOSTIC",
            license_tier="COMMERCIAL_CORE",
            license_spdx="Public-Domain",
            source_provenance="OpenITI-2023-Release",
            text_register="CLASSICAL_PROSE",
            units=[
                PassageUnit(
                    unit_id="u0",
                    unit_index=0,
                    unit_kind="PROSE_SENTENCE",
                    text_display="العِلْمُ نَافِعٌ",
                    text_base="العلم نافع",
                )
            ],
        )

    # Case-insensitive forbidden sources: openiti, aramip, bayan_, nc
    for bad_prov in (
        "openiti_corpus_v2",
        "AraMIP-Benchmark-2025",
        "bayan_scraped_bench",
        "Academic-CC-BY-NC-4.0-Corpus",
    ):
        with pytest.raises(ValidationError, match="forbidden sources"):
            PassageRecord(
                passage_id=f"psg_forbid_{bad_prov[:5]}",
                doc_work_id="w1",
                split_cluster_id="c3",
                stream_pool="ENRICHED_TRAIN_DIAGNOSTIC",
                license_tier="COMMERCIAL_CORE",
                license_spdx="Public-Domain",
                source_provenance=bad_prov,
                text_register="MSA_EXPOSITORY",
                units=[
                    PassageUnit(
                        unit_id="u0",
                        unit_index=0,
                        unit_kind="PROSE_SENTENCE",
                        text_display="العِلْمُ نَافِعٌ",
                        text_base="العلم نافع",
                    )
                ],
            )


def test_reject_istiara_mode_specific_pillar_violations():
    b = "أنشبت المنية أظفارها"
    # 1. MAKNIYYA missing SURFACE lazima_takhyiliyya
    with pytest.raises(ValidationError, match="lazima_takhyiliyya.realization == 'SURFACE'"):
        IstiaraFrame(
            mention_mode="MAKNIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            mustaar_lahu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "المنية", "WORD")]
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="سبع"
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[mk_slice(b, "أظفار", "SUBWORD_STEM")],
            ),
        )

    # 2. MAKNIYYA with ELIDED_CONCEPT mustaar_lahu
    with pytest.raises(ValidationError, match="mustaar_lahu.realization in"):
        IstiaraFrame(
            mention_mode="MAKNIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            mustaar_lahu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="المنية"
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="سبع"
            ),
            lazima_takhyiliyya=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b, "أظفار", "SUBWORD_STEM")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[mk_slice(b, "أظفار", "SUBWORD_STEM")],
            ),
        )

    # 3. TASRIHIYYA with SURFACE lazima_takhyiliyya (must be NOT_APPLICABLE)
    b_tas = "رأيت أسدا يخطب"
    with pytest.raises(ValidationError, match="lazima_takhyiliyya.realization == 'NOT_APPLICABLE'"):
        IstiaraFrame(
            mention_mode="TASRIHIYYA",
            locus_morphology="ISM_JAMID_ASLIYYA",
            lafz_mustaar=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_tas, "أسدا", "WORD")]
            ),
            mustaar_lahu=RhetoricalArgument(
                realization="ELIDED_CONCEPT", concept_gloss_ar="خطيب"
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_tas, "أسدا", "WORD")]
            ),
            lazima_takhyiliyya=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_tas, "يخطب", "WORD")]
            ),
            qarina=QarinaSpec(
                clue_nature="LAFZIYYA",
                blocks_literal_meaning=True,
                anchor_slices=[mk_slice(b_tas, "يخطب", "WORD")],
            ),
        )

    # 4. TAMTHILIYYA with SURFACE mustaar_lahu (must be ELIDED_CONCEPT)
    b_tam = "أراك تقدم رجلا وتؤخر أخرى"
    with pytest.raises(ValidationError, match="mustaar_lahu.realization == 'ELIDED_CONCEPT'"):
        IstiaraFrame(
            mention_mode="TAMTHILIYYA",
            locus_morphology="TARKIB_TAMTHILIYYA",
            lafz_mustaar=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b_tam, "تقدم رجلا وتؤخر أخرى", "CLAUSE")],
            ),
            mustaar_lahu=RhetoricalArgument(
                realization="SURFACE", extent_slices=[mk_slice(b_tam, "ك", "SUBWORD_ENCLITIC", start_from=3)]
            ),
            mustaar_minhu=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b_tam, "تقدم رجلا وتؤخر أخرى", "CLAUSE")],
            ),
            qarina=QarinaSpec(
                clue_nature="TARKIBIYYA_DAKHILIYYA",
                blocks_literal_meaning=True,
            ),
        )


def test_reject_invalid_context_gate_fallback_and_urfiyya_anchor():
    u_b = "دخل الأسد الساحة"
    # 1. Explicit fallback contradicting context_sufficiency
    with pytest.raises(ValidationError, match="SELF_CONTAINED locus must use SAME_AS_PRIMARY"):
        RhetoricalLocus(
            locus_id="loc_bad_fb",
            context_sufficiency="SELF_CONTAINED",
            single_sentence_fallback="LITERAL_DEFAULT_INSUFFICIENT_QARINA",
            locus_slices=[mk_slice(u_b, "الأسد", "WORD")],
            analyses=[
                CandidateAnalysis(
                    frame=IstiaraFrame(
                        mention_mode="TASRIHIYYA",
                        locus_morphology="ISM_JAMID_ASLIYYA",
                        lafz_mustaar=RhetoricalArgument(
                            realization="SURFACE", extent_slices=[mk_slice(u_b, "الأسد", "WORD")]
                        ),
                        mustaar_lahu=RhetoricalArgument(
                            realization="ELIDED_CONCEPT", concept_gloss_ar="قائد"
                        ),
                        mustaar_minhu=RhetoricalArgument(
                            realization="SURFACE", extent_slices=[mk_slice(u_b, "الأسد", "WORD")]
                        ),
                        qarina=QarinaSpec(
                            clue_nature="LAFZIYYA",
                            blocks_literal_meaning=True,
                            anchor_slices=[mk_slice(u_b, "الساحة", "WORD")],
                        ),
                    )
                )
            ],
        )

    # 2. CONTEXT_DEPENDENT with non-external clue_nature (e.g. LAFZIYYA) MUST fail
    with pytest.raises(ValidationError, match="requires qarina.clue_nature == 'SIYAQIYYA_KHARIJIYYA'"):
        UnitAnnotationRecord(
            annotation_id="ann_ctx_wrong_clue",
            passage_id="psg_1",
            target_unit_id="u0",
            interpretations=[
                UnitInterpretation(
                    interpretation_rank=1,
                    loci=[
                        RhetoricalLocus(
                            locus_id="loc_1",
                            context_sufficiency="CONTEXT_DEPENDENT",
                            locus_slices=[mk_slice(u_b, "الأسد", "WORD", unit_id="u0")],
                            analyses=[
                                CandidateAnalysis(
                                    frame=IstiaraFrame(
                                        mention_mode="TASRIHIYYA",
                                        locus_morphology="ISM_JAMID_ASLIYYA",
                                        lafz_mustaar=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(u_b, "الأسد", "WORD", unit_id="u0")],
                                        ),
                                        mustaar_lahu=RhetoricalArgument(
                                            realization="ELIDED_CONCEPT", concept_gloss_ar="قائد"
                                        ),
                                        mustaar_minhu=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(u_b, "الأسد", "WORD", unit_id="u0")],
                                        ),
                                        qarina=QarinaSpec(
                                            clue_nature="LAFZIYYA",
                                            blocks_literal_meaning=True,
                                            anchor_slices=[mk_slice(u_b, "الساحة", "WORD", unit_id="u0")],
                                            explanation_ar="قرينة لفظية داخلية لا تصح مع الاعتماد السياقي الخارجي",
                                        ),
                                    )
                                )
                            ],
                        )
                    ],
                )
            ],
        )

    # 3. SIYAQIYYA_KHARIJIYYA pointing only to target_unit_id (no external unit)
    with pytest.raises(ValidationError, match="neighboring passage unit"):
        UnitAnnotationRecord(
            annotation_id="ann_bad_ctx",
            passage_id="psg_1",
            target_unit_id="u0",
            interpretations=[
                UnitInterpretation(
                    interpretation_rank=1,
                    loci=[
                        RhetoricalLocus(
                            locus_id="loc_1",
                            context_sufficiency="CONTEXT_DEPENDENT",
                            locus_slices=[mk_slice(u_b, "الأسد", "WORD", unit_id="u0")],
                            analyses=[
                                CandidateAnalysis(
                                    frame=IstiaraFrame(
                                        mention_mode="TASRIHIYYA",
                                        locus_morphology="ISM_JAMID_ASLIYYA",
                                        lafz_mustaar=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(u_b, "الأسد", "WORD", unit_id="u0")],
                                        ),
                                        mustaar_lahu=RhetoricalArgument(
                                            realization="ELIDED_CONCEPT", concept_gloss_ar="قائد"
                                        ),
                                        mustaar_minhu=RhetoricalArgument(
                                            realization="SURFACE",
                                            extent_slices=[mk_slice(u_b, "الأسد", "WORD", unit_id="u0")],
                                        ),
                                        qarina=QarinaSpec(
                                            clue_nature="SIYAQIYYA_KHARIJIYYA",
                                            blocks_literal_meaning=True,
                                            anchor_slices=[mk_slice(u_b, "الساحة", "WORD", unit_id="u0")],
                                            explanation_ar="خطأ: القرينة داخل نفس الوحدة!",
                                        ),
                                    )
                                )
                            ],
                        )
                    ],
                )
            ],
        )

    # 4. TRAP_HAQIQA_URFIYYA_DEAD without lexicon_entry_id
    with pytest.raises(ValidationError, match="frozen_urfiyya_lexicon"):
        HardNegativeCue(
            trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
            slices=[mk_slice("رأس المال", "رأس المال", "PHRASE")],
        )

    # 5. Unsorted or overlapping slices in HardNegativeCue MUST fail
    b_hn = "حماية رأس المال اليوم"
    with pytest.raises(ValidationError, match="Overlapping or unsorted HardNegativeCue slices"):
        HardNegativeCue(
            trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
            lexicon_entry_id="urf_lex_0004_ras_almal",
            slices=[
                mk_slice(b_hn, "المال", "WORD"),
                mk_slice(b_hn, "رأس", "WORD"),
            ],
        )
    with pytest.raises(ValidationError, match="Overlapping or unsorted HardNegativeCue slices"):
        HardNegativeCue(
            trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
            lexicon_entry_id="urf_lex_0004_ras_almal",
            slices=[
                mk_slice(b_hn, "رأس المال", "PHRASE"),
                mk_slice(b_hn, "المال", "WORD"),
            ],
        )


def test_reject_cross_layer_mismatch_hard_negative_locus_overlap_and_cli_errors(
    tmp_path, gold_v21_suite, capsys
):
    passages, annotations = gold_v21_suite

    # 1. Direct cross-layer slice text mismatch
    bad_ann = annotations[0].model_copy(deep=True)
    bad_ann.interpretations[0].loci[0].locus_slices[0] = BaseSlice(
        unit_id="u0", start=0, end=5, text="ابتسم", granularity="WORD"
    )
    with pytest.raises(ValueError, match="Slice text mismatch"):
        validate_annotation_against_passage(bad_ann, passages[0])

    # 2. HardNegativeCue overlapping active RhetoricalLocus in interpretations[0]
    #    (without novelty_tier == 'REVIVED_BY_TARSHIH') MUST fail
    overlap_ann = annotations[0].model_copy(deep=True)
    b0 = passages[0].units[0].text_base
    overlap_ann.hard_negative_cues = [
        HardNegativeCue(
            trap_type="TRAP_LITERAL_IDAFAT_GENITIVE",
            slices=[mk_slice(b0, "المنية", "WORD", unit_id="u0")],
            reason_ar="تداخل خاطئ مع موضع استعارة نشط غير محيى بالترشيح",
        )
    ]
    with pytest.raises(ValueError, match="overlaps active RhetoricalLocus"):
        validate_annotation_against_passage(overlap_ann, passages[0])

    # 3. Store validator & CLI bilingual diagnostics on broken JSONL store
    p_file = tmp_path / "passages.jsonl"
    a_file = tmp_path / "annotations.jsonl"

    p_file.write_text(
        json.dumps(passages[3].model_dump(exclude_none=True), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    bad_lex_ann = annotations[3].model_copy(deep=True)
    bad_lex_ann.hard_negative_cues[0].lexicon_entry_id = "urf_lex_9999_missing"

    orphan_ann = annotations[0].model_copy(deep=True)
    orphan_ann.annotation_id = "ann_orphan"
    orphan_ann.passage_id = "psg_does_not_exist"

    a_file.write_text(
        json.dumps(bad_lex_ann.model_dump(exclude_none=True), ensure_ascii=False)
        + "\n"
        + json.dumps(orphan_ann.model_dump(exclude_none=True), ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )

    lex_path = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"
    report = validate_store(p_file, a_file, lexicon_path=lex_path)
    assert not report.is_valid
    assert len(report.issues) == 2
    formatted = report.format_summary()
    assert "EN:" in formatted and "AR:" in formatted
    assert "urf_lex_9999_missing" in formatted
    assert "psg_does_not_exist" in formatted

    exit_code = cli_main([str(tmp_path), "--lexicon", str(lex_path)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "FAIL" in captured.out

    # Empty store fails when --require-non-empty is passed
    empty_dir = tmp_path / "empty_store"
    empty_dir.mkdir()
    (empty_dir / "passages.jsonl").write_text("", encoding="utf-8")
    (empty_dir / "annotations.jsonl").write_text("", encoding="utf-8")
    assert cli_main([str(empty_dir), "--require-non-empty"]) == 1
