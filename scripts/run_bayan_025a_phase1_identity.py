#!/usr/bin/env python3
"""BAYAN-025A Phase 1: Freeze rc1-r2 baseline and build master_closure_ledger.jsonl."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.consolidation import load_jsonl, write_jsonl  # noqa: E402
from run_bayan_019e_delta import _load_jsonl_skip_comments  # noqa: E402
from run_bayan_023c_reconciliation import _build_full_provenance_index, _resolve_exclusions  # noqa: E402

SCRATCH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
RC1_R2_DIR = SCRATCH / "output/BAYAN-023C/BAYAN_internal_enriched_v0.9.0-rc1-r2"
INCOMING_DIR = SCRATCH / "incoming"
LEDGERS_DIR = SCRATCH / "ledgers"
OUT_DIR = SCRATCH / "output/BAYAN-025A"


def run_phase1() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prov_idx = _build_full_provenance_index(INCOMING_DIR, LEDGERS_DIR)

    complete = load_jsonl(RC1_R2_DIR / "bayan_complete.jsonl")
    comp_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in complete}
    elig = load_jsonl(RC1_R2_DIR / "task_specific_eligibility_manifest.jsonl")
    elig_by_key = {(e["passage_id"], e["target_unit_id"]): e for e in elig}

    blockers = load_jsonl(RC1_R2_DIR / "targeted_blocker_queue.jsonl")
    spec = load_jsonl(RC1_R2_DIR / "bounded_specialist_adjudication_package.jsonl")
    pend_017v = _load_jsonl_skip_comments(RC1_R2_DIR / "pending_017v_sol_queue.jsonl")
    held_ext = load_jsonl(RC1_R2_DIR / "held_external_records.jsonl")
    quar = load_jsonl(RC1_R2_DIR / "quarantined.jsonl")
    prot_revs = load_jsonl(RC1_R2_DIR / "protected_eval_maintenance_revisions.jsonl")

    # Also load 023A/023B/023C reconciliation ledger for input aliases
    reconcil = load_jsonl(RC1_R2_DIR / "incoming_identity_reconciliation_ledger.jsonl")
    aliases_by_key: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    for r in reconcil:
        if r.get("candidate_id"):
            aliases_by_key[(r["passage_id"], r["target_unit_id"])].add(r["candidate_id"])
    for r in complete:
        if r.get("candidate_id"):
            aliases_by_key[(r["passage_id"], r["target_unit_id"])].add(r["candidate_id"])

    ledger_rows: List[Dict[str, Any]] = []
    iss_seq = 0

    def _next_id() -> str:
        nonlocal iss_seq
        iss_seq += 1
        return f"BAYAN-ISS-{iss_seq:04d}"

    # 1. All 625 blocker queue entries
    for idx, b in enumerate(blockers):
        pid = b.get("passage_id") or ""
        tuid = b.get("target_unit_id") or ""
        cid = b.get("candidate_id") or ""
        key = (pid, tuid)
        er = elig_by_key.get(key, {})
        comp = comp_by_key.get(key, {})
        mf, excl = _resolve_exclusions(prov_idx, cid=cid, pid=pid, src_stream=b.get("source_stream") or "", wave=er.get("wave") or "")
        ledger_rows.append({
            "issue_id": _next_id(),
            "source_inventory": "targeted_blocker_queue",
            "source_index": idx,
            "passage_id": pid,
            "target_unit_id": tuid,
            "canonical_annotation_id": comp.get("annotation_id"),
            "candidate_id": cid or comp.get("candidate_id"),
            "candidate_aliases": sorted(aliases_by_key.get(key, set())),
            "source_stream": b.get("source_stream"),
            "issue_taxonomy": b.get("blocker_category"),
            "affected_fields": b.get("unresolved_fields") or [],
            "reasons": b.get("reasons") or [],
            "model_family_provenance": mf,
            "excluded_model_families": excl,
            "protection_status": er.get("protection_status"),
            "store_layer": er.get("store_layer"),
            "disposition": "OPEN",
            "resolution_evidence": None,
        })

    # 2. All 62 specialist entries (link to blocker if same (pid, tuid))
    blocker_keys = {(b.get("passage_id") or "", b.get("target_unit_id") or "") for b in blockers}
    for idx, s in enumerate(spec):
        pid = s.get("passage_id") or ""
        tuid = s.get("target_unit_id") or ""
        key = (pid, tuid)
        er = elig_by_key.get(key, {})
        ledger_rows.append({
            "issue_id": _next_id(),
            "source_inventory": "bounded_specialist_adjudication_package",
            "source_index": idx,
            "passage_id": pid,
            "target_unit_id": tuid,
            "canonical_annotation_id": (comp_by_key.get(key) or {}).get("annotation_id"),
            "candidate_id": s.get("candidate_id"),
            "candidate_aliases": sorted(aliases_by_key.get(key, set())),
            "source_stream": s.get("source_stream"),
            "issue_taxonomy": "SUBSTANTIVE_LINGUISTIC_DISPUTE",
            "affected_fields": s.get("disputed_fields") or [],
            "reasons": s.get("reasons") or [],
            "model_family_provenance": s.get("model_family_provenance"),
            "excluded_model_families": s.get("excluded_model_families") or [],
            "protection_status": er.get("protection_status"),
            "store_layer": er.get("store_layer"),
            "disposition": "OPEN" if key not in blocker_keys else "DUPLICATE_SUPERSEDED_WITH_LINK",
            "linked_to_inventory": "targeted_blocker_queue" if key in blocker_keys else None,
            "resolution_evidence": None,
        })

    # 3. Pending 017V (11 entries)
    for idx, p17 in enumerate(pend_017v):
        pid = p17.get("passage_id") or ""
        tuid = p17.get("target_unit_id") or ""
        ledger_rows.append({
            "issue_id": _next_id(),
            "source_inventory": "pending_017v_sol_queue",
            "source_index": idx,
            "passage_id": pid,
            "target_unit_id": tuid,
            "candidate_id": p17.get("candidate_id"),
            "source_stream": "BAYAN-017V",
            "issue_taxonomy": "PENDING_017V_SOL_ADJUDICATION",
            "affected_fields": ["interpretations"],
            "reasons": ["Assigned separately to Sol in BAYAN-017V"],
            "model_family_provenance": "Neon",
            "excluded_model_families": ["Neon"],
            "disposition": "HELD_UNRESOLVED_LINGUISTIC",
            "resolution_evidence": "Preserved separately under BAYAN-017V; do not reassign.",
        })

    # 4. Held external records (66 entries)
    for idx, h in enumerate(held_ext):
        pid = h.get("passage_id") or ""
        tuid = h.get("target_unit_id") or ""
        cid = h.get("candidate_id") or ""
        ledger_rows.append({
            "issue_id": _next_id(),
            "source_inventory": "held_external_records",
            "source_index": idx,
            "passage_id": pid,
            "target_unit_id": tuid,
            "candidate_id": cid,
            "source_stream": h.get("assignment") or h.get("source_stream") or "EXTERNAL",
            "issue_taxonomy": "HELD_EXTERNAL_RECORD",
            "affected_fields": (h.get("candidate") or {}).get("unresolved_fields") or [],
            "reasons": h.get("quarantine_reasons") or [h.get("hold_reason") or h.get("reason") or "HELD_EXTERNAL"],
            "disposition": "OPEN",
            "resolution_evidence": None,
        })

    # 5. Historical quarantined records (79 entries)
    for idx, q in enumerate(quar):
        pid = q.get("passage_id") or ""
        tuid = q.get("target_unit_id") or "u0"
        cid = q.get("candidate_id") or ""
        ledger_rows.append({
            "issue_id": _next_id(),
            "source_inventory": "quarantined_historical",
            "source_index": idx,
            "passage_id": pid,
            "target_unit_id": tuid,
            "candidate_id": cid,
            "source_stream": "HISTORICAL_QUARANTINE",
            "issue_taxonomy": "HISTORICAL_QUARANTINE",
            "affected_fields": [],
            "reasons": q.get("reasons") or ["HISTORICAL_QUARANTINE"],
            "disposition": "HELD_UNRESOLVED_LINGUISTIC",
            "resolution_evidence": "Historical baseline quarantine record preserved.",
        })

    # 6. Protected eval maintenance failed compilations (118 entries) + compiled (172 entries)
    for idx, pr in enumerate(prot_revs):
        pid = pr.get("passage_id") or ""
        tuid = pr.get("target_unit_id") or ""
        ok = bool(pr.get("proposed_revision_compiled_ok"))
        ledger_rows.append({
            "issue_id": _next_id(),
            "source_inventory": "protected_eval_maintenance_revisions",
            "source_index": idx,
            "passage_id": pid,
            "target_unit_id": tuid,
            "canonical_annotation_id": pr.get("original_annotation_id"),
            "candidate_id": pr.get("candidate_id"),
            "source_stream": f"PROTECTED_{pr.get('assignment')}",
            "issue_taxonomy": "PROTECTED_EVAL_MAINTENANCE",
            "affected_fields": [] if ok else ["proposed_revision"],
            "reasons": [] if ok else (pr.get("quarantine_reasons") or ["PROTECTED_COMPILE_FAILED"]),
            "protection_status": "EVALUATION_MAINTENANCE_PROTECTED",
            "disposition": "RESOLVED_WITH_EVIDENCE" if ok else "OPEN",
            "resolution_evidence": "Compiled in separate protected evaluation revision layer" if ok else None,
        })

    write_jsonl(OUT_DIR / "master_closure_ledger.jsonl", ledger_rows)

    ckpt = {
        "assignment_id": "BAYAN-025A",
        "phase": "PHASE_1_IDENTITY_AND_MASTER_LEDGER",
        "generated_utc": now_utc,
        "baseline_version": "BAYAN_internal_enriched_v0.9.0-rc1-r2",
        "total_ledger_entries": len(ledger_rows),
        "by_source_inventory": dict(Counter(r["source_inventory"] for r in ledger_rows)),
        "by_disposition": dict(Counter(r["disposition"] for r in ledger_rows)),
        "distinct_targets_in_ledger": len({(r["passage_id"], r["target_unit_id"]) for r in ledger_rows if r.get("passage_id")}),
    }
    (OUT_DIR / "phase1_identity_checkpoint.json").write_text(json.dumps(ckpt, indent=2) + "\n", encoding="utf-8")
    return ckpt


if __name__ == "__main__":
    print(json.dumps(run_phase1(), indent=2))
