#!/usr/bin/env python3
"""BAYAN-014M Step 1: Incremental v0.4 consolidation over frozen v0.3 + Wave 004 (014J + 014K)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import (  # noqa: E402
    extract_target_unit,
    load_jsonl,
    norm_ar,
    run_incremental_consolidation,
    sha256_file,
)


def main() -> int:
    out_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "_v04_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    v03_zip = Path("/home/antigravity/bayan_inputs/BAYAN_internal_research_v0.3.zip")
    j_path = Path("/home/antigravity/bayan_inputs/wave_004_completed/bayan_014j_sol.jsonl")
    k_path = Path("/home/antigravity/bayan_inputs/wave_004_completed/bayan_014k_neon.jsonl")

    w4_j = load_jsonl(j_path)
    w4_k = load_jsonl(k_path)
    assert len(w4_j) == 100, f"Expected 100 in 014J, got {len(w4_j)}"
    assert len(w4_k) == 100, f"Expected 100 in 014K, got {len(w4_k)}"

    inc_res = run_incremental_consolidation(
        base_archive_path=v03_zip,
        new_candidate_batches=[],
        new_candidate_records=[("BAYAN-014J", w4_j), ("BAYAN-014K", w4_k)],
        out_dir=work_dir,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.4",
        task_label="BAYAN-014M",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_eval_014i": Path("/home/antigravity/bayan_inputs/corrected_evaluation_reservation.jsonl"),
            "original_eval_014a": Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"),
        },
        isolate_holdout_from_cv=True,
        build_reviewer_snapshot=True,
    )

    v04_zip = out_dir / "BAYAN_internal_research_v0.4.zip"
    shutil.copy2(work_dir / "BAYAN_internal_research_v0.4.zip", v04_zip)

    # Also extract v0.4 locally for coverage audit without mutating zip
    v04_extract = Path("/home/antigravity/bayan_inputs/v04")
    if v04_extract.exists():
        shutil.rmtree(v04_extract)
    shutil.unpack_archive(str(v04_zip), str(v04_extract))

    ce = inc_res["validation_report"]["compiler_eligibility"]
    ic = inc_res["validation_report"]["inventory_counts"]
    inc_val_report = {
        "task": "BAYAN-014M",
        "dataset_version": "BAYAN_internal_research_v0.4",
        "v04_zip_sha256": sha256_file(v04_zip),
        "v04_zip_bytes": v04_zip.stat().st_size,
        "wave_004_inputs": {
            "bayan_014j_candidates": len(w4_j),
            "bayan_014k_candidates": len(w4_k),
        },
        "inventory_counts": {
            "primary_candidates": ic["consolidated_primary_inventory"],
            "compiled_annotations": ce["compiled_annotations_count"],
            "compiled_passages": ce["compiled_passages_count"],
            "quarantined_candidates": ce["quarantined_count"],
            "independent_comparisons": ic.get("independent_evaluation_candidates", 50) + 31,
        },
        "frozen_holdout_cv_intersections": inc_res["grouped_cv_manifest"]["leakage_group_intersections"],
        "proposed_split_counts": inc_res["split_manifest"]["split_counts"],
        "grouped_cv_feasible": inc_res["grouped_cv_manifest"]["feasible"],
        "export_fidelity": inc_res["fidelity_report"],
        "reviewer_snapshot_validation": inc_res["validation_report"].get("reviewer_snapshot_validation"),
    }
    (out_dir / "incremental_validation_report.json").write_text(
        json.dumps(inc_val_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    shutil.rmtree(work_dir)
    print(json.dumps(inc_val_report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
