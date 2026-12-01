"""Positive schema, BGRG v2.1-Core authoring profile, store validator, and JSON Schema tests."""

import json

from bayan_dataset import (
    CandidateAnalysis,
    HardNegativeCue,
    IstiaraFrame,
    KinayaFrame,
    KinayaMawsufTarget,
    KinayaNisbaTarget,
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
    generate_json_schemas,
    load_urfiyya_lexicon,
    project_to_base,
    validate_annotation_against_passage,
    validate_store,
)
from bayan_dataset.store_validator import cli_main
from tests.conftest import REPO_ROOT, mk_slice


def test_all_v21_gold_records_validate_and_compute_properties(gold_v21_suite):
    passages, annotations = gold_v21_suite
    passage_map = {p.passage_id: p for p in passages}

    for ann in annotations:
        validate_annotation_against_passage(ann, passage_map[ann.passage_id])

    t1_analyses = annotations[0].interpretations[0].loci[0].analyses
    assert t1_analyses[0].frame.computed_extension_class == "MURASHSHAHA"
    assert t1_analyses[1].frame.computed_extension_class == "MUTLAQA"

    t2_frame = annotations[1].interpretations[0].loci[0].analyses[0].frame
    assert t2_frame.computed_completeness == "MURSAL_MUJMAL"


def test_samples_store_pilot50_starter_and_urfiyya_lexicon():
    lex_path = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"
    lexicon = load_urfiyya_lexicon(lex_path)
    assert lexicon.lexicon_version == "0.3.1"
    assert len(lexicon.entries) == 63
    entry_map = {e.entry_id: e for e in lexicon.entries}
    assert {
        "urf_lex_0004_ras_almal",
        "urf_lex_0031_jadwal_amal",
        "urf_lex_0032_maida_mustadira",
        "urf_lex_0045_tawilat_mufawadat",
        "urf_lex_0046_masdar",
        "urf_lex_0060_muashshir",
        "urf_lex_0061_akasa",
        "urf_lex_0062_taslit_aldaw",
        "urf_lex_0192_tasaddara",
    }.issubset(entry_map.keys())
    assert "موجة" not in entry_map["urf_lex_0039_mawja"].surface_forms_base
    assert "موجة حر" in entry_map["urf_lex_0039_mawja"].surface_forms_base
    assert "طاولة المفاوضات" not in entry_map["urf_lex_0032_maida_mustadira"].surface_forms_base
    assert "طاولة المفاوضات" in entry_map["urf_lex_0045_tawilat_mufawadat"].surface_forms_base
    assert entry_map["urf_lex_0027_suyula"].example_base == "وفر البنك المركزي سيولة إضافية في المصارف"
    assert "يعكس" in entry_map["urf_lex_0061_akasa"].surface_forms_base
    assert "تسليط الضوء" in entry_map["urf_lex_0062_taslit_aldaw"].surface_forms_base

    samples_report = validate_store(
        passages_path=REPO_ROOT / "data" / "samples" / "passages.jsonl",
        annotations_path=REPO_ROOT / "data" / "samples" / "annotations.jsonl",
        lexicon_path=lex_path,
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert samples_report.is_valid, samples_report.format_summary()
    assert samples_report.passage_count == 5
    assert samples_report.annotation_count == 6
    assert samples_report.figurative_unit_count == 5
    assert samples_report.literal_unit_count == 1

    pilot_report = validate_store(
        passages_path=REPO_ROOT / "data" / "pilot_50" / "passages.jsonl",
        annotations_path=REPO_ROOT / "data" / "pilot_50" / "annotations.jsonl",
        lexicon_path=lex_path,
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert pilot_report.is_valid, pilot_report.format_summary()
    assert pilot_report.passage_count == 50
    assert pilot_report.annotation_count == 50

    wild01_report = validate_store(
        passages_path=REPO_ROOT / "data" / "wild_batch_01" / "passages.jsonl",
        annotations_path=REPO_ROOT / "data" / "wild_batch_01" / "annotations.jsonl",
        lexicon_path=lex_path,
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert wild01_report.is_valid, wild01_report.format_summary()
    assert wild01_report.passage_count == 10
    assert wild01_report.annotation_count == 11

    wild02_report = validate_store(
        passages_path=REPO_ROOT / "data" / "wild_batch_02" / "passages.jsonl",
        annotations_path=REPO_ROOT / "data" / "wild_batch_02" / "annotations.jsonl",
        lexicon_path=lex_path,
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert wild02_report.is_valid, wild02_report.format_summary()
    assert wild02_report.passage_count == 10
    assert wild02_report.annotation_count == 11


def test_core_profile_tashbih_without_optional_heavy_fields():
    """BGRG v2.1-Core: omit head_slice, category (even on ELIDED_CONCEPT), shared_adat/wajh, and fallback."""
    disp = "العِلْمُ نُورٌ يَهْدِي العُقُولَ"
    base, _ = project_to_base(disp)
    passage = PassageRecord(
        passage_id="psg_core_tashbih",
        doc_work_id="pilot_doc_01",
        split_cluster_id="cluster_pilot_01",
        stream_pool="ENRICHED_TRAIN_DIAGNOSTIC",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC0-1.0",
        source_provenance="InHouse-Pilot-CC0",
        text_register="MSA_EXPOSITORY",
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
    ann = UnitAnnotationRecord(
        annotation_id="ann_core_tashbih",
        passage_id="psg_core_tashbih",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_1",
                        context_sufficiency="SELF_CONTAINED",
                        locus_slices=[mk_slice(base, "العلم نور", "CLAUSE")],
                        analyses=[
                            CandidateAnalysis(
                                frame=TashbihFrame(
                                    scope="MUFRAD",
                                    pairings=[
                                        TashbihPair(
                                            pair_id="p1",
                                            mushabbah=RhetoricalArgument(
                                                realization="SURFACE",
                                                extent_slices=[mk_slice(base, "العلم", "WORD")],
                                            ),
                                            mushabbah_bihi=RhetoricalArgument(
                                                realization="SURFACE",
                                                extent_slices=[mk_slice(base, "نور", "WORD")],
                                            ),
                                            pair_wajh=RhetoricalArgument(
                                                realization="ELIDED_CONCEPT",
                                                concept_gloss_ar="الهداية وكشف الجهالة",
                                            ),
                                            baligh_syntax="MUBTADA_KHABAR",
                                        )
                                    ],
                                )
                            )
                        ],
                    )
                ]
            )
        ],
    )
    validate_annotation_against_passage(ann, passage)
    locus = ann.interpretations[0].loci[0]
    assert locus.single_sentence_fallback == "SAME_AS_PRIMARY"
    assert locus.analyses[0].frame.computed_completeness == "BALIGH"
    assert locus.analyses[0].frame.pairings[0].pair_wajh.category is None
    assert locus.analyses[0].frame.pairings[0].mushabbah.head_slice is None


def test_core_profile_mafruq_simile():
    b = "النشر مسك والوجوه دنانير"
    frame = TashbihFrame(
        scope="MUFRAD",
        pairing_topology="MAFRUQ",
        pairings=[
            TashbihPair(
                pair_id="p1",
                mushabbah=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b, "النشر", "WORD")]
                ),
                mushabbah_bihi=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b, "مسك", "WORD")]
                ),
                baligh_syntax="MUBTADA_KHABAR",
            ),
            TashbihPair(
                pair_id="p2",
                mushabbah=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b, "الوجوه", "SUBWORD_STEM")]
                ),
                mushabbah_bihi=RhetoricalArgument(
                    realization="SURFACE", extent_slices=[mk_slice(b, "دنانير", "WORD")]
                ),
                baligh_syntax="MUBTADA_KHABAR",
            ),
        ],
    )
    assert frame.computed_completeness == "BALIGH"


def test_core_profile_istiara_tasrihiyya_and_makniyya():
    """BGRG v2.1-Core: Isti'ara omitting category, head_slice, and NOT_APPLICABLE pillars."""
    b_tas = "رأيت أسدا يخطب على المنبر"
    tas = IstiaraFrame(
        mention_mode="TASRIHIYYA",
        locus_morphology="ISM_JAMID_ASLIYYA",
        lafz_mustaar=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_tas, "أسدا", "WORD")]
        ),
        mustaar_lahu=RhetoricalArgument(
            realization="ELIDED_CONCEPT", concept_gloss_ar="خطيب شجاع جهوري"
        ),
        mustaar_minhu=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_tas, "أسدا", "WORD")]
        ),
        jami=RhetoricalArgument(
            realization="ELIDED_CONCEPT", concept_gloss_ar="الجرأة والإقدام"
        ),
        qarina=QarinaSpec(
            clue_nature="LAFZIYYA",
            blocks_literal_meaning=True,
            anchor_slices=[mk_slice(b_tas, "يخطب", "WORD")],
        ),
    )
    assert tas.lazima_takhyiliyya.realization == "NOT_APPLICABLE"
    assert tas.mustaar_lahu.category is None

    b_mak = "نطق التاريخ بالحق"
    mak = IstiaraFrame(
        mention_mode="MAKNIYYA",
        locus_morphology="ISM_JAMID_ASLIYYA",
        mustaar_lahu=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_mak, "التاريخ", "WORD")]
        ),
        mustaar_minhu=RhetoricalArgument(
            realization="ELIDED_CONCEPT", concept_gloss_ar="شاهد ناطق"
        ),
        lazima_takhyiliyya=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_mak, "نطق", "WORD")]
        ),
        qarina=QarinaSpec(
            clue_nature="LAFZIYYA",
            blocks_literal_meaning=True,
            anchor_slices=[mk_slice(b_mak, "نطق", "WORD")],
        ),
    )
    assert mak.lafz_mustaar.realization == "NOT_APPLICABLE"
    assert mak.computed_extension_class == "MUTLAQA"


def test_core_profile_majaz_mursal_kinaya_covert_pronoun_and_majaz_aqli():
    # 1. Majaz Mursal without category or head_slice
    b_mm = "ألقى الخطيب كلمة مؤثرة"
    mm = MajazMursalFrame(
        alaqa="JUZIYYA",
        lafz_majazi=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_mm, "كلمة", "WORD")]
        ),
        mana_haqiqi_murad=RhetoricalArgument(
            realization="ELIDED_CONCEPT", concept_gloss_ar="خطبة كاملة"
        ),
        qarina=QarinaSpec(
            clue_nature="LAFZIYYA",
            blocks_literal_meaning=True,
            anchor_slices=[mk_slice(b_mm, "ألقى", "WORD")],
        ),
    )
    assert mm.mana_haqiqi_murad.category is None

    # 2. Kinaya 'an Sifa (with COVERT_PRONOUN bearer) & Kinaya 'an Mawsuf without OntologicalCategory
    b_ks = "يشار إليه بالبنان"
    ks = KinayaFrame(
        inference_tier="QARIBA",
        makni_bihi_surface=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_ks, "يشار إليه بالبنان", "CLAUSE")]
        ),
        target=KinayaSifaTarget(
            implied_sifa_gloss_ar="الشهرة والنباهة",
            mawsuf_bearer=RhetoricalArgument(
                realization="SURFACE",
                extent_slices=[mk_slice(b_ks, "ه", "SUBWORD_ENCLITIC", start_from=8)],
            ),
        ),
        qarina=QarinaSpec(
            clue_nature="TARKIBIYYA_DAKHILIYYA",
            blocks_literal_meaning=False,
        ),
    )
    assert ks.target.implied_sifa_category is None

    b_km = "تحدث بلغة الضاد ببراعة"
    km = KinayaFrame(
        inference_tier="QARIBA",
        makni_bihi_surface=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_km, "لغة الضاد", "SUBWORD_STEM")]
        ),
        target=KinayaMawsufTarget(
            implied_mawsuf_gloss_ar="اللغة العربية",
        ),
        qarina=QarinaSpec(
            clue_nature="TARKIBIYYA_DAKHILIYYA",
            blocks_literal_meaning=False,
        ),
    )
    assert km.target.implied_mawsuf_category is None

    # 3. Covert pronoun argument validation
    b_cov = "أنقذ البلاد بحكمته"
    cov_arg = RhetoricalArgument(
        realization="COVERT_PRONOUN",
        governor_slice=mk_slice(b_cov, "أنقذ", "WORD"),
    )
    assert cov_arg.governor_slice.text == "أنقذ"

    # 4. Optional Majaz 'Aqli frame validation
    b_aq = "بنى الأمير المدينة"
    aq = MajazAqliFrame(
        isnad_alaqa="SABABIYYA",
        musnad=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_aq, "بنى", "WORD")]
        ),
        musnad_ilayhi_zahir=RhetoricalArgument(
            realization="SURFACE", extent_slices=[mk_slice(b_aq, "الأمير", "WORD")]
        ),
        musnad_ilayhi_haqiqi=RhetoricalArgument(
            realization="ELIDED_CONCEPT", concept_gloss_ar="البناؤون والعمال بأمر الأمير"
        ),
        qarina=QarinaSpec(
            clue_nature="TARKIBIYYA_DAKHILIYYA",
            blocks_literal_meaning=True,
        ),
    )
    assert aq.rhetorical_science == "ILM_AL_MAANI_ISNAD"


def test_core_profile_literal_unit_defaults_interpretations():
    b = "اتخذت اللجنة خطوة إيجابية"
    ann = UnitAnnotationRecord(
        annotation_id="ann_lit_01",
        passage_id="psg_lit_01",
        target_unit_id="u0",
        hard_negative_cues=[
            HardNegativeCue(
                trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
                slices=[mk_slice(b, "خطوة", "WORD")],
                lexicon_entry_id="urf_lex_0001_khatwa",
            )
        ],
    )
    assert len(ann.interpretations) == 1
    assert ann.interpretations[0].loci == []


def test_core_profile_revived_by_tarshih_allows_hard_negative_overlap_and_covert_makniyya():
    # 1. Dead metaphor revived by novel tarshih is allowed to overlap a HardNegativeCue
    disp = "خَطَتِ اللَّجْنَةُ خُطْوَةً تَعَثَّرَتْ قَدَمُهَا فِي الوَحْلِ"
    base, _ = project_to_base(disp)
    psg = PassageRecord(
        passage_id="psg_revived_01",
        doc_work_id="doc_revived_01",
        split_cluster_id="cl_revived_01",
        stream_pool="ENRICHED_TRAIN_DIAGNOSTIC",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC0-1.0",
        source_provenance="InHouse-CC0",
        text_register="MSA_LITERARY",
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
    ann = UnitAnnotationRecord(
        annotation_id="ann_revived_01",
        passage_id="psg_revived_01",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                loci=[
                    RhetoricalLocus(
                        locus_id="loc_revived",
                        context_sufficiency="SELF_CONTAINED",
                        locus_slices=[mk_slice(base, "خطوة تعثرت قدمها", "CLAUSE")],
                        analyses=[
                            CandidateAnalysis(
                                novelty_tier="REVIVED_BY_TARSHIH",
                                frame=IstiaraFrame(
                                    mention_mode="TASRIHIYYA",
                                    locus_morphology="ISM_JAMID_ASLIYYA",
                                    lafz_mustaar=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(base, "خطوة", "WORD")],
                                    ),
                                    mustaar_lahu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        concept_gloss_ar="إجراء متعثر",
                                    ),
                                    mustaar_minhu=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[mk_slice(base, "خطوة", "WORD")],
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="LAFZIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[mk_slice(base, "اللجنة", "WORD")],
                                    ),
                                ),
                            )
                        ],
                    )
                ]
            )
        ],
        hard_negative_cues=[
            HardNegativeCue(
                trap_type="TRAP_HAQIQA_URFIYYA_DEAD",
                slices=[mk_slice(base, "خطوة", "WORD")],
                lexicon_entry_id="urf_lex_0001_khatwa",
                reason_ar="أصلها حقيقة عرفية أحييت بالترشيح",
            )
        ],
    )
    validate_annotation_against_passage(ann, psg, lexicon_ids={"urf_lex_0001_khatwa"})

    # 2. MAKNIYYA with COVERT_PRONOUN mustaar_lahu and SURFACE lazima_takhyiliyya
    b_cov = "أنشبت أظفارها في الفريسة"
    mak_cov = IstiaraFrame(
        mention_mode="MAKNIYYA",
        locus_morphology="ISM_JAMID_ASLIYYA",
        mustaar_lahu=RhetoricalArgument(
            realization="COVERT_PRONOUN",
            governor_slice=mk_slice(b_cov, "أنشبت", "WORD"),
        ),
        mustaar_minhu=RhetoricalArgument(
            realization="ELIDED_CONCEPT",
            concept_gloss_ar="سبع مفترس",
        ),
        lazima_takhyiliyya=RhetoricalArgument(
            realization="SURFACE",
            extent_slices=[mk_slice(b_cov, "أظفار", "SUBWORD_STEM")],
        ),
        qarina=QarinaSpec(
            clue_nature="LAFZIYYA",
            blocks_literal_meaning=True,
            anchor_slices=[mk_slice(b_cov, "أظفار", "SUBWORD_STEM")],
        ),
    )
    assert mak_cov.mustaar_lahu.realization == "COVERT_PRONOUN"


def test_exported_json_schemas_are_valid_and_in_sync():
    schema_dir = REPO_ROOT / "docs" / "schema"
    expected = generate_json_schemas()
    for filename, expected_obj in expected.items():
        path = schema_dir / filename
        assert path.is_file(), f"Missing exported schema: {path}"
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        assert on_disk["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert on_disk == expected_obj, f"Schema drift in {filename}; re-run --export-schemas"


def test_cli_validate_store_passes_on_samples_and_pilot50():
    assert cli_main([str(REPO_ROOT / "data" / "samples")]) == 0
    assert (
        cli_main(
            [
                str(REPO_ROOT / "data" / "samples" / "passages.jsonl"),
                str(REPO_ROOT / "data" / "samples" / "annotations.jsonl"),
            ]
        )
        == 0
    )
    assert cli_main([str(REPO_ROOT / "data" / "pilot_50")]) == 0


def test_pilot_50_guide_json_templates_validate():
    import re

    guide_text = (REPO_ROOT / "docs" / "pilot_50_guide.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)\n```", guide_text, flags=re.DOTALL)
    assert len(blocks) == 6

    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json")
    lex_ids = {e.entry_id for e in lex.entries}

    # Companion passages for the 5 annotation templates (psg_pilot_001..005)
    template_texts = {
        "psg_pilot_002": "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا",
        "psg_pilot_003": "أَلْقَى الخَطِيبُ كَلِمَةً مُؤَثِّرَةً",
        "psg_pilot_004": "القَاضِي نَظِيفُ اليَدِ",
        "psg_pilot_005": "وَضَعَتِ اللَّجْنَةُ خَارِطَةَ طَرِيقٍ كَإِطَارٍ عَمَلِيٍّ",
    }
    passages = {}
    for pid, disp in template_texts.items():
        base, _ = project_to_base(disp)
        passages[pid] = PassageRecord(
            passage_id=pid,
            doc_work_id=f"doc_{pid}",
            split_cluster_id=f"cl_{pid}",
            stream_pool="NATURAL_PREVALENCE_BENCHMARK",
            license_tier="COMMERCIAL_CORE",
            license_spdx="CC0-1.0",
            source_provenance="Guide-Template",
            text_register="MSA_EXPOSITORY",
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

    for raw_block in blocks:
        payload = json.loads(raw_block)
        if "units" in payload:
            psg = PassageRecord.model_validate(payload)
            passages[psg.passage_id] = psg
        else:
            ann = UnitAnnotationRecord.model_validate(payload)
            validate_annotation_against_passage(
                ann, passages[ann.passage_id], lexicon_ids=lex_ids
            )

