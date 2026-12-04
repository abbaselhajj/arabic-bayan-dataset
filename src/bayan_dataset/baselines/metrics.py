"""Evaluation metrics for BAYAN-013A Tasks A, B, C, D, and E."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

from .data import FAMILIES


def _safe_prf(tp: int, fp: int, fn: int) -> dict[str, Any]:
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {
        "precision": round(prec, 6),
        "recall": round(rec, 6),
        "f1": round(f1, 6),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "support": tp + fn,
    }


def compute_task_a_metrics(
    y_true: list[str],
    y_pred: list[str],
    registers: list[str] | None = None,
) -> dict[str, Any]:
    """Compute Task A binary detection metrics, confusion matrix, and per-register breakdown."""
    labels = ["LITERAL_NEGATIVE", "FIGURATIVE"]
    acc = float(accuracy_score(y_true, y_pred))
    bal_acc = float(balanced_accuracy_score(y_true, y_pred))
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

    out: dict[str, Any] = {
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
    }

    if registers is not None:
        by_reg: dict[str, dict[str, Any]] = {}
        reg_indices: dict[str, list[int]] = defaultdict(list)
        for i, reg in enumerate(registers):
            reg_indices[reg].append(i)
        for reg, idxs in sorted(reg_indices.items()):
            yt_r = [y_true[i] for i in idxs]
            yp_r = [y_pred[i] for i in idxs]
            r_acc = float(accuracy_score(yt_r, yp_r))
            present_labels = sorted(set(yt_r))
            r_bal = (
                float(balanced_accuracy_score(yt_r, yp_r))
                if len(present_labels) > 1
                else r_acc
            )
            r_macro = float(
                f1_score(yt_r, yp_r, labels=labels, average="macro", zero_division=0)
            )
            rp, rr, rf1, rsup = precision_recall_fscore_support(
                yt_r, yp_r, labels=labels, zero_division=0
            )
            by_reg[reg] = {
                "support": len(idxs),
                "accuracy": round(r_acc, 6),
                "balanced_accuracy": round(r_bal, 6),
                "macro_f1": round(r_macro, 6),
                "figurative_support": int(rsup[1]),
                "literal_support": int(rsup[0]),
                "figurative_f1": round(float(rf1[1]), 6),
                "literal_f1": round(float(rf1[0]), 6),
            }
        out["per_register"] = by_reg

    return out


def compute_task_b_metrics(
    y_true_families: list[list[str]],
    y_pred_families: list[list[str]],
    families: tuple[str, ...] = FAMILIES,
) -> dict[str, Any]:
    """Compute Task B five-family multilabel metrics, distinguishing absent labels."""
    fam_to_idx = {f: i for i, f in enumerate(families)}
    n = len(y_true_families)
    yt = np.zeros((n, len(families)), dtype=int)
    yp = np.zeros((n, len(families)), dtype=int)
    for i, fams in enumerate(y_true_families):
        for f in fams:
            if f in fam_to_idx:
                yt[i, fam_to_idx[f]] = 1
    for i, fams in enumerate(y_pred_families):
        for f in fams:
            if f in fam_to_idx:
                yp[i, fam_to_idx[f]] = 1

    exact_matches = int(np.all(yt == yp, axis=1).sum())
    exact_match_ratio = exact_matches / n if n > 0 else 0.0

    micro_f1 = float(f1_score(yt, yp, average="micro", zero_division=0))
    macro_f1_all5 = float(f1_score(yt, yp, average="macro", zero_division=0))

    p, r, f1, sup = precision_recall_fscore_support(yt, yp, average=None, zero_division=0)
    per_family: dict[str, Any] = {}
    present_f1s: list[float] = []
    for idx, fam in enumerate(families):
        s_val = int(sup[idx])
        absent = s_val == 0
        pred_pos = int(yp[:, idx].sum())
        if not absent:
            present_f1s.append(float(f1[idx]))
        per_family[fam] = {
            "precision": round(float(p[idx]), 6),
            "recall": round(float(r[idx]), 6),
            "f1": round(float(f1[idx]), 6),
            "support": s_val,
            "predicted_positives": pred_pos,
            "absent_in_eval": absent,
        }

    macro_f1_present = float(np.mean(present_f1s)) if present_f1s else 0.0

    return {
        "n_eval": n,
        "exact_match_ratio": round(exact_match_ratio, 6),
        "exact_matches": exact_matches,
        "micro_f1": round(micro_f1, 6),
        "macro_f1_all_5": round(macro_f1_all5, 6),
        "macro_f1_present_only": round(macro_f1_present, 6),
        "present_families": [f for f in families if not per_family[f]["absent_in_eval"]],
        "absent_families": [f for f in families if per_family[f]["absent_in_eval"]],
        "per_family": per_family,
    }


def slices_to_char_set(slices: list[dict[str, Any]]) -> frozenset[tuple[str, int]]:
    """Convert a list of BaseSlice dicts (possibly discontinuous) to a char-position set."""
    chars: set[tuple[str, int]] = set()
    for sl in slices:
        uid = sl["unit_id"]
        for pos in range(int(sl["start"]), int(sl["end"])):
            chars.add((uid, pos))
    return frozenset(chars)


def _match_spans(
    gold_items: list[tuple[frozenset[tuple[str, int]], str]],
    pred_items: list[tuple[frozenset[tuple[str, int]], str]],
    typed: bool,
    mode: str,
) -> tuple[int, int, int]:
    """Greedy 1-to-1 span matching for exact, iou>=0.5, or any-overlap."""
    used_gold: set[int] = set()
    tp = 0
    for p_chars, p_lbl in pred_items:
        best_g = -1
        best_score = 0.0
        for g_idx, (g_chars, g_lbl) in enumerate(gold_items):
            if g_idx in used_gold:
                continue
            if typed and p_lbl != g_lbl:
                continue
            if mode == "exact":
                if p_chars == g_chars and len(p_chars) > 0:
                    best_g = g_idx
                    best_score = 1.0
                    break
            else:
                inter = len(p_chars & g_chars)
                if inter == 0:
                    continue
                union = len(p_chars | g_chars)
                iou = inter / union if union > 0 else 0.0
                if mode == "iou_0.5" and iou < 0.5:
                    continue
                if iou > best_score:
                    best_score = iou
                    best_g = g_idx
        if best_g >= 0:
            used_gold.add(best_g)
            tp += 1
    fp = len(pred_items) - tp
    fn = len(gold_items) - tp
    return tp, fp, fn


def compute_span_metrics(
    gold_per_doc: list[list[tuple[frozenset[tuple[str, int]], str]]],
    pred_per_doc: list[list[tuple[frozenset[tuple[str, int]], str]]],
    label_vocab: tuple[str, ...] = FAMILIES,
) -> dict[str, Any]:
    """Compute exact, IoU>=0.5, any-overlap, boundary-only, and per-label span metrics."""
    modes = [
        ("exact_typed", True, "exact"),
        ("overlap_iou05_typed", True, "iou_0.5"),
        ("overlap_any_typed", True, "any"),
        ("boundary_exact_untyped", False, "exact"),
        ("boundary_iou05_untyped", False, "iou_0.5"),
        ("boundary_any_untyped", False, "any"),
    ]
    summary: dict[str, Any] = {}
    for name, typed, mode in modes:
        tot_tp = tot_fp = tot_fn = 0
        for g_list, p_list in zip(gold_per_doc, pred_per_doc):
            tp, fp, fn = _match_spans(g_list, p_list, typed=typed, mode=mode)
            tot_tp += tp
            tot_fp += fp
            tot_fn += fn
        summary[name] = _safe_prf(tot_tp, tot_fp, tot_fn)

    per_label: dict[str, Any] = {}
    for lbl in label_vocab:
        ex_tp = ex_fp = ex_fn = 0
        ov_tp = ov_fp = ov_fn = 0
        for g_list, p_list in zip(gold_per_doc, pred_per_doc):
            g_sub = [x for x in g_list if x[1] == lbl]
            p_sub = [x for x in p_list if x[1] == lbl]
            tp1, fp1, fn1 = _match_spans(g_sub, p_sub, typed=True, mode="exact")
            tp2, fp2, fn2 = _match_spans(g_sub, p_sub, typed=True, mode="iou_0.5")
            ex_tp += tp1
            ex_fp += fp1
            ex_fn += fn1
            ov_tp += tp2
            ov_fp += fp2
            ov_fn += fn2
        support = ex_tp + ex_fn
        per_label[lbl] = {
            "support": support,
            "absent_in_eval": support == 0,
            "exact": _safe_prf(ex_tp, ex_fp, ex_fn),
            "overlap_iou05": _safe_prf(ov_tp, ov_fp, ov_fn),
        }
    summary["per_label"] = per_label
    return summary


_AR_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")


def normalize_arabic_gloss(text: str | None) -> str:
    """Normalize Arabic conceptual gloss for diagnostic lexical comparison."""
    if not text:
        return ""
    text = _AR_DIACRITICS_RE.sub("", text)
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    text = text.replace("ى", "ي").replace("ة", "ه")
    return " ".join(text.strip().split())


def compute_task_e_metrics(
    gold_items: list[dict[str, Any]],
    pred_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute Task E diagnostic metrics (role/category match + normalized gloss lexical match)."""
    n = len(gold_items)
    if n == 0:
        return {"n_eval": 0, "role_accuracy": 0.0, "category_accuracy": 0.0, "normalized_gloss_em": 0.0, "token_f1": 0.0}

    role_hits = 0
    cat_hits = 0
    gloss_em = 0
    token_f1s: list[float] = []

    for g, p in zip(gold_items, pred_items):
        if g.get("role") == p.get("role"):
            role_hits += 1
        if g.get("category") == p.get("category"):
            cat_hits += 1
        gn = normalize_arabic_gloss(g.get("concept_gloss_ar"))
        pn = normalize_arabic_gloss(p.get("concept_gloss_ar"))
        if gn and gn == pn:
            gloss_em += 1
        gt = Counter(gn.split())
        pt = Counter(pn.split())
        common = sum((gt & pt).values())
        if sum(gt.values()) == 0 or sum(pt.values()) == 0:
            token_f1s.append(0.0)
        else:
            prec = common / sum(pt.values())
            rec = common / sum(gt.values())
            token_f1s.append(2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0)

    return {
        "n_eval": n,
        "role_accuracy": round(role_hits / n, 6),
        "category_accuracy": round(cat_hits / n, 6),
        "normalized_gloss_em": round(gloss_em / n, 6),
        "token_f1": round(float(np.mean(token_f1s)), 6),
    }
