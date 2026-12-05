#!/usr/bin/env python3
"""BAYAN-025A Phase 4: Specialist Packets, 60-Target Blind QA Audit, Documentary Mapping, and rc1-r3-candidate."""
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
from run_bayan_019a_consolidation import DISP_EVAL_PROTECTED  # noqa: E402
from run_bayan_019e_delta import _load_jsonl_skip_comments  # noqa: E402
from run_bayan_023a_consolidation import _build_task_f_views_023a  # noqa: E402
from run_bayan_023c_reconciliation import (  # noqa: E402
    DOC_ONLY_FIELDS,
    _build_full_provenance_index,
    _build_two_competing_analyses,
    _resolve_exclusions,
)

DATASET_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r3-candidate"
BASE_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r2"

SCRATCH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
RC1_R2_DIR = SCRATCH / "output/BAYAN-023C/BAYAN_internal_enriched_v0.9.0-rc1-r2"
INCOMING_DIR = SCRATCH / "incoming"
LEDGERS_DIR = SCRATCH / "ledgers"
OUT_DIR = SCRATCH / "output/BAYAN-025A"
WORK_DIR = OUT_DIR / "_work"


def _map_to_vendor_families(excl_list: List[str]) -> Tuple[Set[str], str]:
    """Map worker aliases (Neon, Sol, etc.) to vendor families (Google, OpenAI) and determine route."""
    vendors: Set[str] = set()
    has_unknown_hist = False
    for e in excl_list:
        el = e.lower()
        if "neon" in el or "gemini" in el:
            vendors.add("Google")
        elif "sol" in el or "gpt" in el or "openai" in el:
            vendors.add("OpenAI")
        else:
            has_unknown_hist = True
    if "Google" in vendors and "OpenAI" in vendors:
        route = "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY"
    elif "Google" in vendors and not has_unknown_hist:
        route = "ROUTE_OPENAI_SOL"
    elif "OpenAI" in vendors and not has_unknown_hist:
        route = "ROUTE_GOOGLE_NEON"
    else:
        route = "ROUTE_HUMAN_OR_THIRD_INDEPENDENT_FAMILY"
    return vendors, route


def run_phase4() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    snap_dir = OUT_DIR / DATASET_VERSION
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)

    prov_idx = _build_full_provenance_index(INCOMING_DIR, LEDGERS_DIR)
    records = load_jsonl(WORK_DIR / "bayan_complete_phase3.jsonl")
    prot_revs = load_jsonl(WORK_DIR / "protected_eval_maintenance_revisions_phase2.jsonl")
    ledger = load_jsonl(OUT_DIR / "master_closure_ledger.jsonl")
    pend_017v = _load_jsonl_skip_comments(RC1_R2_DIR / "pending_017v_sol_queue.jsonl")
    pend_keys = {(p.get("passage_id"), p.get("target_unit_id")) for p in pend_017v}

    orig_020 = {}
    for i in range(18):
        a = f"020{chr(65+i)}"
        for c in load_jsonl(INCOMING_DIR / a / "enriched_all_candidates.jsonl"):
            orig_020[(c["candidate_id"], c["target_unit_id"])] = c
            orig_020[(c.get("passage_id") or "", c["target_unit_id"])] = c

    # 1. Build independent specialist packets (blind + comparison) for genuine linguistic disputes
    rec_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in records}
    spec_items: List[Dict[str, Any]] = []
    seen_spec: Set[Tuple[str, str]] = set()

    for row in ledger:
        if row.get("issue_taxonomy") != "SUBSTANTIVE_LINGUISTIC_DISPUTE":
            continue
        if row.get("disposition") in ("RESOLVED_WITH_EVIDENCE", "DUPLICATE_SUPERSEDED_WITH_LINK", "HELD_PENDING_DOCUMENTARY"):
            continue
        key = (row["passage_id"], row["target_unit_id"])
        if key in pend_keys or key in seen_spec or key not in rec_by_key:
            continue
        u_fields = [f for f in (row.get("affected_fields") or []) if f not in DOC_ONLY_FIELDS]
        seen_spec.add(key)
        u_rec = rec_by_key[key]
        cid = row.get("candidate_id") or u_rec.get("candidate_id") or ""
        mf, excl = _resolve_exclusions(prov_idx, cid=cid, pid=key[0], src_stream=row.get("source_stream") or "", wave=u_rec["eligibility"].get("wave") or "")
        vendors, route = _map_to_vendor_families(excl)
        orig_c = orig_020.get((cid, key[1]))
        competing = _build_two_competing_analyses(u_rec, orig_c, " | ".join(row.get("reasons") or []))

        spec_items.append({
            "issue_id": row["issue_id"],
            "candidate_id": cid,
            "passage_id": key[0],
            "target_unit_id": key[1],
            "canonical_annotation_id": u_rec["annotation_id"],
            "route": route,
            "excluded_accounts": excl,
            "excluded_vendor_families": sorted(vendors),
            "disputed_fields": u_fields or ["interpretations"],
            "passage": u_rec["passage"],
            "competing_analyses": competing,
            "sidecar_excerpt": (u_rec.get("arabic_interpretation_sidecar") or {}).get("passage_interpretation"),
            "reasons": row.get("reasons") or [],
        })
        row["assigned_route"] = route

    # Chunk into jobs of 20 targets per job with separate blind & comparison files
    spec_dir = OUT_DIR / "specialist_packets"
    spec_dir.mkdir(parents=True, exist_ok=True)
    by_route: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for it in spec_items:
        by_route[it["route"]].append(it)

    job_manifest: List[Dict[str, Any]] = []
    job_idx = 0
    for route, items in sorted(by_route.items()):
        for start in range(0, len(items), 20):
            job_idx += 1
            chunk = items[start : start + 20]
            jname = f"job_{job_idx:02d}_{route.lower()}"
            blind_rows = [
                {
                    "issue_id": x["issue_id"],
                    "candidate_id": x["candidate_id"],
                    "passage_id": x["passage_id"],
                    "target_unit_id": x["target_unit_id"],
                    "passage": x["passage"],
                    "disputed_fields": x["disputed_fields"],
                }
                for x in chunk
            ]
            comp_rows = chunk
            bf = spec_dir / f"{jname}_blind.jsonl"
            cf = spec_dir / f"{jname}_comparison.jsonl"
            write_jsonl(bf, blind_rows)
            write_jsonl(cf, comp_rows)
            job_manifest.append({
                "job_id": jname,
                "route": route,
                "count": len(chunk),
                "blind_file": bf.name,
                "blind_sha256": sha256_file(bf),
                "comparison_file": cf.name,
                "comparison_sha256": sha256_file(cf),
            })

    (spec_dir / "specialist_jobs_manifest.json").write_text(json.dumps(job_manifest, indent=2) + "\n", encoding="utf-8")

    # Protected eval validation packets for changed/disputed proposals
    prot_dir = OUT_DIR / "protected_eval_packets"
    prot_dir.mkdir(parents=True, exist_ok=True)
    prot_delta_rep = json.loads((OUT_DIR / "protected_eval_delta_report.json").read_text(encoding="utf-8"))
    changed_keys = {(d["passage_id"], d["target_unit_id"]): d for d in prot_delta_rep["deltas"] if d["delta_kind"] != "SEMANTICS_PRESERVING_OR_COMPONENT_REFINEMENT"}
    prot_blind = []
    prot_comp = []
    for pr in prot_revs:
        k = (pr["passage_id"], pr["target_unit_id"])
        if k in changed_keys and k in rec_by_key:
            u_rec = rec_by_key[k]
            prot_blind.append({"passage_id": k[0], "target_unit_id": k[1], "candidate_id": pr["candidate_id"], "passage": u_rec["passage"]})
            prot_comp.append({"passage_id": k[0], "target_unit_id": k[1], "candidate_id": pr["candidate_id"], "delta": changed_keys[k], "original_annotation": u_rec["annotation"], "proposed_annotation": pr.get("proposed_annotation")})
    write_jsonl(prot_dir / "prot_changed_blind.jsonl", prot_blind)
    write_jsonl(prot_dir / "prot_changed_comparison.jsonl", prot_comp)

    # 2. Quality Assurance: Deterministic 60-target stratified blind audit packet
    rng = random.Random(20250501)
    clean_pool = [
        r for r in records
        if r["eligibility"].get("task_f_training_eligible") is True
        and r["eligibility"].get("tasks_1_to_5_training_eligible") is True
    ]
    strata: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in clean_pool:
        ann = r["annotation"]
        fams = sorted({(an.get("frame") or {}).get("frame_type") for it in (ann.get("interpretations") or []) for loc in (it.get("loci") or []) for an in (loc.get("analyses") or []) if (an.get("frame") or {}).get("frame_type")})
        fam_key = fams[0] if fams else "LITERAL_NEGATIVE"
        tier_key = "INDEP" if r["eligibility"].get("task_f_disposition") == "INDEPENDENTLY_REVIEWED_SILVER" else "SILVER"
        strata[(fam_key, tier_key)].append(r)

    sampled_60: List[Dict[str, Any]] = []
    # Sample proportionally across strata up to 60
    all_strata = sorted(strata.keys())
    per_stratum = max(1, 60 // max(1, len(all_strata)))
    used_keys: Set[Tuple[str, str]] = set()
    for sk in all_strata:
        pool_s = sorted(strata[sk], key=lambda x: (x["passage_id"], x["target_unit_id"]))
        rng.shuffle(pool_s)
        for item in pool_s[:per_stratum]:
            k = (item["passage_id"], item["target_unit_id"])
            if k not in used_keys and len(sampled_60) < 60:
                used_keys.add(k)
                sampled_60.append({"stratum": f"{sk[0]}|{sk[1]}", "record": item})
    if len(sampled_60) < 60:
        rem = [r for r in sorted(clean_pool, key=lambda x: (x["passage_id"], x["target_unit_id"])) if (r["passage_id"], r["target_unit_id"]) not in used_keys]
        rng.shuffle(rem)
        for item in rem[: 60 - len(sampled_60)]:
            sampled_60.append({"stratum": "RANDOM_FILL", "record": item})

    audit_blind = [
        {"audit_index": i + 1, "stratum": x["stratum"], "passage_id": x["record"]["passage_id"], "target_unit_id": x["record"]["target_unit_id"], "passage": x["record"]["passage"]}
        for i, x in enumerate(sampled_60)
    ]
    audit_comp = [
        {"audit_index": i + 1, "stratum": x["stratum"], "passage_id": x["record"]["passage_id"], "target_unit_id": x["record"]["target_unit_id"], "annotation": x["record"]["annotation"], "arabic_interpretation_sidecar": x["record"].get("arabic_interpretation_sidecar"), "eligibility": x["record"]["eligibility"]}
        for i, x in enumerate(sampled_60)
    ]
    write_jsonl(OUT_DIR / "audit_60_blind.jsonl", audit_blind)
    write_jsonl(OUT_DIR / "audit_60_comparison.jsonl", audit_comp)
    (OUT_DIR / "audit_60_protocol.md").write_text(
        "# BAYAN-025A Stratified 60-Target Blind QA Audit Protocol\n\n"
        "- **Seed**: `20250501` (deterministic, reproducible).\n"
        "- **Sample Size**: 60 clean training-eligible targets stratified across rhetorical family and silver quality tier.\n"
        "- **Workflow**:\n"
        "  1. Assign `audit_60_blind.jsonl` to an independent reviewer (save preliminary blind judgment first).\n"
        "  2. Compare against `audit_60_comparison.jsonl` checking Arabic meaning, loci, explicit/implicit components, and source fidelity.\n"
        "  3. Escalate ONLY if a systemic defect class is observed.\n",
        encoding="utf-8",
    )

    # 3. Remaining documentary mapping for 025B
    doc_map_rows = [
        {
            "passage_id": r["passage_id"],
            "target_unit_id": r["target_unit_id"],
            "candidate_id": r.get("candidate_id"),
            "store_layer": r["eligibility"].get("store_layer"),
            "license_tier": r["passage"].get("license_tier"),
            "license_spdx": r["passage"].get("license_spdx"),
            "commercial_release_eligible": r["eligibility"].get("commercial_release_eligible"),
            "wave": r["eligibility"].get("wave"),
        }
        for r in records
        if r["eligibility"].get("store_layer") == "restricted_external_research_store" or not r["eligibility"].get("commercial_release_eligible")
    ]
    write_jsonl(OUT_DIR / "remaining_documentary_mapping.jsonl", doc_map_rows)

    # 4. Build closure candidate snapshot v0.9.0-rc1-r3-candidate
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
    shutil.copy2(RC1_R2_DIR / "quarantined.jsonl", snap_dir / "quarantined.jsonl")
    shutil.copy2(RC1_R2_DIR / "held_external_records.jsonl", snap_dir / "held_external_records.jsonl")
    shutil.copy2(RC1_R2_DIR / "incoming_identity_reconciliation_ledger.jsonl", snap_dir / "incoming_identity_reconciliation_ledger.jsonl")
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
        }
        for r in records if r.get("arabic_interpretation_sidecar") is not None
    ]
    write_jsonl(snap_dir / "bayan_complete.jsonl", records)
    write_jsonl(snap_dir / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle)
    write_jsonl(snap_dir / "task_specific_eligibility_manifest.jsonl", elig_rows)
    write_jsonl(OUT_DIR / "master_closure_ledger.jsonl", ledger)

    # Issue reconciliation summary
    recon_summary = {
        "assignment_id": "BAYAN-025A",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "total_ledger_entries": len(ledger),
        "unique_targets_in_ledger": len({(r["passage_id"], r["target_unit_id"]) for r in ledger if r.get("passage_id")}),
        "dispositions": dict(Counter(r["disposition"] for r in ledger)),
        "specialist_packets_count": len(spec_items),
        "specialist_routes": {k: len(v) for k, v in by_route.items()},
        "protected_changed_validation_packets": len(prot_blind),
        "qa_audit_60_count": len(audit_blind),
        "remaining_documentary_mapping_count": len(doc_map_rows),
        "store_validation_issues": len(vars(store_report).get("issues", [])),
        "counts": {
            "bayan_complete_records": len(records),
            "canonical_passages": len(canon_passages),
            "canonical_annotations": len(canon_anns),
            "restricted_external_research_store": len(restricted_ext_store),
            "task_f_canonical_training_count": len(tf_can),
            "task_f_restricted_external_research_count": len(tf_res),
            "task_f_combined_internal_training_count": len(tf_comb),
            "task_f_diagnostic_usable": len(tf_diag),
        },
    }
    (OUT_DIR / "issue_reconciliation_summary.json").write_text(json.dumps(recon_summary, indent=2) + "\n", encoding="utf-8")

    # Zip candidate archive & SHA256SUMS
    zip_path = OUT_DIR / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(snap_dir.rglob("*")):
            if fpath.is_file():
                zf.write(fpath, arcname=f"{DATASET_VERSION}/{fpath.relative_to(snap_dir)}")

    sha_lines = [f"{sha256_file(fpath)}  {fpath.relative_to(OUT_DIR)}" for fpath in sorted(OUT_DIR.rglob("*")) if fpath.is_file() and "_work" not in fpath.parts and fpath.name != "SHA256SUMS.sha256"]
    (OUT_DIR / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    ckpt = {
        "assignment_id": "BAYAN-025A",
        "phase": "PHASE_4_PACKETS_AND_CANDIDATE_SNAPSHOT",
        "generated_utc": now_utc,
        "archive_name": zip_path.name,
        "archive_size_bytes": zip_path.stat().st_size,
        "archive_sha256": sha256_file(zip_path),
        "summary": recon_summary,
    }
    (OUT_DIR / "phase4_packets_checkpoint.json").write_text(json.dumps(ckpt, indent=2) + "\n", encoding="utf-8")
    return ckpt


if __name__ == "__main__":
    print(json.dumps(run_phase4(), indent=2))
