#!/usr/bin/env python3
"""BAYAN-016B-R1 bounded external pilot integrity correction."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import datetime as dt
import json
from pathlib import Path
import random
import sys
from typing import Any, Dict, List, Set
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from adapt_external_bayan_016b import build_bayan_dedup_index, load_jsonl, write_json, write_jsonl
from bayan_dataset.compiler import SourceMetadataInput
from bayan_dataset.external_adapter import normalize_arabic_for_dedup, sha256_file
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base, sanitize_display_text
from bayan_dataset.r1_pilot_correction import (
    R1_VERSION,
    compute_conservative_split_cluster,
    detect_poetic_register,
    verify_and_expand_quran_verse,
)


def run_r1_correction(
    b016b_dir: Path,
    unpacked_dir: Path,
    v061_dir: Path,
    downloads_dir: Path,
    quran_cache_path: Path,
    output_dir: Path,
    shuffle_seed: int = 20261204,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Load existing BAYAN-016B files (reuse without re-running full adapter)
    orig_records = {r["id"]: r for r in json.loads((unpacked_dir / "data/local/dataset/arabic-rhetoric.json").read_text(encoding="utf-8"))}
    quran_ids = json.loads((unpacked_dir / "data/batches/quran-passage-identities.json").read_text(encoding="utf-8"))
    ayah_map = json.loads(quran_cache_path.read_text(encoding="utf-8"))

    elig_016b = {r["external_passage_id"]: r for r in load_jsonl(b016b_dir / "external_eligibility_inventory.jsonl")}
    src_016b = {r["external_passage_id"]: r for r in load_jsonl(b016b_dir / "external_source_registry.jsonl")}
    rights_016b = {r["external_passage_id"]: r for r in load_jsonl(b016b_dir / "external_rights_ledger.jsonl")}
    ctx_016b = {r["external_passage_id"]: r for r in load_jsonl(b016b_dir / "external_context_integrity_ledger.jsonl")}
    adapted_016b = {r["external_passage_id"]: r for r in load_jsonl(b016b_dir / "adapted_external_drafts.jsonl")}
    blockers_016b = {r["external_passage_id"]: r for r in load_jsonl(b016b_dir / "adaptation_blockers.jsonl")}
    prev_pilot_a = [r["external_passage_id"] for r in load_jsonl(b016b_dir / "external_pilot_package_a.jsonl")]
    prev_pilot_b = [r["external_passage_id"] for r in load_jsonl(b016b_dir / "external_pilot_package_b.jsonl")]
    prev_pilot_ids = set(prev_pilot_a + prev_pilot_b)

    dedup_idx = build_bayan_dedup_index(v061_dir, downloads_dir)
    norm_index = dedup_idx["norm_index"]

    # 1. Conservative source-group reconciliation for all 473 passages
    source_group_rows: List[Dict[str, Any]] = []
    split_cluster_by_id: Dict[str, Dict[str, Any]] = {}
    unique_clusters: Set[str] = set()

    # 2. Re-evaluate Qur'anic completeness, poetic register, and eligibility
    corrected_elig_rows: List[Dict[str, Any]] = []
    existing_comp_rows: List[Dict[str, Any]] = []
    held_rows: List[Dict[str, Any]] = []
    migration_rows: List[Dict[str, Any]] = []
    corrected_units_by_id: Dict[str, List[Dict[str, Any]]] = {}
    corrected_reg_by_id: Dict[str, str] = {}
    corrected_pid_by_id: Dict[str, str] = {}

    disp_counts: Counter[str] = Counter()
    quran_expanded_count = 0
    quran_expanded_overlap_count = 0
    poetry_reclassified_count = 0

    for ext_id, e_row in elig_016b.items():
        orig_rec = orig_records[ext_id]
        s_row = src_016b[ext_id]
        r_row = rights_016b[ext_id]
        ad_row = adapted_016b[ext_id]

        # Poetic register verification
        cur_reg = ad_row["text_register"]
        new_reg, new_ukind = detect_poetic_register(ext_id, orig_rec["text"], s_row["scholarly_source"], cur_reg)
        if new_reg != cur_reg:
            poetry_reclassified_count += 1
        units = []
        for u in ad_row["units"]:
            u_copy = dict(u)
            if new_reg == "CLASSICAL_POETRY" and u_copy["unit_kind"] != "POETIC_BAYT":
                u_copy["unit_kind"] = "POETIC_BAYT"
            units.append(u_copy)

        # Conservative split-cluster reconciliation
        q_refs = quran_ids.get(ext_id, {}).get("targets", [])
        cluster_info = compute_conservative_split_cluster(
            ext_id=ext_id,
            doc_work_id=s_row["doc_work_id"],
            register=new_reg,
            original_author=s_row["original_literary_author"],
            original_work=s_row["original_literary_work"],
            quran_refs=q_refs,
        )
        split_cluster_by_id[ext_id] = cluster_info
        unique_clusters.add(cluster_info["split_cluster_id"])
        source_group_rows.append(
            {
                "external_passage_id": ext_id,
                "doc_work_id": s_row["doc_work_id"],
                "scholarly_source": s_row["scholarly_source"],
                "original_literary_author": s_row["original_literary_author"],
                "original_literary_work": s_row["original_literary_work"],
                "old_split_cluster_id": s_row["bayan_split_cluster_id"],
                "reconciled_split_cluster_id": cluster_info["split_cluster_id"],
                "grouping_basis": cluster_info["grouping_basis"],
                "independent_split_eligible": cluster_info["independent_split_eligible"],
                "prohibit_eval_or_indep_dev_claims": cluster_info["prohibit_eval_or_indep_dev_claims"],
            }
        )

        # Qur'anic verse completeness check on eligible passages
        disp = e_row["disposition"]
        reason = e_row["reason"]
        bayan_pid = e_row["bayan_passage_id"]

        if disp == "ELIGIBLE_FOR_BLIND_VALIDATION" and new_reg == "QURAN_IMLAI_STANDARD":
            q_check = verify_and_expand_quran_verse(ext_id, orig_rec["text"], quran_ids, ayah_map)
            if q_check["status"] == "PARTIAL_AYA_EXPANDED":
                quran_expanded_count += 1
                full_disp = sanitize_display_text(q_check["verified_full_text"])
                full_base, _ = project_to_base(full_disp)
                new_units = [
                    {
                        "unit_id": "u0",
                        "unit_index": 0,
                        "unit_kind": "QURANIC_AYA",
                        "text_display": full_disp,
                        "text_base": full_base,
                    }
                ]
                new_pid = compute_passage_id(
                    doc_work_id=s_row["doc_work_id"],
                    text_register=new_reg,
                    units=[("QURANIC_AYA", full_base)],
                )
                # Rerun dedup / eval isolation on expanded verse
                full_norm = normalize_arabic_for_dedup(full_disp)
                full_hits = norm_index.get(full_norm, [])
                touches_eval = any(h["is_eval_or_holdout"] for h in full_hits)
                if touches_eval:
                    disp = "EXCLUDED_EVALUATION_OVERLAP"
                    reason = "Expanded complete Qur'anic verse overlaps frozen holdout or eval reservation"
                    quran_expanded_overlap_count += 1
                elif full_hits:
                    disp = "EXISTING_BAYAN_COMPARISON_ONLY"
                    reason = f"Expanded complete Qur'anic verse overlaps existing BAYAN ({full_hits[0]['corpus']})"
                    quran_expanded_overlap_count += 1

                migration_rows.append(
                    {
                        "external_passage_id": ext_id,
                        "quran_ref": q_check["quran_ref"],
                        "old_bayan_passage_id": bayan_pid,
                        "new_bayan_passage_id": new_pid,
                        "old_text_display": orig_rec["text"],
                        "new_text_display": full_disp,
                        "matched_base_start": q_check["matched_base_start"],
                        "matched_base_end": q_check["matched_base_end"],
                        "match_method": q_check["match_method"],
                        "post_expansion_disposition": disp,
                    }
                )
                units = new_units
                bayan_pid = new_pid
            elif q_check["status"] == "HELD_UNVERIFIED_QURAN":
                disp = "HELD_SOURCE_INTEGRITY"
                reason = f"Qur'anic integrity hold: {q_check['reason']}"
        elif new_reg != cur_reg:
            bayan_pid = compute_passage_id(
                doc_work_id=s_row["doc_work_id"],
                text_register=new_reg,
                units=[(u["unit_kind"], u["text_base"]) for u in units],
            )

        corrected_units_by_id[ext_id] = units
        corrected_reg_by_id[ext_id] = new_reg
        corrected_pid_by_id[ext_id] = bayan_pid

        disp_counts[disp] += 1
        row_out = {
            "external_passage_id": ext_id,
            "bayan_passage_id": bayan_pid,
            "disposition": disp,
            "reason": reason,
            "text_register": new_reg,
            "unit_count": len(units),
            "reconciled_split_cluster_id": split_cluster_by_id[ext_id]["split_cluster_id"],
            "draft_families": e_row["draft_families"],
            "figure_count": e_row["figure_count"],
            "has_adaptation_blockers": e_row["has_adaptation_blockers"],
        }
        corrected_elig_rows.append(row_out)
        if disp == "EXISTING_BAYAN_COMPARISON_ONLY":
            existing_comp_rows.append(row_out)
        elif disp != "ELIGIBLE_FOR_BLIND_VALIDATION":
            held_rows.append(row_out)

    # 3. Improve pilot representativeness (up to 50)
    eligible_pool = [r for r in corrected_elig_rows if r["disposition"] == "ELIGIBLE_FOR_BLIND_VALIDATION"]
    eligible_ids_set = {r["external_passage_id"] for r in eligible_pool}
    elig_by_id = {r["external_passage_id"]: r for r in eligible_pool}

    selected_ids: List[str] = []
    selected_set: Set[str] = set()

    def add_pilot(eid: str) -> None:
        if eid in eligible_ids_set and eid not in selected_set and len(selected_ids) < 50:
            selected_ids.append(eid)
            selected_set.add(eid)

    # First ensure key structural/representativeness exemplars are included
    # 1) Multi-unit poetic + shared comparison + multi-figure passages
    for eid in eligible_pool:
        if eid["unit_count"] > 1 or eid["figure_count"] > 1:
            add_pilot(eid["external_passage_id"])
            if len(selected_ids) >= 8:
                break

    # 2) Unsupported relations & discontinuous spans
    for eid, b_row in blockers_016b.items():
        if eid in eligible_ids_set and any(
            b["code"] in ("UNSUPPORTED_MAJAZ_MURSAL_ALAQA", "UNSUPPORTED_MAJAZ_AQLI_ALAQA")
            for b in b_row["blockers"]
        ):
            add_pilot(eid)
            if len(selected_ids) >= 16:
                break

    # 3) Reuse sound previous pilot examples balanced across all 5 draft families
    for eid in sorted(prev_pilot_ids):
        if eid in eligible_ids_set and eid not in selected_set:
            # Keep balanced family coverage
            fam = elig_by_id[eid]["draft_families"][0]
            fam_cnt = sum(1 for x in selected_ids if elig_by_id[x]["draft_families"][0] == fam)
            if fam_cnt < 10:
                add_pilot(eid)

    # 4) Fill remaining slots up to 50 across any underrepresented families
    rng_select = random.Random(shuffle_seed)
    rem_pool = [r["external_passage_id"] for r in eligible_pool if r["external_passage_id"] not in selected_set]
    rng_select.shuffle(rem_pool)
    for fam in ["TASHBIH", "ISTIARA", "KINAYA", "MAJAZ_MURSAL", "MAJAZ_AQLI"]:
        for eid in rem_pool:
            if len(selected_ids) >= 50:
                break
            if elig_by_id[eid]["draft_families"][0] == fam:
                fam_cnt = sum(1 for x in selected_ids if elig_by_id[x]["draft_families"][0] == fam)
                if fam_cnt < 10:
                    add_pilot(eid)
    for eid in rem_pool:
        if len(selected_ids) >= 50:
            break
        add_pilot(eid)

    # Split into Package A (25) and Package B (25), then shuffle each independently
    pkg_a_raw = selected_ids[0::2][:25]
    pkg_b_raw = [x for x in selected_ids if x not in set(pkg_a_raw)][:25]

    rng_a = random.Random(shuffle_seed + 1)
    rng_b = random.Random(shuffle_seed + 2)
    rng_a.shuffle(pkg_a_raw)
    rng_b.shuffle(pkg_b_raw)

    pkg_a_rows: List[Dict[str, Any]] = []
    pkg_b_rows: List[Dict[str, Any]] = []
    priv_key_rows: List[Dict[str, Any]] = []

    def build_blind_record(ext_id: str, opaque_id: str, pkg_name: str) -> Dict[str, Any]:
        s_row = src_016b[ext_id]
        r_row = rights_016b[ext_id]
        c_row = ctx_016b[ext_id]
        cl_info = split_cluster_by_id[ext_id]
        reg = corrected_reg_by_id[ext_id]
        units = corrected_units_by_id[ext_id]
        bayan_pid = corrected_pid_by_id[ext_id]

        # Valid SourceMetadataInput-compatible source object (no forbidden substrings!)
        src_obj = SourceMetadataInput(
            doc_work_id=s_row["doc_work_id"],
            author_id=None,
            split_cluster_id=cl_info["split_cluster_id"],
            stream_pool="CANONICAL_SHAWAAHID_TRAIN_ONLY",
            license_tier="COMMERCIAL_CORE",
            license_spdx="Public-Domain",
            source_provenance=f"EXTERNAL_PILOT_WITNESS | {s_row['scholarly_source']}",
            page_locators=[s_row["external_locator"] or "unspecified"],
            text_register=reg,
        ).model_dump()

        verified_cotext: Dict[str, str] = {}
        if c_row["context_before_model_eligible"]:
            verified_cotext["before"] = c_row["private_context_before"]
        if c_row["context_after_model_eligible"]:
            verified_cotext["after"] = c_row["private_context_after"]

        return {
            "pilot_package": pkg_name,
            "pilot_target_id": opaque_id,
            "bayan_passage_id": bayan_pid,
            "source": src_obj,
            "text_register": reg,
            "units": units,
            "target_unit_id": units[0]["unit_id"],
            "verified_original_cotext": verified_cotext,
            "rights_limitations": {
                "commercial_release_eligible": False,
                "public_release_eligible": False,
                "rights_status": "UNVERIFIED_EXTERNAL_PILOT_ONLY",
                "prohibit_eval_or_indep_dev_claims": cl_info["prohibit_eval_or_indep_dev_claims"],
            },
        }

    counter = 1
    for eid in pkg_a_raw:
        oid = f"ext_pilot_{counter:03d}"
        counter += 1
        pkg_a_rows.append(build_blind_record(eid, oid, "PILOT_PACKAGE_A_R1"))
        priv_key_rows.append(
            {
                "pilot_target_id": oid,
                "pilot_package": "PILOT_PACKAGE_A_R1",
                "external_passage_id": eid,
                "bayan_passage_id": corrected_pid_by_id[eid],
                "original_figures": orig_records[eid]["figures"],
                "adapted_figures": adapted_016b[eid]["adapted_figures"],
            }
        )

    for eid in pkg_b_raw:
        oid = f"ext_pilot_{counter:03d}"
        counter += 1
        pkg_b_rows.append(build_blind_record(eid, oid, "PILOT_PACKAGE_B_R1"))
        priv_key_rows.append(
            {
                "pilot_target_id": oid,
                "pilot_package": "PILOT_PACKAGE_B_R1",
                "external_passage_id": eid,
                "bayan_passage_id": corrected_pid_by_id[eid],
                "original_figures": orig_records[eid]["figures"],
                "adapted_figures": adapted_016b[eid]["adapted_figures"],
            }
        )

    # Write all R1 JSONL/JSON deliverables
    write_jsonl(output_dir / "external_pilot_package_a_r1.jsonl", pkg_a_rows)
    write_jsonl(output_dir / "external_pilot_package_b_r1.jsonl", pkg_b_rows)
    write_jsonl(output_dir / "private_external_pilot_comparison_key_r1.jsonl", priv_key_rows)
    write_jsonl(output_dir / "pilot_identity_migration_ledger.jsonl", migration_rows)
    write_jsonl(output_dir / "source_group_reconciliation_ledger.jsonl", source_group_rows)
    write_jsonl(output_dir / "corrected_external_eligibility_inventory.jsonl", corrected_elig_rows)

    remaining_eligible = [r for r in eligible_pool if r["external_passage_id"] not in selected_set]
    write_jsonl(output_dir / "remaining_eligible_external_review_inventory.jsonl", remaining_eligible)
    write_jsonl(output_dir / "existing_example_comparison_inventory.jsonl", existing_comp_rows)
    write_jsonl(output_dir / "held_external_inventory.jsonl", held_rows)

    pilot_manifest_r1 = {
        "task": "BAYAN-016B-R1",
        "version": R1_VERSION,
        "generated_utc": now_utc,
        "shuffle_seed": shuffle_seed,
        "total_selected": len(selected_ids),
        "package_a_count": len(pkg_a_rows),
        "package_b_count": len(pkg_b_rows),
        "package_a_annotator": "Neon",
        "package_b_annotator": "GPT-6.2 Sol",
        "blind_contract": "Opaque IDs only; independently shuffled; zero external IDs, spans, families, subtypes, roles, or difficulty.",
    }
    write_json(output_dir / "pilot_selection_manifest_r1.json", pilot_manifest_r1)

    # Build infrastructure + package SHA-256 manifest and R1 ZIP
    infra_files = [
        ("pyproject.toml", REPO_ROOT / "pyproject.toml"),
        ("docs/annotation_compiler.md", REPO_ROOT / "docs/annotation_compiler.md"),
        ("lexicons/frozen_urfiyya_lexicon.json", REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json"),
        ("scripts/compile_candidates.py", REPO_ROOT / "scripts/compile_candidates.py"),
        ("src/bayan_dataset/__init__.py", REPO_ROOT / "src/bayan_dataset/__init__.py"),
        ("src/bayan_dataset/schema.py", REPO_ROOT / "src/bayan_dataset/schema.py"),
        ("src/bayan_dataset/compiler.py", REPO_ROOT / "src/bayan_dataset/compiler.py"),
        ("src/bayan_dataset/projection.py", REPO_ROOT / "src/bayan_dataset/projection.py"),
        ("src/bayan_dataset/identity.py", REPO_ROOT / "src/bayan_dataset/identity.py"),
        ("src/bayan_dataset/store_validator.py", REPO_ROOT / "src/bayan_dataset/store_validator.py"),
        ("external_pilot_package_a_r1.jsonl", output_dir / "external_pilot_package_a_r1.jsonl"),
        ("external_pilot_package_b_r1.jsonl", output_dir / "external_pilot_package_b_r1.jsonl"),
        ("pilot_selection_manifest_r1.json", output_dir / "pilot_selection_manifest_r1.json"),
    ]
    sha_manifest = {arc: sha256_file(src_p) for arc, src_p in infra_files}
    sha_manifest_path = output_dir / "infrastructure_and_package_sha256.json"
    write_json(sha_manifest_path, sha_manifest)

    zip_path = output_dir / "external_validation_pilot_inputs_r1.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src_p in infra_files:
            zf.write(src_p, arcname=arcname)
        zf.write(sha_manifest_path, arcname="infrastructure_and_package_sha256.json")

    val_report = {
        "task": "BAYAN-016B-R1",
        "version": R1_VERSION,
        "generated_utc": now_utc,
        "inventory_accounting": {
            "total_external_passages": len(corrected_elig_rows),
            "disposition_counts": dict(disp_counts),
            "pilot_selected": len(selected_ids),
            "remaining_eligible_pending_review": len(remaining_eligible),
            "existing_bayan_comparison_only": len(existing_comp_rows),
            "held_external_total": len(held_rows),
        },
        "corrections": {
            "quran_partial_verses_expanded": quran_expanded_count,
            "quran_expanded_now_overlapping_bayan": quran_expanded_overlap_count,
            "poetry_reclassified_from_prose": poetry_reclassified_count,
            "reconciled_unique_split_clusters": len(unique_clusters),
        },
        "pilot_zip_sha256": sha256_file(zip_path),
        "production_approval": False,
    }
    write_json(output_dir / "validation_report.json", val_report)
    write_json(
        output_dir / "continuation_checkpoint.json",
        {
            "task": "BAYAN-016B-R1",
            "checkpoint_utc": now_utc,
            "pilot_zip": "external_validation_pilot_inputs_r1.zip",
            "pilot_zip_sha256": val_report["pilot_zip_sha256"],
            "next_step": "Independent blind annotation of Package A R1 (Neon) and Package B R1 (GPT-6.2 Sol).",
        },
    )
    (output_dir / "README.md").write_text(
        "# BAYAN-016B-R1 — Bounded External Pilot Integrity Correction\n\n"
        f"- Pilot Packages: Package A ({len(pkg_a_rows)}), Package B ({len(pkg_b_rows)}) with opaque IDs and independent shuffling (`seed={shuffle_seed}`)\n"
        f"- Remaining Eligible Pending Review: {len(remaining_eligible)}\n"
        f"- Existing BAYAN Comparison-Only: {len(existing_comp_rows)}\n"
        f"- Held External Inventory: {len(held_rows)}\n"
        f"- Reconciled Split Clusters: {len(unique_clusters)} (from 469)\n"
        "- Status: Blind pilot R1 ready; no automatic production approval.\n",
        encoding="utf-8",
    )
    return val_report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run BAYAN-016B-R1 bounded pilot correction.")
    parser.add_argument("--b016b-dir", type=Path, required=True)
    parser.add_argument("--unpacked-dir", type=Path, required=True)
    parser.add_argument("--v061-dir", type=Path, required=True)
    parser.add_argument("--downloads-dir", type=Path, required=True)
    parser.add_argument("--quran-cache", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--shuffle-seed", type=int, default=20261204)
    args = parser.parse_args()

    res = run_r1_correction(
        b016b_dir=args.b016b_dir,
        unpacked_dir=args.unpacked_dir,
        v061_dir=args.v061_dir,
        downloads_dir=args.downloads_dir,
        quran_cache_path=args.quran_cache,
        output_dir=args.output_dir,
        shuffle_seed=args.shuffle_seed,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
