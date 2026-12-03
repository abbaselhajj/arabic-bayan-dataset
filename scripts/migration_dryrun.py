#!/usr/bin/env python3
"""Read-only deterministic passage identity migration dry-run utility (BAYAN-006B).

Reads the committed stores (`samples`, `pilot_50`, `wild_batch_01`, `wild_batch_02`,
`gold_batch_03`, `raw_pool`) without mutating any input file, computes
`compute_passage_id(...)` for every passage row, preserves store-local annotation
associations and original `annotation_id`s, distinguishes ID collisions vs
duplicate payloads, verifies invariants programmatically, and writes a JSONL
mapping manifest to a destination outside `data/`.
"""

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Dict, List, Optional, Sequence, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.identity import (  # noqa: E402
    canonical_passage_preimage,
    compute_passage_id,
)
from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord  # noqa: E402


@dataclass(frozen=True)
class StoreSpec:
    name: str
    passages_rel: str
    annotations_rel: Optional[str]


DEFAULT_STORES: Tuple[StoreSpec, ...] = (
    StoreSpec("samples", "data/samples/passages.jsonl", "data/samples/annotations.jsonl"),
    StoreSpec("pilot_50", "data/pilot_50/passages.jsonl", "data/pilot_50/annotations.jsonl"),
    StoreSpec("wild_batch_01", "data/wild_batch_01/passages.jsonl", "data/wild_batch_01/annotations.jsonl"),
    StoreSpec("wild_batch_02", "data/wild_batch_02/passages.jsonl", "data/wild_batch_02/annotations.jsonl"),
    StoreSpec("gold_batch_03", "data/gold_batch_03/passages.jsonl", "data/gold_batch_03/annotations.jsonl"),
    StoreSpec("raw_pool", "data/raw_pool/passages_raw.jsonl", None),
)

WIKISOURCE_REVID_RE = re.compile(r"(?:oldid=|revid=)(\d+)")
DOAJ_ISSN_RE = re.compile(r"ISSN:([0-9X-]+)", re.IGNORECASE)
DOAJ_ID_RE = re.compile(r"DOAJ:([A-Za-z0-9_-]+)")
URL_RE = re.compile(r"https?://\S+")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_provenance_metadata(source_provenance: str) -> Tuple[Dict[str, str], List[str]]:
    """Extract explicitly present provenance/revision tokens without inventing missing data."""
    parsed: Dict[str, str] = {}
    flags: List[str] = []

    url_match = URL_RE.search(source_provenance)
    if url_match:
        parsed["source_url"] = url_match.group(0).rstrip(")")
    else:
        flags.append("MISSING_SOURCE_URL")

    rev_match = WIKISOURCE_REVID_RE.search(source_provenance)
    if rev_match:
        parsed["wikisource_revid"] = rev_match.group(1)

    issn_match = DOAJ_ISSN_RE.search(source_provenance)
    if issn_match:
        parsed["doaj_issn"] = issn_match.group(1)

    doaj_match = DOAJ_ID_RE.search(source_provenance)
    if doaj_match:
        parsed["doaj_article_id"] = doaj_match.group(1)

    if "wikisource_revid" not in parsed and "doaj_article_id" not in parsed:
        flags.append("MISSING_SOURCE_REVISION_ID")

    if not url_match and not rev_match and not doaj_match:
        flags.append("GENERIC_OR_UNANCHORED_PROVENANCE")

    return parsed, flags


def _read_jsonl_records(path: Path) -> List[dict]:
    if not path.is_file():
        raise FileNotFoundError(f"Required input file not found: {path}")
    rows: List[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s:
            rows.append(json.loads(s))
    return rows


def run_dry_run(
    repo_root: Path,
    output_path: Path,
    stores: Sequence[StoreSpec] = DEFAULT_STORES,
) -> dict:
    """Execute read-only identity migration dry-run and write JSONL manifest to `output_path`."""
    resolved_repo = repo_root.resolve()
    resolved_out = output_path.resolve()
    data_dir = (resolved_repo / "data").resolve()
    try:
        resolved_out.relative_to(data_dir)
        raise ValueError(
            f"Refusing to write manifest inside data directory '{data_dir}': {resolved_out}"
        )
    except ValueError as exc:
        if "Refusing to write manifest" in str(exc):
            raise

    # Record pre-run SHA-256 of every input file to prove zero mutation
    input_hashes_before: Dict[str, str] = {}
    raw_store_data = []

    for spec in stores:
        p_path = resolved_repo / spec.passages_rel
        p_bytes = p_path.read_bytes()
        input_hashes_before[spec.passages_rel] = _sha256_bytes(p_bytes)
        p_records = [PassageRecord.model_validate(obj) for obj in _read_jsonl_records(p_path)]

        a_records: List[UnitAnnotationRecord] = []
        if spec.annotations_rel is not None:
            a_path = resolved_repo / spec.annotations_rel
            a_bytes = a_path.read_bytes()
            input_hashes_before[spec.annotations_rel] = _sha256_bytes(a_bytes)
            a_records = [
                UnitAnnotationRecord.model_validate(obj)
                for obj in _read_jsonl_records(a_path)
            ]

        raw_store_data.append((spec, p_records, a_records))

    # First pass: validate store-local associations, compute proposed IDs, and check preimage bijection
    preimage_by_proposed_id: Dict[str, bytes] = {}
    old_id_occurrences: Dict[str, List[dict]] = defaultdict(list)
    payload_id_occurrences: Dict[str, List[dict]] = defaultdict(list)

    staged_entries: List[dict] = []
    total_passages = 0
    total_annotations = 0

    for spec, p_records, a_records in raw_store_data:
        store_passages_by_id: Dict[str, PassageRecord] = {}
        store_unit_ids_by_pid: Dict[str, set] = {}
        anns_by_pid: Dict[str, List[UnitAnnotationRecord]] = defaultdict(list)

        for p in p_records:
            if p.passage_id in store_passages_by_id:
                raise ValueError(
                    f"Duplicate passage_id '{p.passage_id}' within store '{spec.name}'"
                )
            store_passages_by_id[p.passage_id] = p
            store_unit_ids_by_pid[p.passage_id] = {u.unit_id for u in p.units}

        for a in a_records:
            if a.passage_id not in store_passages_by_id:
                raise ValueError(
                    f"Annotation '{a.annotation_id}' in '{spec.name}' references missing passage_id '{a.passage_id}'"
                )
            if a.target_unit_id not in store_unit_ids_by_pid[a.passage_id]:
                raise ValueError(
                    f"Annotation '{a.annotation_id}' in '{spec.name}' references missing target_unit_id "
                    f"'{a.target_unit_id}' in passage '{a.passage_id}'"
                )
            anns_by_pid[a.passage_id].append(a)
            total_annotations += 1

        for row_idx, p in enumerate(p_records):
            total_passages += 1
            preimage = canonical_passage_preimage(
                doc_work_id=p.doc_work_id,
                text_register=p.text_register,
                units=p.units,
            )
            proposed_id = compute_passage_id(
                doc_work_id=p.doc_work_id,
                text_register=p.text_register,
                units=p.units,
            )
            if proposed_id in preimage_by_proposed_id:
                if preimage_by_proposed_id[proposed_id] != preimage:
                    raise AssertionError(
                        f"Hash collision detected for proposed_id={proposed_id}!"
                    )
            else:
                preimage_by_proposed_id[proposed_id] = preimage

            parsed_rev, prov_flags = parse_provenance_metadata(p.source_provenance)
            unit_hashes = [
                {
                    "unit_id": u.unit_id,
                    "unit_kind": u.unit_kind,
                    "text_base_sha256": _sha256_text(u.text_base),
                }
                for u in p.units
            ]
            local_anns = anns_by_pid.get(p.passage_id, [])
            orig_anns = [
                {
                    "annotation_id": a.annotation_id,
                    "target_unit_id": a.target_unit_id,
                    "original_target": f"{a.passage_id}/{a.target_unit_id}",
                }
                for a in local_anns
            ]
            prop_targets = [
                {
                    "annotation_id": a.annotation_id,
                    "target_unit_id": a.target_unit_id,
                    "proposed_target": f"{proposed_id}/{a.target_unit_id}",
                }
                for a in local_anns
            ]

            entry = {
                "origin_store": spec.name,
                "is_annotated_store": spec.annotations_rel is not None,
                "input_passages_file": spec.passages_rel,
                "input_annotations_file": spec.annotations_rel,
                "store_row_index": row_idx,
                "original_passage_id": p.passage_id,
                "proposed_passage_id": proposed_id,
                "original_work_id": p.doc_work_id,
                "text_register": p.text_register,
                "source_provenance": p.source_provenance,
                "parsed_revision_info": parsed_rev,
                "provenance_flags": prov_flags,
                "ordered_unit_base_hashes": unit_hashes,
                "original_annotations": orig_anns,
                "proposed_annotation_targets": prop_targets,
            }
            staged_entries.append(entry)

            old_id_occurrences[p.passage_id].append(
                {
                    "origin_store": spec.name,
                    "proposed_passage_id": proposed_id,
                    "original_work_id": p.doc_work_id,
                }
            )
            payload_id_occurrences[proposed_id].append(
                {
                    "origin_store": spec.name,
                    "is_annotated_store": spec.annotations_rel is not None,
                    "original_passage_id": p.passage_id,
                    "original_work_id": p.doc_work_id,
                }
            )

    # Second pass: classify collisions, expected raw/annotated overlap, and multi-occurrence payloads
    conflicting_old_ids = set()
    duplicate_payload_ids_annotated = set()
    expected_raw_annotated_overlap_ids = set()
    multi_occurrence_payload_ids = set()

    for old_id, occs in old_id_occurrences.items():
        distinct_proposed = {o["proposed_passage_id"] for o in occs}
        if len(distinct_proposed) > 1:
            conflicting_old_ids.add(old_id)

    for prop_id, occs in payload_id_occurrences.items():
        if len(occs) > 1:
            multi_occurrence_payload_ids.add(prop_id)
            annotated_stores = [o["origin_store"] for o in occs if o["is_annotated_store"]]
            raw_stores = [o["origin_store"] for o in occs if not o["is_annotated_store"]]
            if len(annotated_stores) > 1:
                duplicate_payload_ids_annotated.add(prop_id)
            if annotated_stores and raw_stores:
                expected_raw_annotated_overlap_ids.add(prop_id)

    manifest_rows: List[dict] = []
    for entry in staged_entries:
        old_id = entry["original_passage_id"]
        prop_id = entry["proposed_passage_id"]
        relation_flags: List[str] = []

        old_peers = [
            o
            for o in old_id_occurrences[old_id]
            if o["proposed_passage_id"] != prop_id
        ]
        if old_peers:
            relation_flags.append("CONFLICTING_OLD_ID_DIFFERENT_PAYLOAD")

        payload_peers = [
            o
            for o in payload_id_occurrences[prop_id]
            if not (
                o["origin_store"] == entry["origin_store"]
                and o["original_passage_id"] == old_id
            )
        ]
        if prop_id in duplicate_payload_ids_annotated:
            relation_flags.append("IDENTICAL_PAYLOAD_MULTIPLE_ANNOTATED_STORES")
        if prop_id in expected_raw_annotated_overlap_ids:
            relation_flags.append("EXPECTED_RAW_ANNOTATED_OVERLAP")
        if prop_id in multi_occurrence_payload_ids:
            relation_flags.append("POTENTIAL_DISTINCT_OCCURRENCE_SAME_PAYLOAD")

        manifest_rows.append(
            {
                **entry,
                "collision_and_overlap_flags": relation_flags,
                "conflicting_old_id_peers": old_peers,
                "same_payload_peers": payload_peers,
            }
        )

    # Verify all input files remained byte-for-byte unchanged
    for rel_path, before_hash in input_hashes_before.items():
        after_hash = _sha256_bytes((resolved_repo / rel_path).read_bytes())
        if after_hash != before_hash:
            raise RuntimeError(f"Input file mutated unexpectedly: {rel_path}")

    resolved_out.parent.mkdir(parents=True, exist_ok=True)
    jsonl_content = "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in manifest_rows
    )
    resolved_out.write_text(jsonl_content, encoding="utf-8")

    # Post-write check: every input file still untouched
    for rel_path, before_hash in input_hashes_before.items():
        after_hash = _sha256_bytes((resolved_repo / rel_path).read_bytes())
        if after_hash != before_hash:
            raise RuntimeError(f"Input file mutated after manifest write: {rel_path}")

    return {
        "output_path": str(resolved_out),
        "manifest_sha256": _sha256_bytes(resolved_out.read_bytes()),
        "mapped_passages": total_passages,
        "mapped_annotations": total_annotations,
        "distinct_proposed_payload_ids": len(preimage_by_proposed_id),
        "conflicting_old_ids_count": len(conflicting_old_ids),
        "conflicting_old_ids": sorted(conflicting_old_ids),
        "expected_raw_annotated_overlap_count": len(expected_raw_annotated_overlap_ids),
        "duplicate_payload_multiple_annotated_stores_count": len(duplicate_payload_ids_annotated),
        "multi_occurrence_payload_count": len(multi_occurrence_payload_ids),
        "input_files_verified_unchanged": len(input_hashes_before),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only deterministic passage identity migration dry-run (BAYAN-006B)."
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Destination JSONL manifest path outside data/ (e.g. /tmp/BAYAN-006B_IDENTITY_MAPPING.jsonl)",
    )
    parser.add_argument(
        "--repo-root",
        default=str(REPO_ROOT),
        help="Repository root directory (default: detected repo root)",
    )
    args = parser.parse_args(argv)

    summary = run_dry_run(repo_root=Path(args.repo_root), output_path=Path(args.output))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
