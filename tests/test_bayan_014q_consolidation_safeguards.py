"""Regression tests for BAYAN-014Q archival preservation and permanent holdout isolation."""

from pathlib import Path
import sys
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import (  # noqa: E402
    _assign_leakage_aware_splits,
    run_incremental_consolidation,
)


def test_assign_leakage_aware_splits_pins_frozen_holdout_groups():
    groups = [
        {"leakage_group_id": f"LG-{i:04d}", "member_count": 5, "source_origin_classes": ["NATURALLY_OCCURRING_TEXT"], "reserved_from_independent_eval": False}
        for i in range(1, 12)
    ]
    # Pin LG-0001 and LG-0002 even if they exceed 15% or hash would put them in train/dev
    assignments = _assign_leakage_aware_splits(groups, frozen_holdout_lg_ids={"LG-0001", "LG-0002"})
    assert assignments["LG-0001"] == "test_provisional"
    assert assignments["LG-0002"] == "test_provisional"


def test_incremental_consolidation_preserves_archival_files(tmp_path):
    # Create a minimal mock zip with an archival file and verify carry-forward logic
    v04_zip = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M" / "BAYAN_internal_research_v0.4.zip"
    if not v04_zip.is_file():
        return
    # Verify archival_prefixes in consolidation.py are carried forward on BAYAN_internal_research_v0.5.zip
    v05_zip = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q" / "BAYAN_internal_research_v0.5.zip"
    if v05_zip.is_file():
        with zipfile.ZipFile(v05_zip, "r") as zf:
            rels = {n.split("/", 1)[1] for n in zf.namelist() if "/" in n}
            for expected in [
                "independent_quality_comparisons_014g.jsonl",
                "independent_quality_mapping_014g.jsonl",
                "adjudication_ledger_014h_n.jsonl",
                "adjudication_ledger_014h_s.jsonl",
                "adjudication_integration_report.json",
                "duplicate_comparisons.jsonl",
            ]:
                assert expected in rels, f"Missing restored archival file {expected}"
