# BAYAN-015A — Arabic Transformer Baselines & Traditional Baseline Reproduction

## Scope & Execution Status
- **Dataset**: Frozen `BAYAN_internal_research_v0.5` (`BAYAN_internal_research_v0.5.zip`, SHA-256 `b75901558c1a4ac71d7a5f2bebc1d213840168e536f178157456ae3233a111d1`).
- **Base Commit**: `b9be15f99735d1fa5f1bfc878268e08314f266e1` (`experiments/bayan-015a-transformers`).
- **Local Compute**: CPU-only VM (Intel Xeon @ 2.30GHz, 2 vCPUs, 7.77 GB RAM, no CUDA/GPU).
- **Traditional Baselines**: **EXECUTED** on v0.5 `train` (`1,150`) -> `dev` (`74`) with preferred-interpretation supervision (`658 FIGURATIVE / 492 LITERAL_NEGATIVE` in train; `16 FIGURATIVE / 58 LITERAL_NEGATIVE` in dev).
- **Transformer Experiments (`CAMeL-Lab/bert-base-arabic-camelbert-mix`, Apache-2.0)**:
  - `A1_binary_target_only`: `PREPARED_NOT_EXECUTED` (no local GPU).
  - `A2_binary_context_aware`: `PREPARED_NOT_EXECUTED` (no local GPU).
  - `B1_multilabel_target_only`: `PREPARED_NOT_EXECUTED` (no local GPU).
  - `B2_multilabel_context_aware`: `OPTIONAL_NOT_RUN` (no local GPU).
  - **GPU-ready Colab Notebook**: `BAYAN_015A_Transformer_Baselines.ipynb` (validated, ready for T4 GPU execution).

## Key Deliverables
- `compute_preflight.json`: Hardware, package, Hugging Face connectivity, and model-selection rationale.
- `split_integrity_report.json`: Checksum, split-count, and zero-leakage verification.
- `supervision_summary.json`: Preferred vs. alternative-aware label counts, verified context coverage, and CAMeLBERT-Mix tokenizer length/truncation analysis.
- `metrics.json` & `per_family_metrics.json`: Executed traditional baseline metrics (and explicit `null` for unexecuted transformers).
- `development_predictions.jsonl`: Per-example dev predictions (kept off GitHub).
- `error_analysis.md` & `acquisition_priorities.json`: Observed dev error patterns and data-acquisition recommendations.
- `BAYAN_015A_Transformer_Baselines.ipynb`: Complete GPU-ready Google Colab notebook.
- `plots/`: Baseline comparison, confusion matrix, per-family F1, and token-length distribution plots.

## Reproducibility
```bash
pip install -r requirements-bayan-015a.txt
pip install -e .
pytest -q tests/test_bayan_015a_transformers.py
PYTHONPATH=src python3 scripts/run_bayan_015a.py \
  --data-dir /path/to/BAYAN_internal_research_v0.5 \
  --zip-path /path/to/BAYAN_internal_research_v0.5.zip \
  --output-dir _inbox_from_task/BAYAN-015A \
  --seed 42
```
