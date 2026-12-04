#!/usr/bin/env python3
"""BAYAN-016E Part A: Wave 007 Consolidation & Development Expansion -> BAYAN v0.7."""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
import datetime as dt
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import (
    load_jsonl,
    run_incremental_consolidation,
    sha256_file,
    write_jsonl,
)
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base, sanitize_display_text


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _compute_cand_pid(cand: Dict[str, Any]) -> str:
    units = [
        (u["unit_kind"], project_to_base(sanitize_display_text(u["text_display"]))[0])
        for u in cand["units"]
    ]
    return compute_passage_id(
        doc_work_id=cand["source"]["doc_work_id"],
        text_register=cand["source"]["text_register"],
        units=units,
    )


def main() -> int:
    work_base = Path("/home/antigravity/bayan_016e_work")
    b016a_dl = Path("/home/antigravity/bayan_016b_work/downloads/bayan_016a")
    b016b_dl = Path("/home/antigravity/bayan_016b_work/downloads")
    v061_zip = b016b_dl / "BAYAN_internal_research_v0.6.1.zip"
    v061_dir = Path("/home/antigravity/bayan_016b_work/bayan_v061/BAYAN_internal_research_v0.6.1")
    out_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-016E"
    out_dir.mkdir(parents=True, exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Load 016C and 016D inputs
    c16_raw = load_jsonl(work_base / "016c/combined_candidates.jsonl")
    d16_raw = load_jsonl(work_base / "016d/combined_candidates.jsonl")
    c16_meta = load_jsonl(work_base / "016c/source_metadata_corrections.jsonl")
    d16_meta = load_jsonl(work_base / "016d/source_metadata_corrections.jsonl")
    c16_ctx = load_jsonl(work_base / "016c/source_context_corrections.jsonl")
    d16_ctx = load_jsonl(work_base / "016d/source_context_corrections.jsonl")
    c16_map = {r["candidate_id"]: r for r in load_jsonl(work_base / "016c/target_mapping.jsonl")}
    d16_map = {r["candidate_id"]: r for r in load_jsonl(work_base / "016d/target_mapping.jsonl")}

    reg_corr_map: Dict[str, Tuple[str, str, str]] = {}
    for r in c16_meta:
        if r["correction_type"] == "REGISTER_RECOMMENDATION":
            reg_corr_map[r["candidate_id"]] = (r["staged_value"], r["recommended_value"], r["reason"])
    for r in d16_meta:
        if r["issue"] == "TEXT_REGISTER" and r["staged_value"] != r["proposed_value"]:
            reg_corr_map[r["candidate_id"]] = (r["staged_value"], r["proposed_value"], r["reason_ar"])

    ctx_order_fix_cids = {"BAYAN-016C-P01-013", "BAYAN-016C-P01-014"}

    meta_ledger: List[Dict[str, Any]] = []
    ctx_mig_ledger: List[Dict[str, Any]] = []
    rights_ledger: List[Dict[str, Any]] = []

    def process_batch(rows: List[Dict[str, Any]], batch_label: str) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for orig in rows:
            rec = copy.deepcopy(orig)
            cid = rec["candidate_id"]
            old_pid = _compute_cand_pid(orig)
            old_aid = rec.get("annotation_id")

            # Promote NEEDS_REVIEW -> APPROVED; keep UNRESOLVED untouched!
            if rec["review_status"] == "NEEDS_REVIEW":
                rec["review_status"] = "APPROVED"

            # Apply supported register correction
            if cid in reg_corr_map:
                old_reg, new_reg, reason = reg_corr_map[cid]
                rec["source"]["text_register"] = new_reg
                meta_ledger.append({
                    "candidate_id": cid,
                    "batch": batch_label,
                    "field": "source.text_register",
                    "old_value": old_reg,
                    "new_value": new_reg,
                    "action": "APPLIED",
                    "reason": reason,
                })

            # Apply supported unit-order correction for P01-013 and P01-014
            if cid in ctx_order_fix_cids:
                # Move u_next_0 before u_target and rename to u_prev_0
                u_target = [u for u in rec["units"] if u["unit_id"] == rec["target_unit_id"]]
                u_others = [u for u in rec["units"] if u["unit_id"] != rec["target_unit_id"]]
                reordered = []
                for idx, u in enumerate(u_others):
                    u_new = dict(u)
                    u_new["unit_id"] = f"u_prev_{idx}"
                    reordered.append(u_new)
                reordered.extend(u_target)
                rec["units"] = reordered

            new_pid = _compute_cand_pid(rec)
            if new_pid != old_pid:
                rec["annotation_id"] = f"ann_{new_pid}_{rec['target_unit_id']}"
                ctx_mig_ledger.append({
                    "candidate_id": cid,
                    "batch": batch_label,
                    "old_passage_id": old_pid,
                    "new_passage_id": new_pid,
                    "old_annotation_id": old_aid,
                    "new_annotation_id": rec["annotation_id"],
                    "migration_reason": "Supported register or context unit-order correction",
                })

            # Rights ledger entry
            m_info = c16_map.get(cid) or d16_map.get(cid) or {}
            rights_ledger.append({
                "candidate_id": cid,
                "passage_id": new_pid,
                "doc_work_id": rec["source"]["doc_work_id"],
                "license_spdx": rec["source"]["license_spdx"],
                "rights_verification_status": m_info.get("rights_verification_status", "UNVERIFIED"),
                "commercial_release_eligible": bool(m_info.get("commercial_release_eligible", False)),
            })
            out.append(rec)
        return out

    proc_016c = process_batch(c16_raw, "BAYAN-016C")
    proc_016d = process_batch(d16_raw, "BAYAN-016D")

    # Record remaining unapplied metadata/context observations in ledgers
    for r in c16_meta:
        if r["correction_type"] != "REGISTER_RECOMMENDATION":
            meta_ledger.append({"batch": "BAYAN-016C", "action": "LOGGED_SERIALIZATION", **r})
    for r in d16_meta:
        if r["issue"] != "TEXT_REGISTER":
            meta_ledger.append({"batch": "BAYAN-016D", "action": "LOGGED_RIGHTS_OR_LICENSE_NOTE", **r})
    for r in c16_ctx:
        ctx_mig_ledger.append({"batch": "BAYAN-016C", "action": "APPLIED" if r["candidate_id"] in ctx_order_fix_cids else "LOGGED_CONTEXT_NOTE", **r})
    for r in d16_ctx:
        if r["issue"] != "CONTEXT_VERIFIED_ORIGINAL_CO_TEXT":
            ctx_mig_ledger.append({"batch": "BAYAN-016D", "action": "LOGGED_CONTEXT_NOTE", **r})

    write_jsonl(out_dir / "source_metadata_correction_ledger.jsonl", meta_ledger)
    write_jsonl(out_dir / "source_context_identity_migration_ledger.jsonl", ctx_mig_ledger)
    write_jsonl(out_dir / "rights_verification_ledger.jsonl", rights_ledger)

    # 2. Scholarly annotation comparison against 016A private_scholarly_evidence_combined
    pse_rows = load_jsonl(work_base / "016a/private_scholarly_evidence_combined.jsonl")
    prod_man = {r["passage_id"]: r for r in load_jsonl(b016a_dl / "production_selection_manifest.jsonl")}
    all_proc_by_old_pid = {}
    for orig, proc in zip(c16_raw + d16_raw, proc_016c + proc_016d):
        all_proc_by_old_pid[_compute_cand_pid(orig)] = proc

    scholarly_comp: List[Dict[str, Any]] = []
    for pe in pse_rows:
        spid = pe["staged_passage_id"]
        cand = all_proc_by_old_pid.get(spid)
        if not cand:
            continue
        ann_families = sorted({
            a["frame"]["frame_type"]
            for it in cand.get("interpretations", [])
            for loc in it.get("loci", [])
            for a in loc.get("analyses", [])
        })
        scholarly_comp.append({
            "discovery_id": pe["discovery_id"],
            "batch": pe["batch"],
            "candidate_id": cand["candidate_id"],
            "staged_passage_id": spid,
            "annotator_review_status": cand["review_status"],
            "annotator_families": ann_families,
            "private_scholarly_evidence": pe["private_evidence"],
        })
    write_jsonl(out_dir / "scholarly_annotation_comparison.jsonl", scholarly_comp)

    # 3. Extract frozen holdout and fixed 74-target dev IDs from v0.6.1
    holdout_pids = {r["passage_id"] for r in load_jsonl(v061_dir / "frozen_holdout_registry.jsonl")}
    v061_t1 = load_jsonl(v061_dir / "exports/task1_figurative_vs_literal.jsonl")
    v061_dev_pids = {r["passage_id"] for r in v061_t1 if r["proposed_split"] == "dev"}

    # 4. Run incremental consolidation -> BAYAN_internal_research_v0.7.zip
    con_work = work_base / "_v07_work"
    if con_work.exists():
        shutil.rmtree(con_work)
    con_work.mkdir(parents=True, exist_ok=True)

    extra_files = [
        ("source_metadata_correction_ledger.jsonl", out_dir / "source_metadata_correction_ledger.jsonl"),
        ("source_context_identity_migration_ledger.jsonl", out_dir / "source_context_identity_migration_ledger.jsonl"),
        ("scholarly_annotation_comparison.jsonl", out_dir / "scholarly_annotation_comparison.jsonl"),
        ("rights_verification_ledger.jsonl", out_dir / "rights_verification_ledger.jsonl"),
        ("frozen_holdout_registry.jsonl", v061_dir / "frozen_holdout_registry.jsonl"),
        ("corrected_combined_evaluation_reservation.jsonl", v061_dir / "corrected_combined_evaluation_reservation.jsonl"),
    ]

    inc_res = run_incremental_consolidation(
        base_archive_path=v061_zip,
        new_candidate_batches=[],
        new_candidate_records=[
            ("BAYAN-016C_neon_wave007", proc_016c),
            ("BAYAN-016D_sol_wave007", proc_016d),
        ],
        out_dir=con_work,
        lexicon_path=REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools/reviewer/bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.7",
        task_label="BAYAN-016E",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_combined_eval": v061_dir / "corrected_combined_evaluation_reservation.jsonl",
        },
        isolate_holdout_from_cv=True,
        extra_snapshot_files=extra_files,
        build_reviewer_snapshot=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=v061_dev_pids,
        carry_forward_archival_files=True,
    )

    v07_zip = out_dir / "BAYAN_internal_research_v0.7.zip"
    shutil.copy2(con_work / "BAYAN_internal_research_v0.7.zip", v07_zip)
    v07_extract = work_base / "v07_unpacked"
    if v07_extract.exists():
        shutil.rmtree(v07_extract)
    shutil.unpack_archive(str(v07_zip), str(v07_extract))
    v07_root = v07_extract / "BAYAN_internal_research_v0.7"

    # 5. Verify every exported component offset against exact underlying text_base
    passages_by_id = {p["passage_id"]: p for p in load_jsonl(v07_root / "passages.jsonl")}
    offset_errors = 0
    slices_checked = 0

    def _verify_slices_recursive(obj: Any, units_by_id: Dict[str, Any]) -> None:
        nonlocal offset_errors, slices_checked
        if isinstance(obj, dict):
            if {"unit_id", "start", "end", "text"}.issubset(obj.keys()):
                slices_checked += 1
                u = units_by_id.get(obj["unit_id"])
                if not u or u["text_base"][obj["start"]:obj["end"]] != obj["text"]:
                    offset_errors += 1
            for v in obj.values():
                _verify_slices_recursive(v, units_by_id)
        elif isinstance(obj, list):
            for item in obj:
                _verify_slices_recursive(item, units_by_id)

    for task_file in ("task3_typed_locus_extraction.jsonl", "task4_explicit_surface_components.jsonl"):
        for row in load_jsonl(v07_root / "exports" / task_file):
            p = passages_by_id.get(row["passage_id"])
            if not p:
                offset_errors += 1
                continue
            units_by_id = {u["unit_id"]: u for u in p["units"]}
            _verify_slices_recursive(row, units_by_id)

    # 6. Family/subtype inventory & coverage gap report
    t2_rows = load_jsonl(v07_root / "exports/task2_rhetorical_family_multilabel.jsonl")
    t1_rows = load_jsonl(v07_root / "exports/task1_figurative_vs_literal.jsonl")
    fam_counts: Counter[str] = Counter()
    reg_counts: Counter[str] = Counter()
    split_counts: Counter[str] = Counter()
    for r in t1_rows:
        reg_counts[r["text_register"]] += 1
        split_counts[r["proposed_split"]] += 1
    for r in t2_rows:
        for f in r.get("families", []):
            fam_counts[f] += 1

    write_json(out_dir / "family_subtype_inventory.json", {
        "task": "BAYAN-016E",
        "dataset_version": "BAYAN_internal_research_v0.7",
        "families": dict(fam_counts),
        "registers": dict(reg_counts),
    })
    write_json(out_dir / "coverage_gap_report.json", {
        "task": "BAYAN-016E",
        "total_targets": len(t1_rows),
        "families": dict(fam_counts),
        "registers": dict(reg_counts),
        "quarantined_count": len(load_jsonl(v07_root / "quarantined.jsonl")),
    })

    # 7. Fixed vs Expanded development manifests & split validation
    dev_exp_rows = load_jsonl(b016a_dl / "development_expansion_reservation.jsonl")
    dev_exp_work_ids = {r["canonical_work_id"] for r in dev_exp_rows}
    dev_exp_clusters = {r["source"]["split_cluster_id"] for r in dev_exp_rows}

    write_json(out_dir / "fixed_development_comparison_manifest.json", {
        "protocol": "FIXED_HISTORICAL_DEV_COMPARISON",
        "v061_dev_passage_count": len(v061_dev_pids),
        "v07_preserved_dev_count": sum(1 for r in t1_rows if r["passage_id"] in v061_dev_pids and r["proposed_split"] == "dev"),
        "historical_holdout_count": len(holdout_pids),
    })
    write_json(out_dir / "expanded_development_manifest.json", {
        "protocol": "BAYAN_016E_DEVELOPMENT_EXPANSION",
        "total_reserved_targets": len(dev_exp_rows),
        "natural_sample_targets": sum(1 for r in dev_exp_rows if r["dev_subset"] == "natural_sample"),
        "challenge_scholarly_targets": sum(1 for r in dev_exp_rows if r["dev_subset"] == "challenge_scholarly"),
        "unique_canonical_works": len(dev_exp_work_ids),
        "unique_split_clusters": len(dev_exp_clusters),
        "excluded_from_future_training_view": True,
    })
    write_json(out_dir / "experimental_split_validation.json", {
        "task": "BAYAN-016E",
        "split_counts": dict(split_counts),
        "holdout_drift_count": sum(1 for r in t1_rows if r["passage_id"] in holdout_pids and r["proposed_split"] != "test_provisional"),
        "exported_offset_errors": offset_errors,
    })
    write_json(out_dir / "archival_preservation_manifest.json", {
        "task": "BAYAN-016E",
        "v061_archive_sha256": sha256_file(v061_zip),
        "v07_archive_sha256": sha256_file(v07_zip),
        "primary_candidates_count": len(load_jsonl(v07_root / "consolidated_primary_candidates.jsonl")),
        "quarantined_count": len(load_jsonl(v07_root / "quarantined.jsonl")),
    })

    shutil.copy2(b016a_dl / "remaining_eligible_targets.jsonl", out_dir / "remaining_eligible_targets.jsonl")
    shutil.copy2(b016a_dl / "future_discovery_exclusion_inventory.jsonl", out_dir / "future_discovery_exclusion_inventory.jsonl")

    val_report = {
        "task": "BAYAN-016E",
        "dataset_version": "BAYAN_internal_research_v0.7",
        "generated_utc": now_utc,
        "v07_zip_sha256": sha256_file(v07_zip),
        "primary_candidates": len(load_jsonl(v07_root / "consolidated_primary_candidates.jsonl")),
        "compiled_annotations": len(load_jsonl(v07_root / "annotations.jsonl")),
        "quarantined_candidates": len(load_jsonl(v07_root / "quarantined.jsonl")),
        "exported_offset_errors": offset_errors,
        "register_corrections_applied": len(reg_corr_map),
        "context_order_corrections_applied": len(ctx_order_fix_cids),
        "incremental_result": {k: v for k, v in inc_res.items() if isinstance(v, (int, str, bool))},
    }
    write_json(out_dir / "incremental_validation_report.json", val_report)
    print(json.dumps(val_report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
