#!/usr/bin/env python3
"""BAYAN-025D Incremental Phase 3: Integrate Completed BAYAN-017V (11 Targets) into BAYAN-025D."""
from __future__ import annotations

from collections import Counter, defaultdict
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
from bayan_dataset.migration import migrate_candidate_input_to_v22  # noqa: E402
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
from run_bayan_023a_consolidation import (  # noqa: E402
    _build_task_f_views_023a,
    _normalize_sidecar,
    _prepare_candidate_for_compile,
    build_component_display_representations,
)
from run_bayan_025d_phase1_closure import _sidecar_aligns_strict_or_alias  # noqa: E402

DATASET_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r3"

SCRATCH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
D17V = SCRATCH / "017v"
OUT_DIR = SCRATCH / "output/BAYAN-025D"
SNAP_DIR = OUT_DIR / DATASET_VERSION
B025B_DIR = SCRATCH / "025b"


def run_017v_integration() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lex_obj = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    lexicon_ids: Set[str] = {e.entry_id for e in lex_obj.entries}
    sidecar_schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    sidecar_validator = jsonschema.Draft202012Validator(sidecar_schema)

    # Load existing 025D state
    records = load_jsonl(SNAP_DIR / "bayan_complete.jsonl")
    rec_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in records}
    quar_rows = load_jsonl(SNAP_DIR / "quarantined.jsonl")
    prot_revs = load_jsonl(SNAP_DIR / "protected_eval_maintenance_revisions.jsonl")
    rem_held = load_jsonl(SNAP_DIR / "held_external_records.jsonl")
    ledger = load_jsonl(OUT_DIR / "master_closure_ledger.jsonl")
    human_third_inv = load_jsonl(OUT_DIR / "remaining_human_or_third_family_inventory.jsonl")
    arch_reg = load_jsonl(OUT_DIR / "architecture_limitation_register.jsonl")

    # Protected eval sets (for zero-leakage verification)
    protected_eval_pids = {
        r["passage_id"] for r in records
        if r["eligibility"].get("experimental_partition") in ("dev", "test_provisional")
        or r["eligibility"].get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED
    }
    protected_eval_lgs = {
        r["eligibility"].get("leakage_group_id") for r in records
        if r["passage_id"] in protected_eval_pids and r["eligibility"].get("leakage_group_id")
    }

    # Load 017V inputs
    verdicts_17v = {v["candidate_id"]: v for v in load_jsonl(D17V / "adjudication_verdicts.jsonl")}
    rev_cands_17v = {c["candidate_id"]: c for c in load_jsonl(D17V / "revised_candidates.jsonl")}
    rev_interps_17v = {i["candidate_id"]: i for i in load_jsonl(D17V / "revised_interpretations.jsonl")}
    rem_17v = {r["candidate_id"]: r for r in load_jsonl(D17V / "remaining_cases.jsonl")}
    indep_17v = {i["candidate_id"]: i for i in load_jsonl(D17V / "independence_and_exposure_ledger.jsonl")}

    # Load 025B groups & 012A adjudication for cand_w001_p01_013
    b025_groups = {g["source_group_id"]: g for g in load_jsonl(B025B_DIR / "source_rights_group_ledger.jsonl")}
    adj_012a = {
        r["candidate_id"]: r
        for r in load_jsonl(D17V / "012a_adjudication_ledger.jsonl")
        if r.get("candidate_id") == "cand_w001_p01_013"
    }

    # Action 7: Documentary recovery report for cand_b04_msa_033
    b4_rec_ledger = [
        r for r in load_jsonl(D17V / "batch04_recovery_ledger.jsonl")
        if r.get("candidate_id") == "cand_b04_msa_033"
    ]
    b4_chatgpt_txt = (D17V / "batch04_from_chatgpt_verdicts.md").read_text(encoding="utf-8")
    b4_prov_report = {
        "candidate_id": "cand_b04_msa_033",
        "historical_annotation_id": "ann_raw_msa_033_u0_b4",
        "checked_artifacts": [
            "gold_batch04_annotations.jsonl (no annotator/model metadata)",
            "batch04_recovery_ledger.jsonl (original_verdict_available=false, human_adjudicated=false)",
            "batch04_from_chatgpt_verdicts.md (covers 30 classical targets only, msa_033 absent)",
            "BAYAN-017V independence_and_exposure_ledger.jsonl",
        ],
        "batch04_recovery_entry": b4_rec_ledger[0] if b4_rec_ledger else None,
        "original_polarity_author_verified": False,
        "eligibility_determination": "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY (cannot verify OpenAI/Sol or Google/Neon independence).",
    }
    (OUT_DIR / "batch04_provenance_recovery_report.json").write_text(
        json.dumps(b4_prov_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    stats = Counter()
    integrated_cids: Set[str] = set()
    new_third_review_items: List[Dict[str, Any]] = []

    # Action 3: Integrate BAYAN-014C-P07-04 and cand_b10b_w2_042
    for cid in ("BAYAN-014C-P07-04", "cand_b10b_w2_042"):
        c_orig = deepcopy(rev_cands_17v[cid])
        sc_raw = rev_interps_17v[cid]
        pid = _cand_pid(c_orig)
        tuid = c_orig["target_unit_id"]
        assert pid not in protected_eval_pids, f"Protected eval collision on {cid}"

        c_prep, _ = _prepare_candidate_for_compile(c_orig, is_external=False, unblock_doc_only=True)
        if cid == "cand_b10b_w2_042":
            # 017V explicitly resolved rhetoric; v2.2 MAQAMI_SITUATIONAL represents proverbial context
            c_prep["review_status"] = "NEEDS_REVIEW"
            c_prep["interpretations"][0]["loci"][0]["context_dependency_kind"] = "MAQAMI_SITUATIONAL"
            c_prep = migrate_candidate_input_to_v22(c_prep, force=True)

        res, _, _, used_v22 = _compile_with_silver_policy(c_prep, lexicon_ids, allow_internal_license_tier_unblock=True)
        assert res.outcome == "ACCEPTED" and res.passage and res.annotation, f"Failed to compile {cid}: {res.quarantine}"

        p_dict = res.passage.model_dump()
        a_dict = res.annotation.model_dump()
        sc = _normalize_sidecar(sc_raw, cand=c_orig, passage_id=pid, validator=sidecar_validator)
        sc["annotation_id"] = a_dict["annotation_id"]
        sc_errs = list(sidecar_validator.iter_errors(sc))
        assert not sc_errs, f"Sidecar schema error on {cid}: {sc_errs[0].message}"

        al_ok, al_msg, _ = _sidecar_aligns_strict_or_alias(sc, a_dict)
        assert al_ok, f"Semantic alignment failed on {cid}: {al_msg}"

        # Documentary rights from 025B (unverified Hindawi/PD edition -> internal research cleared, commercial=False)
        lg = p_dict.get("split_cluster_id")
        lg_prot = lg in protected_eval_lgs
        grp_id = "GRP_JAWAHIR_ALBALAGHA_UNVERIFIED_EDITION" if cid == "cand_b10b_w2_042" else "GRP_CLASSICAL_PD_SHAWAAHID_UNSPECIFIED_EDITION"
        grp = b025_groups.get(grp_id, {})
        sc_ok, sc_blk = _sidecar_is_complete_for_task_f(sc, a_dict)
        # Note: 017V is NOT strictly blind (bundle_exposes_competing_labels=True), so classify as ACCEPTED_INTERNAL_RESEARCH_SILVER
        tf_ok = bool(sc_ok and not lg_prot)

        er = {
            "candidate_id": cid,
            "passage_id": pid,
            "target_unit_id": tuid,
            "annotation_id": a_dict["annotation_id"],
            "wave": "wave002_017v_adjudicated",
            "admission_pool": "internal_canonical",
            "protection_status": "ORDINARY_ENRICHMENT_STREAM",
            "store_layer": "canonical_store",
            "experimental_partition": "train",
            "leakage_group_id": lg,
            "leakage_group_eval_protected": lg_prot,
            "original_review_status": c_orig.get("review_status"),
            "audited_usage_scope": grp.get("usage_scope", "HELD_UNKNOWN_RIGHTS_OR_EDITION"),
            "source_group_id": grp_id,
            "tasks_1_to_5_disposition": DISP_EVAL_PROTECTED if lg_prot else DISP_INTERNAL_SILVER,
            "tasks_1_to_5_training_eligible": not lg_prot,
            "tasks_1_to_5_eval_eligible": False,
            "task_f_disposition": DISP_EVAL_PROTECTED if lg_prot else (DISP_INTERNAL_SILVER if tf_ok else DISP_CORRECTION_REQ),
            "task_f_diagnostic_usable": True,
            "task_f_training_eligible": tf_ok,
            "task_f_blocker": None if tf_ok else sc_blk,
            "commercial_release_eligible": False,
            "public_redistribution_eligible": False,
            "017v_strict_blinding": False,
            "017v_exposure_note": "BAYAN-017V bundle_exposes_competing_labels=true; retained as ACCEPTED_INTERNAL_RESEARCH_SILVER.",
        }
        rec_new = {
            "schema_version": "bayan-complete/v1",
            "dataset_version": DATASET_VERSION,
            "store_layer": "canonical_store",
            "passage_id": pid,
            "annotation_id": a_dict["annotation_id"],
            "target_unit_id": tuid,
            "candidate_id": cid,
            "passage": p_dict,
            "annotation": a_dict,
            "component_display_representations": build_component_display_representations(p_dict, a_dict),
            "arabic_interpretation_sidecar": sc,
            "protected_eval_revision": None,
            "eligibility": er,
            "documentary_rights": {
                "source_group_id": grp_id,
                "audited_usage_scope": er["audited_usage_scope"],
                "internal_research_allowed": True,
                "redistribution_allowed": grp.get("redistribution_allowed", "UNKNOWN_REQUIRES_VERIFICATION"),
                "commercial_allowed": False,
            },
        }
        rec_by_key[(pid, tuid)] = rec_new
        integrated_cids.add(cid)
        stats["017v_integrated_revised"] += 1

        # Remove from quarantined.jsonl if present
        quar_rows = [q for q in quar_rows if q.get("candidate_id") != cid]

    # Action 4: Integrate partial revision for cand_b10b_w4_012 while preserving التعريض hold
    w4_012_cand = rev_cands_17v["cand_b10b_w4_012"]
    w4_012_sc = _normalize_sidecar(
        rev_interps_17v["cand_b10b_w4_012"],
        cand=w4_012_cand,
        passage_id=verdicts_17v["cand_b10b_w4_012"]["passage_id"],
        validator=sidecar_validator,
    )
    updated_quar = []
    for q in quar_rows:
        if q.get("candidate_id") == "cand_b10b_w4_012":
            q = deepcopy(q)
            q["017v_partial_revision_candidate"] = w4_012_cand
            q["017v_partial_revision_sidecar"] = w4_012_sc
            q["017v_disposition"] = "PARTIAL_RESOLUTION_REPRESENTATION_HOLD"
            q["representation_hold_preserved"] = "التعريض inference_tier OUT_OF_SCHEMA preserved without forcing into incompatible family"
            stats["017v_w4_012_partial_preserved"] += 1
        updated_quar.append(q)
    quar_rows = updated_quar

    if not any(a.get("candidate_id") == "cand_b10b_w4_012" for a in arch_reg):
        arch_reg.append({
            "issue_id": "BAYAN-017V-W4-012",
            "candidate_id": "cand_b10b_w4_012",
            "passage_id": verdicts_17v["cand_b10b_w4_012"]["passage_id"],
            "target_unit_id": verdicts_17v["cand_b10b_w4_012"]["target_unit_id"],
            "source_stream": "BAYAN-017V",
            "phenomenon": "التعريض (ta'rid / indirect allusion) inference_tier OUT_OF_SCHEMA in KinayaFrame alongside two resolved Isti'ara makniyya loci.",
            "v22_assessment": "REQUIRES_BGRG_EXTENSION_OR_UNRESOLVED_SOURCE",
            "disposition": "HELD_REPRESENTATION",
            "minimal_proposed_change": "Add optional KinayaFrame/inference_tier support for التعريض without flattening into QARIBA/BAIDA_TALWIH.",
            "backward_compatibility": "Keep held in quarantined.jsonl with 017V partial revision preserved.",
            "affected_tasks": ["Task2", "Task3", "Task4", "Task5", "TaskF"],
        })

    # Action 5 & 6: Merge 7 outstanding third-review cases into human/third-family inventory & packets
    third_review_cids = [
        cid for cid, r in rem_17v.items() if r.get("needs_third_reviewer") is True
    ]
    assert len(third_review_cids) == 7, f"Expected 7 third-review cases, got {third_review_cids}"

    existing_ht_keys = {(x["passage_id"], x["target_unit_id"]) for x in human_third_inv}
    for cid in third_review_cids:
        v = verdicts_17v[cid]
        rem_r = rem_17v[cid]
        ind_r = indep_17v[cid]
        pid = v["passage_id"]
        tuid = v["target_unit_id"]
        k = (pid, tuid)

        # Ensure if in bayan_complete.jsonl (4 of 7), held linguistic fields do not enter Task F training
        if k in rec_by_key:
            rec_by_key[k]["eligibility"]["task_f_training_eligible"] = False
            rec_by_key[k]["eligibility"]["task_f_disposition"] = DISP_CORRECTION_REQ
            rec_by_key[k]["eligibility"]["task_f_blocker"] = "HELD_017V_THIRD_REVIEW_REQUIRED"

        extra_meta: Dict[str, Any] = {}
        if cid == "cand_w001_p01_013":
            extra_meta["recovered_012a_adjudication"] = adj_012a.get("cand_w001_p01_013")
            extra_meta["do_not_repeat_012a"] = True
        if cid == "cand_b04_msa_033":
            extra_meta["batch04_provenance_recovery"] = b4_prov_report

        if k not in existing_ht_keys:
            human_third_inv.append({
                "issue_id": f"BAYAN-017V-{cid}",
                "candidate_id": cid,
                "passage_id": pid,
                "target_unit_id": tuid,
                "packet_mode": "THIRD_REVIEW_WITH_PRIOR_017V_DISPOSITION",
                "excluded_accounts": [ind_r.get("stage_2_author"), ind_r.get("adjudicator_role")],
                "excluded_vendor_families": ["Google", "OpenAI"] if cid in ("cand_w001_p01_013", "cand_w001_p02_046") else ["OpenAI", "Historical_Unknown"],
                "held_linguistic_fields": rem_r.get("held_linguistic_fields"),
                "017v_disposition": v["disposition"],
                "reason": v.get("remaining_prerequisite_ar"),
                **extra_meta,
            })
            existing_ht_keys.add(k)

        # Prepare packet item for third-reviewer execution
        src_obj = rec_by_key.get(k) or next((q for q in quar_rows if q.get("candidate_id") == cid), {})
        new_third_review_items.append({
            "issue_id": f"BAYAN-017V-{cid}",
            "candidate_id": cid,
            "passage_id": pid,
            "target_unit_id": tuid,
            "route": "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY",
            "held_linguistic_fields": rem_r.get("held_linguistic_fields"),
            "017v_verdicts": v.get("verdicts"),
            "017v_remaining_prerequisite_ar": v.get("remaining_prerequisite_ar"),
            "017v_independence_and_exposure": ind_r,
            "passage_or_candidate": src_obj.get("passage") or src_obj.get("original_candidate"),
            **extra_meta,
        })
        stats["017v_third_review_merged"] += 1

    # Action 1 & 10: Reconcile all 11 targets against master_closure_ledger.jsonl & empty pending_017v queue
    ledger_by_key = defaultdict(list)
    for row in ledger:
        ledger_by_key[(row.get("passage_id"), row.get("target_unit_id"))].append(row)

    for cid, v in verdicts_17v.items():
        pid = v["passage_id"]
        tuid = v["target_unit_id"]
        k = (pid, tuid)
        matches = ledger_by_key.get(k, [])
        if cid in ("BAYAN-014O-06-25", "BAYAN-014C-P07-04", "cand_b10b_w2_042"):
            new_disp = "RESOLVED_WITH_EVIDENCE"
            ev_txt = f"BAYAN-017V completed: {v['disposition']} (bundle_exposes_competing_labels=true)."
        elif cid == "cand_b10b_w4_012":
            new_disp = "HELD_REPRESENTATION"
            ev_txt = "BAYAN-017V partial revision integrated; التعريض representation hold preserved."
        else:
            new_disp = "HELD_UNRESOLVED_LINGUISTIC"
            ev_txt = f"BAYAN-017V completed review -> third independent reviewer required ({v['disposition']})."

        if matches:
            for row in matches:
                if row.get("source_inventory") == "pending_017v_sol_queue" or row.get("candidate_id") == cid:
                    row["disposition"] = new_disp
                    row["resolution_evidence"] = ev_txt
                    row["017v_verdict_disposition"] = v["disposition"]
                    row["017v_strict_blinding"] = False
        else:
            ledger.append({
                "issue_id": f"BAYAN-ISS-017V-{cid}",
                "source_inventory": "completed_017v_integration",
                "passage_id": pid,
                "target_unit_id": tuid,
                "candidate_id": cid,
                "source_stream": "BAYAN-017V",
                "issue_taxonomy": "COMPLETED_017V_DISPOSITION",
                "disposition": new_disp,
                "017v_verdict_disposition": v["disposition"],
                "017v_strict_blinding": False,
                "resolution_evidence": ev_txt,
            })

    # Write 017V third-review blind & comparison packets
    spec_dir = OUT_DIR / "specialist_packets"
    bf_17v = spec_dir / "spec_job_06_017v_third_review_human_or_third_family_blind.jsonl"
    cf_17v = spec_dir / "spec_job_06_017v_third_review_human_or_third_family_comparison.jsonl"
    write_jsonl(bf_17v, [
        {
            "issue_id": x["issue_id"], "candidate_id": x["candidate_id"],
            "passage_id": x["passage_id"], "target_unit_id": x["target_unit_id"],
            "held_linguistic_fields": x["held_linguistic_fields"],
            "passage_or_candidate": x["passage_or_candidate"],
        } for x in new_third_review_items
    ])
    write_jsonl(cf_17v, new_third_review_items)

    spec_jobs = [
        j for j in json.loads((spec_dir / "specialist_jobs_manifest.json").read_text(encoding="utf-8"))
        if j["job_id"] != "spec_job_06_017v_third_review"
    ]
    spec_jobs.append({
        "job_id": "spec_job_06_017v_third_review",
        "route": "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY",
        "packet_mode": "THIRD_REVIEW_WITH_PRIOR_017V_DISPOSITION",
        "count": len(new_third_review_items),
        "blind_file": bf_17v.name, "blind_sha256": sha256_file(bf_17v),
        "comparison_file": cf_17v.name, "comparison_sha256": sha256_file(cf_17v),
    })
    (spec_dir / "specialist_jobs_manifest.json").write_text(json.dumps(spec_jobs, indent=2) + "\n", encoding="utf-8")

    # Preserve 017V independence_and_exposure_ledger.jsonl & archived completed 017V queue
    shutil.copy2(D17V / "independence_and_exposure_ledger.jsonl", OUT_DIR / "017v_independence_and_exposure_ledger.jsonl")
    write_jsonl(SNAP_DIR / "pending_017v_sol_queue.jsonl", [])
    write_jsonl(OUT_DIR / "completed_017v_dispositions.jsonl", list(verdicts_17v.values()))

    # Regenerate canonical store & exports in SNAP_DIR
    all_records = list(rec_by_key.values())
    canon_passages_by_id: Dict[str, Dict[str, Any]] = {}
    canon_anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    restricted_ext_store: List[Dict[str, Any]] = []
    elig_rows: List[Dict[str, Any]] = []
    for r in all_records:
        er = r["eligibility"]
        elig_rows.append(er)
        if er.get("store_layer") == "restricted_external_research_store":
            restricted_ext_store.append(r)
        else:
            canon_passages_by_id[r["passage_id"]] = r["passage"]
            canon_anns_by_key[(r["passage_id"], r["target_unit_id"])] = r["annotation"]

    canon_passages = list(canon_passages_by_id.values())
    canon_anns = list(canon_anns_by_key.values())
    write_jsonl(SNAP_DIR / "passages.jsonl", canon_passages)
    write_jsonl(SNAP_DIR / "annotations.jsonl", canon_anns)
    write_jsonl(SNAP_DIR / "restricted_external_research_store.jsonl", restricted_ext_store)
    write_jsonl(SNAP_DIR / "quarantined.jsonl", quar_rows)
    write_jsonl(SNAP_DIR / "bayan_complete.jsonl", all_records)
    write_jsonl(SNAP_DIR / "task_specific_eligibility_manifest.jsonl", elig_rows)
    write_jsonl(OUT_DIR / "master_closure_ledger.jsonl", ledger)
    write_jsonl(OUT_DIR / "remaining_human_or_third_family_inventory.jsonl", human_third_inv)
    write_jsonl(OUT_DIR / "architecture_limitation_register.jsonl", arch_reg)

    reviewer_bundle = [
        {
            "bundle_version": "bayan-reviewer-bundle/v1",
            "store_layer": r["store_layer"],
            "passage": r["passage"],
            "annotation": r["annotation"],
            "component_display_representations": r["component_display_representations"],
            "arabic_interpretation_sidecar": r["arabic_interpretation_sidecar"],
            "protected_eval_revision": r["protected_eval_revision"],
            "eligibility": r["eligibility"],
            "documentary_rights": r.get("documentary_rights"),
        }
        for r in all_records if r.get("arabic_interpretation_sidecar") is not None
    ]
    write_jsonl(SNAP_DIR / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle)

    store_report = validate_store(
        passages_path=SNAP_DIR / "passages.jsonl",
        annotations_path=SNAP_DIR / "annotations.jsonl",
        lexicon_path=SNAP_DIR / "frozen_urfiyya_lexicon.json",
    )

    elig_by_ann = {e["annotation_id"]: e for e in elig_rows}
    compiled_dict = {
        "passages": [PassageRecord.model_validate(p) for p in canon_passages],
        "annotations": [UnitAnnotationRecord.model_validate(a) for a in canon_anns],
        "sidecars": [],
    }
    pseudo_cands = [
        {
            "candidate_id": elig_by_ann[a["annotation_id"]].get("candidate_id") or a["annotation_id"],
            "source": {
                "doc_work_id": canon_passages_by_id[a["passage_id"]]["doc_work_id"],
                "author_id": canon_passages_by_id[a["passage_id"]].get("author_id"),
                "split_cluster_id": canon_passages_by_id[a["passage_id"]].get("split_cluster_id"),
                "stream_pool": canon_passages_by_id[a["passage_id"]].get("stream_pool"),
                "license_tier": canon_passages_by_id[a["passage_id"]].get("license_tier"),
                "license_spdx": canon_passages_by_id[a["passage_id"]].get("license_spdx"),
                "source_provenance": canon_passages_by_id[a["passage_id"]].get("source_provenance"),
                "text_register": canon_passages_by_id[a["passage_id"]]["text_register"],
            },
            "units": canon_passages_by_id[a["passage_id"]]["units"],
            "target_unit_id": a["target_unit_id"],
            "review_status": "APPROVED",
        }
        for a in canon_anns
    ]
    leakage_info = analyze_duplicates_and_leakage(pseudo_cands, [], repo_root=REPO_ROOT)
    per_cand_meta = {c["candidate_id"]: {"review_status": "APPROVED", "commercial_release_eligible": False} for c in pseudo_cands}
    holdout_pids = {e["passage_id"] for e in elig_rows if e.get("experimental_partition") == "test_provisional"}
    dev_pids = {e["passage_id"] for e in elig_rows if e.get("experimental_partition") == "dev"}
    build_experimental_exports(
        compiled=compiled_dict,
        leakage_info=leakage_info,
        per_candidate_meta=per_cand_meta,
        test_approved_cids={c["candidate_id"] for c in pseudo_cands},
        out_dir=SNAP_DIR,
        isolate_holdout_from_cv=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=dev_pids,
    )

    exports_dir = SNAP_DIR / "exports"
    elig_train_dir = exports_dir / "eligible_train"
    elig_eval_dir = exports_dir / "eligible_eval"
    for fname in (
        "task1_figurative_vs_literal.jsonl",
        "task2_rhetorical_family_multilabel.jsonl",
        "task3_typed_locus_extraction.jsonl",
        "task4_explicit_surface_components.jsonl",
        "task5_implicit_conceptual_components.jsonl",
    ):
        rows = load_jsonl(exports_dir / fname)
        write_jsonl(elig_train_dir / fname, [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_training_eligible")])
        write_jsonl(elig_eval_dir / fname, [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_eval_eligible")])

    tf_can, tf_res, tf_comb, tf_diag = [], [], [], []
    for r in all_records:
        sc = r.get("arabic_interpretation_sidecar")
        if not sc:
            continue
        er = r["eligibility"]
        view = _build_task_f_views_023a(
            r["passage"], r["annotation"], sc,
            partition=er["experimental_partition"],
            disposition=er["task_f_disposition"],
            commercial_release_eligible=er["commercial_release_eligible"],
            admission_pool=er["admission_pool"],
            task_f_training_eligible=er["task_f_training_eligible"],
        )
        view["store_layer"] = er["store_layer"]
        view["audited_usage_scope"] = er.get("audited_usage_scope")
        if er.get("task_f_diagnostic_usable"):
            tf_diag.append(view)
        if er.get("task_f_training_eligible") is True:
            tf_comb.append(view)
            (tf_can if er["store_layer"] == "canonical_store" else tf_res).append(view)

    tf_dir = exports_dir / "task_f"
    write_jsonl(tf_dir / "task_f_canonical_training_export.jsonl", tf_can)
    write_jsonl(tf_dir / "task_f_restricted_external_research_export.jsonl", tf_res)
    write_jsonl(tf_dir / "task_f_training_eligible_export.jsonl", tf_comb)
    write_jsonl(tf_dir / "task_f_diagnostic_export.jsonl", tf_diag)

    # Update final_validation_summary.json and zip
    summary = json.loads((OUT_DIR / "final_validation_summary.json").read_text(encoding="utf-8"))
    summary["generated_utc"] = now_utc
    summary["store_validation_issues"] = len(vars(store_report).get("issues", []))
    summary["counts"] = {
        "bayan_complete_records": len(all_records),
        "canonical_passages": len(canon_passages),
        "canonical_annotations": len(canon_anns),
        "restricted_external_research_store": len(restricted_ext_store),
        "remaining_held_external_records": len(rem_held),
        "task_f_canonical_training_count": len(tf_can),
        "task_f_restricted_external_research_count": len(tf_res),
        "task_f_combined_internal_training_count": len(tf_comb),
        "task_f_diagnostic_usable": len(tf_diag),
        "commercial_release_eligible_count": sum(1 for e in elig_rows if e.get("commercial_release_eligible")),
    }
    summary["017v_integration"] = {
        "targets_reconciled": len(verdicts_17v),
        "integrated_revised": sorted(integrated_cids),
        "retained_017j": "BAYAN-014O-06-25",
        "partial_representation_hold": "cand_b10b_w4_012",
        "third_review_cases_merged": len(third_review_cids),
        "pending_017v_queue_remaining": 0,
        "strict_blinding_claimed": False,
    }
    summary["specialist_packets"]["total_including_017v_third_review"] = sum(j["count"] for j in spec_jobs)
    summary["specialist_packets"]["human_or_third_family_count"] = len(human_third_inv)
    summary["master_closure_ledger_dispositions"] = dict(Counter(r["disposition"] for r in ledger))

    zip_path = OUT_DIR / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(SNAP_DIR.rglob("*")):
            if fpath.is_file():
                zf.write(fpath, arcname=f"{DATASET_VERSION}/{fpath.relative_to(SNAP_DIR)}")

    summary["archive_size_bytes"] = zip_path.stat().st_size
    summary["archive_sha256"] = sha256_file(zip_path)
    (OUT_DIR / "final_validation_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_017v_integration(), indent=2))
