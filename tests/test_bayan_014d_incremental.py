"""Tests for BAYAN-014D incremental consolidation and screening helpers."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.consolidation import (
    ConsolidationValidationError,
    load_incremental_base,
    run_incremental_consolidation,
    write_jsonl,
)
from run_bayan_014d import resolve_field_path


def _sample_candidate(cid: str, text: str) -> dict:
    return {
        "input_schema_version": "bayan-review-candidate/v1",
        "candidate_id": cid,
        "review_status": "APPROVED",
        "confirmed_literal_negative": True,
        "source": {
            "doc_work_id": f"work_{cid}",
            "split_cluster_id": f"cl_{cid}",
            "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
            "license_tier": "COMMERCIAL_CORE",
            "license_spdx": "Public-Domain",
            "source_provenance": "UnitTest",
            "page_locators": ["p.1"],
            "text_register": "CLASSICAL_PROSE",
        },
        "units": [
            {"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": text}
        ],
        "target_unit_id": "u0",
        "interpretations": [],
        "hard_negative_cues": [],
        "field_evidence": [{"field_path": "confirmed_literal_negative", "status": "ANNOTATOR_INFERRED"}],
        "unresolved_fields": [],
    }


def test_resolve_field_path():
    obj = {"interpretations": [{"loci": [{"analyses": [{"frame": {"extensions": []}}]}]}]}
    assert resolve_field_path(obj, "interpretations[0].loci[0].analyses[0].frame.extensions")
    assert not resolve_field_path(obj, "interpretations[0].loci[0].analyses[0].frame.extensions[0].kind")


def test_incremental_consolidation_merges_and_repairs(tmp_path: Path):
    base_dir = tmp_path / "base_v01"
    base_dir.mkdir()
    c1 = _sample_candidate("cand_base_1", "ذهب محمد إلى السوق صباحا")
    c1_bad = copy.deepcopy(c1)
    c1_bad["candidate_id"] = "cand_base_repair"
    c1_bad["units"][0]["text_display"] = "قرأ الطالب كتابا مفيدا"
    c1_bad["source"]["doc_work_id"] = "work_repair"
    c1_bad["source"]["split_cluster_id"] = "cl_repair"
    c1_bad["field_evidence"] = [{"field_path": "interpretations[0].loci[0].missing", "status": "ANNOTATOR_INFERRED"}]

    write_jsonl(base_dir / "consolidated_primary_candidates.jsonl", [c1, c1_bad])
    write_jsonl(base_dir / "independent_evaluation_candidates.jsonl", [])
    write_jsonl(base_dir / "revision_ledger.jsonl", [{"note": "prior_entry"}])

    batch_path = tmp_path / "batch_014b.jsonl"
    c2 = _sample_candidate("cand_new_1", "كتب الشاعر قصيدة طويلة")
    write_jsonl(batch_path, [c2])

    c1_fixed = copy.deepcopy(c1_bad)
    c1_fixed["field_evidence"] = [{"field_path": "confirmed_literal_negative", "status": "ANNOTATOR_INFERRED"}]

    out_dir = tmp_path / "out_v02"
    res = run_incremental_consolidation(
        base_archive_path=base_dir,
        new_candidate_batches=[("batch_014b", batch_path)],
        out_dir=out_dir,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.2",
        task_label="TEST-014D",
        mechanical_repairs=[{
            "candidate_id": "cand_base_repair",
            "reason": "Remove orphaned field_evidence",
            "repaired_record": c1_fixed,
        }],
        build_reviewer_snapshot=True,
    )

    vr = res["validation_report"]
    assert vr["inventory_counts"]["consolidated_primary_inventory"] == 3
    assert vr["inventory_counts"]["revision_ledger_entries"] == 2
    assert vr["compiler_eligibility"]["compiled_annotations_count"] == 3
    assert vr["reviewer_snapshot_validation"]["store_validation_valid"] is True
    assert (out_dir / "BAYAN_internal_research_v0.2.zip").is_file()

    # Duplicate candidate_id in incremental batch raises
    dup_path = tmp_path / "dup.jsonl"
    write_jsonl(dup_path, [c1])
    try:
        run_incremental_consolidation(
            base_archive_path=base_dir,
            new_candidate_batches=[("dup", dup_path)],
            out_dir=tmp_path / "out_dup",
            lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
            reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
            build_reviewer_snapshot=False,
        )
        assert False, "Expected ConsolidationValidationError for duplicate candidate_id"
    except ConsolidationValidationError:
        pass
