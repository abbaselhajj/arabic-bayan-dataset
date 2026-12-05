"""Regression tests for BAYAN-019E bounded rc4 integration delta and export consistency."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from run_bayan_019e_delta import (  # noqa: E402
    CAT_DOCUMENTARY,
    CAT_LINGUISTIC,
    CAT_MECHANICAL,
    CAT_REPRESENTATIONAL,
    OUT_DIR_DEFAULT,
    _build_task_f_views_019e,
    _classify_blocker,
)


def _load_jsonl(path: Path):
    return [json.loads(ln) for ln in path.open("r", encoding="utf-8") if ln.strip()]


def test_blocker_routing_classification():
    cat, doc_only = _classify_blocker(
        ["review_status='UNRESOLVED'", "Candidate has unresolved_fields: ['source.license_tier']"],
        unresolved_fields=["source.license_tier"],
    )
    assert cat == CAT_DOCUMENTARY
    assert doc_only is True

    cat2, doc_only2 = _classify_blocker(
        ["Nonexistent field 'scope' in field_evidence path 'interpretations[0].loci[0].analyses[0].frame.scope'"],
        unresolved_fields=[],
    )
    assert cat2 == CAT_MECHANICAL
    assert doc_only2 is False

    cat3, doc_only3 = _classify_blocker(["HOLD_PENDING_SPECIALIST_ADJUDICATION"], unresolved_fields=[])
    assert cat3 == CAT_LINGUISTIC
    assert doc_only3 is False

    cat4, doc_only4 = _classify_blocker(
        ["CONTEXT_DEPENDENT TashbihFrame cannot be faithfully represented in BGRG v2.1-Core"],
        unresolved_fields=[],
    )
    assert cat4 == CAT_REPRESENTATIONAL
    assert doc_only4 is False


def test_task_f_derived_readiness_consistency():
    passage = {
        "passage_id": "psg_x",
        "units": [{"unit_id": "u0", "unit_index": 0, "text_display": "العلم نور", "text_base": "العلم نور"}],
    }
    ann = {"annotation_id": "ann_x", "target_unit_id": "u0", "interpretations": []}
    sidecar = {
        "candidate_id": "cand_x",
        "readiness_status": {"completeness": "COMPREHENSIVE", "review": "NOT_REVIEWED", "task_f_training_eligible": False},
        "passage_interpretation": {"overall_rhetorical_interpretation_ar": "تشبيه بليغ."},
        "locus_interpretations": [],
    }
    view = _build_task_f_views_019e(
        passage,
        ann,
        sidecar,
        partition="natural",
        disposition="ACCEPTED_INTERNAL_RESEARCH_SILVER",
        commercial_release_eligible=True,
        admission_pool="internal_canonical",
        task_f_training_eligible=True,
    )
    assert view["readiness_status"]["task_f_training_eligible"] is True
    assert view["original_readiness_status"]["task_f_training_eligible"] is False
    assert sidecar["readiness_status"]["task_f_training_eligible"] is False


def test_019e_outputs_integrity():
    if not (OUT_DIR_DEFAULT / "cumulative_validation_report.json").exists():
        pytest.skip("BAYAN-019E output not generated in this environment")
    report = json.loads((OUT_DIR_DEFAULT / "cumulative_validation_report.json").read_text(encoding="utf-8"))
    assert report["store_validation"]["is_valid"] is True
    assert report["counts"]["protected_eval_preserved_zero_drift"] is True
    assert report["counts"]["anti_leakage_eval_passage_overlap"] == 0
    assert report["counts"]["anti_leakage_eval_lg_overlap"] == 0
    assert report["delta_summary"]["018F_integration"]["integrated"] == 32
    assert "BAYAN-014B-P03-13" in report["delta_summary"]["defect_a_lg_overlap_excluded_from_train"]
    assert report["delta_summary"]["defect_b_task_f_reconciled_to_internal_silver_count"] == 30

    snap_dir = OUT_DIR_DEFAULT / "BAYAN_internal_enriched_v0.8.0-rc4-r1"
    elig_rows = _load_jsonl(OUT_DIR_DEFAULT / "task_specific_eligibility_manifest.jsonl")
    elig_by_ann = {r["annotation_id"]: r for r in elig_rows}

    # Defect A: BAYAN-014B-P03-13 preserved in manifest as EVALUATION_PROTECTED, excluded from train & eval
    p03_13 = next(r for r in elig_rows if r.get("candidate_id") == "BAYAN-014B-P03-13")
    assert p03_13["tasks_1_to_5_disposition"] == "EVALUATION_PROTECTED"
    assert p03_13["tasks_1_to_5_training_eligible"] is False
    assert p03_13["tasks_1_to_5_eval_eligible"] is False

    train_t1 = _load_jsonl(snap_dir / "exports/eligible_train/task1_figurative_vs_literal.jsonl")
    eval_t1 = _load_jsonl(snap_dir / "exports/eligible_eval/task1_figurative_vs_literal.jsonl")
    assert all(r["candidate_id"] != "BAYAN-014B-P03-13" for r in train_t1)
    assert all(r["candidate_id"] != "BAYAN-014B-P03-13" for r in eval_t1)
    assert len({r["passage_id"] for r in train_t1} & {r["passage_id"] for r in eval_t1}) == 0
    assert len({r["leakage_group_id"] for r in train_t1} & {r["leakage_group_id"] for r in eval_t1}) == 0

    # Defect B & C: Task F training export consistency
    tf_rows = _load_jsonl(snap_dir / "exports/task_f/task_f_training_eligible_export.jsonl")
    assert len(tf_rows) == report["counts"]["task_f_training_eligible"]
    assert all((r.get("readiness_status") or {}).get("task_f_training_eligible") is True for r in tf_rows)
    for r in tf_rows:
        if r["eligibility_disposition"] == "INDEPENDENTLY_REVIEWED_SILVER":
            assert (r.get("readiness_status") or {}).get("review") in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
        assert elig_by_ann[r["annotation_id"]]["leakage_group_id"] not in {e["leakage_group_id"] for e in eval_t1}

    # Specialist packages exclude historical annotators
    spec = _load_jsonl(OUT_DIR_DEFAULT / "bounded_specialist_adjudication_package.jsonl")
    assert len(spec) > 0
    assert all(s["requires_independent_third_party_adjudicator"] is True for s in spec)
