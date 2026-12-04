"""Task E: Implicit conceptual components loader, contract verification, and evaluation contract."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .data import DatasetBundle, FoldData
from .metrics import compute_task_e_metrics


def load_implicit_components_contract(bundle: DatasetBundle) -> dict[str, Any]:
    """Load Task 5 implicit conceptual components and verify zero fabricated surface spans."""
    total_items = 0
    role_counts: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    realization_counts: Counter[str] = Counter()
    fabricated_span_violations = 0

    forbidden_span_keys = {"head_slice", "extent_slices", "coref_clitic_slices", "governor_slice"}

    for rec in bundle.task5:
        for comp in rec["primary_view"]["implicit_components"]:
            total_items += 1
            role_counts[comp["role"]] += 1
            category_counts[str(comp.get("category"))] += 1
            realization_counts[comp.get("realization", "UNKNOWN")] += 1
            if forbidden_span_keys & set(comp.keys()):
                fabricated_span_violations += 1

    return {
        "total_implicit_components": total_items,
        "realization_counts": dict(realization_counts),
        "role_counts": dict(role_counts),
        "category_counts": dict(category_counts),
        "fabricated_span_violations": fabricated_span_violations,
        "evaluation_contract": {
            "primary_unit": "ELIDED_CONCEPT record (role, category, concept_gloss_ar, nested_locus_id, pair_id)",
            "automatic_metrics": [
                "role_accuracy",
                "category_accuracy",
                "normalized_arabic_gloss_exact_match",
                "normalized_arabic_token_f1",
            ],
            "exact_string_matching_limitation": (
                "Exact string matching (even after diacritic/alef/taa-marbuta normalization) "
                "underestimates semantic equivalence for Arabic conceptual glosses because "
                "valid paraphrases, morphological variants, hypernyms/hyponyms, and synonymous "
                "phrasings (e.g., 'أسد' vs 'حيوان مفترس شجاع') share zero surface tokens. "
                "Future evaluation should combine structured role/category accuracy with "
                "semantic similarity / human rubric grading."
            ),
        },
    }


def run_task_e_sanity_baseline(
    bundle: DatasetBundle,
    folds: list[FoldData],
) -> dict[str, Any]:
    """Run a lightweight training-majority role+category+gloss retrieval baseline on Task E."""
    gold_all: list[dict[str, Any]] = []
    pred_all: list[dict[str, Any]] = []

    for fold_data in folds:
        # Build majority category & gloss per role from training fold only
        role_cat_counts: dict[str, Counter[Any]] = defaultdict(Counter)
        role_gloss_counts: dict[str, Counter[str]] = defaultdict(Counter)
        for cid in fold_data.train_cids:
            for comp in bundle.by_cid_t5[cid]["primary_view"]["implicit_components"]:
                r = comp["role"]
                role_cat_counts[r][comp.get("category")] += 1
                if comp.get("concept_gloss_ar"):
                    role_gloss_counts[r][comp["concept_gloss_ar"]] += 1

        for cid in fold_data.eval_cids:
            for comp in bundle.by_cid_t5[cid]["primary_view"]["implicit_components"]:
                r = comp["role"]
                pred_cat = role_cat_counts[r].most_common(1)[0][0] if role_cat_counts[r] else None
                pred_gloss = role_gloss_counts[r].most_common(1)[0][0] if role_gloss_counts[r] else ""
                gold_all.append(comp)
                pred_all.append(
                    {
                        "role": r,  # Oracle-role conditioned lookup for contract sanity check
                        "category": pred_cat,
                        "concept_gloss_ar": pred_gloss,
                    }
                )

    contract = load_implicit_components_contract(bundle)
    metrics = compute_task_e_metrics(gold_all, pred_all)
    return {
        "contract": contract,
        "sanity_baseline_oracle_role_majority": metrics,
    }
