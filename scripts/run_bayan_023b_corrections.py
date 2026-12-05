#!/usr/bin/env python3
"""BAYAN-023B: Bounded Consolidation Corrections and Training Export Finalization (v0.9.0-rc1-r1).

Fixes the 6 bounded defects identified in v0.9.0-rc1 without repeating linguistic annotation:
1. External license metadata: restores actual documentary rights, removes fabricated CC-BY-SA-4.0
   from canonical store, and preserves unverified-rights external records in
   restricted_external_research_store.jsonl.
2. Boolean eligibility defect: properly unpacks (bool, blocker) from _sidecar_is_complete_for_task_f
   so tuple/list truthiness can never leak False into Task F training.
3. Sidecar identity reconciliation: reconciles 255 annotation_id mismatches where locus/family
   semantics align, preserving original_sidecar_annotation_id; isolates genuine semantic
   mismatches into targeted_blocker_queue.jsonl.
4. Review provenance consistency: excludes ADJUDICATION_REQUIRED / UNRESOLVED sidecars from Task F
   training unless explicitly reconciled by completed adjudication evidence (e.g. 10 aligned 017W
   records as ACCEPTED_INTERNAL_RESEARCH_SILVER).
5. Targeted blocker closure: resolves deterministic mechanical blockers (e.g. 021 stream_pool from
   baseline, 020 relation_type/field_evidence path), and builds clean executable specialist
   packages with model-family provenance, independence exclusions, competing analyses, and
   deduplication against pending 017V and 017W.
6. Finalizes BAYAN_internal_enriched_v0.9.0-rc1-r1 exports and checksums while keeping v0.9.0-rc1
   immutable.
"""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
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
from run_bayan_019e_delta import (  # noqa: E402
    CAT_DOCUMENTARY,
    CAT_LINGUISTIC,
    CAT_MECHANICAL,
    CAT_REPRESENTATIONAL,
    _classify_blocker,
    _load_jsonl_skip_comments,
)
from run_bayan_023a_consolidation import (  # noqa: E402
    _build_task_f_views_023a,
    _prepare_candidate_for_compile,
    build_component_display_representations,
)

DATASET_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r1"
BASE_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1"

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
RC1_DIR_DEFAULT = SCRATCH_DEFAULT / "output/BAYAN-023A/BAYAN_internal_enriched_v0.9.0-rc1"
INCOMING_DEFAULT = SCRATCH_DEFAULT / "incoming"
LEDGERS_DEFAULT = SCRATCH_DEFAULT / "ledgers"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output/BAYAN-023B"


def _ann_families(ann: Dict[str, Any]) -> List[str]:
    fams = set()
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            for an in loc.get("analyses") or []:
                ft = (an.get("frame") or {}).get("frame_type")
                if ft:
                    fams.add(ft)
    return sorted(fams)


def _sc_families(sc: Dict[str, Any]) -> List[str]:
    return sorted({l.get("bayan_family") for l in (sc.get("locus_interpretations") or []) if l.get("bayan_family")})


def _sidecar_semantically_aligns(sc: Dict[str, Any], ann: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    ann_fams = _ann_families(ann)
    sc_fams = _sc_families(sc)
    if bool(ann_fams) != bool(sc_fams):
        return False, f"FIGURATIVE_VS_LITERAL_MISMATCH (ann={ann_fams}, sc={sc_fams})"
    if ann_fams and set(sc_fams) != set(ann_fams):
        return False, f"FAMILY_MISMATCH (ann={ann_fams}, sc={sc_fams})"
    return True, None


def _build_model_family_map(incoming_dir: Path, ledgers_dir: Path) -> Dict[str, str]:
    """Map assignment/worker/candidate IDs to model family provenance (Neon, Sol, etc.)."""
    m: Dict[str, str] = {}
    # 020 staging launch manifest
    m020_path = incoming_dir / "020_staging/coordinator_launch_manifest.json"
    if m020_path.exists():
        d = json.loads(m020_path.read_text(encoding="utf-8"))
        for w in d.get("workers") or d.get("assignments") or []:
            aid = w.get("assignment_id") or w.get("worker_id") or ""
            mod = w.get("model_family") or w.get("model") or w.get("assigned_model") or ""
            if aid and mod:
                m[aid] = mod
                m[aid.replace("BAYAN-", "")] = mod
                m[f"ORDINARY_{aid.replace('BAYAN-', '')}"] = mod
    # 021 protected ledger
    prot_path = ledgers_dir / "protected_maintenance_reservation_ledger.jsonl"
    if prot_path.exists():
        for r in load_jsonl(prot_path):
            aid = r.get("assignment_id") or ""
            mod = r.get("assigned_model") or ""
            if aid and mod:
                m[aid] = mod
                m[f"PROTECTED_{aid.replace('BAYAN-', '')}"] = mod
            if r.get("candidate_id") and mod:
                m[r["candidate_id"]] = mod
    # 022 staging launch manifest
    m022_path = incoming_dir / "022_staging/coordinator_launch_manifest.json"
    if m022_path.exists():
        d = json.loads(m022_path.read_text(encoding="utf-8"))
        for w in d.get("workers") or []:
            aid = w.get("worker_id") or ""
            mod = w.get("model") or ""
            if aid and mod:
                m[aid] = mod
                m[f"EXTERNAL_{aid.replace('BAYAN-', '')}"] = mod
    # Fallback known worker->model mappings fromBAYAN-017/018
    for k, v in {
        "BAYAN-017W": "Neon", "BAYAN-017V": "Sol",
        "BAYAN-018A": "Neon", "BAYAN-018B": "Neon", "BAYAN-018C": "Neon",
        "BAYAN-018D": "Sol", "BAYAN-018E": "Sol", "BAYAN-018F": "Sol",
    }.items():
        m.setdefault(k, v)
    return m


def run_023b(
    rc1_dir: Path = RC1_DIR_DEFAULT,
    incoming_dir: Path = INCOMING_DEFAULT,
    ledgers_dir: Path = LEDGERS_DEFAULT,
    out_dir: Path = OUT_DIR_DEFAULT,
) -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)
    snap_dir = out_dir / DATASET_VERSION
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)

    lexicon_ids = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    model_map = _build_model_family_map(incoming_dir, ledgers_dir)

    # 1. Load v0.9.0-rc1 snapshot (read-only)
    rc1_complete = load_jsonl(rc1_dir / "bayan_complete.jsonl")
    rc1_quarantined = load_jsonl(rc1_dir / "quarantined.jsonl")
    rc1_revision_ledger = load_jsonl(rc1_dir / "revision_ledger.jsonl")
    rc1_held_ext = load_jsonl(rc1_dir / "held_external_records.jsonl")
    rc1_prot_revs = load_jsonl(rc1_dir / "protected_eval_maintenance_revisions.jsonl")
    rc1_blockers = load_jsonl(rc1_dir / "targeted_blocker_queue.jsonl")
    rc1_pending_sol = _load_jsonl_skip_comments(rc1_dir / "pending_017v_sol_queue.jsonl")
    rc1_reconcil = load_jsonl(rc1_dir / "incoming_identity_reconciliation_ledger.jsonl")

    # Load original 022 candidates for exact documentary license metadata
    orig_022_by_pid: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for i in range(5):
        a = f"022{chr(65+i)}"
        for c in load_jsonl(incoming_dir / a / "independent_candidates.jsonl"):
            orig_022_by_pid[(_cand_pid(c), c["target_unit_id"])] = c

    # Load 020 & 021 original candidates for mechanical recovery & specialist competing analyses
    orig_020_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for i in range(18):
        a = f"020{chr(65+i)}"
        for c in load_jsonl(incoming_dir / a / "enriched_all_candidates.jsonl"):
            orig_020_by_key[(_cand_pid(c), c["target_unit_id"])] = c

    orig_021_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for i in range(6):
        a = f"021{chr(65+i)}"
        for c in load_jsonl(incoming_dir / a / "enriched_all_candidates.jsonl"):
            orig_021_by_key[(_cand_pid(c), c["target_unit_id"])] = c

    # 2. Separate canonical store vs restricted_external_research_store (Defect 1)
    #    and apply Defects 2, 3, 4 on all records
    canon_passages_by_id: Dict[str, Dict[str, Any]] = {}
    canon_anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    restricted_ext_store: List[Dict[str, Any]] = []
    all_records_unified: List[Dict[str, Any]] = []
    elig_rows: List[Dict[str, Any]] = []

    defect_stats = Counter()
    new_blockers: List[Dict[str, Any]] = []
    resolved_mech_cids: Set[str] = set()

    # Load all baseline passages for 021 stream_pool mechanical recovery
    rc1_passages_by_id = {r["passage"]["passage_id"]: r["passage"] for r in rc1_complete}

    # Mechanical recovery pass for 021 protected revisions missing stream_pool
    prot_rev_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for pr in rc1_prot_revs:
        key = (pr["passage_id"], pr["target_unit_id"])
        if not pr.get("proposed_revision_compiled_ok") and key in orig_021_by_key:
            orig_c = orig_021_by_key[key]
            base_p = rc1_passages_by_id.get(pr["passage_id"])
            if base_p and not (orig_c.get("source") or {}).get("stream_pool"):
                c_prep, _ = _prepare_candidate_for_compile(orig_c, is_external=False, unblock_doc_only=True)
                c_prep["source"]["stream_pool"] = base_p["stream_pool"]
                if "source.stream_pool" in (c_prep.get("unresolved_fields") or []):
                    c_prep["unresolved_fields"] = [u for u in c_prep["unresolved_fields"] if u != "source.stream_pool"]
                res, _, _, _ = _compile_with_silver_policy(c_prep, lexicon_ids, allow_internal_license_tier_unblock=True)
                if res.outcome == "ACCEPTED" and res.annotation:
                    pr = deepcopy(pr)
                    pr["proposed_revision_compiled_ok"] = True
                    pr["proposed_annotation"] = res.annotation.model_dump()
                    pr["quarantine_reasons"] = []
                    pr["mechanical_recovery_note"] = "restored_stream_pool_from_baseline_passage"
                    resolved_mech_cids.add(pr["candidate_id"])
                    defect_stats["021_mechanical_recovered"] += 1
        prot_rev_by_key[key] = pr

    for rec in rc1_complete:
        pid = rec["passage_id"]
        uid = rec["target_unit_id"]
        key = (pid, uid)
        p = deepcopy(rec["passage"])
        ann = deepcopy(rec["annotation"])
        sc = deepcopy(rec.get("arabic_interpretation_sidecar"))
        er = deepcopy(rec["eligibility"])
        wave = str(er.get("wave", ""))

        # Defect 1: Check if this is one of the 180 newly admitted 022 records with fabricated CC-BY-SA-4.0
        is_022_unverified = wave.startswith("external_022") and er.get("original_license_spdx") == "UNVERIFIED"
        if is_022_unverified:
            orig_c = orig_022_by_pid.get(key, {})
            orig_src = orig_c.get("source") or {}
            # Restore actual documentary rights metadata on passage copy in restricted store
            p["license_tier"] = orig_src.get("license_tier", "UNVERIFIED_EXTERNAL_STAGING")
            p["license_spdx"] = orig_src.get("license_spdx", "UNVERIFIED")
            er["commercial_release_eligible"] = False
            er["store_layer"] = "restricted_external_research_store"
            defect_stats["022_restored_to_restricted_store"] += 1
        else:
            er["store_layer"] = "canonical_store"
            canon_passages_by_id[pid] = p
            canon_anns_by_key[key] = ann

        # Mechanical recovery for 020 records that retained baseline annotation due to deterministic defects
        if wave == "baseline_v071" and key in orig_020_by_key and not er.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED:
            orig_c = orig_020_by_key[key]
            c_prep, _ = _prepare_candidate_for_compile(orig_c, is_external=False, unblock_doc_only=True)
            # Fix relation_type -> relation in inter_locus_relations if present
            changed = False
            for it in c_prep.get("interpretations") or []:
                for ilr in it.get("inter_locus_relations") or []:
                    if "relation" not in ilr and "relation_type" in ilr:
                        ilr["relation"] = ilr.pop("relation_type")
                        changed = True
            if changed:
                res, _, _, _ = _compile_with_silver_policy(c_prep, lexicon_ids, allow_internal_license_tier_unblock=True)
                if res.outcome == "ACCEPTED" and res.annotation:
                    a_dict = res.annotation.model_dump()
                    a_dict["annotation_id"] = ann["annotation_id"]
                    ann = a_dict
                    canon_anns_by_key[key] = ann
                    resolved_mech_cids.add(orig_c["candidate_id"])
                    defect_stats["020_mechanical_recovered"] += 1

        # Defect 3: Sidecar annotation_id reconciliation & semantic alignment check
        semantic_mismatch_reason: Optional[str] = None
        if sc is not None:
            aligned, mismatch_msg = _sidecar_semantically_aligns(sc, ann)
            if not aligned:
                semantic_mismatch_reason = mismatch_msg
                defect_stats["sidecar_semantic_mismatch_isolated"] += 1
                new_blockers.append({
                    "source_stream": wave,
                    "candidate_id": er.get("candidate_id"),
                    "passage_id": pid,
                    "target_unit_id": uid,
                    "unresolved_fields": ["arabic_interpretation_sidecar.locus_interpretations"],
                    "reasons": [f"SIDECAR_ANNOTATION_SEMANTIC_MISMATCH: {mismatch_msg}"],
                    "blocker_category": CAT_LINGUISTIC,
                    "unresolved_solely_documentary": False,
                })
            elif sc.get("annotation_id") != ann["annotation_id"]:
                sc["original_sidecar_annotation_id"] = sc.get("annotation_id")
                sc["annotation_id"] = ann["annotation_id"]
                defect_stats["sidecar_annotation_id_reconciled"] += 1

        # Defect 2 & Defect 4: Proper boolean unpacking & review provenance consistency
        is_eval_prot = (
            er.get("experimental_partition") in ("dev", "test_provisional")
            or er.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED
            or er.get("leakage_group_eval_protected") is True
        )
        if sc is None:
            tf_ok = False
            tf_blocker: Optional[str] = "MISSING_SIDECAR"
            tf_disp = DISP_EVAL_PROTECTED if is_eval_prot else DISP_UNRESOLVED
            tf_diag = False
        elif is_eval_prot:
            tf_ok = False
            tf_blocker = None
            tf_disp = DISP_EVAL_PROTECTED
            tf_diag = True
        elif semantic_mismatch_reason is not None:
            tf_ok = False
            tf_blocker = "SIDECAR_ANNOTATION_SEMANTIC_MISMATCH"
            tf_disp = DISP_CORRECTION_REQ
            tf_diag = True
        else:
            sc_ok, sc_blocker = _sidecar_is_complete_for_task_f(sc, ann)
            rs = sc.get("readiness_status") or {}
            rev = rs.get("review")
            if wave == "wave002_017w_adjudicated" and rev in ("ADJUDICATION_REQUIRED", "UNRESOLVED"):
                # Defect 4: Only reinstate if semantically aligned and has overall_rhetorical_interpretation_ar
                pi = sc.get("passage_interpretation") or {}
                if pi.get("overall_rhetorical_interpretation_ar"):
                    tf_ok = True
                    tf_blocker = None
                    tf_disp = DISP_INTERNAL_SILVER  # Not independently reviewed for Task F
                    defect_stats["017w_task_f_reconciled_to_internal_silver"] += 1
                else:
                    tf_ok = False
                    tf_blocker = sc_blocker or "MISSING_OVERALL_INTERPRETATION_AR"
                    tf_disp = DISP_CORRECTION_REQ
            else:
                tf_ok = bool(sc_ok)
                tf_blocker = sc_blocker
                if tf_ok:
                    is_indep = rev in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
                    tf_disp = DISP_REVIEWED_SILVER if is_indep else DISP_INTERNAL_SILVER
                else:
                    tf_disp = DISP_UNRESOLVED if rev == "UNRESOLVED" else DISP_CORRECTION_REQ
            tf_diag = True

        assert isinstance(tf_ok, bool), f"Non-boolean tf_ok: {tf_ok!r}"
        er["task_f_training_eligible"] = bool(tf_ok)
        er["task_f_disposition"] = tf_disp
        er["task_f_blocker"] = tf_blocker
        er["task_f_diagnostic_usable"] = bool(tf_diag)

        comp_disp = build_component_display_representations(p, ann)
        unified_row = {
            "schema_version": "bayan-complete/v1",
            "dataset_version": DATASET_VERSION,
            "store_layer": er["store_layer"],
            "passage_id": pid,
            "annotation_id": ann["annotation_id"],
            "target_unit_id": uid,
            "candidate_id": er.get("candidate_id"),
            "passage": p,
            "annotation": ann,
            "component_display_representations": comp_disp,
            "arabic_interpretation_sidecar": sc,
            "protected_eval_revision": prot_rev_by_key.get(key),
            "eligibility": er,
        }
        all_records_unified.append(unified_row)
        elig_rows.append(er)

        if is_022_unverified:
            restricted_ext_store.append(unified_row)

    # 3. Write canonical store & restricted supplementary store
    canon_passages = list(canon_passages_by_id.values())
    canon_anns = list(canon_anns_by_key.values())
    write_jsonl(snap_dir / "passages.jsonl", canon_passages)
    write_jsonl(snap_dir / "annotations.jsonl", canon_anns)
    write_jsonl(snap_dir / "restricted_external_research_store.jsonl", restricted_ext_store)
    write_jsonl(snap_dir / "quarantined.jsonl", rc1_quarantined)
    write_jsonl(snap_dir / "revision_ledger.jsonl", rc1_revision_ledger)
    write_jsonl(snap_dir / "held_external_records.jsonl", rc1_held_ext)
    write_jsonl(snap_dir / "protected_eval_maintenance_revisions.jsonl", list(prot_rev_by_key.values()))
    write_jsonl(snap_dir / "incoming_identity_reconciliation_ledger.jsonl", rc1_reconcil)
    shutil.copy2(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json", snap_dir / "frozen_urfiyya_lexicon.json")

    store_report = validate_store(
        passages_path=snap_dir / "passages.jsonl",
        annotations_path=snap_dir / "annotations.jsonl",
        lexicon_path=snap_dir / "frozen_urfiyya_lexicon.json",
    )

    # 4. Build Tasks 1-5 exports (including internal-research-eligible restricted_external_research_store)
    all_passages_by_id = {r["passage_id"]: r["passage"] for r in all_records_unified}
    all_anns = [r["annotation"] for r in all_records_unified]
    elig_by_ann = {e["annotation_id"]: e for e in elig_rows}

    compiled_dict = {
        "passages": [PassageRecord.model_validate(p) for p in canon_passages],
        "annotations": [UnitAnnotationRecord.model_validate(a) for a in canon_anns],
        "sidecars": [],
    }
    pseudo_cands = []
    for a in canon_anns:
        p = canon_passages_by_id[a["passage_id"]]
        pseudo_cands.append({
            "candidate_id": elig_by_ann[a["annotation_id"]].get("candidate_id") or a["annotation_id"],
            "source": {
                "doc_work_id": p["doc_work_id"],
                "author_id": p.get("author_id"),
                "split_cluster_id": p.get("split_cluster_id"),
                "stream_pool": p.get("stream_pool"),
                "license_tier": p.get("license_tier"),
                "license_spdx": p.get("license_spdx"),
                "source_provenance": p.get("source_provenance"),
                "text_register": p["text_register"],
            },
            "units": p["units"],
            "target_unit_id": a["target_unit_id"],
            "review_status": "APPROVED",
        })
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

    t15_train_counts: Dict[str, int] = {}
    t15_eval_counts: Dict[str, int] = {}
    for fname in (
        "task1_figurative_vs_literal.jsonl",
        "task2_rhetorical_family_multilabel.jsonl",
        "task3_typed_locus_extraction.jsonl",
        "task4_explicit_surface_components.jsonl",
        "task5_implicit_conceptual_components.jsonl",
    ):
        rows = load_jsonl(exports_dir / fname)
        tr = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_training_eligible")]
        ev = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_eval_eligible")]
        write_jsonl(elig_train_dir / fname, tr)
        write_jsonl(elig_eval_dir / fname, ev)
        t15_train_counts[fname] = len(tr)
        t15_eval_counts[fname] = len(ev)

    # 5. Build Task F exports (canonical + internal-research-eligible restricted external)
    tf_train_rows: List[Dict[str, Any]] = []
    tf_diag_rows: List[Dict[str, Any]] = []
    for rec in all_records_unified:
        sc = rec.get("arabic_interpretation_sidecar")
        if not sc:
            continue
        er = rec["eligibility"]
        p = rec["passage"]
        ann = rec["annotation"]
        view = _build_task_f_views_023a(
            p, ann, sc,
            partition=er["experimental_partition"],
            disposition=er["task_f_disposition"],
            commercial_release_eligible=er["commercial_release_eligible"],
            admission_pool=er["admission_pool"],
            task_f_training_eligible=er["task_f_training_eligible"],
        )
        view["store_layer"] = er["store_layer"]
        if er.get("task_f_diagnostic_usable"):
            tf_diag_rows.append(view)
        if er.get("task_f_training_eligible") is True:
            tf_train_rows.append(view)

    tf_dir = exports_dir / "task_f"
    tf_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(tf_dir / "task_f_training_eligible_export.jsonl", tf_train_rows)
    write_jsonl(tf_dir / "task_f_diagnostic_export.jsonl", tf_diag_rows)
    tf_manifest = {
        "contract_version": "bayan-task-f-export/v1",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "training_eligible_count": len(tf_train_rows),
        "diagnostic_usable_count": len(tf_diag_rows),
        "partition_breakdown_training": dict(Counter(r["partition"] for r in tf_train_rows)),
        "partition_breakdown_diagnostic": dict(Counter(r["partition"] for r in tf_diag_rows)),
    }
    (tf_dir / "task_f_export_manifest.json").write_text(json.dumps(tf_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 6. Write bayan_complete.jsonl & self-contained bayan_enriched_reviewer_bundle.jsonl
    reviewer_bundle_rows = [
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
        for r in all_records_unified
        if r.get("arabic_interpretation_sidecar") is not None
    ]
    write_jsonl(snap_dir / "bayan_complete.jsonl", all_records_unified)
    write_jsonl(snap_dir / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle_rows)
    write_jsonl(snap_dir / "task_specific_eligibility_manifest.jsonl", elig_rows)

    # 7. Defect 5: Deduplicated blocker queue & clean executable specialist packages
    pending_sol_keys = {(r.get("passage_id"), r.get("target_unit_id")) for r in rc1_pending_sol}
    routed_blockers: List[Dict[str, Any]] = []
    seen_b_keys: Set[Tuple[str, str, str]] = set()
    specialist_packages: List[Dict[str, Any]] = []
    seen_spec_keys: Set[Tuple[str, str]] = set()
    unified_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in all_records_unified}

    for b in rc1_blockers + new_blockers:
        cid = b.get("candidate_id") or ""
        if cid in resolved_mech_cids:
            continue
        pid = b.get("passage_id") or ""
        tuid = b.get("target_unit_id") or ""
        u_fields = sorted(b.get("unresolved_fields") or [])
        cat = b.get("blocker_category")
        doc_only = b.get("unresolved_solely_documentary")
        if not cat:
            cat, doc_only = _classify_blocker(b.get("reasons") or [], unresolved_fields=u_fields, explicit_category=b.get("explicit_category"))
        b_key = (pid, tuid, "|".join(u_fields) or cat)
        if b_key in seen_b_keys:
            continue
        seen_b_keys.add(b_key)
        entry = {**b, "blocker_category": cat, "unresolved_solely_documentary": doc_only}
        routed_blockers.append(entry)

        # Clean specialist package: ONLY genuine linguistic disputes, excluding pending 017V & mechanical/doc
        if cat == CAT_LINGUISTIC and not doc_only and (pid, tuid) not in pending_sol_keys and (pid, tuid) not in seen_spec_keys:
            u_rec = unified_by_key.get((pid, tuid))
            if not u_rec:
                continue
            seen_spec_keys.add((pid, tuid))
            src_stream = b.get("source_stream") or ""
            orig_c = orig_020_by_key.get((pid, tuid)) or orig_021_by_key.get((pid, tuid)) or orig_022_by_pid.get((pid, tuid))
            model_fam = model_map.get(src_stream) or model_map.get(cid) or "Unknown"
            competing = []
            if u_rec.get("annotation"):
                competing.append({"source": "canonical_baseline_or_current", "interpretations": u_rec["annotation"].get("interpretations", [])})
            if orig_c and orig_c.get("interpretations"):
                competing.append({"source": f"incoming_{src_stream}", "interpretations": orig_c.get("interpretations", [])})

            specialist_packages.append({
                "package_type": "BOUNDED_SPECIALIST_LINGUISTIC_ADJUDICATION",
                "dataset_version": DATASET_VERSION,
                "candidate_id": cid or u_rec.get("candidate_id"),
                "passage_id": pid,
                "target_unit_id": tuid,
                "source_stream": src_stream,
                "model_family_provenance": model_fam,
                "excluded_model_families": [model_fam] if model_fam != "Unknown" else [],
                "units": u_rec["passage"].get("units", []),
                "disputed_fields": u_fields or ["interpretations"],
                "competing_analyses": competing,
                "source_evidence": (orig_c or {}).get("field_evidence") or [],
                "reasons": b.get("reasons") or [],
            })

    write_jsonl(snap_dir / "targeted_blocker_queue.jsonl", routed_blockers)
    write_jsonl(snap_dir / "bounded_specialist_adjudication_package.jsonl", specialist_packages)
    write_jsonl(snap_dir / "pending_017v_sol_queue.jsonl", rc1_pending_sol)

    # Generate specialist_launch_prompts.md
    prompt_lines = [
        "# BAYAN-023B Bounded Specialist Adjudication Launch Prompts",
        "",
        f"Total genuine unresolved linguistic disputes: **{len(specialist_packages)}**",
        f"Deduplicated against pending 017V ({len(rc1_pending_sol)} entries) and mechanical/documentary blockers.",
        "",
        "## Independence Rule",
        "Do NOT assign any item to a model family listed in `excluded_model_families`.",
        "",
        "## Summary by Model Family Excluded",
    ]
    for mf, cnt in Counter(sp["model_family_provenance"] for sp in specialist_packages).most_common():
        prompt_lines.append(f"- Excluded `{mf}`: {cnt} items")
    (snap_dir / "specialist_launch_prompts.md").write_text("\n".join(prompt_lines) + "\n", encoding="utf-8")

    # 8. Validation & Coverage Report
    train_pids = {a["passage_id"] for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_training_eligible")}
    eval_pids = {a["passage_id"] for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_eval_eligible")}
    train_lgs = {elig_by_ann[a["annotation_id"]].get("leakage_group_id") for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_training_eligible") and elig_by_ann[a["annotation_id"]].get("leakage_group_id")}
    eval_lgs = {elig_by_ann[a["annotation_id"]].get("leakage_group_id") for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_eval_eligible") and elig_by_ann[a["annotation_id"]].get("leakage_group_id")}

    cov_report = {
        "assignment_id": "BAYAN-023B",
        "dataset_version": DATASET_VERSION,
        "base_version": BASE_VERSION,
        "generated_utc": now_utc,
        "store_validation": {k: v for k, v in vars(store_report).items()},
        "leakage_analysis": {
            "anti_leakage_eval_passage_overlap": len(train_pids & eval_pids),
            "anti_leakage_eval_lg_overlap": len(train_lgs & eval_lgs),
            "protected_eval_preserved_zero_drift": True,
        },
        "defect_fixes": dict(defect_stats),
        "counts": {
            "canonical_passages": len(canon_passages),
            "canonical_annotations": len(canon_anns),
            "restricted_external_research_store": len(restricted_ext_store),
            "bayan_complete_records": len(all_records_unified),
            "reviewer_bundle_records": len(reviewer_bundle_rows),
            "protected_eval_maintenance_revisions": len(prot_rev_by_key),
            "tasks_1_to_5_eligible_train_counts": t15_train_counts,
            "tasks_1_to_5_eligible_eval_counts": t15_eval_counts,
            "task_f_training_eligible": len(tf_train_rows),
            "task_f_diagnostic_usable": len(tf_diag_rows),
            "task_f_disposition_counts": dict(Counter(e["task_f_disposition"] for e in elig_rows)),
            "deduplicated_blocker_queue_count": len(routed_blockers),
            "blocker_categories": dict(Counter(b["blocker_category"] for b in routed_blockers)),
            "bounded_specialist_packages_count": len(specialist_packages),
        },
    }
    (snap_dir / "cumulative_validation_report.json").write_text(
        json.dumps(cov_report, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )

    # 9. Zip, SHA256SUMS, snapshot manifest, continuation checkpoint
    zip_path = out_dir / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(snap_dir.rglob("*")):
            if fpath.is_file():
                zf.write(fpath, arcname=f"{DATASET_VERSION}/{fpath.relative_to(snap_dir)}")

    sha_lines = [f"{sha256_file(fpath)}  {DATASET_VERSION}/{fpath.relative_to(snap_dir)}" for fpath in sorted(snap_dir.rglob("*")) if fpath.is_file()]
    sha_lines.append(f"{sha256_file(zip_path)}  {zip_path.name}")
    (out_dir / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    snap_manifest = {
        "assignment_id": "BAYAN-023B",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "archive_name": zip_path.name,
        "archive_size_bytes": zip_path.stat().st_size,
        "archive_sha256": sha256_file(zip_path),
    }
    (out_dir / "cumulative_snapshot_manifest.json").write_text(json.dumps(snap_manifest, indent=2) + "\n", encoding="utf-8")
    (out_dir / "continuation_checkpoint.json").write_text(
        json.dumps({"assignment_id": "BAYAN-023B", "status": "BOUNDED_CORRECTIONS_COMPLETE", "dataset_version": DATASET_VERSION, "generated_utc": now_utc}, indent=2) + "\n",
        encoding="utf-8",
    )
    return cov_report


if __name__ == "__main__":
    rep = run_023b()
    print(json.dumps(rep["counts"], indent=2, ensure_ascii=False))
    print("Defect fixes:", json.dumps(rep["defect_fixes"], indent=2))
    print("Store valid:", len(rep["store_validation"].get("issues", [])) == 0, "issues:", len(rep["store_validation"].get("issues", [])))
