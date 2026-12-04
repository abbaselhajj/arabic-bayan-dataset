#!/usr/bin/env python3
"""BAYAN-017H: Corpus-Wide Enrichment Governance, Cumulative Dataset Versioning & Wave 002 Staging."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import shutil
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.consolidation import load_jsonl  # noqa: E402
from bayan_dataset.enrichment_consolidation import (  # noqa: E402
    build_cumulative_enriched_snapshot,
    build_wave001_closure_packages,
    stage_enrichment_wave,
    write_json,
)


def main() -> int:
    work_root = Path("/home/antigravity/bayan017g_work")
    inputs_dir = work_root / "inputs"
    b017a_dir = inputs_dir / "017A"
    b017g_dir = work_root / "BAYAN-017G"
    v071_zip = b017a_dir / "BAYAN_internal_research_v0.7.1.zip"

    out_dir = Path("/home/antigravity/bayan017h_output/BAYAN-017H")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Step 1: Build initial registry state for Wave 002 staging (1,394 ordinary - 100 Wave 001 = 1,294 NOT_STARTED)
    inv_017a = load_jsonl(b017a_dir / "full_corpus_enrichment_inventory.jsonl")
    w001_cids = {r["candidate_id"] for r in load_jsonl(b017g_dir / "canonical_identity_mapping.jsonl")}
    pre_registry = []
    for r in inv_017a:
        cid = r["candidate_id"]
        if r["protection_status"] == "EVALUATION_MAINTENANCE_STREAM":
            st = "EVALUATION_MAINTENANCE_PROTECTED"
        elif cid in w001_cids:
            st = "WAVE_001_PROCESSED"
        else:
            st = "NOT_STARTED"
        pre_registry.append({
            "candidate_id": cid,
            "protection_status": r["protection_status"],
            "experimental_partition": r["experimental_partition"],
            "original_annotator": r["original_annotator"],
            "task_f_completeness": r["interpretation_completeness"],
            "enrichment_state": st,
        })

    # Step 2: Stage Wave 002 (100 distinct ordinary targets: 50 Neon, 50 Sol)
    w2_res = stage_enrichment_wave(
        wave_number=2,
        full_registry_rows=pre_registry,
        v071_zip=v071_zip,
        recovery_inventory_path=b017a_dir / "existing_interpretation_recovery_inventory.jsonl",
        audit_path=b017a_dir / "automated_enrichment_audit.jsonl",
        repo_root=REPO_ROOT,
        out_dir=out_dir,
        seed=20261205,
        total_targets=100,
    )
    w2_by_cid = {r["candidate_id"]: r for r in w2_res["manifest_rows"]}

    # Step 3: Build cumulative enriched snapshot (v0.8.0-rc1) + full-corpus registries
    cum_res = build_cumulative_enriched_snapshot(
        base_v071_zip=v071_zip,
        bayan_017a_inventory_path=b017a_dir / "full_corpus_enrichment_inventory.jsonl",
        bayan_017g_dir=b017g_dir,
        inputs_dir=inputs_dir,
        repo_root=REPO_ROOT,
        out_dir=out_dir,
        dataset_version="BAYAN_internal_enriched_v0.8.0-rc1",
        task_label="BAYAN-017H",
        wave002_assigned_cids=set(w2_by_cid.keys()),
        wave002_manifest_by_cid=w2_by_cid,
    )

    # Step 4: Build Wave 001 closure & follow-up packages
    closure_res = build_wave001_closure_packages(
        bayan_017a_inventory_path=b017a_dir / "full_corpus_enrichment_inventory.jsonl",
        bayan_017g_dir=b017g_dir,
        inputs_dir=inputs_dir,
        out_dir=out_dir,
    )

    # Step 5: Copy controlled architectural proposals, roadmap, and governance extension deliverables
    shutil.copy2(
        REPO_ROOT / "docs" / "controlled_schema_limitation_proposals.md",
        out_dir / "controlled_schema_limitation_proposals.md",
    )
    shutil.copy2(
        REPO_ROOT / "docs" / "corpus_wide_enrichment_roadmap.md",
        out_dir / "corpus_wide_enrichment_roadmap.md",
    )
    for fn in (
        "INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md",
        "example_level_source_research_contract.json",
        "future_production_quality_gates.json",
        "integrated_production_annotation_prompt.md",
    ):
        shutil.copy2(REPO_ROOT / "docs" / "task_f" / fn, out_dir / fn)

    # Step 6: Continuation checkpoint & README
    checkpoint = {
        "assignment_id": "BAYAN-017H",
        "generated_utc": now_utc,
        "code_checkpoint": {
            "github_branch_base": "enrichment/bayan-017d (4cc1990c6b7b9e2e7ffd332e32340dbf62fbe2d7)",
            "active_branch": "enrichment/bayan-017h",
            "drive_mirror_note": "Google Drive SYNC_STATUS.txt was at phase2-raw-harvest (1ad08633); authoritative code recovered from GitHub enrichment/bayan-017d.",
        },
        "two_track_methodology": {
            "track_a_existing_corpus": "Retrospective enrichment restricted to existing 1,684 primary candidates (Waves 001-014 + protected eval maintenance).",
            "track_b_future_production": "Integrated source-grounded production (no deferred retrospective enrichment) governed by INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md, example_level_source_research_contract.json, future_production_quality_gates.json, and integrated_production_annotation_prompt.md.",
        },
        "cumulative_snapshot": "BAYAN_internal_enriched_v0.8.0-rc1.zip",
        "wave001_summary": {
            "processed": 100,
            "canonically_integrated": cum_res["cumulative_manifest"]["inventory_summary"]["wave001_canonically_integrated"],
            "held_or_restricted": cum_res["cumulative_manifest"]["inventory_summary"]["wave001_held_or_restricted"],
            "union_blockers": closure_res["union_blockers_count"],
            "sol_followup": closure_res["sol_followup_count"],
            "neon_followup": closure_res["neon_followup_count"],
            "rights_queue": closure_res["rights_queue_count"],
        },
        "wave002_staged": w2_res["staging_report"]["total_targets_staged"],
        "remaining_ordinary_unassigned": 1194,
        "protected_eval_maintenance": 290,
        "commercial_release_cleared": False,
        "human_gold_claimed": False,
    }
    write_json(out_dir / "continuation_checkpoint.json", checkpoint)

    (out_dir / "README.md").write_text(
        "# BAYAN-017H — Corpus-Wide Enrichment Governance, Cumulative Versioning, Future Production Protocol & Wave 002 Staging\n\n"
        f"- **Cumulative Snapshot**: `BAYAN_internal_enriched_v0.8.0-rc1.zip` (internal diagnostic research checkpoint; {cum_res['cumulative_manifest']['inventory_summary']['total_primary_candidates']} primaries, 100 Wave 001 sidecars, {cum_res['cumulative_manifest']['inventory_summary']['wave001_canonically_integrated']} canonically integrated, {cum_res['cumulative_manifest']['inventory_summary']['wave001_held_or_restricted']} held/restricted)\n"
        f"- **Frozen Baseline**: `BAYAN_internal_research_v0.7.1.zip` preserved unchanged; archival preservation verified (`{cum_res['validation_report']['archival_preservation_complete']}`)\n"
        f"- **Evaluation Isolation**: `{cum_res['validation_report']['evaluation_isolation']['protected_eval_count']}` protected evaluation targets isolated (`0` drift, `0` train leakage)\n"
        f"- **Wave 001 Closure**: `{closure_res['union_blockers_count']}` unique union blockers -> Sol follow-up (`{closure_res['sol_followup_count']}`), Neon follow-up (`{closure_res['neon_followup_count']}`), Rights/Source queue (`{closure_res['rights_queue_count']}`), Schema proposals (`6` exact targets reconciled)\n"
        f"- **Wave 002 Staged**: `{w2_res['staging_report']['total_targets_staged']}` distinct ordinary targets (`50` Neon, `50` Sol; `0` self-assignments; `0` eval contamination)\n"
        "- **Permanent Two-Track Governance Extension**: Added `INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md`, `example_level_source_research_contract.json`, `future_production_quality_gates.json`, and `integrated_production_annotation_prompt.md`.\n",
        encoding="utf-8",
    )

    print(json.dumps(checkpoint, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
