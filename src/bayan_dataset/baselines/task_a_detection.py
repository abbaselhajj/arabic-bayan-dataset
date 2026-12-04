"""Task A: Figurative-language detection baselines (target-only and context-aware)."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from .data import DatasetBundle, FoldData, build_context_marked_text
from .metrics import compute_task_a_metrics


def build_task_a_pipeline(model_name: str, seed: int = 42) -> Pipeline:
    """Create a fresh, unfitted sklearn Pipeline for Task A."""
    if model_name == "majority_class":
        return Pipeline([("clf", DummyClassifier(strategy="most_frequent"))])

    word_vec = TfidfVectorizer(
        analyzer="word",
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
    )
    char_vec = TfidfVectorizer(
        analyzer="char_wb",
        ngram_range=(3, 5),
        min_df=2,
        sublinear_tf=True,
    )
    combined_vec = FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2, sublinear_tf=True)),
        ]
    )

    if model_name == "word_tfidf_logreg":
        return Pipeline([
            ("vec", word_vec),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)),
        ])
    if model_name == "word_tfidf_svm":
        return Pipeline([
            ("vec", word_vec),
            ("clf", LinearSVC(class_weight="balanced", random_state=seed)),
        ])
    if model_name == "char_tfidf_logreg":
        return Pipeline([
            ("vec", char_vec),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)),
        ])
    if model_name == "char_tfidf_svm":
        return Pipeline([
            ("vec", char_vec),
            ("clf", LinearSVC(class_weight="balanced", random_state=seed)),
        ])
    if model_name == "combined_tfidf_logreg":
        return Pipeline([
            ("vec", combined_vec),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)),
        ])
    if model_name == "combined_tfidf_svm":
        return Pipeline([
            ("vec", combined_vec),
            ("clf", LinearSVC(class_weight="balanced", random_state=seed)),
        ])
    raise ValueError(f"Unknown Task A model: {model_name}")


TASK_A_MODELS: tuple[str, ...] = (
    "majority_class",
    "word_tfidf_logreg",
    "word_tfidf_svm",
    "char_tfidf_logreg",
    "char_tfidf_svm",
    "combined_tfidf_logreg",
    "combined_tfidf_svm",
)


def _extract_input_text(record: dict[str, Any], input_mode: str) -> str:
    if input_mode == "target_only":
        return record["text_base"]
    if input_mode == "context_aware":
        return build_context_marked_text(record)
    raise ValueError(f"Unknown input_mode: {input_mode}")


def run_task_a_cv(
    bundle: DatasetBundle,
    folds: list[FoldData],
    seed: int = 42,
) -> dict[str, Any]:
    """Run all Task A models across 5-fold grouped CV for target_only and context_aware."""
    results: dict[str, Any] = {}
    oof_predictions: list[dict[str, Any]] = []

    for input_mode in ("target_only", "context_aware"):
        for model_name in TASK_A_MODELS:
            if model_name == "majority_class" and input_mode == "context_aware":
                continue

            variant_key = f"{model_name}__{input_mode}"
            all_y_true: list[str] = []
            all_y_pred: list[str] = []
            all_registers: list[str] = []
            fold_metrics: list[dict[str, Any]] = []

            for fold_data in folds:
                train_recs = [bundle.by_cid_t1[c] for c in fold_data.train_cids]
                eval_recs = [bundle.by_cid_t1[c] for c in fold_data.eval_cids]

                x_train = [_extract_input_text(r, input_mode) for r in train_recs]
                y_train = [r["label"] for r in train_recs]
                w_train = np.array([float(r.get("representative_weight", 1.0)) for r in train_recs])

                x_eval = [_extract_input_text(r, input_mode) for r in eval_recs]
                y_eval = [r["label"] for r in eval_recs]
                reg_eval = [r["text_register"] for r in eval_recs]

                pipe = build_task_a_pipeline(model_name, seed=seed)
                if model_name == "majority_class":
                    # DummyClassifier expects numeric/array input; pass x_train directly
                    pipe.fit(x_train, y_train)
                else:
                    pipe.fit(x_train, y_train, clf__sample_weight=w_train)

                y_pred = list(pipe.predict(x_eval))
                scores: list[float | None] = [None] * len(eval_recs)
                clf = pipe.named_steps["clf"]
                if hasattr(clf, "predict_proba") and model_name != "majority_class":
                    classes = list(clf.classes_)
                    fig_idx = classes.index("FIGURATIVE")
                    probs = pipe.predict_proba(x_eval)[:, fig_idx]
                    scores = [round(float(p), 6) for p in probs]
                elif hasattr(clf, "decision_function") and model_name != "majority_class":
                    classes = list(clf.classes_)
                    dec = pipe.decision_function(x_eval)
                    if classes[1] != "FIGURATIVE":
                        dec = -dec
                    scores = [round(float(d), 6) for d in dec]

                fm = compute_task_a_metrics(y_eval, y_pred, registers=reg_eval)
                fm["fold"] = fold_data.fold
                fold_metrics.append(fm)

                all_y_true.extend(y_eval)
                all_y_pred.extend(y_pred)
                all_registers.extend(reg_eval)

                for rec, yt, yp, sc in zip(eval_recs, y_eval, y_pred, scores):
                    oof_predictions.append(
                        {
                            "task": "task_a",
                            "variant": variant_key,
                            "model": model_name,
                            "input_mode": input_mode,
                            "fold": fold_data.fold,
                            "candidate_id": rec["candidate_id"],
                            "leakage_group_id": rec["leakage_group_id"],
                            "proposed_split": rec["proposed_split"],
                            "text_register": rec["text_register"],
                            "text_base": rec["text_base"],
                            "y_true": yt,
                            "y_pred": yp,
                            "figurative_score": sc,
                            "correct": yt == yp,
                        }
                    )

            overall = compute_task_a_metrics(all_y_true, all_y_pred, registers=all_registers)
            results[variant_key] = {
                "model": model_name,
                "input_mode": input_mode,
                "overall": overall,
                "folds": fold_metrics,
            }

    return {
        "variants": results,
        "oof_predictions": oof_predictions,
    }
