"""Regression tests for BAYAN-012C-R1 deterministic consolidation builder.

Uses isolated synthetic fixtures in tmp_path that never touch the real corpus.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import pytest

from bayan_dataset.consolidation import (
    ConsolidationValidationError,
    analyze_duplicates_and_leakage,
    apply_replacements,
    run_consolidation,
)
from bayan_dataset.projection import project_to_base


REPO_ROOT = Path(__file__).resolve().parent.parent
LEXICON_PATH = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"
REVIEWER_HTML_PATH = REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html"


def _make_tashbih_candidate(
    cid: str,
    text_display: str,
    *,
    doc_work_id: str = "work_alpha",
    split_cluster_id: str = "cluster_1",
    stream_pool: str = "NATURAL_PREVALENCE_BENCHMARK",
    review_status: str = "NEEDS_REVIEW",
    unresolved_fields: list[str] | None = None,
    out_of_schema: bool = False,
    literal_negative: bool = False,
    implicit_wajh: bool = False,
    extra_unit_text: str | None = None,
) -> dict:
    base, _ = project_to_base(text_display)
    words = base.split()
    mush_word = words[0]
    bihi_word = words[-1]

    units = [
        {
            "unit_id": "u0",
            "unit_kind": "PROSE_SENTENCE",
            "text_display": text_display,
            "hemistich_spans": None,
        }
    ]
    if extra_unit_text:
        units.append(
            {
                "unit_id": "u1",
                "unit_kind": "PROSE_SENTENCE",
                "text_display": extra_unit_text,
                "hemistich_spans": None,
            }
        )

    if literal_negative:
        interps = []
        field_evidence = [
            {"field_path": "confirmed_literal_negative", "status": "SOURCE_EXPLICIT"}
        ]
    else:
        wajh = (
            {
                "realization": "ELIDED_CONCEPT",
                "category": "MANA_DHUHNI_MUJARRAD",
                "concept_gloss_ar": "الشجاعة",
            }
            if implicit_wajh
            else {
                "realization": "SURFACE",
                "head_selector": {
                    "unit_id": "u0",
                    "text": words[1] if len(words) > 2 else mush_word,
                    "granularity": "WORD",
                    "occurrence": 1,
                },
                "extent_selectors": [
                    {
                        "unit_id": "u0",
                        "text": words[1] if len(words) > 2 else mush_word,
                        "granularity": "WORD",
                        "occurrence": 1,
                    }
                ],
                "category": "MANA_DHUHNI_MUJARRAD",
            }
        )
        interps = [
            {
                "loci": [
                    {
                        "locus_id": "l1",
                        "locus_selectors": [
                            {
                                "unit_id": "u0",
                                "text": text_display,
                                "granularity": "CLAUSE",
                                "occurrence": 1,
                            }
                        ],
                        "context_sufficiency": "SELF_CONTAINED",
                        "analyses": [
                            {
                                "rank": 1,
                                "frame": {
                                    "frame_type": "TASHBIH",
                                    "scope": "MUFRAD",
                                    "pairing_topology": "SINGLE",
                                    "shared_wajh": wajh,
                                    "pairings": [
                                        {
                                            "pair_id": "p1",
                                            "mushabbah": {
                                                "realization": "SURFACE",
                                                "head_selector": {
                                                    "unit_id": "u0",
                                                    "text": mush_word,
                                                    "granularity": "WORD",
                                                    "occurrence": 1,
                                                },
                                                "extent_selectors": [
                                                    {
                                                        "unit_id": "u0",
                                                        "text": mush_word,
                                                        "granularity": "WORD",
                                                        "occurrence": 1,
                                                    }
                                                ],
                                                "category": "INSAN",
                                            },
                                            "mushabbah_bihi": {
                                                "realization": "SURFACE",
                                                "head_selector": {
                                                    "unit_id": "u0",
                                                    "text": bihi_word,
                                                    "granularity": "WORD",
                                                    "occurrence": 1,
                                                },
                                                "extent_selectors": [
                                                    {
                                                        "unit_id": "u0",
                                                        "text": bihi_word,
                                                        "granularity": "WORD",
                                                        "occurrence": 1,
                                                    }
                                                ],
                                                "category": "HAYAWAN",
                                            },
                                            **(
                                                {"baligh_syntax": "MUBTADA_KHABAR"}
                                                if implicit_wajh
                                                else {}
                                            ),
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
        ]
        field_evidence = [
            {
                "field_path": "interpretations[0].loci[0].analyses[0].frame",
                "status": "OUT_OF_SCHEMA" if out_of_schema else "SOURCE_EXPLICIT",
            }
        ]

    return {
        "input_schema_version": "bayan-review-candidate/v1",
        "candidate_id": cid,
        "annotation_id": f"ann_{cid}",
        "target_unit_id": "u0",
        "review_status": review_status,
        "confirmed_literal_negative": literal_negative,
        "hard_negative_cues": [],
        "unresolved_fields": unresolved_fields or [],
        "field_evidence": field_evidence,
        "source": {
            "doc_work_id": doc_work_id,
            "author_id": "auth_1",
            "split_cluster_id": split_cluster_id,
            "stream_pool": stream_pool,
            "license_tier": "COMMERCIAL_CORE",
            "license_spdx": "CC0-1.0",
            "source_provenance": "synthetic_fixture",
            "page_locators": ["p1"],
            "text_register": "CLASSICAL_PROSE",
        },
        "units": units,
        "interpretations": interps,
    }


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def test_apply_replacements_rejects_invalid_cases() -> None:
    orig = [
        _make_tashbih_candidate(f"BAYAN-011C-P03-{i:02d}", f"زيد الشجاع {i} أسد")
        for i in range(1, 5)
    ] + [
        _make_tashbih_candidate("cand_nonwave_01", "عمرو الكريم بحر"),
    ]
    rep_012a = [copy.deepcopy(c) for c in orig[:4]]

    # 1. Strict 200-record count check
    with pytest.raises(ConsolidationValidationError, match="exactly 200 records"):
        apply_replacements(orig, rep_012a, strict_012a_count=True)

    # 2. Duplicate candidate_id in 012A
    dup_012a = rep_012a + [copy.deepcopy(rep_012a[0])]
    with pytest.raises(ConsolidationValidationError, match="Duplicate replacement"):
        apply_replacements(orig, dup_012a, strict_012a_count=False)

    # 3. Unmatched candidate_id
    unmatched = copy.deepcopy(rep_012a)
    unmatched[0]["candidate_id"] = "cand_does_not_exist"
    with pytest.raises(ConsolidationValidationError, match="Unmatched replacement"):
        apply_replacements(orig, unmatched, strict_012a_count=False)

    # 4. Mutated Arabic text
    mutated_txt = copy.deepcopy(rep_012a)
    mutated_txt[0]["units"][0]["text_display"] = "نص مغير تماما"
    with pytest.raises(ConsolidationValidationError, match="Exact Arabic text mutated"):
        apply_replacements(orig, mutated_txt, strict_012a_count=False)

    # 5. Ambiguous annotation_id mismatch
    bad_ann = copy.deepcopy(rep_012a)
    bad_ann[0]["annotation_id"] = "ann_wrong"
    with pytest.raises(ConsolidationValidationError, match="Ambiguous annotation_id"):
        apply_replacements(orig, bad_ann, strict_012a_count=False)

    # 6. BAYAN-012G overlapping BAYAN-012A / Wave 001
    with pytest.raises(ConsolidationValidationError, match="overlap with BAYAN-012A"):
        apply_replacements(
            orig,
            rep_012a,
            bayan_012g=[copy.deepcopy(rep_012a[0])],
            strict_012a_count=False,
        )

    # 7. BAYAN-012G > 100 records
    too_many_012g = [copy.deepcopy(orig[4]) for _ in range(101)]
    with pytest.raises(ConsolidationValidationError, match="at most 100 records"):
        apply_replacements(
            orig, rep_012a, bayan_012g=too_many_012g, strict_012a_count=False
        )


def test_full_synthetic_consolidation_with_012a_and_012g(tmp_path: Path) -> None:
    snap_dir = tmp_path / "snapshot"
    snap_dir.mkdir()

    # Build 200 Wave-001 + 10 non-Wave-001 synthetic records
    wave_001 = [
        _make_tashbih_candidate(
            f"BAYAN-011C-P03-{i:03d}",
            f"الفارس الشجاع رقم {i} كالأسد",
            doc_work_id=f"work_w1_{i}",
            split_cluster_id=f"cl_w1_{i}",
        )
        for i in range(1, 201)
    ]
    non_wave = [
        # 012G target: previously UNRESOLVED, remediated in synthetic 012G
        _make_tashbih_candidate(
            "cand_nw_01",
            "خالد السخي في العطاء بحر",
            doc_work_id="work_nw_01",
            split_cluster_id="cl_nw_01",
            review_status="UNRESOLVED",
            unresolved_fields=["interpretations"],
        ),
        # Unresolved linguistic case (must NOT become literal negative)
        _make_tashbih_candidate(
            "cand_nw_02",
            "سالم الحكيم في قوله نور",
            doc_work_id="work_nw_02",
            split_cluster_id="cl_nw_02",
            review_status="UNRESOLVED",
            unresolved_fields=["interpretations[0].loci[0]"],
        ),
        # Unsupported schema case (OUT_OF_SCHEMA)
        _make_tashbih_candidate(
            "cand_nw_03",
            "طارق السريع في جريه برق",
            doc_work_id="work_nw_03",
            split_cluster_id="cl_nw_03",
            out_of_schema=True,
        ),
        # Confirmed literal negative
        _make_tashbih_candidate(
            "cand_nw_04",
            "ذهب الطالب إلى المدرسة صباحا",
            doc_work_id="work_nw_04",
            split_cluster_id="cl_nw_04",
            literal_negative=True,
        ),
        # Implicit conceptual wajh (Task 5 must not fabricate surface spans)
        _make_tashbih_candidate(
            "cand_nw_05",
            "المقاتل الباسل في المعركة ليث",
            doc_work_id="work_nw_05",
            split_cluster_id="cl_nw_05",
            implicit_wajh=True,
        ),
        # Scholarly textbook reference (isolated to train)
        _make_tashbih_candidate(
            "cand_nw_06",
            "زيد في الإقدام أسد هصور",
            doc_work_id="work_schol_01",
            split_cluster_id="cl_schol_01",
            stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        ),
        # Duplicate / prefix / shared work with cand_nw_05
        _make_tashbih_candidate(
            "cand_nw_07",
            "المقاتل الباسل في المعركة ليث جسور",
            doc_work_id="work_nw_07",
            split_cluster_id="cl_nw_07",
        ),
    ]
    orig_all = wave_001 + non_wave
    indep_eval = [
        _make_tashbih_candidate(
            "indep_01",
            "الفارس الشجاع رقم 1 كالأسد",
            doc_work_id="work_w1_1",
        )
    ]

    _write_jsonl(snap_dir / "original_candidates.jsonl", orig_all)
    _write_jsonl(snap_dir / "independent_evaluation_candidates.jsonl", indep_eval)

    # 200-record 012A replacements
    rep_012a = [copy.deepcopy(c) for c in wave_001]
    rep_012a[0]["review_notes"] = ["Remediated in synthetic 012A"]
    p_012a = tmp_path / "bayan_012a.jsonl"
    _write_jsonl(p_012a, rep_012a)

    # Optional synthetic 012G replacement for cand_nw_01
    rep_012g_rec = _make_tashbih_candidate(
        "cand_nw_01",
        "خالد السخي في العطاء بحر",
        doc_work_id="work_nw_01",
        split_cluster_id="cl_nw_01",
        review_status="NEEDS_REVIEW",
    )
    p_012g = tmp_path / "bayan_012g.jsonl"
    _write_jsonl(p_012g, [rep_012g_rec])

    out_dir = tmp_path / "out"
    res = run_consolidation(
        snapshot_path=snap_dir,
        bayan_012a_path=p_012a,
        bayan_012g_path=p_012g,
        out_dir=out_dir,
        lexicon_path=LEXICON_PATH,
        reviewer_html_path=REVIEWER_HTML_PATH,
        repo_root=None,
        strict_012a_count=True,
    )

    vr = res["validation_report"]
    assert vr["inventory_counts"]["original_primary_inventory"] == 207
    assert vr["inventory_counts"]["consolidated_primary_inventory"] == 207
    assert vr["inventory_counts"]["replaced_by_012a"] == 200
    assert vr["inventory_counts"]["replaced_by_012g"] == 1
    assert vr["inventory_counts"]["revision_ledger_entries"] == 201
    assert vr["inventory_counts"]["independent_evaluation_preserved"] == 1

    # cand_nw_02 (UNRESOLVED) and cand_nw_03 (OUT_OF_SCHEMA) are quarantined, leaving 205
    elig = vr["compiler_eligibility"]
    assert elig["technically_representable_research_candidates"] == 205
    assert elig["unresolved_linguistic_cases"] == 1
    assert elig["unsupported_schema_cases"] == 1
    assert elig["unexpected_technical_failures"] == 0

    # Reviewer snapshot refreshed & valid
    assert vr["reviewer_snapshot_validation"]["store_validation_valid"] is True
    assert vr["export_fidelity"]["is_valid"] is True
    assert (out_dir / "BAYAN_internal_research_v0.1" / "bayan_bgrg_reviewer.html").is_file()
    assert (out_dir / "BAYAN_internal_research_v0.1.zip").is_file()

    # Check Task 1 never includes unresolved cand_nw_02 as LITERAL_NEGATIVE
    t1_rows = [
        json.loads(ln)
        for ln in (out_dir / "exports" / "task1_figurative_vs_literal.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if ln.strip()
    ]
    t1_by_cid = {r["candidate_id"]: r for r in t1_rows}
    assert "cand_nw_02" not in t1_by_cid
    assert t1_by_cid["cand_nw_04"]["label"] == "LITERAL_NEGATIVE"
    assert t1_by_cid["cand_nw_05"]["label"] == "FIGURATIVE"

    # Check Task 4 & Task 5 explicit vs implicit components without fabricated spans
    t4_rows = [
        json.loads(ln)
        for ln in (out_dir / "exports" / "task4_explicit_surface_components.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if ln.strip()
    ]
    t4_by_cid = {r["candidate_id"]: r for r in t4_rows}
    assert len(t4_by_cid["cand_nw_05"]["primary_view"]["explicit_components"]) == 2
    assert all(
        c.get("extent_slices") for c in t4_by_cid["cand_nw_05"]["all_explicit_components"]
    )

    t5_rows = [
        json.loads(ln)
        for ln in (out_dir / "exports" / "task5_implicit_conceptual_components.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if ln.strip()
    ]
    t5_by_cid = {r["candidate_id"]: r for r in t5_rows}
    imp = t5_by_cid["cand_nw_05"]["primary_view"]["implicit_components"]
    assert len(imp) == 1
    assert imp[0]["realization"] == "ELIDED_CONCEPT"
    assert "head_slice" not in imp[0]
    assert "extent_slices" not in imp[0]

    # Check leakage grouping connected prefix duplicate cand_nw_05 & cand_nw_07
    lg_map = {
        g["leakage_group_id"]: g
        for g in res["split_manifest"]["leakage_group_assignments"]
    }
    assert t1_by_cid["cand_nw_05"]["leakage_group_id"] == t1_by_cid["cand_nw_07"]["leakage_group_id"]
    # Scholarly textbook isolated to train
    schol_lg = lg_map[t1_by_cid["cand_nw_06"]["leakage_group_id"]]
    assert schol_lg["assigned_split"] == "train"
    # Independent eval overlap reserved
    indep_lg = lg_map[t1_by_cid["BAYAN-011C-P03-001"]["leakage_group_id"]]
    assert indep_lg["reserved_from_independent_eval"] is True


def test_duplicate_and_leakage_checks_cover_all_categories() -> None:
    cands = [
        _make_tashbih_candidate("c1", "العلم نور في القلوب", doc_work_id="w1", extra_unit_text="سياق مشترك بين النصين"),
        _make_tashbih_candidate("c2", "العلم نور في القلوب", doc_work_id="w2"),
        _make_tashbih_candidate("c3", "العلم نور في القلوب المظلمة دائما", doc_work_id="w3"),
        _make_tashbih_candidate("c4", "الجهل ظلام دامس في العقول", doc_work_id="w1", extra_unit_text="سياق مشترك بين النصين"),
    ]
    indep = [_make_tashbih_candidate("ind1", "العلم نور في القلوب", doc_work_id="w_ind")]
    res = analyze_duplicates_and_leakage(cands, indep, repo_root=None)
    kinds = {g["overlap_kind"] for g in res["duplicate_groups"]}
    assert "EXACT_NORMALIZED_TARGET" in kinds
    assert "PREFIX_DUPLICATE" in kinds
    assert "SHARED_CONTEXTUAL_UNIT" in kinds
    assert "INDEPENDENT_EVAL_OVERLAP" in kinds
    # All 4 connected via exact/prefix/doc_work/shared_unit into 1 leakage group
    assert len(res["leakage_groups"]) == 1


def test_export_fidelity_against_compiled_schema_objects(tmp_path: Path) -> None:
    """Verify export fidelity directly against real compiled Pydantic v2 schema objects."""
    from bayan_dataset.consolidation import build_experimental_exports
    from bayan_dataset.schema import (
        BaseSlice,
        CandidateAnalysis,
        IstiaraExtension,
        IstiaraFrame,
        KinayaFrame,
        KinayaSifaTarget,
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
    )

    # 1. Istiara with extensions (TARSHIH), external contextual qarina on u1, COVERT_PRONOUN, and alt rank 2
    t_u0 = "رأيت أسدا يرمي بالسهام في المعركة"
    t_u1 = "كان الجندي شجاعا"
    b_u0, _ = project_to_base(t_u0)
    b_u1, _ = project_to_base(t_u1)
    p1 = PassageRecord(
        passage_id="p_ist_1",
        doc_work_id="w_ist",
        split_cluster_id="cl_ist",
        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC0-1.0",
        source_provenance="test_schema",
        text_register="CLASSICAL_PROSE",
        units=[
            PassageUnit(unit_id="u0", unit_index=0, unit_kind="PROSE_SENTENCE", text_display=t_u0, text_base=b_u0),
            PassageUnit(unit_id="u1", unit_index=1, unit_kind="PROSE_SENTENCE", text_display=t_u1, text_base=b_u1),
        ],
    )
    s_asad = b_u0.index("أسدا")
    s_yarmi = b_u0.index("يرمي")
    s_jundi = b_u1.index("الجندي")
    a1 = UnitAnnotationRecord(
        annotation_id="ann_ist_1",
        passage_id="p_ist_1",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                interpretation_note_ar="القراءة الأولى: استعارة تصريحية",
                loci=[
                    RhetoricalLocus(
                        locus_id="l1",
                        context_sufficiency="CONTEXT_DEPENDENT",
                        locus_slices=[
                            BaseSlice(unit_id="u0", start=s_asad, end=s_asad + 4, text="أسدا", granularity="WORD")
                        ],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                frame=IstiaraFrame(
                                    mention_mode="TASRIHIYYA",
                                    locus_morphology="ISM_JAMID_ASLIYYA",
                                    lafz_mustaar=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[
                                            BaseSlice(unit_id="u0", start=s_asad, end=s_asad + 4, text="أسدا", granularity="WORD")
                                        ],
                                    ),
                                    mustaar_lahu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="INSAN",
                                        concept_gloss_ar="الجندي الشجاع",
                                    ),
                                    mustaar_minhu=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="HAYAWAN",
                                        concept_gloss_ar="الأسد",
                                    ),
                                    jami=RhetoricalArgument(
                                        realization="ELIDED_CONCEPT",
                                        category="MANA_DHUHNI_MUJARRAD",
                                        concept_gloss_ar="الشجاعة",
                                    ),
                                    qarina=QarinaSpec(
                                        clue_nature="SIYAQIYYA_KHARIJIYYA",
                                        blocks_literal_meaning=True,
                                        anchor_slices=[
                                            BaseSlice(unit_id="u1", start=s_jundi, end=s_jundi + 6, text="الجندي", granularity="WORD")
                                        ],
                                        explanation_ar="السياق يدل على الجندي",
                                    ),
                                    extensions=[
                                        IstiaraExtension(
                                            kind="TARSHIH",
                                            slices=[
                                                BaseSlice(unit_id="u0", start=s_yarmi, end=s_yarmi + 4, text="يرمي", granularity="WORD")
                                            ],
                                            gloss_ar="ملائم للمستعار منه",
                                        )
                                    ],
                                ),
                            )
                        ],
                    )
                ],
            ),
            UnitInterpretation(
                interpretation_rank=2,
                interpretation_note_ar="القراءة الثانية: كناية عن صفة",
                loci=[
                    RhetoricalLocus(
                        locus_id="l_alt",
                        context_sufficiency="SELF_CONTAINED",
                        locus_slices=[
                            BaseSlice(unit_id="u0", start=s_asad, end=s_asad + 4, text="أسدا", granularity="WORD")
                        ],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                frame=KinayaFrame(
                                    inference_tier="QARIBA",
                                    makni_bihi_surface=RhetoricalArgument(
                                        realization="SURFACE",
                                        extent_slices=[
                                            BaseSlice(unit_id="u0", start=s_asad, end=s_asad + 4, text="أسدا", granularity="WORD")
                                        ],
                                    ),
                                    target=KinayaSifaTarget(
                                        implied_sifa_category="SIFA_KHULUQIYYA_IJTIMAIYYA",
                                        implied_sifa_gloss_ar="البطولة",
                                        mawsuf_bearer=RhetoricalArgument(
                                            realization="COVERT_PRONOUN",
                                            governor_slice=BaseSlice(
                                                unit_id="u0", start=s_yarmi, end=s_yarmi + 4, text="يرمي", granularity="WORD"
                                            ),
                                        ),
                                    ),
                                ),
                            )
                        ],
                    )
                ],
            ),
        ],
    )

    # 2. Multi-pairing Tashbih (MALFUF) + MajazMursal
    t_m = "زيد وعمرو أسد وبحر"
    b_m, _ = project_to_base(t_m)
    p2 = PassageRecord(
        passage_id="p_tash_2",
        doc_work_id="w_tash",
        split_cluster_id="cl_tash",
        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC0-1.0",
        source_provenance="test_schema",
        text_register="CLASSICAL_PROSE",
        units=[
            PassageUnit(unit_id="u0", unit_index=0, unit_kind="PROSE_SENTENCE", text_display=t_m, text_base=b_m),
        ],
    )
    a2 = UnitAnnotationRecord(
        annotation_id="ann_tash_2",
        passage_id="p_tash_2",
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                loci=[
                    RhetoricalLocus(
                        locus_id="l1",
                        context_sufficiency="SELF_CONTAINED",
                        locus_slices=[
                            BaseSlice(unit_id="u0", start=0, end=len(b_m), text=b_m, granularity="CLAUSE")
                        ],
                        analyses=[
                            CandidateAnalysis(
                                rank=1,
                                frame=TashbihFrame(
                                    scope="MUFRAD",
                                    pairing_topology="MALFUF",
                                    pairings=[
                                        TashbihPair(
                                            pair_id="p1",
                                            mushabbah=RhetoricalArgument(
                                                realization="SURFACE",
                                                extent_slices=[BaseSlice(unit_id="u0", start=0, end=3, text=b_m[0:3], granularity="WORD")],
                                            ),
                                            mushabbah_bihi=RhetoricalArgument(
                                                realization="SURFACE",
                                                extent_slices=[BaseSlice(unit_id="u0", start=10, end=13, text=b_m[10:13], granularity="WORD")],
                                            ),
                                            baligh_syntax="MUBTADA_KHABAR",
                                        ),
                                        TashbihPair(
                                            pair_id="p2",
                                            mushabbah=RhetoricalArgument(
                                                realization="SURFACE",
                                                extent_slices=[BaseSlice(unit_id="u0", start=4, end=9, text=b_m[4:9], granularity="WORD")],
                                            ),
                                            mushabbah_bihi=RhetoricalArgument(
                                                realization="SURFACE",
                                                extent_slices=[BaseSlice(unit_id="u0", start=14, end=18, text=b_m[14:18], granularity="WORD")],
                                            ),
                                            baligh_syntax="MUBTADA_KHABAR",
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

    compiled = {
        "passages": [p1, p2],
        "annotations": [a1, a2],
        "sidecars": [
            {"candidate_id": "c_ist", "compiled_annotation_id": "ann_ist_1", "original_candidate": {"review_status": "NEEDS_REVIEW", "field_evidence": []}},
            {"candidate_id": "c_tash", "compiled_annotation_id": "ann_tash_2", "original_candidate": {"review_status": "NEEDS_REVIEW", "field_evidence": []}},
        ],
        "quarantined": [],
    }
    leakage_info = {
        "leakage_groups": [
            {"leakage_group_id": "LG-0001", "member_count": 1, "candidate_ids": ["c_ist"], "doc_work_ids": ["w_ist"], "source_origin_classes": ["NATURALLY_OCCURRING_TEXT"], "reserved_from_independent_eval": False},
            {"leakage_group_id": "LG-0002", "member_count": 1, "candidate_ids": ["c_tash"], "doc_work_ids": ["w_tash"], "source_origin_classes": ["NATURALLY_OCCURRING_TEXT"], "reserved_from_independent_eval": False},
        ],
        "cid_to_leakage_group": {"c_ist": "LG-0001", "c_tash": "LG-0002"},
        "reserved_cids": set(),
        "exact_dup_group_sizes": {"c_ist": 1, "c_tash": 1},
        "meta": {
            "c_ist": {"source_origin_class": "NATURALLY_OCCURRING_TEXT"},
            "c_tash": {"source_origin_class": "NATURALLY_OCCURRING_TEXT"},
        },
    }
    per_meta = {"c_ist": {"rights_restricted": False}, "c_tash": {"rights_restricted": False}}
    res = build_experimental_exports(compiled, leakage_info, per_meta, {"c_ist", "c_tash"}, tmp_path)

    fid = res["fidelity_report"]
    assert fid["is_valid"] is True
    assert fid["slice_errors_count"] == 0
    assert fid["component_count_mismatches"] == []
    assert fid["empty_positive_loci_count"] == 0
    assert fid["empty_surface_anchors_count"] == 0
    assert fid["fabricated_implicit_spans_count"] == 0

    t4_rows = [json.loads(ln) for ln in (tmp_path / "exports" / "task4_explicit_surface_components.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    t4_by_cid = {r["candidate_id"]: r for r in t4_rows}
    ist_primary = t4_by_cid["c_ist"]["primary_view"]["explicit_components"]
    roles_primary = {c["role"] for c in ist_primary}
    assert {"lafz_mustaar", "qarina_anchor", "extension_tarshih"} <= roles_primary
    # Alternative interpretation (rank 2 Kinaya with COVERT_PRONOUN) is isolated from primary_view
    assert len(t4_by_cid["c_ist"]["alternative_interpretations"]) == 1
    assert any(c["realization"] == "COVERT_PRONOUN" for c in t4_by_cid["c_ist"]["all_explicit_components"])
    # Contextual unit u1 is included in exported units
    assert len(t4_by_cid["c_ist"]["units"]) == 2
    # Multi-pairing Tashbih preserves pair_id p1 and p2
    tash_pair_ids = {c["pair_id"] for c in t4_by_cid["c_tash"]["primary_view"]["explicit_components"]}
    assert tash_pair_ids == {"p1", "p2"}
