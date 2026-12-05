"""Regression tests for BAYAN-023B bounded corrections (v0.9.0-rc1-r1)."""
import json
from pathlib import Path
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from run_bayan_019a_consolidation import _sidecar_is_complete_for_task_f

SNAP_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "12381782-9da4-4433-82d9-98e93bb5eefb/scratch/output/BAYAN-023B/BAYAN_internal_enriched_v0.9.0-rc1-r1"
)


def _load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_boolean_tuple_truthiness_guard():
    """Ensure (False, reason) tuple from _sidecar_is_complete_for_task_f cannot become truthy."""
    sc = {
        "readiness_status": {"completeness": "COMPREHENSIVE", "review": "ADJUDICATION_REQUIRED"},
        "passage_interpretation": {"overall_rhetorical_interpretation_ar": "نص"},
        "locus_interpretations": [],
    }
    ann = {"interpretations": []}
    res = _sidecar_is_complete_for_task_f(sc, ann)
    assert isinstance(res, tuple)
    ok, blocker = res
    assert ok is False and isinstance(ok, bool)
    assert blocker == "SIDECAR_ADJUDICATION_REQUIRED"


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023B output snapshot not present")
def test_023b_external_license_restoration_and_restricted_store():
    restr = _load_jsonl(SNAP_DIR / "restricted_external_research_store.jsonl")
    assert len(restr) == 180
    for r in restr:
        assert r["passage"]["license_tier"] == "UNVERIFIED_EXTERNAL_STAGING"
        assert r["passage"]["license_spdx"] == "UNVERIFIED"
        assert r["eligibility"]["commercial_release_eligible"] is False


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023B output snapshot not present")
def test_023b_all_eligibility_booleans_strict():
    elig = _load_jsonl(SNAP_DIR / "task_specific_eligibility_manifest.jsonl")
    assert len(elig) == 1945
    for e in elig:
        assert isinstance(e["task_f_training_eligible"], bool)
        assert isinstance(e["tasks_1_to_5_training_eligible"], bool)
        assert isinstance(e["tasks_1_to_5_eval_eligible"], bool)
        assert isinstance(e["task_f_diagnostic_usable"], bool)


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023B output snapshot not present")
def test_023b_sidecar_identity_and_review_provenance_consistency():
    tf_train = _load_jsonl(SNAP_DIR / "exports/task_f/task_f_training_eligible_export.jsonl")
    elig_by_aid = {e["annotation_id"]: e for e in _load_jsonl(SNAP_DIR / "task_specific_eligibility_manifest.jsonl")}
    for r in tf_train:
        assert r["readiness_status"]["task_f_training_eligible"] is True
        orig_rev = (r.get("original_readiness_status") or {}).get("review")
        wave = elig_by_aid[r["annotation_id"]]["wave"]
        if orig_rev in ("ADJUDICATION_REQUIRED", "UNRESOLVED"):
            assert wave == "wave002_017w_adjudicated"
            assert r["eligibility_disposition"] == "ACCEPTED_INTERNAL_RESEARCH_SILVER"

    for r in _load_jsonl(SNAP_DIR / "bayan_complete.jsonl"):
        sc = r.get("arabic_interpretation_sidecar")
        if sc and r["eligibility"].get("task_f_training_eligible"):
            assert sc["annotation_id"] == r["annotation_id"]


@pytest.mark.skipif(not SNAP_DIR.exists(), reason="BAYAN-023B output snapshot not present")
def test_023b_cleaned_specialist_package():
    spec = _load_jsonl(SNAP_DIR / "bounded_specialist_adjudication_package.jsonl")
    assert len(spec) > 0
    for s in spec:
        assert s["model_family_provenance"]
        assert "disputed_fields" in s and s["disputed_fields"]
        assert "competing_analyses" in s
        if s["model_family_provenance"] != "Unknown":
            assert s["model_family_provenance"] in s["excluded_model_families"]


def test_023b_offline_reviewer_supports_single_bundle():
    html = (REPO_ROOT / "tools/reviewer/bayan_bgrg_reviewer.html").read_text(encoding="utf-8")
    assert "bayan-reviewer-bundle/v1" in html
    assert "arabic_interpretation_sidecar" in html
