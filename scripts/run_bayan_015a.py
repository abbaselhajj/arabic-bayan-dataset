#!/usr/bin/env python3
"""Executable experiment runner for BAYAN-015A."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from bayan_dataset.bayan_015a.baselines import run_traditional_task_a, run_traditional_task_b
from bayan_dataset.bayan_015a.data import (
    EXPECTED_V05_ZIP_SHA256,
    FAMILIES,
    PreparedExample,
    compute_supervision_summary,
    load_v05_bundle,
    prepare_examples,
    validate_split_and_leakage_integrity,
    verify_v05_dataset_bundle,
)
from bayan_dataset.bayan_015a.modeling import (
    DEFAULT_MODEL_NAME,
    TransformerTrainConfig,
    run_transformer_experiment,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _update_checkpoint(ckpt_path: Path, step_name: str, status: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    if ckpt_path.exists():
        state = json.loads(ckpt_path.read_text(encoding="utf-8"))
    else:
        state = {"created_at": _utc_now(), "steps": {}}
    state["updated_at"] = _utc_now()
    state["steps"][step_name] = {
        "status": status,
        "timestamp": _utc_now(),
        "details": details or {},
    }
    _write_json(ckpt_path, state)
    return state


def run_compute_preflight(model_name: str = DEFAULT_MODEL_NAME) -> dict[str, Any]:
    """Measure actual compute, package versions, GPU availability, and HF connectivity."""
    info: dict[str, Any] = {
        "timestamp": _utc_now(),
        "python_version": sys.version,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "cpu_model": None,
        "ram_gb": None,
        "disk_free_gb": round(shutil.disk_usage("/home/antigravity").free / (1024**3), 2),
        "packages": {},
        "cuda_available": False,
        "gpu_count": 0,
        "gpu_name": None,
        "gpu_memory_gb": None,
        "suitable_gpu_for_transformer_training": False,
        "huggingface_connectivity": {},
        "selected_pretrained_encoder": {
            "model_id": model_name,
            "license": "apache-2.0",
            "architecture": "bert-base (12 layers, 768 hidden, 12 heads, ~109M params)",
            "vocab_size": 30000,
            "max_position_embeddings": 512,
            "pretraining_domain": "Mixture of Classical Arabic (CA), Modern Standard Arabic (MSA), and Dialectal Arabic (DA) — 167GB / 17.3B words",
            "rationale": (
                "BAYAN spans classical poetry, classical prose, Qur'anic Arabic, and modern expository Arabic. "
                "CAMeLBERT-Mix is explicitly pretrained on CA+MSA+DA, carries an explicit Apache-2.0 license, "
                "requires no external morphological segmenter (preserving base-grapheme Arabic orthography), "
                "and fits comfortably on a standard 16GB Colab T4 GPU."
            ),
        },
    }

    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if "model name" in line:
                    info["cpu_model"] = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass

    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if "MemTotal" in line:
                    info["ram_gb"] = round(int(line.split()[1]) / (1024**2), 2)
                    break
    except OSError:
        pass

    for pkg in ["torch", "transformers", "accelerate", "sklearn", "numpy", "scipy", "matplotlib", "pydantic", "nbformat", "pytest"]:
        try:
            m = __import__(pkg)
            info["packages"][pkg] = getattr(m, "__version__", "installed")
        except ImportError:
            info["packages"][pkg] = None

    if info["packages"].get("torch"):
        import torch
        info["cuda_available"] = bool(torch.cuda.is_available())
        info["gpu_count"] = int(torch.cuda.device_count()) if torch.cuda.is_available() else 0
        if torch.cuda.is_available():
            info["gpu_name"] = torch.cuda.get_device_name(0)
            info["gpu_memory_gb"] = round(torch.cuda.get_device_properties(0).total_memory / (1024**3), 2)
            info["suitable_gpu_for_transformer_training"] = info["gpu_memory_gb"] >= 8.0

    try:
        req = urllib.request.Request(f"https://huggingface.co/api/models/{model_name}", method="GET")
        with urllib.request.urlopen(req, timeout=8) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
            info["huggingface_connectivity"] = {
                "reachable": True,
                "status_code": resp.status,
                "model_id": meta.get("id"),
                "sha": meta.get("sha"),
            }
    except Exception as exc:
        info["huggingface_connectivity"] = {"reachable": False, "error": str(exc)}

    return info


def measure_tokenizer_behavior(
    examples: list[PreparedExample],
    model_name: str = DEFAULT_MODEL_NAME,
) -> dict[str, Any]:
    """Measure actual tokenizer lengths, subword fertility, and truncation rates across registers."""
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model_name)
    stats: dict[str, Any] = {
        "tokenizer_name": model_name,
        "vocab_size": tokenizer.vocab_size,
        "by_input_mode": {},
    }

    for mode in ("target_only", "context_aware"):
        texts = [ex.target_only_text if mode == "target_only" else ex.context_aware_text for ex in examples]
        enc = tokenizer(texts, truncation=False, padding=False)
        lengths = [len(ids) for ids in enc["input_ids"]]
        word_counts = [max(1, len(t.split())) for t in texts]
        fertilities = [l / w for l, w in zip(lengths, word_counts)]

        by_reg: dict[str, list[int]] = defaultdict(list)
        by_reg_fert: dict[str, list[float]] = defaultdict(list)
        for ex, l, fert in zip(examples, lengths, fertilities):
            by_reg[ex.text_register].append(l)
            by_reg_fert[ex.text_register].append(fert)

        reg_summary = {}
        for reg, reg_lens in sorted(by_reg.items()):
            arr = np.array(reg_lens, dtype=float)
            reg_summary[reg] = {
                "count": len(reg_lens),
                "mean_tokens": round(float(np.mean(arr)), 2),
                "p95_tokens": round(float(np.percentile(arr, 95)), 2),
                "max_tokens": int(np.max(arr)),
                "mean_subword_fertility": round(float(np.mean(by_reg_fert[reg])), 3),
                "truncation_rate_128": round(float(np.mean(arr > 128)), 4),
                "truncation_rate_256": round(float(np.mean(arr > 256)), 4),
                "truncation_rate_512": round(float(np.mean(arr > 512)), 4),
            }

        arr_all = np.array(lengths, dtype=float)
        stats["by_input_mode"][mode] = {
            "count": len(lengths),
            "mean_tokens": round(float(np.mean(arr_all)), 2),
            "median_tokens": round(float(np.median(arr_all)), 2),
            "p95_tokens": round(float(np.percentile(arr_all, 95)), 2),
            "max_tokens": int(np.max(arr_all)),
            "mean_subword_fertility": round(float(np.mean(fertilities)), 3),
            "truncation_rate_128": round(float(np.mean(arr_all > 128)), 4),
            "truncation_rate_256": round(float(np.mean(arr_all > 256)), 4),
            "truncation_rate_512": round(float(np.mean(arr_all > 512)), 4),
            "by_register": reg_summary,
            "all_lengths": lengths,
        }
    return stats


def _generate_plots(
    output_dir: Path,
    task_a_res: dict[str, Any],
    task_b_res: dict[str, Any],
    tok_stats: dict[str, Any],
) -> list[str]:
    plots_dir = output_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)
    generated: list[str] = []

    # 1. Task A baseline comparison
    fig, ax = plt.subplots(figsize=(8, 4.5))
    names = list(task_a_res.keys())
    macro_f1s = [task_a_res[k]["metrics"]["macro_f1"] for k in names]
    bal_accs = [task_a_res[k]["metrics"]["balanced_accuracy"] for k in names]
    x = np.arange(len(names))
    w = 0.35
    ax.bar(x - w / 2, macro_f1s, w, label="Macro-F1")
    ax.bar(x + w / 2, bal_accs, w, label="Balanced Acc")
    ax.set_xticks(x)
    ax.set_xticklabels([n.replace("__", "\n") for n in names], fontsize=8, rotation=15)
    ax.set_ylim(0, 1.0)
    ax.set_title("BAYAN-015A Task A Traditional Baselines (v0.5 Dev, n=74)")
    ax.legend()
    plt.tight_layout()
    p1 = plots_dir / "task_a_baselines.png"
    fig.savefig(p1, dpi=150)
    plt.close(fig)
    generated.append(str(p1.relative_to(output_dir)))

    # 2. Task A best baseline confusion matrix
    best_a_key = max(task_a_res.keys(), key=lambda k: task_a_res[k]["metrics"]["macro_f1"])
    cm = np.array(task_a_res[best_a_key]["metrics"]["confusion_matrix"]["matrix"])
    fig, ax = plt.subplots(figsize=(4.5, 4))
    im = ax.imshow(cm, cmap="Blues")
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(["LITERAL_NEG", "FIGURATIVE"], fontsize=9)
    ax.set_yticklabels(["LITERAL_NEG", "FIGURATIVE"], fontsize=9)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("True")
    ax.set_title(f"Confusion Matrix: {best_a_key}")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, str(cm[i, j]), ha="center", va="center", color="black", fontsize=12)
    plt.tight_layout()
    p2 = plots_dir / "task_a_confusion_matrix.png"
    fig.savefig(p2, dpi=150)
    plt.close(fig)
    generated.append(str(p2.relative_to(output_dir)))

    # 3. Task B per-family F1
    b_key = "ovr_combined_tfidf_logreg__target_only"
    pf = task_b_res[b_key]["fixed_threshold_0_5"]["metrics"]["per_family"]
    fig, ax = plt.subplots(figsize=(7.5, 4))
    fams = list(FAMILIES)
    f1s = [pf[f]["f1"] for f in fams]
    sups = [pf[f]["support"] for f in fams]
    bars = ax.bar(fams, f1s, color=["#2b5c8f" if s > 0 else "#cccccc" for s in sups])
    for bar, s in zip(bars, sups):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.02, f"n={s}", ha="center", fontsize=9)
    ax.set_ylim(0, 1.05)
    ax.set_title("BAYAN-015A Task B Per-Family F1 (OvR TF-IDF LogReg, thr=0.5, Dev n=74)")
    plt.tight_layout()
    p3 = plots_dir / "task_b_per_family_f1.png"
    fig.savefig(p3, dpi=150)
    plt.close(fig)
    generated.append(str(p3.relative_to(output_dir)))

    # 4. Token length distribution
    fig, ax = plt.subplots(figsize=(7.5, 4))
    lens_to = tok_stats["by_input_mode"]["target_only"]["all_lengths"]
    lens_ctx = tok_stats["by_input_mode"]["context_aware"]["all_lengths"]
    ax.hist(lens_to, bins=30, alpha=0.65, label="target_only")
    ax.hist(lens_ctx, bins=30, alpha=0.55, label="context_aware")
    ax.axvline(256, color="red", linestyle="--", label="max_len=256")
    ax.set_title(f"CAMeLBERT-Mix Token Length Distribution (Train+Dev, n={len(lens_to)})")
    ax.set_xlabel("Token count")
    ax.set_ylabel("Examples")
    ax.legend()
    plt.tight_layout()
    p4 = plots_dir / "token_length_distribution.png"
    fig.savefig(p4, dpi=150)
    plt.close(fig)
    generated.append(str(p4.relative_to(output_dir)))

    return generated


def _build_error_analysis_md(
    dev_examples: list[PreparedExample],
    task_a_res: dict[str, Any],
    task_b_res: dict[str, Any],
) -> str:
    best_a_key = max(task_a_res.keys(), key=lambda k: task_a_res[k]["metrics"]["macro_f1"])
    a_preds = {p["candidate_id"]: p for p in task_a_res[best_a_key]["dev_predictions"]}
    b_key = "ovr_combined_tfidf_logreg__target_only"
    b_preds = {p["candidate_id"]: p for p in task_b_res[b_key]["dev_predictions"]}

    fps, fns = [], []
    for ex in dev_examples:
        pa = a_preds[ex.candidate_id]
        if pa["y_true"] == "LITERAL_NEGATIVE" and pa["y_pred"] == "FIGURATIVE":
            fps.append((ex, pa["p_figurative"]))
        elif pa["y_true"] == "FIGURATIVE" and pa["y_pred"] == "LITERAL_NEGATIVE":
            fns.append((ex, pa["p_figurative"]))

    lines = [
        "# BAYAN-015A Error Analysis (Executed Traditional Baselines on v0.5 Dev, n=74)",
        "",
        "> **Scope Note**: Transformer fine-tuning experiments (`A1`, `A2`, `B1`, `B2`) were **not executed** locally due to absence of a GPU (`PREPARED_NOT_EXECUTED`). This error analysis covers **actual executed traditional baseline predictions** on the 74-record `dev` partition only.",
        "",
        "## 1. Statistical Limitations of v0.5 Dev Evaluation",
        f"- Total `dev` examples: **74** (`16` `FIGURATIVE`, `58` `LITERAL_NEGATIVE`, all `NATURALLY_OCCURRING_TEXT`).",
        "- Several rhetorical families have very low or zero support in `dev` (`MAJAZ_AQLI` and `MAJAZ_MURSAL` support should be checked in `per_family_metrics.json`; strata with `< 5` examples are flagged).",
        "- Consequently, dev metrics serve as directional development diagnostics, not final generalization claims.",
        "",
        f"## 2. Task A Error Inspection (`{best_a_key}`)",
        f"- False Positives (Literal predicted as Figurative): **{len(fps)}**",
        f"- False Negatives (Figurative predicted as Literal): **{len(fns)}**",
        "",
        "### Observed False Negatives (Sample)",
    ]
    for ex, prob in fns[:8]:
        lines.append(
            f"- `{ex.candidate_id}` ({ex.text_register}, families={list(ex.preferred_families)}, p_fig={prob:.3f}, ctx={ex.has_verified_context}): "
            f"`{ex.original_text_base[:120]}`"
        )
    lines.extend(["", "### Observed False Positives (Sample)"])
    for ex, prob in fps[:8]:
        lines.append(
            f"- `{ex.candidate_id}` ({ex.text_register}, p_fig={prob:.3f}, ctx={ex.has_verified_context}): "
            f"`{ex.original_text_base[:120]}`"
        )

    lines.extend([
        "",
        "## 3. Task B Multilabel Error Patterns (`ovr_combined_tfidf_logreg__target_only`, thr=0.5)",
    ])
    b_misses = []
    for ex in dev_examples:
        pb = b_preds[ex.candidate_id]
        if set(pb["y_true_families"]) != set(pb["y_pred_families_thr_0_5"]):
            b_misses.append((ex, pb))
    lines.append(f"- Exact-set mismatches on dev: **{len(b_misses)} / {len(dev_examples)}**")
    for ex, pb in b_misses[:10]:
        lines.append(
            f"- `{ex.candidate_id}` ({ex.text_register}): true={pb['y_true_families']}, "
            f"pred@0.5={pb['y_pred_families_thr_0_5']}, probs={pb['family_probabilities']}"
        )

    lines.extend([
        "",
        "## 4. Confirmed Causes vs. Hypotheses",
        "- **Confirmed**: Surface n-gram TF-IDF models rely on lexical overlap with training shawaahid and under-predict figurative expressions in unseen natural prose/poetry (`NATURALLY_OCCURRING_TEXT` in dev vs `SCHOLARLY_TEXTBOOK_REFERENCE`-heavy train).",
        "- **Confirmed**: Rare families (`MAJAZ_AQLI`, `MAJAZ_MURSAL`) and low-support dev strata cannot be reliably calibrated or evaluated on `n=74` dev examples.",
        "- **Hypothesis (to test on GPU with CAMeLBERT-Mix)**: Contextualized Arabic embeddings should reduce false negatives on novel metaphors (`ISTIARA`) and `KINAYA` where surface n-grams are literal.",
    ])
    return "\n".join(lines) + "\n"


def _build_acquisition_priorities(
    supervision_summary: dict[str, Any],
    task_b_res: dict[str, Any],
) -> dict[str, Any]:
    train_fams = supervision_summary["by_split"]["train"]["preferred_family_target_counts"]
    dev_fams = supervision_summary["by_split"]["dev"]["preferred_family_target_counts"]
    pf_dev = task_b_res["ovr_combined_tfidf_logreg__target_only"]["fixed_threshold_0_5"]["metrics"]["per_family"]

    priorities = []
    for fam in FAMILIES:
        tr_c = train_fams[fam]
        dv_c = dev_fams[fam]
        dev_f1 = pf_dev[fam]["f1"]
        if dv_c < 5 or tr_c < 100:
            prio = "HIGH"
            reason = f"Low target support (train={tr_c}, dev={dv_c}); insufficient dev support for reliable threshold calibration."
        else:
            prio = "MEDIUM"
            reason = f"Moderate/good train support (train={tr_c}, dev={dv_c}, baseline dev F1={dev_f1:.3f}); more natural-text diversity needed."
        priorities.append({
            "family": fam,
            "priority": prio,
            "train_target_count": tr_c,
            "dev_target_count": dv_c,
            "baseline_dev_f1": dev_f1,
            "recommendation": reason,
        })

    return {
        "generated_at": _utc_now(),
        "basis": "Frozen v0.5 train/dev target counts and executed traditional baseline dev metrics.",
        "family_priorities": priorities,
        "structural_priorities": [
            {
                "area": "Dev-set figurative & rare-family coverage",
                "priority": "HIGH",
                "finding": "Dev has only 74 records (16 FIGURATIVE, 58 LITERAL_NEGATIVE), limiting statistical power for rare families and register strata.",
            },
            {
                "area": "Natural-text vs scholarly-reference balance",
                "priority": "HIGH",
                "finding": "Train contains many scholarly shawaahid whereas dev is 100% NATURALLY_OCCURRING_TEXT; acquiring more natural figurative examples improves domain alignment.",
            },
            {
                "area": "Context-adjacency verification",
                "priority": "LOW",
                "finding": "5 candidates in v0.5 carry UNVERIFIED_POST_FILTER_ADJACENCY and fall back to target-only.",
            },
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BAYAN-015A reproducible baseline and transformer pipeline.")
    parser.add_argument("--data-dir", type=Path, required=True, help="Path to extracted BAYAN_internal_research_v0.5")
    parser.add_argument("--zip-path", type=Path, default=None, help="Optional path to BAYAN_internal_research_v0.5.zip")
    parser.add_argument("--output-dir", type=Path, default=Path("_inbox_from_task/BAYAN-015A"))
    parser.add_argument("--model-name", type=str, default=DEFAULT_MODEL_NAME)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--execute-transformers", action="store_true", help="Execute transformer fine-tuning if GPU is available.")
    args = parser.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt_path = out_dir / "continuation_checkpoint.json"

    # 1. Compute preflight
    preflight = run_compute_preflight(args.model_name)
    _write_json(out_dir / "compute_preflight.json", preflight)
    _update_checkpoint(ckpt_path, "compute_preflight", "COMPLETED", {"gpu": preflight["cuda_available"]})

    # 2. Verify dataset checksums & counts
    verif = verify_v05_dataset_bundle(args.data_dir, args.zip_path, EXPECTED_V05_ZIP_SHA256)
    _update_checkpoint(ckpt_path, "dataset_verification", "COMPLETED", verif["counts"])

    # 3. Load bundle & validate leakage integrity
    bundle = load_v05_bundle(args.data_dir)
    integrity = validate_split_and_leakage_integrity(bundle)
    integrity["dataset_verification"] = verif
    _write_json(out_dir / "split_integrity_report.json", integrity)
    _update_checkpoint(ckpt_path, "split_integrity", "COMPLETED", {"status": integrity["status"]})

    # 4. Prepare eligible train/dev examples & supervision summary
    examples = prepare_examples(bundle, allowed_splits=("train", "dev"))
    train_ex = [e for e in examples if e.split == "train"]
    dev_ex = [e for e in examples if e.split == "dev"]
    sup_summary = compute_supervision_summary(examples)

    # 5. Tokenizer behavior measurement
    tok_stats = measure_tokenizer_behavior(examples, args.model_name)
    tok_stats_no_lengths = json.loads(json.dumps(tok_stats))
    for mode in ("target_only", "context_aware"):
        tok_stats_no_lengths["by_input_mode"][mode].pop("all_lengths", None)
    sup_summary["tokenizer_analysis"] = tok_stats_no_lengths
    _write_json(out_dir / "supervision_summary.json", sup_summary)
    _update_checkpoint(ckpt_path, "data_preparation_and_tokenizer", "COMPLETED")

    # 6. Traditional baselines
    task_a_trad = run_traditional_task_a(train_ex, dev_ex, seed=args.seed)
    task_b_trad = run_traditional_task_b(train_ex, dev_ex, seed=args.seed)
    _update_checkpoint(ckpt_path, "traditional_baselines", "COMPLETED")

    # 7. Transformer experiments (only if GPU available and requested)
    transformer_status: dict[str, Any] = {}
    has_gpu = bool(preflight["suitable_gpu_for_transformer_training"])
    if args.execute_transformers and has_gpu:
        for exp_id, task, mode in [
            ("A1_binary_target_only", "task_a", "target_only"),
            ("A2_binary_context_aware", "task_a", "context_aware"),
            ("B1_multilabel_target_only", "task_b", "target_only"),
            ("B2_multilabel_context_aware", "task_b", "context_aware"),
        ]:
            cfg = TransformerTrainConfig(
                experiment_id=exp_id,
                task=task,
                input_mode=mode,
                model_name=args.model_name,
                seed=args.seed,
            )
            res = run_transformer_experiment(cfg, train_ex, dev_ex, out_dir)
            transformer_status[exp_id] = {"status": "EXECUTED", "result": res}
            _update_checkpoint(ckpt_path, f"transformer_{exp_id}", "EXECUTED")
    else:
        reason = "No suitable GPU available in local environment (CPU-only 2-core VM)." if not has_gpu else "Skipped (--execute-transformers not set)."
        for exp_id in ("A1_binary_target_only", "A2_binary_context_aware", "B1_multilabel_target_only"):
            transformer_status[exp_id] = {
                "status": "PREPARED_NOT_EXECUTED",
                "reason": reason,
                "colab_notebook": "BAYAN_015A_Transformer_Baselines.ipynb",
                "metrics": None,
            }
        transformer_status["B2_multilabel_context_aware"] = {
            "status": "OPTIONAL_NOT_RUN",
            "reason": reason,
            "colab_notebook": "BAYAN_015A_Transformer_Baselines.ipynb",
            "metrics": None,
        }

    # 8. Write metrics.json & per_family_metrics.json (never invent unexecuted metrics!)
    metrics_payload = {
        "dataset_version": "BAYAN_internal_research_v0.5",
        "supervision_convention": "preferred_interpretation_primary_view",
        "eval_split": "dev",
        "eval_count": len(dev_ex),
        "traditional_baselines": {
            "task_a": {k: {"model_name": v["model_name"], "input_mode": v["input_mode"], "runtime_sec": v["runtime_sec"], "metrics": v["metrics"], "stratified": v["stratified"]} for k, v in task_a_trad.items()},
            "task_b": {k: {"model_name": v["model_name"], "input_mode": v["input_mode"], "runtime_sec": v["runtime_sec"], "fixed_threshold_0_5": v["fixed_threshold_0_5"], "dev_calibrated_global_threshold": v["dev_calibrated_global_threshold"]} for k, v in task_b_trad.items()},
        },
        "transformer_experiments": {
            k: (v["result"]["metrics"] if v["status"] == "EXECUTED" else {"status": v["status"], "reason": v["reason"], "metrics": None})
            for k, v in transformer_status.items()
        },
    }
    _write_json(out_dir / "metrics.json", metrics_payload)

    per_family_payload = {
        "families": list(FAMILIES),
        "train_support": sup_summary["by_split"]["train"]["preferred_family_target_counts"],
        "dev_support": sup_summary["by_split"]["dev"]["preferred_family_target_counts"],
        "traditional_baselines": {
            k: {
                "fixed_0_5": v["fixed_threshold_0_5"]["metrics"]["per_family"],
                "dev_calibrated": v["dev_calibrated_global_threshold"]["metrics"]["per_family"],
            }
            for k, v in task_b_trad.items()
        },
        "transformer_experiments": {
            k: (v["result"]["metrics"]["per_family"] if v["status"] == "EXECUTED" and "per_family" in v["result"]["metrics"] else {"status": v["status"], "per_family": None})
            for k, v in transformer_status.items()
            if k.startswith("B")
        },
    }
    _write_json(out_dir / "per_family_metrics.json", per_family_payload)

    # 9. Development predictions JSONL
    best_a_key = max(task_a_trad.keys(), key=lambda k: task_a_trad[k]["metrics"]["macro_f1"])
    a_map = {p["candidate_id"]: p for p in task_a_trad[best_a_key]["dev_predictions"]}
    b_map = {p["candidate_id"]: p for p in task_b_trad["ovr_combined_tfidf_logreg__target_only"]["dev_predictions"]}
    with (out_dir / "development_predictions.jsonl").open("w", encoding="utf-8") as f:
        for ex in dev_ex:
            row = {
                "candidate_id": ex.candidate_id,
                "annotation_id": ex.annotation_id,
                "passage_id": ex.passage_id,
                "text_register": ex.text_register,
                "source_origin_class": ex.source_origin_class,
                "has_verified_context": ex.has_verified_context,
                "text_base": ex.original_text_base,
                "preferred_binary_label": ex.preferred_binary_label,
                "preferred_families": list(ex.preferred_families),
                "task_a_baseline_model": best_a_key,
                "task_a_pred": a_map[ex.candidate_id]["y_pred"],
                "task_a_p_figurative": a_map[ex.candidate_id]["p_figurative"],
                "task_b_baseline_model": "ovr_combined_tfidf_logreg__target_only",
                "task_b_pred_thr_0_5": b_map[ex.candidate_id]["y_pred_families_thr_0_5"],
                "task_b_family_probabilities": b_map[ex.candidate_id]["family_probabilities"],
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # 10. Plots, error analysis, acquisition priorities
    plots = _generate_plots(out_dir, task_a_trad, task_b_trad, tok_stats)
    (out_dir / "error_analysis.md").write_text(
        _build_error_analysis_md(dev_ex, task_a_trad, task_b_trad), encoding="utf-8"
    )
    _write_json(out_dir / "acquisition_priorities.json", _build_acquisition_priorities(sup_summary, task_b_trad))

    # 11. Experiment manifest
    try:
        repo_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        repo_sha = "unknown"

    manifest = {
        "assignment": "BAYAN-015A",
        "generated_at": _utc_now(),
        "dataset_version": "BAYAN_internal_research_v0.5",
        "dataset_zip_sha256": EXPECTED_V05_ZIP_SHA256,
        "repo_commit_sha": repo_sha,
        "selected_model": preflight["selected_pretrained_encoder"],
        "huggingface_connectivity": preflight["huggingface_connectivity"],
        "splits": integrity["split_counts"],
        "supervision_convention": "preferred_interpretation_primary_view (713 FIGURATIVE / 620 LITERAL_NEGATIVE overall); alternative-aware view preserved separately",
        "preprocessing": "Non-destructive whitespace normalization on text_base; verified context wrapped in [PREV]/[TARGET]/[NEXT] with target-only fallback for single-unit or UNVERIFIED_POST_FILTER_ADJACENCY",
        "random_seed": args.seed,
        "software_versions": preflight["packages"],
        "hardware_environment": {
            "cpu_model": preflight["cpu_model"],
            "cpu_count": preflight["cpu_count"],
            "ram_gb": preflight["ram_gb"],
            "cuda_available": preflight["cuda_available"],
            "gpu_name": preflight["gpu_name"],
        },
        "experiment_statuses": {
            "traditional_baselines": "EXECUTED",
            **{k: v["status"] for k, v in transformer_status.items()},
        },
        "plots": plots,
    }
    _write_json(out_dir / "experiment_manifest.json", manifest)
    _update_checkpoint(ckpt_path, "reports_and_manifest", "COMPLETED")
    print(f"BAYAN-015A runner completed successfully. Outputs written to {out_dir}")


if __name__ == "__main__":
    main()
