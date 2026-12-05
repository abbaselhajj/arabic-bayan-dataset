#!/usr/bin/env python3
"""BAYAN-025D Phase 2: Repaired Specialist Packets, Protected Validation Packages, Independence-Routed 60 QA Audit, and Final Candidate Snapshot."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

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
from run_bayan_019a_consolidation import DISP_EVAL_PROTECTED, _cand_pid  # noqa: E402
from run_bayan_019e_delta import _load_jsonl_skip_comments  # noqa: E402
from run_bayan_023a_consolidation import _build_task_f_views_023a  # noqa: E402
from run_bayan_023c_reconciliation import (  # noqa: E402
    DOC_ONLY_FIELDS,
    _build_full_provenance_index,
    _resolve_exclusions,
)

DATASET_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r3"
BASE_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r2"

SCRATCH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
R3_CAND_DIR = SCRATCH / "output/BAYAN-025A/BAYAN_internal_enriched_v0.9.0-rc1-r3-candidate"
OUT_025A = SCRATCH / "output/BAYAN-025A"
INCOMING_DIR = SCRATCH / "incoming"
HIST_DIR = SCRATCH / "hist"
LEDGERS_DIR = SCRATCH / "ledgers"
OUT_DIR = SCRATCH / "output/BAYAN-025D"
WORK_DIR = OUT_DIR / "_work"


def _vendor_route(excl_list: List[str]) -> Tuple[Set[str], str]:
    """Map worker aliases to actual vendor families (Google, OpenAI) and determine independent route.
    Never treats Neon and Hydrogen as independent vendor families.
    """
    vendors: Set[str] = set()
    has_unknown_hist = False
    for e in excl_list:
        el = e.lower()
        if any(tok in el for tok in ("neon", "gemini", "hydrogen")):
            vendors.add("Google")
        elif any(tok in el for tok in ("sol", "gpt", "openai")):
            vendors.add("OpenAI")
        else:
            has_unknown_hist = True

    if "Google" in vendors and "OpenAI" in vendors:
        return vendors, "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY"
    if has_unknown_hist:
        return vendors, "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY"
    if "Google" in vendors:
        return vendors, "ROUTE_OPENAI_SOL"
    if "OpenAI" in vendors:
        return vendors, "ROUTE_GOOGLE_NEON"
    return vendors, "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY"


def _recover_real_analyses(u_rec: Dict[str, Any], hist_cand: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], str]:
    """Recover actual historical analyses without inventing diagnostic-summary pseudo-analyses."""
    analyses: List[Dict[str, Any]] = []
    ann = u_rec.get("annotation") or {}
    ann_its = ann.get("interpretations") or []
    hist_its = (hist_cand or {}).get("interpretations") or []

    if len(ann_its) >= 2:
        analyses.append({"source": "canonical_reading_1", "interpretations": [ann_its[0]]})
        analyses.append({"source": "canonical_reading_2", "interpretations": [ann_its[1]]})
        return analyses, "ADJUDICATION_TWO_ANALYSES"

    if ann_its and hist_its and ann_its != hist_its:
        analyses.append({"source": "canonical_annotation", "interpretations": ann_its})
        analyses.append({"source": f"historical_candidate_{hist_cand.get('candidate_id')}", "interpretations": hist_its})
        return analyses, "ADJUDICATION_TWO_ANALYSES"

    if hist_cand and len(hist_its) >= 2:
        analyses.append({"source": f"historical_reading_1_{hist_cand.get('candidate_id')}", "interpretations": [hist_its[0]]})
        analyses.append({"source": f"historical_reading_2_{hist_cand.get('candidate_id')}", "interpretations": [hist_its[1]]})
        return analyses, "ADJUDICATION_TWO_ANALYSES"

    # Check 2 distinct analyses inside a single locus
    for its in (ann_its, hist_its):
        for loc in (its[0].get("loci") or []) if its else []:
            if len(loc.get("analyses") or []) >= 2:
                analyses.append({"source": "locus_analysis_1", "locus_id": loc.get("locus_id"), "analysis": loc["analyses"][0]})
                analyses.append({"source": "locus_analysis_2", "locus_id": loc.get("locus_id"), "analysis": loc["analyses"][1]})
                return analyses, "ADJUDICATION_TWO_ANALYSES"

    # Single valid analysis (e.g. literal negative dispute or single figurative candidate): do NOT invent a 2nd reading!
    if hist_cand:
        analyses.append({
            "source": f"single_candidate_{hist_cand.get('candidate_id')}",
            "confirmed_literal_negative": hist_cand.get("confirmed_literal_negative"),
            "interpretations": hist_its,
            "hard_negative_cues": hist_cand.get("hard_negative_cues") or [],
        })
    elif ann:
        analyses.append({
            "source": "single_canonical_annotation",
            "confirmed_literal_negative": ann.get("confirmed_literal_negative"),
            "interpretations": ann_its,
        })
    return analyses, "TARGETED_INDEPENDENT_VALIDATION"


def _is_non_substantive_mechanical_reason(reasons: List[str]) -> bool:
    joined = " | ".join(reasons or [])
    if "'ANNOTATOR_INFERRED' vs 'SOURCE_EXPLICIT'" in joined and "DISPUTED" not in joined:
        return True
    if "source.stream_pool" in joined and "DISPUTED" not in joined:
        return True
    return False


def run_phase2() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    snap_dir = OUT_DIR / DATASET_VERSION
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)

    prov_idx = _build_full_provenance_index(INCOMING_DIR, LEDGERS_DIR)
    records = load_jsonl(WORK_DIR / "bayan_complete_phase1.jsonl")
    prot_revs = load_jsonl(WORK_DIR / "protected_eval_maintenance_revisions_phase1.jsonl")
    rem_held = load_jsonl(WORK_DIR / "held_external_records_phase1.jsonl")
    ledger = load_jsonl(OUT_DIR / "master_closure_ledger.jsonl")
    r2_dir = SCRATCH / "output/BAYAN-023C/BAYAN_internal_enriched_v0.9.0-rc1-r2"
    pend_017v = _load_jsonl_skip_comments(r2_dir / "pending_017v_sol_queue.jsonl")
    pend_keys = {(p.get("passage_id"), p.get("target_unit_id")) for p in pend_017v}

    # Load all historical candidates (017W, 018A-F, 020A-R, 021A-F, 022A-E)
    hist_by_cid: Dict[str, Dict[str, Any]] = {}
    hist_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for path in (
        list((HIST_DIR).glob("018*/enriched_all_candidates.jsonl"))
        + [HIST_DIR / "017w/adjudicated_candidates.jsonl"]
        + [INCOMING_DIR / f"020{chr(65+i)}/enriched_all_candidates.jsonl" for i in range(18)]
        + [INCOMING_DIR / f"021{chr(65+i)}/enriched_all_candidates.jsonl" for i in range(6)]
        + [INCOMING_DIR / f"022{chr(65+i)}/independent_candidates.jsonl" for i in range(5)]
    ):
        if path.exists():
            for c in load_jsonl(path):
                hist_by_cid[c["candidate_id"]] = c
                hist_by_key[(_cand_pid(c), c["target_unit_id"])] = c

    rec_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in records}

    # 1. Build Repaired Specialist Packets (Section 3: NO protected eval, NO mechanical/doc, NO pseudo-analyses)
    spec_items: List[Dict[str, Any]] = []
    human_third_inv: List[Dict[str, Any]] = []
    seen_spec: Set[Tuple[str, str]] = set()

    for row in ledger:
        if row.get("issue_taxonomy") != "SUBSTANTIVE_LINGUISTIC_DISPUTE":
            continue
        if row.get("disposition") in ("RESOLVED_WITH_EVIDENCE", "DUPLICATE_SUPERSEDED_WITH_LINK", "HELD_PENDING_DOCUMENTARY", "HELD_REPRESENTATION"):
            continue
        key = (row["passage_id"], row["target_unit_id"])
        if key in pend_keys or key in seen_spec or key not in rec_by_key:
            continue
        u_rec = rec_by_key[key]
        er = u_rec["eligibility"]
        is_eval_prot = (
            er.get("experimental_partition") in ("dev", "test_provisional")
            or er.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED
            or er.get("leakage_group_eval_protected") is True
            or str(row.get("candidate_id", "")).startswith("enr_eval")
        )
        if is_eval_prot:
            # Protected eval items are routed strictly via Section 4 Protected Eval packages
            continue
        if _is_non_substantive_mechanical_reason(row.get("reasons") or []):
            row["disposition"] = "RESOLVED_WITH_EVIDENCE"
            row["resolution_evidence"] = "Non-disputed field_evidence deduplication / mechanical issue removed from specialist routing."
            continue

        u_fields = [f for f in (row.get("affected_fields") or []) if f not in DOC_ONLY_FIELDS]
        seen_spec.add(key)
        cid = row.get("candidate_id") or u_rec.get("candidate_id") or ""
        hist_c = hist_by_cid.get(cid) or hist_by_key.get(key)
        analyses, packet_mode = _recover_real_analyses(u_rec, hist_c)
        mf, excl = _resolve_exclusions(prov_idx, cid=cid, pid=key[0], src_stream=row.get("source_stream") or "", wave=er.get("wave") or "")
        vendors, route = _vendor_route(excl)

        item = {
            "issue_id": row["issue_id"],
            "candidate_id": cid,
            "passage_id": key[0],
            "target_unit_id": key[1],
            "canonical_annotation_id": u_rec["annotation_id"],
            "packet_mode": packet_mode,
            "route": route,
            "model_family_provenance": mf,
            "excluded_accounts": excl,
            "excluded_vendor_families": sorted(vendors),
            "disputed_fields": u_fields or ["interpretations"],
            "passage": u_rec["passage"],
            "competing_analyses": analyses,
            "source_evidence": (hist_c or {}).get("field_evidence") or [],
            "sidecar_excerpt": (u_rec.get("arabic_interpretation_sidecar") or {}).get("passage_interpretation"),
            "reasons": row.get("reasons") or [],
        }
        spec_items.append(item)
        row["assigned_route"] = route
        if route == "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY":
            human_third_inv.append({
                "issue_id": row["issue_id"], "candidate_id": cid, "passage_id": key[0],
                "target_unit_id": key[1], "packet_mode": packet_mode,
                "excluded_accounts": excl, "excluded_vendor_families": sorted(vendors),
                "reason": "Both OpenAI & Google excluded or historical provenance unestablished.",
            })

    spec_dir = OUT_DIR / "specialist_packets"
    if spec_dir.exists():
        shutil.rmtree(spec_dir)
    spec_dir.mkdir(parents=True, exist_ok=True)

    by_route_mode: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for it in spec_items:
        by_route_mode[(it["route"], it["packet_mode"])].append(it)

    spec_jobs: List[Dict[str, Any]] = []
    j_idx = 0
    for (route, mode), items in sorted(by_route_mode.items()):
        for start in range(0, len(items), 20):
            j_idx += 1
            chunk = items[start : start + 20]
            jname = f"spec_job_{j_idx:02d}_{route.lower()}_{mode.lower()}"
            bf = spec_dir / f"{jname}_blind.jsonl"
            cf = spec_dir / f"{jname}_comparison.jsonl"
            write_jsonl(bf, [
                {
                    "issue_id": x["issue_id"], "candidate_id": x["candidate_id"],
                    "passage_id": x["passage_id"], "target_unit_id": x["target_unit_id"],
                    "packet_mode": x["packet_mode"], "passage": x["passage"],
                    "disputed_fields": x["disputed_fields"],
                } for x in chunk
            ])
            write_jsonl(cf, chunk)
            spec_jobs.append({
                "job_id": jname, "route": route, "packet_mode": mode, "count": len(chunk),
                "blind_file": bf.name, "blind_sha256": sha256_file(bf),
                "comparison_file": cf.name, "comparison_sha256": sha256_file(cf),
            })
    (spec_dir / "specialist_jobs_manifest.json").write_text(json.dumps(spec_jobs, indent=2) + "\n", encoding="utf-8")

    # 2. Protected Evaluation Validation Packages (Section 4: ONLY actual substantive deltas + stratified unchanged sample)
    prot_delta_rep = json.loads((OUT_DIR / "protected_eval_delta_report.json").read_text(encoding="utf-8"))
    substantive_deltas = {
        (d["passage_id"], d["target_unit_id"]): d
        for d in prot_delta_rep["deltas"]
        if d["delta_kind"] in ("DETECTION_POLARITY_CHANGE", "FAMILY_OR_SUBTYPE_CHANGE", "LOCUS_COUNT_CHANGE")
    }
    unchanged_compiled = [
        d for d in prot_delta_rep["deltas"]
        if d["delta_kind"] == "SEMANTICS_PRESERVING_OR_COMPONENT_REFINEMENT"
    ]
    rng_prot = random.Random(20250502)
    rng_prot.shuffle(unchanged_compiled)
    unchanged_sample_keys = {(d["passage_id"], d["target_unit_id"]): d for d in unchanged_compiled[:15]}

    prot_dir = OUT_DIR / "protected_eval_packets"
    if prot_dir.exists():
        shutil.rmtree(prot_dir)
    prot_dir.mkdir(parents=True, exist_ok=True)

    prot_by_route: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for pr in prot_revs:
        k = (pr["passage_id"], pr["target_unit_id"])
        delta_info = substantive_deltas.get(k) or unchanged_sample_keys.get(k)
        if not delta_info or k not in rec_by_key:
            continue
        u_rec = rec_by_key[k]
        mf, excl = _resolve_exclusions(prov_idx, cid=pr["candidate_id"], pid=k[0], src_stream=f"PROTECTED_{pr.get('assignment')}", wave="protected_eval")
        vendors, route = _vendor_route(excl)
        prot_by_route[route].append({
            "candidate_id": pr["candidate_id"],
            "passage_id": k[0],
            "target_unit_id": k[1],
            "split": pr.get("split"),
            "delta_kind": delta_info["delta_kind"],
            "route": route,
            "excluded_accounts": excl,
            "excluded_vendor_families": sorted(vendors),
            "passage": u_rec["passage"],
            "original_annotation": u_rec["annotation"],
            "proposed_annotation": pr.get("proposed_annotation"),
        })

    prot_jobs = []
    pj_idx = 0
    for route, items in sorted(prot_by_route.items()):
        for start in range(0, len(items), 20):
            pj_idx += 1
            chunk = items[start : start + 20]
            jname = f"prot_job_{pj_idx:02d}_{route.lower()}"
            bf = prot_dir / f"{jname}_blind.jsonl"
            cf = prot_dir / f"{jname}_comparison.jsonl"
            write_jsonl(bf, [
                {"candidate_id": x["candidate_id"], "passage_id": x["passage_id"], "target_unit_id": x["target_unit_id"], "split": x["split"], "passage": x["passage"]}
                for x in chunk
            ])
            write_jsonl(cf, chunk)
            prot_jobs.append({
                "job_id": jname, "route": route, "count": len(chunk),
                "blind_file": bf.name, "blind_sha256": sha256_file(bf),
                "comparison_file": cf.name, "comparison_sha256": sha256_file(cf),
            })
    (prot_dir / "protected_eval_jobs_manifest.json").write_text(json.dumps(prot_jobs, indent=2) + "\n", encoding="utf-8")

    # 3. Independence-Routed 60-Target Stratified QA Audit (Section 5)
    audit_blind_60 = load_jsonl(OUT_025A / "audit_60_blind.jsonl")
    audit_comp_60 = {r["audit_index"]: r for r in load_jsonl(OUT_025A / "audit_60_comparison.jsonl")}
    audit_dir = OUT_DIR / "audit_60_routed"
    if audit_dir.exists():
        shutil.rmtree(audit_dir)
    audit_dir.mkdir(parents=True, exist_ok=True)

    audit_by_route: Dict[str, List[Tuple[Dict[str, Any], Dict[str, Any]]]] = defaultdict(list)
    for b_row in audit_blind_60:
        c_row = deepcopy(audit_comp_60[b_row["audit_index"]])
        er = c_row["eligibility"]
        cid = er.get("candidate_id") or ""
        pid = b_row["passage_id"]
        mf, excl = _resolve_exclusions(prov_idx, cid=cid, pid=pid, src_stream=er.get("wave") or "", wave=er.get("wave") or "")
        vendors, route = _vendor_route(excl)
        c_row["model_family_provenance"] = mf
        c_row["excluded_accounts"] = excl
        c_row["excluded_vendor_families"] = sorted(vendors)
        c_row["assigned_route"] = route
        audit_by_route[route].append((b_row, c_row))

    audit_jobs = []
    for route, pairs in sorted(audit_by_route.items()):
        jname = f"audit_60_{route.lower()}"
        bf = audit_dir / f"{jname}_blind.jsonl"
        cf = audit_dir / f"{jname}_comparison.jsonl"
        write_jsonl(bf, [p[0] for p in pairs])
        write_jsonl(cf, [p[1] for p in pairs])
        audit_jobs.append({
            "job_id": jname, "route": route, "count": len(pairs),
            "blind_file": bf.name, "blind_sha256": sha256_file(bf),
            "comparison_file": cf.name, "comparison_sha256": sha256_file(cf),
        })
    (audit_dir / "audit_60_jobs_manifest.json").write_text(json.dumps(audit_jobs, indent=2) + "\n", encoding="utf-8")

    # 4. Write Finalized Candidate Snapshot BAYAN_internal_enriched_v0.9.0-rc1-r3
    canon_passages_by_id: Dict[str, Dict[str, Any]] = {}
    canon_anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    restricted_ext_store: List[Dict[str, Any]] = []
    elig_rows: List[Dict[str, Any]] = []

    for r in records:
        er = r["eligibility"]
        elig_rows.append(er)
        if er.get("store_layer") == "restricted_external_research_store":
            restricted_ext_store.append(r)
        else:
            canon_passages_by_id[r["passage_id"]] = r["passage"]
            canon_anns_by_key[(r["passage_id"], r["target_unit_id"])] = r["annotation"]

    canon_passages = list(canon_passages_by_id.values())
    canon_anns = list(canon_anns_by_key.values())
    write_jsonl(snap_dir / "passages.jsonl", canon_passages)
    write_jsonl(snap_dir / "annotations.jsonl", canon_anns)
    write_jsonl(snap_dir / "restricted_external_research_store.jsonl", restricted_ext_store)
    write_jsonl(snap_dir / "protected_eval_maintenance_revisions.jsonl", prot_revs)
    write_jsonl(snap_dir / "held_external_records.jsonl", rem_held)
    shutil.copy2(R3_CAND_DIR / "quarantined.jsonl", snap_dir / "quarantined.jsonl")
    shutil.copy2(R3_CAND_DIR / "incoming_identity_reconciliation_ledger.jsonl", snap_dir / "incoming_identity_reconciliation_ledger.jsonl")
    shutil.copy2(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json", snap_dir / "frozen_urfiyya_lexicon.json")

    store_report = validate_store(
        passages_path=snap_dir / "passages.jsonl",
        annotations_path=snap_dir / "annotations.jsonl",
        lexicon_path=snap_dir / "frozen_urfiyya_lexicon.json",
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
        out_dir=snap_dir,
        isolate_holdout_from_cv=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=dev_pids,
    )

    exports_dir = snap_dir / "exports"
    elig_train_dir = exports_dir / "eligible_train"
    elig_eval_dir = exports_dir / "eligible_eval"
    elig_train_dir.mkdir(parents=True, exist_ok=True)
    elig_eval_dir.mkdir(parents=True, exist_ok=True)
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
    for r in records:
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
    tf_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(tf_dir / "task_f_canonical_training_export.jsonl", tf_can)
    write_jsonl(tf_dir / "task_f_restricted_external_research_export.jsonl", tf_res)
    write_jsonl(tf_dir / "task_f_training_eligible_export.jsonl", tf_comb)
    write_jsonl(tf_dir / "task_f_diagnostic_export.jsonl", tf_diag)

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
        for r in records if r.get("arabic_interpretation_sidecar") is not None
    ]
    write_jsonl(snap_dir / "bayan_complete.jsonl", records)
    write_jsonl(snap_dir / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle)
    write_jsonl(snap_dir / "task_specific_eligibility_manifest.jsonl", elig_rows)
    write_jsonl(OUT_DIR / "master_closure_ledger.jsonl", ledger)
    write_jsonl(OUT_DIR / "remaining_human_or_third_family_inventory.jsonl", human_third_inv)

    # Executable worker launch prompts
    prompt_lines = [
        "# BAYAN-025D Executable Independent Worker Prompts",
        "",
        "## Independence Rules",
        "- `ROUTE_OPENAI_SOL`: Exclude Google/Neon/Gemini/Hydrogen; assign to OpenAI/Sol.",
        "- `ROUTE_GOOGLE_NEON`: Exclude OpenAI/Sol; assign to Google/Neon.",
        "- `ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY`: Both OpenAI & Google excluded or historical vendor unestablished; assign to qualified human/third independent family.",
        "- All jobs MUST save blind preliminary judgment from `*_blind.jsonl` BEFORE opening `*_comparison.jsonl`.",
        "",
        "## Specialist Jobs",
    ]
    for j in spec_jobs:
        prompt_lines.append(f"- **{j['job_id']}** | route=`{j['route']}` | mode=`{j['packet_mode']}` | count={j['count']} | blind=`{j['blind_file']}` (sha256: `{j['blind_sha256']}`)")
    prompt_lines += ["", "## Protected Evaluation Validation Jobs"]
    for j in prot_jobs:
        prompt_lines.append(f"- **{j['job_id']}** | route=`{j['route']}` | count={j['count']} | blind=`{j['blind_file']}` (sha256: `{j['blind_sha256']}`)")
    prompt_lines += ["", "## Stratified 60-Target QA Audit Jobs"]
    for j in audit_jobs:
        prompt_lines.append(f"- **{j['job_id']}** | route=`{j['route']}` | count={j['count']} | blind=`{j['blind_file']}` (sha256: `{j['blind_sha256']}`)")
    (OUT_DIR / "executable_worker_prompts.md").write_text("\n".join(prompt_lines) + "\n", encoding="utf-8")

    summary = {
        "assignment_id": "BAYAN-025D",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "store_validation_issues": len(vars(store_report).get("issues", [])),
        "counts": {
            "bayan_complete_records": len(records),
            "canonical_passages": len(canon_passages),
            "canonical_annotations": len(canon_anns),
            "restricted_external_research_store": len(restricted_ext_store),
            "remaining_held_external_records": len(rem_held),
            "task_f_canonical_training_count": len(tf_can),
            "task_f_restricted_external_research_count": len(tf_res),
            "task_f_combined_internal_training_count": len(tf_comb),
            "task_f_diagnostic_usable": len(tf_diag),
            "commercial_release_eligible_count": sum(1 for e in elig_rows if e.get("commercial_release_eligible")),
        },
        "specialist_packets": {
            "total": len(spec_items),
            "by_route": dict(Counter(x["route"] for x in spec_items)),
            "by_mode": dict(Counter(x["packet_mode"] for x in spec_items)),
            "human_or_third_family_count": len(human_third_inv),
        },
        "protected_eval_packets": {
            "total": sum(j["count"] for j in prot_jobs),
            "by_route": {j["route"]: sum(x["count"] for x in prot_jobs if x["route"] == j["route"]) for j in prot_jobs},
        },
        "audit_60_routed": {j["route"]: j["count"] for j in audit_jobs},
        "master_closure_ledger_dispositions": dict(Counter(r["disposition"] for r in ledger)),
    }
    (OUT_DIR / "final_validation_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    zip_path = OUT_DIR / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(snap_dir.rglob("*")):
            if fpath.is_file():
                zf.write(fpath, arcname=f"{DATASET_VERSION}/{fpath.relative_to(snap_dir)}")

    sha_lines = [
        f"{sha256_file(fpath)}  {fpath.relative_to(OUT_DIR)}"
        for fpath in sorted(OUT_DIR.rglob("*"))
        if fpath.is_file() and "_work" not in fpath.parts and fpath.name != "SHA256SUMS.sha256"
    ]
    (OUT_DIR / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")
    summary["archive_size_bytes"] = zip_path.stat().st_size
    summary["archive_sha256"] = sha256_file(zip_path)
    (OUT_DIR / "final_validation_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_phase2(), indent=2))
