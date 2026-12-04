"""Reusable inference interface for BAYAN-015A binary and 5-family transformer checkpoints."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from bayan_dataset.bayan_015a.data import FAMILIES, preprocess_arabic_text


@dataclass
class BayanInferenceResult:
    """Structured prediction from BAYAN-015A binary and multilabel checkpoints."""

    input_text: str
    binary_figurative_probability: float | None
    predicted_binary_decision: str | None
    binary_low_confidence: bool | None
    family_probabilities: dict[str, float] | None
    predicted_families: list[str] | None
    applied_thresholds: dict[str, float]
    model_identities: dict[str, str]
    scope_note: str


class BayanTransformerPredictor:
    """Inference wrapper for executed BAYAN-015A Task A and Task B checkpoints."""

    def __init__(
        self,
        task_a_dir: Path | str | None = None,
        task_b_dir: Path | str | None = None,
        task_a_model: Any | None = None,
        task_b_model: Any | None = None,
        tokenizer: Any | None = None,
        binary_threshold: float = 0.5,
        family_threshold: float = 0.5,
        max_length: int = 256,
        device: str | None = None,
    ) -> None:
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.binary_threshold = binary_threshold
        self.family_threshold = family_threshold
        self.max_length = max_length
        self.model_identities: dict[str, str] = {}

        if task_a_model is not None:
            self.task_a_model = task_a_model.to(self.device).eval()
            self.model_identities["task_a"] = getattr(task_a_model.config, "_name_or_path", "in_memory_task_a")
        elif task_a_dir is not None:
            self.task_a_model = AutoModelForSequenceClassification.from_pretrained(str(task_a_dir)).to(self.device).eval()
            self.model_identities["task_a"] = str(task_a_dir)
        else:
            self.task_a_model = None

        if task_b_model is not None:
            self.task_b_model = task_b_model.to(self.device).eval()
            self.model_identities["task_b"] = getattr(task_b_model.config, "_name_or_path", "in_memory_task_b")
        elif task_b_dir is not None:
            self.task_b_model = AutoModelForSequenceClassification.from_pretrained(str(task_b_dir)).to(self.device).eval()
            self.model_identities["task_b"] = str(task_b_dir)
        else:
            self.task_b_model = None

        if tokenizer is not None:
            self.tokenizer = tokenizer
        elif task_a_dir is not None:
            self.tokenizer = AutoTokenizer.from_pretrained(str(task_a_dir))
        elif task_b_dir is not None:
            self.tokenizer = AutoTokenizer.from_pretrained(str(task_b_dir))
        else:
            raise ValueError("Must provide either tokenizer or a checkpoint directory.")

    def _format_input(
        self,
        target_text: str,
        prev_context: str | None = None,
        next_context: str | None = None,
        context_verified: bool = False,
    ) -> str:
        t = preprocess_arabic_text(target_text)
        if not context_verified or (not prev_context and not next_context):
            return t
        parts: list[str] = []
        if prev_context:
            parts.append(f"[PREV] {preprocess_arabic_text(prev_context)} [/PREV]")
        parts.append(f"[TARGET] {t} [/TARGET]")
        if next_context:
            parts.append(f"[NEXT] {preprocess_arabic_text(next_context)} [/NEXT]")
        return " ".join(parts)

    @torch.no_grad()
    def predict(
        self,
        target_text: str,
        prev_context: str | None = None,
        next_context: str | None = None,
        context_verified: bool = False,
    ) -> BayanInferenceResult:
        """Predict binary figurativeness and 5 rhetorical-family probabilities."""
        formatted = self._format_input(target_text, prev_context, next_context, context_verified)
        enc = self.tokenizer(
            formatted,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        )
        enc = {k: v.to(self.device) for k, v in enc.items()}

        bin_prob: float | None = None
        bin_dec: str | None = None
        bin_low_conf: bool | None = None
        if self.task_a_model is not None:
            logits_a = self.task_a_model(**enc).logits
            bin_prob = round(float(torch.sigmoid(logits_a[0, 0]).item()), 6)
            bin_dec = "FIGURATIVE" if bin_prob >= self.binary_threshold else "LITERAL_NEGATIVE"
            bin_low_conf = abs(bin_prob - self.binary_threshold) < 0.15

        fam_probs: dict[str, float] | None = None
        pred_fams: list[str] | None = None
        if self.task_b_model is not None:
            logits_b = self.task_b_model(**enc).logits
            probs_b = torch.sigmoid(logits_b[0]).cpu().tolist()
            fam_probs = {FAMILIES[j]: round(float(probs_b[j]), 6) for j in range(len(FAMILIES))}
            pred_fams = [FAMILIES[j] for j in range(len(FAMILIES)) if probs_b[j] >= self.family_threshold]

        return BayanInferenceResult(
            input_text=formatted,
            binary_figurative_probability=bin_prob,
            predicted_binary_decision=bin_dec,
            binary_low_confidence=bin_low_conf,
            family_probabilities=fam_probs,
            predicted_families=pred_fams,
            applied_thresholds={
                "binary": self.binary_threshold,
                "family_multilabel": self.family_threshold,
            },
            model_identities=self.model_identities,
            scope_note=(
                "BAYAN-015A predicts binary figurative-language detection and 5-family multilabel "
                "classification only; it does not predict subtypes, exact loci, or explicit/implicit components."
            ),
        )
