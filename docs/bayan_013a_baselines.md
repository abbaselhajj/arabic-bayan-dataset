# BAYAN-013A — First Executable NLP Baselines

> **Internal Research Use Only** — All evaluations use AI-reviewed provisional research candidates (`BAYAN_internal_research_v0.1`), not untouched human gold-standard ground truth.

## 1. Authoritative Inputs & Integrity

- **Consolidation checkpoint**: `49093f4972829e7359e361a0b0052571c3054328` (`consolidation/bayan-012c-final`)
- **Dataset archive**: `BAYAN_internal_research_v0.1.zip` (SHA-256 `161759813b859830e42e94d7db8bc8e0d2b34b2d2f7876aaf296cfaeb4b2e170`)
- **Verified inventory**:
  - 619 primary candidates
  - 572 compiled annotations (372 `FIGURATIVE`, 200 `LITERAL_NEGATIVE`)
  - 526 compiled passages
  - 476 primary figurative loci
  - 47 quarantined candidates
  - 50 independent evaluation candidates preserved separately

### Known Mechanical Quarantine Issue (`BAYAN-010C-032`)

`BAYAN-010C-032` is quarantined in `quarantined.jsonl` because three `field_evidence` entries (indices `30`, `31`, `32`) reference a removed `extensions[0]` entry while `interpretations[0].loci[1].analyses[0].frame.extensions` is empty (`[]`):
- `interpretations[0].loci[1].analyses[0].frame.extensions[0].kind` (`ANNOTATOR_INFERRED`)
- `interpretations[0].loci[1].analyses[0].frame.extensions[0].selectors` (`SOURCE_EXPLICIT`)
- `interpretations[0].loci[1].analyses[0].frame.extensions[0].gloss_ar` (`ANNOTATOR_INFERRED`)

**Mechanical correction**: Remove those three orphaned `field_evidence` entries from `BAYAN-010C-032`. The frozen v0.1 dataset is **not** modified; baselines run on the verified 572-record compiled package.

## 2. Evaluation Protocol

- **Primary evaluation**: 5-fold grouped cross-validation (`grouped_cv_manifest.json`) over **96 eligible `NATURALLY_OCCURRING_TEXT` records** across **47 leakage groups**.
- **Leakage isolation**: For each fold, all records belonging to the fold's held-out `leakage_group_ids` are excluded from training. All remaining records among the 572 compiled annotations (including `SCHOLARLY_TEXTBOOK_REFERENCE` and reserved records, which have zero leakage-group overlap with the 47 CV groups) serve as training-only data.
- **Strict feature hygiene**: Only `text_base`, contextual `units`, `target_unit_id`, and `representative_weight` (as training `sample_weight`) are used by models. Annotation metadata, review notes, component labels, `source_origin_class`, `candidate_id`, and `hard_negative_cues` are never used as predictive features.
- **Provisional test isolation**: The 15-record `test_provisional` split is never used for hyperparameter tuning or model selection.

## 3. Implemented Baselines

- **Task A (`src/bayan_dataset/baselines/task_a_detection.py`)**: Majority-class, word TF-IDF `(1,2)`, char `char_wb` TF-IDF `(3,5)`, and combined word+char TF-IDF with `LogisticRegression` and `LinearSVC`, comparing `target_only` vs `context_aware` (`[TARGET] ... [/TARGET]` among contextual `units`).
- **Task B (`src/bayan_dataset/baselines/task_b_multilabel.py`)**: One-vs-Rest `LogisticRegression` and `LinearSVC` over the 5 families (`TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `KINAYA`, `MAJAZ_AQLI`), comparing direct multilabel vs two-stage detection-then-classification, and explicitly distinguishing `absent_in_eval` (`support == 0`, e.g. `KINAYA` in CV) from poor performance.
- **Task C (`src/bayan_dataset/baselines/task_c_loci.py`)**: Trainable whitespace token-window `LogisticRegression` and training-derived surface span retrieval lexicon predicting `(unit_id, start, end, text, family)`, evaluated against exact discontinuous/overlapping gold `BaseSlice` sets.
- **Task D (`src/bayan_dataset/baselines/task_d_components.py`)**: Explicit surface component loader with exact `units[*].text_base` offset verification, comparing `oracle_locus_conditioned` vs `end_to_end_target_unit` token-window `LogisticRegression` across prioritized roles.
- **Task E (`src/bayan_dataset/baselines/task_e_implicit.py`)**: Executable loader and evaluation contract for `ELIDED_CONCEPT` components (`role`, `category`, `concept_gloss_ar`), verifying zero fabricated surface spans and documenting the limitations of exact string matching for semantically equivalent Arabic conceptual glosses.

## 4. Reproducibility

```bash
pip install -e ".[dev]"
pip install scikit-learn numpy scipy pandas matplotlib
pytest -q
PYTHONPATH=src python3 scripts/run_bayan_013a_baselines.py \
  --data-dir /path/to/BAYAN_internal_research_v0.1 \
  --zip-path /path/to/BAYAN_internal_research_v0.1.zip \
  --output-dir _inbox_from_task/BAYAN-013A \
  --seed 42
```
