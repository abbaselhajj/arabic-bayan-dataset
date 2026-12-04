"""Unit tests for BAYAN-013A baseline data loading, leakage isolation, and metrics."""

from __future__ import annotations

from pathlib import Path

from bayan_dataset.baselines.data import (
    FAMILIES,
    build_context_marked_text,
    build_cv_folds,
    load_dataset_bundle,
    verify_dataset_bundle,
)
from bayan_dataset.baselines.metrics import (
    compute_span_metrics,
    compute_task_a_metrics,
    compute_task_b_metrics,
    compute_task_e_metrics,
    normalize_arabic_gloss,
    slices_to_char_set,
)
from bayan_dataset.baselines.task_e_implicit import load_implicit_components_contract


def test_build_context_marked_text_marks_target_unit() -> None:
    record = {
        "target_unit_id": "u1",
        "text_base": "ابتسمت القاهرة",
        "units": [
            {"unit_id": "u0", "text_base": "توافدت الوفود"},
            {"unit_id": "u1", "text_base": "ابتسمت القاهرة"},
            {"unit_id": "u2", "text_base": "عند الظهيرة"},
        ],
    }
    marked = build_context_marked_text(record)
    assert marked == "توافدت الوفود [TARGET] ابتسمت القاهرة [/TARGET] عند الظهيرة"


def test_task_b_distinguishes_absent_label_from_poor_performance() -> None:
    y_true = [["TASHBIH"], []]
    y_pred = [["ISTIARA"], []]
    res = compute_task_b_metrics(y_true, y_pred, families=FAMILIES)
    assert res["per_family"]["KINAYA"]["absent_in_eval"] is True
    assert res["per_family"]["KINAYA"]["support"] == 0
    assert res["per_family"]["TASHBIH"]["absent_in_eval"] is False
    assert res["per_family"]["TASHBIH"]["support"] == 1
    assert res["per_family"]["TASHBIH"]["f1"] == 0.0
    assert "KINAYA" in res["absent_families"]


def test_span_metrics_preserve_discontinuous_and_overlapping_gold() -> None:
    # Discontinuous gold locus: chars 0..3 and 8..11
    g_disc = slices_to_char_set([
        {"unit_id": "u0", "start": 0, "end": 3},
        {"unit_id": "u0", "start": 8, "end": 11},
    ])
    # Overlapping gold locus: chars 0..5
    g_ov = slices_to_char_set([{"unit_id": "u0", "start": 0, "end": 5}])

    # Contiguous prediction 0..5 matches g_ov exactly and overlaps g_disc
    p1 = slices_to_char_set([{"unit_id": "u0", "start": 0, "end": 5}])

    res = compute_span_metrics(
        [[(g_disc, "ISTIARA"), (g_ov, "TASHBIH")]],
        [[(p1, "TASHBIH")]],
        label_vocab=FAMILIES,
    )
    assert res["exact_typed"]["tp"] == 1
    assert res["exact_typed"]["fn"] == 1
    assert res["exact_typed"]["fp"] == 0


def test_task_a_metrics_per_register() -> None:
    y_true = ["FIGURATIVE", "LITERAL_NEGATIVE", "FIGURATIVE"]
    y_pred = ["FIGURATIVE", "FIGURATIVE", "LITERAL_NEGATIVE"]
    regs = ["MSA_EXPOSITORY", "MSA_EXPOSITORY", "CLASSICAL_POETRY"]
    res = compute_task_a_metrics(y_true, y_pred, registers=regs)
    assert res["confusion_matrix"]["tp"] == 1
    assert res["confusion_matrix"]["fp"] == 1
    assert res["confusion_matrix"]["fn"] == 1
    assert res["per_register"]["MSA_EXPOSITORY"]["support"] == 2
    assert res["per_register"]["CLASSICAL_POETRY"]["support"] == 1


def test_task_e_metrics_normalization() -> None:
    assert normalize_arabic_gloss("أَسَدٌ شُجَاعٌ") == "اسد شجاع"
    res = compute_task_e_metrics(
        [{"role": "mustaar_minhu", "category": "HAYAWAN", "concept_gloss_ar": "أَسَدٌ"}],
        [{"role": "mustaar_minhu", "category": "HAYAWAN", "concept_gloss_ar": "اسد"}],
    )
    assert res["role_accuracy"] == 1.0
    assert res["category_accuracy"] == 1.0
    assert res["normalized_gloss_em"] == 1.0


def test_cv_folds_leakage_free_if_bundle_present() -> None:
    data_dir = Path("/home/antigravity/bayan_data/extracted/BAYAN_internal_research_v0.1")
    if not data_dir.exists():
        return
    ver = verify_dataset_bundle(data_dir)
    assert ver["manifest_mismatches"] == 0
    bundle = load_dataset_bundle(data_dir)
    folds = build_cv_folds(bundle)
    assert len(folds) == 5
    for f in folds:
        assert not (set(f.train_cids) & set(f.eval_cids))
        train_lgs = {bundle.by_cid_t1[c]["leakage_group_id"] for c in f.train_cids}
        assert not (train_lgs & set(f.held_out_leakage_groups))
    contract = load_implicit_components_contract(bundle)
    assert contract["fabricated_span_violations"] == 0
