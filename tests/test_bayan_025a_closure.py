"""Regression tests for BAYAN-025A unified quality closure (v0.9.0-rc1-r3-candidate)."""
import json
from pathlib import Path
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
from bayan_dataset.store_validator import load_urfiyya_lexicon

OUT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "12381782-9da4-4433-82d9-98e93bb5eefb/scratch/output/BAYAN-025A"
)


def _load_jsonl(path: Path):
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def test_frozen_urfiyya_lexicon_entry_ids():
    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    entry_ids = {e.entry_id for e in lex.entries}
    assert "urf_lex_0002_dawr" in entry_ids
    assert len(entry_ids) == 63


@pytest.mark.skipif(not (OUT_DIR / "issue_reconciliation_summary.json").exists(), reason="BAYAN-025A output not present")
def test_025a_master_ledger_and_candidate_snapshot():
    summary = json.loads((OUT_DIR / "issue_reconciliation_summary.json").read_text(encoding="utf-8"))
    assert summary["total_ledger_entries"] == 1133
    assert summary["store_validation_issues"] == 0
    assert summary["counts"]["bayan_complete_records"] == 1945
    assert summary["counts"]["restricted_external_research_store"] == 180
    assert summary["qa_audit_60_count"] == 60


@pytest.mark.skipif(not (OUT_DIR / "audit_60_blind.jsonl").exists(), reason="BAYAN-025A audit packet not present")
def test_025a_audit_60_distinct():
    blind = _load_jsonl(OUT_DIR / "audit_60_blind.jsonl")
    comp = _load_jsonl(OUT_DIR / "audit_60_comparison.jsonl")
    assert len(blind) == 60
    assert len(comp) == 60
    assert len({(r["passage_id"], r["target_unit_id"]) for r in blind}) == 60


@pytest.mark.skipif(not (OUT_DIR / "specialist_packets/specialist_jobs_manifest.json").exists(), reason="BAYAN-025A specialist packets not present")
def test_025a_specialist_jobs_bounded():
    manifest = json.loads((OUT_DIR / "specialist_packets/specialist_jobs_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest) > 0
    for j in manifest:
        assert 1 <= j["count"] <= 25
        assert (OUT_DIR / "specialist_packets" / j["blind_file"]).exists()
        assert (OUT_DIR / "specialist_packets" / j["comparison_file"]).exists()
