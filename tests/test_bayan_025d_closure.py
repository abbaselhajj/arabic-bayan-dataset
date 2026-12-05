"""Regression tests for BAYAN-025D evidence-based quality closure integration."""
import json
from pathlib import Path
import pytest

OUT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "12381782-9da4-4433-82d9-98e93bb5eefb/scratch/output/BAYAN-025D"
)
SNAP_DIR = OUT_DIR / "BAYAN_internal_enriched_v0.9.0-rc1-r3"


def _load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


@pytest.mark.skipif(not (OUT_DIR / "final_validation_summary.json").exists(), reason="BAYAN-025D output not present")
def test_025d_counts_and_store_validity():
    rep = json.loads((OUT_DIR / "final_validation_summary.json").read_text(encoding="utf-8"))
    assert rep["store_validation_issues"] == 0
    assert rep["counts"]["bayan_complete_records"] == 1979
    assert rep["counts"]["canonical_passages"] == 1716
    assert rep["counts"]["canonical_annotations"] == 1765
    assert rep["counts"]["restricted_external_research_store"] == 214
    assert rep["counts"]["remaining_held_external_records"] == 32


@pytest.mark.skipif(not (OUT_DIR / "24_changed_annotations_verification.json").exists(), reason="BAYAN-025D output not present")
def test_025d_24_changed_annotations_and_protected_290():
    c24 = json.loads((OUT_DIR / "24_changed_annotations_verification.json").read_text(encoding="utf-8"))
    assert c24["count"] == 24
    assert c24["all_aligned"] is True

    prot = json.loads((OUT_DIR / "protected_eval_delta_report.json").read_text(encoding="utf-8"))
    assert prot["total_targets"] == 290
    assert prot["total_deltas"] == 290
    assert prot["compiled_ok"] + prot["failed_compile"] == 290


@pytest.mark.skipif(not (OUT_DIR / "specialist_packets/specialist_jobs_manifest.json").exists(), reason="BAYAN-025D specialist packets not present")
def test_025d_specialist_packets_no_pseudo_and_no_protected():
    manifest = json.loads((OUT_DIR / "specialist_packets/specialist_jobs_manifest.json").read_text(encoding="utf-8"))
    for j in manifest:
        rows = _load_jsonl(OUT_DIR / "specialist_packets" / j["comparison_file"])
        for r in rows:
            assert not str(r.get("candidate_id", "")).startswith("enr_eval")
            for ca in r.get("competing_analyses") or []:
                assert ca.get("source") != "alternative_or_disputed_reading"


@pytest.mark.skipif(not (OUT_DIR / "audit_60_routed/audit_60_jobs_manifest.json").exists(), reason="BAYAN-025D audit packets not present")
def test_025d_audit_60_routed_sum():
    manifest = json.loads((OUT_DIR / "audit_60_routed/audit_60_jobs_manifest.json").read_text(encoding="utf-8"))
    assert sum(j["count"] for j in manifest) == 60


@pytest.mark.skipif(not (OUT_DIR / "external_unlinked_investigation.json").exists(), reason="BAYAN-025D unlinked report not present")
def test_025d_unlinked_external_investigation():
    rep = json.loads((OUT_DIR / "external_unlinked_investigation.json").read_text(encoding="utf-8"))
    assert len(rep) == 3
    assert sum(1 for x in rep if x["is_novel"]) == 1
