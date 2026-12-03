"""Focused regression tests for BAYAN-010A-R1 recovery safeguards."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import threading

from playwright.sync_api import sync_playwright
from pydantic import ValidationError
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.compiler import INPUT_CONTRACT_VERSION, compile_candidate  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import (  # noqa: E402
    BaseSlice,
    CandidateAnalysis,
    PassageRecord,
    PassageUnit,
    RhetoricalArgument,
    RhetoricalLocus,
    TashbihFrame,
    TashbihPair,
    UnitAnnotationRecord,
    UnitInterpretation,
)
from bayan_dataset.store_validator import validate_store  # noqa: E402
import launch_reviewer  # noqa: E402


def _make_unit(unit_id: str, unit_index: int, text_display: str) -> PassageUnit:
    base, _ = project_to_base(text_display)
    return PassageUnit(
        unit_id=unit_id,
        unit_index=unit_index,
        unit_kind="PROSE_SENTENCE",
        text_display=text_display,
        text_base=base,
    )


def _make_tashbih_locus(unit_id: str, text_base: str) -> RhetoricalLocus:
    m_start = text_base.index("زيد")
    b_start = text_base.index("أسد")
    a_start = text_base.index("ك")
    return RhetoricalLocus(
        locus_id="loc_1",
        context_sufficiency="SELF_CONTAINED",
        locus_slices=[
            BaseSlice(
                unit_id=unit_id,
                start=m_start,
                end=len(text_base),
                text=text_base[m_start:],
                granularity="PHRASE",
            )
        ],
        analyses=[
            CandidateAnalysis(
                rank=1,
                frame=TashbihFrame(
                    scope="MUFRAD",
                    pairing_topology="SINGLE",
                    adat_pos="HARF",
                    pairings=[
                        TashbihPair(
                            pair_id="p1",
                            mushabbah=RhetoricalArgument(
                                realization="SURFACE",
                                extent_slices=[
                                    BaseSlice(
                                        unit_id=unit_id,
                                        start=m_start,
                                        end=m_start + len("زيد"),
                                        text="زيد",
                                        granularity="WORD",
                                    )
                                ],
                            ),
                            mushabbah_bihi=RhetoricalArgument(
                                realization="SURFACE",
                                extent_slices=[
                                    BaseSlice(
                                        unit_id=unit_id,
                                        start=b_start,
                                        end=b_start + len("أسد"),
                                        text="أسد",
                                        granularity="SUBWORD_STEM",
                                    )
                                ],
                            ),
                            pair_adat=RhetoricalArgument(
                                realization="SURFACE",
                                extent_slices=[
                                    BaseSlice(
                                        unit_id=unit_id,
                                        start=a_start,
                                        end=a_start + 1,
                                        text="ك",
                                        granularity="SUBWORD_PROCLITIC",
                                    )
                                ],
                            ),
                        )
                    ],
                ),
            )
        ],
    )


def test_pending_rights_blocked_from_commercial_core(tmp_path: Path) -> None:
    # 1. Compiler commercial_release=True quarantines pending-rights / calibration-only provenance
    for bad_prov in (
        "Archive-2024 | rights-pending",
        "Unknown-Corpus | pending_clearance",
        "Hindawi-2019-PD | INTERNAL_CALIBRATION_ONLY | RELEASE_CLEARANCE_PENDING",
    ):
        cand_pending_prov = {
            "input_schema_version": INPUT_CONTRACT_VERSION,
            "candidate_id": "cand_pending_prov",
            "review_status": "APPROVED",
            "confirmed_literal_negative": True,
            "source": {
                "doc_work_id": "test_pending",
                "split_cluster_id": "cl_pending",
                "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
                "license_tier": "COMMERCIAL_CORE",
                "license_spdx": "CC-BY-4.0",
                "source_provenance": bad_prov,
                "text_register": "CLASSICAL_PROSE",
            },
            "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "جاء زيد"}],
            "target_unit_id": "u0",
            "interpretations": [],
            "field_evidence": [
                {"field_path": "confirmed_literal_negative", "status": "SOURCE_EXPLICIT"}
            ],
        }
        out_rel = compile_candidate(cand_pending_prov, commercial_release=True)
        assert out_rel.outcome == "QUARANTINED"
        assert any("Pending-rights" in r for r in out_rel.quarantine["reasons"])

    # 2. Compiler commercial_release=True quarantines DISPUTED/UNSPECIFIED rights/license evidence
    cand_unverified_license = {
        "input_schema_version": INPUT_CONTRACT_VERSION,
        "candidate_id": "cand_unverified_lic",
        "review_status": "APPROVED",
        "confirmed_literal_negative": True,
        "source": {
            "doc_work_id": "test_pending",
            "split_cluster_id": "cl_pending",
            "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
            "license_tier": "COMMERCIAL_CORE",
            "license_spdx": "CC-BY-4.0",
            "source_provenance": "Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf",
            "text_register": "CLASSICAL_PROSE",
        },
        "units": [{"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "جاء زيد"}],
        "target_unit_id": "u0",
        "interpretations": [],
        "field_evidence": [
            {"field_path": "confirmed_literal_negative", "status": "SOURCE_EXPLICIT"},
            {"field_path": "source.license_tier", "status": "DISPUTED"},
        ],
    }
    out2 = compile_candidate(cand_unverified_license, commercial_release=True)
    assert out2.outcome == "QUARANTINED"
    assert any("rights/license" in r for r in out2.quarantine["reasons"])

    # 3. Store validator with expected_license_tier="COMMERCIAL_CORE" rejects pending-rights records
    u0 = _make_unit("u0", 0, "جاء زيد")
    pid = compute_passage_id("test_pending_store", "CLASSICAL_PROSE", [u0])
    passage = PassageRecord(
        passage_id=pid,
        doc_work_id="test_pending_store",
        split_cluster_id="cl_pending",
        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Hindawi-2019-PD | INTERNAL_CALIBRATION_ONLY | RELEASE_CLEARANCE_PENDING",
        text_register="CLASSICAL_PROSE",
        units=[u0],
    )
    ann = UnitAnnotationRecord(
        annotation_id=f"ann_{pid}_u0",
        passage_id=pid,
        target_unit_id="u0",
        interpretations=[UnitInterpretation(interpretation_rank=1, loci=[])],
    )
    p_path = tmp_path / "passages.jsonl"
    a_path = tmp_path / "annotations.jsonl"
    p_path.write_text(passage.model_dump_json(exclude_none=True) + "\n", encoding="utf-8")
    a_path.write_text(ann.model_dump_json(exclude_none=True) + "\n", encoding="utf-8")
    rep = validate_store(
        p_path, a_path, lexicon_path=None, expected_license_tier="COMMERCIAL_CORE"
    )
    assert not rep.is_valid
    assert any("Pending-rights" in iss.message_en for iss in rep.issues)


def test_store_validator_alternative_positive_not_counted_as_literal(tmp_path: Path) -> None:
    u0 = _make_unit("u0", 0, "زيدٌ كالأسد")
    pid = compute_passage_id("test_alt_pos", "CLASSICAL_PROSE", [u0])
    passage = PassageRecord(
        passage_id=pid,
        doc_work_id="test_alt_pos",
        split_cluster_id="cl_alt",
        stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf",
        text_register="CLASSICAL_PROSE",
        units=[u0],
    )
    ann = UnitAnnotationRecord(
        annotation_id=f"ann_{pid}_u0",
        passage_id=pid,
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                interpretation_note_ar="قراءة حرفية مرجوحة",
                loci=[],
            ),
            UnitInterpretation(
                interpretation_rank=2,
                interpretation_note_ar="قراءة تشبيهية بديلة",
                loci=[_make_tashbih_locus("u0", u0.text_base)],
            ),
        ],
    )
    p_path = tmp_path / "passages.jsonl"
    a_path = tmp_path / "annotations.jsonl"
    p_path.write_text(passage.model_dump_json(exclude_none=True) + "\n", encoding="utf-8")
    a_path.write_text(ann.model_dump_json(exclude_none=True) + "\n", encoding="utf-8")

    report = validate_store(p_path, a_path, lexicon_path=None, require_non_empty=True)
    assert report.is_valid
    assert report.figurative_unit_count == 1
    assert report.literal_unit_count == 0


def test_reviewer_partial_unlabeled_sidecar_matching_and_non_negative_classification(
    tmp_path: Path,
) -> None:
    u0 = _make_unit("u0", 0, "زيدٌ كالأسد")
    u1 = _make_unit("u1", 1, "خالدٌ كالبحر")
    u2 = _make_unit("u2", 2, "سافرَ المسافرُ صباحاً")
    pid = compute_passage_id("test_reviewer_fix", "CLASSICAL_PROSE", [u0, u1, u2])
    passage = PassageRecord(
        passage_id=pid,
        doc_work_id="test_reviewer_fix",
        split_cluster_id="cl_rev",
        stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
        license_tier="COMMERCIAL_CORE",
        license_spdx="Public-Domain",
        source_provenance="Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf",
        text_register="CLASSICAL_PROSE",
        units=[u0, u1, u2],
    )

    # u0: alternative-positive (interp 1 empty, interp 2 has Tashbih locus)
    ann_u0 = UnitAnnotationRecord(
        annotation_id=f"ann_{pid}_u0",
        passage_id=pid,
        target_unit_id="u0",
        interpretations=[
            UnitInterpretation(
                interpretation_rank=1,
                interpretation_note_ar="قراءة حرفية مرجوحة",
                loci=[],
            ),
            UnitInterpretation(
                interpretation_rank=2,
                interpretation_note_ar="قراءة تشبيهية بديلة",
                loci=[_make_tashbih_locus("u0", u0.text_base)],
            ),
        ],
    )
    # u1: empty loci + unresolved sidecar (must NOT be classified as literal negative)
    ann_u1 = UnitAnnotationRecord(
        annotation_id=f"ann_{pid}_u1",
        passage_id=pid,
        target_unit_id="u1",
        interpretations=[UnitInterpretation(interpretation_rank=1, loci=[])],
    )
    # u2: unlabeled unit inside partially annotated passage

    sidecars = [
        {
            "sidecar_version": "bayan-evidence-sidecar/v1",
            "compiler_version": "bayan-compiler/1.0.0",
            "candidate_id": "cand_u0_sidecar",
            "outcome": "ACCEPTED",
            "compiled_passage_id": pid,
            "compiled_annotation_id": ann_u0.annotation_id,
            "target_unit_id": "u0",
            "source_references": {},
            "field_evidence": [],
            "mechanical_defaults": [],
            "warnings": [],
            "unresolved_fields": [],
        },
        {
            "sidecar_version": "bayan-evidence-sidecar/v1",
            "compiler_version": "bayan-compiler/1.0.0",
            "candidate_id": "cand_u1_sidecar",
            "outcome": "ACCEPTED",
            "compiled_passage_id": pid,
            "compiled_annotation_id": ann_u1.annotation_id,
            "target_unit_id": "u1",
            "source_references": {},
            "field_evidence": [],
            "mechanical_defaults": [],
            "warnings": [],
            "unresolved_fields": ["interpretations[0].loci[0]"],
        },
    ]

    p_path = tmp_path / "passages.jsonl"
    a_path = tmp_path / "annotations.jsonl"
    s_path = tmp_path / "evidence_sidecars.jsonl"
    p_path.write_text(passage.model_dump_json(exclude_none=True) + "\n", encoding="utf-8")
    a_path.write_text(
        ann_u0.model_dump_json(exclude_none=True)
        + "\n"
        + ann_u1.model_dump_json(exclude_none=True)
        + "\n",
        encoding="utf-8",
    )
    s_path.write_text(
        "\n".join(json.dumps(s, ensure_ascii=False) for s in sidecars) + "\n",
        encoding="utf-8",
    )

    server = launch_reviewer.build_server(
        host="127.0.0.1",
        port=0,
        passages_path=p_path,
        annotations_path=a_path,
        sidecars_path=s_path,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.wait_for_selector("#recordList .rec-item")

            summary = page.evaluate(
                """() => state.records.map(r => ({
                    key: r.key,
                    targetUnitId: r.targetUnitId,
                    recordKind: r.recordKind,
                    isHardNeg: r.isHardNeg,
                    isUnlabeled: r.isUnlabeled,
                    sidecarCand: r.sidecar ? r.sidecar.candidate_id : null
                }))"""
            )
            assert len(summary) == 3
            by_key = {row["key"]: row for row in summary}

            # u0: alternative-positive -> FIGURATIVE, not hard negative, matched to cand_u0_sidecar
            assert by_key[ann_u0.annotation_id]["recordKind"] == "FIGURATIVE"
            assert by_key[ann_u0.annotation_id]["isHardNeg"] is False
            assert by_key[ann_u0.annotation_id]["sidecarCand"] == "cand_u0_sidecar"

            # u1: unresolved sidecar -> UNRESOLVED, not hard negative, matched to cand_u1_sidecar
            assert by_key[ann_u1.annotation_id]["recordKind"] == "UNRESOLVED"
            assert by_key[ann_u1.annotation_id]["isHardNeg"] is False
            assert by_key[ann_u1.annotation_id]["sidecarCand"] == "cand_u1_sidecar"

            # u2: unlabeled unit inside partially annotated passage -> UNLABELED, no sidecar
            u2_key = f"psg_only__{pid}__u2"
            assert by_key[u2_key]["recordKind"] == "UNLABELED"
            assert by_key[u2_key]["isUnlabeled"] is True
            assert by_key[u2_key]["isHardNeg"] is False
            assert by_key[u2_key]["targetUnitId"] == "u2"
            assert by_key[u2_key]["sidecarCand"] is None

            browser.close()
    finally:
        server.shutdown()
        server.server_close()
