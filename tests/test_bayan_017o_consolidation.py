"""Regression tests for BAYAN-017O Wave 001 closure consolidation and v0.8.0-rc2."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import zipfile

import jsonschema
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.consolidation import sha256_file  # noqa: E402
from run_bayan_017o_consolidation import (  # noqa: E402
    DATASET_VERSION,
    OUT_DIR_DEFAULT,
    WORK_INPUTS_DEFAULT,
    _task_f_promotion_blocker,
    verify_enr_w002_036_malfuf_limitation,
)


def _load_jsonl(path: Path):
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_enr_w002_036_malfuf_is_genuine_representational_limitation():
    probe = verify_enr_w002_036_malfuf_limitation()
    assert probe["enrichment_target_id"] == "enr_w002_036"
    assert probe["genuine_representational_limitation"] is True
    assert probe["topology_probe_results"]["MALFUF"]["accepted"] is False
    assert "MALFUF requires all Mushabbah spans to precede all Mushabbah_bihi spans" in probe["topology_probe_results"]["MALFUF"]["error"]
    assert probe["topology_probe_results"]["MAFRUQ"]["accepted"] is True
    assert "تشبيه ملفوف" in probe["mafruq_vacuous_pass_note"]
    assert probe["topology_probe_results"]["SINGLE"]["accepted"] is False
    assert probe["wave002_integrated_in_rc2"] is False

    backlog = _load_jsonl(REPO_ROOT / "docs" / "bayan_017o" / "architectural_regression_backlog.jsonl")
    w2_entry = next(r for r in backlog if r["enrichment_target_id"] == "enr_w002_036")
    assert w2_entry["assessment_verdict"] == "CONFIRMED_GENUINE_REPRESENTATIONAL_LIMITATION"
    assert w2_entry["integrated_in_rc2"] is False
    assert w2_entry["linguistic_classification_settled"] is False


def test_task_f_promotion_gate_rejects_readiness_strings_without_independent_review():
    assert _task_f_promotion_blocker(
        is_protected=False,
        eligible_canon=True,
        enr_state="CANONICALLY_INTEGRATED",
        term_ok=True,
        comp_ok=True,
        tf_completeness="COMPREHENSIVE",
        tf_review="ADJUDICATED",
        tf_evidence="SOURCE_SUPPORTED",
        cand_review_status="APPROVED",
        has_open_context_proposal=False,
        indep_verified_for_task_f=False,
    ) == "INDEPENDENT_SECOND_REVIEW_NOT_COMPLETED_FOR_TASK_F"

    assert _task_f_promotion_blocker(
        is_protected=False,
        eligible_canon=True,
        enr_state="CANONICALLY_INTEGRATED",
        term_ok=True,
        comp_ok=True,
        tf_completeness="COMPREHENSIVE_DRAFT",
        tf_review="INDEPENDENTLY_REVIEWED",
        tf_evidence="SOURCE_SUPPORTED",
        cand_review_status="APPROVED",
        has_open_context_proposal=False,
        indep_verified_for_task_f=True,
    ) == "INCOMPLETE_READINESS (COMPREHENSIVE_DRAFT)"

    assert _task_f_promotion_blocker(
        is_protected=False,
        eligible_canon=True,
        enr_state="CANONICALLY_INTEGRATED",
        term_ok=True,
        comp_ok=True,
        tf_completeness="COMPREHENSIVE",
        tf_review="ADJUDICATED",
        tf_evidence="PARTIALLY_SOURCE_SUPPORTED",
        cand_review_status="APPROVED",
        has_open_context_proposal=True,
        indep_verified_for_task_f=True,
    ) == "OPEN_SOURCE_OR_TEXT_VARIANT_PROPOSAL"


@pytest.mark.skipif(not (OUT_DIR_DEFAULT / f"{DATASET_VERSION}.zip").is_file(), reason="017O consolidation outputs not present")
def test_v080_rc2_counts_dispositions_and_sha256():
    rc2_zip = OUT_DIR_DEFAULT / f"{DATASET_VERSION}.zip"
    v071_zip = WORK_INPUTS_DEFAULT / "017A" / "BAYAN_internal_research_v0.7.1.zip"

    summary = json.loads((OUT_DIR_DEFAULT / "wave001_closure_disposition_summary.json").read_text(encoding="utf-8"))
    val_rep = json.loads((OUT_DIR_DEFAULT / "cumulative_validation_report.json").read_text(encoding="utf-8"))
    compat = json.loads((OUT_DIR_DEFAULT / "architectural_compatibility_report.json").read_text(encoding="utf-8"))

    assert summary["wave001_total"] == 100
    assert summary["wave001_canonically_integrated"] == 83
    assert summary["wave001_strict_approved_accepted"] == 6
    assert summary["wave001_diagnostic_enriched_accepted"] == 77
    assert summary["wave001_restricted_or_held"] == 17
    assert summary["wave001_enrichment_state_counts"] == {
        "CANONICALLY_INTEGRATED": 83,
        "RIGHTS_OR_PROVENANCE_HOLD": 6,
        "SCHEMA_LIMITATION": 6,
        "UNRESOLVED": 4,
        "DIAGNOSTIC_ONLY": 1,
    }
    assert summary["wave002_integrated_count"] == 0
    assert summary["wave002_staged_untouched_count"] == 100
    assert "enr_w001_010" in summary["transitions_rc1_to_rc2"]["downgraded_from_rc1_due_to_017l_license_hold"]
    assert summary["transitions_rc1_to_rc2"]["remains_diagnostic_pending_independence_review"] == ["enr_w001_033"]

    assert val_rep["archival_preservation_complete"] is True
    assert val_rep["evaluation_isolation"]["protected_eval_count"] == 507
    assert val_rep["evaluation_isolation"]["holdout_drift_count"] == 0
    assert val_rep["evaluation_isolation"]["dev_drift_count"] == 0
    assert val_rep["evaluation_isolation"]["eval_in_train_count"] == 0
    assert val_rep["eligibility_counts"]["task_f_training_eligible"] == 0
    assert val_rep["sidecar_schema_errors"] == 0

    assert compat["v21_core_validation"]["is_valid"] is True
    assert compat["v21_core_validation"]["issues_count"] == 0
    assert compat["v22_exp_lossless_migration_test"]["is_valid"] is True
    assert compat["v22_exp_lossless_migration_test"]["passage_id_invariance_100_pct"] is True
    assert compat["wave002_036_architectural_regression_probe"]["genuine_representational_limitation"] is True

    # Verify archive structure, v0.7.1 archival preservation, and independent eval immutability
    with zipfile.ZipFile(v071_zip, "r") as z0, zipfile.ZipFile(rc2_zip, "r") as z2:
        f0 = {n.split("/", 1)[1] for n in z0.namelist() if "/" in n and not n.endswith("/")}
        f2 = {n.split("/", 1)[1] for n in z2.namelist() if "/" in n and not n.endswith("/")}
        assert not (f0 - f2)

        indep0 = [json.loads(l) for l in z0.read("BAYAN_internal_research_v0.7.1/independent_evaluation_candidates.jsonl").decode("utf-8").splitlines() if l.strip()]
        indep2 = [json.loads(l) for l in z2.read(f"{DATASET_VERSION}/independent_evaluation_candidates.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert len(indep0) == 50 and indep0 == indep2

        sidecars = [json.loads(l) for l in z2.read(f"{DATASET_VERSION}/interpretation_sidecars_wave001.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert len(sidecars) == 100
        schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
        for sc in sidecars:
            jsonschema.validate(instance=sc, schema=schema)

    # Verify SHA256SUMS.sha256 integrity
    sha_lines = (OUT_DIR_DEFAULT / "SHA256SUMS.sha256").read_text(encoding="utf-8").splitlines()
    for ln in sha_lines:
        if not ln.strip():
            continue
        expected_hash, fname = ln.split("  ", 1)
        assert sha256_file(OUT_DIR_DEFAULT / fname) == expected_hash
