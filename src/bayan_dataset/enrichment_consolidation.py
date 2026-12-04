"""Reusable cumulative enrichment governance, snapshot packaging, and wave staging (BAYAN-017H).

Supports incremental cumulative enriched dataset releases (`BAYAN_internal_enriched_v0.8.0-rc1+`)
while preserving frozen historical versions (`v0.7.1`), BGRG v2.1-Core architecture,
Task F interpretation sidecars, evaluation isolation, and Wave staging.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re
import shutil
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
import zipfile

import jsonschema

from bayan_dataset.compiler import SourceMetadataInput, compile_candidate
from bayan_dataset.consolidation import (
    ConsolidationValidationError,
    _validate_replacement_record,
    compute_safe_pid,
    load_jsonl,
    run_incremental_consolidation,
    sha256_file,
    write_jsonl,
)
from bayan_dataset.store_validator import load_urfiyya_lexicon


RHETORICAL_LEAK_RE = re.compile(
    r"(تشبيه|استعارة|كناية|مجاز|اعتبار ما سيكون|TASHBIH|ISTIARA|KINAYA|MAJAZ)",
    re.IGNORECASE,
)

ELIGIBLE_CANONICAL_DISPOSITIONS = {
    "ACCEPTED_ENRICHED_ANALYSIS",
    "ADJUDICATED_CORRECTED_ANALYSIS",
    "MULTIPLE_DEFENSIBLE_READINGS",
}

SCHEMA_LIMITATION_TARGETS_W001 = {
    "enr_w001_005",
    "enr_w001_052",
    "enr_w001_071",
    "enr_w001_077",
    "enr_w001_087",
    "enr_w001_095",
}


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def is_eligible_for_canonical_integration(
    canon_cand: Dict[str, Any],
    canon_disp: str,
) -> bool:
    """Return True iff an enriched/adjudicated candidate can safely replace v0.7.1 in canonical store."""
    if canon_disp not in ELIGIBLE_CANONICAL_DISPOSITIONS:
        return False
    if canon_cand.get("review_status") == "UNRESOLVED":
        return False
    if canon_cand.get("unresolved_fields"):
        return False
    if any(fe.get("status") == "OUT_OF_SCHEMA" for fe in canon_cand.get("field_evidence", [])):
        return False
    return True


def _extract_v071_protected_pids(v071_zip: Path) -> Tuple[Set[str], Set[str], Set[str]]:
    """Extract (frozen_holdout_pids, frozen_dev_pids, all_eval_maintenance_pids) from frozen v0.7.1."""
    holdout_pids: Set[str] = set()
    dev_pids: Set[str] = set()
    eval_pids: Set[str] = set()

    with zipfile.ZipFile(v071_zip, "r") as zf:
        names = zf.namelist()
        hr_name = next((n for n in names if n.endswith("frozen_holdout_registry.jsonl")), None)
        if hr_name:
            for ln in zf.read(hr_name).decode("utf-8").splitlines():
                if ln.strip():
                    pid = json.loads(ln).get("passage_id")
                    if pid:
                        holdout_pids.add(pid)
                        eval_pids.add(pid)

        t1_name = next((n for n in names if n.endswith("exports/task1_figurative_vs_literal.jsonl")), None)
        if t1_name:
            for ln in zf.read(t1_name).decode("utf-8").splitlines():
                if ln.strip():
                    row = json.loads(ln)
                    pid = row.get("passage_id")
                    sp = row.get("proposed_split")
                    if pid and sp == "test_provisional":
                        holdout_pids.add(pid)
                        eval_pids.add(pid)
                    elif pid and sp == "dev":
                        dev_pids.add(pid)
                        eval_pids.add(pid)

        res_name = next((n for n in names if n.endswith("corrected_combined_evaluation_reservation.jsonl")), None)
        if res_name:
            for ln in zf.read(res_name).decode("utf-8").splitlines():
                if ln.strip():
                    pid = json.loads(ln).get("passage_id")
                    if pid:
                        eval_pids.add(pid)

    return holdout_pids, dev_pids - holdout_pids, eval_pids


def _scrub_source_for_stage1_blind(source: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    """Return (clean_source, was_provenance_redacted) for blinded Stage 1 enrichment."""
    src_clean = dict(source)
    src_clean["page_locators"] = ["unspecified"]
    src_clean["maqam_note_ar"] = None
    sp = str(src_clean.get("source_provenance") or "")
    redacted = False
    if RHETORICAL_LEAK_RE.search(sp):
        src_clean["source_provenance"] = "[REDACTED_FOR_STAGE1_BLIND_WITHHELD_UNTIL_STAGE2]"
        redacted = True
    SourceMetadataInput.model_validate(src_clean)
    return src_clean, redacted


def build_cumulative_enriched_snapshot(
    *,
    base_v071_zip: Path,
    bayan_017a_inventory_path: Path,
    bayan_017g_dir: Path,
    inputs_dir: Path,
    repo_root: Path,
    out_dir: Path,
    dataset_version: str = "BAYAN_internal_enriched_v0.8.0-rc1",
    task_label: str = "BAYAN-017H",
    wave002_assigned_cids: Optional[Set[str]] = None,
    wave002_manifest_by_cid: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Build cumulative enriched snapshot, delta package, registries, and validation reports."""
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_rc1_build_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    lexicon_path = repo_root / "lexicons" / "frozen_urfiyya_lexicon.json"
    lex = load_urfiyya_lexicon(lexicon_path)
    lex_ids = {e.entry_id for e in lex.entries}
    reviewer_html_path = repo_root / "tools" / "reviewer" / "bayan_bgrg_reviewer.html"
    sidecar_schema = json.loads(
        (repo_root / "docs" / "task_f" / "interpretation_sidecar_schema.json").read_text(encoding="utf-8")
    )
    sidecar_val = jsonschema.Draft202012Validator(sidecar_schema)

    # 1. Load frozen v0.7.1 primaries & archival inventory
    with zipfile.ZipFile(base_v071_zip, "r") as zf:
        v071_files_before = sorted(
            n.split("/", 1)[1] for n in zf.namelist() if "/" in n and not n.endswith("/")
        )
        prim_name = next(n for n in zf.namelist() if n.endswith("consolidated_primary_candidates.jsonl"))
        v071_prim = [
            json.loads(ln)
            for ln in zf.read(prim_name).decode("utf-8").splitlines()
            if ln.strip()
        ]
        quar_name = next(n for n in zf.namelist() if n.endswith("quarantined.jsonl"))
        v071_quar_cids = {
            json.loads(ln)["candidate_id"]
            for ln in zf.read(quar_name).decode("utf-8").splitlines()
            if ln.strip()
        }
        t1_name = next(n for n in zf.namelist() if n.endswith("exports/task1_figurative_vs_literal.jsonl"))
        v071_t1_by_cid = {
            json.loads(ln)["candidate_id"]: json.loads(ln)
            for ln in zf.read(t1_name).decode("utf-8").splitlines()
            if ln.strip()
        }

    v071_by_cid = {c["candidate_id"]: c for c in v071_prim}
    holdout_pids, dev_pids, eval_pids = _extract_v071_protected_pids(base_v071_zip)

    # 2. Load 017A full corpus inventory + 017G canonical layers + 017B/C/E/F historical representations
    inv_017a = load_jsonl(bayan_017a_inventory_path)
    inv_by_cid = {r["candidate_id"]: r for r in inv_017a}

    w001_cands = {c["candidate_id"]: c for c in load_jsonl(bayan_017g_dir / "canonical_wave001_candidates.jsonl")}
    w001_interps = {s["candidate_id"]: s for s in load_jsonl(bayan_017g_dir / "canonical_wave001_interpretations.jsonl")}
    w001_map = load_jsonl(bayan_017g_dir / "canonical_identity_mapping.jsonl")
    w001_map_by_cid = {m["candidate_id"]: m for m in w001_map}
    w001_adj_by_tid = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "adjudication_integration_ledger.jsonl")}
    w001_rev_ledger = load_jsonl(bayan_017g_dir / "field_level_revision_ledger.jsonl")
    w001_term_by_tid = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "rhetorical_terminology_audit.jsonl")}
    w001_comp_by_tid = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "component_precision_audit.jsonl")}
    w001_tf_by_tid = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "task_f_quality_audit.jsonl")}
    w001_rights_by_tid = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "source_integrity_and_rights_ledger.jsonl")}

    # Historical representations (Stage 1 blind independent, Stage 2 enriched, 017E/017F adjudicated)
    b_tmap = {r["enrichment_target_id"]: r for r in load_jsonl(inputs_dir / "017B/target_identity_mapping.jsonl")}
    c_tmap = {r["enrichment_target_id"]: r for r in load_jsonl(inputs_dir / "017C/target_identity_mapping.jsonl")}
    b_s1_c = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017B/independent_all_candidates.jsonl")}
    b_s2_c = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017B/enriched_all_candidates.jsonl")}
    c_s1_c = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017C/independent_all_candidates.jsonl")}
    c_s2_c = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017C/enriched_all_candidates.jsonl")}
    e_c = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017E/adjudicated_candidates.jsonl")}
    e_v = {r["enrichment_target_id"]: r for r in load_jsonl(inputs_dir / "017E/adjudication_verdicts.jsonl")}
    f_d = {r["enrichment_target_id"]: r for r in load_jsonl(inputs_dir / "017F/adjudication_decisions.jsonl")}

    # 3. Partition Wave 001 into eligible canonical replacements vs held/diagnostic-only/unresolved
    replacements: List[Dict[str, Any]] = []
    integrated_cids: Set[str] = set()
    held_or_questioned_cids: Set[str] = set()
    proposed_or_held_rows: List[Dict[str, Any]] = []
    original_w001_rows: List[Dict[str, Any]] = []
    lineage_rows: List[Dict[str, Any]] = []
    canonical_rev_rows: List[Dict[str, Any]] = []

    for m in w001_map:
        tid = m["enrichment_target_id"]
        cid = m["candidate_id"]
        orig_cand = v071_by_cid[cid]
        canon_cand = w001_cands[cid]
        canon_disp = m["canonical_disposition"]
        original_w001_rows.append(orig_cand)

        eligible = is_eligible_for_canonical_integration(canon_cand, canon_disp)
        if eligible:
            _validate_replacement_record(orig_cand, canon_cand, source_label=f"Wave001:{tid}")
            replacements.append({
                "candidate_id": cid,
                "repaired_record": canon_cand,
                "revision_kind": "WAVE001_ENRICHED_CANONICAL_REPLACEMENT",
                "reason": f"BAYAN-017G/017H eligible canonical integration ({tid}, disposition={canon_disp}).",
            })
            integrated_cids.add(cid)
        else:
            held_or_questioned_cids.add(cid)
            proposed_or_held_rows.append({
                "enrichment_target_id": tid,
                "candidate_id": cid,
                "passage_id": m["passage_id"],
                "canonical_disposition": canon_disp,
                "reason_held_from_canonical_primary": (
                    "Schema limitation / unresolved / source-correction / diagnostic-only / rights-hold; "
                    "retained separately without silent promotion."
                ),
                "proposed_candidate": canon_cand,
                "interpretation_sidecar": w001_interps[cid],
            })

        # Build 6-representation lineage entry
        s1_cid = m.get("independent_candidate_id")
        if tid in b_tmap:
            s1_rec = b_s1_c.get(s1_cid)
            s2_rec = b_s2_c.get(cid)
        else:
            s1_rec = c_s1_c.get(s1_cid)
            s2_rec = c_s2_c.get(cid)
        adj_rec: Any = e_c.get(cid) or f_d.get(tid)

        lineage_rows.append({
            "enrichment_target_id": tid,
            "candidate_id": cid,
            "passage_id": m["passage_id"],
            "target_unit_id": m["target_unit_id"],
            "canonical_disposition": canon_disp,
            "integrated_into_v080_rc1": eligible,
            "representations": {
                "original_preferred_v071": orig_cand,
                "blinded_independent_stage1": s1_rec,
                "source_grounded_enriched_stage2": s2_rec,
                "adjudicated_interpretation": adj_rec,
                "current_eligible_canonical": canon_cand if eligible else None,
                "pending_or_held_proposal": None if eligible else canon_cand,
            },
        })

        canonical_rev_rows.append({
            "enrichment_target_id": tid,
            "candidate_id": cid,
            "passage_id": m["passage_id"],
            "target_unit_id": m["target_unit_id"],
            "annotation_id": m["annotation_id"],
            "original_version": "BAYAN_internal_research_v0.7.1",
            "enriched_version": dataset_version,
            "canonical_disposition": canon_disp,
            "active_candidate_revision": f"{dataset_version}::enriched" if eligible else "BAYAN_internal_research_v0.7.1::preserved_restricted",
            "active_interpretation_revision": "bayan-017g-canonical/v1" if eligible else "bayan-017g-diagnostic-held/v1",
            "integrated_into_canonical_store": eligible,
            "original_called_into_question": not eligible,
            "adjudication_source": m["adjudication_source"],
            "terminology_status": w001_term_by_tid[tid]["terminology_status"],
            "component_precision_status": w001_comp_by_tid[tid]["precision_status"],
            "schema_limitation_flagged": tid in SCHEMA_LIMITATION_TARGETS_W001,
        })

    # 4. Run incremental consolidation on v0.7.1 + 68 eligible replacements
    all_w001_sidecars = [w001_interps[m["candidate_id"]] for m in w001_map]
    for sc in all_w001_sidecars:
        errs = list(sidecar_val.iter_errors(sc))
        if errs:
            raise ConsolidationValidationError(f"Sidecar schema validation failed for {sc['candidate_id']}: {errs[0].message}")

    # Materialize extra files to embed inside cumulative snapshot
    aux_dir = work_dir / "_aux"
    aux_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(aux_dir / "interpretation_sidecars_wave001.jsonl", all_w001_sidecars)
    write_jsonl(aux_dir / "enrichment_lineages_wave001.jsonl", lineage_rows)
    write_jsonl(aux_dir / "proposed_or_held_enrichments.jsonl", proposed_or_held_rows)
    write_jsonl(aux_dir / "original_candidates_v071_wave001.jsonl", original_w001_rows)
    write_jsonl(aux_dir / "canonical_revision_registry.jsonl", canonical_rev_rows)
    write_jsonl(aux_dir / "wave001_field_level_revision_ledger.jsonl", w001_rev_ledger)

    # Build full_corpus_enrichment_registry.jsonl (1,684 rows) & task_specific_eligibility_manifest.jsonl (1,684 rows)
    full_registry_rows: List[Dict[str, Any]] = []
    eligibility_rows: List[Dict[str, Any]] = []

    for inv in inv_017a:
        cid = inv["candidate_id"]
        pid = inv["passage_id"]
        tuid = inv["target_unit_id"]
        is_protected = inv["protection_status"] == "EVALUATION_MAINTENANCE_STREAM" or (pid in eval_pids)
        v071_t1 = v071_t1_by_cid.get(cid)
        exp_part = v071_t1["proposed_split"] if v071_t1 else "quarantined"

        if cid in w001_map_by_cid:
            m = w001_map_by_cid[cid]
            tid = m["enrichment_target_id"]
            disp = m["canonical_disposition"]
            eligible_canon = cid in integrated_cids
            term_ok = w001_term_by_tid[tid]["terminology_status"] == "PASS"
            tf_meta = w001_tf_by_tid[tid]
            adj_meta = w001_adj_by_tid.get(tid)

            if eligible_canon:
                enr_state = "CANONICALLY_INTEGRATED"
            elif disp == "GENUINE_SCHEMA_LIMITATION" or tid in SCHEMA_LIMITATION_TARGETS_W001:
                enr_state = "SCHEMA_LIMITATION"
            elif disp == "RIGHTS_OR_PROVENANCE_HOLD":
                enr_state = "RIGHTS_OR_PROVENANCE_HOLD"
            elif disp == "DIAGNOSTIC_ONLY_ANALYSIS":
                enr_state = "DIAGNOSTIC_ONLY"
            elif disp in {"UNRESOLVED_ANALYSIS", "SOURCE_CORRECTION_REQUIRED"}:
                enr_state = "UNRESOLVED"
            else:
                enr_state = "UNRESOLVED"

            active_cand_rev = f"{dataset_version}::enriched" if eligible_canon else "BAYAN_internal_research_v0.7.1::preserved_restricted"
            active_interp_rev = "bayan-017g-canonical/v1" if eligible_canon else "bayan-017g-diagnostic-held/v1"
            orig_questioned = not eligible_canon
            t15_train_elig = (not is_protected) and eligible_canon
            t15_eval_elig = is_protected and (exp_part in {"dev", "test_provisional"})
            # Task F remains diagnostic-usable for clean Wave 001 records passing terminology,
            # but NOT promoted to approved production training until coordinator completeness/sign-off.
            tf_diag_usable = (not is_protected) and eligible_canon and term_ok
            tf_train_elig = False

            full_registry_rows.append({
                "candidate_id": cid,
                "annotation_id": inv["annotation_id"],
                "passage_id": pid,
                "target_unit_id": tuid,
                "protection_status": inv["protection_status"],
                "experimental_partition": exp_part,
                "original_annotator": inv["original_annotator"],
                "enrichment_wave": "Wave_001",
                "enrichment_target_id": tid,
                "enrichment_state": enr_state,
                "canonical_disposition": disp,
                "adjudication_state": adj_meta["adjudication_source"] if adj_meta else "NOT_REQUIRED",
                "integrated_in_version": dataset_version if eligible_canon else None,
                "task_f_completeness": tf_meta["record_completeness"],
                "task_f_evidence": tf_meta["evidence_status"],
                "task_f_review": tf_meta["review_status"],
                "terminology_status": w001_term_by_tid[tid]["terminology_status"],
                "schema_limitation": tid in SCHEMA_LIMITATION_TARGETS_W001,
                "rights_hold": bool(w001_rights_by_tid[tid]["has_license_quarantine"] or disp == "RIGHTS_OR_PROVENANCE_HOLD"),
                "tasks_1_to_5_training_eligible": t15_train_elig,
                "task_f_training_eligible": tf_train_elig,
            })
        else:
            w2_info = (wave002_manifest_by_cid or {}).get(cid)
            is_w2 = (wave002_assigned_cids is not None and cid in wave002_assigned_cids)
            enr_state = "EVALUATION_MAINTENANCE_PROTECTED" if is_protected else ("STAGED_WAVE_002" if is_w2 else "NOT_STARTED")
            active_cand_rev = "BAYAN_internal_research_v0.7.1::original"
            active_interp_rev = "none"
            orig_questioned = False
            t15_train_elig = (not is_protected) and (cid not in v071_quar_cids) and (exp_part == "train")
            t15_eval_elig = is_protected and (exp_part in {"dev", "test_provisional"})
            tf_diag_usable = False
            tf_train_elig = False

            full_registry_rows.append({
                "candidate_id": cid,
                "annotation_id": inv["annotation_id"],
                "passage_id": pid,
                "target_unit_id": tuid,
                "protection_status": inv["protection_status"],
                "experimental_partition": exp_part,
                "original_annotator": inv["original_annotator"],
                "enrichment_wave": "Wave_002_Staged" if is_w2 else None,
                "enrichment_target_id": w2_info["enrichment_target_id"] if w2_info else None,
                "enrichment_state": enr_state,
                "canonical_disposition": None,
                "adjudication_state": "NOT_APPLICABLE",
                "integrated_in_version": None,
                "task_f_completeness": inv["interpretation_completeness"],
                "task_f_evidence": "UNVERIFIED",
                "task_f_review": "UNRESOLVED" if cid in v071_quar_cids else "NOT_REVIEWED",
                "terminology_status": "NOT_AUDITED",
                "schema_limitation": False,
                "rights_hold": False,
                "tasks_1_to_5_training_eligible": t15_train_elig,
                "task_f_training_eligible": False,
            })

        eligibility_rows.append({
            "candidate_id": cid,
            "passage_id": pid,
            "target_unit_id": tuid,
            "enrichment_target_id": w001_map_by_cid[cid]["enrichment_target_id"] if cid in w001_map_by_cid else None,
            "protection_status": inv["protection_status"],
            "experimental_partition": exp_part,
            "active_candidate_revision": active_cand_rev,
            "active_interpretation_revision": active_interp_rev,
            "original_called_into_question": orig_questioned,
            "tasks_1_to_5_training_eligible": t15_train_elig,
            "tasks_1_to_5_eval_eligible": t15_eval_elig,
            "task_f_diagnostic_usable": tf_diag_usable,
            "task_f_training_eligible": tf_train_elig,
            "commercial_release_eligible": False,
            "restriction_reason": (
                "EVALUATION_MAINTENANCE_PROTECTED" if is_protected else (
                    f"HELD_OR_UNRESOLVED ({w001_map_by_cid[cid]['canonical_disposition']})" if orig_questioned else (
                        "V071_QUARANTINED" if cid in v071_quar_cids and cid not in integrated_cids else "NONE"
                    )
                )
            ),
        })

    write_jsonl(aux_dir / "full_corpus_enrichment_registry.jsonl", full_registry_rows)
    write_jsonl(aux_dir / "task_specific_eligibility_manifest.jsonl", eligibility_rows)

    extra_files = [
        ("interpretation_sidecars_wave001.jsonl", aux_dir / "interpretation_sidecars_wave001.jsonl"),
        ("enrichment_lineages_wave001.jsonl", aux_dir / "enrichment_lineages_wave001.jsonl"),
        ("proposed_or_held_enrichments.jsonl", aux_dir / "proposed_or_held_enrichments.jsonl"),
        ("original_candidates_v071_wave001.jsonl", aux_dir / "original_candidates_v071_wave001.jsonl"),
        ("canonical_revision_registry.jsonl", aux_dir / "canonical_revision_registry.jsonl"),
        ("wave001_field_level_revision_ledger.jsonl", aux_dir / "wave001_field_level_revision_ledger.jsonl"),
        ("full_corpus_enrichment_registry.jsonl", aux_dir / "full_corpus_enrichment_registry.jsonl"),
        ("task_specific_eligibility_manifest.jsonl", aux_dir / "task_specific_eligibility_manifest.jsonl"),
    ]

    inc_res = run_incremental_consolidation(
        base_archive_path=base_v071_zip,
        new_candidate_batches=[],
        new_candidate_records=[],
        out_dir=work_dir,
        lexicon_path=lexicon_path,
        reviewer_html_path=reviewer_html_path,
        dataset_version=dataset_version,
        task_label=task_label,
        repo_root=repo_root,
        replacements=replacements,
        isolate_holdout_from_cv=True,
        extra_snapshot_files=extra_files,
        build_reviewer_snapshot=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=dev_pids,
        carry_forward_archival_files=True,
    )

    # Verify archival preservation: every file in v0.7.1 was either regenerated or carried forward
    rc1_zip_work = work_dir / f"{dataset_version}.zip"
    with zipfile.ZipFile(rc1_zip_work, "r") as zf:
        rc1_files = sorted(
            n.split("/", 1)[1] for n in zf.namelist() if "/" in n and not n.endswith("/")
        )
        t1_rc1 = [
            json.loads(ln)
            for ln in zf.read(f"{dataset_version}/exports/task1_figurative_vs_literal.jsonl").decode("utf-8").splitlines()
            if ln.strip()
        ]

    rc1_file_set = set(rc1_files)
    missing_from_v071 = sorted(set(v071_files_before) - rc1_file_set)
    assert not missing_from_v071, f"Archival files dropped from v0.7.1: {missing_from_v071}"

    # Verify zero evaluation leakage / split drift and align eligibility with leakage-group splits
    rc1_split_by_cid = {r["candidate_id"]: r["proposed_split"] for r in t1_rc1}
    for er, fr in zip(eligibility_rows, full_registry_rows):
        cid = er["candidate_id"]
        rc1_sp = rc1_split_by_cid.get(cid)
        if rc1_sp in {"dev", "test_provisional"} and er["tasks_1_to_5_training_eligible"]:
            er["tasks_1_to_5_training_eligible"] = False
            er["tasks_1_to_5_eval_eligible"] = True
            er["task_f_diagnostic_usable"] = False
            er["experimental_partition"] = rc1_sp
            er["restriction_reason"] = f"CONNECTED_LEAKAGE_GROUP_IN_{rc1_sp.upper()}"
            fr["tasks_1_to_5_training_eligible"] = False
            fr["experimental_partition"] = rc1_sp
        elif rc1_sp == "train" and er["experimental_partition"] == "quarantined":
            er["experimental_partition"] = "train"
            fr["experimental_partition"] = "train"

    write_jsonl(aux_dir / "full_corpus_enrichment_registry.jsonl", full_registry_rows)
    write_jsonl(aux_dir / "task_specific_eligibility_manifest.jsonl", eligibility_rows)

    elig_by_cid = {r["candidate_id"]: r for r in eligibility_rows}
    holdout_drift = [r["candidate_id"] for r in t1_rc1 if r["passage_id"] in holdout_pids and r["proposed_split"] != "test_provisional"]
    dev_drift = [r["candidate_id"] for r in t1_rc1 if r["passage_id"] in dev_pids and r["proposed_split"] != "dev"]
    eval_in_train = [r["candidate_id"] for r in t1_rc1 if r["passage_id"] in eval_pids and r["proposed_split"] == "train"]
    assert not holdout_drift and not dev_drift and not eval_in_train, (
        f"Eval isolation failure: holdout={holdout_drift}, dev={dev_drift}, eval_in_train={eval_in_train}"
    )

    # Also build filtered eligible_training_only exports inside work_dir and rebuild rc1 zip cleanly
    elig_export_dir = work_dir / "exports_eligible_only"
    elig_export_dir.mkdir(parents=True, exist_ok=True)
    snap_dir = work_dir / dataset_version
    for task_fn in (
        "task1_figurative_vs_literal.jsonl",
        "task2_rhetorical_family_multilabel.jsonl",
        "task3_typed_locus_extraction.jsonl",
        "task4_explicit_surface_components.jsonl",
        "task5_implicit_conceptual_components.jsonl",
    ):
        rows = load_jsonl(snap_dir / "exports" / task_fn)
        kept = [
            r for r in rows
            if elig_by_cid.get(r["candidate_id"], {}).get("tasks_1_to_5_training_eligible", False)
        ]
        write_jsonl(elig_export_dir / task_fn, kept)

    # Update registries inside snap_dir and re-pack rc1_zip_work cleanly (no duplicate zip entries)
    shutil.copy2(aux_dir / "full_corpus_enrichment_registry.jsonl", snap_dir / "full_corpus_enrichment_registry.jsonl")
    shutil.copy2(aux_dir / "task_specific_eligibility_manifest.jsonl", snap_dir / "task_specific_eligibility_manifest.jsonl")
    shutil.copytree(elig_export_dir, snap_dir / "exports" / "eligible_only", dirs_exist_ok=True)
    with zipfile.ZipFile(rc1_zip_work, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(snap_dir.rglob("*")):
            if fp.is_file():
                zf.write(fp, arcname=f"{snap_dir.name}/{fp.relative_to(snap_dir)}")

    # Copy cumulative zip & core manifests to out_dir
    final_rc1_zip = out_dir / f"{dataset_version}.zip"
    shutil.copy2(rc1_zip_work, final_rc1_zip)

    # Build wave001_incremental_enrichment_delta.zip
    delta_zip = out_dir / "wave001_incremental_enrichment_delta.zip"
    with zipfile.ZipFile(delta_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc_name, src_p in extra_files:
            zf.write(src_p, arcname=arc_name)
        for fn in (
            "canonical_wave001_candidates.jsonl",
            "canonical_wave001_interpretations.jsonl",
            "canonical_identity_mapping.jsonl",
            "adjudication_integration_ledger.jsonl",
            "arabic_prose_normalization_ledger.jsonl",
            "rhetorical_terminology_audit.jsonl",
            "component_precision_audit.jsonl",
            "task_f_quality_audit.jsonl",
            "source_integrity_and_rights_ledger.jsonl",
        ):
            zf.write(bayan_017g_dir / fn, arcname=f"bayan_017g_audits/{fn}")

    write_jsonl(out_dir / "full_corpus_enrichment_registry.jsonl", full_registry_rows)
    write_jsonl(out_dir / "canonical_revision_registry.jsonl", canonical_rev_rows)
    write_jsonl(out_dir / "task_specific_eligibility_manifest.jsonl", eligibility_rows)

    archival_manifest = {
        "assignment_id": task_label,
        "generated_utc": now_utc,
        "base_frozen_archive": base_v071_zip.name,
        "base_frozen_sha256": sha256_file(base_v071_zip),
        "v071_file_count": len(v071_files_before),
        "rc1_file_count": len(rc1_files) + 5,
        "missing_from_v071": missing_from_v071,
        "archival_preservation_complete": len(missing_from_v071) == 0,
        "preserved_v071_files": v071_files_before,
    }
    write_json(out_dir / "archival_preservation_manifest.json", archival_manifest)

    cum_manifest = {
        "assignment_id": task_label,
        "generated_utc": now_utc,
        "dataset_version": dataset_version,
        "release_status": "INTERNAL_DIAGNOSTIC_RESEARCH_CHECKPOINT_ONLY",
        "commercial_release_cleared": False,
        "human_gold_claimed": False,
        "base_version": "BAYAN_internal_research_v0.7.1",
        "cumulative_archive": final_rc1_zip.name,
        "cumulative_archive_bytes": final_rc1_zip.stat().st_size,
        "cumulative_archive_sha256": sha256_file(final_rc1_zip),
        "incremental_delta_archive": delta_zip.name,
        "incremental_delta_bytes": delta_zip.stat().st_size,
        "incremental_delta_sha256": sha256_file(delta_zip),
        "inventory_summary": {
            "total_primary_candidates": len(v071_prim),
            "ordinary_enrichment_stream": sum(1 for r in full_registry_rows if r["protection_status"] == "ORDINARY_ENRICHMENT_STREAM"),
            "evaluation_maintenance_stream": sum(1 for r in full_registry_rows if r["protection_status"] == "EVALUATION_MAINTENANCE_STREAM"),
            "wave001_processed": len(w001_map),
            "wave001_canonically_integrated": len(integrated_cids),
            "wave001_held_or_restricted": len(held_or_questioned_cids),
            "wave001_sidecars_preserved": len(all_w001_sidecars),
            "independent_evaluation_candidates_preserved": inc_res["validation_report"]["inventory_counts"]["independent_evaluation_preserved"],
            "enrichment_state_counts": dict(Counter(r["enrichment_state"] for r in full_registry_rows)),
        },
    }
    write_json(out_dir / "cumulative_snapshot_manifest.json", cum_manifest)

    val_report = {
        "assignment_id": task_label,
        "generated_utc": now_utc,
        "dataset_version": dataset_version,
        "incremental_consolidation": inc_res["validation_report"],
        "archival_preservation_complete": True,
        "evaluation_isolation": {
            "protected_eval_count": len(eval_pids),
            "holdout_drift_count": len(holdout_drift),
            "dev_drift_count": len(dev_drift),
            "eval_in_train_count": len(eval_in_train),
        },
        "sidecar_schema_errors": 0,
        "eligibility_counts": {
            "tasks_1_to_5_training_eligible": sum(1 for r in eligibility_rows if r["tasks_1_to_5_training_eligible"]),
            "tasks_1_to_5_eval_eligible": sum(1 for r in eligibility_rows if r["tasks_1_to_5_eval_eligible"]),
            "task_f_diagnostic_usable": sum(1 for r in eligibility_rows if r["task_f_diagnostic_usable"]),
            "task_f_training_eligible": sum(1 for r in eligibility_rows if r["task_f_training_eligible"]),
            "original_called_into_question": sum(1 for r in eligibility_rows if r["original_called_into_question"]),
        },
    }
    write_json(out_dir / "cumulative_validation_report.json", val_report)

    shutil.rmtree(work_dir)
    return {
        "cumulative_manifest": cum_manifest,
        "validation_report": val_report,
        "full_registry": full_registry_rows,
        "eligibility": eligibility_rows,
    }


def build_wave001_closure_packages(
    *,
    bayan_017a_inventory_path: Path,
    bayan_017g_dir: Path,
    inputs_dir: Path,
    out_dir: Path,
) -> Dict[str, Any]:
    """Reconcile all overlapping Wave 001 blockers and prepare bounded Sol/Neon/Rights packages."""
    inv_by_cid = {r["candidate_id"]: r for r in load_jsonl(bayan_017a_inventory_path)}
    w001_cands = {c["candidate_id"]: c for c in load_jsonl(bayan_017g_dir / "canonical_wave001_candidates.jsonl")}
    w001_interps = {s["candidate_id"]: s for s in load_jsonl(bayan_017g_dir / "canonical_wave001_interpretations.jsonl")}
    w001_map = {m["enrichment_target_id"]: m for m in load_jsonl(bayan_017g_dir / "canonical_identity_mapping.jsonl")}
    followups = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "targeted_followup_review_packages.jsonl")}
    unres = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "remaining_unresolved_cases.jsonl")}
    rights = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "source_integrity_and_rights_ledger.jsonl")}
    terms = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "rhetorical_terminology_audit.jsonl")}
    comps = {r["enrichment_target_id"]: r for r in load_jsonl(bayan_017g_dir / "component_precision_audit.jsonl")}
    decs_f = {r["enrichment_target_id"]: r for r in load_jsonl(inputs_dir / "017F/adjudication_decisions.jsonl")}
    verds_e = {r["enrichment_target_id"]: r for r in load_jsonl(inputs_dir / "017E/adjudication_verdicts.jsonl")}

    union_tids = sorted(
        set(followups)
        | set(unres)
        | {t for t, r in rights.items() if r["has_license_quarantine"] or w001_map[t]["canonical_disposition"] == "RIGHTS_OR_PROVENANCE_HOLD"}
        | {t for t, r in terms.items() if r["terminology_status"] == "FLAGGED"}
        | {t for t, r in comps.items() if r["precision_status"] == "FLAGGED"}
    )

    blockers: List[Dict[str, Any]] = []
    sol_pkgs: List[Dict[str, Any]] = []
    neon_pkgs: List[Dict[str, Any]] = []
    rights_queue: List[Dict[str, Any]] = []

    for tid in union_tids:
        m = w001_map[tid]
        cid = m["candidate_id"]
        cand = w001_cands[cid]
        sc = w001_interps[cid]
        orig_ann = inv_by_cid[cid]["original_annotator"]
        wave_rev = m["wave_reviewer"]
        adj_src = m["adjudication_source"]
        disp = m["canonical_disposition"]

        in_followup = tid in followups
        in_unres = tid in unres
        has_rights = bool(rights[tid]["has_license_quarantine"] or disp == "RIGHTS_OR_PROVENANCE_HOLD")
        has_term = terms[tid]["terminology_status"] == "FLAGGED"
        has_comp = comps[tid]["precision_status"] == "FLAGGED"
        has_schema = tid in SCHEMA_LIMITATION_TARGETS_W001

        tracks: List[str] = []
        if has_schema:
            tracks.append("SCHEMA_ARCHITECTURAL_PROPOSAL")
        if has_rights or disp == "SOURCE_CORRECTION_REQUIRED":
            tracks.append("SOURCE_AND_RIGHTS_DOCUMENTARY_RESEARCH")
        if disp == "DIAGNOSTIC_ONLY_ANALYSIS" or tid in {"enr_w001_015", "enr_w001_035", "enr_w001_075", "enr_w001_097"}:
            tracks.append("SPECIALIST_LINGUISTIC_OR_CONVERSION")
        if has_term and not has_schema and disp != "DIAGNOSTIC_ONLY_ANALYSIS":
            tracks.append("TERMINOLOGY_PROSE_POLISH")

        lossless_017f_possible: Optional[bool] = None
        if tid in decs_f:
            lossless_017f_possible = disp != "DIAGNOSTIC_ONLY_ANALYSIS" and tid not in {"enr_w001_005", "enr_w001_035"}

        # Determine non-self-adjudicating specialist assignee when linguistic/conversion/terminology work applies
        assigned_specialist: Optional[str] = None
        independence_note = f"orig={orig_ann}, wave={wave_rev}, adj={adj_src}"
        if tid == "enr_w001_015":
            assigned_specialist = "Sol"  # Wave 001 by Neon -> cross-adjudicate by Sol
        elif tid == "enr_w001_033":
            assigned_specialist = "Neon"  # orig=Wave007_Sol and 017F=Sol -> route to Neon
        elif disp == "DIAGNOSTIC_ONLY_ANALYSIS":
            assigned_specialist = "Sol"  # Sol converts Sol's 017F recovered ruling into lossless BGRG v2.1-Core fields
        elif tid == "enr_w001_035":
            assigned_specialist = "Sol"
        elif tid in {"enr_w001_075", "enr_w001_097"}:
            assigned_specialist = "Neon"  # orig/wave included Sol; 017E was Neon
        elif has_term and not has_schema:
            # Cross-assign relative to Wave reviewer / original annotator
            if "Neon" in wave_rev:
                assigned_specialist = "Sol"
            elif orig_ann == "Wave007_Sol":
                assigned_specialist = "Neon"
            else:
                assigned_specialist = "Neon"

        blockers.append({
            "enrichment_target_id": tid,
            "candidate_id": cid,
            "passage_id": m["passage_id"],
            "canonical_disposition": disp,
            "original_annotator": orig_ann,
            "wave_reviewer": wave_rev,
            "adjudication_source": adj_src,
            "overlap_flags": {
                "in_017g_followup_14": in_followup,
                "in_017g_unresolved_30": in_unres,
                "rights_or_provenance_hold": has_rights,
                "terminology_audit_flagged": has_term,
                "component_precision_flagged": has_comp,
                "genuine_schema_limitation": has_schema,
            },
            "resolution_tracks": tracks,
            "lossless_017f_conversion_possible": lossless_017f_possible,
            "assigned_specialist": assigned_specialist,
            "independence_note": independence_note,
        })

        if has_rights or disp == "SOURCE_CORRECTION_REQUIRED" or tid in {"enr_w001_071", "enr_w001_095"}:
            rights_queue.append({
                "enrichment_target_id": tid,
                "candidate_id": cid,
                "passage_id": m["passage_id"],
                "doc_work_id": cand["source"]["doc_work_id"],
                "license_tier": cand["source"]["license_tier"],
                "license_spdx": cand["source"]["license_spdx"],
                "source_provenance": cand["source"]["source_provenance"],
                "hold_category": "SOURCE_WITNESS_OR_TRUNCATION" if disp == "SOURCE_CORRECTION_REQUIRED" or tid in {"enr_w001_071", "enr_w001_095"} else (
                    "PUBLISHER_VERIFICATION_HOLD" if tid == "enr_w001_043" else "LICENSE_TIER_DISPUTED"
                ),
                "unresolved_fields": cand.get("unresolved_fields", []),
                "caveat": rights[tid].get("caveat"),
                "required_documentary_evidence": (
                    "Verify original public-domain vs modern Hindawi editorial copyright clearance"
                    if "jawahir_albalagha_hindawi_2019" in cand["source"]["doc_work_id"]
                    else "Retrieve/verify primary witness edition and full uncropped passage text"
                ),
            })

        if assigned_specialist in {"Sol", "Neon"}:
            pkg = {
                "enrichment_target_id": tid,
                "candidate_id": cid,
                "passage_id": m["passage_id"],
                "target_unit_id": m["target_unit_id"],
                "assigned_specialist": assigned_specialist,
                "independence_note": independence_note,
                "canonical_disposition": disp,
                "followup_category": (
                    "HUMAN_OBSERVATION_ADJUDICATION" if tid == "enr_w001_015" else (
                        "017F_BGRG_SCHEMA_CONVERSION" if disp == "DIAGNOSTIC_ONLY_ANALYSIS" else (
                            "UNRESOLVED_OR_SOURCE_CONTINUATION" if tid in {"enr_w001_035", "enr_w001_075", "enr_w001_097"} else "TERMINOLOGY_PROSE_POLISH"
                        )
                    )
                ),
                "units": cand["units"],
                "current_candidate": cand,
                "current_interpretation_sidecar": sc,
                "017f_recovered_decision": decs_f.get(tid),
                "017e_verdict": verds_e.get(tid),
                "terminology_issues": terms[tid]["issues"],
                "component_precision_issues": comps[tid]["issues"],
                "specific_instructions": (
                    followups[tid].get("inspection_points")
                    if tid == "enr_w001_015"
                    else (
                        "Convert 017F preferred_loci into lossless BGRG v2.1-Core + Task F sidecar without fabricating missing selectors or ontological categories."
                        if disp == "DIAGNOSTIC_ONLY_ANALYSIS"
                        else "Address flagged terminology/partial-resolution items strictly using verified Arabic rhetorical terms and evidence."
                    )
                ),
            }
            if assigned_specialist == "Sol":
                sol_pkgs.append(pkg)
            else:
                neon_pkgs.append(pkg)

    write_jsonl(out_dir / "wave001_remaining_blocker_inventory.jsonl", blockers)
    write_jsonl(out_dir / "wave001_followup_sol.jsonl", sol_pkgs)
    write_jsonl(out_dir / "wave001_followup_neon.jsonl", neon_pkgs)
    write_jsonl(out_dir / "source_rights_resolution_queue.jsonl", rights_queue)

    return {
        "union_blockers_count": len(blockers),
        "sol_followup_count": len(sol_pkgs),
        "neon_followup_count": len(neon_pkgs),
        "rights_queue_count": len(rights_queue),
    }


def stage_enrichment_wave(
    *,
    wave_number: int,
    full_registry_rows: List[Dict[str, Any]],
    v071_zip: Path,
    recovery_inventory_path: Path,
    audit_path: Path,
    repo_root: Path,
    out_dir: Path,
    seed: int = 20261205,
    total_targets: int = 100,
) -> Dict[str, Any]:
    """Deterministically stage an independent, blinded enrichment wave (e.g., Wave 002)."""
    assert total_targets % 4 == 0, "total_targets must split into 4 equal 25-target batches"
    batch_size = total_targets // 4
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with zipfile.ZipFile(v071_zip, "r") as zf:
        prim_name = next(n for n in zf.namelist() if n.endswith("consolidated_primary_candidates.jsonl"))
        v071_cands = {
            json.loads(ln)["candidate_id"]: json.loads(ln)
            for ln in zf.read(prim_name).decode("utf-8").splitlines()
            if ln.strip()
        }
        sc_name = next((n for n in zf.namelist() if n.endswith("scholarly_annotation_comparison.jsonl")), None)
        scholarly_comp = (
            {
                json.loads(ln)["candidate_id"]: json.loads(ln)
                for ln in zf.read(sc_name).decode("utf-8").splitlines()
                if ln.strip()
            }
            if sc_name
            else {}
        )

    rec_by_cid = {r["candidate_id"]: r for r in load_jsonl(recovery_inventory_path)}
    audit_by_cid = {r["candidate_id"]: r for r in load_jsonl(audit_path)}

    # Eligible pool: strictly ORDINARY_ENRICHMENT_STREAM and NOT_STARTED
    eligible_pool = [
        r for r in full_registry_rows
        if r["protection_status"] == "ORDINARY_ENRICHMENT_STREAM" and r["enrichment_state"] == "NOT_STARTED"
    ]

    # Classify strata on remaining ordinary targets
    def _target_profile(r: Dict[str, Any]) -> Dict[str, Any]:
        c = v071_cands[r["candidate_id"]]
        loci = c.get("interpretations", [{}])[0].get("loci", []) if c.get("interpretations") else []
        fams = {a["frame"]["frame_type"] for loc in loci for a in loc.get("analyses", [])[:1]}
        elided_cnt = json.dumps(loci, ensure_ascii=False).count("ELIDED_CONCEPT")
        ctx_dep = any(loc.get("context_sufficiency") == "CONTEXT_DEPENDENT" for loc in loci)
        is_quar = r["experimental_partition"] == "quarantined" or c.get("review_status") == "UNRESOLVED"
        is_lit = bool(c.get("confirmed_literal_negative"))
        reg = c["source"]["text_register"]
        is_msa = reg.startswith("MSA_")
        return {
            "cid": r["candidate_id"],
            "fams": fams,
            "multi_locus": len(loci) > 1,
            "implicit_rich": elided_cnt >= 2,
            "ctx_dep": ctx_dep,
            "absent_interp": r["task_f_completeness"] == "ABSENT",
            "quarantined": is_quar,
            "literal_negative": is_lit,
            "is_msa": is_msa,
            "register": reg,
            "original_annotator": r["original_annotator"],
        }

    profiles = [_target_profile(r) for r in eligible_pool]
    rng = random.Random(seed)
    rng.shuffle(profiles)

    selected: List[Dict[str, Any]] = []
    seen_cids: Set[str] = set()

    def _pick(pred, quota: int) -> None:
        nonlocal selected, seen_cids
        picked = 0
        for p in profiles:
            if p["cid"] in seen_cids:
                continue
            if pred(p):
                selected.append(p)
                seen_cids.add(p["cid"])
                picked += 1
                if picked >= quota:
                    break

    # Stratified quotas summing to 100 (balancing rare families, complexity, deficiencies, MSA/Classical, and controls)
    _pick(lambda p: "MAJAZ_AQLI" in p["fams"], 10)
    _pick(lambda p: "MAJAZ_MURSAL" in p["fams"], 10)
    _pick(lambda p: "KINAYA" in p["fams"], 12)
    _pick(lambda p: p["ctx_dep"], 10)
    _pick(lambda p: p["quarantined"], 10)
    _pick(lambda p: p["absent_interp"], 8)
    _pick(lambda p: p["multi_locus"], 10)
    _pick(lambda p: p["implicit_rich"] and not p["literal_negative"], 8)
    _pick(lambda p: p["is_msa"] and not p["literal_negative"], 8)
    _pick(lambda p: p["literal_negative"] and p["is_msa"], 7)
    _pick(lambda p: p["literal_negative"] and not p["is_msa"], 7)
    # Top up to exact total_targets if any stratum fell short
    _pick(lambda p: True, total_targets - len(selected))
    selected = selected[:total_targets]
    assert len(selected) == total_targets

    # Enforce annotator independence: Wave007_Sol -> Neon (Group A); Wave007_Neon -> Sol (Group B)
    group_a_neon: List[Dict[str, Any]] = []
    group_b_sol: List[Dict[str, Any]] = []
    neutral: List[Dict[str, Any]] = []

    for p in selected:
        oa = p["original_annotator"]
        if oa == "Wave007_Sol":
            group_a_neon.append(p)
        elif oa == "Wave007_Neon":
            group_b_sol.append(p)
        else:
            neutral.append(p)

    rng.shuffle(neutral)
    half = total_targets // 2
    for p in neutral:
        if len(group_a_neon) < half:
            group_a_neon.append(p)
        else:
            group_b_sol.append(p)

    assert len(group_a_neon) == half and len(group_b_sol) == half, (
        f"Unbalanced groups: Neon={len(group_a_neon)}, Sol={len(group_b_sol)}"
    )

    wave_prefix = f"enr_w{wave_number:03d}"
    pkgs = {
        "group_a_pkg_01": group_a_neon[:batch_size],
        "group_a_pkg_02": group_a_neon[batch_size:],
        "group_b_pkg_03": group_b_sol[:batch_size],
        "group_b_pkg_04": group_b_sol[batch_size:],
    }

    stage_tmp = out_dir / f"_wave{wave_number:03d}_tmp"
    if stage_tmp.exists():
        shutil.rmtree(stage_tmp)
    stage_tmp.mkdir(parents=True, exist_ok=True)

    manifest_rows: List[Dict[str, Any]] = []
    blind_files: Dict[str, Path] = {}
    comp_files: Dict[str, Path] = {}
    redacted_count = 0
    counter = 1

    for pkg_key, rows in pkgs.items():
        grp = "Group_A_Neon" if "group_a" in pkg_key else "Group_B_Sol"
        b_name = f"wave{wave_number:03d}_{pkg_key.replace('pkg_', 'blind_pkg_')}.jsonl"
        c_name = f"wave{wave_number:03d}_{pkg_key.replace('pkg_', 'comparison_pkg_')}.jsonl"
        b_rows: List[Dict[str, Any]] = []
        c_rows: List[Dict[str, Any]] = []

        for p in rows:
            cid = p["cid"]
            cand = v071_cands[cid]
            pid = compute_safe_pid(cand)
            tid = f"{wave_prefix}_{counter:03d}"
            counter += 1

            src_clean, was_redacted = _scrub_source_for_stage1_blind(cand["source"])
            if was_redacted:
                redacted_count += 1

            b_rows.append({
                "enrichment_target_id": tid,
                "passage_id": pid,
                "target_unit_id": cand["target_unit_id"],
                "units": cand["units"],
                "source": src_clean,
                "text_register": src_clean["text_register"],
            })
            c_rows.append({
                "enrichment_target_id": tid,
                "candidate_id": cid,
                "passage_id": pid,
                "original_candidate": cand,
                "recovered_material": rec_by_cid[cid],
                "audit_findings": audit_by_cid.get(cid, {"flags": []})["flags"],
                "scholarly_comparison": scholarly_comp.get(cid),
            })

            oa = p["original_annotator"]
            indep_note = (
                f"Historical Wave007 annotator ({oa}) strictly separated from assigned group ({grp})."
                if oa in {"Wave007_Neon", "Wave007_Sol"}
                else f"Historical annotator={oa} (pre-Wave007 anonymous/multi-stage BAYAN provenance; assigned to {grp})."
            )
            manifest_rows.append({
                "enrichment_target_id": tid,
                "candidate_id": cid,
                "passage_id": pid,
                "assigned_group": grp,
                "package": pkg_key,
                "original_annotator": oa,
                "independence_note": indep_note,
                "stratum_profile": {
                    "families": sorted(p["fams"]),
                    "multi_locus": p["multi_locus"],
                    "implicit_rich": p["implicit_rich"],
                    "context_dependent": p["ctx_dep"],
                    "quarantined": p["quarantined"],
                    "absent_interp": p["absent_interp"],
                    "literal_negative": p["literal_negative"],
                    "register": p["register"],
                },
            })

        bp = stage_tmp / b_name
        cp = stage_tmp / c_name
        write_jsonl(bp, b_rows)
        write_jsonl(cp, c_rows)
        blind_files[pkg_key] = bp
        comp_files[pkg_key] = cp

    # Complete self-contained infrastructure & documentation inside Stage 1 Blind ZIPs
    infra_files = [
        ("pyproject.toml", repo_root / "pyproject.toml"),
        ("docs/annotation_compiler.md", repo_root / "docs/annotation_compiler.md"),
        ("docs/schema/annotation_v21.schema.json", repo_root / "docs/schema/annotation_v21.schema.json"),
        ("docs/schema/passage_v21.schema.json", repo_root / "docs/schema/passage_v21.schema.json"),
        ("docs/schema/frozen_urfiyya_lexicon_v01.schema.json", repo_root / "docs/schema/frozen_urfiyya_lexicon_v01.schema.json"),
        ("lexicons/frozen_urfiyya_lexicon.json", repo_root / "lexicons/frozen_urfiyya_lexicon.json"),
        ("scripts/compile_candidates.py", repo_root / "scripts/compile_candidates.py"),
        ("src/bayan_dataset/__init__.py", repo_root / "src/bayan_dataset/__init__.py"),
        ("src/bayan_dataset/schema.py", repo_root / "src/bayan_dataset/schema.py"),
        ("src/bayan_dataset/compiler.py", repo_root / "src/bayan_dataset/compiler.py"),
        ("src/bayan_dataset/projection.py", repo_root / "src/bayan_dataset/projection.py"),
        ("src/bayan_dataset/identity.py", repo_root / "src/bayan_dataset/identity.py"),
        ("src/bayan_dataset/store_validator.py", repo_root / "src/bayan_dataset/store_validator.py"),
        ("docs/task_f/interpretation_sidecar_schema.json", repo_root / "docs/task_f/interpretation_sidecar_schema.json"),
        ("docs/task_f/interpretation_sidecar_guidelines.md", repo_root / "docs/task_f/interpretation_sidecar_guidelines.md"),
        ("docs/task_f/enrichment_protocol.md", repo_root / "docs/task_f/enrichment_protocol.md"),
        ("docs/task_f/task_f_export_contract.json", repo_root / "docs/task_f/task_f_export_contract.json"),
        ("docs/task_f/task_f_export_specification.md", repo_root / "docs/task_f/task_f_export_specification.md"),
        ("docs/task_f/ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md", repo_root / "docs/task_f/ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md"),
        ("docs/task_f/COMPREHENSIVE_ANNOTATION_PROTOCOL.md", repo_root / "docs/task_f/COMPREHENSIVE_ANNOTATION_PROTOCOL.md"),
        ("docs/task_f/ADJUDICATION_AND_CONVERSION_APPENDIX.md", repo_root / "docs/task_f/ADJUDICATION_AND_CONVERSION_APPENDIX.md"),
        ("docs/task_f/INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md", repo_root / "docs/task_f/INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md"),
        ("docs/task_f/example_level_source_research_contract.json", repo_root / "docs/task_f/example_level_source_research_contract.json"),
        ("docs/task_f/future_production_quality_gates.json", repo_root / "docs/task_f/future_production_quality_gates.json"),
        ("docs/task_f/integrated_production_annotation_prompt.md", repo_root / "docs/task_f/integrated_production_annotation_prompt.md"),
    ]

    def _build_blind_zip(zip_name: str, pkg_keys: List[str]) -> Tuple[Path, str]:
        zp = out_dir / zip_name
        sha_map = {arc: sha256_file(p) for arc, p in infra_files}
        for pk in pkg_keys:
            sha_map[blind_files[pk].name] = sha256_file(blind_files[pk])
        sha_p = stage_tmp / f"{zip_name}.sha256.json"
        write_json(sha_p, sha_map)
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for arc, src_p in infra_files:
                zf.write(src_p, arcname=arc)
            for pk in pkg_keys:
                zf.write(blind_files[pk], arcname=blind_files[pk].name)
            zf.write(sha_p, arcname="infrastructure_and_package_sha256.json")
        return zp, sha256_file(zp)

    def _build_comp_zip(zip_name: str, pkg_keys: List[str]) -> Tuple[Path, str]:
        zp = out_dir / zip_name
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for pk in pkg_keys:
                zf.write(comp_files[pk], arcname=comp_files[pk].name)
            zf.write(
                repo_root / "docs/task_f/ADJUDICATION_AND_CONVERSION_APPENDIX.md",
                arcname="ADJUDICATION_AND_CONVERSION_APPENDIX.md",
            )
            zf.write(
                repo_root / "docs/task_f/ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md",
                arcname="ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md",
            )
        return zp, sha256_file(zp)

    ga_blind_zip, ga_blind_sha = _build_blind_zip(
        f"BAYAN_Wave{wave_number:03d}_Group_A_Stage1_Blind.zip",
        ["group_a_pkg_01", "group_a_pkg_02"],
    )
    gb_blind_zip, gb_blind_sha = _build_blind_zip(
        f"BAYAN_Wave{wave_number:03d}_Group_B_Stage1_Blind.zip",
        ["group_b_pkg_03", "group_b_pkg_04"],
    )
    ga_comp_zip, ga_comp_sha = _build_comp_zip(
        f"BAYAN_Wave{wave_number:03d}_Group_A_Stage2_Comparison.zip",
        ["group_a_pkg_01", "group_a_pkg_02"],
    )
    gb_comp_zip, gb_comp_sha = _build_comp_zip(
        f"BAYAN_Wave{wave_number:03d}_Group_B_Stage2_Comparison.zip",
        ["group_b_pkg_03", "group_b_pkg_04"],
    )

    manifest_path = out_dir / f"wave{wave_number:03d}_private_assignment_manifest.jsonl"
    write_jsonl(manifest_path, manifest_rows)

    staging_report = {
        "wave_number": wave_number,
        "generated_utc": now_utc,
        "total_targets_staged": len(manifest_rows),
        "group_a_neon_count": len(group_a_neon),
        "group_b_sol_count": len(group_b_sol),
        "protected_eval_targets_excluded": True,
        "wave001_targets_excluded": True,
        "stage1_provenance_redacted_count": redacted_count,
        "self_assignment_violations": sum(
            1 for r in manifest_rows
            if (r["original_annotator"] == "Wave007_Neon" and r["assigned_group"] == "Group_A_Neon")
            or (r["original_annotator"] == "Wave007_Sol" and r["assigned_group"] == "Group_B_Sol")
        ),
        "stratum_counts": {
            "family_counts": dict(Counter(f for r in manifest_rows for f in r["stratum_profile"]["families"])),
            "register_counts": dict(Counter(r["stratum_profile"]["register"] for r in manifest_rows)),
            "multi_locus": sum(1 for r in manifest_rows if r["stratum_profile"]["multi_locus"]),
            "implicit_rich": sum(1 for r in manifest_rows if r["stratum_profile"]["implicit_rich"]),
            "context_dependent": sum(1 for r in manifest_rows if r["stratum_profile"]["context_dependent"]),
            "quarantined": sum(1 for r in manifest_rows if r["stratum_profile"]["quarantined"]),
            "absent_interp": sum(1 for r in manifest_rows if r["stratum_profile"]["absent_interp"]),
            "literal_negative": sum(1 for r in manifest_rows if r["stratum_profile"]["literal_negative"]),
        },
        "packages": {
            ga_blind_zip.name: {"bytes": ga_blind_zip.stat().st_size, "sha256": ga_blind_sha},
            gb_blind_zip.name: {"bytes": gb_blind_zip.stat().st_size, "sha256": gb_blind_sha},
            ga_comp_zip.name: {"bytes": ga_comp_zip.stat().st_size, "sha256": ga_comp_sha},
            gb_comp_zip.name: {"bytes": gb_comp_zip.stat().st_size, "sha256": gb_comp_sha},
        },
    }
    write_json(out_dir / f"wave{wave_number:03d}_staging_validation_report.json", staging_report)
    shutil.rmtree(stage_tmp)

    return {
        "staging_report": staging_report,
        "manifest_rows": manifest_rows,
    }
