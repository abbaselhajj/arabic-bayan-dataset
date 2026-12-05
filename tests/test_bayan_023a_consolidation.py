"""Regression tests for BAYAN-023A cumulative consolidation (v0.9.0-rc1)."""
import json
from pathlib import Path
import jsonschema
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SNAP_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "12381782-9da4-4433-82d9-98e93bb5eefb/scratch/output/BAYAN-023A/BAYAN_internal_enriched_v0.9.0-rc1"
)


def _load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023A output snapshot not present")
def test_023a_store_validation_and_zero_leakage():
    rep = json.loads((SNAP_DIR / "cumulative_validation_report.json").read_text(encoding="utf-8"))
    assert len(rep["store_validation"].get("issues", [])) == 0
    assert rep["counts"]["compiled_passages"] == 1896
    assert rep["counts"]["compiled_annotations"] == 1945
    assert rep["leakage_analysis"]["anti_leakage_eval_passage_overlap"] == 0
    assert rep["leakage_analysis"]["anti_leakage_eval_lg_overlap"] == 0
    assert rep["leakage_analysis"]["protected_eval_preserved_zero_drift"] is True


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023A output snapshot not present")
def test_023a_protected_eval_separation_and_lg0075():
    prot_revs = _load_jsonl(SNAP_DIR / "protected_eval_maintenance_revisions.jsonl")
    assert len(prot_revs) == 290
    elig = _load_jsonl(SNAP_DIR / "task_specific_eligibility_manifest.jsonl")
    lg0075 = [e for e in elig if e.get("candidate_id") == "BAYAN-014B-P03-13"]
    assert len(lg0075) == 1
    assert lg0075[0]["tasks_1_to_5_training_eligible"] is False
    assert lg0075[0]["task_f_training_eligible"] is False


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023A output snapshot not present")
def test_023a_non_abbreviated_component_displays():
    for r in _load_jsonl(SNAP_DIR / "bayan_complete.jsonl"):
        if r.get("candidate_id") == "BAYAN-014B-P01-21":
            displays = [
                an["components"]["qarina"]["full_expression_display"]
                for loc in r["component_display_representations"]
                for an in loc["analyses"]
                if "qarina" in an["components"]
            ]
            assert displays
            for d in displays:
                assert "…" not in d
                assert "..." not in d
            assert "هذه الحجج إلى النتيجة" in displays
            return
    pytest.fail("BAYAN-014B-P01-21 not found in bayan_complete.jsonl")


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023A output snapshot not present")
def test_023a_sidecars_schema_valid():
    schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    val = jsonschema.Draft202012Validator(schema)
    for fn in ("interpretation_sidecars_waves006_014.jsonl", "interpretation_sidecars_protected_eval.jsonl"):
        for sc in _load_jsonl(SNAP_DIR / fn):
            sc.pop("original_sidecar_passage_id", None)
            errs = list(val.iter_errors(sc))
            assert not errs, f"{fn} {sc.get('candidate_id')}: {errs[0].message}"


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023A output snapshot not present")
def test_023a_task_f_exports_no_leakage():
    tf_train = _load_jsonl(SNAP_DIR / "exports/task_f/task_f_training_eligible_export.jsonl")
    assert len(tf_train) >= 1300
    for row in tf_train[:50]:
        assert row["readiness_status"]["task_f_training_eligible"] is True
        assert "expected_families" not in row["F1_end_to_end"]
        assert "locus_slices" not in row["F1_end_to_end"]
        assert "expected_families" not in row["F2_provided_locus"]


def test_reviewer_html_has_full_expression_helper():
    html = (REPO_ROOT / "tools/reviewer/bayan_bgrg_reviewer.html").read_text(encoding="utf-8")
    assert "renderFullExpressionForSlices" in html
