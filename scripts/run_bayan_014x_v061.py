#!/usr/bin/env python3
"""BAYAN-014X Part A: Bounded v0.6.1 mechanical repair and development protocol."""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Set
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.consolidation import (  # noqa: E402
    load_jsonl,
    run_incremental_consolidation,
    sha256_file,
    write_jsonl,
)
from run_bayan_014w_v06 import _compute_rec_pid  # noqa: E402

REPAIR_CIDS = {
    "BAYAN-014U-P01-002",
    "BAYAN-014U-P01-003",
    "BAYAN-014U-P01-004",
    "BAYAN-014U-P01-008",
    "BAYAN-014U-P01-009",
    "BAYAN-014U-P01-010",
    "BAYAN-014U-P01-023",
    "BAYAN-014U-P01-024",
    "BAYAN-014U-P02-001",
}

V05_ZIP = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q" / "BAYAN_internal_research_v0.5.zip"
V06_ZIP = REPO_ROOT / "_inbox_from_task" / "BAYAN-014W" / "BAYAN_internal_research_v0.6.zip"
Q_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q"
M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
W_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014W"
T_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014T"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014X"


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def strip_unsupported_candidate_unit_fields(rec: Dict[str, Any]) -> Dict[str, Any]:
    """Remove unsupported unit_index from candidate units while preserving unit order."""
    r = copy.deepcopy(rec)
    cleaned_units = []
    for u in r.get("units", []):
        cleaned_units.append({k: v for k, v in u.items() if k != "unit_index"})
    r["units"] = cleaned_units
    return r


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Extract v0.5 fixed dev passage_ids & candidate_ids
    with zipfile.ZipFile(V05_ZIP, "r") as z5:
        t1_name5 = next(n for n in z5.namelist() if n.endswith("task1_figurative_vs_literal.jsonl"))
        v05_dev_rows = [
            json.loads(ln)
            for ln in z5.read(t1_name5).decode("utf-8").splitlines()
            if ln.strip() and json.loads(ln)["proposed_split"] == "dev"
        ]
    v05_dev_pids = {r["passage_id"] for r in v05_dev_rows}
    v05_dev_cids = {r["candidate_id"] for r in v05_dev_rows}

    # 2. Extract Wave 006 records from v0.6 consolidated_primary_candidates and repair the 9 records
    with zipfile.ZipFile(V06_ZIP, "r") as z6:
        c_name6 = next(n for n in z6.namelist() if n.endswith("consolidated_primary_candidates.jsonl"))
        v06_cands = [json.loads(ln) for ln in z6.read(c_name6).decode("utf-8").splitlines() if ln.strip()]

    with zipfile.ZipFile(V05_ZIP, "r") as z5:
        c_name5 = next(n for n in z5.namelist() if n.endswith("consolidated_primary_candidates.jsonl"))
        v05_cids = {json.loads(ln)["candidate_id"] for ln in z5.read(c_name5).decode("utf-8").splitlines() if ln.strip()}

    w6_new_cands = [c for c in v06_cands if c["candidate_id"] not in v05_cids]
    repair_ledger: List[Dict[str, Any]] = []
    repaired_w6: List[Dict[str, Any]] = []

    for rec in w6_new_cands:
        cid = rec["candidate_id"]
        if cid in REPAIR_CIDS:
            removed_fields = [k for u in rec.get("units", []) for k in u if k == "unit_index"]
            fixed = strip_unsupported_candidate_unit_fields(rec)
            pid = _compute_rec_pid(fixed)
            repair_ledger.append({
                "candidate_id": cid,
                "passage_id": pid,
                "unit_order_preserved": [u["unit_id"] for u in fixed["units"]],
                "removed_unsupported_fields": ["unit_index"] * len(removed_fields),
                "repair_reason": "Remove unsupported unit_index inserted during context ordering correction.",
            })
            repaired_w6.append(fixed)
        else:
            repaired_w6.append(rec)

    write_jsonl(OUT_DIR / "mechanical_repair_ledger.jsonl", repair_ledger)

    # 3. Run incremental consolidation -> BAYAN_internal_research_v0.6.1.zip
    holdout_pids = {r["passage_id"] for r in load_jsonl(Q_DIR / "frozen_holdout_registry.jsonl")}
    work_dir = OUT_DIR / "_v061_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    extra_snapshot_files = [
        ("context_continuity_sidecar.jsonl", W_DIR / "context_continuity_sidecar.jsonl"),
        ("context_identity_migration_ledger.jsonl", W_DIR / "context_identity_migration_ledger.jsonl"),
        ("calibration_overlap_inventory.jsonl", W_DIR / "calibration_overlap_inventory.jsonl"),
        ("scholarly_annotation_comparison.jsonl", W_DIR / "scholarly_annotation_comparison.jsonl"),
        ("repaired_duplicate_discovery_evidence_links.jsonl", W_DIR / "repaired_duplicate_discovery_evidence_links.jsonl"),
        ("private_scholarly_evidence_combined.jsonl", T_DIR / "private_scholarly_evidence_combined.jsonl"),
        ("mechanical_repair_ledger.jsonl", OUT_DIR / "mechanical_repair_ledger.jsonl"),
        ("frozen_holdout_registry.jsonl", Q_DIR / "frozen_holdout_registry.jsonl"),
        ("bayan_014n_source_verification_ledger.jsonl", Path("/home/antigravity/bayan_inputs/wave_005_completed/bayan_014n_source_verification_ledger.jsonl")),
        ("corrected_combined_evaluation_reservation.jsonl", M_DIR / "corrected_combined_evaluation_reservation.jsonl"),
        ("canonical_source_work_mapping.jsonl", M_DIR / "canonical_source_work_mapping.jsonl"),
    ]

    inc_res = run_incremental_consolidation(
        base_archive_path=V05_ZIP,
        new_candidate_batches=[],
        new_candidate_records=[("BAYAN-014W_repaired_wave006", repaired_w6)],
        out_dir=work_dir,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.6.1",
        task_label="BAYAN-014X",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_combined_eval": M_DIR / "corrected_combined_evaluation_reservation.jsonl",
            "original_eval_014a": Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"),
        },
        isolate_holdout_from_cv=True,
        extra_snapshot_files=extra_snapshot_files,
        build_reviewer_snapshot=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=v05_dev_pids,
        carry_forward_archival_files=True,
    )

    v061_zip = OUT_DIR / "BAYAN_internal_research_v0.6.1.zip"
    shutil.copy2(work_dir / "BAYAN_internal_research_v0.6.1.zip", v061_zip)

    v061_extract = Path("/home/antigravity/bayan_inputs/v061")
    if v061_extract.exists():
        shutil.rmtree(v061_extract)
    shutil.unpack_archive(str(v061_zip), str(v061_extract))
    v061_root = v061_extract / "BAYAN_internal_research_v0.6.1"

    # 4. Verify fixed 74-target v0.5 dev comparison & zero holdout drift
    v061_t1 = load_jsonl(v061_root / "exports" / "task1_figurative_vs_literal.jsonl")
    v061_t2 = load_jsonl(v061_root / "exports" / "task2_rhetorical_family_multilabel.jsonl")
    v061_dev_cids = {r["candidate_id"] for r in v061_t1 if r["proposed_split"] == "dev"}
    v061_holdout_drift = [
        r["passage_id"] for r in v061_t1
        if r["passage_id"] in holdout_pids and r["proposed_split"] != "test_provisional"
    ]
    assert not v061_holdout_drift, f"Holdout drift: {v061_holdout_drift}"
    assert v05_dev_cids.issubset(v061_dev_cids), f"Missing v0.5 dev cids: {v05_dev_cids - v061_dev_cids}"

    fixed_dev_manifest = {
        "v05_dev_target_count": len(v05_dev_cids),
        "v061_dev_target_count": len(v061_dev_cids),
        "exact_v05_dev_preserved": v05_dev_cids.issubset(v061_dev_cids),
        "newly_added_to_dev_from_wave006": sorted(v061_dev_cids - v05_dev_cids),
        "v05_dev_candidate_ids": sorted(v05_dev_cids),
    }
    write_json(OUT_DIR / "fixed_development_comparison_manifest.json", fixed_dev_manifest)

    # 5. Build separate Expanded Development Protocol (group-disjoint from train, excluding holdout & eval)
    train_t2 = [r for r in v061_t2 if r["proposed_split"] == "train"]
    by_lg: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in train_t2:
        by_lg[r["leakage_group_id"]].append(r)

    lg_fams: Dict[str, Counter] = {}
    for lg, rows in by_lg.items():
        fc = Counter()
        for r in rows:
            fams = (r.get("primary_view") or {}).get("families", [])
            if not fams:
                fc["LITERAL"] += 1
            for f in fams:
                fc[f] += 1
        lg_fams[lg] = fc

    # Greedily select leakage groups from train to reach ~25 positives per family + literal negatives
    selected_lgs: Set[str] = set()
    fam_acc: Counter = Counter()
    targets = {"MAJAZ_MURSAL": 25, "MAJAZ_AQLI": 25, "KINAYA": 25, "TASHBIH": 25, "ISTIARA": 25, "LITERAL": 30}

    for fam in ["MAJAZ_MURSAL", "MAJAZ_AQLI", "KINAYA", "TASHBIH", "ISTIARA", "LITERAL"]:
        cands = sorted(
            [lg for lg in by_lg if lg not in selected_lgs and lg_fams[lg][fam] > 0],
            key=lambda g: (-lg_fams[g][fam], len(by_lg[g]), g),
        )
        for lg in cands:
            if fam_acc[fam] >= targets[fam]:
                break
            selected_lgs.add(lg)
            for k, v in lg_fams[lg].items():
                fam_acc[k] += v

    exp_dev_rows = [r for lg in sorted(selected_lgs) for r in by_lg[lg]]
    write_json(OUT_DIR / "expanded_development_protocol.json", {
        "status": "PROPOSED_EXPANDED_DEV_CHALLENGE_SET_NOT_UNTOUCHED_TEST",
        "disclaimer": "Selected from v0.6.1 train groups (previously training-exposed); separate from fixed 74-target v0.5 dev comparison and completely disjoint from test_provisional and 230 reserved evaluation targets.",
        "selected_leakage_groups": len(selected_lgs),
        "total_records": len(exp_dev_rows),
        "family_counts": dict(fam_acc),
        "by_origin_class": dict(Counter(r["source_origin_class"] for r in exp_dev_rows)),
        "selected_candidate_ids": [r["candidate_id"] for r in exp_dev_rows],
    })

    cv_man = inc_res["grouped_cv_manifest"]
    write_json(OUT_DIR / "experimental_split_validation.json", {
        "total_compiled_records": len(v061_t1),
        "split_counts": inc_res["split_manifest"]["split_counts"],
        "v05_dev_preserved": len(v05_dev_cids),
        "frozen_holdout_drifted": len(v061_holdout_drift),
        "leakage_group_intersections": cv_man["leakage_group_intersections"],
        "zero_holdout_leakage": all(v == 0 for v in cv_man["leakage_group_intersections"].values()),
    })

    ce = inc_res["validation_report"]["compiler_eligibility"]
    ic = inc_res["validation_report"]["inventory_counts"]
    rsv = inc_res["validation_report"].get("reviewer_snapshot_validation", {})
    val_rep = {
        "task": "BAYAN-014X",
        "dataset_version": "BAYAN_internal_research_v0.6.1",
        "v061_zip_sha256": sha256_file(v061_zip),
        "v061_zip_bytes": v061_zip.stat().st_size,
        "mechanical_repairs_applied": len(repair_ledger),
        "inventory_counts": {
            "primary_candidates": ic["consolidated_primary_inventory"],
            "compiled_annotations": ce["compiled_annotations_count"],
            "compiled_passages": ce["compiled_passages_count"],
            "quarantined_candidates": ce["quarantined_count"],
        },
        "primary_loci_by_family": rsv.get("primary_loci_by_family"),
        "export_fidelity": inc_res["fidelity_report"],
        "reviewer_snapshot_validation": rsv,
    }
    write_json(OUT_DIR / "incremental_validation_report.json", val_rep)
    shutil.rmtree(work_dir)
    print(json.dumps(val_rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
