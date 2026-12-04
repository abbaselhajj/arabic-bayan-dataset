"""Regression tests for BAYAN-017A v0.7.1 repair, Task F sidecar, and Wave 001 staging."""

import json
from pathlib import Path
import zipfile

import jsonschema
import pytest


def test_bayan_017a_v071_and_wave001_outputs():
    a_dir = Path(__file__).resolve().parents[1] / "_inbox_from_task/BAYAN-017A"
    if not (a_dir / "BAYAN_internal_research_v0.7.1.zip").exists():
        pytest.skip("BAYAN-017A output directory not generated in this environment")

    rep = json.loads((a_dir / "engineering_repair_validation.json").read_text(encoding="utf-8"))
    assert rep["dev_exp_in_train"] == 0
    assert rep["dev_exp_in_dev"] == 103
    assert rep["primary_families"] == {
        "ISTIARA": 556,
        "TASHBIH": 253,
        "KINAYA": 184,
        "MAJAZ_MURSAL": 89,
        "MAJAZ_AQLI": 87,
    }

    inv_lines = [json.loads(l) for l in (a_dir / "full_corpus_enrichment_inventory.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(inv_lines) == 1684
    assert len({r["candidate_id"] for r in inv_lines}) == 1684

    schema = json.loads((a_dir / "interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    val = jsonschema.Draft202012Validator(schema)
    protos = [json.loads(l) for l in (a_dir / "task_f_structural_prototype.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(protos) == 10
    for p in protos:
        assert not list(val.iter_errors(p))
        assert p["readiness_status"]["task_f_training_eligible"] is False

    # Verify Wave 001 blind packages contain zero protected eval/dev records and zero answer keys
    inv_by_cid = {r["candidate_id"]: r for r in inv_lines}
    assign = [json.loads(l) for l in (a_dir / "private_enrichment_assignment_manifest.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(assign) == 100
    for a in assign:
        assert inv_by_cid[a["candidate_id"]]["protection_status"] == "ORDINARY_ENRICHMENT_STREAM"

    with zipfile.ZipFile(a_dir / "enrichment_wave_001_blind_inputs.zip", "r") as zf:
        names = set(zf.namelist())
        assert "enrichment_group_a_blind_pkg_01.jsonl" in names
        assert "enrichment_group_b_blind_pkg_04.jsonl" in names
        assert "enrichment_group_a_comparison_pkg_01.jsonl" not in names
        assert "scripts/compile_candidates.py" in names
