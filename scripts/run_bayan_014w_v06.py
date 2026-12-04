#!/usr/bin/env python3
"""BAYAN-014W: Wave 006 consolidation into BAYAN v0.6, context corrections, calibration & duplicate repair."""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.bayan_014l_utils import norm_ar  # noqa: E402
from bayan_dataset.consolidation import (  # noqa: E402
    load_jsonl,
    run_incremental_consolidation,
    sha256_file,
    write_jsonl,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from audit_bayan_014m_coverage import run_audit as run_coverage_audit  # noqa: E402
from run_bayan_014m_eligibility_and_wave5 import resolve_canonical_work  # noqa: E402

W6_DIR = Path("/home/antigravity/bayan_inputs/wave_006_completed")
V05_ZIP = Path("/home/antigravity/abbaselhajj/arabic-bayan-dataset/_inbox_from_task/BAYAN-014Q/BAYAN_internal_research_v0.5.zip")
V05_DIR = Path("/home/antigravity/bayan_inputs/v05/BAYAN_internal_research_v0.5")
Q_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q"
T_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014T"
M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014W"


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _rename_unit_refs(obj: Any, uid_map: Dict[str, str]) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "unit_id" and isinstance(v, str) and v in uid_map:
                out[k] = uid_map[v]
            else:
                out[k] = _rename_unit_refs(v, uid_map)
        return out
    if isinstance(obj, list):
        return [_rename_unit_refs(x, uid_map) for x in obj]
    return obj


def _compute_rec_pid(rec: Dict[str, Any]) -> str:
    src = rec["source"]
    units_in = []
    for u in rec["units"]:
        disp = u.get("text_display") or u.get("text") or ""
        base, _ = project_to_base(disp)
        units_in.append({"unit_kind": u.get("unit_kind", "PROSE_SENTENCE"), "text_base": base})
    return compute_passage_id(src["doc_work_id"], src["text_register"], units_in)


def apply_verified_014u_ordering_correction(rec: Dict[str, Any], corr: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Apply verified CONTIGUOUS_FOLLOWING ordering correction while preserving exact Arabic text."""
    r = copy.deepcopy(rec)
    old_pid = _compute_rec_pid(r)
    units = r["units"]
    by_uid = {u["unit_id"]: u for u in units}
    orig_uids = [u["unit_id"] for u in units]

    uid_map: Dict[str, str] = {}
    new_units: List[Dict[str, Any]] = []

    if set(orig_uids) == {"u_prev_0", "u_prev_1", "u_target"}:
        if "u_prev_0" in corr["original_unit_id"] and "u_prev_1" in corr["original_unit_id"]:
            # P01-009: both u_prev_0 and u_prev_1 are following (69:14, 69:15)
            uid_map = {"u_prev_0": "u_next_0", "u_prev_1": "u_next_1"}
            order = [("u_target", "u_target"), ("u_prev_0", "u_next_0"), ("u_prev_1", "u_next_1")]
        else:
            # u_prev_0 is prev, u_prev_1 is next
            uid_map = {"u_prev_0": "u_prev", "u_prev_1": "u_next"}
            order = [("u_prev_0", "u_prev"), ("u_target", "u_target"), ("u_prev_1", "u_next")]
    elif set(orig_uids) == {"u_prev", "u_target"}:
        uid_map = {"u_prev": "u_next"}
        order = [("u_target", "u_target"), ("u_prev", "u_next")]
    else:
        return r, {"applied": False, "reason": f"Unexpected unit_ids {orig_uids}"}

    for idx, (old_u, new_u) in enumerate(order):
        u_obj = copy.deepcopy(by_uid[old_u])
        u_obj["unit_id"] = new_u
        u_obj["unit_index"] = idx
        new_units.append(u_obj)

    r["units"] = new_units
    if uid_map:
        r["interpretations"] = _rename_unit_refs(r.get("interpretations", []), uid_map)
        r["hard_negative_cues"] = _rename_unit_refs(r.get("hard_negative_cues", []), uid_map)

    new_pid = _compute_rec_pid(r)
    migration = {
        "candidate_id": r["candidate_id"],
        "old_passage_id": old_pid,
        "new_passage_id": new_pid,
        "unit_id_mapping": uid_map,
        "old_order": orig_uids,
        "new_order": [u["unit_id"] for u in new_units],
        "verified_source_locator": corr.get("verified_source_locator"),
        "applied": True,
    }
    return r, migration


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    u_raw = load_jsonl(W6_DIR / "bayan_014u.jsonl")
    v_raw = load_jsonl(W6_DIR / "bayan_014v.jsonl")
    u_corr = {c["candidate_id"]: c for c in load_jsonl(W6_DIR / "bayan_014u_context_corrections.jsonl")}
    v_corr = {c["candidate_id"]: c for c in load_jsonl(W6_DIR / "bayan_014v_context_corrections.jsonl")}

    # 1. Calibration overlap check (BAYAN-014U-P01-001: شربت ماء النيل + data/*/passages.jsonl)
    calib_norms: Dict[str, str] = {}
    for p in sorted((REPO_ROOT / "data").glob("*/passages.jsonl")):
        for rec in load_jsonl(p):
            for u in rec.get("units", []):
                n = norm_ar(u.get("text_base") or u.get("text_display") or "")
                if n:
                    calib_norms[n] = f"{p.parent.name}:{rec['passage_id']}"

    u_eligible: List[Dict[str, Any]] = []
    calibration_overlaps: List[Dict[str, Any]] = []
    context_migrations: List[Dict[str, Any]] = []
    context_sidecar: List[Dict[str, Any]] = []

    t_sel = {r["passage_id"]: r for r in load_jsonl(T_DIR / "production_selection_manifest.jsonl")}
    t_priv = {r["discovery_id"]: r for r in load_jsonl(T_DIR / "private_scholarly_evidence_combined.jsonl")}

    for rec in u_raw:
        cid = rec["candidate_id"]
        pid = _compute_rec_pid(rec)
        t_unit = next((u for u in rec["units"] if u["unit_id"] == rec.get("target_unit_id", "u_target")), rec["units"][0])
        t_txt = t_unit.get("text") or t_unit.get("text_display") or ""
        t_norm = norm_ar(t_txt)

        # Calibration overlap check
        is_calib = cid == "BAYAN-014U-P01-001" or "شربت ماء النيل" in t_norm or t_norm in calib_norms
        if is_calib:
            did = (t_sel.get(pid) or {}).get("discovery_id")
            calibration_overlaps.append({
                "candidate_id": cid,
                "passage_id": pid,
                "discovery_id": did,
                "calibration_source": calib_norms.get(t_norm, "BAYAN-004/BAYAN-008A_calibration"),
                "annotation_record": rec,
                "scholarly_evidence": t_priv.get(did) if did else None,
            })
            continue

        # Context ordering corrections
        if cid in u_corr:
            c_entry = u_corr[cid]
            r_fixed, mig = apply_verified_014u_ordering_correction(rec, c_entry)
            if mig.get("applied"):
                context_migrations.append(mig)
                context_sidecar.append({
                    "candidate_id": cid,
                    "passage_id": mig["new_passage_id"],
                    "previous_passage_id": mig["old_passage_id"],
                    "context_status": "VERIFIED_CONTIGUOUS_REORDERED",
                    "source_locator": c_entry.get("verified_source_locator"),
                    "correction_summary": c_entry.get("proposed_correction"),
                })
                u_eligible.append(r_fixed)
                continue

        context_sidecar.append({
            "candidate_id": cid,
            "passage_id": pid,
            "context_status": "STAGED_CONTEXT_PRESERVED_UNMODIFIED",
        })
        u_eligible.append(rec)

    for rec in v_raw:
        cid = rec["candidate_id"]
        pid = _compute_rec_pid(rec)
        if cid in v_corr:
            vc = v_corr[cid]
            context_sidecar.append({
                "candidate_id": cid,
                "passage_id": pid,
                "context_status": f"PRESERVED_WITH_NOTE:{vc.get('issue_type')}",
                "disposition": vc.get("disposition"),
                "finding_ar": vc.get("finding_ar"),
                "proposed_change_ar": vc.get("proposed_change_ar"),
            })
        else:
            context_sidecar.append({
                "candidate_id": cid,
                "passage_id": pid,
                "context_status": "STAGED_CONTEXT_PRESERVED_UNMODIFIED",
            })

    write_jsonl(OUT_DIR / "calibration_overlap_inventory.jsonl", calibration_overlaps)
    write_jsonl(OUT_DIR / "context_identity_migration_ledger.jsonl", context_migrations)
    write_jsonl(OUT_DIR / "context_continuity_sidecar.jsonl", context_sidecar)

    # 2. Repair duplicate_discovery_evidence_links.jsonl
    v05_t1 = load_jsonl(V05_DIR / "exports" / "task1_figurative_vs_literal.jsonl")
    v05_norm_index: List[Tuple[str, str, str]] = []
    for row in v05_t1:
        v05_norm_index.append((norm_ar(row.get("text_base", "")), row["passage_id"], row["candidate_id"]))
    v05_exact = {n: (pid, cid) for n, pid, cid in v05_norm_index}

    dup_links = load_jsonl(T_DIR / "duplicate_discovery_evidence_links.jsonl")
    repaired_dups: List[Dict[str, Any]] = []
    for dl in dup_links:
        d_copy = copy.deepcopy(dl)
        if not d_copy.get("matched_passage_id"):
            nt = norm_ar(d_copy.get("text_base", ""))
            if nt in v05_exact:
                d_copy["matched_passage_id"], d_copy["matched_candidate_id"] = v05_exact[nt]
                d_copy["repair_status"] = "REPAIRED_EXACT_MATCH"
            else:
                # Check containment against v05_t1
                found = None
                for rn, rpid, rcid in v05_norm_index:
                    if len(nt) >= 16 and len(rn) >= 16 and (nt in rn or rn in nt):
                        found = (rpid, rcid)
                        break
                if found:
                    d_copy["matched_passage_id"], d_copy["matched_candidate_id"] = found
                    d_copy["repair_status"] = "REPAIRED_CONTAINMENT_MATCH"
                else:
                    d_copy["repair_status"] = "UNRESOLVED_EXTERNAL_OR_QUARANTINED_REF"
        else:
            d_copy["repair_status"] = "ALREADY_POPULATED"
        repaired_dups.append(d_copy)
    write_jsonl(OUT_DIR / "repaired_duplicate_discovery_evidence_links.jsonl", repaired_dups)

    # 3. Scholarly vs. Independent Annotation Comparison
    mig_new_to_old = {m["new_passage_id"]: m["old_passage_id"] for m in context_migrations}
    comp_rows: List[Dict[str, Any]] = []
    for rec in u_eligible + v_raw:
        cid = rec["candidate_id"]
        pid = _compute_rec_pid(rec)
        lookup_pid = mig_new_to_old.get(pid, pid)
        sel = t_sel.get(lookup_pid) or {}
        did = sel.get("discovery_id")
        priv = t_priv.get(did) if did else None
        ann_fams = sorted({
            a["frame"]["frame_type"]
            for it in (rec.get("interpretations") or [])
            for loc in (it.get("loci") or [])
            for a in (loc.get("analyses") or [])
            if (a.get("frame") or {}).get("frame_type")
        })
        sch_fam = None
        if priv:
            pm = priv["private_evidence"].get("proposed_schema_mapping") or priv["private_evidence"].get("proposed_supported_schema_mapping") or {}
            sch_fam = pm.get("family")
        comp_rows.append({
            "candidate_id": cid,
            "passage_id": pid,
            "discovery_id": did,
            "review_status": rec.get("review_status"),
            "annotated_families": ann_fams,
            "confirmed_literal_negative": rec.get("confirmed_literal_negative", False),
            "scholarly_hypothesis_family": sch_fam,
            "family_agreement": (sch_fam in ann_fams) if sch_fam else None,
        })
    write_jsonl(OUT_DIR / "scholarly_annotation_comparison.jsonl", comp_rows)

    # 4. Run incremental v0.6 consolidation
    holdout_pids = {r["passage_id"] for r in load_jsonl(Q_DIR / "frozen_holdout_registry.jsonl")}
    work_dir = OUT_DIR / "_v06_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    extra_snapshot_files = [
        ("context_continuity_sidecar.jsonl", OUT_DIR / "context_continuity_sidecar.jsonl"),
        ("context_identity_migration_ledger.jsonl", OUT_DIR / "context_identity_migration_ledger.jsonl"),
        ("calibration_overlap_inventory.jsonl", OUT_DIR / "calibration_overlap_inventory.jsonl"),
        ("scholarly_annotation_comparison.jsonl", OUT_DIR / "scholarly_annotation_comparison.jsonl"),
        ("repaired_duplicate_discovery_evidence_links.jsonl", OUT_DIR / "repaired_duplicate_discovery_evidence_links.jsonl"),
        ("private_scholarly_evidence_combined.jsonl", T_DIR / "private_scholarly_evidence_combined.jsonl"),
        ("frozen_holdout_registry.jsonl", Q_DIR / "frozen_holdout_registry.jsonl"),
        ("bayan_014n_source_verification_ledger.jsonl", Path("/home/antigravity/bayan_inputs/wave_005_completed/bayan_014n_source_verification_ledger.jsonl")),
        ("corrected_combined_evaluation_reservation.jsonl", M_DIR / "corrected_combined_evaluation_reservation.jsonl"),
        ("canonical_source_work_mapping.jsonl", M_DIR / "canonical_source_work_mapping.jsonl"),
    ]

    inc_res = run_incremental_consolidation(
        base_archive_path=V05_ZIP,
        new_candidate_batches=[],
        new_candidate_records=[("BAYAN-014U_eligible", u_eligible), ("BAYAN-014V", v_raw)],
        out_dir=work_dir,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.6",
        task_label="BAYAN-014W",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_combined_eval": M_DIR / "corrected_combined_evaluation_reservation.jsonl",
            "original_eval_014a": Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"),
        },
        isolate_holdout_from_cv=True,
        extra_snapshot_files=extra_snapshot_files,
        build_reviewer_snapshot=True,
        frozen_holdout_passage_ids=holdout_pids,
        carry_forward_archival_files=True,
    )

    v06_zip = OUT_DIR / "BAYAN_internal_research_v0.6.zip"
    shutil.copy2(work_dir / "BAYAN_internal_research_v0.6.zip", v06_zip)

    v06_extract = Path("/home/antigravity/bayan_inputs/v06")
    if v06_extract.exists():
        shutil.rmtree(v06_extract)
    shutil.unpack_archive(str(v06_zip), str(v06_extract))
    v06_root = v06_extract / "BAYAN_internal_research_v0.6"

    # 5. Coverage audit, split validation, archival preservation, future exclusion
    run_coverage_audit(v06_root, OUT_DIR)

    v06_t1 = load_jsonl(v06_root / "exports" / "task1_figurative_vs_literal.jsonl")
    v06_split_by_pid = {r["passage_id"]: r["proposed_split"] for r in v06_t1}
    v06_drift = [pid for pid in holdout_pids if v06_split_by_pid.get(pid) not in (None, "test_provisional")]
    assert not v06_drift, f"Holdout drift in v0.6: {v06_drift}"

    # Dev family support limitation check
    dev_fams = Counter()
    v06_t2 = load_jsonl(v06_root / "exports" / "task2_rhetorical_family_multilabel.jsonl")
    for row in v06_t2:
        if row["proposed_split"] == "dev":
            for f in (row.get("primary_view") or {}).get("families", []):
                dev_fams[f] += 1

    cv_man = inc_res["grouped_cv_manifest"]
    write_json(OUT_DIR / "experimental_split_validation.json", {
        "total_compiled_records": len(v06_t1),
        "split_counts": inc_res["split_manifest"]["split_counts"],
        "frozen_holdout_drifted_in_v06": len(v06_drift),
        "leakage_group_intersections": cv_man["leakage_group_intersections"],
        "dev_split_family_counts": dict(dev_fams),
        "dev_split_limitation_note": (
            "Fixed development split has severe rare-family underrepresentation "
            "(MAJAZ_MURSAL=0, TASHBIH=1, KINAYA=1, MAJAZ_AQLI=2, ISTIARA=15). "
            "Retained unchanged for comparison continuity; future separate dev expansion recommended."
        ),
    })

    # Archival preservation check vs v0.5
    with zipfile.ZipFile(V05_ZIP) as z5, zipfile.ZipFile(v06_zip) as z6:
        h5 = {i.filename.split("/", 1)[1]: hashlib.sha256(z5.read(i.filename)).hexdigest() for i in z5.infolist() if "/" in i.filename and not i.is_dir()}
        h6 = {i.filename.split("/", 1)[1]: hashlib.sha256(z6.read(i.filename)).hexdigest() for i in z6.infolist() if "/" in i.filename and not i.is_dir()}
    arch_keys = [k for k in h5 if k.startswith(("adjudication_", "component_precision_corrections_", "independent_quality_", "duplicate_comparisons", "language_validity_", "evaluation_leakage_", "corrected_evaluation_manifest", "bayan_014n_source_verification_ledger", "frozen_holdout_registry"))]
    write_json(OUT_DIR / "archival_preservation_manifest.json", {
        "checked_archival_files": len(arch_keys),
        "all_preserved_exact_bytes": all(h6.get(k) == h5[k] for k in arch_keys),
        "files": [{"relative_path": k, "sha256": h5[k], "exact_match_in_v06": h6.get(k) == h5[k]} for k in sorted(arch_keys)],
    })

    # Updated future discovery exclusion inventory (text-only, no eval/holdout/annotations)
    v06_holdouts = {r["passage_id"] for r in v06_t1 if r.get("proposed_split") == "test_provisional"} | holdout_pids
    eval_norms = {
        norm_ar(u.get("text_base", ""))
        for r in load_jsonl(M_DIR / "corrected_combined_evaluation_reservation.jsonl")
        for u in r.get("units", [])
    }
    excl_rows = []
    seen_excl: Set[str] = set()
    for p in load_jsonl(v06_root / "passages.jsonl"):
        if p["passage_id"] in v06_holdouts:
            continue
        cm = resolve_canonical_work(p["doc_work_id"], p.get("author_id"), p.get("source_provenance", ""))
        for u in p.get("units", []):
            n = norm_ar(u.get("text_base", ""))
            if n and n not in eval_norms and n not in seen_excl:
                seen_excl.add(n)
                excl_rows.append({
                    "norm_sha256": hashlib.sha256(n.encode("utf-8")).hexdigest(),
                    "normalized_text": n,
                    "doc_work_id": p["doc_work_id"],
                    "canonical_work_id": cm["canonical_work_id"],
                })
    write_jsonl(OUT_DIR / "future_discovery_exclusion_inventory.jsonl", excl_rows)

    # Validation & continuation reports
    ce = inc_res["validation_report"]["compiler_eligibility"]
    ic = inc_res["validation_report"]["inventory_counts"]
    rsv = inc_res["validation_report"].get("reviewer_snapshot_validation", {})
    val_rep = {
        "task": "BAYAN-014W",
        "dataset_version": "BAYAN_internal_research_v0.6",
        "v06_zip_sha256": sha256_file(v06_zip),
        "v06_zip_bytes": v06_zip.stat().st_size,
        "inventory_counts": {
            "primary_candidates": ic["consolidated_primary_inventory"],
            "compiled_annotations": ce["compiled_annotations_count"],
            "compiled_passages": ce["compiled_passages_count"],
            "quarantined_candidates": ce["quarantined_count"],
            "calibration_overlaps_excluded": len(calibration_overlaps),
            "context_ordering_migrations": len(context_migrations),
            "repaired_duplicate_links": sum(1 for d in repaired_dups if d["repair_status"].startswith("REPAIRED")),
        },
        "primary_loci_by_family": rsv.get("primary_loci_by_family"),
        "export_fidelity": inc_res["fidelity_report"],
        "reviewer_snapshot_validation": rsv,
    }
    write_json(OUT_DIR / "incremental_validation_report.json", val_rep)
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-014W",
        "dataset_version": "BAYAN_internal_research_v0.6",
        "v06_zip_sha256": sha256_file(v06_zip),
        "primary_candidates": ic["consolidated_primary_inventory"],
        "compiled_annotations": ce["compiled_annotations_count"],
        "quarantined_candidates": ce["quarantined_count"],
        "held_014p_discovery_targets": 51,
        "corrected_combined_evaluation_reserved": 230,
    })

    shutil.rmtree(work_dir)
    print(json.dumps(val_rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
