"""Regression tests for BAYAN-006D identity integration safeguards."""

import hashlib
import json
from pathlib import Path
import shutil
import sys

import pytest

from tests.conftest import REPO_ROOT

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import harvest_raw_pool as harvester  # noqa: E402
import migrate_identity  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import PassageRecord, PassageUnit  # noqa: E402
from bayan_dataset.store_validator import validate_combined_stores  # noqa: E402


def _make_passage(work_id: str, text_display: str, passage_id: str | None = None) -> PassageRecord:
    base, _ = project_to_base(text_display)
    unit = PassageUnit(
        unit_id="u0",
        unit_index=0,
        unit_kind="PROSE_SENTENCE",
        text_display=text_display,
        text_base=base,
    )
    pid = passage_id or compute_passage_id(work_id, "MSA_EXPOSITORY", [unit])
    return PassageRecord(
        passage_id=pid,
        doc_work_id=work_id,
        split_cluster_id=f"cl_{work_id}",
        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
        license_tier="COMMERCIAL_CORE",
        license_spdx="CC-BY-4.0",
        source_provenance="DOAJ-CC-BY-4.0 | https://doi.org/10.1000/test",
        text_register="MSA_EXPOSITORY",
        units=[unit],
    )


def test_harvester_payload_index_includes_batch03_and_detects_conflicts(tmp_path):
    payloads, bases = harvester.load_existing_payload_index(REPO_ROOT)
    # 5 + 50 + 10 + 10 + 25 = 100 annotated passages across all 5 stores
    assert len(payloads) == 100
    # Batch 03 unit text is present in bases
    b3_first = json.loads(
        (REPO_ROOT / "data" / "gold_batch_03" / "passages.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()[0]
    )
    assert b3_first["passage_id"] in payloads
    assert b3_first["units"][0]["text_base"] in bases

    # Distinguish unannotated candidate vs already-annotated candidate
    ann_rec = PassageRecord.model_validate(b3_first)
    fresh_rec = _make_passage("work_fresh_01", "هذه جملة اختبارية جديدة غير موجودة في أي متجر موثق.")
    unannotated, already = harvester.filter_unannotated_candidates(
        [ann_rec, fresh_rec], payloads
    )
    assert [r.passage_id for r in unannotated] == [fresh_rec.passage_id]
    assert [r.passage_id for r in already] == [ann_rec.passage_id]

    # Conflicting payload under an existing ID must raise rather than silently overwrite
    conflicting = _make_passage(
        "work_other",
        "نص مختلف تماماً يحمل معرفاً متصادماً.",
        passage_id=fresh_rec.passage_id,
    )
    with pytest.raises(ValueError, match="!= deterministic"):
        harvester.filter_unannotated_candidates([conflicting], payloads)

    # Corrupted annotated_payloads index with mismatched preimage also raises
    bad_index = {fresh_rec.passage_id: b"corrupted-preimage"}
    with pytest.raises(ValueError, match="Conflicting payload identity"):
        harvester.filter_unannotated_candidates([fresh_rec], bad_index)

    # write_and_validate_raw_pool refuses annotated overlaps and writes clean candidates
    out_raw = tmp_path / "raw.jsonl"
    with pytest.raises(ValueError, match="already-annotated"):
        harvester.write_and_validate_raw_pool([ann_rec], out_raw, annotated_payloads=payloads)

    stats = harvester.write_and_validate_raw_pool([fresh_rec], out_raw, annotated_payloads=payloads)
    assert stats["passages"] == 1
    assert out_raw.is_file()


def test_validate_combined_stores_on_real_dataset_and_negative_cases(tmp_path):
    store_dirs = [
        REPO_ROOT / "data" / name
        for name in ("samples", "pilot_50", "wild_batch_01", "wild_batch_02", "gold_batch_03")
    ]
    report = validate_combined_stores(
        stores=store_dirs,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        raw_pool_path=REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl",
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert report.is_valid, [i.message_en for i in report.issues]
    assert report.total_passages == 100
    assert report.distinct_passage_ids == 100
    assert report.total_annotations == 104
    assert report.distinct_annotation_ids == 104
    assert report.distinct_target_keys == 104
    assert report.raw_pool_passages == 150
    assert len(report.raw_to_annotated_overlap_ids) == 25

    # Arbitrary subset (verifies no hardcoded counts)
    sub_report = validate_combined_stores(
        stores=[REPO_ROOT / "data" / "samples"],
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )
    assert sub_report.is_valid
    assert sub_report.total_passages == 5

    # Negative: cross-store duplicate passage_id must fail combined gate
    s1 = tmp_path / "s1"
    s2 = tmp_path / "s2"
    shutil.copytree(REPO_ROOT / "data" / "wild_batch_01", s1)
    shutil.copytree(REPO_ROOT / "data" / "wild_batch_01", s2)
    bad_rep = validate_combined_stores(
        stores=[s1, s2],
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
    )
    assert not bad_rep.is_valid
    assert any("Cross-store duplicate passage_id" in i.message_en for i in bad_rep.issues)


def test_migration_safety_guards_in_isolated_copy(tmp_path):
    shutil.copytree(REPO_ROOT / "data", tmp_path / "data")
    shutil.copytree(REPO_ROOT / "lexicons", tmp_path / "lexicons")
    ledger_path = tmp_path / migrate_identity.DEFAULT_LEDGER_REL

    # 1. CLI refuses invocation without explicit mode flag
    with pytest.raises(SystemExit) as exc_info:
        migrate_identity.main(["--repo-root", str(tmp_path)])
    assert exc_info.value.code != 0

    # 2. Refuses reapplication when ledger already exists
    with pytest.raises(RuntimeError, match="ledger already exists"):
        migrate_identity.migrate_stores(tmp_path, ledger_path)

    # 3. Even if ledger is removed, refuses reapplication on already-migrated psg_v1_ stores
    ledger_backup = ledger_path.read_text(encoding="utf-8")
    ledger_path.unlink()
    with pytest.raises(RuntimeError, match="already contains migrated passage_id"):
        migrate_identity.migrate_stores(tmp_path, ledger_path)

    # 4. Rollback preflight refuses and mutates zero files if after_passages_sha256 mismatches
    ledger_path.write_text(ledger_backup, encoding="utf-8")
    target_p = tmp_path / "data" / "samples" / "passages.jsonl"
    orig_bytes = target_p.read_bytes()
    target_p.write_bytes(orig_bytes + b" ")
    other_p = tmp_path / "data" / "pilot_50" / "passages.jsonl"
    other_before = hashlib.sha256(other_p.read_bytes()).hexdigest()

    with pytest.raises(RuntimeError, match="Rollback preflight SHA-256 mismatch"):
        migrate_identity.rollback_stores(tmp_path, ledger_path)
    # Verify no file was touched after preflight failure
    assert hashlib.sha256(other_p.read_bytes()).hexdigest() == other_before
