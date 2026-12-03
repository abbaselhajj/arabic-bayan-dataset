"""Focused unit and integration tests for `scripts/migration_dryrun.py` (BAYAN-006B)."""

import hashlib
import json
from pathlib import Path
import sys

import pytest

from tests.conftest import REPO_ROOT

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import migration_dryrun  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_dry_run_on_committed_stores_is_deterministic_and_non_mutating(tmp_path):
    input_files = [
        REPO_ROOT / spec.passages_rel for spec in migration_dryrun.DEFAULT_STORES
    ] + [
        REPO_ROOT / spec.annotations_rel
        for spec in migration_dryrun.DEFAULT_STORES
        if spec.annotations_rel is not None
    ]
    before_hashes = {str(p): _sha256(p) for p in input_files}

    out1 = tmp_path / "manifest_1.jsonl"
    out2 = tmp_path / "manifest_2.jsonl"

    summary1 = migration_dryrun.run_dry_run(REPO_ROOT, out1)
    summary2 = migration_dryrun.run_dry_run(REPO_ROOT, out2)

    # Repeated runs produce byte-for-byte identical manifests
    assert out1.read_bytes() == out2.read_bytes()
    assert summary1["manifest_sha256"] == summary2["manifest_sha256"]

    # Every input file remained byte-for-byte unchanged
    after_hashes = {str(p): _sha256(p) for p in input_files}
    assert before_hashes == after_hashes

    # Exact counts across the 6 scoped stores:
    # passages: 5 + 50 + 10 + 10 + 25 + 150 = 250
    # annotations: 6 + 50 + 11 + 11 + 26 = 104
    # expected overlap: 25 (gold_batch_03 <-> raw_pool) => 225 distinct proposed payload IDs
    assert summary1["mapped_passages"] == 250
    assert summary1["mapped_annotations"] == 104
    assert summary1["distinct_proposed_payload_ids"] == 225
    assert summary1["expected_raw_annotated_overlap_count"] == 25
    assert summary1["conflicting_old_ids_count"] == 20

    rows = [json.loads(ln) for ln in out1.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(rows) == 250

    # Verify old annotation_ids are preserved and targets map cleanly
    all_orig_ann_ids = [
        a["annotation_id"] for r in rows for a in r["original_annotations"]
    ]
    assert len(all_orig_ann_ids) == 104
    assert len(set(all_orig_ann_ids)) == 104

    for r in rows:
        for orig_a, prop_a in zip(
            r["original_annotations"], r["proposed_annotation_targets"]
        ):
            assert orig_a["annotation_id"] == prop_a["annotation_id"]
            assert orig_a["original_target"] == f"{r['original_passage_id']}/{orig_a['target_unit_id']}"
            assert prop_a["proposed_target"] == f"{r['proposed_passage_id']}/{prop_a['target_unit_id']}"

    # Verify colliding old IDs are explicitly flagged and NOT collapsed
    colliding_rows = [
        r for r in rows if "CONFLICTING_OLD_ID_DIFFERENT_PAYLOAD" in r["collision_and_overlap_flags"]
    ]
    assert {r["original_passage_id"] for r in colliding_rows} == set(summary1["conflicting_old_ids"])
    assert len(colliding_rows) == 47  # 7 in 3 stores (wild+b3+raw)=21 + 13 in 2 stores (wild+raw)=26

    # Verify expected raw <-> gold_batch_03 overlap is explicitly flagged
    overlap_rows = [
        r for r in rows if "EXPECTED_RAW_ANNOTATED_OVERLAP" in r["collision_and_overlap_flags"]
    ]
    assert len(overlap_rows) == 50  # 25 in gold_batch_03 + 25 in raw_pool


def test_dry_run_refuses_output_inside_data_dir(tmp_path):
    bad_out = REPO_ROOT / "data" / "should_not_write.jsonl"
    with pytest.raises(ValueError, match="Refusing to write manifest inside data directory"):
        migration_dryrun.run_dry_run(REPO_ROOT, bad_out)


def test_synthetic_duplicate_payload_across_annotated_stores_and_provenance_flags(tmp_path):
    from bayan_dataset.projection import project_to_base

    disp = "العِلْمُ نُورٌ يَهْدِي العُقُولَ."
    base, _ = project_to_base(disp)
    passage_obj = {
        "schema_version": "2.1.0",
        "passage_id": "psg_s1_001",
        "doc_work_id": "work_shared",
        "split_cluster_id": "cl_shared",
        "stream_pool": "ENRICHED_TRAIN_DIAGNOSTIC",
        "license_tier": "COMMERCIAL_CORE",
        "license_spdx": "CC0-1.0",
        "source_provenance": "InHouse-Pilot-CC0",
        "text_register": "MSA_EXPOSITORY",
        "units": [
            {
                "unit_id": "u0",
                "unit_index": 0,
                "unit_kind": "PROSE_SENTENCE",
                "text_display": disp,
                "text_base": base,
            }
        ],
    }
    ann_obj = {
        "schema_version": "2.1.0",
        "annotation_id": "ann_s1_001_u0",
        "passage_id": "psg_s1_001",
        "target_unit_id": "u0",
        "interpretations": [{"interpretation_rank": 1, "loci": []}],
        "hard_negative_cues": [],
    }

    (tmp_path / "data" / "store_a").mkdir(parents=True)
    (tmp_path / "data" / "store_b").mkdir(parents=True)
    (tmp_path / "data" / "store_a" / "passages.jsonl").write_text(
        json.dumps(passage_obj, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (tmp_path / "data" / "store_a" / "annotations.jsonl").write_text(
        json.dumps(ann_obj, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    passage_b = {**passage_obj, "passage_id": "psg_s2_001"}
    ann_b = {**ann_obj, "annotation_id": "ann_s2_001_u0", "passage_id": "psg_s2_001"}
    (tmp_path / "data" / "store_b" / "passages.jsonl").write_text(
        json.dumps(passage_b, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (tmp_path / "data" / "store_b" / "annotations.jsonl").write_text(
        json.dumps(ann_b, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    stores = (
        migration_dryrun.StoreSpec("store_a", "data/store_a/passages.jsonl", "data/store_a/annotations.jsonl"),
        migration_dryrun.StoreSpec("store_b", "data/store_b/passages.jsonl", "data/store_b/annotations.jsonl"),
    )
    out = tmp_path / "out_manifest.jsonl"
    summary = migration_dryrun.run_dry_run(tmp_path, out, stores=stores)

    assert summary["mapped_passages"] == 2
    assert summary["distinct_proposed_payload_ids"] == 1
    assert summary["duplicate_payload_multiple_annotated_stores_count"] == 1

    rows = [json.loads(ln) for ln in out.read_text(encoding="utf-8").splitlines() if ln.strip()]
    for r in rows:
        assert r["parsed_revision_info"] == {}
        assert "MISSING_SOURCE_URL" in r["provenance_flags"]
        assert "MISSING_SOURCE_REVISION_ID" in r["provenance_flags"]
        assert "IDENTICAL_PAYLOAD_MULTIPLE_ANNOTATED_STORES" in r["collision_and_overlap_flags"]
        assert "POTENTIAL_DISTINCT_OCCURRENCE_SAME_PAYLOAD" in r["collision_and_overlap_flags"]
        assert len(r["same_payload_peers"]) == 1

    # Broken annotation target must fail loudly
    bad_ann = {**ann_b, "target_unit_id": "u99"}
    (tmp_path / "data" / "store_b" / "annotations.jsonl").write_text(
        json.dumps(bad_ann, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="missing target_unit_id 'u99'"):
        migration_dryrun.run_dry_run(tmp_path, out, stores=stores)
