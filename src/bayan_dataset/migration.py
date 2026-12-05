"""Lossless migration adapter between BGRG v2.1.0, v2.2.0-exp, and v2.2.0."""

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord


def _uses_v22_features_in_annotation(ann: Dict[str, Any]) -> bool:
    """Return True if an annotation dict uses any BGRG v2.2.0 feature."""
    target_unit_id = ann.get("target_unit_id")
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            if loc.get("context_dependency_kind") is not None:
                return True
            for cand in loc.get("analyses") or []:
                frame = cand.get("frame") or {}
                ftype = frame.get("frame_type")
                qarina = frame.get("qarina") or {}
                if qarina.get("clue_nature") in ("HALIYYA_MAQAMIYYA", "URFIYYA_SHARIYYA"):
                    return True
                if ftype == "KINAYA":
                    tgt = frame.get("target") or {}
                    if tgt.get("relational_predicate") is not None:
                        return True
                if ftype == "TASHBIH" and frame.get("pairing_topology") == "MALFUF":
                    pairings = frame.get("pairings") or []
                    m_ends = [
                        s.get("end", 0)
                        for p in pairings
                        for s in (p.get("mushabbah") or {}).get("extent_slices") or []
                    ]
                    mb_starts = [
                        s.get("start", 0)
                        for p in pairings
                        for s in (p.get("mushabbah_bihi") or {}).get("extent_slices") or []
                    ]
                    if m_ends and mb_starts and max(m_ends) > min(mb_starts):
                        return True
                # Check external non-qarina slices
                if _has_external_non_qarina_slice(frame, target_unit_id):
                    return True
    return False


def _has_external_non_qarina_slice(obj: Any, target_unit_id: Optional[str]) -> bool:
    if isinstance(obj, dict):
        if "clue_nature" in obj and "anchor_slices" in obj:
            return False
        if "unit_id" in obj and "start" in obj and "end" in obj and "text" in obj:
            return target_unit_id is not None and obj["unit_id"] != target_unit_id
        return any(_has_external_non_qarina_slice(v, target_unit_id) for v in obj.values())
    if isinstance(obj, list):
        return any(_has_external_non_qarina_slice(v, target_unit_id) for v in obj)
    return False


def detect_required_annotation_version(
    ann: Dict[str, Any],
    passage: Optional[Dict[str, Any]] = None,
) -> str:
    """Detect whether a record requires '2.2.0' or can remain '2.1.0'."""
    if passage is not None and (passage.get("license_spdx") == "CC-BY-2.5"):
        return "2.2.0"
    if _uses_v22_features_in_annotation(ann):
        return "2.2.0"
    current = ann.get("schema_version")
    if current in ("2.2.0", "2.2.0-exp"):
        return "2.2.0"
    return "2.1.0"


def migrate_candidate_input_to_v22(
    cand: Dict[str, Any],
    *,
    force: bool = False,
) -> Dict[str, Any]:
    """Non-destructively upgrade a candidate dict to bayan-review-candidate/v2.2."""
    out = deepcopy(cand)
    cur = out.get("input_schema_version", "bayan-review-candidate/v1")
    if force or cur in ("bayan-review-candidate/v1", "bayan-review-candidate/v2.2-exp"):
        out["input_schema_version"] = "bayan-review-candidate/v2.2"
    return out


def migrate_passage_record(
    passage: Dict[str, Any],
    *,
    target_version: str = "2.2.0",
    validate: bool = True,
) -> Dict[str, Any]:
    """Losslessly migrate a PassageRecord dict to target_version."""
    out = deepcopy(passage)
    out["schema_version"] = target_version
    if validate:
        PassageRecord.model_validate(out)
    return out


def migrate_annotation_record(
    ann: Dict[str, Any],
    *,
    target_version: str = "2.2.0",
    validate: bool = True,
) -> Dict[str, Any]:
    """Losslessly migrate a UnitAnnotationRecord dict to target_version."""
    out = deepcopy(ann)
    out["schema_version"] = target_version
    if validate:
        UnitAnnotationRecord.model_validate(out)
    return out


def migrate_store_directory(
    input_dir: Union[str, Path],
    output_dir: Union[str, Path],
    *,
    target_version: str = "2.2.0",
) -> Dict[str, int]:
    """Migrate passages.jsonl and annotations.jsonl in a store directory."""
    in_path = Path(input_dir)
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    p_count = 0
    a_count = 0
    with (in_path / "passages.jsonl").open("r", encoding="utf-8") as fin, (
        out_path / "passages.jsonl"
    ).open("w", encoding="utf-8") as fout:
        for line in fin:
            if not line.strip():
                continue
            rec = migrate_passage_record(json.loads(line), target_version=target_version)
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            p_count += 1

    with (in_path / "annotations.jsonl").open("r", encoding="utf-8") as fin, (
        out_path / "annotations.jsonl"
    ).open("w", encoding="utf-8") as fout:
        for line in fin:
            if not line.strip():
                continue
            rec = migrate_annotation_record(json.loads(line), target_version=target_version)
            fout.write(json.dumps(rec, ensure_ascii=False) + "\n")
            a_count += 1

    return {"passages_migrated": p_count, "annotations_migrated": a_count}
