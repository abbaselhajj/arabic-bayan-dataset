"""Regression and verification tests for BAYAN-006C reversible identity migration."""

import hashlib
import json
from pathlib import Path
import shutil
import sys

from tests.conftest import REPO_ROOT

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import migrate_identity  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.schema import PassageRecord  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_migrated_stores_pass_all_bayan_006c_invariants():
    ledger_path = REPO_ROOT / migrate_identity.DEFAULT_LEDGER_REL
    assert ledger_path.is_file(), f"Missing migration ledger: {ledger_path}"

    result = migrate_identity.verify_migration(REPO_ROOT, ledger_path)
    assert result["total_passages"] == 250
    assert result["total_annotations"] == 104
    assert result["distinct_annotated_passage_ids"] == 100
    assert result["distinct_total_payload_ids"] == 225
    assert result["raw_to_annotated_overlap_count"] == 25
    assert result["combined_annotated_stores"]["valid"] is True
    assert result["combined_annotated_stores"]["passages"] == 100
    assert result["combined_annotated_stores"]["annotations"] == 104
    assert result["combined_annotated_stores"]["loci"] == 95
    assert result["combined_annotated_stores"]["hard_negative_cues"] == 37

    for sname in ("samples", "pilot_50", "wild_batch_01", "wild_batch_02", "gold_batch_03"):
        assert result["individual_stores"][sname]["valid"] is True


def test_ledger_matches_current_files_and_preserves_payload_and_annotation_ids():
    ledger_path = REPO_ROOT / migrate_identity.DEFAULT_LEDGER_REL
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
    assert ledger["ledger_version"] == migrate_identity.LEDGER_VERSION
    assert len(ledger["mappings"]) == 250

    for s_info in ledger["stores"]:
        p_path = REPO_ROOT / s_info["passages_file"]
        assert _sha256(p_path) == s_info["after_passages_sha256"]
        if s_info["annotations_file"]:
            a_path = REPO_ROOT / s_info["annotations_file"]
            assert _sha256(a_path) == s_info["after_annotations_sha256"]

    # Verify every mapping row's unit base hashes and annotation IDs match current files
    p_cache = {}
    a_cache = {}
    for s_info in ledger["stores"]:
        p_cache[s_info["name"]] = [
            json.loads(ln)
            for ln in (REPO_ROOT / s_info["passages_file"]).read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        if s_info["annotations_file"]:
            a_cache[s_info["name"]] = [
                json.loads(ln)
                for ln in (REPO_ROOT / s_info["annotations_file"]).read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]

    for m in ledger["mappings"]:
        sname = m["origin_store"]
        p_obj = p_cache[sname][m["store_row_index"]]
        p_mod = PassageRecord.model_validate(p_obj)
        assert p_mod.passage_id == m["proposed_passage_id"]
        assert p_mod.passage_id == compute_passage_id(
            p_mod.doc_work_id, p_mod.text_register, p_mod.units
        )
        unit_hashes = [
            hashlib.sha256(u.text_base.encode("utf-8")).hexdigest() for u in p_mod.units
        ]
        assert unit_hashes == m["unit_base_sha256s"]

        for ann_ref in m["affected_annotations"]:
            a_obj = a_cache[sname][ann_ref["annotation_row_index"]]
            assert a_obj["annotation_id"] == ann_ref["annotation_id"]
            assert a_obj["target_unit_id"] == ann_ref["target_unit_id"]
            assert a_obj["passage_id"] == m["proposed_passage_id"]


def test_migration_rollback_and_reapply_is_byte_exact_in_isolated_copy(tmp_path):
    # Copy data/ and lexicons/ into tmp_path and test full rollback -> re-apply round-trip
    shutil.copytree(REPO_ROOT / "data", tmp_path / "data")
    shutil.copytree(REPO_ROOT / "lexicons", tmp_path / "lexicons")
    ledger_copy = tmp_path / migrate_identity.DEFAULT_LEDGER_REL
    ledger_data = json.loads(ledger_copy.read_text(encoding="utf-8"))

    rb = migrate_identity.rollback_stores(tmp_path, ledger_copy)
    assert rb["status"] == "ROLLBACK_EXACT_SHA256_MATCH"
    assert rb["stores_restored"] == 6

    for s_info in ledger_data["stores"]:
        assert _sha256(tmp_path / s_info["passages_file"]) == s_info["before_passages_sha256"]
        if s_info["annotations_file"]:
            assert _sha256(tmp_path / s_info["annotations_file"]) == s_info["before_annotations_sha256"]

    # Re-apply must produce exact after_*_sha256 parity
    reapplied = migrate_identity.migrate_stores(tmp_path, tmp_path / "reapplied_ledger.json")
    for orig_s, new_s in zip(ledger_data["stores"], reapplied["stores"]):
        assert new_s["after_passages_sha256"] == orig_s["after_passages_sha256"]
        assert new_s["after_annotations_sha256"] == orig_s["after_annotations_sha256"]

    verify_res = migrate_identity.verify_migration(tmp_path, tmp_path / "reapplied_ledger.json")
    assert verify_res["combined_annotated_stores"]["valid"] is True
