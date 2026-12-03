#!/usr/bin/env python3
"""Deterministic, reversible staged passage identity migration (BAYAN-006C).

Migrates `passage_id` across:
- data/samples
- data/pilot_50
- data/wild_batch_01
- data/wild_batch_02
- data/gold_batch_03
- data/raw_pool

Resolves annotation `passage_id` references strictly within each store's local
scope, preserves all `annotation_id`s, texts, offsets, rhetorical frames, cues,
provenance, licensing, and `split_cluster_id`s, and writes a versioned migration
ledger enabling exact byte-for-byte rollback.
"""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _p in (str(SRC_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from bayan_dataset.identity import IDENTITY_FORMAT_VERSION, compute_passage_id  # noqa: E402
from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord  # noqa: E402
from bayan_dataset.store_validator import validate_store  # noqa: E402
from migration_dryrun import DEFAULT_STORES, StoreSpec  # noqa: E402

LEDGER_VERSION = "bayan-identity-migration-ledger/v1"
DEFAULT_LEDGER_REL = "data/migrations/bayan_006c_identity_ledger.json"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_jsonl_objects(path: Path) -> List[dict]:
    return [
        json.loads(ln)
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]


def _write_jsonl_objects(path: Path, objects: Sequence[dict]) -> bytes:
    content = "".join(json.dumps(obj, ensure_ascii=False) + "\n" for obj in objects)
    raw = content.encode("utf-8")
    path.write_bytes(raw)
    return raw


def migrate_stores(
    repo_root: Path,
    ledger_path: Path,
    stores: Sequence[StoreSpec] = DEFAULT_STORES,
) -> dict:
    """Apply deterministic store-local `passage_id` migration and write the rollback ledger."""
    root = repo_root.resolve()
    resolved_ledger = ledger_path.resolve()
    if resolved_ledger.exists():
        raise RuntimeError(
            f"Refusing to reapply migration: ledger already exists at '{resolved_ledger}'. "
            "Use --verify-only or --rollback instead."
        )

    # Preflight all stores in memory before mutating any file on disk
    staged_writes: List[dict] = []
    ledger_mappings: List[dict] = []

    for spec in stores:
        p_path = root / spec.passages_rel
        if not p_path.is_file():
            raise FileNotFoundError(f"Passages file not found during preflight: {p_path}")
        before_p_bytes = p_path.read_bytes()
        before_p_sha = _sha256_bytes(before_p_bytes)
        p_objs = _read_jsonl_objects(p_path)

        a_path: Optional[Path] = root / spec.annotations_rel if spec.annotations_rel else None
        before_a_sha: Optional[str] = None
        a_objs: List[dict] = []
        if a_path is not None:
            if not a_path.is_file():
                raise FileNotFoundError(f"Annotations file not found during preflight: {a_path}")
            before_a_bytes = a_path.read_bytes()
            before_a_sha = _sha256_bytes(before_a_bytes)
            a_objs = _read_jsonl_objects(a_path)

        # Store-local old_pid -> new_pid map (never shared across stores)
        local_id_map: Dict[str, str] = {}
        local_unit_ids: Dict[str, set] = {}
        migrated_p_objs: List[dict] = []
        row_meta_by_old_pid: Dict[str, dict] = {}

        for row_idx, obj in enumerate(p_objs):
            p_model = PassageRecord.model_validate(obj)
            old_pid = p_model.passage_id
            new_pid = compute_passage_id(
                doc_work_id=p_model.doc_work_id,
                text_register=p_model.text_register,
                units=p_model.units,
            )
            if old_pid == new_pid or old_pid.startswith("psg_v1_"):
                raise RuntimeError(
                    f"Refusing to reapply migration: store '{spec.name}' already contains "
                    f"migrated passage_id '{old_pid}'"
                )
            if old_pid in local_id_map:
                raise ValueError(
                    f"Duplicate passage_id '{old_pid}' within store '{spec.name}'"
                )
            local_id_map[old_pid] = new_pid
            local_unit_ids[old_pid] = {u.unit_id for u in p_model.units}

            new_obj = dict(obj)
            new_obj["passage_id"] = new_pid
            migrated_p_objs.append(new_obj)

            row_meta_by_old_pid[old_pid] = {
                "origin_store": spec.name,
                "store_row_index": row_idx,
                "passages_file": spec.passages_rel,
                "annotations_file": spec.annotations_rel,
                "original_passage_id": old_pid,
                "proposed_passage_id": new_pid,
                "original_work_id": p_model.doc_work_id,
                "unit_base_sha256s": [
                    _sha256_text(u.text_base) for u in p_model.units
                ],
                "affected_annotations": [],
            }

        migrated_a_objs: List[dict] = []
        for a_idx, a_obj in enumerate(a_objs):
            a_model = UnitAnnotationRecord.model_validate(a_obj)
            old_pid = a_model.passage_id
            if old_pid not in local_id_map:
                raise ValueError(
                    f"Annotation '{a_model.annotation_id}' in '{spec.name}' references missing passage_id '{old_pid}'"
                )
            if a_model.target_unit_id not in local_unit_ids[old_pid]:
                raise ValueError(
                    f"Annotation '{a_model.annotation_id}' in '{spec.name}' references missing target_unit_id '{a_model.target_unit_id}'"
                )
            new_pid = local_id_map[old_pid]
            new_a_obj = dict(a_obj)
            new_a_obj["passage_id"] = new_pid
            migrated_a_objs.append(new_a_obj)

            row_meta_by_old_pid[old_pid]["affected_annotations"].append(
                {
                    "annotation_row_index": a_idx,
                    "annotation_id": a_model.annotation_id,
                    "target_unit_id": a_model.target_unit_id,
                }
            )

        staged_writes.append(
            {
                "spec": spec,
                "p_path": p_path,
                "a_path": a_path,
                "before_p_sha": before_p_sha,
                "before_a_sha": before_a_sha,
                "migrated_p_objs": migrated_p_objs,
                "migrated_a_objs": migrated_a_objs,
            }
        )
        for old_pid in [o["passage_id"] for o in p_objs]:
            ledger_mappings.append(row_meta_by_old_pid[old_pid])

    # Preflight passed for all stores; perform writes
    store_summaries: List[dict] = []
    for item in staged_writes:
        spec = item["spec"]
        after_p_bytes = _write_jsonl_objects(item["p_path"], item["migrated_p_objs"])
        after_p_sha = _sha256_bytes(after_p_bytes)

        after_a_sha: Optional[str] = None
        if item["a_path"] is not None:
            after_a_bytes = _write_jsonl_objects(item["a_path"], item["migrated_a_objs"])
            after_a_sha = _sha256_bytes(after_a_bytes)

        store_summaries.append(
            {
                "name": spec.name,
                "passages_file": spec.passages_rel,
                "annotations_file": spec.annotations_rel,
                "passage_count": len(item["migrated_p_objs"]),
                "annotation_count": len(item["migrated_a_objs"]),
                "before_passages_sha256": item["before_p_sha"],
                "after_passages_sha256": after_p_sha,
                "before_annotations_sha256": item["before_a_sha"],
                "after_annotations_sha256": after_a_sha,
            }
        )

    ledger = {
        "ledger_version": LEDGER_VERSION,
        "identity_format_version": IDENTITY_FORMAT_VERSION,
        "reversibility_note": (
            "All migrated JSONL files preserve exact key order and json.dumps(..., ensure_ascii=False) "
            "serialization; rollback restores original passage_id values per store_row_index and "
            "annotation_row_index and verifies exact SHA-256 parity with before_*_sha256."
        ),
        "stores": store_summaries,
        "mappings": ledger_mappings,
    }
    resolved_ledger.parent.mkdir(parents=True, exist_ok=True)
    resolved_ledger.write_text(
        json.dumps(ledger, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ledger


def rollback_stores(repo_root: Path, ledger_path: Path) -> dict:
    """Reverse the migration using `ledger_path` and verify exact before-migration SHA-256 parity."""
    root = repo_root.resolve()
    resolved_ledger = ledger_path.resolve()
    if not resolved_ledger.is_file():
        raise FileNotFoundError(f"Migration ledger not found: {resolved_ledger}")
    ledger = json.loads(resolved_ledger.read_text(encoding="utf-8"))
    if ledger.get("ledger_version") != LEDGER_VERSION:
        raise ValueError(f"Unsupported ledger_version: {ledger.get('ledger_version')}")

    mappings_by_store: Dict[str, List[dict]] = defaultdict(list)
    for m in ledger["mappings"]:
        mappings_by_store[m["origin_store"]].append(m)

    # Preflight all current file hashes and row mappings before mutating any file on disk
    staged_rollbacks: List[dict] = []
    for s_info in ledger["stores"]:
        sname = s_info["name"]
        p_path = root / s_info["passages_file"]
        if not p_path.is_file():
            raise FileNotFoundError(f"Passages file not found during rollback preflight: {p_path}")
        if _sha256_bytes(p_path.read_bytes()) != s_info["after_passages_sha256"]:
            raise RuntimeError(
                f"Rollback preflight SHA-256 mismatch on '{s_info['passages_file']}': "
                "file does not match ledger after_passages_sha256"
            )
        p_objs = _read_jsonl_objects(p_path)

        a_path = root / s_info["annotations_file"] if s_info["annotations_file"] else None
        a_objs: List[dict] = []
        if a_path is not None:
            if not a_path.is_file():
                raise FileNotFoundError(f"Annotations file not found during rollback preflight: {a_path}")
            if _sha256_bytes(a_path.read_bytes()) != s_info["after_annotations_sha256"]:
                raise RuntimeError(
                    f"Rollback preflight SHA-256 mismatch on '{s_info['annotations_file']}': "
                    "file does not match ledger after_annotations_sha256"
                )
            a_objs = _read_jsonl_objects(a_path)

        for m in mappings_by_store[sname]:
            idx = m["store_row_index"]
            if p_objs[idx]["passage_id"] != m["proposed_passage_id"]:
                raise RuntimeError(f"Unexpected passage_id at {sname}[{idx}] during rollback preflight")
            p_objs[idx]["passage_id"] = m["original_passage_id"]
            for ann_ref in m["affected_annotations"]:
                a_idx = ann_ref["annotation_row_index"]
                if (
                    a_objs[a_idx]["annotation_id"] != ann_ref["annotation_id"]
                    or a_objs[a_idx]["passage_id"] != m["proposed_passage_id"]
                ):
                    raise RuntimeError(f"Unexpected annotation state at {sname}[{a_idx}] during rollback preflight")
                a_objs[a_idx]["passage_id"] = m["original_passage_id"]

        staged_rollbacks.append(
            {
                "s_info": s_info,
                "p_path": p_path,
                "a_path": a_path,
                "p_objs": p_objs,
                "a_objs": a_objs,
            }
        )

    restored_hashes: Dict[str, Tuple[str, Optional[str]]] = {}
    for item in staged_rollbacks:
        s_info = item["s_info"]
        sname = s_info["name"]
        restored_p_bytes = _write_jsonl_objects(item["p_path"], item["p_objs"])
        restored_p_sha = _sha256_bytes(restored_p_bytes)
        if restored_p_sha != s_info["before_passages_sha256"]:
            raise RuntimeError(
                f"Rollback SHA-256 mismatch for {s_info['passages_file']}: "
                f"{restored_p_sha} != {s_info['before_passages_sha256']}"
            )

        restored_a_sha: Optional[str] = None
        if item["a_path"] is not None:
            restored_a_bytes = _write_jsonl_objects(item["a_path"], item["a_objs"])
            restored_a_sha = _sha256_bytes(restored_a_bytes)
            if restored_a_sha != s_info["before_annotations_sha256"]:
                raise RuntimeError(
                    f"Rollback SHA-256 mismatch for {s_info['annotations_file']}: "
                    f"{restored_a_sha} != {s_info['before_annotations_sha256']}"
                )

        restored_hashes[sname] = (restored_p_sha, restored_a_sha)

    return {
        "status": "ROLLBACK_EXACT_SHA256_MATCH",
        "stores_restored": len(restored_hashes),
        "restored_hashes": restored_hashes,
    }


def verify_migration(
    repo_root: Path,
    ledger_path: Path,
    stores: Sequence[StoreSpec] = DEFAULT_STORES,
) -> dict:
    """Run all BAYAN-006C programmatic validation checks on migrated stores."""
    root = repo_root.resolve()
    lex_path = root / "lexicons" / "frozen_urfiyya_lexicon.json"
    ledger = json.loads(ledger_path.read_text(encoding="utf-8"))

    individual_reports: Dict[str, dict] = {}
    annotated_p_objs: List[dict] = []
    annotated_a_objs: List[dict] = []
    raw_p_ids: set = set()
    annotated_p_ids: set = set()
    all_p_ids: set = set()

    total_passages = 0
    total_annotations = 0

    for spec in stores:
        p_path = root / spec.passages_rel
        p_objs = _read_jsonl_objects(p_path)
        total_passages += len(p_objs)

        for obj in p_objs:
            p = PassageRecord.model_validate(obj)
            expected_id = compute_passage_id(p.doc_work_id, p.text_register, p.units)
            if p.passage_id != expected_id:
                raise AssertionError(
                    f"{spec.name}: passage_id '{p.passage_id}' != expected '{expected_id}'"
                )
            all_p_ids.add(p.passage_id)
            if spec.annotations_rel is None:
                raw_p_ids.add(p.passage_id)
            else:
                annotated_p_ids.add(p.passage_id)

        if spec.annotations_rel is not None:
            a_path = root / spec.annotations_rel
            a_objs = _read_jsonl_objects(a_path)
            total_annotations += len(a_objs)
            annotated_p_objs.extend(p_objs)
            annotated_a_objs.extend(a_objs)

            rep = validate_store(
                passages_path=p_path,
                annotations_path=a_path,
                lexicon_path=lex_path,
                require_non_empty=True,
                expected_license_tier="COMMERCIAL_CORE",
            )
            if not rep.is_valid:
                raise AssertionError(
                    f"Individual store validation failed for {spec.name}:\n{rep.format_summary()}"
                )
            individual_reports[spec.name] = {
                "valid": rep.is_valid,
                "passages": rep.passage_count,
                "units": rep.unit_count,
                "annotations": rep.annotation_count,
                "loci": rep.locus_count,
                "hard_negative_cues": rep.hard_negative_count,
            }

    assert total_passages == 250, f"Expected 250 passages, got {total_passages}"
    assert total_annotations == 104, f"Expected 104 annotations, got {total_annotations}"
    assert len(annotated_p_objs) == 100, f"Expected 100 annotated passages, got {len(annotated_p_objs)}"
    assert len(annotated_p_ids) == 100, (
        f"Expected 100 distinct passage_ids across annotated stores, got {len(annotated_p_ids)}"
    )
    assert len(all_p_ids) == 225, f"Expected 225 distinct payload IDs total, got {len(all_p_ids)}"
    overlap_ids = annotated_p_ids & raw_p_ids
    assert len(overlap_ids) == 25, f"Expected 25 raw-to-annotated overlaps, got {len(overlap_ids)}"

    # Combined 5-annotated-store validation
    with tempfile.TemporaryDirectory() as tmpdir:
        comb_p = Path(tmpdir) / "combined_passages.jsonl"
        comb_a = Path(tmpdir) / "combined_annotations.jsonl"
        _write_jsonl_objects(comb_p, annotated_p_objs)
        _write_jsonl_objects(comb_a, annotated_a_objs)
        comb_rep = validate_store(
            passages_path=comb_p,
            annotations_path=comb_a,
            lexicon_path=lex_path,
            require_non_empty=True,
            expected_license_tier="COMMERCIAL_CORE",
        )
        if not comb_rep.is_valid:
            raise AssertionError(
                f"Combined 5-store validation failed:\n{comb_rep.format_summary()}"
            )

    assert len(ledger["mappings"]) == 250

    return {
        "total_passages": total_passages,
        "total_annotations": total_annotations,
        "distinct_annotated_passage_ids": len(annotated_p_ids),
        "distinct_total_payload_ids": len(all_p_ids),
        "raw_to_annotated_overlap_count": len(overlap_ids),
        "individual_stores": individual_reports,
        "combined_annotated_stores": {
            "valid": comb_rep.is_valid,
            "passages": comb_rep.passage_count,
            "units": comb_rep.unit_count,
            "annotations": comb_rep.annotation_count,
            "loci": comb_rep.locus_count,
            "hard_negative_cues": comb_rep.hard_negative_count,
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic, reversible passage identity migration (BAYAN-006C)."
    )
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root directory",
    )
    parser.add_argument(
        "--ledger",
        default=DEFAULT_LEDGER_REL,
        help=f"Migration ledger path relative to repo root (default: {DEFAULT_LEDGER_REL})",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--apply", action="store_true", help="Apply migration and verify")
    mode.add_argument("--rollback", action="store_true", help="Reverse migration using ledger")
    mode.add_argument("--verify-only", action="store_true", help="Verify already-migrated stores")
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve()
    ledger_path = Path(args.ledger)
    if not ledger_path.is_absolute():
        ledger_path = root / ledger_path

    if args.rollback:
        res = rollback_stores(root, ledger_path)
    elif args.verify_only:
        res = verify_migration(root, ledger_path)
    elif args.apply:
        migrate_stores(root, ledger_path)
        res = verify_migration(root, ledger_path)
    else:
        raise ValueError("Specify one of --apply, --rollback, or --verify-only")

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
