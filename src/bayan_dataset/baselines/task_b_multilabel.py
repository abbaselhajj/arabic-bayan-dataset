"""Task B: Five-family multilabel classification baselines (direct OvR and detection-then-classification)."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from .data import FAMILIES, DatasetBundle, FoldData, build_context_marked_text
from .metrics import compute_task_b_metrics
from .task_a_detection import build_task_a_pipeline


def _build_vectorizer() -> FeatureUnion:
    return FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
        ]
    )


def _encode_families(records: list[dict[str, Any]]) -> np.ndarray:
    fam_to_idx = {f: i for i, f in enumerate(FAMILIES)}
    y = np.zeros((len(records), len(FAMILIES)), dtype=int)
    for i, rec in enumerate(records):
        for fam in rec["primary_view"]["families"]:
            if fam in fam_to_idx:
                y[i, fam_to_idx[fam]] = 1
    return y


def _decode_families(y_bin: np.ndarray) -> list[list[str]]:
    out: list[list[str]] = []
    for row in y_bin:
        out.append([FAMILIES[i] for i, val in enumerate(row) if int(val) == 1])
    return out


def run_task_b_cv(
    bundle: DatasetBundle,
    folds: list[FoldData],
    seed: int = 42,
) -> dict[str, Any]:
    """Run Task B OvR multilabel baselines (direct and detection-then-classification)."""
    variants: dict[str, Any] = {}
    oof_predictions: list[dict[str, Any]] = []

    configs = [
        ("ovr_logreg_direct", "logreg", "target_only", False),
        ("ovr_svm_direct", "svm", "target_only", False),
        ("ovr_logreg_direct__context_aware", "logreg", "context_aware", False),
        ("detect_then_ovr_logreg", "logreg", "target_only", True),
        ("detect_then_ovr_svm", "svm", "target_only", True),
    ]

    for variant_key, base_clf, input_mode, two_stage in configs:
        all_y_true: list[list[str]] = []
        all_y_pred: list[list[str]] = []
        fold_metrics: list[dict[str, Any]] = []

        for fold_data in folds:
            train_t2 = [bundle.by_cid_t2[c] for c in fold_data.train_cids]
            eval_t2 = [bundle.by_cid_t2[c] for c in fold_data.eval_cids]
            train_t1 = [bundle.by_cid_t1[c] for c in fold_data.train_cids]

            def get_text(rec: dict[str, Any]) -> str:
                return rec["text_base"] if input_mode == "target_only" else build_context_marked_text(rec)

            x_train = [get_text(r) for r in train_t2]
            x_eval = [get_text(r) for r in eval_t2]
            y_train = _encode_families(train_t2)
            y_eval_true = [list(r["primary_view"]["families"]) for r in eval_t2]
            w_train = np.array([float(r.get("representative_weight", 1.0)) for r in train_t2])

            if two_stage:
                # Stage 1: Task A detector trained on all training records
                det_name = "combined_tfidf_logreg" if base_clf == "logreg" else "combined_tfidf_svm"
                det_pipe = build_task_a_pipeline(det_name, seed=seed)
                det_pipe.fit(x_train, [r["label"] for r in train_t1], clf__sample_weight=w_train)
                det_preds = list(det_pipe.predict(x_eval))

                # Stage 2: Multilabel OvR trained on figurative training records only
                fig_indices = [i for i, r in enumerate(train_t1) if r["label"] == "FIGURATIVE"]
                x_train_fig = [x_train[i] for i in fig_indices]
                y_train_fig = y_train[fig_indices]
                vec = _build_vectorizer()
                x_tr_mat = vec.fit_transform(x_train_fig)
                x_ev_mat = vec.transform(x_eval)
                est = (
                    LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)
                    if base_clf == "logreg"
                    else LinearSVC(class_weight="balanced", random_state=seed)
                )
                ovr = OneVsRestClassifier(est)
                ovr.fit(x_tr_mat, y_train_fig)
                y_ev_bin = ovr.predict(x_ev_mat)
                raw_preds = _decode_families(y_ev_bin)
                y_eval_pred = [
                    [] if det_lbl == "LITERAL_NEGATIVE" else fams
                    for det_lbl, fams in zip(det_preds, raw_preds)
                ]
            else:
                vec = _build_vectorizer()
                x_tr_mat = vec.fit_transform(x_train)
                x_ev_mat = vec.transform(x_eval)
                est = (
                    LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)
                    if base_clf == "logreg"
                    else LinearSVC(class_weight="balanced", random_state=seed)
                )
                ovr = OneVsRestClassifier(est)
                ovr.fit(x_tr_mat, y_train)
                y_ev_bin = ovr.predict(x_ev_mat)
                y_eval_pred = _decode_families(y_ev_bin)

            fm = compute_task_b_metrics(y_eval_true, y_eval_pred, families=FAMILIES)
            fm["fold"] = fold_data.fold
            fold_metrics.append(fm)

            all_y_true.extend(y_eval_true)
            all_y_pred.extend(y_eval_pred)

            for rec, yt, yp in zip(eval_t2, y_eval_true, y_eval_pred):
                oof_predictions.append(
                    {
                        "task": "task_b",
                        "variant": variant_key,
                        "fold": fold_data.fold,
                        "candidate_id": rec["candidate_id"],
                        "leakage_group_id": rec["leakage_group_id"],
                        "text_register": rec["text_register"],
                        "text_base": rec["text_base"],
                        "y_true": yt,
                        "y_pred": yp,
                        "exact_match": set(yt) == set(yp),
                    }
                )

        overall = compute_task_b_metrics(all_y_true, all_y_pred, families=FAMILIES)
        variants[variant_key] = {
            "base_classifier": base_clf,
            "input_mode": input_mode,
            "two_stage_pipeline": two_stage,
            "overall": overall,
            "folds": fold_metrics,
        }

    return {
        "variants": variants,
        "oof_predictions": oof_predictions,
    }
