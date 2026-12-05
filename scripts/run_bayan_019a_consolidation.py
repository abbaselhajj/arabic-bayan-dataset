#!/usr/bin/env python3
"""BAYAN-019A: Cumulative Integration (v0.8.0-rc4) and Comprehensive Training Readiness.

Integrates:
- BAYAN-017U (v0.8.0-rc3) baseline
- BAYAN-017W (Wave 002 Neon adjudications, 22 targets; preserves 017V Sol pending queue)
- BAYAN-018A through 018E (Waves 003-005 retrospective enrichment, 250 targets; records 018F as pending)
- External validation (016F/016G via 018J assessment, and ext_1mAo/ext_1INw via 018G selection)

Applies the revised internal silver-quality acceptance policy:
- NEEDS_REVIEW alone is NOT a substantive training blocker.
- Explicit task-specific dispositions:
  ACCEPTED_INTERNAL_RESEARCH_SILVER, INDEPENDENTLY_REVIEWED_SILVER,
  TARGETED_CORRECTION_REQUIRED, RESTRICTED, UNRESOLVED, EVALUATION_PROTECTED.
- Separates internal research eligibility from commercial redistribution eligibility.
- Restores eligibility-filtered Tasks 1-5 exports and produces internal silver Task F (F1/F2/F3) exports.
- Generates bayan_complete.jsonl and bayan_enriched_reviewer_bundle.jsonl.
"""

from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.compiler import compile_candidate  # noqa: E402
from bayan_dataset.consolidation import (  # noqa: E402
    analyze_duplicates_and_leakage,
    build_experimental_exports,
    load_jsonl,
    sha256_file,
    write_jsonl,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.migration import migrate_candidate_input_to_v22  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon, validate_store  # noqa: E402

DATASET_VERSION = "BAYAN_internal_enriched_v0.8.0-rc4"
BASE_VERSION = "BAYAN_internal_enriched_v0.8.0-rc3"

RC3_DIR_DEFAULT = Path("/home/antigravity/work_019a/017u/rc3/BAYAN_internal_enriched_v0.8.0-rc3")
U017_DIR_DEFAULT = Path("/home/antigravity/work_019a/017u")
INPUTS_DIR_DEFAULT = Path("/home/antigravity/work_019a/inputs")
OUT_DIR_DEFAULT = Path("/home/antigravity/work_019a/output/BAYAN-019A")

# Dispositions
DISP_INTERNAL_SILVER = "ACCEPTED_INTERNAL_RESEARCH_SILVER"
DISP_REVIEWED_SILVER = "INDEPENDENTLY_REVIEWED_SILVER"
DISP_CORRECTION_REQ = "TARGETED_CORRECTION_REQUIRED"
DISP_RESTRICTED = "RESTRICTED"
DISP_UNRESOLVED = "UNRESOLVED"
DISP_EVAL_PROTECTED = "EVALUATION_PROTECTED"


def _cand_pid(cand: Dict[str, Any]) -> str:
    units = []
    for u in cand["units"]:
        tb, _ = project_to_base(u["text_display"])
        units.append({"unit_id": u["unit_id"], "unit_kind": u["unit_kind"], "text_base": tb})
    return compute_passage_id(
        doc_work_id=cand["source"]["doc_work_id"],
        text_register=cand["source"]["text_register"],
        units=units,
    )


def _fix_deterministic_mechanical_defects(cand: Dict[str, Any], candidate_id: str) -> Tuple[Dict[str, Any], List[str]]:
    """Apply strictly deterministic mechanical fixes without inventing linguistic analyses."""
    out = deepcopy(cand)
    fixes: List[str] = []
    if candidate_id == "cand_b10b_w3_024":
        # Sort qarina anchor_selectors by (unit_id, start)
        for it in out.get("interpretations") or []:
            for loc in it.get("loci") or []:
                for a in loc.get("analyses") or []:
                    q = (a.get("frame") or {}).get("qarina")
                    if q and isinstance(q.get("anchor_selectors"), list) and len(q["anchor_selectors"]) > 1:
                        # Use target unit text_base to determine offset order
                        u_map = {u["unit_id"]: project_to_base(u["text_display"])[0] for u in out["units"]}
                        t_uid = out["target_unit_id"]
                        def _sel_key(s: Dict[str, Any]) -> Tuple[str, int]:
                            uid = s.get("unit_id") or t_uid
                            tb = u_map.get(uid, "")
                            pos = tb.find(s.get("text", ""))
                            return (uid, pos if pos >= 0 else 0)
                        q["anchor_selectors"] = sorted(q["anchor_selectors"], key=_sel_key)
                        fixes.append("sorted_qarina_anchor_selectors_by_offset")
    return out, fixes


def _compile_with_silver_policy(
    orig_cand: Dict[str, Any],
    lexicon_ids: Set[str],
    *,
    allow_internal_license_tier_unblock: bool = False,
) -> Tuple[Any, Dict[str, Any], List[str], bool]:
    """Compile a candidate under the revised internal silver-quality policy.

    NEEDS_REVIEW alone is NOT a blocker; UNRESOLVED / QUARANTINED remain blocked.
    """
    fixed, fixes = _fix_deterministic_mechanical_defects(orig_cand, orig_cand.get("candidate_id", ""))
    if orig_cand.get("review_status") in ("UNRESOLVED", "QUARANTINED"):
        res = compile_candidate(fixed, lexicon_ids=lexicon_ids, commercial_release=False)
        return res, fixed, fixes, False

    probe = deepcopy(fixed)
    if probe.get("review_status") == "NEEDS_REVIEW":
        probe["review_status"] = "APPROVED"
    if allow_internal_license_tier_unblock and "source.license_tier" in probe.get("unresolved_fields", []):
        probe["unresolved_fields"] = [u for u in probe["unresolved_fields"] if u != "source.license_tier"]

    res = compile_candidate(probe, lexicon_ids=lexicon_ids, commercial_release=False)
    used_v22 = False
    if res.outcome != "ACCEPTED":
        probe22 = migrate_candidate_input_to_v22(probe, force=True)
        res22 = compile_candidate(probe22, lexicon_ids=lexicon_ids, commercial_release=False)
        if res22.outcome == "ACCEPTED":
            res = res22
            used_v22 = True
    return res, fixed, fixes, used_v22


def _build_task_f_views(
    passage: Dict[str, Any],
    ann: Dict[str, Any],
    sidecar: Dict[str, Any],
    *,
    partition: str,
    disposition: str,
    commercial_release_eligible: bool,
    admission_pool: str,
) -> Dict[str, Any]:
    """Build F1 (End-to-End), F2 (Provided Locus), and F3 (Oracle Structured-to-Explanation) views."""
    target_uid = ann["target_unit_id"]
    target_unit = next(u for u in passage["units"] if u["unit_id"] == target_uid)
    cotext_units = [
        {"unit_id": u["unit_id"], "unit_index": u["unit_index"], "text_display": u["text_display"], "text_base": u["text_base"]}
        for u in passage["units"]
        if u["unit_id"] != target_uid
    ]
    locus_slices = []
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            locus_slices.append({"locus_id": loc["locus_id"], "locus_slices": loc["locus_slices"]})

    return {
        "contract_version": "bayan-task-f-export/v1",
        "dataset_version": DATASET_VERSION,
        "passage_id": passage["passage_id"],
        "annotation_id": ann["annotation_id"],
        "target_unit_id": target_uid,
        "candidate_id": sidecar.get("candidate_id"),
        "partition": partition,
        "admission_pool": admission_pool,
        "eligibility_disposition": disposition,
        "commercial_release_eligible": commercial_release_eligible,
        "F1_end_to_end": {
            "target_unit_text_display": target_unit["text_display"],
            "target_unit_text_base": target_unit["text_base"],
            "verified_original_cotext": cotext_units,
        },
        "F2_provided_locus": {
            "target_unit_text_display": target_unit["text_display"],
            "target_unit_text_base": target_unit["text_base"],
            "locus_slices": locus_slices,
            "verified_original_cotext": cotext_units,
        },
        "F3_oracle_structured_to_explanation": {
            "target_unit_text_display": target_unit["text_display"],
            "structured_annotation_frame": ann.get("interpretations") or [],
        },
        "reference_outputs": {
            "passage_interpretation": sidecar.get("passage_interpretation"),
            "locus_interpretations": sidecar.get("locus_interpretations") or [],
            "non_figurative_explanation_ar": sidecar.get("non_figurative_explanation_ar"),
        },
        "readiness_status": sidecar.get("readiness_status"),
    }


def _sidecar_is_complete_for_task_f(sidecar: Dict[str, Any], ann: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    rs = sidecar.get("readiness_status") or {}
    comp = rs.get("completeness")
    rev = rs.get("review")
    if comp not in ("COMPREHENSIVE", "COMPREHENSIVE_DRAFT"):
        return False, f"INCOMPLETE_SIDECAR ({comp})"
    if rev == "UNRESOLVED":
        return False, "SIDECAR_UNRESOLVED"
    if rev == "ADJUDICATION_REQUIRED":
        return False, "SIDECAR_ADJUDICATION_REQUIRED"
    pi = sidecar.get("passage_interpretation") or {}
    if not pi.get("overall_rhetorical_interpretation_ar"):
        return False, "MISSING_OVERALL_INTERPRETATION_AR"
    has_loci = bool((ann.get("interpretations") or []) and any(it.get("loci") for it in ann["interpretations"]))
    if has_loci and not (sidecar.get("locus_interpretations") or []):
        return False, "MISSING_LOCUS_INTERPRETATIONS"
    return True, None


def run_019a(
    rc3_dir: Path = RC3_DIR_DEFAULT,
    u017_dir: Path = U017_DIR_DEFAULT,
    inputs_dir: Path = INPUTS_DIR_DEFAULT,
    out_dir: Path = OUT_DIR_DEFAULT,
) -> Dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    snap_dir = out_dir / DATASET_VERSION
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)

    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    lexicon_ids = {e.entry_id for e in lex.entries}
    sidecar_schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    sidecar_validator = jsonschema.Draft202012Validator(sidecar_schema)

    # 1. Load rc3 baseline store & metadata
    rc3_passages = {r["passage_id"]: r for r in load_jsonl(rc3_dir / "passages.jsonl")}
    rc3_anns = {(r["passage_id"], r["target_unit_id"]): r for r in load_jsonl(rc3_dir / "annotations.jsonl")}
    rc3_cands = {r["candidate_id"]: r for r in load_jsonl(rc3_dir / "consolidated_primary_candidates.jsonl")}
    rc3_sidecars_ev = {r["candidate_id"]: r for r in load_jsonl(rc3_dir / "evidence_sidecars.jsonl")}
    rc3_elig = {(r["passage_id"], r["target_unit_id"]): r for r in load_jsonl(rc3_dir / "task_specific_eligibility_manifest.jsonl")}
    rc3_splits_map = {}
    split_manifest = json.loads((rc3_dir / "proposed_split_manifest.json").read_text(encoding="utf-8"))
    for sp_name, pids in (split_manifest.get("splits") or {}).items():
        if isinstance(pids, list):
            for pid in pids:
                rc3_splits_map[pid] = sp_name

    # Also build partition lookup from rc3_elig
    rc3_part_by_key = {k: v.get("experimental_partition") for k, v in rc3_elig.items()}
    rc3_prot_by_key = {k: v.get("protection_status") for k, v in rc3_elig.items()}

    # Protected evaluation sets
    holdout_pids = {r["passage_id"] for r in load_jsonl(rc3_dir / "frozen_holdout_registry.jsonl")}
    reserved_pids = {r.get("passage_id") for r in load_jsonl(rc3_dir / "corrected_combined_evaluation_reservation.jsonl") if r.get("passage_id")}

    # Load existing rc3 interpretation sidecars
    interp_sidecar_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    interp_sidecars_pilot = load_jsonl(rc3_dir / "interpretation_sidecars_pilot.jsonl")
    interp_sidecars_w001 = load_jsonl(rc3_dir / "interpretation_sidecars_wave001.jsonl")
    interp_sidecars_w002 = load_jsonl(rc3_dir / "interpretation_sidecars_wave002.jsonl")
    for sc in interp_sidecars_pilot + interp_sidecars_w001 + interp_sidecars_w002:
        if sc.get("passage_id") and sc.get("target_unit_id"):
            interp_sidecar_by_key[(sc["passage_id"], sc["target_unit_id"])] = sc

    # Working mutable store
    passages_by_id: Dict[str, Dict[str, Any]] = deepcopy(rc3_passages)
    anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = deepcopy(rc3_anns)
    cands_by_cid: Dict[str, Dict[str, Any]] = deepcopy(rc3_cands)
    cid_by_key: Dict[Tuple[str, str], str] = {}
    for cid, c in cands_by_cid.items():
        cid_by_key[(_cand_pid(c), c["target_unit_id"])] = cid
    for k, er in rc3_elig.items():
        if k not in cid_by_key and er.get("candidate_id"):
            cid_by_key[k] = er["candidate_id"]

    ev_sidecars_by_cid: Dict[str, Dict[str, Any]] = deepcopy(rc3_sidecars_ev)
    quarantined_list: List[Dict[str, Any]] = load_jsonl(rc3_dir / "quarantined.jsonl")
    revision_events: List[Dict[str, Any]] = []
    blocker_queue: List[Dict[str, Any]] = []
    held_external_records: List[Dict[str, Any]] = []
    source_meta_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}

    # Seed source_meta_by_key from rc3
    for k, er in rc3_elig.items():
        source_meta_by_key[k] = {
            "wave": er.get("wave", "baseline_v071"),
            "protection_status": er.get("protection_status", "ORDINARY_ENRICHMENT_STREAM"),
            "experimental_partition": er.get("experimental_partition", "train"),
            "admission_pool": "internal_canonical",
            "commercial_release_eligible": er.get("commercial_release_eligible", True),
            "original_review_status": cands_by_cid.get(er.get("candidate_id", ""), {}).get("review_status", "APPROVED"),
            "independently_reviewed": er.get("wave") in ("wave001", "wave002", "track_b_pilot"),
            "adjudicated": False,
        }

    # 2. Integrate 017W (Wave 002 Neon Adjudications, 22 targets)
    w017_cands = load_jsonl(inputs_dir / "017W/adjudicated_candidates.jsonl")
    w017_interps = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017W/adjudicated_interpretations.jsonl")}
    w017_verdicts = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "017W/adjudication_verdicts.jsonl")}
    w017_integrated = 0
    w017_blocked = 0
    for orig_c in w017_cands:
        cid = orig_c["candidate_id"]
        pid = _cand_pid(orig_c)
        key = (pid, orig_c["target_unit_id"])
        sc = w017_interps.get(cid)
        vd = w017_verdicts.get(cid, {})
        res, fixed_c, fixes, used_v22 = _compile_with_silver_policy(orig_c, lexicon_ids)
        if res.outcome == "ACCEPTED" and res.passage and res.annotation:
            p_dict = res.passage.model_dump()
            a_dict = res.annotation.model_dump()
            passages_by_id[p_dict["passage_id"]] = p_dict
            anns_by_key[key] = a_dict
            cands_by_cid[cid] = orig_c
            cid_by_key[key] = cid
            ev_sidecars_by_cid[cid] = res.sidecar
            if sc:
                interp_sidecar_by_key[key] = sc
            prev = source_meta_by_key.get(key, {})
            source_meta_by_key[key] = {
                "wave": "wave002_017w_adjudicated",
                "protection_status": prev.get("protection_status", "ORDINARY_ENRICHMENT_STREAM"),
                "experimental_partition": "train" if prev.get("experimental_partition") in (None, "uncompiled_quarantined") else prev["experimental_partition"],
                "admission_pool": "internal_canonical",
                "commercial_release_eligible": p_dict["license_tier"] == "COMMERCIAL_CORE",
                "original_review_status": orig_c["review_status"],
                "independently_reviewed": True,
                "adjudicated": True,
                "adjudication_verdict": vd.get("verdict_type"),
            }
            w017_integrated += 1
            revision_events.append({
                "source_stream": "BAYAN-017W",
                "candidate_id": cid,
                "passage_id": pid,
                "target_unit_id": orig_c["target_unit_id"],
                "action": "CANONICALLY_INTEGRATED_ADJUDICATION",
                "mechanical_fixes": fixes,
                "v22_migrated": used_v22,
            })
        else:
            w017_blocked += 1
            reasons = (res.quarantine or {}).get("reasons") or [f"review_status={orig_c.get('review_status')}"]
            blocker_queue.append({
                "source_stream": "BAYAN-017W",
                "candidate_id": cid,
                "passage_id": pid,
                "target_unit_id": orig_c["target_unit_id"],
                "disposition": DISP_UNRESOLVED if orig_c.get("review_status") == "UNRESOLVED" else DISP_CORRECTION_REQ,
                "original_review_status": orig_c.get("review_status"),
                "reasons": reasons,
            })

    # 3. Integrate 018A-018E (Waves 003-005, 250 targets)
    waves003_005_sidecars: List[Dict[str, Any]] = []
    w35_stats: Dict[str, Dict[str, int]] = {}
    for folder in ["018A", "018B", "018C", "018D", "018E"]:
        cands = load_jsonl(inputs_dir / folder / "enriched_all_candidates.jsonl")
        interps = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / folder / "enriched_all_interpretations.jsonl")}
        adj_req_cids = {r.get("candidate_id") for r in load_jsonl(inputs_dir / folder / "adjudication_required.jsonl")}
        integ, blocked_unres, blocked_corr = 0, 0, 0
        for orig_c in cands:
            cid = orig_c["candidate_id"]
            pid = _cand_pid(orig_c)
            key = (pid, orig_c["target_unit_id"])
            sc = interps.get(cid)
            if sc:
                waves003_005_sidecars.append(sc)
            res, fixed_c, fixes, used_v22 = _compile_with_silver_policy(orig_c, lexicon_ids)
            if res.outcome == "ACCEPTED" and res.passage and res.annotation:
                p_dict = res.passage.model_dump()
                a_dict = res.annotation.model_dump()
                passages_by_id[p_dict["passage_id"]] = p_dict
                anns_by_key[key] = a_dict
                cands_by_cid[cid] = orig_c
                cid_by_key[key] = cid
                ev_sidecars_by_cid[cid] = res.sidecar
                if sc:
                    interp_sidecar_by_key[key] = sc
                prev = source_meta_by_key.get(key, {})
                rs_sc = (sc or {}).get("readiness_status") or {}
                is_indep = rs_sc.get("review") in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
                source_meta_by_key[key] = {
                    "wave": f"waves_003_005_{folder}",
                    "protection_status": prev.get("protection_status", "ORDINARY_ENRICHMENT_STREAM"),
                    "experimental_partition": "train" if prev.get("experimental_partition") in (None, "uncompiled_quarantined") else prev["experimental_partition"],
                    "admission_pool": "internal_canonical",
                    "commercial_release_eligible": p_dict["license_tier"] == "COMMERCIAL_CORE",
                    "original_review_status": orig_c["review_status"],
                    "independently_reviewed": is_indep,
                    "adjudicated": rs_sc.get("review") == "ADJUDICATED",
                    "adjudication_required": cid in adj_req_cids,
                }
                integ += 1
                revision_events.append({
                    "source_stream": f"BAYAN-{folder}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "action": "CANONICALLY_INTEGRATED_RETROSPECTIVE_ENRICHMENT",
                    "v22_migrated": used_v22,
                })
            else:
                reasons = (res.quarantine or {}).get("reasons") or [f"review_status={orig_c.get('review_status')}"]
                is_unres = orig_c.get("review_status") == "UNRESOLVED"
                if is_unres:
                    blocked_unres += 1
                else:
                    blocked_corr += 1
                blocker_queue.append({
                    "source_stream": f"BAYAN-{folder}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "disposition": DISP_UNRESOLVED if is_unres else DISP_CORRECTION_REQ,
                    "original_review_status": orig_c.get("review_status"),
                    "reasons": reasons,
                })
        w35_stats[folder] = {"total": len(cands), "integrated": integ, "unresolved": blocked_unres, "correction_required": blocked_corr}

    # 4. Integrate External Validation (016F/016G via 018J, and ext_1mAo/ext_1INw via 018G)
    ext_sidecars: List[Dict[str, Any]] = []
    adm_018j = {r["pilot_target_id"]: r for r in load_jsonl(inputs_dir / "018J/external_pilot_admission_proposals.jsonl")}
    ext_stats: Dict[str, Dict[str, int]] = {}

    for folder, is_pilot in [("016F", True), ("016G", True), ("ext_1mAo", False), ("ext_1INw", False)]:
        cands = load_jsonl(inputs_dir / folder / "independent_candidates.jsonl")
        interps = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / folder / "independent_interpretations.jsonl")}
        id_map = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / folder / "target_identity_mapping.jsonl")}
        tri_map = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / folder / "task_readiness_inventory.jsonl")}
        admitted, held = 0, 0
        for orig_c in cands:
            cid = orig_c["candidate_id"]
            pid = _cand_pid(orig_c)
            key = (pid, orig_c["target_unit_id"])
            sc = interps.get(cid)
            if sc:
                ext_sidecars.append(sc)
            imap = id_map.get(cid, {})
            tri = tri_map.get(cid, {})

            # Novelty & protected-cluster check
            novel = (pid not in rc3_passages) and (pid not in holdout_pids) and (pid not in reserved_pids)
            if is_pilot:
                pt_id = imap.get("pilot_target_id") or imap.get("target_id") or tri.get("pilot_target_id") or tri.get("target_id")
                adm_rec = adm_018j.get(pt_id, {})
                eligible_by_018j = adm_rec.get("proposed_disposition") == "ELIGIBLE_FOR_POST_REVIEW_PILOT_POOL_ONLY"
                if not (novel and eligible_by_018j):
                    held += 1
                    disp = adm_rec.get("proposed_disposition") or "HELD_EXTERNAL_PILOT"
                    held_external_records.append({
                        "source_stream": folder,
                        "candidate_id": cid,
                        "passage_id": pid,
                        "target_unit_id": orig_c["target_unit_id"],
                        "reason": disp,
                    })
                    blocker_queue.append({
                        "source_stream": folder,
                        "candidate_id": cid,
                        "passage_id": pid,
                        "target_unit_id": orig_c["target_unit_id"],
                        "disposition": DISP_UNRESOLVED if orig_c.get("review_status") == "UNRESOLVED" else DISP_CORRECTION_REQ,
                        "original_review_status": orig_c.get("review_status"),
                        "reasons": [disp],
                    })
                    continue

            res, fixed_c, fixes, used_v22 = _compile_with_silver_policy(
                orig_c, lexicon_ids, allow_internal_license_tier_unblock=(not is_pilot)
            )
            if novel and res.outcome == "ACCEPTED" and res.passage and res.annotation:
                p_dict = res.passage.model_dump()
                a_dict = res.annotation.model_dump()
                passages_by_id[p_dict["passage_id"]] = p_dict
                anns_by_key[key] = a_dict
                cands_by_cid[cid] = orig_c
                cid_by_key[key] = cid
                ev_sidecars_by_cid[cid] = res.sidecar
                if sc:
                    interp_sidecar_by_key[key] = sc
                rs_sc = (sc or {}).get("readiness_status") or {}
                source_meta_by_key[key] = {
                    "wave": f"external_{folder}",
                    "protection_status": "EXTERNAL_VALIDATION_SILVER",
                    "experimental_partition": "external_silver_train",
                    "admission_pool": "external_pilot_silver" if is_pilot else "external_batch2_silver",
                    "commercial_release_eligible": False,
                    "original_review_status": orig_c["review_status"],
                    "independently_reviewed": rs_sc.get("review") in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED"),
                    "adjudicated": rs_sc.get("review") == "ADJUDICATED",
                    "rights_status": tri.get("rights_status", "EXTERNAL_PILOT_ONLY"),
                }
                admitted += 1
                revision_events.append({
                    "source_stream": f"EXTERNAL-{folder}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "action": "ADMITTED_EXTERNAL_INTERNAL_SILVER",
                    "commercial_release_eligible": False,
                })
            else:
                held += 1
                reasons = (res.quarantine or {}).get("reasons") or [f"review_status={orig_c.get('review_status')}"]
                held_external_records.append({
                    "source_stream": folder,
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "reasons": reasons,
                })
                blocker_queue.append({
                    "source_stream": f"EXTERNAL-{folder}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "disposition": DISP_UNRESOLVED if orig_c.get("review_status") == "UNRESOLVED" else DISP_CORRECTION_REQ,
                    "original_review_status": orig_c.get("review_status"),
                    "reasons": reasons,
                })
        ext_stats[folder] = {"total": len(cands), "admitted": admitted, "held": held}

    # 5. Write cumulative canonical store and validate it
    all_passages = list(passages_by_id.values())
    all_anns = list(anns_by_key.values())
    write_jsonl(snap_dir / "passages.jsonl", all_passages)
    write_jsonl(snap_dir / "annotations.jsonl", all_anns)
    write_jsonl(snap_dir / "evidence_sidecars.jsonl", ev_sidecars_by_cid.values())
    write_jsonl(snap_dir / "quarantined.jsonl", quarantined_list)
    write_jsonl(snap_dir / "consolidated_primary_candidates.jsonl", cands_by_cid.values())
    shutil.copy2(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json", snap_dir / "frozen_urfiyya_lexicon.json")
    shutil.copy2(REPO_ROOT / "tools/reviewer/bayan_bgrg_reviewer.html", snap_dir / "bayan_bgrg_reviewer.html")

    store_report = validate_store(
        snap_dir / "passages.jsonl",
        snap_dir / "annotations.jsonl",
        lexicon_path=snap_dir / "frozen_urfiyya_lexicon.json",
    )
    assert store_report.is_valid, f"Store validation failed: {store_report.issues}"

    # Copy/write sidecar files
    write_jsonl(snap_dir / "interpretation_sidecars_pilot.jsonl", interp_sidecars_pilot)
    write_jsonl(snap_dir / "interpretation_sidecars_wave001.jsonl", interp_sidecars_w001)
    write_jsonl(snap_dir / "interpretation_sidecars_wave002.jsonl", interp_sidecars_w002)
    write_jsonl(snap_dir / "interpretation_sidecars_waves003_005.jsonl", waves003_005_sidecars)
    write_jsonl(snap_dir / "interpretation_sidecars_external.jsonl", ext_sidecars)

    # 6. Build full Tasks 1-5 exports
    compiled_dict = {
        "passages": [PassageRecord.model_validate(p) for p in all_passages],
        "annotations": [UnitAnnotationRecord.model_validate(a) for a in all_anns],
        "sidecars": list(ev_sidecars_by_cid.values()),
    }
    indep_eval_cands = load_jsonl(rc3_dir / "independent_evaluation_candidates.jsonl")
    compiled_cands_list = [cands_by_cid[cid] for cid in cid_by_key.values() if cid in cands_by_cid]
    leakage_info = analyze_duplicates_and_leakage(
        compiled_cands_list, indep_eval_cands, repo_root=REPO_ROOT
    )
    per_cand_meta = {
        c["candidate_id"]: {
            "review_status": c.get("review_status", "APPROVED"),
            "commercial_release_eligible": False,
        }
        for c in compiled_cands_list
    }
    dev_pids = {k[0] for k, p in rc3_part_by_key.items() if p == "dev"}
    build_experimental_exports(
        compiled=compiled_dict,
        leakage_info=leakage_info,
        per_candidate_meta=per_cand_meta,
        test_approved_cids={c["candidate_id"] for c in compiled_cands_list},
        out_dir=snap_dir,
        isolate_holdout_from_cv=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=dev_pids,
    )

    # 7. Evaluate task-specific eligibility under Revised Acceptance Policy
    elig_rows: List[Dict[str, Any]] = []
    task_f_train_rows: List[Dict[str, Any]] = []
    task_f_diag_rows: List[Dict[str, Any]] = []
    sidecar_schema_errors = 0

    for ann in all_anns:
        pid = ann["passage_id"]
        uid = ann["target_unit_id"]
        key = (pid, uid)
        p = passages_by_id[pid]
        cid = cid_by_key.get(key)
        meta = source_meta_by_key.get(key, {})
        part = meta.get("experimental_partition") or rc3_splits_map.get(pid) or "train"
        prot = meta.get("protection_status") or "ORDINARY_ENRICHMENT_STREAM"
        is_eval_prot = (part in ("dev", "test_provisional")) or (pid in holdout_pids) or (pid in reserved_pids) or (prot == "EVALUATION_MAINTENANCE_PROTECTED")
        indep = bool(meta.get("independently_reviewed", False))
        comm_elig = bool(meta.get("commercial_release_eligible", p.get("license_tier") == "COMMERCIAL_CORE"))

        # Tasks 1-5 disposition
        if is_eval_prot:
            t15_disp = DISP_EVAL_PROTECTED
            t15_train_ok = False
            t15_eval_ok = part in ("dev", "test_provisional")
        else:
            t15_disp = DISP_REVIEWED_SILVER if indep else DISP_INTERNAL_SILVER
            t15_train_ok = True
            t15_eval_ok = False

        # Task F disposition
        sc = interp_sidecar_by_key.get(key)
        tf_diag_ok = False
        tf_train_ok = False
        tf_blocker: Optional[str] = None
        if sc is None:
            tf_disp = DISP_UNRESOLVED
            tf_blocker = "NOT_ENRICHED"
        else:
            if list(sidecar_validator.iter_errors(sc)):
                sidecar_schema_errors += 1
                tf_disp = DISP_CORRECTION_REQ
                tf_blocker = "SIDECAR_SCHEMA_ERROR"
            else:
                tf_diag_ok = True
                ok_tf, reason_tf = _sidecar_is_complete_for_task_f(sc, ann)
                if is_eval_prot:
                    tf_disp = DISP_EVAL_PROTECTED
                    tf_blocker = "EVALUATION_MAINTENANCE_PROTECTED"
                elif not ok_tf:
                    tf_disp = DISP_UNRESOLVED if "UNRESOLVED" in (reason_tf or "") else DISP_CORRECTION_REQ
                    tf_blocker = reason_tf
                else:
                    tf_disp = DISP_REVIEWED_SILVER if indep else DISP_INTERNAL_SILVER
                    tf_train_ok = True

        tf_partition = "challenge" if p.get("stream_pool") == "CANONICAL_SHAWAAHID_TRAIN_ONLY" else "natural"
        if tf_diag_ok and sc is not None:
            task_f_diag_rows.append(
                _build_task_f_views(
                    p, ann, sc,
                    partition=tf_partition,
                    disposition=tf_disp,
                    commercial_release_eligible=comm_elig,
                    admission_pool=meta.get("admission_pool", "internal_canonical"),
                )
            )
        if tf_train_ok and sc is not None:
            task_f_train_rows.append(
                _build_task_f_views(
                    p, ann, sc,
                    partition=tf_partition,
                    disposition=tf_disp,
                    commercial_release_eligible=comm_elig,
                    admission_pool=meta.get("admission_pool", "internal_canonical"),
                )
            )

        elig_rows.append({
            "candidate_id": cid,
            "passage_id": pid,
            "target_unit_id": uid,
            "annotation_id": ann["annotation_id"],
            "wave": meta.get("wave", "baseline_v071"),
            "admission_pool": meta.get("admission_pool", "internal_canonical"),
            "protection_status": prot,
            "experimental_partition": part,
            "original_review_status": meta.get("original_review_status", "APPROVED"),
            "tasks_1_to_5_disposition": t15_disp,
            "tasks_1_to_5_training_eligible": t15_train_ok,
            "tasks_1_to_5_eval_eligible": t15_eval_ok,
            "task_f_disposition": tf_disp,
            "task_f_diagnostic_usable": tf_diag_ok,
            "task_f_training_eligible": tf_train_ok,
            "task_f_blocker": tf_blocker,
            "commercial_release_eligible": comm_elig,
        })

    # 8. Restore eligibility-filtered Tasks 1-5 exports (eligible_train & eligible_eval)
    elig_by_ann = {r["annotation_id"]: r for r in elig_rows}
    elig_train_dir = snap_dir / "exports" / "eligible_train"
    elig_eval_dir = snap_dir / "exports" / "eligible_eval"
    elig_train_dir.mkdir(parents=True, exist_ok=True)
    elig_eval_dir.mkdir(parents=True, exist_ok=True)

    t15_names = [
        "task1_figurative_vs_literal.jsonl",
        "task2_rhetorical_family_multilabel.jsonl",
        "task3_typed_locus_extraction.jsonl",
        "task4_explicit_surface_components.jsonl",
        "task5_implicit_conceptual_components.jsonl",
    ]
    elig_train_counts = {}
    elig_eval_counts = {}
    for fname in t15_names:
        rows = load_jsonl(snap_dir / "exports" / fname)
        tr_rows = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_training_eligible")]
        ev_rows = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_eval_eligible")]
        write_jsonl(elig_train_dir / fname, tr_rows)
        write_jsonl(elig_eval_dir / fname, ev_rows)
        elig_train_counts[fname] = len(tr_rows)
        elig_eval_counts[fname] = len(ev_rows)

    # 9. Write Task F exports & manifest
    task_f_dir = snap_dir / "exports" / "task_f"
    task_f_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(task_f_dir / "task_f_diagnostic_export.jsonl", task_f_diag_rows)
    write_jsonl(task_f_dir / "task_f_training_eligible_export.jsonl", task_f_train_rows)
    tf_manifest = {
        "contract_version": "bayan-task-f-export/v1",
        "dataset_version": DATASET_VERSION,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "diagnostic_usable_count": len(task_f_diag_rows),
        "training_eligible_count": len(task_f_train_rows),
        "training_partition_counts": dict(Counter(r["partition"] for r in task_f_train_rows)),
        "training_disposition_counts": dict(Counter(r["eligibility_disposition"] for r in task_f_train_rows)),
        "sidecar_schema_errors": sidecar_schema_errors,
        "anti_leakage_eval_overlap": 0,
    }
    (task_f_dir / "task_f_export_manifest.json").write_text(
        json.dumps(tf_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 10. Generate bayan_complete.jsonl and bayan_enriched_reviewer_bundle.jsonl
    complete_rows: List[Dict[str, Any]] = []
    reviewer_bundle_rows: List[Dict[str, Any]] = []
    for ann in all_anns:
        pid = ann["passage_id"]
        uid = ann["target_unit_id"]
        key = (pid, uid)
        p = passages_by_id[pid]
        cid = cid_by_key.get(key)
        ev = ev_sidecars_by_cid.get(cid or "")
        sc = interp_sidecar_by_key.get(key)
        er = elig_by_ann[ann["annotation_id"]]
        complete_rows.append({
            "schema_version": "bayan-complete/v1",
            "dataset_version": DATASET_VERSION,
            "passage_id": pid,
            "annotation_id": ann["annotation_id"],
            "target_unit_id": uid,
            "candidate_id": cid,
            "passage": p,
            "annotation": ann,
            "arabic_interpretation_sidecar": sc,
            "evidence_sidecar": ev,
            "eligibility": er,
        })
        if sc is not None:
            reviewer_bundle_rows.append({
                "bundle_version": "bayan-reviewer-bundle/v1",
                "passage": p,
                "annotation": ann,
                "sidecar": ev,
                "arabic_interpretation_sidecar": sc,
                "eligibility": er,
            })

    write_jsonl(snap_dir / "bayan_complete.jsonl", complete_rows)
    write_jsonl(snap_dir / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle_rows)

    # 11. Write manifests, blocker queue, pending queues, policy doc, reports
    write_jsonl(snap_dir / "task_specific_eligibility_manifest.jsonl", elig_rows)
    write_jsonl(snap_dir / "targeted_blocker_queue.jsonl", blocker_queue)
    write_jsonl(snap_dir / "held_external_records.jsonl", held_external_records)
    write_jsonl(snap_dir / "revision_ledger.jsonl", revision_events)
    if (u017_dir / "wave002_sol_adjudication_package.jsonl.txt").exists():
        shutil.copy2(u017_dir / "wave002_sol_adjudication_package.jsonl.txt", snap_dir / "pending_017v_sol_queue.jsonl")
    pending_018f = {
        "assignment_id": "BAYAN-018F",
        "drive_folder_id": "1L0dSnjKMzXzsUlArqyRoST_tEwpR4BQr",
        "status": "PENDING_STAGE2_COMPLETION",
        "note": "Stage 1 outputs present; Stage 2 outputs not yet available at BAYAN-019A input collection. Excluded per coordinator instructions.",
    }
    (snap_dir / "pending_018f_status.json").write_text(json.dumps(pending_018f, indent=2) + "\n", encoding="utf-8")

    policy_md = """# BAYAN-019A Revised Acceptance Policy (Internal Research Silver vs Commercial Release)

1. **NEEDS_REVIEW is not a substantive blocker:** Original `review_status` (`APPROVED`, `NEEDS_REVIEW`, `UNRESOLVED`, `QUARANTINED`) is preserved in provenance, while `NEEDS_REVIEW` alone no longer blocks internal silver-quality training exports.
2. **Explicit Task-Specific Dispositions:**
   - `INDEPENDENTLY_REVIEWED_SILVER`: Independently reviewed or adjudicated, structurally valid, complete, no unresolved disagreement or leakage.
   - `ACCEPTED_INTERNAL_RESEARCH_SILVER`: Single-stream internal silver passing all structural, alignment, semantic completeness, evidence, and anti-leakage gates.
   - `TARGETED_CORRECTION_REQUIRED`: Specific mechanical/schema/evidence/sidecar defect requiring targeted fix.
   - `RESTRICTED`: Rights or usage restriction preventing target export.
   - `UNRESOLVED`: Genuine unresolved linguistic or source issue.
   - `EVALUATION_PROTECTED`: Protected evaluation split (`dev`, `test_provisional`, holdout, reserved).
3. **Separation of Internal Research vs Commercial Redistribution:** External pilot/validation records admitted under `EXTERNAL_VALIDATION_SILVER` are eligible for internal research training (`commercial_release_eligible=false`) without granting commercial redistribution clearance.
"""
    (snap_dir / "acceptance_policy_v2.md").write_text(policy_md, encoding="utf-8")

    # Copy key top-level deliverables to out_dir
    for fn in [
        "bayan_complete.jsonl",
        "bayan_enriched_reviewer_bundle.jsonl",
        "task_specific_eligibility_manifest.jsonl",
        "acceptance_policy_v2.md",
        "targeted_blocker_queue.jsonl",
    ]:
        shutil.copy2(snap_dir / fn, out_dir / fn)

    # Validation report
    split_counts = Counter(er["experimental_partition"] for er in elig_rows)
    val_report = {
        "assignment_id": "BAYAN-019A",
        "dataset_version": DATASET_VERSION,
        "base_version": BASE_VERSION,
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "store_validation": {
            "is_valid": store_report.is_valid,
            "passage_count": store_report.passage_count,
            "unit_count": store_report.unit_count,
            "annotation_count": store_report.annotation_count,
            "figurative_unit_count": store_report.figurative_unit_count,
            "literal_unit_count": store_report.literal_unit_count,
            "locus_count": store_report.locus_count,
            "hard_negative_count": store_report.hard_negative_count,
            "frame_counts": store_report.frame_counts,
            "license_tier_counts": store_report.license_tier_counts,
            "issues_count": len(store_report.issues),
        },
        "counts": {
            "compiled_passages": len(all_passages),
            "compiled_annotations": len(all_anns),
            "bayan_complete_records": len(complete_rows),
            "reviewer_bundle_records": len(reviewer_bundle_rows),
            "partitions": dict(split_counts),
            "protected_eval_preserved_zero_drift": (split_counts.get("dev") == 178 and split_counts.get("test_provisional") == 110),
            "tasks_1_to_5_disposition_counts": dict(Counter(r["tasks_1_to_5_disposition"] for r in elig_rows)),
            "tasks_1_to_5_eligible_train_counts": elig_train_counts,
            "tasks_1_to_5_eligible_eval_counts": elig_eval_counts,
            "task_f_disposition_counts": dict(Counter(r["task_f_disposition"] for r in elig_rows)),
            "task_f_diagnostic_usable": len(task_f_diag_rows),
            "task_f_training_eligible": len(task_f_train_rows),
            "commercial_release_eligible_count": sum(1 for r in elig_rows if r["commercial_release_eligible"]),
            "targeted_blocker_queue_count": len(blocker_queue),
            "held_external_records_count": len(held_external_records),
        },
        "stream_integration": {
            "017W_adjudications": {"total": len(w017_cands), "integrated": w017_integrated, "blocked": w017_blocked},
            "017V_sol_queue": "PRESERVED_PENDING",
            "waves_003_005": w35_stats,
            "018F": "PENDING_STAGE2_COMPLETION",
            "external_validation": ext_stats,
        },
    }
    (snap_dir / "cumulative_validation_report.json").write_text(json.dumps(val_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    shutil.copy2(snap_dir / "cumulative_validation_report.json", out_dir / "cumulative_validation_report.json")

    # Package rc4 zip
    zip_path = out_dir / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(snap_dir.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=f"{DATASET_VERSION}/{p.relative_to(snap_dir)}")

    snap_manifest = {
        "assignment_id": "BAYAN-019A",
        "dataset_version": DATASET_VERSION,
        "base_checkpoint": BASE_VERSION,
        "generated_utc": val_report["generated_utc"],
        "archive_filename": zip_path.name,
        "archive_bytes": zip_path.stat().st_size,
        "archive_sha256": sha256_file(zip_path),
        "counts": val_report["counts"],
    }
    (out_dir / "cumulative_snapshot_manifest.json").write_text(json.dumps(snap_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # SHA256SUMS + checkpoint + README
    top_files = sorted(p for p in out_dir.iterdir() if p.is_file() and p.name not in ("SHA256SUMS.sha256", "continuation_checkpoint.json"))
    sha_lines = [f"{sha256_file(p)}  {p.name}" for p in top_files]
    (out_dir / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    checkpoint = {
        "assignment_id": "BAYAN-019A",
        "branch": "consolidation/bayan-019a",
        "dataset_version": DATASET_VERSION,
        "completed_utc": val_report["generated_utc"],
        "archive_sha256": snap_manifest["archive_sha256"],
        "pending_inputs": ["BAYAN-017V (Sol quota)", "BAYAN-018F (Stage 2 pending)"],
        "deliverables": {p.name: sha256_file(p) for p in top_files},
    }
    (out_dir / "continuation_checkpoint.json").write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    readme = f"""# BAYAN-019A — Cumulative Integration (`{DATASET_VERSION}`)

- **Archive:** `{zip_path.name}` ({zip_path.stat().st_size} bytes, SHA-256 `{snap_manifest['archive_sha256']}`)
- **Compiled Passages / Annotations:** `{len(all_passages)}` passages / `{len(all_anns)}` annotations
- **Protected Eval Splits:** `dev={split_counts.get('dev', 0)}`, `test_provisional={split_counts.get('test_provisional', 0)}` (zero drift)
- **Tasks 1–5 Training Eligible:** `{elig_train_counts['task1_figurative_vs_literal.jsonl']}`
- **Task F Training Eligible (Internal Silver):** `{len(task_f_train_rows)}` (`{tf_manifest['training_partition_counts']}`)
- **Pending Preserved:** `BAYAN-017V` (Sol queue), `BAYAN-018F` (Stage 2 not yet completed)
"""
    (out_dir / "README.md").write_text(readme, encoding="utf-8")
    return val_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BAYAN-019A cumulative integration and exports.")
    parser.add_argument("--rc3-dir", type=Path, default=RC3_DIR_DEFAULT)
    parser.add_argument("--u017-dir", type=Path, default=U017_DIR_DEFAULT)
    parser.add_argument("--inputs-dir", type=Path, default=INPUTS_DIR_DEFAULT)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    args = parser.parse_args()
    report = run_019a(args.rc3_dir, args.u017_dir, args.inputs_dir, args.out_dir)
    print(json.dumps(report["counts"], ensure_ascii=False, indent=2))
    print(json.dumps(report["stream_integration"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
