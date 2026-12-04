"""Regression tests for BAYAN-016E Wave 007 consolidation and final external pilot."""

import json
from pathlib import Path
import re
import zipfile

import pytest

from bayan_dataset.compiler import SourceMetadataInput


def test_bayan_016e_v07_and_final_pilot_outputs():
    e_dir = Path(__file__).resolve().parents[1] / "_inbox_from_task/BAYAN-016E"
    if not (e_dir / "BAYAN_internal_research_v0.7.zip").exists():
        pytest.skip("BAYAN-016E output directory not generated in this environment")

    inc_rep = json.loads((e_dir / "incremental_validation_report.json").read_text(encoding="utf-8"))
    assert inc_rep["primary_candidates"] == 1684
    assert inc_rep["compiled_annotations"] == 1590
    assert inc_rep["quarantined_candidates"] == 94
    assert inc_rep["exported_offset_errors"] == 0

    split_val = json.loads((e_dir / "experimental_split_validation.json").read_text(encoding="utf-8"))
    assert split_val["holdout_drift_count"] == 0
    assert split_val["exported_offset_errors"] == 0

    pilot_rep = json.loads((e_dir / "external_pilot_validation_report.json").read_text(encoding="utf-8"))
    assert pilot_rep["unique_passages"] == 50
    assert pilot_rep["total_targets"] == 53
    assert pilot_rep["residual_hypothesis_leaks"] == 0
    assert pilot_rep["v07_and_wave008_overlaps"] == 0

    leak_re = re.compile(
        r"rhetorical_analysis|similes?|metaphors?|kinaya|majaz|mursal|aqli|record_id=|\.json|تشبيه|استعار[ةا]ت?|كناي[ةه]|مجاز|المجاز الحكمي",
        flags=re.IGNORECASE,
    )
    for fname in ("external_pilot_package_a_final.jsonl", "external_pilot_package_b_final.jsonl"):
        rows = [json.loads(l) for l in (e_dir / fname).read_text(encoding="utf-8").splitlines() if l.strip()]
        for row in rows:
            assert row["pilot_target_id"].startswith("bayan_ext_pilot_")
            SourceMetadataInput.model_validate(row["source"])
            assert not leak_re.search(json.dumps(row, ensure_ascii=False))

    with zipfile.ZipFile(e_dir / "external_validation_pilot_inputs_final.zip", "r") as zf:
        names = set(zf.namelist())
        assert "private_external_pilot_comparison_key_final.jsonl" not in names
        assert "scripts/compile_candidates.py" in names
        assert "external_pilot_package_a_final.jsonl" in names
        assert "external_pilot_package_b_final.jsonl" in names
