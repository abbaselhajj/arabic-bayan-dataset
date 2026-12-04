#!/usr/bin/env python3
"""Deterministic consolidation CLI for BAYAN-012C-R1.

Accepts the original 619-record provisional snapshot, mandatory 200-record
BAYAN-012A replacements, and optional BAYAN-012G replacements (<= 100
non-Wave-001 targets). Produces validation reports, revision & duplicate
ledgers, leakage-aware experimental exports, and a refreshed reviewer snapshot.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import run_consolidation  # noqa: E402


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BAYAN-012C-R1 deterministic dataset consolidation builder"
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        required=True,
        help="Path to BAYAN_provisional_snapshot.zip or extracted snapshot directory",
    )
    parser.add_argument(
        "--bayan-012a",
        type=Path,
        required=True,
        help="Path to mandatory 200-record BAYAN-012A remediated_candidates.jsonl",
    )
    parser.add_argument(
        "--bayan-012g",
        type=Path,
        default=None,
        help="Optional path to BAYAN-012G replacement JSONL (<=100 non-Wave-001 targets)",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        required=True,
        help="Output directory for reports, ledgers, exports, and refreshed reviewer snapshot",
    )
    parser.add_argument(
        "--lexicon",
        type=Path,
        default=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        help="Path to frozen_urfiyya_lexicon.json",
    )
    parser.add_argument(
        "--reviewer-html",
        type=Path,
        default=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        help="Path to existing bayan_bgrg_reviewer.html",
    )
    parser.add_argument(
        "--reference-file",
        action="append",
        default=[],
        help="Optional calibration/benchmark reference as label=path (repeatable)",
    )
    parser.add_argument(
        "--no-reviewer-snapshot",
        action="store_true",
        help="Skip packaging the refreshed reviewer snapshot zip",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ref_files: dict[str, Path] = {}
    for item in args.reference_file:
        if "=" in item:
            k, v = item.split("=", 1)
            ref_files[k.strip()] = Path(v.strip())
    result = run_consolidation(
        snapshot_path=args.snapshot,
        bayan_012a_path=args.bayan_012a,
        bayan_012g_path=args.bayan_012g,
        out_dir=args.out_dir,
        lexicon_path=args.lexicon,
        reviewer_html_path=args.reviewer_html,
        repo_root=REPO_ROOT,
        reference_files=ref_files or None,
        build_reviewer_snapshot=not args.no_reviewer_snapshot,
    )
    vr = result["validation_report"]
    summary = {
        "inventory_counts": vr["inventory_counts"],
        "compiler_eligibility": vr["compiler_eligibility"],
        "deduplication_and_leakage": vr["deduplication_and_leakage"],
        "export_fidelity_valid": result["fidelity_report"]["is_valid"],
        "exported_components_total": result["fidelity_report"]["exported_components_total"],
        "proposed_split_counts": result["split_manifest"]["split_counts"],
        "grouped_cv_feasible": result["grouped_cv_manifest"]["feasible"],
        "reviewer_snapshot_valid": (
            vr["reviewer_snapshot_validation"]["store_validation_valid"]
            if vr.get("reviewer_snapshot_validation")
            else None
        ),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
