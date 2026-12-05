#!/usr/bin/env python3
"""BAYAN-025A Phase 2: Deterministic Mechanical Closure, Representational Re-evaluation, and Protected Eval Deltas."""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.consolidation import load_jsonl, write_jsonl  # noqa: E402
from bayan_dataset.migration import migrate_candidate_input_to_v22  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon, validate_store  # noqa: E402
from run_bayan_019a_consolidation import (  # noqa: E402
    DISP_EVAL_PROTECTED,
    _cand_pid,
    _compile_with_silver_policy,
)
from run_bayan_023a_consolidation import (  # noqa: E402
    _normalize_sidecar,
    _prepare_candidate_for_compile,
    build_component_display_representations,
)
from run_bayan_023c_reconciliation import _apply_mechanical_020_migrations, _fix_022_sidecar_families  # noqa: E402

SCRATCH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
RC1_R2_DIR = SCRATCH / "output/BAYAN-023C/BAYAN_internal_enriched_v0.9.0-rc1-r2"
INCOMING_DIR = SCRATCH / "incoming"
OUT_DIR = SCRATCH / "output/BAYAN-025A"
WORK_DIR = OUT_DIR / "_work"


def _ann_summary(ann: Dict[str, Any]) -> Dict[str, Any]:
    loci = [loc for it in (ann.get("interpretations") or []) for loc in (it.get("loci") or [])]
    fams = sorted({(an.get("frame") or {}).get("frame_type") for loc in loci for an in (loc.get("analyses") or []) if (an.get("frame") or {}).get("frame_type")})
    return {
        "figurative": bool(loci),
        "confirmed_literal_negative": bool(ann.get("confirmed_literal_negative")),
        "locus_count": len(loci),
        "families": fams,
    }


def _apply_safe_mechanical_fixes(
    cand: Dict[str, Any],
    *,
    base_passage: Optional[Dict[str, Any]] = None,
    is_external: bool = False,
) -> Dict[str, Any]:
    c_prep, _ = _prepare_candidate_for_compile(cand, is_external=is_external, unblock_doc_only=True)
    c_mech, _ = _apply_mechanical_020_migrations(c_prep)

    # Restore stream_pool from immutable baseline passage if missing
    if base_passage and not (c_mech.get("source") or {}).get("stream_pool"):
        c_mech["source"]["stream_pool"] = base_passage["stream_pool"]
        if "source.stream_pool" in (c_mech.get("unresolved_fields") or []):
            c_mech["unresolved_fields"] = [u for u in c_mech["unresolved_fields"] if u != "source.stream_pool"]

    # Normalize L1/L2 locus_ids -> loc_1/loc_2 if used
    for it in c_mech.get("interpretations") or []:
        for loc in it.get("loci") or []:
            lid = loc.get("locus_id") or ""
            if re.fullmatch(r"L\d+", lid):
                loc["locus_id"] = f"loc_{lid[1:]}"
    return c_mech


def run_phase2() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    # CRITICAL FIX: actual Set[str] of entry_ids from FrozenUrfiyyaLexicon!
    lexicon_obj = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    lexicon_ids: Set[str] = {e.entry_id for e in lexicon_obj.entries}

    complete = load_jsonl(RC1_R2_DIR / "bayan_complete.jsonl")
    comp_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in complete}
    prot_revs = load_jsonl(RC1_R2_DIR / "protected_eval_maintenance_revisions.jsonl")
    held_ext = load_jsonl(RC1_R2_DIR / "held_external_records.jsonl")
    ledger = load_jsonl(OUT_DIR / "master_closure_ledger.jsonl")

    # Load all original 020, 021, 022 inputs
    orig_020: Dict[Tuple[str, str], Tuple[str, Dict[str, Any]]] = {}
    for i in range(18):
        a = f"020{chr(65+i)}"
        for c in load_jsonl(INCOMING_DIR / a / "enriched_all_candidates.jsonl"):
            orig_020[(_cand_pid(c), c["target_unit_id"])] = (a, c)

    orig_021: Dict[Tuple[str, str], Tuple[str, Dict[str, Any]]] = {}
    for i in range(6):
        a = f"021{chr(65+i)}"
        for c in load_jsonl(INCOMING_DIR / a / "enriched_all_candidates.jsonl"):
            orig_021[(_cand_pid(c), c["target_unit_id"])] = (a, c)

    orig_022: Dict[Tuple[str, str], Tuple[str, Dict[str, Any], Optional[Dict[str, Any]]]] = {}
    for i in range(5):
        a = f"022{chr(65+i)}"
        interps = {it["candidate_id"]: it for it in load_jsonl(INCOMING_DIR / a / "independent_interpretations.jsonl")}
        for c in load_jsonl(INCOMING_DIR / a / "independent_candidates.jsonl"):
            orig_022[(_cand_pid(c), c["target_unit_id"])] = (a, c, interps.get(c["candidate_id"]))

    stats = Counter()
    revision_events: List[Dict[str, Any]] = []
    recovered_keys: Set[Tuple[str, str]] = set()

    # 1. Re-compile 020 ordinary targets that were still at baseline or failed mechanical checks
    for key, rec in comp_by_key.items():
        er = rec["eligibility"]
        is_eval_prot = (
            er.get("experimental_partition") in ("dev", "test_provisional")
            or er.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED
            or er.get("leakage_group_eval_protected") is True
        )
        if is_eval_prot:
            continue
        if er.get("wave") == "baseline_v071" and key in orig_020:
            a020, orig_c = orig_020[key]
            c_mech = _apply_safe_mechanical_fixes(orig_c, base_passage=rec["passage"], is_external=False)
            res, _, _, used_v22 = _compile_with_silver_policy(c_mech, lexicon_ids, allow_internal_license_tier_unblock=True)
            if res.outcome == "ACCEPTED" and res.annotation:
                a_dict = res.annotation.model_dump()
                a_dict["annotation_id"] = rec["annotation_id"]
                rec["annotation"] = a_dict
                rec["component_display_representations"] = build_component_display_representations(rec["passage"], a_dict)
                er["wave"] = f"waves_006_014_{a020}"
                er["candidate_id"] = orig_c["candidate_id"]
                recovered_keys.add(key)
                stats["020_mechanical_recovered"] += 1
                revision_events.append({
                    "phase": "PHASE_2_MECHANICAL", "stream": a020, "passage_id": key[0], "target_unit_id": key[1],
                    "candidate_id": orig_c["candidate_id"], "action": "RECOVERED_020_ENRICHED_ANNOTATION", "used_v22": used_v22,
                })

    # 2. Protected evaluation maintenance: attempt mechanical closure on the 118 failed revisions + compute deltas
    prot_deltas: List[Dict[str, Any]] = []
    updated_prot_revs: List[Dict[str, Any]] = []
    prot_recovered_keys: Set[Tuple[str, str]] = set()

    for pr in prot_revs:
        key = (pr["passage_id"], pr["target_unit_id"])
        rec = comp_by_key.get(key)
        pr_out = deepcopy(pr)
        if not pr_out.get("proposed_revision_compiled_ok") and key in orig_021 and rec:
            _, orig_c = orig_021[key]
            c_mech = _apply_safe_mechanical_fixes(orig_c, base_passage=rec["passage"], is_external=False)
            res, _, _, used_v22 = _compile_with_silver_policy(c_mech, lexicon_ids, allow_internal_license_tier_unblock=True)
            if res.outcome == "ACCEPTED" and res.annotation:
                pr_out["proposed_revision_compiled_ok"] = True
                pr_out["proposed_annotation"] = res.annotation.model_dump()
                pr_out["quarantine_reasons"] = []
                pr_out["mechanical_recovery_note"] = "recovered_via_025a_lexicon_and_stream_pool_migration"
                prot_recovered_keys.add(key)
                stats["021_protected_mechanical_recovered"] += 1
            else:
                pr_out["quarantine_reasons"] = (res.quarantine or {}).get("reasons", [])
        updated_prot_revs.append(pr_out)

        if rec:
            orig_sum = _ann_summary(rec["annotation"])
            prop_ann = pr_out.get("proposed_annotation")
            prop_sum = _ann_summary(prop_ann) if prop_ann else None
            delta_kind = "FAILED_COMPILE"
            if prop_sum:
                if orig_sum == prop_sum:
                    delta_kind = "SEMANTICS_PRESERVING_OR_COMPONENT_REFINEMENT"
                elif orig_sum["figurative"] != prop_sum["figurative"]:
                    delta_kind = "DETECTION_POLARITY_CHANGE"
                elif orig_sum["families"] != prop_sum["families"]:
                    delta_kind = "FAMILY_OR_SUBTYPE_CHANGE"
                else:
                    delta_kind = "LOCUS_COUNT_CHANGE"
            prot_deltas.append({
                "candidate_id": pr_out["candidate_id"],
                "passage_id": key[0],
                "target_unit_id": key[1],
                "split": pr_out.get("split"),
                "compiled_ok": bool(pr_out.get("proposed_revision_compiled_ok")),
                "delta_kind": delta_kind,
                "original_summary": orig_sum,
                "proposed_summary": prop_sum,
            })

    # 3. Re-evaluate all 28 representational limitations in BGRG v2.2
    arch_register: List[Dict[str, Any]] = []
    for row in ledger:
        if row.get("issue_taxonomy") != "ACTUAL_REPRESENTATIONAL_LIMITATION":
            continue
        key = (row["passage_id"], row["target_unit_id"])
        rec = comp_by_key.get(key)
        # Check if v2.2 already compiled it or if it's a genuine v2.2 limitation
        phenom = " | ".join(row.get("reasons") or [])
        is_v21_tashbih_ctx = "cannot be faithfully represented in BGRG v2.1-Core" in phenom
        arch_register.append({
            "issue_id": row["issue_id"],
            "candidate_id": row.get("candidate_id"),
            "passage_id": row["passage_id"],
            "target_unit_id": row["target_unit_id"],
            "source_stream": row.get("source_stream"),
            "phenomenon": phenom[:300],
            "v22_assessment": "ADDRESSED_BY_V22_CONTEXT_DEPENDENCY" if is_v21_tashbih_ctx else "REQUIRES_BGRG_EXTENSION_OR_UNRESOLVED_SOURCE",
            "disposition": "HELD_REPRESENTATION",
            "affected_tasks": ["Task3", "Task4", "Task5", "TaskF"],
        })

    # 4. Update master_closure_ledger.jsonl dispositions
    for row in ledger:
        key = (row["passage_id"], row["target_unit_id"])
        inv = row["source_inventory"]
        if inv == "targeted_blocker_queue" and row.get("issue_taxonomy") == "DETERMINISTIC_MECHANICAL_CORRECTION":
            if key in recovered_keys or key in prot_recovered_keys:
                row["disposition"] = "RESOLVED_WITH_EVIDENCE"
                row["resolution_evidence"] = "Compiled cleanly in Phase 2 via lexicon_ids set fix / stream_pool / field_path migration."
            elif key in comp_by_key and not comp_by_key[key]["eligibility"].get("task_f_blocker"):
                row["disposition"] = "RESOLVED_WITH_EVIDENCE"
                row["resolution_evidence"] = "Already resolved in rc1-r2."
        elif inv == "protected_eval_maintenance_revisions" and key in prot_recovered_keys:
            row["disposition"] = "RESOLVED_WITH_EVIDENCE"
            row["resolution_evidence"] = "Protected revision compiled cleanly in Phase 2."
        elif row.get("issue_taxonomy") == "ACTUAL_REPRESENTATIONAL_LIMITATION":
            row["disposition"] = "HELD_REPRESENTATION"
        elif row.get("issue_taxonomy") == "DOCUMENTARY_AND_USAGE_RESTRICTION":
            row["disposition"] = "HELD_PENDING_DOCUMENTARY"

    write_jsonl(OUT_DIR / "master_closure_ledger.jsonl", ledger)
    write_jsonl(OUT_DIR / "architecture_limitation_register.jsonl", arch_register)
    write_jsonl(WORK_DIR / "bayan_complete_phase2.jsonl", list(comp_by_key.values()))
    write_jsonl(WORK_DIR / "protected_eval_maintenance_revisions_phase2.jsonl", updated_prot_revs)
    write_jsonl(OUT_DIR / "verified_revision_ledger.jsonl", revision_events)

    prot_report = {
        "total_targets": len(updated_prot_revs),
        "compiled_ok": sum(1 for p in updated_prot_revs if p.get("proposed_revision_compiled_ok")),
        "failed_compile": sum(1 for p in updated_prot_revs if not p.get("proposed_revision_compiled_ok")),
        "delta_kind_counts": dict(Counter(d["delta_kind"] for d in prot_deltas)),
        "deltas": prot_deltas,
    }
    (OUT_DIR / "protected_eval_delta_report.json").write_text(json.dumps(prot_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    ckpt = {
        "assignment_id": "BAYAN-025A",
        "phase": "PHASE_2_MECHANICAL_AND_REPRESENTATIONAL_CLOSURE",
        "generated_utc": now_utc,
        "stats": dict(stats),
        "protected_eval_compiled": prot_report["compiled_ok"],
        "protected_eval_failed": prot_report["failed_compile"],
        "protected_delta_counts": prot_report["delta_kind_counts"],
        "architecture_limitations_documented": len(arch_register),
        "ledger_dispositions": dict(Counter(r["disposition"] for r in ledger)),
    }
    (OUT_DIR / "phase2_mechanical_checkpoint.json").write_text(json.dumps(ckpt, indent=2) + "\n", encoding="utf-8")
    return ckpt


if __name__ == "__main__":
    print(json.dumps(run_phase2(), indent=2))
