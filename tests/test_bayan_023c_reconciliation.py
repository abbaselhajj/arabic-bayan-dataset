"""Regression tests for BAYAN-023C targeted reconciliation and specialist routing (v0.9.0-rc1-r2)."""
import json
from pathlib import Path
import pytest

SNAP_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "12381782-9da4-4433-82d9-98e93bb5eefb/scratch/output/BAYAN-023C/BAYAN_internal_enriched_v0.9.0-rc1-r2"
)


def _load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023C output snapshot not present")
def test_023c_unified_and_store_validity():
    rep = json.loads((SNAP_DIR / "cumulative_validation_report.json").read_text(encoding="utf-8"))
    assert len(rep["store_validation"].get("issues", [])) == 0
    assert rep["counts"]["bayan_complete_records"] == 1945
    assert rep["counts"]["restricted_external_research_store"] == 180
    assert rep["counts"]["tasks_1_to_5_eligible_eval_counts"]["task1_figurative_vs_literal.jsonl"] == 288


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023C output snapshot not present")
def test_023c_task_f_canonical_vs_restricted_separation():
    can = _load_jsonl(SNAP_DIR / "exports/task_f/task_f_canonical_training_export.jsonl")
    restr = _load_jsonl(SNAP_DIR / "exports/task_f/task_f_restricted_external_research_export.jsonl")
    assert len(can) >= 1180
    assert len(restr) >= 120
    for r in can:
        assert r["store_layer"] == "canonical_store"
    for r in restr:
        assert r["store_layer"] == "restricted_external_research_store"
        assert r["commercial_release_eligible"] is False


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023C output snapshot not present")
def test_023c_specialist_package_cleanliness():
    spec = _load_jsonl(SNAP_DIR / "bounded_specialist_adjudication_package.jsonl")
    assert len(spec) > 0
    for s in spec:
        assert s["model_family_provenance"] != "Unknown"
        assert len(s["excluded_model_families"]) >= 1
        assert len(s["competing_analyses"]) >= 2
        assert s["disputed_fields"] != ["source.license_tier"]
        assert "source.license_tier" not in s["disputed_fields"]
