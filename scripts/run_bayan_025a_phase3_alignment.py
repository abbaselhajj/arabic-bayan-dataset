#!/usr/bin/env python3
"""BAYAN-025A Phase 3: Sidecar Closure and Comprehensive Alignment Verification."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Set, Tuple

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.consolidation import load_jsonl, write_jsonl  # noqa: E402
from run_bayan_019a_consolidation import (  # noqa: E402
    DISP_CORRECTION_REQ,
    DISP_EVAL_PROTECTED,
    DISP_INTERNAL_SILVER,
    DISP_REVIEWED_SILVER,
    DISP_UNRESOLVED,
    _sidecar_is_complete_for_task_f,
)
from run_bayan_023c_reconciliation import _sidecar_aligns_with_ann  # noqa: E402

SCRATCH = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
OUT_DIR = SCRATCH / "output/BAYAN-025A"
WORK_DIR = OUT_DIR / "_work"


def run_phase3() -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    records = load_jsonl(WORK_DIR / "bayan_complete_phase2.jsonl")
    ledger = load_jsonl(OUT_DIR / "master_closure_ledger.jsonl")

    stats = Counter()
    mismatch_details: List[Dict[str, Any]] = []
    schema_errors_count = 0

    for rec in records:
        ann = rec["annotation"]
        sc = rec.get("arabic_interpretation_sidecar")
        er = rec["eligibility"]
        if sc is None:
            stats["missing_sidecar"] += 1
            continue

        # Structural schema check
        sc_probe = {k: v for k, v in sc.items() if k not in ("original_sidecar_passage_id", "original_sidecar_annotation_id")}
        if list(validator.iter_errors(sc_probe)):
            schema_errors_count += 1

        # Deterministic locus/family alignment check
        aligned, msg = _sidecar_aligns_with_ann(sc, ann)
        is_eval_prot = (
            er.get("experimental_partition") in ("dev", "test_provisional")
            or er.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED
            or er.get("leakage_group_eval_protected") is True
        )
        if aligned:
            if sc.get("annotation_id") != ann["annotation_id"]:
                sc["original_sidecar_annotation_id"] = sc.get("annotation_id")
                sc["annotation_id"] = ann["annotation_id"]
                stats["reconciled_after_phase2_recovery"] += 1
            stats["aligned"] += 1
            if er.get("task_f_blocker") == "SIDECAR_ANNOTATION_SEMANTIC_MISMATCH" and not is_eval_prot:
                sc_ok, sc_blk = _sidecar_is_complete_for_task_f(sc, ann)
                rev = (sc.get("readiness_status") or {}).get("review")
                er["task_f_training_eligible"] = bool(sc_ok)
                er["task_f_blocker"] = sc_blk
                er["task_f_disposition"] = (DISP_REVIEWED_SILVER if rev in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED") else DISP_INTERNAL_SILVER) if sc_ok else (DISP_UNRESOLVED if rev == "UNRESOLVED" else DISP_CORRECTION_REQ)
                stats["task_f_restored_after_alignment"] += 1
        else:
            stats["genuine_mismatch"] += 1
            if not is_eval_prot:
                er["task_f_training_eligible"] = False
                er["task_f_blocker"] = "SIDECAR_ANNOTATION_SEMANTIC_MISMATCH"
                er["task_f_disposition"] = DISP_CORRECTION_REQ
            mismatch_details.append({
                "passage_id": rec["passage_id"],
                "target_unit_id": rec["target_unit_id"],
                "candidate_id": rec.get("candidate_id"),
                "wave": er.get("wave"),
                "mismatch_reason": msg,
            })

    aligned_keys = {(r["passage_id"], r["target_unit_id"]) for r in records if r.get("arabic_interpretation_sidecar") and r["eligibility"].get("task_f_blocker") != "SIDECAR_ANNOTATION_SEMANTIC_MISMATCH"}
    for row in ledger:
        if any("SIDECAR_ANNOTATION_SEMANTIC_MISMATCH" in x for x in (row.get("reasons") or [])):
            k = (row["passage_id"], row["target_unit_id"])
            if k in aligned_keys:
                row["disposition"] = "RESOLVED_WITH_EVIDENCE"
                row["resolution_evidence"] = "Sidecar aligned cleanly after Phase 2 mechanical recovery."
            else:
                row["disposition"] = "HELD_UNRESOLVED_LINGUISTIC"

    write_jsonl(WORK_DIR / "bayan_complete_phase3.jsonl", records)
    write_jsonl(OUT_DIR / "master_closure_ledger.jsonl", ledger)

    align_report = {
        "assignment_id": "BAYAN-025A",
        "phase": "PHASE_3_SIDECAR_CLOSURE",
        "generated_utc": now_utc,
        "total_records_checked": len(records),
        "sidecar_schema_errors": schema_errors_count,
        "stats": dict(stats),
        "remaining_mismatches_count": len(mismatch_details),
        "remaining_mismatches_sample": mismatch_details[:25],
        "automated_check_limitations": [
            "Deterministic checks verify JSON schema, locus_id coverage, bayan_family set equality, and non-empty Arabic prose.",
            "Automated checks cannot verify subtle semantic fidelity between Arabic prose explanations and rhetorical component spans; this is covered by the stratified 60-target blind QA audit in Phase 4."
        ],
    }
    (OUT_DIR / "sidecar_alignment_report.json").write_text(json.dumps(align_report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    ckpt = {
        "assignment_id": "BAYAN-025A",
        "phase": "PHASE_3_SIDECAR_CLOSURE",
        "generated_utc": now_utc,
        "stats": dict(stats),
        "sidecar_schema_errors": schema_errors_count,
        "remaining_mismatches": len(mismatch_details),
    }
    (OUT_DIR / "phase3_alignment_checkpoint.json").write_text(json.dumps(ckpt, indent=2) + "\n", encoding="utf-8")
    return ckpt


if __name__ == "__main__":
    print(json.dumps(run_phase3(), indent=2))
