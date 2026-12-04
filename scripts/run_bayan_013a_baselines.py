#!/usr/bin/env python3
"""Reproducible entrypoint for BAYAN-013A executable NLP baselines."""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import scipy
import sklearn

from bayan_dataset.baselines.data import (
    FAMILIES,
    build_cv_folds,
    load_dataset_bundle,
    verify_dataset_bundle,
)
from bayan_dataset.baselines.task_a_detection import run_task_a_cv
from bayan_dataset.baselines.task_b_multilabel import run_task_b_cv
from bayan_dataset.baselines.task_c_loci import run_task_c_cv
from bayan_dataset.baselines.task_d_components import run_task_d_cv
from bayan_dataset.baselines.task_e_implicit import run_task_e_sanity_baseline


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _save_plots(
    out_dir: Path,
    task_a_res: dict[str, Any],
    task_b_res: dict[str, Any],
) -> list[str]:
    plots_dir = out_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []

    # 1. Task A comparison bar chart (Macro-F1 & Balanced Accuracy)
    variants = task_a_res["variants"]
    names = list(variants.keys())
    macro_f1s = [variants[k]["overall"]["macro_f1"] for k in names]
    bal_accs = [variants[k]["overall"]["balanced_accuracy"] for k in names]

    fig, ax = plt.subplots(figsize=(11, 5))
    x = np.arange(len(names))
    w = 0.38
    ax.bar(x - w / 2, macro_f1s, width=w, label="Macro-F1")
    ax.bar(x + w / 2, bal_accs, width=w, label="Balanced Accuracy")
    ax.set_xticks(x)
    ax.set_xticklabels(names, rotation=35, ha="right", fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("Score")
    ax.set_title("BAYAN-013A Task A: Figurative vs Literal Detection (5-Fold Grouped CV)")
    ax.legend()
    plt.tight_layout()
    p1 = plots_dir / "task_a_model_comparison.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    saved.append(str(p1.relative_to(out_dir)))

    # 2. Confusion matrix for best Task A variant (by macro_f1)
    best_key = max(variants.keys(), key=lambda k: variants[k]["overall"]["macro_f1"])
    cm = np.array(variants[best_key]["overall"]["confusion_matrix"]["matrix"])
    labels = variants[best_key]["overall"]["confusion_matrix"]["labels"]
    fig, ax = plt.subplots(figsize=(5, 4))
    im = ax.imshow(cm, cmap="Blues")
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_yticklabels(labels, fontsize=8)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title(f"Task A Confusion Matrix ({best_key})")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", color="black", fontsize=12)
    fig.colorbar(im, ax=ax)
    plt.tight_layout()
    p2 = plots_dir / "task_a_best_confusion_matrix.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    saved.append(str(p2.relative_to(out_dir)))

    # 3. Task B per-family F1 for ovr_logreg_direct vs detect_then_ovr_logreg
    fig, ax = plt.subplots(figsize=(8, 4))
    fams = list(FAMILIES)
    x = np.arange(len(fams))
    f1_dir = [task_b_res["variants"]["ovr_logreg_direct"]["overall"]["per_family"][f]["f1"] for f in fams]
    f1_det = [task_b_res["variants"]["detect_then_ovr_logreg"]["overall"]["per_family"][f]["f1"] for f in fams]
    sups = [task_b_res["variants"]["ovr_logreg_direct"]["overall"]["per_family"][f]["support"] for f in fams]
    ax.bar(x - 0.18, f1_dir, width=0.36, label="ovr_logreg_direct")
    ax.bar(x + 0.18, f1_det, width=0.36, label="detect_then_ovr_logreg")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{f}\n(n={s})" for f, s in zip(fams, sups)], fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("F1")
    ax.set_title("BAYAN-013A Task B: Per-Family F1 (5-Fold Grouped CV)")
    ax.legend()
    plt.tight_layout()
    p3 = plots_dir / "task_b_per_family_f1.png"
    fig.savefig(p3, dpi=150)
    plt.close(fig)
    saved.append(str(p3.relative_to(out_dir)))

    return saved


def _build_error_analysis(
    task_a_res: dict[str, Any],
    task_b_res: dict[str, Any],
    task_c_res: dict[str, Any],
    task_d_res: dict[str, Any],
) -> str:
    variants = task_a_res["variants"]
    best_a = max(variants.keys(), key=lambda k: variants[k]["overall"]["macro_f1"])
    a_oofs = [r for r in task_a_res["oof_predictions"] if r["variant"] == best_a]
    fps = [r for r in a_oofs if r["y_true"] == "LITERAL_NEGATIVE" and r["y_pred"] == "FIGURATIVE"]
    fns = [r for r in a_oofs if r["y_true"] == "FIGURATIVE" and r["y_pred"] == "LITERAL_NEGATIVE"]

    c_preds = [r for r in task_c_res["predictions"] if r["variant"] == "token_window_logreg"]
    excessive: list[dict[str, Any]] = []
    insufficient: list[dict[str, Any]] = []
    missed: list[dict[str, Any]] = []
    for r in c_preds:
        g_loci = r["gold_loci"]
        p_loci = r["predicted_loci"]
        if not g_loci and p_loci:
            excessive.append(r)
        elif g_loci and not p_loci:
            missed.append(r)
        elif g_loci and p_loci:
            g_len = sum(sl["end"] - sl["start"] for loc in g_loci for sl in loc["slices"])
            p_len = sum(sp["end"] - sp["start"] for sp in p_loci)
            if p_len < g_len:
                insufficient.append(r)
            elif p_len > g_len:
                excessive.append(r)

    lines = [
        "# BAYAN-013A Out-of-Fold Error Analysis",
        "",
        f"Best Task A model analyzed: `{best_a}` (Macro-F1 = {variants[best_a]['overall']['macro_f1']:.4f}, Balanced Acc = {variants[best_a]['overall']['balanced_accuracy']:.4f}).",
        "",
        "## 1. Task A Error Breakdown",
        f"- False Positives (Literal predicted as Figurative): {len(fps)}",
        f"- False Negatives (Figurative predicted as Literal): {len(fns)}",
        "",
        "### Sample False Positives",
    ]
    for r in fps[:5]:
        lines.append(f"- `{r['candidate_id']}` ({r['text_register']}): {r['text_base'][:120]}")
    lines.append("")
    lines.append("### Sample False Negatives")
    for r in fns[:5]:
        lines.append(f"- `{r['candidate_id']}` ({r['text_register']}): {r['text_base'][:120]}")

    lines.extend([
        "",
        "## 2. Task C Span Error Examples (`token_window_logreg`)",
        f"- Excessive spans (predicted on literal or wider than gold): {len(excessive)}",
        f"- Insufficient spans (predicted narrower than gold): {len(insufficient)}",
        f"- Missed spans (gold locus present, zero spans predicted): {len(missed)}",
        "",
        "### Excessive Span Examples",
    ])
    for r in excessive[:3]:
        lines.append(f"- `{r['candidate_id']}` ({r['text_register']}): pred={[(p['text'], p['family']) for p in r['predicted_loci']]} | gold_count={len(r['gold_loci'])}")
    lines.append("")
    lines.append("### Insufficient Span Examples")
    for r in insufficient[:3]:
        lines.append(f"- `{r['candidate_id']}` ({r['text_register']}): pred={[(p['text'], p['family']) for p in r['predicted_loci']]} | gold={[ [s['text'] for s in l['slices']] for l in r['gold_loci'] ]}")
    lines.append("")
    lines.append("### Missed Span Examples")
    for r in missed[:3]:
        lines.append(f"- `{r['candidate_id']}` ({r['text_register']}): gold={[ (l['family'], [s['text'] for s in l['slices']]) for l in r['gold_loci'] ]} | text={r['text_base'][:100]}")

    lines.extend([
        "",
        "## 3. Root-Cause Associations & Corpus Wave Recommendations",
        "1. **Class & Register Imbalance**: Training has 372 figurative vs 200 literal negatives (and 166 scholarly textbook references), whereas the 96-record natural-text CV set has 68 literal negatives and 28 figurative targets (71 MSA_EXPOSITORY, 21 CLASSICAL_POETRY, 4 CLASSICAL_PROSE).",
        "2. **Absent/Rare Families in Natural-Text CV**: `KINAYA` has 0 instances in the 96-record CV set (64 in full 572), and `MAJAZ_MURSAL` has only 1 instance in CV (33 in full 572). Expanding natural-text `KINAYA` and `MAJAZ_MURSAL` coverage should be top priority for the next corpus wave.",
        "3. **Classical vs Modern Arabic**: Classical poetry/prose relies on rare lexical items and elliptical syntax, whereas MSA expository texts contain many conventionalized/dead metaphors (hard negatives) that trigger false positives in lexical TF-IDF models.",
        "4. **Missing Context**: Short target units without surrounding `units` lose `qarina` cues needed to distinguish literal vs figurative usage.",
        "5. **Boundary & Discontinuous Spans**: Contiguous token classifiers cannot emit discontinuous multi-slice loci (27/476 in full corpus) and often under- or over-shoot clitic boundaries.",
        "",
        "> Note: No annotations were modified based on model disagreement.",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BAYAN-013A executable NLP baselines.")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("/home/antigravity/bayan_data/extracted/BAYAN_internal_research_v0.1"),
        help="Path to extracted BAYAN_internal_research_v0.1 directory.",
    )
    parser.add_argument(
        "--zip-path",
        type=Path,
        default=Path("/home/antigravity/bayan_data/BAYAN_internal_research_v0.1.zip"),
        help="Path to BAYAN_internal_research_v0.1.zip for checksum verification.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("_inbox_from_task/BAYAN-013A"),
        help="Directory to write internal research deliverables.",
    )
    parser.add_argument("--seed", type=int, default=42, help="Deterministic random seed.")
    args = parser.parse_args()

    t0 = time.perf_counter()
    np.random.seed(args.seed)

    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = out_dir / "continuation_checkpoint.json"
    checkpoint: dict[str, Any] = {
        "task": "BAYAN-013A",
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "seed": args.seed,
        "completed_stages": [],
    }

    # 1. Integrity verification & data loading
    verification = verify_dataset_bundle(args.data_dir, zip_path=args.zip_path)
    bundle = load_dataset_bundle(args.data_dir)
    folds = build_cv_folds(bundle)
    checkpoint["completed_stages"].append("dataset_verification_and_splits")
    _write_json(checkpoint_path, checkpoint)

    # 2. Task A
    t_a0 = time.perf_counter()
    task_a_res = run_task_a_cv(bundle, folds, seed=args.seed)
    t_a = round(time.perf_counter() - t_a0, 3)
    checkpoint["completed_stages"].append("task_a_detection")
    _write_json(checkpoint_path, checkpoint)

    # 3. Task B
    t_b0 = time.perf_counter()
    task_b_res = run_task_b_cv(bundle, folds, seed=args.seed)
    t_b = round(time.perf_counter() - t_b0, 3)
    checkpoint["completed_stages"].append("task_b_multilabel")
    _write_json(checkpoint_path, checkpoint)

    # 4. Task C
    t_c0 = time.perf_counter()
    task_c_res = run_task_c_cv(bundle, folds, seed=args.seed)
    t_c = round(time.perf_counter() - t_c0, 3)
    checkpoint["completed_stages"].append("task_c_loci")
    _write_json(checkpoint_path, checkpoint)

    # 5. Task D
    t_d0 = time.perf_counter()
    task_d_res = run_task_d_cv(bundle, folds, seed=args.seed)
    t_d = round(time.perf_counter() - t_d0, 3)
    checkpoint["completed_stages"].append("task_d_components")
    _write_json(checkpoint_path, checkpoint)

    # 6. Task E
    t_e0 = time.perf_counter()
    task_e_res = run_task_e_sanity_baseline(bundle, folds)
    t_e = round(time.perf_counter() - t_e0, 3)
    checkpoint["completed_stages"].append("task_e_implicit_contract")
    checkpoint["finished_utc"] = datetime.now(timezone.utc).isoformat()
    _write_json(checkpoint_path, checkpoint)

    total_runtime = round(time.perf_counter() - t0, 3)

    # Save predictions
    _write_jsonl(
        out_dir / "out_of_fold_predictions.jsonl",
        task_a_res["oof_predictions"] + task_b_res["oof_predictions"],
    )
    _write_jsonl(out_dir / "locus_predictions.jsonl", task_c_res["predictions"])
    _write_jsonl(out_dir / "component_predictions.jsonl", task_d_res["predictions"])

    # Save metrics.json and fold_metrics.json
    metrics_payload = {
        "task_a": {k: v["overall"] for k, v in task_a_res["variants"].items()},
        "task_b": {k: v["overall"] for k, v in task_b_res["variants"].items()},
        "task_c": {
            k: {
                "overall": v["overall"],
                "discontinuous_simplification_note": v["discontinuous_simplification_note"],
            }
            for k, v in task_c_res["variants"].items()
        },
        "task_d": {
            "offset_audit": task_d_res["offset_audit"],
            "prioritized_roles": task_d_res["prioritized_roles"],
            "variants": {
                k: {
                    "oracle_conditioned": v["oracle_conditioned"],
                    "overall": v["overall"],
                }
                for k, v in task_d_res["variants"].items()
            },
        },
        "task_e": task_e_res,
    }
    _write_json(out_dir / "metrics.json", metrics_payload)

    fold_metrics_payload = {
        "cv_fold_inventories": [f.inventory for f in folds],
        "task_a": {k: v["folds"] for k, v in task_a_res["variants"].items()},
        "task_b": {k: v["folds"] for k, v in task_b_res["variants"].items()},
        "task_c": {k: v["folds"] for k, v in task_c_res["variants"].items()},
        "task_d": {k: v["folds"] for k, v in task_d_res["variants"].items()},
    }
    _write_json(out_dir / "fold_metrics.json", fold_metrics_payload)

    plot_files = _save_plots(out_dir, task_a_res, task_b_res)

    manifest_payload = {
        "experiment": "BAYAN-013A",
        "seed": args.seed,
        "runtime_seconds": {
            "total": total_runtime,
            "task_a": t_a,
            "task_b": t_b,
            "task_c": t_c,
            "task_d": t_d,
            "task_e": t_e,
        },
        "environment": {
            "python": sys.version,
            "platform": platform.platform(),
            "scikit_learn": sklearn.__version__,
            "numpy": np.__version__,
            "scipy": scipy.__version__,
            "pandas": pd.__version__,
            "matplotlib": matplotlib.__version__,
        },
        "dataset_verification": verification,
        "evaluation_protocol": {
            "primary_protocol": "5-fold grouped CV over 96 eligible NATURALLY_OCCURRING_TEXT records across 47 leakage groups",
            "training_augmentation_policy": "All non-held-out records among the 572 compiled annotations (including scholarly and reserved records) with zero leakage-group overlap with eval",
            "provisional_disclaimer": "AI-reviewed research candidates; not human gold-standard ground truth. Provisional 15-record test set was not used for optimization.",
        },
        "plots": plot_files,
    }
    _write_json(out_dir / "experiment_manifest.json", manifest_payload)

    error_md = _build_error_analysis(task_a_res, task_b_res, task_c_res, task_d_res)
    (out_dir / "error_analysis.md").write_text(error_md, encoding="utf-8")

    # Summary & reproducibility docs
    best_a_key = max(task_a_res["variants"], key=lambda k: task_a_res["variants"][k]["overall"]["macro_f1"])
    best_a = task_a_res["variants"][best_a_key]["overall"]
    best_b_key = max(task_b_res["variants"], key=lambda k: task_b_res["variants"][k]["overall"]["micro_f1"])
    best_b = task_b_res["variants"][best_b_key]["overall"]
    c_tok = task_c_res["variants"]["token_window_logreg"]["overall"]
    d_ora = task_d_res["variants"]["oracle_locus_conditioned"]["overall"]
    d_e2e = task_d_res["variants"]["end_to_end_target_unit"]["overall"]

    summary_md = "\n".join([
        "# BAYAN-013A Experiment Summary",
        "",
        "> **Internal Research Use Only** — Results are measured over AI-reviewed provisional candidates in 5-fold grouped CV (96 natural-text records, 47 leakage groups), not human gold-standard ground truth.",
        "",
        "## Key Measured Results",
        f"- **Task A (Best: `{best_a_key}`)**: Accuracy = {best_a['accuracy']:.4f}, Balanced Acc = {best_a['balanced_accuracy']:.4f}, Macro-F1 = {best_a['macro_f1']:.4f}",
        f"- **Task B (Best: `{best_b_key}`)**: Micro-F1 = {best_b['micro_f1']:.4f}, Macro-F1 (all 5) = {best_b['macro_f1_all_5']:.4f}, Macro-F1 (present) = {best_b['macro_f1_present_only']:.4f}, Exact-Match = {best_b['exact_match_ratio']:.4f}",
        f"- **Task C (`token_window_logreg`)**: Exact Typed F1 = {c_tok['exact_typed']['f1']:.4f}, Overlap (IoU>=0.5) Typed F1 = {c_tok['overlap_iou05_typed']['f1']:.4f}, Boundary IoU>=0.5 F1 = {c_tok['boundary_iou05_untyped']['f1']:.4f}",
        f"- **Task D (Oracle-locus vs End-to-end)**: Oracle Exact F1 = {d_ora['exact_typed']['f1']:.4f} (IoU>=0.5 F1 = {d_ora['overlap_iou05_typed']['f1']:.4f}) vs End-to-End Exact F1 = {d_e2e['exact_typed']['f1']:.4f} (IoU>=0.5 F1 = {d_e2e['overlap_iou05_typed']['f1']:.4f})",
        f"- **Task E (Contract & Sanity Check)**: {task_e_res['contract']['total_implicit_components']} ELIDED_CONCEPT items, {task_e_res['contract']['fabricated_span_violations']} fabricated span violations; sanity role-majority Token F1 = {task_e_res['sanity_baseline_oracle_role_majority']['token_f1']:.4f}",
        "",
        f"Total runtime: {total_runtime:.2f}s (seed={args.seed}).",
    ]) + "\n"
    (out_dir / "experiment_summary.md").write_text(summary_md, encoding="utf-8")

    repro_md = "\n".join([
        "# BAYAN-013A Reproducibility Instructions",
        "",
        "```bash",
        "pip install -e \".[dev]\"",
        "pip install scikit-learn numpy scipy pandas matplotlib",
        "pytest -q",
        "python scripts/run_bayan_013a_baselines.py \\",
        f"  --data-dir {args.data_dir} \\",
        f"  --zip-path {args.zip_path} \\",
        "  --output-dir _inbox_from_task/BAYAN-013A \\",
        "  --seed 42",
        "```",
    ]) + "\n"
    (out_dir / "REPRODUCIBILITY.md").write_text(repro_md, encoding="utf-8")

    print(f"BAYAN-013A completed in {total_runtime:.2f}s. Best Task A: {best_a_key} (Macro-F1={best_a['macro_f1']:.4f})")


if __name__ == "__main__":
    main()
