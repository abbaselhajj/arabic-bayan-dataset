"""Reusable PyTorch + HuggingFace transformer training and evaluation pipeline for BAYAN-015A."""

from __future__ import annotations

import json
import math
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup

from bayan_dataset.bayan_015a.data import FAMILIES, PreparedExample
from bayan_dataset.bayan_015a.metrics import (
    compute_stratified_metrics,
    compute_task_a_metrics,
    compute_task_b_metrics,
)

DEFAULT_MODEL_NAME = "CAMeL-Lab/bert-base-arabic-camelbert-mix"


@dataclass
class TransformerTrainConfig:
    """Configuration for a single BAYAN-015A transformer experiment."""

    experiment_id: str
    task: str  # "task_a" or "task_b"
    input_mode: str  # "target_only" or "context_aware"
    model_name: str = DEFAULT_MODEL_NAME
    max_length: int = 256
    batch_size: int = 16
    grad_accum_steps: int = 1
    learning_rate: float = 2e-5
    weight_decay: float = 0.01
    warmup_ratio: float = 0.1
    max_epochs: int = 10
    early_stopping_patience: int = 3
    seed: int = 42
    use_class_weights: bool = True
    max_pos_weight: float = 10.0
    fp16: bool = True


def set_seed(seed: int) -> None:
    """Set deterministic seeds for Python, NumPy, and PyTorch."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def compute_binary_pos_weight(labels: list[int], max_weight: float = 10.0) -> float:
    """Compute training-only positive class weight (neg / pos), capped for stability."""
    pos = sum(1 for y in labels if y == 1)
    neg = len(labels) - pos
    if pos == 0:
        return 1.0
    return min(float(neg / pos), max_weight)


def compute_multilabel_pos_weights(
    multihot_labels: list[tuple[int, ...]] | np.ndarray,
    max_weight: float = 10.0,
) -> list[float]:
    """Compute training-only per-family pos_weight = sqrt(neg / max(pos, 1)) capped at max_weight."""
    arr = np.asarray(multihot_labels, dtype=float)
    n = arr.shape[0]
    weights: list[float] = []
    for j in range(arr.shape[1]):
        pos = float(np.sum(arr[:, j]))
        neg = float(n - pos)
        if pos <= 0:
            weights.append(1.0)
        else:
            raw = math.sqrt(neg / pos)
            weights.append(round(min(max(raw, 1.0), max_weight), 4))
    return weights


class BayanTextDataset(Dataset):
    """Tokenized PyTorch dataset for Task A or Task B."""

    def __init__(
        self,
        texts: list[str],
        labels: np.ndarray,
        weights: np.ndarray,
        tokenizer: Any,
        max_length: int,
    ) -> None:
        self.encodings = tokenizer(
            texts,
            truncation=True,
            max_length=max_length,
            padding=False,
        )
        self.labels = labels
        self.weights = weights

    def __len__(self) -> int:
        return len(self.labels)

    def __getitem__(self, idx: int) -> dict[str, Any]:
        return {
            "input_ids": self.encodings["input_ids"][idx],
            "attention_mask": self.encodings["attention_mask"][idx],
            "labels": self.labels[idx],
            "sample_weight": self.weights[idx],
        }


def _collate_fn(batch: list[dict[str, Any]], pad_token_id: int) -> dict[str, torch.Tensor]:
    max_len = max(len(x["input_ids"]) for x in batch)
    input_ids, attn_masks, labels, weights = [], [], [], []
    for x in batch:
        pad_len = max_len - len(x["input_ids"])
        input_ids.append(x["input_ids"] + [pad_token_id] * pad_len)
        attn_masks.append(x["attention_mask"] + [0] * pad_len)
        labels.append(x["labels"])
        weights.append(x["sample_weight"])
    return {
        "input_ids": torch.tensor(input_ids, dtype=torch.long),
        "attention_mask": torch.tensor(attn_masks, dtype=torch.long),
        "labels": torch.tensor(np.array(labels), dtype=torch.float32),
        "sample_weight": torch.tensor(weights, dtype=torch.float32),
    }


def _select_texts(examples: list[PreparedExample], input_mode: str) -> list[str]:
    if input_mode == "target_only":
        return [ex.target_only_text for ex in examples]
    if input_mode == "context_aware":
        return [ex.context_aware_text for ex in examples]
    raise ValueError(f"Unknown input_mode: {input_mode}")


def run_transformer_experiment(
    config: TransformerTrainConfig,
    train_examples: list[PreparedExample],
    dev_examples: list[PreparedExample],
    output_dir: Path,
    model: Any | None = None,
    tokenizer: Any | None = None,
) -> dict[str, Any]:
    """Train and evaluate a transformer model for Task A or Task B with early stopping."""
    set_seed(config.seed)
    output_dir = Path(output_dir)
    ckpt_dir = output_dir / "checkpoints" / config.experiment_id
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = bool(config.fp16 and device.type == "cuda")

    if tokenizer is None:
        tokenizer = AutoTokenizer.from_pretrained(config.model_name)

    num_labels = 1 if config.task == "task_a" else len(FAMILIES)
    if model is None:
        model = AutoModelForSequenceClassification.from_pretrained(
            config.model_name,
            num_labels=num_labels,
            problem_type="multi_label_classification",
        )
    model.to(device)

    x_train = _select_texts(train_examples, config.input_mode)
    x_dev = _select_texts(dev_examples, config.input_mode)
    w_train = np.array([ex.representative_weight for ex in train_examples], dtype=np.float32)
    w_dev = np.ones(len(dev_examples), dtype=np.float32)

    if config.task == "task_a":
        y_train = np.array([[1.0 if ex.preferred_binary_label == "FIGURATIVE" else 0.0] for ex in train_examples], dtype=np.float32)
        y_dev_arr = np.array([[1.0 if ex.preferred_binary_label == "FIGURATIVE" else 0.0] for ex in dev_examples], dtype=np.float32)
        pos_w_list = [compute_binary_pos_weight([int(y[0]) for y in y_train], config.max_pos_weight)] if config.use_class_weights else [1.0]
    elif config.task == "task_b":
        y_train = np.array([ex.preferred_multihot for ex in train_examples], dtype=np.float32)
        y_dev_arr = np.array([ex.preferred_multihot for ex in dev_examples], dtype=np.float32)
        pos_w_list = compute_multilabel_pos_weights(y_train, config.max_pos_weight) if config.use_class_weights else [1.0] * len(FAMILIES)
    else:
        raise ValueError(f"Unsupported task: {config.task}")

    pos_weight_tensor = torch.tensor(pos_w_list, dtype=torch.float32, device=device)
    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_weight_tensor, reduction="none")

    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0
    train_ds = BayanTextDataset(x_train, y_train, w_train, tokenizer, config.max_length)
    dev_ds = BayanTextDataset(x_dev, y_dev_arr, w_dev, tokenizer, config.max_length)

    train_loader = DataLoader(
        train_ds,
        batch_size=config.batch_size,
        shuffle=True,
        collate_fn=lambda b: _collate_fn(b, pad_id),
    )
    dev_loader = DataLoader(
        dev_ds,
        batch_size=config.batch_size,
        shuffle=False,
        collate_fn=lambda b: _collate_fn(b, pad_id),
    )

    optimizer = torch.optim.AdamW(model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay)
    total_steps = max(1, (len(train_loader) // max(1, config.grad_accum_steps)) * config.max_epochs)
    warmup_steps = int(total_steps * config.warmup_ratio)
    scheduler = get_linear_schedule_with_warmup(optimizer, num_warmup_steps=warmup_steps, num_training_steps=total_steps)
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    if device.type == "cuda":
        torch.cuda.reset_peak_memory_stats()

    t0 = time.perf_counter()
    history: list[dict[str, Any]] = []
    best_score = -1.0
    best_epoch = -1
    best_probs: np.ndarray | None = None
    no_improve = 0

    for epoch in range(1, config.max_epochs + 1):
        model.train()
        total_loss = 0.0
        optimizer.zero_grad()

        for step, batch in enumerate(train_loader, start=1):
            input_ids = batch["input_ids"].to(device)
            attention_mask = batch["attention_mask"].to(device)
            labels = batch["labels"].to(device)
            s_weights = batch["sample_weight"].to(device).unsqueeze(1)

            with torch.amp.autocast("cuda", enabled=use_amp):
                outputs = model(input_ids=input_ids, attention_mask=attention_mask)
                loss_mat = criterion(outputs.logits, labels) * s_weights
                loss = loss_mat.mean() / max(1, config.grad_accum_steps)

            scaler.scale(loss).backward()
            total_loss += float(loss.item()) * max(1, config.grad_accum_steps)

            if step % config.grad_accum_steps == 0 or step == len(train_loader):
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(optimizer)
                scaler.update()
                scheduler.step()
                optimizer.zero_grad()

        avg_train_loss = total_loss / max(1, len(train_loader))

        # Dev evaluation
        model.eval()
        dev_loss_sum = 0.0
        all_probs: list[np.ndarray] = []
        with torch.no_grad():
            for batch in dev_loader:
                input_ids = batch["input_ids"].to(device)
                attention_mask = batch["attention_mask"].to(device)
                labels = batch["labels"].to(device)
                with torch.amp.autocast("cuda", enabled=use_amp):
                    outputs = model(input_ids=input_ids, attention_mask=attention_mask)
                    dloss = criterion(outputs.logits, labels).mean()
                dev_loss_sum += float(dloss.item())
                probs = torch.sigmoid(outputs.logits).detach().cpu().numpy()
                all_probs.append(probs)

        avg_dev_loss = dev_loss_sum / max(1, len(dev_loader))
        dev_probs = np.vstack(all_probs)

        if config.task == "task_a":
            preds_a = ["FIGURATIVE" if p[0] >= 0.5 else "LITERAL_NEGATIVE" for p in dev_probs]
            m = compute_task_a_metrics([ex.preferred_binary_label for ex in dev_examples], preds_a)
            sel_score = m["macro_f1"]
        else:
            preds_b = [
                [FAMILIES[j] for j in range(len(FAMILIES)) if dev_probs[i, j] >= 0.5]
                for i in range(len(dev_examples))
            ]
            m = compute_task_b_metrics([list(ex.preferred_families) for ex in dev_examples], preds_b)
            sel_score = m["macro_f1_supported_families"]

        history.append(
            {
                "epoch": epoch,
                "train_loss": round(avg_train_loss, 6),
                "dev_loss": round(avg_dev_loss, 6),
                "selection_metric": round(sel_score, 6),
            }
        )

        if sel_score > best_score:
            best_score = sel_score
            best_epoch = epoch
            best_probs = dev_probs.copy()
            no_improve = 0
            model.save_pretrained(ckpt_dir)
            tokenizer.save_pretrained(ckpt_dir)
        else:
            no_improve += 1
            if no_improve >= config.early_stopping_patience:
                break

    runtime_sec = round(time.perf_counter() - t0, 4)
    peak_mem_mb = (
        round(torch.cuda.max_memory_allocated() / (1024**2), 2)
        if device.type == "cuda"
        else None
    )

    assert best_probs is not None
    if config.task == "task_a":
        final_preds_a = ["FIGURATIVE" if p[0] >= 0.5 else "LITERAL_NEGATIVE" for p in best_probs]
        final_metrics = compute_task_a_metrics([ex.preferred_binary_label for ex in dev_examples], final_preds_a)
        final_strat = compute_stratified_metrics(dev_examples, task_a_preds=final_preds_a)
        dev_pred_rows = [
            {
                "candidate_id": ex.candidate_id,
                "y_true": ex.preferred_binary_label,
                "y_pred": yp,
                "p_figurative": round(float(best_probs[i, 0]), 6),
            }
            for i, (ex, yp) in enumerate(zip(dev_examples, final_preds_a))
        ]
    else:
        final_preds_b = [
            [FAMILIES[j] for j in range(len(FAMILIES)) if best_probs[i, j] >= 0.5]
            for i in range(len(dev_examples))
        ]
        final_metrics = compute_task_b_metrics([list(ex.preferred_families) for ex in dev_examples], final_preds_b)
        final_strat = compute_stratified_metrics(dev_examples, task_b_preds=final_preds_b)
        dev_pred_rows = [
            {
                "candidate_id": ex.candidate_id,
                "y_true_families": list(ex.preferred_families),
                "y_pred_families": yp,
                "family_probabilities": {
                    FAMILIES[j]: round(float(best_probs[i, j]), 6) for j in range(len(FAMILIES))
                },
            }
            for i, (ex, yp) in enumerate(zip(dev_examples, final_preds_b))
        ]

    param_count = sum(p.numel() for p in model.parameters())
    meta = {
        "experiment_id": config.experiment_id,
        "config": asdict(config),
        "param_count": param_count,
        "pos_weights": pos_w_list,
        "best_epoch": best_epoch,
        "best_selection_metric": round(best_score, 6),
        "runtime_sec": runtime_sec,
        "peak_gpu_memory_mb": peak_mem_mb,
        "device": str(device),
        "checkpoint_dir": str(ckpt_dir),
    }
    (ckpt_dir / "checkpoint_metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return {
        "metadata": meta,
        "history": history,
        "metrics": final_metrics,
        "stratified": final_strat,
        "dev_predictions": dev_pred_rows,
    }
