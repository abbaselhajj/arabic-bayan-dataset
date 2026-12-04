"""Regression tests for BAYAN-014X candidate-unit sanitization and fixed dev split pinning."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.consolidation import _assign_leakage_aware_splits  # noqa: E402
from run_bayan_014x_v061 import strip_unsupported_candidate_unit_fields  # noqa: E402


def test_strip_unsupported_candidate_unit_fields_removes_unit_index():
    rec = {
        "candidate_id": "BAYAN-014U-P01-002",
        "units": [
            {"unit_id": "u_prev", "unit_index": 0, "unit_kind": "QURANIC_AYA", "text": "أ"},
            {"unit_id": "u_target", "unit_index": 1, "unit_kind": "QURANIC_AYA", "text": "ب"},
            {"unit_id": "u_next", "unit_index": 2, "unit_kind": "QURANIC_AYA", "text": "ج"},
        ],
    }
    cleaned = strip_unsupported_candidate_unit_fields(rec)
    assert [u["unit_id"] for u in cleaned["units"]] == ["u_prev", "u_target", "u_next"]
    assert all("unit_index" not in u for u in cleaned["units"])


def test_assign_leakage_aware_splits_pins_frozen_dev_and_holdout():
    groups = [
        {"leakage_group_id": f"LG-{i:04d}", "member_count": 4, "source_origin_classes": ["NATURALLY_OCCURRING_TEXT"], "reserved_from_independent_eval": False}
        for i in range(1, 15)
    ]
    assignments = _assign_leakage_aware_splits(
        groups,
        frozen_holdout_lg_ids={"LG-0001"},
        frozen_dev_lg_ids={"LG-0002", "LG-0003"},
    )
    assert assignments["LG-0001"] == "test_provisional"
    assert assignments["LG-0002"] == "dev"
    assert assignments["LG-0003"] == "dev"
