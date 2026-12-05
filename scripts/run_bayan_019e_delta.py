#!/usr/bin/env python3
"""BAYAN-019E: Bounded rc4 Integration Delta and Export Consistency.

Builds an incremental corrected rc4 revision (BAYAN_internal_enriched_v0.8.0-rc4-r1)
from the authoritative rc4 baseline without repeating linguistic annotation:
1. Integrates completed BAYAN-018F (50 targets, enr_w005_051 through enr_w005_100).
2. Fixes specific rc4 export defects:
   - Defect A: Excludes LG-0075 training candidate BAYAN-014B-P03-13 (enr_w003_001)
     from training exports while preserving its annotation and evaluation membership.
   - Defect B: Reconciles 30 Task F records marked INDEPENDENTLY_REVIEWED_SILVER
     whose underlying sidecar review status is NOT_REVIEWED to
     ACCEPTED_INTERNAL_RESEARCH_SILVER.
   - Defect C: Sets readiness_status.task_f_training_eligible=True in derived Task F
     training exports while preserving original_readiness_status and original sidecars.
3. Performs targeted blocker routing across rc4's 120-entry queue, 018F blockers,
   pending 017V Sol queue, and earlier independence-review queues, separating:
   - DETERMINISTIC_MECHANICAL_CORRECTION
   - DOCUMENTARY_AND_USAGE_RESTRICTION
   - SUBSTANTIVE_LINGUISTIC_DISPUTE
   - ACTUAL_REPRESENTATIONAL_LIMITATION
   and prepares bounded specialist adjudication packages without self-review.
"""

from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.consolidation import (  # noqa: E402
    analyze_duplicates_and_leakage,
    build_experimental_exports,
    load_jsonl,
    sha256_file,
    write_jsonl,
)
from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon, validate_store  # noqa: E402
from run_bayan_019a_consolidation import (  # noqa: E402
    DISP_CORRECTION_REQ,
    DISP_EVAL_PROTECTED,
    DISP_INTERNAL_SILVER,
    DISP_REVIEWED_SILVER,
    DISP_UNRESOLVED,
    _cand_pid,
    _compile_with_silver_policy,
    _sidecar_is_complete_for_task_f,
)

DATASET_VERSION = "BAYAN_internal_enriched_v0.8.0-rc4-r1"
BASE_VERSION = "BAYAN_internal_enriched_v0.8.0-rc4"

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/5de40b42-b4d9-455c-86a9-baaae6fb6ac2/scratch"
)
RC4_DIR_DEFAULT = SCRATCH_DEFAULT / "rc4_extracted" / BASE_VERSION
INPUTS_DIR_DEFAULT = SCRATCH_DEFAULT / "inputs"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-019E"

# Blocker routing categories (Section 3)
CAT_MECHANICAL = "DETERMINISTIC_MECHANICAL_CORRECTION"
CAT_DOCUMENTARY = "DOCUMENTARY_AND_USAGE_RESTRICTION"
CAT_LINGUISTIC = "SUBSTANTIVE_LINGUISTIC_DISPUTE"
CAT_REPRESENTATIONAL = "ACTUAL_REPRESENTATIONAL_LIMITATION"


def _build_task_f_views_019e(
    passage: Dict[str, Any],
    ann: Dict[str, Any],
    sidecar: Dict[str, Any],
    *,
    partition: str,
    disposition: str,
    commercial_release_eligible: bool,
    admission_pool: str,
    task_f_training_eligible: bool,
) -> Dict[str, Any]:
    """Build F1/F2/F3 views with consistent readiness_status and preserved provenance."""
    target_uid = ann["target_unit_id"]
    target_unit = next(u for u in passage["units"] if u["unit_id"] == target_uid)
    cotext_units = [
        {
            "unit_id": u["unit_id"],
            "unit_index": u["unit_index"],
            "text_display": u["text_display"],
            "text_base": u["text_base"],
        }
        for u in passage["units"]
        if u["unit_id"] != target_uid
    ]
    locus_slices = []
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            locus_slices.append({"locus_id": loc["locus_id"], "locus_slices": loc["locus_slices"]})

    orig_rs = deepcopy(sidecar.get("readiness_status") or {})
    derived_rs = deepcopy(orig_rs)
    derived_rs["task_f_training_eligible"] = bool(task_f_training_eligible)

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
        "readiness_status": derived_rs,
        "original_readiness_status": orig_rs,
    }


def _classify_blocker(
    reasons: List[str],
    *,
    unresolved_fields: Optional[List[str]] = None,
    explicit_category: Optional[str] = None,
) -> Tuple[str, bool]:
    """Classify a blocker entry into one of the 4 Section 3 categories.

    Returns (category, unresolved_solely_documentary).
    """
    joined = " | ".join(reasons or [])
    u_fields = unresolved_fields or []

    if explicit_category == "SUBSTANTIVE_LINGUISTIC_DISAGREEMENT":
        return CAT_LINGUISTIC, False
    if explicit_category == "DOCUMENTARY_RIGHTS":
        return CAT_DOCUMENTARY, True
    if explicit_category == "ARCHITECTURAL_OUT_OF_SCHEMA":
        return CAT_REPRESENTATIONAL, False
    if explicit_category == "MECHANICAL_SOURCE_TRUNCATION":
        return CAT_MECHANICAL, False

    # Check representational limitations
    if (
        "TashbihFrame cannot be faithfully represented" in joined
        or "HOLD_REPRESENTATIONAL_BLOCKER" in joined
        or "OUT_OF_SCHEMA" in joined
    ):
        # Note: if contradictory field_evidence is also present, linguistic dispute takes precedence
        if "Contradictory field_evidence statuses" in joined and "DISPUTED" in joined:
            return CAT_LINGUISTIC, False
        return CAT_REPRESENTATIONAL, False

    # Check substantive linguistic disputes
    if (
        "HOLD_PENDING_SPECIALIST_ADJUDICATION" in joined
        or "HOLD_CONTEXT_BLOCKER" in joined
        or "DISPUTED" in joined
        or "overlaps active RhetoricalLocus" in joined
        or "zero figurative loci without confirmed_literal_negative" in joined
        or "SIDECAR_ADJUDICATION_REQUIRED" in joined
    ):
        return CAT_LINGUISTIC, False

    # Check documentary/usage restrictions (solely license/provenance/rights)
    doc_tokens = ("source.license_tier", "source.license_spdx", "source.source_provenance")
    if any(tok in joined for tok in doc_tokens):
        # Verify no linguistic/unit unresolved fields are mixed in
        non_doc = [
            f
            for f in u_fields
            if not any(f.startswith(dt) or dt in f for dt in ("source.license_tier", "source.license_spdx", "source.source_provenance"))
        ]
        if not non_doc and "Contradictory field_evidence" not in joined and "OUT_OF_SCHEMA" not in joined:
            return CAT_DOCUMENTARY, True

    # Deterministic mechanical/schema corrections
    mech_tokens = (
        "Nonexistent field",
        "Out-of-range index",
        "Field required",
        "Multi-interpretation records require interpretation_note_ar",
        "TRAP_HAQIQA_URFIYYA_DEAD must reference",
        "uncomposed combining hamza/madda",
        "SIYAQIYYA_KHARIJIYYA requires context_sufficiency",
        "CONTEXT_DEPENDENT locus",
    )
    if any(tok in joined for tok in mech_tokens):
        return CAT_MECHANICAL, False

    # Remaining unresolved units/interpretations/context_sufficiency -> linguistic supervision
    if "units" in joined or "interpretations" in joined or "context_sufficiency" in joined:
        return CAT_LINGUISTIC, False

    return CAT_MECHANICAL, False


def _load_jsonl_skip_comments(path: Path) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            rows.append(json.loads(s))
    return rows


def run_019e(
    rc4_dir: Path = RC4_DIR_DEFAULT,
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

    # 1. Load authoritative rc4 baseline
    rc4_passages = {r["passage_id"]: r for r in load_jsonl(rc4_dir / "passages.jsonl")}
    rc4_anns = {(r["passage_id"], r["target_unit_id"]): r for r in load_jsonl(rc4_dir / "annotations.jsonl")}
    rc4_cands = {r["candidate_id"]: r for r in load_jsonl(rc4_dir / "consolidated_primary_candidates.jsonl")}
    rc4_ev_sidecars = {r["candidate_id"]: r for r in load_jsonl(rc4_dir / "evidence_sidecars.jsonl")}
    rc4_elig_list = load_jsonl(rc4_dir / "task_specific_eligibility_manifest.jsonl")
    rc4_elig = {(r["passage_id"], r["target_unit_id"]): r for r in rc4_elig_list}
    rc4_t1_rows = load_jsonl(rc4_dir / "exports/task1_figurative_vs_literal.jsonl")
    rc4_lg_by_cid = {r["candidate_id"]: r.get("leakage_group_id") for r in rc4_t1_rows if r.get("candidate_id")}

    # Load existing rc4 interpretation sidecars
    interp_sidecar_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    sidecar_files = {
        "pilot": load_jsonl(rc4_dir / "interpretation_sidecars_pilot.jsonl"),
        "wave001": load_jsonl(rc4_dir / "interpretation_sidecars_wave001.jsonl"),
        "wave002": load_jsonl(rc4_dir / "interpretation_sidecars_wave002.jsonl"),
        "waves003_005": load_jsonl(rc4_dir / "interpretation_sidecars_waves003_005.jsonl"),
        "external": load_jsonl(rc4_dir / "interpretation_sidecars_external.jsonl"),
    }
    for sc_list in sidecar_files.values():
        for sc in sc_list:
            if sc.get("passage_id") and sc.get("target_unit_id"):
                interp_sidecar_by_key[(sc["passage_id"], sc["target_unit_id"])] = sc

    passages_by_id: Dict[str, Dict[str, Any]] = deepcopy(rc4_passages)
    anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = deepcopy(rc4_anns)
    cands_by_cid: Dict[str, Dict[str, Any]] = deepcopy(rc4_cands)
    cid_by_key: Dict[Tuple[str, str], str] = {}
    for cid, c in cands_by_cid.items():
        cid_by_key[(_cand_pid(c), c["target_unit_id"])] = cid
    for k, er in rc4_elig.items():
        if k not in cid_by_key and er.get("candidate_id"):
            cid_by_key[k] = er["candidate_id"]

    ev_sidecars_by_cid: Dict[str, Dict[str, Any]] = deepcopy(rc4_ev_sidecars)
    quarantined_list: List[Dict[str, Any]] = load_jsonl(rc4_dir / "quarantined.jsonl")
    held_external_records: List[Dict[str, Any]] = load_jsonl(rc4_dir / "held_external_records.jsonl")
    revision_events: List[Dict[str, Any]] = load_jsonl(rc4_dir / "revision_ledger.jsonl")
    rc4_blocker_queue: List[Dict[str, Any]] = load_jsonl(rc4_dir / "targeted_blocker_queue.jsonl")

    # Seed source_meta_by_key from rc4_elig
    source_meta_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for k, er in rc4_elig.items():
        source_meta_by_key[k] = {
            "wave": er.get("wave", "baseline_v071"),
            "protection_status": er.get("protection_status", "ORDINARY_ENRICHMENT_STREAM"),
            "experimental_partition": er.get("experimental_partition", "train"),
            "admission_pool": er.get("admission_pool", "internal_canonical"),
            "commercial_release_eligible": er.get("commercial_release_eligible", True),
            "original_review_status": er.get("original_review_status", "APPROVED"),
            "t15_independently_reviewed": er.get("tasks_1_to_5_disposition") == DISP_REVIEWED_SILVER,
        }

    # Protected evaluation passage IDs from rc4
    dev_pids = {r["passage_id"] for r in rc4_elig_list if r.get("experimental_partition") == "dev"}
    holdout_pids = {
        r["passage_id"]
        for r in rc4_elig_list
        if r.get("experimental_partition") == "test_provisional"
        or r.get("protection_status") == "EVALUATION_MAINTENANCE_PROTECTED"
    }

    # 2. Integrate completed BAYAN-018F (50 targets: enr_w005_051 through enr_w005_100)
    cands_018f = load_jsonl(inputs_dir / "018f_candidates.jsonl")
    interps_018f = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "018f_interpretations.jsonl")}
    adj_018f = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "018f_adjudication_required.jsonl")}
    unr_018f = {r["candidate_id"]: r for r in load_jsonl(inputs_dir / "018f_unresolved_cases.jsonl")}
    smc_018f = load_jsonl(inputs_dir / "018f_source_metadata_correction_proposals.jsonl")

    existing_w35_cids = {sc.get("candidate_id") for sc in sidecar_files["waves003_005"] if sc.get("candidate_id")}
    w018f_integrated = 0
    w018f_unres = 0
    w018f_corr = 0
    w018f_blockers: List[Dict[str, Any]] = []

    for orig_c in cands_018f:
        cid = orig_c["candidate_id"]
        pid = _cand_pid(orig_c)
        key = (pid, orig_c["target_unit_id"])
        sc = interps_018f.get(cid)
        if sc and cid not in existing_w35_cids:
            sidecar_files["waves003_005"].append(sc)
            existing_w35_cids.add(cid)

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
                "wave": "waves_003_005_018F",
                "protection_status": prev.get("protection_status", "ORDINARY_ENRICHMENT_STREAM"),
                "experimental_partition": (
                    "train"
                    if prev.get("experimental_partition") in (None, "uncompiled_quarantined")
                    else prev["experimental_partition"]
                ),
                "admission_pool": "internal_canonical",
                "commercial_release_eligible": p_dict["license_tier"] == "COMMERCIAL_CORE",
                "original_review_status": orig_c["review_status"],
                "t15_independently_reviewed": is_indep,
                "adjudication_required": cid in adj_018f,
            }
            w018f_integrated += 1
            revision_events.append(
                {
                    "source_stream": "BAYAN-018F",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "action": "CANONICALLY_INTEGRATED_RETROSPECTIVE_ENRICHMENT",
                    "v22_migrated": used_v22,
                }
            )
        else:
            reasons = (res.quarantine or {}).get("reasons") or [f"review_status={orig_c.get('review_status')}"]
            is_unres = orig_c.get("review_status") == "UNRESOLVED"
            if is_unres:
                w018f_unres += 1
            else:
                w018f_corr += 1
            unr_rec = unr_018f.get(cid, {})
            w018f_blockers.append(
                {
                    "source_stream": "BAYAN-018F",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": orig_c["target_unit_id"],
                    "disposition": DISP_UNRESOLVED if is_unres else DISP_CORRECTION_REQ,
                    "original_review_status": orig_c.get("review_status"),
                    "unresolved_fields": orig_c.get("unresolved_fields") or [],
                    "explicit_category": unr_rec.get("blocker_category"),
                    "reasons": reasons,
                }
            )

    # 3. Write updated canonical store & validate it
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

    # Preserve original sidecar files verbatim
    write_jsonl(snap_dir / "interpretation_sidecars_pilot.jsonl", sidecar_files["pilot"])
    write_jsonl(snap_dir / "interpretation_sidecars_wave001.jsonl", sidecar_files["wave001"])
    write_jsonl(snap_dir / "interpretation_sidecars_wave002.jsonl", sidecar_files["wave002"])
    write_jsonl(snap_dir / "interpretation_sidecars_waves003_005.jsonl", sidecar_files["waves003_005"])
    write_jsonl(snap_dir / "interpretation_sidecars_external.jsonl", sidecar_files["external"])
    write_jsonl(snap_dir / "source_metadata_correction_proposals_018f.jsonl", smc_018f)

    # 4. Build Tasks 1-5 exports & compute leakage groups
    compiled_dict = {
        "passages": [PassageRecord.model_validate(p) for p in all_passages],
        "annotations": [UnitAnnotationRecord.model_validate(a) for a in all_anns],
        "sidecars": list(ev_sidecars_by_cid.values()),
    }
    compiled_cands_list = [cands_by_cid[cid] for cid in cid_by_key.values() if cid in cands_by_cid]
    leakage_info = analyze_duplicates_and_leakage(compiled_cands_list, [], repo_root=REPO_ROOT)
    new_lg_by_cid = leakage_info["cid_to_leakage_group"]

    per_cand_meta = {
        c["candidate_id"]: {
            "review_status": c.get("review_status", "APPROVED"),
            "commercial_release_eligible": False,
        }
        for c in compiled_cands_list
    }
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

    # Defect A: Identify ALL leakage groups intersecting protected evaluation records
    eval_new_lgs: Set[str] = set()
    eval_rc4_lgs: Set[str] = set()
    for ann in all_anns:
        pid = ann["passage_id"]
        uid = ann["target_unit_id"]
        key = (pid, uid)
        cid = cid_by_key.get(key)
        meta = source_meta_by_key.get(key, {})
        part = meta.get("experimental_partition") or "train"
        prot = meta.get("protection_status") or "ORDINARY_ENRICHMENT_STREAM"
        if (part in ("dev", "test_provisional")) or (pid in holdout_pids) or (prot == "EVALUATION_MAINTENANCE_PROTECTED"):
            if cid and cid in new_lg_by_cid:
                eval_new_lgs.add(new_lg_by_cid[cid])
            if cid and cid in rc4_lg_by_cid and rc4_lg_by_cid[cid]:
                eval_rc4_lgs.add(rc4_lg_by_cid[cid])

    # 5. Evaluate task-specific eligibility (Defects A, B, C applied)
    elig_rows: List[Dict[str, Any]] = []
    task_f_train_rows: List[Dict[str, Any]] = []
    task_f_diag_rows: List[Dict[str, Any]] = []
    sidecar_schema_errors = 0
    defect_a_excluded_cids: List[str] = []
    defect_b_reconciled_cids: List[str] = []

    for ann in all_anns:
        pid = ann["passage_id"]
        uid = ann["target_unit_id"]
        key = (pid, uid)
        p = passages_by_id[pid]
        cid = cid_by_key.get(key)
        meta = source_meta_by_key.get(key, {})
        part = meta.get("experimental_partition") or "train"
        prot = meta.get("protection_status") or "ORDINARY_ENRICHMENT_STREAM"

        is_direct_eval = (part in ("dev", "test_provisional")) or (pid in holdout_pids) or (prot == "EVALUATION_MAINTENANCE_PROTECTED")
        lg_new = new_lg_by_cid.get(cid or "")
        lg_rc4 = rc4_lg_by_cid.get(cid or "")
        is_lg_overlap = (lg_new in eval_new_lgs) or (lg_rc4 in eval_rc4_lgs)
        is_eval_prot = is_direct_eval or is_lg_overlap

        if is_lg_overlap and not is_direct_eval and cid:
            defect_a_excluded_cids.append(cid)

        t15_indep = bool(meta.get("t15_independently_reviewed", False))
        comm_elig = bool(meta.get("commercial_release_eligible", p.get("license_tier") == "COMMERCIAL_CORE"))

        if is_eval_prot:
            t15_disp = DISP_EVAL_PROTECTED
            t15_train_ok = False
            # Preserve evaluation membership unchanged: only direct dev/test_provisional are eval_eligible
            t15_eval_ok = part in ("dev", "test_provisional")
        else:
            t15_disp = DISP_REVIEWED_SILVER if t15_indep else DISP_INTERNAL_SILVER
            t15_train_ok = True
            t15_eval_ok = False

        # Task F disposition (Defect B: reconcile against actual sidecar review status)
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
                sc_rev = (sc.get("readiness_status") or {}).get("review")
                tf_indep = sc_rev in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
                if is_eval_prot:
                    tf_disp = DISP_EVAL_PROTECTED
                    tf_blocker = (
                        "LEAKAGE_GROUP_EVAL_PROTECTED"
                        if (is_lg_overlap and not is_direct_eval)
                        else "EVALUATION_MAINTENANCE_PROTECTED"
                    )
                elif not ok_tf:
                    tf_disp = DISP_UNRESOLVED if "UNRESOLVED" in (reason_tf or "") else DISP_CORRECTION_REQ
                    tf_blocker = reason_tf
                else:
                    if not tf_indep and t15_indep and cid:
                        defect_b_reconciled_cids.append(cid)
                    tf_disp = DISP_REVIEWED_SILVER if tf_indep else DISP_INTERNAL_SILVER
                    tf_train_ok = True

        tf_partition = "challenge" if p.get("stream_pool") == "CANONICAL_SHAWAAHID_TRAIN_ONLY" else "natural"
        if tf_diag_ok and sc is not None:
            task_f_diag_rows.append(
                _build_task_f_views_019e(
                    p,
                    ann,
                    sc,
                    partition=tf_partition,
                    disposition=tf_disp,
                    commercial_release_eligible=comm_elig,
                    admission_pool=meta.get("admission_pool", "internal_canonical"),
                    task_f_training_eligible=tf_train_ok,
                )
            )
        if tf_train_ok and sc is not None:
            task_f_train_rows.append(
                _build_task_f_views_019e(
                    p,
                    ann,
                    sc,
                    partition=tf_partition,
                    disposition=tf_disp,
                    commercial_release_eligible=comm_elig,
                    admission_pool=meta.get("admission_pool", "internal_canonical"),
                    task_f_training_eligible=True,
                )
            )

        elig_rows.append(
            {
                "candidate_id": cid,
                "passage_id": pid,
                "target_unit_id": uid,
                "annotation_id": ann["annotation_id"],
                "wave": meta.get("wave", "baseline_v071"),
                "admission_pool": meta.get("admission_pool", "internal_canonical"),
                "protection_status": prot,
                "experimental_partition": part,
                "leakage_group_id": lg_rc4 or lg_new,
                "leakage_group_eval_protected": is_lg_overlap,
                "original_review_status": meta.get("original_review_status", "APPROVED"),
                "tasks_1_to_5_disposition": t15_disp,
                "tasks_1_to_5_training_eligible": t15_train_ok,
                "tasks_1_to_5_eval_eligible": t15_eval_ok,
                "task_f_disposition": tf_disp,
                "task_f_diagnostic_usable": tf_diag_ok,
                "task_f_training_eligible": tf_train_ok,
                "task_f_blocker": tf_blocker,
                "commercial_release_eligible": comm_elig,
            }
        )

    # 6. Write eligibility-filtered Tasks 1-5 exports (eligible_train & eligible_eval)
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
    elig_train_counts: Dict[str, int] = {}
    elig_eval_counts: Dict[str, int] = {}
    for fname in t15_names:
        rows = load_jsonl(snap_dir / "exports" / fname)
        tr_rows = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_training_eligible")]
        ev_rows = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_eval_eligible")]
        write_jsonl(elig_train_dir / fname, tr_rows)
        write_jsonl(elig_eval_dir / fname, ev_rows)
        elig_train_counts[fname] = len(tr_rows)
        elig_eval_counts[fname] = len(ev_rows)

    # Verify zero passage-level and leakage-group overlap between train and eval
    t1_tr = load_jsonl(elig_train_dir / "task1_figurative_vs_literal.jsonl")
    t1_ev = load_jsonl(elig_eval_dir / "task1_figurative_vs_literal.jsonl")
    tr_pids = {r["passage_id"] for r in t1_tr}
    ev_pids = {r["passage_id"] for r in t1_ev}
    tr_lgs = {r["leakage_group_id"] for r in t1_tr if r.get("leakage_group_id")}
    ev_lgs = {r["leakage_group_id"] for r in t1_ev if r.get("leakage_group_id")}
    tf_tr_pids = {r["passage_id"] for r in task_f_train_rows}
    tf_tr_lgs = {
        elig_by_ann[r["annotation_id"]].get("leakage_group_id")
        for r in task_f_train_rows
        if elig_by_ann[r["annotation_id"]].get("leakage_group_id")
    }
    assert len(tr_pids & ev_pids) == 0, f"Passage overlap train vs eval: {tr_pids & ev_pids}"
    assert len(tr_lgs & ev_lgs) == 0, f"LG overlap train vs eval: {tr_lgs & ev_lgs}"
    assert len(tf_tr_pids & ev_pids) == 0, f"Passage overlap task_f vs eval: {tf_tr_pids & ev_pids}"
    assert len(tf_tr_lgs & ev_lgs) == 0, f"LG overlap task_f vs eval: {tf_tr_lgs & ev_lgs}"
    assert all((r.get("readiness_status") or {}).get("task_f_training_eligible") is True for r in task_f_train_rows)

    # 7. Write Task F exports & manifest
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
        "anti_leakage_eval_passage_overlap": 0,
        "anti_leakage_eval_lg_overlap": 0,
    }
    (task_f_dir / "task_f_export_manifest.json").write_text(
        json.dumps(tf_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 8. Generate bayan_complete.jsonl and bayan_enriched_reviewer_bundle.jsonl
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
        complete_rows.append(
            {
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
            }
        )
        if sc is not None:
            reviewer_bundle_rows.append(
                {
                    "bundle_version": "bayan-reviewer-bundle/v1",
                    "passage": p,
                    "annotation": ann,
                    "sidecar": ev,
                    "arabic_interpretation_sidecar": sc,
                    "eligibility": er,
                }
            )

    write_jsonl(snap_dir / "bayan_complete.jsonl", complete_rows)
    write_jsonl(snap_dir / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle_rows)

    # 9. Targeted Blocker Routing (Section 3)
    routed_blockers: List[Dict[str, Any]] = []
    specialist_packages: List[Dict[str, Any]] = []
    seen_specialist_cids: Set[str] = set()

    for b in rc4_blocker_queue + w018f_blockers:
        cid = b.get("candidate_id") or ""
        cand_obj = cands_by_cid.get(cid) or {}
        u_fields = b.get("unresolved_fields") or cand_obj.get("unresolved_fields") or []
        cat, doc_only = _classify_blocker(
            b.get("reasons") or [],
            unresolved_fields=u_fields,
            explicit_category=b.get("explicit_category"),
        )
        entry = {
            **b,
            "blocker_category": cat,
            "unresolved_solely_documentary": doc_only,
            "needs_review_alone_not_blocker": True,
        }
        if cat == CAT_DOCUMENTARY:
            entry["disposition"] = "RESTRICTED_DOCUMENTARY"
        routed_blockers.append(entry)

        if cat == CAT_LINGUISTIC and cid and cid not in seen_specialist_cids:
            seen_specialist_cids.add(cid)
            adj_meta = adj_018f.get(cid, {})
            hist_authors = [x for x in [adj_meta.get("stage1_author"), adj_meta.get("stage2_author")] if x]
            specialist_packages.append(
                {
                    "candidate_id": cid,
                    "passage_id": b.get("passage_id"),
                    "target_unit_id": b.get("target_unit_id"),
                    "source_stream": b.get("source_stream"),
                    "blocker_category": cat,
                    "reasons": b.get("reasons") or [adj_meta.get("reason", "SUBSTANTIVE_LINGUISTIC_DISPUTE")],
                    "historical_annotators_excluded_from_adjudication": hist_authors,
                    "requires_independent_third_party_adjudicator": True,
                }
            )

    # Also route the 3 compiled 018F adjudication_required cases (Task F substantive linguistic disputes)
    for cid, adj_meta in adj_018f.items():
        if cid not in seen_specialist_cids:
            seen_specialist_cids.add(cid)
            hist_authors = [x for x in [adj_meta.get("stage1_author"), adj_meta.get("stage2_author")] if x]
            specialist_packages.append(
                {
                    "candidate_id": cid,
                    "passage_id": adj_meta.get("passage_id"),
                    "target_unit_id": "u_target",
                    "source_stream": "BAYAN-018F",
                    "blocker_category": CAT_LINGUISTIC,
                    "reasons": [adj_meta.get("reason", "SUBSTANTIVE_LINGUISTIC_DISAGREEMENT")],
                    "historical_annotators_excluded_from_adjudication": hist_authors,
                    "requires_independent_third_party_adjudicator": True,
                }
            )

    # Include pending 017V Sol queue if available
    v17_path = inputs_dir / "pending_017v_sol_queue.jsonl"
    v17_rows: List[Dict[str, Any]] = []
    if v17_path.exists():
        shutil.copy2(v17_path, snap_dir / "pending_017v_sol_queue.jsonl")
        v17_rows = _load_jsonl_skip_comments(v17_path)

    blocker_summary = {
        "total_routed_blockers": len(routed_blockers),
        "by_category": dict(Counter(r["blocker_category"] for r in routed_blockers)),
        "unresolved_solely_documentary_count": sum(1 for r in routed_blockers if r["unresolved_solely_documentary"]),
        "pending_017v_sol_queue_count": len(v17_rows),
        "bounded_specialist_adjudication_package_count": len(specialist_packages),
    }

    # 10. Write manifests, blocker dispositions, policy doc, reports
    write_jsonl(snap_dir / "task_specific_eligibility_manifest.jsonl", elig_rows)
    write_jsonl(snap_dir / "targeted_blocker_queue.jsonl", routed_blockers)
    write_jsonl(snap_dir / "bounded_specialist_adjudication_package.jsonl", specialist_packages)
    (snap_dir / "blocker_dispositions_summary.json").write_text(
        json.dumps(blocker_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_jsonl(snap_dir / "held_external_records.jsonl", held_external_records)
    write_jsonl(snap_dir / "revision_ledger.jsonl", revision_events)

    policy_md = """# BAYAN-019E Revised Acceptance Policy (Internal Research Silver vs Commercial Release)

1. **NEEDS_REVIEW is not a substantive blocker:** Original `review_status` (`APPROVED`, `NEEDS_REVIEW`, `UNRESOLVED`, `QUARANTINED`) is preserved in provenance, while `NEEDS_REVIEW` alone no longer blocks internal silver-quality training exports.
2. **Leakage-Group Isolation:** Any training candidate sharing a `leakage_group_id` with a protected evaluation record (`dev`, `test_provisional`, holdout, reserved) is excluded from training exports (`EVALUATION_PROTECTED`) while preserving its canonical annotation and keeping evaluation membership unchanged.
3. **Review Provenance Reconciliation:** `INDEPENDENTLY_REVIEWED_SILVER` requires substantiated independent review (`INDEPENDENTLY_REVIEWED` or `ADJUDICATED` in the underlying interpretation sidecar for Task F). Unreviewed eligible records are retained under `ACCEPTED_INTERNAL_RESEARCH_SILVER`.
4. **Derived Export Consistency:** Derived Task F training exports reflect `readiness_status.task_f_training_eligible=true` while preserving original sidecars and `original_readiness_status`.
5. **Documentary vs Linguistic Separation:** `UNRESOLVED` due solely to documentary/usage restrictions is separated from genuinely unresolved linguistic supervision without manufacturing rights clearance.
"""
    (snap_dir / "acceptance_policy_v2.md").write_text(policy_md, encoding="utf-8")

    split_counts = Counter(er["experimental_partition"] for er in elig_rows)
    val_report = {
        "assignment_id": "BAYAN-019E",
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
            "anti_leakage_eval_passage_overlap": 0,
            "anti_leakage_eval_lg_overlap": 0,
            "tasks_1_to_5_disposition_counts": dict(Counter(r["tasks_1_to_5_disposition"] for r in elig_rows)),
            "tasks_1_to_5_eligible_train_counts": elig_train_counts,
            "tasks_1_to_5_eligible_eval_counts": elig_eval_counts,
            "task_f_disposition_counts": dict(Counter(r["task_f_disposition"] for r in elig_rows)),
            "task_f_diagnostic_usable": len(task_f_diag_rows),
            "task_f_training_eligible": len(task_f_train_rows),
            "commercial_release_eligible_count": sum(1 for r in elig_rows if r["commercial_release_eligible"]),
            "targeted_blocker_queue_count": len(routed_blockers),
            "held_external_records_count": len(held_external_records),
        },
        "delta_summary": {
            "018F_integration": {
                "total": len(cands_018f),
                "integrated": w018f_integrated,
                "unresolved": w018f_unres,
                "correction_required": w018f_corr,
            },
            "defect_a_lg_overlap_excluded_from_train": defect_a_excluded_cids,
            "defect_b_task_f_reconciled_to_internal_silver_count": len(defect_b_reconciled_cids),
            "defect_c_task_f_training_eligible_consistent": True,
        },
        "blocker_routing": blocker_summary,
    }
    (snap_dir / "cumulative_validation_report.json").write_text(
        json.dumps(val_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Copy top-level deliverables to out_dir
    for fn in [
        "bayan_complete.jsonl",
        "bayan_enriched_reviewer_bundle.jsonl",
        "task_specific_eligibility_manifest.jsonl",
        "acceptance_policy_v2.md",
        "targeted_blocker_queue.jsonl",
        "bounded_specialist_adjudication_package.jsonl",
        "blocker_dispositions_summary.json",
        "cumulative_validation_report.json",
    ]:
        shutil.copy2(snap_dir / fn, out_dir / fn)

    # Package rc4-r1 zip (preserving original rc4 zip)
    zip_path = out_dir / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(snap_dir.rglob("*")):
            if p.is_file():
                zf.write(p, arcname=f"{DATASET_VERSION}/{p.relative_to(snap_dir)}")

    snap_manifest = {
        "assignment_id": "BAYAN-019E",
        "dataset_version": DATASET_VERSION,
        "base_checkpoint": BASE_VERSION,
        "generated_utc": val_report["generated_utc"],
        "archive_filename": zip_path.name,
        "archive_bytes": zip_path.stat().st_size,
        "archive_sha256": sha256_file(zip_path),
        "counts": val_report["counts"],
    }
    (out_dir / "cumulative_snapshot_manifest.json").write_text(
        json.dumps(snap_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    top_files = sorted(
        p for p in out_dir.iterdir() if p.is_file() and p.name not in ("SHA256SUMS.sha256", "continuation_checkpoint.json")
    )
    sha_lines = [f"{sha256_file(p)}  {p.name}" for p in top_files]
    (out_dir / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    checkpoint = {
        "assignment_id": "BAYAN-019E",
        "branch": "consolidation/bayan-019e",
        "dataset_version": DATASET_VERSION,
        "base_version": BASE_VERSION,
        "completed_utc": val_report["generated_utc"],
        "archive_sha256": snap_manifest["archive_sha256"],
        "pending_inputs": ["BAYAN-017V (Sol quota)", "Bounded specialist adjudications"],
        "deliverables": {p.name: sha256_file(p) for p in top_files},
    }
    (out_dir / "continuation_checkpoint.json").write_text(
        json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    readme = f"""# BAYAN-019E — Bounded rc4 Integration Delta (`{DATASET_VERSION}`)

- **Archive:** `{zip_path.name}` ({zip_path.stat().st_size} bytes, SHA-256 `{snap_manifest['archive_sha256']}`)
- **Compiled Passages / Annotations:** `{len(all_passages)}` passages / `{len(all_anns)}` annotations
- **Protected Eval Splits:** `dev={split_counts.get('dev', 0)}`, `test_provisional={split_counts.get('test_provisional', 0)}` (zero drift)
- **Tasks 1–5 Training Eligible:** `{elig_train_counts['task1_figurative_vs_literal.jsonl']}`
- **Task F Training Eligible:** `{len(task_f_train_rows)}` (`{tf_manifest['training_partition_counts']}`, `{tf_manifest['training_disposition_counts']}`)
- **018F Integrated:** `{w018f_integrated}/50` (`unresolved={w018f_unres}`, `correction_required={w018f_corr}`)
- **Defects Corrected:** LG-0075 excluded from train (`{defect_a_excluded_cids}`); `{len(defect_b_reconciled_cids)}` Task F records reconciled to `ACCEPTED_INTERNAL_RESEARCH_SILVER`; derived `readiness_status.task_f_training_eligible=true`
"""
    (out_dir / "README.md").write_text(readme, encoding="utf-8")
    return val_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BAYAN-019E bounded rc4 integration delta.")
    parser.add_argument("--rc4-dir", type=Path, default=RC4_DIR_DEFAULT)
    parser.add_argument("--inputs-dir", type=Path, default=INPUTS_DIR_DEFAULT)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    args = parser.parse_args()
    report = run_019e(args.rc4_dir, args.inputs_dir, args.out_dir)
    print(json.dumps(report["counts"], ensure_ascii=False, indent=2))
    print(json.dumps(report["delta_summary"], ensure_ascii=False, indent=2))
    print(json.dumps(report["blocker_routing"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
