"""Frozen BAYAN v0.5 dataset verification, leakage-integrity checks, supervision views, and context preparation."""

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

EXPECTED_V05_ZIP_SHA256 = "b75901558c1a4ac71d7a5f2bebc1d213840168e536f178157456ae3233a111d1"

EXPECTED_V05_COUNTS: dict[str, int] = {
    "primary_candidates_count": 1418,
    "compiled_annotations": 1333,
    "quarantined_count": 85,
    "train": 1150,
    "dev": 74,
    "test_provisional": 109,
    "primary_loci_count": 941,
    "frozen_holdout_registry_count": 87,
}


@dataclass(frozen=True)
class BayanV05Bundle:
    """Loaded frozen BAYAN v0.5 dataset artifacts (excluding reserved eval texts)."""

    data_dir: Path
    manifest: dict[str, Any]
    proposed_split_manifest: dict[str, Any]
    task1: list[dict[str, Any]]
    task2: list[dict[str, Any]]
    by_cid_t1: dict[str, dict[str, Any]]
    by_cid_t2: dict[str, dict[str, Any]]
    frozen_holdout_passage_ids: frozenset[str]
    reserved_eval_passage_ids: frozenset[str]
    reserved_eval_candidate_ids: frozenset[str]
    unverified_adjacency_cids: frozenset[str]


@dataclass(frozen=True)
class PreparedExample:
    """Single prepared example with preserved metadata, supervision views, and inputs."""

    candidate_id: str
    annotation_id: str
    passage_id: str
    target_unit_id: str
    leakage_group_id: str
    split: str
    text_register: str
    source_origin_class: str
    representative_weight: float
    original_text_base: str
    original_text_display: str
    target_only_text: str
    context_aware_text: str
    context_status: str
    has_verified_context: bool
    preferred_binary_label: str
    preferred_families: tuple[str, ...]
    preferred_multihot: tuple[int, ...]
    alternative_binary_label: str
    alternative_families: tuple[str, ...]
    alternative_multihot: tuple[int, ...]
    interpretation_count: int
    preferred_vs_alternative_conflict: bool
    original_review_status: str


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def verify_v05_dataset_bundle(
    data_dir: Path,
    zip_path: Path | None = None,
    expected_zip_sha256: str = EXPECTED_V05_ZIP_SHA256,
) -> dict[str, Any]:
    """Verify archive SHA-256 (if provided), manifest file checksums, and expected v0.5 counts."""
    data_dir = Path(data_dir)
    manifest_path = data_dir / "dataset_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing dataset_manifest.json in {data_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if manifest.get("dataset_version") != "BAYAN_internal_research_v0.5":
        raise ValueError(f"Unexpected dataset_version: {manifest.get('dataset_version')}")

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
    split_counts = Counter(r["proposed_split"] for r in t1)
    primary_loci_count = sum(len(r["primary_view"]["loci"]) for r in t3)

    actual_counts = {
        "primary_candidates_count": manifest["primary_candidates_count"],
        "compiled_annotations": manifest["compiled_annotations"],
        "quarantined_count": manifest["quarantined_count"],
        "train": split_counts["train"],
        "dev": split_counts["dev"],
        "test_provisional": split_counts["test_provisional"],
        "primary_loci_count": primary_loci_count,
    }
    for key, val in actual_counts.items():
        if val != EXPECTED_V05_COUNTS[key]:
            raise ValueError(f"Expected {key}={EXPECTED_V05_COUNTS[key]}, got {val}")

    return {
        "dataset_version": manifest["dataset_version"],
        "zip_check": zip_check,
        "manifest_files_verified": len(manifest["files"]),
        "counts": actual_counts,
    }


def _extract_unverified_adjacency_cids(data_dir: Path) -> frozenset[str]:
    """Identify candidates flagged with UNVERIFIED_POST_FILTER_ADJACENCY without modifying corpus."""
    cids: set[str] = set()
    cand_path = data_dir / "consolidated_primary_candidates.jsonl"
    if cand_path.exists():
        with cand_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if "UNVERIFIED_POST_FILTER_ADJACENCY" in line:
                    obj = json.loads(line)
                    if "candidate_id" in obj:
                        cids.add(obj["candidate_id"])
    return frozenset(cids)


def load_v05_bundle(data_dir: Path) -> BayanV05Bundle:
    """Load frozen BAYAN v0.5 exports and isolation registries (IDs only for reserved eval)."""
    data_dir = Path(data_dir)
    manifest = json.loads((data_dir / "dataset_manifest.json").read_text(encoding="utf-8"))
    split_manifest = json.loads((data_dir / "proposed_split_manifest.json").read_text(encoding="utf-8"))
    t1 = _read_jsonl(data_dir / "exports" / "task1_figurative_vs_literal.jsonl")
    t2 = _read_jsonl(data_dir / "exports" / "task2_rhetorical_family_multilabel.jsonl")

    holdout_rows = _read_jsonl(data_dir / "frozen_holdout_registry.jsonl")
    holdout_pids = frozenset(r["passage_id"] for r in holdout_rows if "passage_id" in r)

    # Read ONLY IDs from reserved evaluation file for leakage assertion; never access text/answers.
    reserved_pids: set[str] = set()
    reserved_cids: set[str] = set()
    res_path = data_dir / "corrected_combined_evaluation_reservation.jsonl"
    if res_path.exists():
        with res_path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if "passage_id" in obj:
                    reserved_pids.add(obj["passage_id"])
                if "candidate_id" in obj:
                    reserved_cids.add(obj["candidate_id"])

    unverified_cids = _extract_unverified_adjacency_cids(data_dir)

    return BayanV05Bundle(
        data_dir=data_dir,
        manifest=manifest,
        proposed_split_manifest=split_manifest,
        task1=t1,
        task2=t2,
        by_cid_t1={r["candidate_id"]: r for r in t1},
        by_cid_t2={r["candidate_id"]: r for r in t2},
        frozen_holdout_passage_ids=holdout_pids,
        reserved_eval_passage_ids=frozenset(reserved_pids),
        reserved_eval_candidate_ids=frozenset(reserved_cids),
        unverified_adjacency_cids=unverified_cids,
    )


def validate_split_and_leakage_integrity(bundle: BayanV05Bundle) -> dict[str, Any]:
    """Validate split memberships, leakage-group disjointness, and holdout/reserved exclusions."""
    if len(bundle.task1) != len(bundle.task2):
        raise ValueError(f"Task1 ({len(bundle.task1)}) and Task2 ({len(bundle.task2)}) length mismatch")

    cids_t1 = {r["candidate_id"] for r in bundle.task1}
    cids_t2 = {r["candidate_id"] for r in bundle.task2}
    if cids_t1 != cids_t2 or len(cids_t1) != len(bundle.task1):
        raise ValueError("Candidate ID mismatch or duplicate candidate_ids between Task1 and Task2")

    splits: dict[str, list[dict[str, Any]]] = {"train": [], "dev": [], "test_provisional": []}
    for r in bundle.task1:
        sp = r["proposed_split"]
        if sp not in splits:
            raise ValueError(f"Unexpected split '{sp}' for {r['candidate_id']}")
        splits[sp].append(r)

    if (
        len(splits["train"]) != EXPECTED_V05_COUNTS["train"]
        or len(splits["dev"]) != EXPECTED_V05_COUNTS["dev"]
        or len(splits["test_provisional"]) != EXPECTED_V05_COUNTS["test_provisional"]
    ):
        raise ValueError(
            f"Unexpected split counts: train={len(splits['train'])}, "
            f"dev={len(splits['dev'])}, test_provisional={len(splits['test_provisional'])}"
        )

    lg_by_split = {sp: {r["leakage_group_id"] for r in rows} for sp, rows in splits.items()}
    pid_by_split = {sp: {r["passage_id"] for r in rows} for sp, rows in splits.items()}
    cid_by_split = {sp: {r["candidate_id"] for r in rows} for sp, rows in splits.items()}

    train_dev_lg_overlap = lg_by_split["train"] & lg_by_split["dev"]
    train_test_lg_overlap = lg_by_split["train"] & lg_by_split["test_provisional"]
    dev_test_lg_overlap = lg_by_split["dev"] & lg_by_split["test_provisional"]

    if train_dev_lg_overlap or train_test_lg_overlap or dev_test_lg_overlap:
        raise ValueError(
            f"Leakage group overlap detected: train_dev={len(train_dev_lg_overlap)}, "
            f"train_test={len(train_test_lg_overlap)}, dev_test={len(dev_test_lg_overlap)}"
        )

    train_holdout_pid_overlap = pid_by_split["train"] & bundle.frozen_holdout_passage_ids
    dev_holdout_pid_overlap = pid_by_split["dev"] & bundle.frozen_holdout_passage_ids
    if train_holdout_pid_overlap or dev_holdout_pid_overlap:
        raise ValueError(
            f"Frozen holdout passage_id leaked into train/dev: "
            f"train={len(train_holdout_pid_overlap)}, dev={len(dev_holdout_pid_overlap)}"
        )

    train_dev_pids = pid_by_split["train"] | pid_by_split["dev"]
    train_dev_cids = cid_by_split["train"] | cid_by_split["dev"]
    res_pid_overlap = train_dev_pids & bundle.reserved_eval_passage_ids
    res_cid_overlap = train_dev_cids & bundle.reserved_eval_candidate_ids
    if res_pid_overlap or res_cid_overlap:
        raise ValueError(
            f"Reserved evaluation overlap in train/dev: pid={len(res_pid_overlap)}, cid={len(res_cid_overlap)}"
        )

    # Scholarly textbook references must stay isolated to train
    dev_scholarly = [
        r["candidate_id"] for r in splits["dev"] if r["source_origin_class"] == "SCHOLARLY_TEXTBOOK_REFERENCE"
    ]
    if dev_scholarly:
        raise ValueError(f"SCHOLARLY_TEXTBOOK_REFERENCE found in dev: {dev_scholarly}")

    return {
        "status": "PASSED",
        "total_compiled_records": len(bundle.task1),
        "split_counts": {k: len(v) for k, v in splits.items()},
        "leakage_group_counts": {k: len(v) for k, v in lg_by_split.items()},
        "leakage_group_intersections": {
            "train_vs_dev": len(train_dev_lg_overlap),
            "train_vs_test_provisional": len(train_test_lg_overlap),
            "dev_vs_test_provisional": len(dev_test_lg_overlap),
        },
        "frozen_holdout_registry_count": len(bundle.frozen_holdout_passage_ids),
        "frozen_holdout_in_train_or_dev": 0,
        "reserved_eval_targets_count": len(bundle.reserved_eval_candidate_ids),
        "reserved_eval_in_train_or_dev": 0,
        "scholarly_in_dev_count": 0,
    }


def preprocess_arabic_text(text: str) -> str:
    """Non-destructive whitespace normalization preserving Arabic orthography, morphology, and hamza/alef distinctions."""
    return " ".join(text.split())


def build_verified_context_input(
    record: dict[str, Any],
    unverified_adjacency_cids: frozenset[str] = frozenset(),
) -> tuple[str, str, bool]:
    """Build context-aware input only when unit adjacency and source integrity are verified.

    Falls back to target-only wrapped in [TARGET] ... [/TARGET] if context cannot be verified.
    """
    cid = record["candidate_id"]
    target_text = preprocess_arabic_text(record["text_base"])
    fallback_text = f"[TARGET] {target_text} [/TARGET]"

    if cid in unverified_adjacency_cids:
        return fallback_text, "FALLBACK_UNVERIFIED_POST_FILTER_ADJACENCY", False

    units = record.get("units") or []
    if len(units) <= 1:
        return fallback_text, "FALLBACK_SINGLE_UNIT", False

    target_uid = record.get("target_unit_id")
    unit_indices = [u.get("unit_index") for u in units]
    if any(idx is None for idx in unit_indices) or len(set(unit_indices)) != len(units):
        return fallback_text, "FALLBACK_INVALID_UNIT_INDEX", False

    sorted_units = sorted(units, key=lambda u: int(u["unit_index"]))
    target_pos = next((i for i, u in enumerate(sorted_units) if u.get("unit_id") == target_uid), None)
    if target_pos is None:
        return fallback_text, "FALLBACK_MISSING_TARGET_UNIT", False

    # Verify that unit_id naming (if u_prev / u_next) does not contradict unit_index order
    target_uidx = int(sorted_units[target_pos]["unit_index"])
    for u in sorted_units:
        uid = u.get("unit_id", "")
        uidx = int(u["unit_index"])
        if uid == "u_prev" and uidx >= target_uidx:
            return fallback_text, "FALLBACK_CONTRADICTORY_U_PREV_ORDER", False
        if uid == "u_next" and uidx <= target_uidx:
            return fallback_text, "FALLBACK_CONTRADICTORY_U_NEXT_ORDER", False

    prev_texts = [preprocess_arabic_text(u["text_base"]) for u in sorted_units[:target_pos] if u.get("text_base")]
    next_texts = [preprocess_arabic_text(u["text_base"]) for u in sorted_units[target_pos + 1 :] if u.get("text_base")]

    if not prev_texts and not next_texts:
        return fallback_text, "FALLBACK_EMPTY_ADJACENT_UNITS", False

    parts: list[str] = []
    if prev_texts:
        parts.append(f"[PREV] {' '.join(prev_texts)} [/PREV]")
    parts.append(f"[TARGET] {target_text} [/TARGET]")
    if next_texts:
        parts.append(f"[NEXT] {' '.join(next_texts)} [/NEXT]")
    return " ".join(parts), "VERIFIED_CONTEXT", True


def prepare_examples(
    bundle: BayanV05Bundle,
    allowed_splits: tuple[str, ...] = ("train", "dev"),
) -> list[PreparedExample]:
    """Prepare eligible train/dev examples (never test_provisional or reserved eval)."""
    for sp in allowed_splits:
        if sp not in ("train", "dev"):
            raise ValueError(f"Disallowed split '{sp}' for modeling/evaluation; only train and dev are permitted.")

    examples: list[PreparedExample] = []
    for r1 in bundle.task1:
        sp = r1["proposed_split"]
        if sp not in allowed_splits:
            continue
        cid = r1["candidate_id"]
        r2 = bundle.by_cid_t2[cid]

        pref_fams = tuple(r2["primary_view"]["families"])
        pref_bin = "FIGURATIVE" if len(pref_fams) > 0 else "LITERAL_NEGATIVE"
        pref_mh = tuple(1 if f in pref_fams else 0 for f in FAMILIES)

        alt_fams = tuple(r2.get("all_families", []))
        alt_bin = "FIGURATIVE" if len(alt_fams) > 0 else "LITERAL_NEGATIVE"
        alt_mh = tuple(1 if f in alt_fams else 0 for f in FAMILIES)

        conflict = (pref_bin != alt_bin) or (set(pref_fams) != set(alt_fams))
        umeta = r1.get("uncertainty_metadata", {})

        target_only = preprocess_arabic_text(r1["text_base"])
        ctx_text, ctx_status, has_ctx = build_verified_context_input(r1, bundle.unverified_adjacency_cids)

        examples.append(
            PreparedExample(
                candidate_id=cid,
                annotation_id=r1["annotation_id"],
                passage_id=r1["passage_id"],
                target_unit_id=r1["target_unit_id"],
                leakage_group_id=r1["leakage_group_id"],
                split=sp,
                text_register=r1["text_register"],
                source_origin_class=r1["source_origin_class"],
                representative_weight=float(r1.get("representative_weight", 1.0)),
                original_text_base=r1["text_base"],
                original_text_display=r1["text_display"],
                target_only_text=target_only,
                context_aware_text=ctx_text,
                context_status=ctx_status,
                has_verified_context=has_ctx,
                preferred_binary_label=pref_bin,
                preferred_families=pref_fams,
                preferred_multihot=pref_mh,
                alternative_binary_label=alt_bin,
                alternative_families=alt_fams,
                alternative_multihot=alt_mh,
                interpretation_count=int(umeta.get("interpretation_count", 1)),
                preferred_vs_alternative_conflict=conflict,
                original_review_status=str(umeta.get("original_review_status", "UNKNOWN")),
            )
        )
    return examples


def compute_supervision_summary(examples: list[PreparedExample]) -> dict[str, Any]:
    """Summarize preferred-interpretation vs alternative-aware supervision and context coverage."""
    summary: dict[str, Any] = {"by_split": {}, "total_eligible": len(examples)}
    for sp in ("train", "dev"):
        sub = [e for e in examples if e.split == sp]
        pref_bin_counts = Counter(e.preferred_binary_label for e in sub)
        alt_bin_counts = Counter(e.alternative_binary_label for e in sub)
        fam_counts = {f: sum(e.preferred_multihot[i] for e in sub) for i, f in enumerate(FAMILIES)}
        alt_fam_counts = {f: sum(e.alternative_multihot[i] for e in sub) for i, f in enumerate(FAMILIES)}
        multi_fam_count = sum(1 for e in sub if sum(e.preferred_multihot) > 1)
        ctx_counts = Counter(e.context_status for e in sub)
        reg_counts = Counter(e.text_register for e in sub)
        orig_counts = Counter(e.source_origin_class for e in sub)
        conflicts = [
            {
                "candidate_id": e.candidate_id,
                "preferred_binary": e.preferred_binary_label,
                "alternative_binary": e.alternative_binary_label,
                "preferred_families": list(e.preferred_families),
                "alternative_families": list(e.alternative_families),
            }
            for e in sub
            if e.preferred_vs_alternative_conflict
        ]
        summary["by_split"][sp] = {
            "count": len(sub),
            "preferred_binary_counts": dict(pref_bin_counts),
            "alternative_binary_counts": dict(alt_bin_counts),
            "preferred_family_target_counts": fam_counts,
            "alternative_family_target_counts": alt_fam_counts,
            "multilabel_gt1_family_count": multi_fam_count,
            "multi_interpretation_count": sum(1 for e in sub if e.interpretation_count > 1),
            "preferred_vs_alternative_conflicts": conflicts,
            "context_status_counts": dict(ctx_counts),
            "verified_context_count": sum(1 for e in sub if e.has_verified_context),
            "target_only_fallback_count": sum(1 for e in sub if not e.has_verified_context),
            "register_counts": dict(reg_counts),
            "source_origin_counts": dict(orig_counts),
        }
    return summary
