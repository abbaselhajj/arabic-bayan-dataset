"""Regression tests for BAYAN-019A cumulative integration and revised acceptance policy."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.migration import migrate_candidate_input_to_v22  # noqa: E402
from bayan_dataset.schema import PassageRecord, TashbihFrame  # noqa: E402
from run_bayan_019a_consolidation import (  # noqa: E402
    DISP_INTERNAL_SILVER,
    DISP_REVIEWED_SILVER,
    OUT_DIR_DEFAULT,
    _build_task_f_views,
    _sidecar_is_complete_for_task_f,
)


def _load_jsonl(path: Path):
    return [json.loads(ln) for ln in path.open("r", encoding="utf-8") if ln.strip()]


def test_v22_migration_and_cc_by_25_gate():
    cand = {"input_schema_version": "bayan-review-candidate/v1", "candidate_id": "c1"}
    migrated = migrate_candidate_input_to_v22(cand)
    assert migrated["input_schema_version"] == "bayan-review-candidate/v2.2"
    assert cand["input_schema_version"] == "bayan-review-candidate/v1"

    base_p = {
        "schema_version": "2.1.0",
        "passage_id": "psg_1",
        "doc_work_id": "w1",
        "split_cluster_id": "c1",
        "stream_pool": "ENRICHED_TRAIN_DIAGNOSTIC",
        "license_tier": "COMMERCIAL_CORE",
        "license_spdx": "CC-BY-2.5",
        "source_provenance": "test",
        "text_register": "CLASSICAL_PROSE",
        "units": [
            {
                "unit_id": "u0",
                "unit_index": 0,
                "unit_kind": "PROSE_SENTENCE",
                "text_display": "العلم نور",
                "text_base": "العلم نور",
            }
        ],
    }
    with pytest.raises(Exception):
        PassageRecord.model_validate(base_p)
    base_p["schema_version"] = "2.2.0"
    assert PassageRecord.model_validate(base_p).license_spdx == "CC-BY-2.5"


def test_task_f_anti_leakage_views():
    passage = {
        "passage_id": "psg_x",
        "units": [
            {"unit_id": "u0", "unit_index": 0, "text_display": "سياق", "text_base": "سياق"},
            {"unit_id": "u1", "unit_index": 1, "text_display": "العلم نور", "text_base": "العلم نور"},
        ],
    }
    ann = {
        "annotation_id": "ann_x",
        "target_unit_id": "u1",
        "interpretations": [
            {
                "loci": [
                    {
                        "locus_id": "loc_1",
                        "locus_slices": [{"unit_id": "u1", "start": 0, "end": 9, "text": "العلم نور", "granularity": "CLAUSE"}],
                    }
                ]
            }
        ],
    }
    sidecar = {
        "candidate_id": "cand_x",
        "readiness_status": {"completeness": "COMPREHENSIVE", "review": "NOT_REVIEWED"},
        "passage_interpretation": {"overall_rhetorical_interpretation_ar": "تشبيه بليغ."},
        "locus_interpretations": [{"locus_id": "loc_1"}],
    }
    ok, err = _sidecar_is_complete_for_task_f(sidecar, ann)
    assert ok is True and err is None

    view = _build_task_f_views(
        passage,
        ann,
        sidecar,
        partition="natural",
        disposition=DISP_INTERNAL_SILVER,
        commercial_release_eligible=False,
        admission_pool="external_batch2_silver",
    )
    assert "locus_slices" not in view["F1_end_to_end"]
    assert "expected_families" not in view["F2_provided_locus"]
    assert "structured_annotation_frame" in view["F3_oracle_structured_to_explanation"]
    assert view["commercial_release_eligible"] is False


def test_019a_outputs_integrity():
    if not (OUT_DIR_DEFAULT / "cumulative_validation_report.json").exists():
        pytest.skip("BAYAN-019A output not generated in this environment")
    report = json.loads((OUT_DIR_DEFAULT / "cumulative_validation_report.json").read_text(encoding="utf-8"))
    assert report["store_validation"]["is_valid"] is True
    assert report["counts"]["protected_eval_preserved_zero_drift"] is True
    assert report["counts"]["task_f_training_eligible"] > 0
    assert report["counts"]["bayan_complete_records"] == report["counts"]["compiled_annotations"]

    snap_dir = OUT_DIR_DEFAULT / "BAYAN_internal_enriched_v0.8.0-rc4"
    tf_rows = _load_jsonl(snap_dir / "exports/task_f/task_f_training_eligible_export.jsonl")
    assert len(tf_rows) == report["counts"]["task_f_training_eligible"]
    dispositions = {r["eligibility_disposition"] for r in tf_rows}
    assert dispositions <= {DISP_INTERNAL_SILVER, DISP_REVIEWED_SILVER}

    elig_rows = _load_jsonl(OUT_DIR_DEFAULT / "task_specific_eligibility_manifest.jsonl")
    eval_pids = {r["passage_id"] for r in elig_rows if r["experimental_partition"] in ("dev", "test_provisional")}
    train_t1 = _load_jsonl(snap_dir / "exports/eligible_train/task1_figurative_vs_literal.jsonl")
    assert all(r["passage_id"] not in eval_pids for r in train_t1)
    assert all(r["passage_id"] not in eval_pids for r in tf_rows)
