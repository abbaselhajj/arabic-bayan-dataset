"""Evaluation metrics and stratified evaluation for BAYAN-015A Tasks A and B."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

from bayan_dataset.bayan_015a.data import FAMILIES, PreparedExample

COMMON_FAMILIES: frozenset[str] = frozenset({"ISTIARA", "TASHBIH", "KINAYA"})
RARE_FAMILIES: frozenset[str] = frozenset({"MAJAZ_AQLI", "MAJAZ_MURSAL"})


def compute_task_a_metrics(
    y_true: list[str],
    y_pred: list[str],
) -> dict[str, Any]:
    """Compute Task A binary figurative-language detection metrics."""
    labels = ["LITERAL_NEGATIVE", "FIGURATIVE"]
    acc = float(accuracy_score(y_true, y_pred))
    present = sorted(set(y_true))
    bal_acc = float(balanced_accuracy_score(y_true, y_pred)) if len(present) > 1 else acc
    macro_f1 = float(f1_score(y_true, y_pred, labels=labels, average="macro", zero_division=0))

    p, r, f1, sup = precision_recall_fscore_support(
        y_true, y_pred, labels=labels, zero_division=0
    )
    cm = confusion_matrix(y_true, y_pred, labels=labels)

    per_class = {}
    for idx, lbl in enumerate(labels):
        per_class[lbl] = {
            "precision": round(float(p[idx]), 6),
            "recall": round(float(r[idx]), 6),
            "f1": round(float(f1[idx]), 6),
            "support": int(sup[idx]),
        }

    return {
        "n_eval": len(y_true),
        "accuracy": round(acc, 6),
        "balanced_accuracy": round(bal_acc, 6),
        "macro_f1": round(macro_f1, 6),
        "per_class": per_class,
        "confusion_matrix": {
            "labels": labels,
            "matrix": cm.tolist(),
            "tn": int(cm[0, 0]),
            "fp": int(cm[0, 1]),
            "fn": int(cm[1, 0]),
            "tp": int(cm[1, 1]),
        },
        "low_support_warning": len(y_true) < 10,
    }


def compute_task_b_metrics(
    y_true_families: list[list[str] | tuple[str, ...]],
    y_pred_families: list[list[str] | tuple[str, ...]],
    families: tuple[str, ...] = FAMILIES,
) -> dict[str, Any]:
    """Compute Task B 5-family multilabel metrics, reporting both fixed-5 and supported-only macro-F1."""
    n = len(y_true_families)
    fam_to_idx = {f: i for i, f in enumerate(families)}

    y_true_bin = np.zeros((n, len(families)), dtype=int)
    y_pred_bin = np.zeros((n, len(families)), dtype=int)
    for i in range(n):
        for f in y_true_families[i]:
            if f in fam_to_idx:
                y_true_bin[i, fam_to_idx[f]] = 1
        for f in y_pred_families[i]:
            if f in fam_to_idx:
                y_pred_bin[i, fam_to_idx[f]] = 1

    micro_f1 = float(f1_score(y_true_bin, y_pred_bin, average="micro", zero_division=0)) if n > 0 else 0.0
    macro_f1_all5 = float(f1_score(y_true_bin, y_pred_bin, average="macro", zero_division=0)) if n > 0 else 0.0

    exact_matches = sum(
        1 for i in range(n) if set(y_true_families[i]) == set(y_pred_families[i])
    )
    exact_set_match = (exact_matches / n) if n > 0 else 0.0

    per_family: dict[str, dict[str, Any]] = {}
    supported_f1s: list[float] = []
    supported_families: list[str] = []
    unsupported_families: list[str] = []

    for j, fam in enumerate(families):
        yt = y_true_bin[:, j]
        yp = y_pred_bin[:, j]
        tp = int(np.sum((yt == 1) & (yp == 1)))
        fp = int(np.sum((yt == 0) & (yp == 1)))
        fn = int(np.sum((yt == 1) & (yp == 0)))
        tn = int(np.sum((yt == 0) & (yp == 0)))
        sup = tp + fn
        prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

        if sup == 0:
            status = "ABSENT_IN_EVAL"
            unsupported_families.append(fam)
        elif sup < 5:
            status = "LOW_SUPPORT_LT5"
            supported_families.append(fam)
            supported_f1s.append(f1)
        else:
            status = "EVALUATED"
            supported_families.append(fam)
            supported_f1s.append(f1)

        per_family[fam] = {
            "precision": round(prec, 6),
            "recall": round(rec, 6),
            "f1": round(f1, 6),
            "support": sup,
            "pred_positive_count": tp + fp,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "tn": tn,
            "status": status,
        }

    macro_f1_supported = (
        float(sum(supported_f1s) / len(supported_f1s)) if supported_f1s else 0.0
    )

    common_f1s = [per_family[f]["f1"] for f in families if f in COMMON_FAMILIES and per_family[f]["support"] > 0]
    rare_f1s = [per_family[f]["f1"] for f in families if f in RARE_FAMILIES and per_family[f]["support"] > 0]

    return {
        "n_eval": n,
        "micro_f1": round(micro_f1, 6),
        "macro_f1_all_5_families": round(macro_f1_all5, 6),
        "macro_f1_supported_families": round(macro_f1_supported, 6),
        "supported_families": supported_families,
        "unsupported_families": unsupported_families,
        "exact_set_match": round(exact_set_match, 6),
        "exact_set_matches_count": exact_matches,
        "common_families_macro_f1": round(sum(common_f1s) / len(common_f1s), 6) if common_f1s else None,
        "rare_families_macro_f1": round(sum(rare_f1s) / len(rare_f1s), 6) if rare_f1s else None,
        "per_family": per_family,
    }


def compute_stratified_metrics(
    examples: list[PreparedExample],
    task_a_preds: list[str] | None = None,
    task_b_preds: list[list[str]] | None = None,
) -> dict[str, Any]:
    """Compute stratified metrics across register, origin, multiplicity, and context availability."""
    strata: dict[str, dict[str, list[int]]] = {
        "by_register": defaultdict(list),
        "by_source_origin": defaultdict(list),
        "by_target_multiplicity": defaultdict(list),
        "by_context_availability": defaultdict(list),
    }

    for i, ex in enumerate(examples):
        strata["by_register"][ex.text_register].append(i)
        strata["by_source_origin"][ex.source_origin_class].append(i)
        n_fam = len(ex.preferred_families)
        if n_fam == 0:
            mult_key = "LITERAL_NEGATIVE"
        elif n_fam == 1:
            mult_key = "SINGLE_FAMILY"
        else:
            mult_key = "MULTILABEL_GT1"
        strata["by_target_multiplicity"][mult_key].append(i)
        ctx_key = "VERIFIED_CONTEXT" if ex.has_verified_context else "TARGET_ONLY_FALLBACK"
        strata["by_context_availability"][ctx_key].append(i)

    out: dict[str, Any] = {}
    for group_name, buckets in strata.items():
        group_res: dict[str, Any] = {}
        for key, idxs in sorted(buckets.items()):
            entry: dict[str, Any] = {
                "support": len(idxs),
                "low_support_warning": len(idxs) < 5,
            }
            if task_a_preds is not None:
                yt = [examples[i].preferred_binary_label for i in idxs]
                yp = [task_a_preds[i] for i in idxs]
                entry["task_a"] = compute_task_a_metrics(yt, yp)
            if task_b_preds is not None:
                yt_b = [examples[i].preferred_families for i in idxs]
                yp_b = [task_b_preds[i] for i in idxs]
                entry["task_b"] = compute_task_b_metrics(yt_b, yp_b)
            group_res[key] = entry
        out[group_name] = group_res
    return out
