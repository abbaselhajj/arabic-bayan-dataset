"""Regression tests for BAYAN-017D Wave 001 assessment and adjudication packages."""

import json
from pathlib import Path

import pytest


def test_bayan_017d_assessment_and_adjudication_outputs():
    d_dir = Path(__file__).resolve().parents[1] / "_inbox_from_task/BAYAN-017D"
    if not (d_dir / "wave_001_assessment_summary.json").exists():
        pytest.skip("BAYAN-017D output directory not generated in this environment")

    summary = json.loads((d_dir / "wave_001_assessment_summary.json").read_text(encoding="utf-8"))
    val = summary["validation"]
    assert val["wave_001_targets_covered"] == 100
    assert val["neon_017b"]["stage1_diagnostic_accepted"] == 50
    assert val["neon_017b"]["stage2_diagnostic_accepted"] == 50
    assert val["sol_017c"]["stage1_diagnostic_accepted"] == 49
    assert val["sol_017c"]["stage2_diagnostic_accepted"] == 31
    assert val["sidecar_locus_ref_mismatches"] == 0
    assert summary["new_dataset_version_published"] is False

    prog = [json.loads(l) for l in (d_dir / "updated_enrichment_progress_ledger.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(prog) == 1684
    assert len({r["candidate_id"] for r in prog}) == 1684

    neon_pkg = [json.loads(l) for l in (d_dir / "neon_adjudication_package.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    sol_pkg = [json.loads(l) for l in (d_dir / "sol_adjudication_package.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(neon_pkg) + len(sol_pkg) == summary["adjudication_total"]
    for item in neon_pkg:
        assert item["assigned_cross_adjudicator"] == "Neon"
        assert item["original_reviewer"] == "Sol"
    for item in sol_pkg:
        assert item["assigned_cross_adjudicator"] == "Sol"
        assert item["original_reviewer"] == "Neon"
