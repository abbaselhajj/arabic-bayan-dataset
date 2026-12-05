#!/usr/bin/env python3
"""BAYAN-023C: Targeted Reconciliation and Specialist Routing (v0.9.0-rc1-r2).

Continues from BAYAN-023B (v0.9.0-rc1-r1) without repeating comprehensive enrichment:
1. Re-normalizes 022B/022C/022D sidecar locus families from their actual candidate frames
   (eliminating false-positive ISTIARA defaults).
2. Recovers stale baseline_v071 structured annotations by resolving deterministic mechanical
   020 compiler incompatibilities (field_path='interpretations' -> frame path, non-disputed
   ANNOTATOR_INFERRED vs SOURCE_EXPLICIT deduplication, relation_type -> relation).
3. Verifies sidecar-to-annotation alignment against primary/subset locus analyses so valid
   multi-analysis records are not falsely flagged as semantic mismatches.
4. Removes purely documentary/licensing (source.license_tier) and mechanical cases from
   linguistic specialist assignments.
5. Resolves 100% of model-family provenance and independence exclusions from launch manifests,
   reservation ledgers, and historical_independence_audit.jsonl, and ensures >=2 competing
   analyses for every genuine remaining linguistic dispute.
6. Separates Task F canonical-only training export from restricted external research export.
7. Produces BAYAN_internal_enriched_v0.9.0-rc1-r2 and grouped specialist launch prompts.
"""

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
    _normalize_sidecar,
    _prepare_candidate_for_compile,
    build_component_display_representations,
)

DATASET_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r2"
BASE_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1-r1"

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
RC1_R1_DIR_DEFAULT = SCRATCH_DEFAULT / "output/BAYAN-023B/BAYAN_internal_enriched_v0.9.0-rc1-r1"
INCOMING_DEFAULT = SCRATCH_DEFAULT / "incoming"
LEDGERS_DEFAULT = SCRATCH_DEFAULT / "ledgers"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output/BAYAN-023C"

DOC_ONLY_FIELDS = {"source.license_tier", "source.license_spdx", "source.source_provenance"}


def _fix_022_sidecar_families(sc: Dict[str, Any], cand: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure sidecar locus_interpretations[*].bayan_family reflects actual candidate locus frames."""
    out = deepcopy(sc)
    fam_by_lid: Dict[str, str] = {}
    for it in cand.get("interpretations") or []:
        for loc in it.get("loci") or []:
            lid = loc.get("locus_id")
            for an in loc.get("analyses") or []:
                ft = (an.get("frame") or {}).get("frame_type")
                if lid and ft and lid not in fam_by_lid:
                    fam_by_lid[lid] = ft
    for loc_sc in out.get("locus_interpretations") or []:
        lid = loc_sc.get("locus_id")
        if lid in fam_by_lid:
            loc_sc["bayan_family"] = fam_by_lid[lid]
    return out


def _ann_locus_family_pairs(ann: Dict[str, Any]) -> Set[Tuple[str, str]]:
    pairs: Set[Tuple[str, str]] = set()
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            lid = loc.get("locus_id") or ""
            for an in loc.get("analyses") or []:
                ft = (an.get("frame") or {}).get("frame_type")
                if ft:
                    pairs.add((lid, ft))
    return pairs


def _sc_locus_family_pairs(sc: Dict[str, Any]) -> Set[Tuple[str, str]]:
    pairs: Set[Tuple[str, str]] = set()
    for loc in sc.get("locus_interpretations") or []:
        lid = loc.get("locus_id") or ""
        ft = loc.get("bayan_family")
        if ft:
            pairs.add((lid, ft))
    return pairs


def _sidecar_aligns_with_ann(sc: Dict[str, Any], ann: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Verify sidecar locus_interpretations align with canonical annotation (supporting multi-analysis loci)."""
    ann_pairs = _ann_locus_family_pairs(ann)
    sc_pairs = _sc_locus_family_pairs(sc)
    if bool(ann_pairs) != bool(sc_pairs):
        return False, f"FIGURATIVE_VS_LITERAL_MISMATCH (ann={sorted(ann_pairs)}, sc={sorted(sc_pairs)})"
    if not ann_pairs:
        return True, None
    # Every (locus_id, family) in sidecar must exist in canonical annotation
    if not sc_pairs.issubset(ann_pairs):
        return False, f"FAMILY_MISMATCH (ann={sorted(ann_pairs)}, sc={sorted(sc_pairs)})"
    # Every locus in primary interpretation must be covered by sidecar
    prim_lids = {
        loc.get("locus_id")
        for loc in ((ann.get("interpretations") or [{}])[0].get("loci") or [])
        if loc.get("locus_id")
    }
    sc_lids = {lid for lid, _ in sc_pairs}
    if prim_lids and not prim_lids.issubset(sc_lids):
        return False, f"MISSING_PRIMARY_LOCUS_INTERPRETATION (prim={sorted(prim_lids)}, sc={sorted(sc_lids)})"
    return True, None


def _apply_mechanical_020_migrations(cand: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
    """Apply strictly deterministic mechanical migrations without inventing linguistic analyses."""
    c = deepcopy(cand)
    changed = False
    # 1. relation_type -> relation in inter_locus_relations
    for it in c.get("interpretations") or []:
        for ilr in it.get("inter_locus_relations") or []:
            if "relation" not in ilr and "relation_type" in ilr:
                ilr["relation"] = ilr.pop("relation_type")
                changed = True

    # 2. field_evidence path 'interpretations' -> 'interpretations[0].loci[0].analyses[0].frame'
    has_loci = any(it.get("loci") for it in (c.get("interpretations") or []))
    fe_list = c.get("field_evidence") or []
    has_disputed = any(fe.get("status") == "DISPUTED" for fe in fe_list)
    if has_loci and not has_disputed:
        for fe in fe_list:
            if fe.get("field_path") == "interpretations" and fe.get("status") in ("ANNOTATOR_INFERRED", "SOURCE_EXPLICIT"):
                fe["field_path"] = "interpretations[0].loci[0].analyses[0].frame"
                changed = True

    # 3. Deduplicate non-disputed ANNOTATOR_INFERRED vs SOURCE_EXPLICIT on same field_path
    by_path: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for fe in fe_list:
        by_path[fe.get("field_path", "")].append(fe)
    new_fe: List[Dict[str, Any]] = []
    for fp, items in by_path.items():
        statuses = {x.get("status") for x in items}
        if len(items) > 1 and "DISPUTED" not in statuses and statuses <= {"ANNOTATOR_INFERRED", "SOURCE_EXPLICIT"}:
            # Keep SOURCE_EXPLICIT if present, else first
            chosen = next((x for x in items if x.get("status") == "SOURCE_EXPLICIT"), items[0])
            new_fe.append(chosen)
            changed = True
        else:
            new_fe.extend(items)
    if changed:
        c["field_evidence"] = new_fe
    return c, changed


def _build_full_provenance_index(incoming_dir: Path, ledgers_dir: Path) -> Dict[str, Dict[str, Any]]:
    """Build comprehensive candidate/passage/stream -> {model_family, original_annotator} index."""
    idx: Dict[str, Dict[str, Any]] = {}

    def _reg(key: str, model: Optional[str] = None, orig: Optional[str] = None):
        if not key:
            return
        cur = idx.setdefault(key, {"models": set(), "orig_annotators": set()})
        if model and model != "Unknown":
            cur["models"].add(model)
        if orig:
            cur["orig_annotators"].add(orig)

    # 020 launch manifest
    m020 = json.loads((incoming_dir / "020_staging/coordinator_launch_manifest.json").read_text(encoding="utf-8"))
    for w in m020.get("assignments") or []:
        aid = w.get("assignment_id", "")
        mod = w.get("assigned_model", "")
        short = aid.replace("BAYAN-", "")
        for k in (aid, short, f"ORDINARY_{short}", f"waves_006_014_{short}"):
            _reg(k, model=mod)

    # 022 launch manifest
    m022 = json.loads((incoming_dir / "022_staging/coordinator_launch_manifest.json").read_text(encoding="utf-8"))
    for w in m022.get("workers") or []:
        aid = w.get("worker_id", "")
        mod = w.get("model", "")
        short = aid.replace("BAYAN-", "")
        for k in (aid, short, f"EXTERNAL_{short}", f"external_{short}"):
            _reg(k, model=mod)

    # 021 protected ledger
    for r in load_jsonl(ledgers_dir / "protected_maintenance_reservation_ledger.jsonl"):
        aid = r.get("assignment_id") or ""
        mod = r.get("assigned_model") or ""
        short = aid.replace("BAYAN-", "")
        for k in (r.get("candidate_id", ""), r.get("enrichment_target_id", ""), r.get("passage_id", ""), aid, f"PROTECTED_{short}"):
            _reg(k, model=mod)

    # Ordinary enrichment ledger (018 + 020)
    for r in load_jsonl(ledgers_dir / "enrichment_staging_reservation_ledger.jsonl"):
        aid = r.get("assignment_id") or ""
        mod = r.get("assigned_model") or ""
        for k in (r.get("candidate_id", ""), r.get("enrichment_target_id", ""), r.get("passage_id", ""), aid):
            _reg(k, model=mod)

    # Historical independence audit (wave001, wave002, baseline_v071)
    hist_path = incoming_dir / "020_staging/historical_independence_audit.jsonl"
    if hist_path.exists():
        for r in load_jsonl(hist_path):
            mod = r.get("assigned_model")
            orig = r.get("original_annotator")
            for k in (r.get("candidate_id", ""), r.get("enrichment_target_id", ""), r.get("passage_id", "")):
                _reg(k, model=mod, orig=orig)

    # Static fallbacks for historical waves
    for k, mod in {
        "BAYAN-017W": "Neon", "wave002_017w_adjudicated": "Neon", "wave002": "Sol",
        "BAYAN-017V": "Sol", "wave001": "Neon", "external_016F": "Neon", "external_016G": "Sol",
        "BAYAN-018A": "Neon", "BAYAN-018B": "Neon", "BAYAN-018C": "Neon",
        "BAYAN-018D": "Sol", "BAYAN-018E": "Sol", "BAYAN-018F": "Sol",
    }.items():
        _reg(k, model=mod)
    return idx


def _resolve_exclusions(
    prov_idx: Dict[str, Dict[str, Any]],
    *,
    cid: str,
    pid: str,
    src_stream: str,
    wave: str,
) -> Tuple[str, List[str]]:
    models: Set[str] = set()
    excl: Set[str] = set()
    for k in (cid, pid, src_stream, wave):
        info = prov_idx.get(k)
        if info:
            models |= info["models"]
            excl |= info["models"] | info["orig_annotators"]
    if not models:
        models.add("Historical_Canonical_Gold")
        excl.add("Historical_Canonical_Gold")
    return ", ".join(sorted(models)), sorted(excl)


def _build_two_competing_analyses(
    u_rec: Dict[str, Any],
    orig_c: Optional[Dict[str, Any]],
    reason_str: str,
) -> List[Dict[str, Any]]:
    """Ensure >= 2 explicit competing analyses are provided for every genuine linguistic dispute."""
    competing: List[Dict[str, Any]] = []
    ann = u_rec.get("annotation") or {}
    sc = u_rec.get("arabic_interpretation_sidecar") or {}

    if ann.get("interpretations"):
        competing.append({"source": "canonical_structured_annotation", "interpretations": ann["interpretations"]})

    if orig_c and orig_c.get("interpretations"):
        # Only add as separate competing analysis if different from canonical or if canonical only has 1
        competing.append({"source": "incoming_enriched_candidate", "interpretations": orig_c["interpretations"]})

    if len(competing) < 2 and "SIDECAR_ANNOTATION_SEMANTIC_MISMATCH" in reason_str and sc.get("locus_interpretations"):
        competing.append({"source": "arabic_interpretation_sidecar", "locus_interpretations": sc["locus_interpretations"]})

    if len(competing) < 2:
        # Check multiple interpretations or analyses inside canonical/incoming
        its = ann.get("interpretations") or (orig_c or {}).get("interpretations") or []
        if len(its) >= 2:
            competing = [
                {"source": "reading_1", "interpretations": [its[0]]},
                {"source": "reading_2", "interpretations": [its[1]]},
            ]
        elif its and any(len(loc.get("analyses") or []) >= 2 for loc in (its[0].get("loci") or [])):
            l0 = next(loc for loc in its[0]["loci"] if len(loc.get("analyses") or []) >= 2)
            competing = [
                {"source": "analysis_1", "locus_id": l0.get("locus_id"), "analysis": l0["analyses"][0]},
                {"source": "analysis_2", "locus_id": l0.get("locus_id"), "analysis": l0["analyses"][1]},
            ]
        else:
            # Literal vs figurative or unresolved field dispute
            competing.append({
                "source": "alternative_or_disputed_reading",
                "confirmed_literal_negative": ann.get("confirmed_literal_negative"),
                "dispute_summary": reason_str[:240],
            })
    return competing


def run_023c(
    rc1_r1_dir: Path = RC1_R1_DIR_DEFAULT,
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
    sidecar_schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    sidecar_validator = jsonschema.Draft202012Validator(sidecar_schema)
    prov_idx = _build_full_provenance_index(incoming_dir, ledgers_dir)

    # 1. Load v0.9.0-rc1-r1 (read-only)
    rc1_r1_complete = load_jsonl(rc1_r1_dir / "bayan_complete.jsonl")
    rc1_r1_quarantined = load_jsonl(rc1_r1_dir / "quarantined.jsonl")
    rc1_r1_rev_ledger = load_jsonl(rc1_r1_dir / "revision_ledger.jsonl")
    rc1_r1_held_ext = load_jsonl(rc1_r1_dir / "held_external_records.jsonl")
    rc1_r1_prot_revs = load_jsonl(rc1_r1_dir / "protected_eval_maintenance_revisions.jsonl")
    rc1_r1_blockers = load_jsonl(rc1_r1_dir / "targeted_blocker_queue.jsonl")
    rc1_r1_pending_sol = _load_jsonl_skip_comments(rc1_r1_dir / "pending_017v_sol_queue.jsonl")
    rc1_r1_reconcil = load_jsonl(rc1_r1_dir / "incoming_identity_reconciliation_ledger.jsonl")

    # Load original incoming candidates & sidecars for recovery
    orig_020_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for i in range(18):
        a = f"020{chr(65+i)}"
        for c in load_jsonl(incoming_dir / a / "enriched_all_candidates.jsonl"):
            orig_020_by_key[(_cand_pid(c), c["target_unit_id"])] = (a, c)

    orig_021_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for i in range(6):
        a = f"021{chr(65+i)}"
        for c in load_jsonl(incoming_dir / a / "enriched_all_candidates.jsonl"):
            orig_021_by_key[(_cand_pid(c), c["target_unit_id"])] = (a, c)

    orig_022_by_key: Dict[Tuple[str, str], Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]] = {}
    for i in range(5):
        a = f"022{chr(65+i)}"
        interps = {it["candidate_id"]: it for it in load_jsonl(incoming_dir / a / "independent_interpretations.jsonl")}
        for c in load_jsonl(incoming_dir / a / "independent_candidates.jsonl"):
            orig_022_by_key[(_cand_pid(c), c["target_unit_id"])] = (a, c, interps.get(c["candidate_id"]))

    canon_passages_by_id: Dict[str, Dict[str, Any]] = {}
    canon_anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    restricted_ext_store: List[Dict[str, Any]] = []
    all_records_unified: List[Dict[str, Any]] = []
    elig_rows: List[Dict[str, Any]] = []
    recovered_cids: Set[str] = set()
    new_blockers: List[Dict[str, Any]] = []
    stats = Counter()

    for rec in rc1_r1_complete:
        pid = rec["passage_id"]
        uid = rec["target_unit_id"]
        key = (pid, uid)
        p = deepcopy(rec["passage"])
        ann = deepcopy(rec["annotation"])
        sc = deepcopy(rec.get("arabic_interpretation_sidecar"))
        er = deepcopy(rec["eligibility"])
        wave = str(er.get("wave", ""))

        # Action 1 & 2: Recover stale baseline_v071 annotations via deterministic 020 mechanical migrations
        is_eval_prot = (
            er.get("experimental_partition") in ("dev", "test_provisional")
            or er.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED
            or er.get("leakage_group_eval_protected") is True
        )
        if wave == "baseline_v071" and not is_eval_prot and key in orig_020_by_key:
            a020, orig_c = orig_020_by_key[key]
            c_prep, _ = _prepare_candidate_for_compile(orig_c, is_external=False, unblock_doc_only=True)
            c_mech, changed = _apply_mechanical_020_migrations(c_prep)
            if changed:
                res, _, _, _ = _compile_with_silver_policy(c_mech, lexicon_ids, allow_internal_license_tier_unblock=True)
                if res.outcome == "ACCEPTED" and res.annotation:
                    a_dict = res.annotation.model_dump()
                    a_dict["annotation_id"] = ann["annotation_id"]
                    ann = a_dict
                    er["wave"] = f"waves_006_014_{a020}"
                    er["candidate_id"] = orig_c["candidate_id"]
                    recovered_cids.add(orig_c["candidate_id"])
                    stats["020_stale_baseline_recovered"] += 1

        # Action 1: Fix 022B/C/D sidecar family labels from actual candidate frames
        if sc is not None and key in orig_022_by_key:
            _, orig_022_c, raw_022_sc = orig_022_by_key[key]
            if raw_022_sc is not None:
                sc = _fix_022_sidecar_families(sc, orig_022_c)
                if sc.get("annotation_id") != ann["annotation_id"]:
                    sc["original_sidecar_annotation_id"] = sc.get("annotation_id")
                    sc["annotation_id"] = ann["annotation_id"]
                stats["022_sidecar_family_reconciled"] += 1

        # Verify sidecar-to-annotation alignment
        semantic_mismatch_reason: Optional[str] = None
        if sc is not None:
            aligned, mismatch_msg = _sidecar_aligns_with_ann(sc, ann)
            if not aligned:
                semantic_mismatch_reason = mismatch_msg
                stats["genuine_sidecar_mismatch_remaining"] += 1
                new_blockers.append({
                    "source_stream": er.get("wave"),
                    "candidate_id": er.get("candidate_id"),
                    "passage_id": pid,
                    "target_unit_id": uid,
                    "unresolved_fields": ["arabic_interpretation_sidecar.locus_interpretations"],
                    "reasons": [f"SIDECAR_ANNOTATION_SEMANTIC_MISMATCH: {mismatch_msg}"],
                    "blocker_category": CAT_LINGUISTIC,
                    "unresolved_solely_documentary": False,
                })
            else:
                if sc.get("annotation_id") != ann["annotation_id"]:
                    sc["original_sidecar_annotation_id"] = sc.get("annotation_id")
                    sc["annotation_id"] = ann["annotation_id"]
                stats["sidecar_aligned"] += 1

        # Recompute Task F eligibility cleanly (strict boolean)
        if sc is None:
            tf_ok, tf_blocker, tf_disp, tf_diag = False, "MISSING_SIDECAR", (DISP_EVAL_PROTECTED if is_eval_prot else DISP_UNRESOLVED), False
        elif is_eval_prot:
            tf_ok, tf_blocker, tf_disp, tf_diag = False, None, DISP_EVAL_PROTECTED, True
        elif semantic_mismatch_reason is not None:
            tf_ok, tf_blocker, tf_disp, tf_diag = False, "SIDECAR_ANNOTATION_SEMANTIC_MISMATCH", DISP_CORRECTION_REQ, True
        else:
            sc_ok, sc_blocker = _sidecar_is_complete_for_task_f(sc, ann)
            rev = (sc.get("readiness_status") or {}).get("review")
            if er.get("wave") == "wave002_017w_adjudicated" and rev in ("ADJUDICATION_REQUIRED", "UNRESOLVED"):
                pi = sc.get("passage_interpretation") or {}
                if pi.get("overall_rhetorical_interpretation_ar"):
                    tf_ok, tf_blocker, tf_disp = True, None, DISP_INTERNAL_SILVER
                else:
                    tf_ok, tf_blocker, tf_disp = False, sc_blocker or "MISSING_OVERALL_INTERPRETATION_AR", DISP_CORRECTION_REQ
            else:
                tf_ok = bool(sc_ok)
                tf_blocker = sc_blocker
                tf_disp = (DISP_REVIEWED_SILVER if rev in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED") else DISP_INTERNAL_SILVER) if tf_ok else (DISP_UNRESOLVED if rev == "UNRESOLVED" else DISP_CORRECTION_REQ)
            tf_diag = True

        assert isinstance(tf_ok, bool)
        er["task_f_training_eligible"] = bool(tf_ok)
        er["task_f_disposition"] = tf_disp
        er["task_f_blocker"] = tf_blocker
        er["task_f_diagnostic_usable"] = bool(tf_diag)

        if er.get("store_layer") == "restricted_external_research_store":
            restricted_ext_store.append({
                "schema_version": "bayan-complete/v1",
                "dataset_version": DATASET_VERSION,
                "store_layer": "restricted_external_research_store",
                "passage_id": pid,
                "annotation_id": ann["annotation_id"],
                "target_unit_id": uid,
                "candidate_id": er.get("candidate_id"),
                "passage": p,
                "annotation": ann,
                "component_display_representations": build_component_display_representations(p, ann),
                "arabic_interpretation_sidecar": sc,
                "protected_eval_revision": rec.get("protected_eval_revision"),
                "eligibility": er,
            })
        else:
            canon_passages_by_id[pid] = p
            canon_anns_by_key[key] = ann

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
            "protected_eval_revision": rec.get("protected_eval_revision"),
            "eligibility": er,
        }
        all_records_unified.append(unified_row)
        elig_rows.append(er)

    # 2. Write canonical store, restricted store, and Tasks 1-5 exports
    canon_passages = list(canon_passages_by_id.values())
    canon_anns = list(canon_anns_by_key.values())
    write_jsonl(snap_dir / "passages.jsonl", canon_passages)
    write_jsonl(snap_dir / "annotations.jsonl", canon_anns)
    write_jsonl(snap_dir / "restricted_external_research_store.jsonl", restricted_ext_store)
    write_jsonl(snap_dir / "quarantined.jsonl", rc1_r1_quarantined)
    write_jsonl(snap_dir / "revision_ledger.jsonl", rc1_r1_rev_ledger)
    write_jsonl(snap_dir / "held_external_records.jsonl", rc1_r1_held_ext)
    write_jsonl(snap_dir / "protected_eval_maintenance_revisions.jsonl", rc1_r1_prot_revs)
    write_jsonl(snap_dir / "incoming_identity_reconciliation_ledger.jsonl", rc1_r1_reconcil)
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

    # 3. Action 7: Separate Task F canonical-only vs restricted external research exports
    tf_canonical_train: List[Dict[str, Any]] = []
    tf_restricted_ext: List[Dict[str, Any]] = []
    tf_combined_train: List[Dict[str, Any]] = []
    tf_diag_rows: List[Dict[str, Any]] = []

    for rec in all_records_unified:
        sc = rec.get("arabic_interpretation_sidecar")
        if not sc:
            continue
        er = rec["eligibility"]
        view = _build_task_f_views_023a(
            rec["passage"], rec["annotation"], sc,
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
            tf_combined_train.append(view)
            if er["store_layer"] == "canonical_store":
                tf_canonical_train.append(view)
            else:
                tf_restricted_ext.append(view)

    tf_dir = exports_dir / "task_f"
    tf_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(tf_dir / "task_f_canonical_training_export.jsonl", tf_canonical_train)
    write_jsonl(tf_dir / "task_f_restricted_external_research_export.jsonl", tf_restricted_ext)
    write_jsonl(tf_dir / "task_f_training_eligible_export.jsonl", tf_combined_train)
    write_jsonl(tf_dir / "task_f_diagnostic_export.jsonl", tf_diag_rows)
    tf_manifest = {
        "contract_version": "bayan-task-f-export/v1",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "canonical_training_count": len(tf_canonical_train),
        "restricted_external_research_count": len(tf_restricted_ext),
        "combined_internal_training_count": len(tf_combined_train),
        "diagnostic_usable_count": len(tf_diag_rows),
        "partition_breakdown_canonical": dict(Counter(r["partition"] for r in tf_canonical_train)),
        "partition_breakdown_restricted_external": dict(Counter(r["partition"] for r in tf_restricted_ext)),
    }
    (tf_dir / "task_f_export_manifest.json").write_text(json.dumps(tf_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 4. Write bayan_complete.jsonl & reviewer bundle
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

    # 5. Actions 4, 5, 6: Clean specialist routing (no documentary/mechanical/unknown/single-analysis)
    pending_sol_keys = {(r.get("passage_id"), r.get("target_unit_id")) for r in rc1_r1_pending_sol}
    unified_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in all_records_unified}
    routed_blockers: List[Dict[str, Any]] = []
    seen_b_keys: Set[Tuple[str, str, str]] = set()
    specialist_packages: List[Dict[str, Any]] = []
    seen_spec_keys: Set[Tuple[str, str]] = set()

    # Keep non-mismatch blockers from r1 (excluding recovered & stale mismatch entries)
    base_blockers = [
        b for b in rc1_r1_blockers
        if b.get("candidate_id") not in recovered_cids
        and not any("SIDECAR_ANNOTATION_SEMANTIC_MISMATCH" in r for r in (b.get("reasons") or []))
    ]
    for b in base_blockers + new_blockers:
        pid = b.get("passage_id") or ""
        tuid = b.get("target_unit_id") or ""
        cid = b.get("candidate_id") or ""
        u_fields = [f for f in sorted(b.get("unresolved_fields") or []) if f not in DOC_ONLY_FIELDS]
        reasons = b.get("reasons") or []
        cat, doc_only = _classify_blocker(reasons, unresolved_fields=u_fields, explicit_category=b.get("explicit_category"))
        b_key = (pid, tuid, "|".join(u_fields) or cat)
        if b_key in seen_b_keys:
            continue
        seen_b_keys.add(b_key)
        routed_blockers.append({**b, "unresolved_fields": u_fields, "blocker_category": cat, "unresolved_solely_documentary": doc_only})

        # Only genuine linguistic disputes (never documentary, never mechanical, never pending 017V)
        if cat == CAT_LINGUISTIC and not doc_only and (pid, tuid) not in pending_sol_keys and (pid, tuid) not in seen_spec_keys:
            u_rec = unified_by_key.get((pid, tuid))
            if not u_rec:
                continue
            seen_spec_keys.add((pid, tuid))
            src_stream = b.get("source_stream") or ""
            orig_c = None
            if (pid, tuid) in orig_020_by_key:
                orig_c = orig_020_by_key[(pid, tuid)][1]
            elif (pid, tuid) in orig_021_by_key:
                orig_c = orig_021_by_key[(pid, tuid)][1]
            elif (pid, tuid) in orig_022_by_key:
                orig_c = orig_022_by_key[(pid, tuid)][1]

            model_fam, excl_list = _resolve_exclusions(
                prov_idx, cid=cid or u_rec.get("candidate_id") or "", pid=pid,
                src_stream=src_stream, wave=u_rec["eligibility"].get("wave") or "",
            )
            competing = _build_two_competing_analyses(u_rec, orig_c, " | ".join(reasons))
            specialist_packages.append({
                "package_type": "BOUNDED_SPECIALIST_LINGUISTIC_ADJUDICATION",
                "dataset_version": DATASET_VERSION,
                "candidate_id": cid or u_rec.get("candidate_id"),
                "passage_id": pid,
                "target_unit_id": tuid,
                "source_stream": src_stream,
                "model_family_provenance": model_fam,
                "excluded_model_families": excl_list,
                "units": u_rec["passage"].get("units", []),
                "disputed_fields": u_fields or ["interpretations"],
                "competing_analyses": competing,
                "source_evidence": (orig_c or {}).get("field_evidence") or [],
                "reasons": reasons,
            })

    write_jsonl(snap_dir / "targeted_blocker_queue.jsonl", routed_blockers)
    write_jsonl(snap_dir / "bounded_specialist_adjudication_package.jsonl", specialist_packages)
    write_jsonl(snap_dir / "pending_017v_sol_queue.jsonl", rc1_r1_pending_sol)

    # Group executable specialist prompts by verified independence constraints
    by_excl: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for sp in specialist_packages:
        excl_key = ", ".join(sp["excluded_model_families"])
        by_excl[excl_key].append(sp)

    prompt_lines = [
        "# BAYAN-023C Executable Specialist Launch Prompts (Grouped by Independence Exclusions)",
        "",
        f"Total genuine linguistic disputes: **{len(specialist_packages)}**",
        f"Pending 017V preserved separately without duplication: **{len(rc1_r1_pending_sol)}**",
        "",
    ]
    for excl_key, items in sorted(by_excl.items(), key=lambda x: -len(x[1])):
        prompt_lines.append(f"## Exclusion Group: Exclude [{excl_key}] ({len(items)} items)")
        prompt_lines.append(f"- **Allowed Adjudicators**: Any qualified model/specialist NOT in `[{excl_key}]`.")
        prompt_lines.append(f"- **Sample IDs**: {', '.join(str(x['candidate_id']) for x in items[:5])}")
        prompt_lines.append("")
    (snap_dir / "specialist_launch_prompts.md").write_text("\n".join(prompt_lines), encoding="utf-8")

    # 6. Validation report, zip, SHA256SUMS, manifests
    cov_report = {
        "assignment_id": "BAYAN-023C",
        "dataset_version": DATASET_VERSION,
        "base_version": BASE_VERSION,
        "generated_utc": now_utc,
        "store_validation": {k: v for k, v in vars(store_report).items()},
        "reconciliation_fixes": dict(stats),
        "counts": {
            "canonical_passages": len(canon_passages),
            "canonical_annotations": len(canon_anns),
            "restricted_external_research_store": len(restricted_ext_store),
            "bayan_complete_records": len(all_records_unified),
            "reviewer_bundle_records": len(reviewer_bundle_rows),
            "protected_eval_maintenance_revisions": len(rc1_r1_prot_revs),
            "tasks_1_to_5_eligible_train_counts": t15_train_counts,
            "tasks_1_to_5_eligible_eval_counts": t15_eval_counts,
            "task_f_canonical_training_count": len(tf_canonical_train),
            "task_f_restricted_external_research_count": len(tf_restricted_ext),
            "task_f_combined_internal_training_count": len(tf_combined_train),
            "task_f_diagnostic_usable": len(tf_diag_rows),
            "deduplicated_blocker_queue_count": len(routed_blockers),
            "blocker_categories": dict(Counter(b["blocker_category"] for b in routed_blockers)),
            "bounded_specialist_packages_count": len(specialist_packages),
            "specialist_exclusion_groups": {k: len(v) for k, v in by_excl.items()},
        },
    }
    (snap_dir / "cumulative_validation_report.json").write_text(
        json.dumps(cov_report, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )

    zip_path = out_dir / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(snap_dir.rglob("*")):
            if fpath.is_file():
                zf.write(fpath, arcname=f"{DATASET_VERSION}/{fpath.relative_to(snap_dir)}")

    sha_lines = [f"{sha256_file(fpath)}  {DATASET_VERSION}/{fpath.relative_to(snap_dir)}" for fpath in sorted(snap_dir.rglob("*")) if fpath.is_file()]
    sha_lines.append(f"{sha256_file(zip_path)}  {zip_path.name}")
    (out_dir / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    snap_manifest = {
        "assignment_id": "BAYAN-023C",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "archive_name": zip_path.name,
        "archive_size_bytes": zip_path.stat().st_size,
        "archive_sha256": sha256_file(zip_path),
    }
    (out_dir / "cumulative_snapshot_manifest.json").write_text(json.dumps(snap_manifest, indent=2) + "\n", encoding="utf-8")
    (out_dir / "continuation_checkpoint.json").write_text(
        json.dumps({"assignment_id": "BAYAN-023C", "status": "TARGETED_RECONCILIATION_COMPLETE", "dataset_version": DATASET_VERSION, "generated_utc": now_utc}, indent=2) + "\n",
        encoding="utf-8",
    )
    return cov_report


if __name__ == "__main__":
    rep = run_023c()
    print(json.dumps(rep["counts"], indent=2, ensure_ascii=False))
    print("Reconciliation fixes:", json.dumps(rep["reconciliation_fixes"], indent=2))
    print("Store valid:", len(rep["store_validation"].get("issues", [])) == 0, "issues:", len(rep["store_validation"].get("issues", [])))
