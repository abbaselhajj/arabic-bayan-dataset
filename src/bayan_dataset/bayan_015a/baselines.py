"""Compact traditional baselines on frozen BAYAN v0.5 train/dev splits."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import FeatureUnion, Pipeline

from bayan_dataset.bayan_015a.data import FAMILIES, PreparedExample
from bayan_dataset.bayan_015a.metrics import (
    compute_stratified_metrics,
    compute_task_a_metrics,
    compute_task_b_metrics,
)


def _get_text(ex: PreparedExample, input_mode: str) -> str:
    if input_mode == "target_only":
        return ex.target_only_text
    if input_mode == "context_aware":
        return ex.context_aware_text
    raise ValueError(f"Unknown input_mode: {input_mode}")


def _build_combined_vectorizer() -> FeatureUnion:
    return FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
        ]
    )


def build_task_a_baseline(model_name: str, seed: int = 42) -> Pipeline:
    """Build unfitted Task A traditional baseline pipeline."""
    if model_name == "majority_class":
        return Pipeline([("clf", DummyClassifier(strategy="most_frequent"))])
    if model_name == "word_tfidf_logreg":
        vec = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)
        return Pipeline([("vec", vec), ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed))])
    if model_name == "char_tfidf_logreg":
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)
        return Pipeline([("vec", vec), ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed))])
    if model_name == "combined_tfidf_logreg":
        vec = _build_combined_vectorizer()
        return Pipeline([("vec", vec), ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed))])
    raise ValueError(f"Unknown Task A baseline: {model_name}")


def run_traditional_task_a(
    train_examples: list[PreparedExample],
    dev_examples: list[PreparedExample],
    seed: int = 42,
) -> dict[str, Any]:
    """Run compact Task A traditional baselines on identical v0.5 train/dev splits."""
    y_train = [ex.preferred_binary_label for ex in train_examples]
    y_dev = [ex.preferred_binary_label for ex in dev_examples]
    w_train = np.array([ex.representative_weight for ex in train_examples], dtype=float)

    configs: list[tuple[str, str]] = [
        ("majority_class", "target_only"),
        ("word_tfidf_logreg", "target_only"),
        ("char_tfidf_logreg", "target_only"),
        ("combined_tfidf_logreg", "target_only"),
        ("combined_tfidf_logreg", "context_aware"),
    ]

    results: dict[str, Any] = {}
    for model_name, input_mode in configs:
        t0 = time.perf_counter()
        pipe = build_task_a_baseline(model_name, seed=seed)
        x_train = [_get_text(ex, input_mode) for ex in train_examples]
        x_dev = [_get_text(ex, input_mode) for ex in dev_examples]

        if model_name == "majority_class":
            pipe.fit(np.zeros((len(x_train), 1)), y_train, clf__sample_weight=w_train)
            y_pred = list(pipe.predict(np.zeros((len(x_dev), 1))))
            classes = list(pipe.named_steps["clf"].classes_)
            probs = pipe.predict_proba(np.zeros((len(x_dev), 1)))
        else:
            pipe.fit(x_train, y_train, clf__sample_weight=w_train)
            y_pred = list(pipe.predict(x_dev))
            classes = list(pipe.named_steps["clf"].classes_)
            probs = pipe.predict_proba(x_dev)

        fig_idx = classes.index("FIGURATIVE") if "FIGURATIVE" in classes else 0
        fig_probs = [float(p[fig_idx]) for p in probs]

        metrics = compute_task_a_metrics(y_dev, y_pred)
        stratified = compute_stratified_metrics(dev_examples, task_a_preds=y_pred)
        key = f"{model_name}__{input_mode}"
        results[key] = {
            "model_name": model_name,
            "input_mode": input_mode,
            "runtime_sec": round(time.perf_counter() - t0, 4),
            "metrics": metrics,
            "stratified": stratified,
            "dev_predictions": [
                {
                    "candidate_id": ex.candidate_id,
                    "y_true": ex.preferred_binary_label,
                    "y_pred": yp,
                    "p_figurative": round(pf, 6),
                }
                for ex, yp, pf in zip(dev_examples, y_pred, fig_probs)
            ],
        }
    return results


def run_traditional_task_b(
    train_examples: list[PreparedExample],
    dev_examples: list[PreparedExample],
    seed: int = 42,
) -> dict[str, Any]:
    """Run Task B OvR LogisticRegression baselines on identical v0.5 train/dev splits."""
    y_train = np.array([ex.preferred_multihot for ex in train_examples], dtype=int)
    y_dev_fams = [list(ex.preferred_families) for ex in dev_examples]
    w_train = np.array([ex.representative_weight for ex in train_examples], dtype=float)

    results: dict[str, Any] = {}
    for input_mode in ("target_only", "context_aware"):
        t0 = time.perf_counter()
        x_train = [_get_text(ex, input_mode) for ex in train_examples]
        x_dev = [_get_text(ex, input_mode) for ex in dev_examples]

        vec = _build_combined_vectorizer()
        x_tr_mat = vec.fit_transform(x_train)
        x_dev_mat = vec.transform(x_dev)

        # Fit 5 independent binary LogisticRegression estimators so sample_weight is cleanly supported
        probs_dev = np.zeros((len(dev_examples), len(FAMILIES)), dtype=float)
        train_support = {}
        for j, fam in enumerate(FAMILIES):
            yj = y_train[:, j]
            pos_count = int(np.sum(yj == 1))
            train_support[fam] = pos_count
            if pos_count == 0 or pos_count == len(yj):
                probs_dev[:, j] = float(pos_count / len(yj))
                continue
            clf = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)
            clf.fit(x_tr_mat, yj, sample_weight=w_train)
            probs_dev[:, j] = clf.predict_proba(x_dev_mat)[:, 1]

        # Fixed 0.5 threshold
        preds_05 = [
            [FAMILIES[j] for j in range(len(FAMILIES)) if probs_dev[i, j] >= 0.5]
            for i in range(len(dev_examples))
        ]
        metrics_05 = compute_task_b_metrics(y_dev_fams, preds_05)
        strat_05 = compute_stratified_metrics(dev_examples, task_b_preds=preds_05)

        # Bounded global threshold calibration on dev (reported separately, never as independent test)
        best_thr = 0.5
        best_macro = metrics_05["macro_f1_supported_families"]
        for thr in [round(0.20 + 0.05 * k, 2) for k in range(13)]:
            preds_t = [
                [FAMILIES[j] for j in range(len(FAMILIES)) if probs_dev[i, j] >= thr]
                for i in range(len(dev_examples))
            ]
            m_t = compute_task_b_metrics(y_dev_fams, preds_t)
            if m_t["macro_f1_supported_families"] > best_macro:
                best_macro = m_t["macro_f1_supported_families"]
                best_thr = thr

        preds_cal = [
            [FAMILIES[j] for j in range(len(FAMILIES)) if probs_dev[i, j] >= best_thr]
            for i in range(len(dev_examples))
        ]
        metrics_cal = compute_task_b_metrics(y_dev_fams, preds_cal)

        key = f"ovr_combined_tfidf_logreg__{input_mode}"
        results[key] = {
            "model_name": "ovr_combined_tfidf_logreg",
            "input_mode": input_mode,
            "runtime_sec": round(time.perf_counter() - t0, 4),
            "train_family_support": train_support,
            "fixed_threshold_0_5": {
                "threshold": 0.5,
                "metrics": metrics_05,
                "stratified": strat_05,
            },
            "dev_calibrated_global_threshold": {
                "threshold": best_thr,
                "note": "Bounded dev-only global threshold calibration; not an independent test estimate.",
                "metrics": metrics_cal,
            },
            "dev_predictions": [
                {
                    "candidate_id": ex.candidate_id,
                    "y_true_families": list(ex.preferred_families),
                    "y_pred_families_thr_0_5": p05,
                    "y_pred_families_calibrated": pcal,
                    "family_probabilities": {
                        FAMILIES[j]: round(float(probs_dev[i, j]), 6) for j in range(len(FAMILIES))
                    },
                }
                for i, (ex, p05, pcal) in enumerate(zip(dev_examples, preds_05, preds_cal))
            ],
        }
    return results
