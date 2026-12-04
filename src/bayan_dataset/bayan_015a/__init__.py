"""BAYAN-015A: Arabic Transformer Baselines for Figurative-Language Detection and Family Classification."""

from bayan_dataset.bayan_015a.data import (
    EXPECTED_V05_ZIP_SHA256,
    FAMILIES,
    BayanV05Bundle,
    PreparedExample,
    build_verified_context_input,
    compute_supervision_summary,
    load_v05_bundle,
    prepare_examples,
    preprocess_arabic_text,
    validate_split_and_leakage_integrity,
    verify_v05_dataset_bundle,
)
from bayan_dataset.bayan_015a.metrics import (
    compute_stratified_metrics,
    compute_task_a_metrics,
    compute_task_b_metrics,
)

__all__ = [
    "EXPECTED_V05_ZIP_SHA256",
    "FAMILIES",
    "BayanV05Bundle",
    "PreparedExample",
    "verify_v05_dataset_bundle",
    "load_v05_bundle",
    "validate_split_and_leakage_integrity",
    "preprocess_arabic_text",
    "build_verified_context_input",
    "prepare_examples",
    "compute_supervision_summary",
    "compute_task_a_metrics",
    "compute_task_b_metrics",
    "compute_stratified_metrics",
]
