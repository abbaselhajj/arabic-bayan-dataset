"""Dataset verification, loading, and leakage-free grouped CV split construction for BAYAN-013A."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FAMILIES: tuple[str, ...] = (
    "TASHBIH",
    "ISTIARA",
    "MAJAZ_MURSAL",
    "KINAYA",
    "MAJAZ_AQLI",
)

EXPECTED_ZIP_SHA256 = "161759813b859830e42e94d7db8bc8e0d2b34b2d2f7876aaf296cfaeb4b2e170"


@dataclass(frozen=True)
class DatasetBundle:
    """Loaded BAYAN v0.1 exports and manifests."""

    data_dir: Path
    manifest: dict[str, Any]
    grouped_cv_manifest: dict[str, Any]
    proposed_split_manifest: dict[str, Any]
    task1: list[dict[str, Any]]
    task2: list[dict[str, Any]]
    task3: list[dict[str, Any]]
    task4: list[dict[str, Any]]
    task5: list[dict[str, Any]]
    by_cid_t1: dict[str, dict[str, Any]]
    by_cid_t2: dict[str, dict[str, Any]]
    by_cid_t3: dict[str, dict[str, Any]]
    by_cid_t4: dict[str, dict[str, Any]]
    by_cid_t5: dict[str, dict[str, Any]]


@dataclass(frozen=True)
class FoldData:
    """Single outer CV fold with strictly disjoint leakage groups."""

    fold: int
    held_out_leakage_groups: tuple[str, ...]
    train_cids: tuple[str, ...]
    eval_cids: tuple[str, ...]
    inventory: dict[str, Any]


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def verify_dataset_bundle(
    data_dir: Path,
    zip_path: Path | None = None,
    expected_zip_sha256: str = EXPECTED_ZIP_SHA256,
) -> dict[str, Any]:
    """Verify archive checksum (if provided), manifest file checksums, and expected inventory."""
    data_dir = Path(data_dir)
    manifest_path = data_dir / "dataset_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    zip_check: dict[str, Any] = {"checked": False}
    if zip_path is not None and Path(zip_path).exists():
        actual_zip_sha = hashlib.sha256(Path(zip_path).read_bytes()).hexdigest()
        zip_check = {
            "checked": True,
            "path": str(zip_path),
            "expected_sha256": expected_zip_sha256,
            "actual_sha256": actual_zip_sha,
            "match": actual_zip_sha == expected_zip_sha256,
        }
        if not zip_check["match"]:
            raise ValueError(
                f"Zip SHA-256 mismatch: expected {expected_zip_sha256}, got {actual_zip_sha}"
            )

    mismatches: list[dict[str, Any]] = []
    for rel_path, info in manifest["files"].items():
        file_path = data_dir / rel_path
        if not file_path.exists():
            mismatches.append({"file": rel_path, "error": "missing"})
            continue
        raw = file_path.read_bytes()
        actual_sha = hashlib.sha256(raw).hexdigest()
        actual_bytes = len(raw)
        if actual_sha != info["sha256"] or actual_bytes != info["bytes"]:
            mismatches.append(
                {
                    "file": rel_path,
                    "expected_sha256": info["sha256"],
                    "actual_sha256": actual_sha,
                    "expected_bytes": info["bytes"],
                    "actual_bytes": actual_bytes,
                }
            )
    if mismatches:
        raise ValueError(f"Manifest checksum mismatches: {mismatches}")

    t1 = _read_jsonl(data_dir / "exports" / "task1_figurative_vs_literal.jsonl")
    t3 = _read_jsonl(data_dir / "exports" / "task3_typed_locus_extraction.jsonl")
    label_counts = Counter(r["label"] for r in t1)
    primary_loci_count = sum(len(r["primary_view"]["loci"]) for r in t3)

    inventory = {
        "dataset_version": manifest["dataset_version"],
        "primary_candidates_count": manifest["primary_candidates_count"],
        "compiled_annotations": manifest["compiled_annotations"],
        "compiled_passages": manifest["compiled_passages"],
        "figurative_targets": label_counts["FIGURATIVE"],
        "literal_negative_targets": label_counts["LITERAL_NEGATIVE"],
        "primary_figurative_loci": primary_loci_count,
        "quarantined_count": manifest["quarantined_count"],
        "independent_evaluation_candidates": manifest["independent_evaluation_candidates"],
    }

    expected_inventory = {
        "primary_candidates_count": 619,
        "compiled_annotations": 572,
        "compiled_passages": 526,
        "figurative_targets": 372,
        "literal_negative_targets": 200,
        "primary_figurative_loci": 476,
        "quarantined_count": 47,
        "independent_evaluation_candidates": 50,
    }
    for k, v in expected_inventory.items():
        if inventory[k] != v:
            raise ValueError(f"Inventory mismatch for {k}: expected {v}, got {inventory[k]}")

    return {
        "zip_check": zip_check,
        "manifest_files_verified": len(manifest["files"]),
        "manifest_mismatches": 0,
        "inventory": inventory,
        "bayan_010c_032_quarantine_diagnostic": inspect_bayan_010c_032(data_dir),
    }


def inspect_bayan_010c_032(data_dir: Path) -> dict[str, Any]:
    """Inspect the known mechanical quarantine issue on BAYAN-010C-032 without modifying data."""
    q_path = Path(data_dir) / "quarantined.jsonl"
    for record in _read_jsonl(q_path):
        if record.get("candidate_id") == "BAYAN-010C-032":
            oc = record.get("original_candidate", {})
            fe = oc.get("field_evidence", [])
            orphaned = [
                {"index": idx, **entry}
                for idx, entry in enumerate(fe)
                if "extensions[0]" in entry.get("field_path", "")
            ]
            return {
                "candidate_id": "BAYAN-010C-032",
                "outcome": record.get("outcome"),
                "reasons": record.get("reasons", []),
                "orphaned_field_evidence_entries": orphaned,
                "mechanical_correction": (
                    "Remove the 3 orphaned field_evidence entries referencing "
                    "interpretations[0].loci[1].analyses[0].frame.extensions[0].{kind,selectors,gloss_ar} "
                    "(indices 30, 31, 32) because frame.extensions is empty ([])."
                ),
            }
    return {"candidate_id": "BAYAN-010C-032", "found": False}


def load_dataset_bundle(data_dir: Path) -> DatasetBundle:
    """Load all five BAYAN v0.1 experimental exports and split manifests."""
    data_dir = Path(data_dir)
    manifest = json.loads((data_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
    grouped_cv = json.loads((data_dir / "grouped_cv_manifest.json").read_text(encoding="utf-8"))
    proposed_split = json.loads((data_dir / "proposed_split_manifest.json").read_text(encoding="utf-8"))

    t1 = _read_jsonl(data_dir / "exports" / "task1_figurative_vs_literal.jsonl")
    t2 = _read_jsonl(data_dir / "exports" / "task2_rhetorical_family_multilabel.jsonl")
    t3 = _read_jsonl(data_dir / "exports" / "task3_typed_locus_extraction.jsonl")
    t4 = _read_jsonl(data_dir / "exports" / "task4_explicit_surface_components.jsonl")
    t5 = _read_jsonl(data_dir / "exports" / "task5_implicit_conceptual_components.jsonl")

    return DatasetBundle(
        data_dir=data_dir,
        manifest=manifest,
        grouped_cv_manifest=grouped_cv,
        proposed_split_manifest=proposed_split,
        task1=t1,
        task2=t2,
        task3=t3,
        task4=t4,
        task5=t5,
        by_cid_t1={r["candidate_id"]: r for r in t1},
        by_cid_t2={r["candidate_id"]: r for r in t2},
        by_cid_t3={r["candidate_id"]: r for r in t3},
        by_cid_t4={r["candidate_id"]: r for r in t4},
        by_cid_t5={r["candidate_id"]: r for r in t5},
    )


def build_context_marked_text(record: dict[str, Any]) -> str:
    """Build context-aware text_base with the target unit explicitly marked."""
    target_uid = record["target_unit_id"]
    units = record.get("units") or []
    if not units:
        return f"[TARGET] {record['text_base']} [/TARGET]"
    parts: list[str] = []
    for unit in units:
        u_text = unit["text_base"]
        if unit["unit_id"] == target_uid:
            parts.append(f"[TARGET] {u_text} [/TARGET]")
        else:
            parts.append(u_text)
    return " ".join(parts)


def build_cv_folds(bundle: DatasetBundle) -> list[FoldData]:
    """Construct the 5 grouped CV folds with zero leakage-group overlap between train and eval."""
    folds: list[FoldData] = []
    all_records = bundle.task1
    for fold_spec in bundle.grouped_cv_manifest["folds"]:
        fold_idx = int(fold_spec["fold"])
        held_out_lgs = set(fold_spec["leakage_group_ids"])
        eval_cids = tuple(fold_spec["candidate_ids"])
        eval_cid_set = set(eval_cids)

        train_records = [
            r for r in all_records if r["leakage_group_id"] not in held_out_lgs
        ]
        eval_records = [bundle.by_cid_t1[cid] for cid in eval_cids]

        # Assert strict leakage-group isolation
        train_lgs = {r["leakage_group_id"] for r in train_records}
        overlap = train_lgs & held_out_lgs
        if overlap:
            raise AssertionError(f"Fold {fold_idx} leakage group overlap: {overlap}")
        if any(r["candidate_id"] in eval_cid_set for r in train_records):
            raise AssertionError(f"Fold {fold_idx} candidate overlap between train and eval")

        train_lgs_count = len(train_lgs)
        train_labels = dict(Counter(r["label"] for r in train_records))
        eval_labels = dict(Counter(r["label"] for r in eval_records))
        train_registers = dict(Counter(r["text_register"] for r in train_records))
        eval_registers = dict(Counter(r["text_register"] for r in eval_records))
        train_origins = dict(Counter(r["source_origin_class"] for r in train_records))
        eval_origins = dict(Counter(r["source_origin_class"] for r in eval_records))

        inventory = {
            "fold": fold_idx,
            "held_out_leakage_groups_count": len(held_out_lgs),
            "train_leakage_groups_count": train_lgs_count,
            "train_records": len(train_records),
            "eval_records": len(eval_records),
            "train_labels": train_labels,
            "eval_labels": eval_labels,
            "train_registers": train_registers,
            "eval_registers": eval_registers,
            "train_source_origins": train_origins,
            "eval_source_origins": eval_origins,
        }
        folds.append(
            FoldData(
                fold=fold_idx,
                held_out_leakage_groups=tuple(sorted(held_out_lgs)),
                train_cids=tuple(r["candidate_id"] for r in train_records),
                eval_cids=eval_cids,
                inventory=inventory,
            )
        )
    return folds
