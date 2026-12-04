"""Targeted automated tests for BAYAN-015A data governance, supervision, metrics, context, and transformer pipeline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import torch
from transformers import BertConfig, BertForSequenceClassification

from bayan_dataset.bayan_015a.data import (
    FAMILIES,
    BayanV05Bundle,
    build_verified_context_input,
    prepare_examples,
    validate_split_and_leakage_integrity,
)
from bayan_dataset.bayan_015a.inference import BayanTransformerPredictor
from bayan_dataset.bayan_015a.metrics import compute_task_a_metrics, compute_task_b_metrics
from bayan_dataset.bayan_015a.modeling import (
    TransformerTrainConfig,
    compute_multilabel_pos_weights,
    run_transformer_experiment,
)


def _make_record(
    cid: str,
    split: str = "train",
    passage_id: str | None = None,
    leakage_group_id: str | None = None,
    source_origin_class: str = "NATURALLY_OCCURRING_TEXT",
    preferred_families: list[str] | None = None,
    all_families: list[str] | None = None,
    units: list[dict[str, Any]] | None = None,
    target_unit_id: str = "u0",
) -> tuple[dict[str, Any], dict[str, Any]]:
    pid = passage_id or f"psg_{cid}"
    lg = leakage_group_id or f"LG_{cid}"
    pfams = preferred_families if preferred_families is not None else []
    afams = all_families if all_families is not None else pfams
    u_list = units or [
        {
            "unit_id": "u0",
            "unit_index": 0,
            "unit_kind": "PROSE_SENTENCE",
            "text_display": "الشَّمْسُ ضَاحِكَةٌ",
            "text_base": "الشمس ضاحكة",
        }
    ]
    r1 = {
        "candidate_id": cid,
        "annotation_id": f"ann_{cid}",
        "passage_id": pid,
        "target_unit_id": target_unit_id,
        "text_display": u_list[0].get("text_display", u_list[0]["text_base"]),
        "text_base": "الشمس ضاحكة",
        "units": u_list,
        "text_register": "MODERN_EXPOSITORY",
        "source_origin_class": source_origin_class,
        "leakage_group_id": lg,
        "proposed_split": split,
        "representative_weight": 1.0,
        "uncertainty_metadata": {
            "original_review_status": "APPROVED",
            "interpretation_count": 1 if pfams == afams else 2,
        },
        "label": "FIGURATIVE" if len(afams) > 0 else "LITERAL_NEGATIVE",
    }
    r2 = {
        "candidate_id": cid,
        "annotation_id": f"ann_{cid}",
        "passage_id": pid,
        "target_unit_id": target_unit_id,
        "text_display": u_list[0].get("text_display", u_list[0]["text_base"]),
        "text_base": "الشمس ضاحكة",
        "units": u_list,
        "text_register": "MODERN_EXPOSITORY",
        "source_origin_class": source_origin_class,
        "leakage_group_id": lg,
        "proposed_split": split,
        "representative_weight": 1.0,
        "uncertainty_metadata": r1["uncertainty_metadata"],
        "primary_view": {"families": pfams},
        "all_families": afams,
    }
    return r1, r2


def _make_bundle(
    records: list[tuple[dict[str, Any], dict[str, Any]]],
    holdout_pids: frozenset[str] = frozenset(),
    reserved_pids: frozenset[str] = frozenset(),
    reserved_cids: frozenset[str] = frozenset(),
    unverified_cids: frozenset[str] = frozenset(),
) -> BayanV05Bundle:
    t1 = [r[0] for r in records]
    t2 = [r[1] for r in records]
    return BayanV05Bundle(
        data_dir=Path("/tmp"),
        manifest={"dataset_version": "BAYAN_internal_research_v0.5"},
        proposed_split_manifest={},
        task1=t1,
        task2=t2,
        by_cid_t1={r["candidate_id"]: r for r in t1},
        by_cid_t2={r["candidate_id"]: r for r in t2},
        frozen_holdout_passage_ids=holdout_pids,
        reserved_eval_passage_ids=reserved_pids,
        reserved_eval_candidate_ids=reserved_cids,
        unverified_adjacency_cids=unverified_cids,
    )


def test_no_frozen_holdout_leakage_fails_safely(monkeypatch: pytest.MonkeyPatch) -> None:
    from bayan_dataset.bayan_015a import data as data_mod

    monkeypatch.setitem(data_mod.EXPECTED_V05_COUNTS, "train", 1)
    monkeypatch.setitem(data_mod.EXPECTED_V05_COUNTS, "dev", 1)
    monkeypatch.setitem(data_mod.EXPECTED_V05_COUNTS, "test_provisional", 1)

    recs = [
        _make_record("c1", "train", passage_id="psg_holdout"),
        _make_record("c2", "dev", passage_id="psg_dev"),
        _make_record("c3", "test_provisional", passage_id="psg_test"),
    ]
    bundle = _make_bundle(recs, holdout_pids=frozenset({"psg_holdout"}))
    with pytest.raises(ValueError, match="Frozen holdout passage_id leaked"):
        validate_split_and_leakage_integrity(bundle)


def test_no_reserved_eval_leakage_fails_safely(monkeypatch: pytest.MonkeyPatch) -> None:
    from bayan_dataset.bayan_015a import data as data_mod

    monkeypatch.setitem(data_mod.EXPECTED_V05_COUNTS, "train", 1)
    monkeypatch.setitem(data_mod.EXPECTED_V05_COUNTS, "dev", 1)
    monkeypatch.setitem(data_mod.EXPECTED_V05_COUNTS, "test_provisional", 1)

    recs = [
        _make_record("c1", "train", passage_id="psg_tr"),
        _make_record("c_res", "dev", passage_id="psg_dev"),
        _make_record("c3", "test_provisional", passage_id="psg_test"),
    ]
    bundle = _make_bundle(recs, reserved_cids=frozenset({"c_res"}))
    with pytest.raises(ValueError, match="Reserved evaluation overlap"):
        validate_split_and_leakage_integrity(bundle)


def test_preferred_vs_alternative_supervision_and_multihot() -> None:
    recs = [
        _make_record("c_pref_lit", "train", preferred_families=[], all_families=["ISTIARA"]),
        _make_record("c_multi", "dev", preferred_families=["ISTIARA", "KINAYA"]),
        _make_record("c_lit", "dev", preferred_families=[]),
    ]
    bundle = _make_bundle(recs)
    examples = prepare_examples(bundle, allowed_splits=("train", "dev"))
    by_id = {e.candidate_id: e for e in examples}

    ex_pref_lit = by_id["c_pref_lit"]
    assert ex_pref_lit.preferred_binary_label == "LITERAL_NEGATIVE"
    assert ex_pref_lit.alternative_binary_label == "FIGURATIVE"
    assert ex_pref_lit.preferred_multihot == (0, 0, 0, 0, 0)
    assert ex_pref_lit.preferred_vs_alternative_conflict is True

    ex_multi = by_id["c_multi"]
    assert ex_multi.preferred_binary_label == "FIGURATIVE"
    assert ex_multi.preferred_multihot == (0, 1, 0, 1, 0)

    ex_lit = by_id["c_lit"]
    assert ex_lit.preferred_binary_label == "LITERAL_NEGATIVE"
    assert ex_lit.preferred_multihot == (0, 0, 0, 0, 0)


def test_refuses_test_provisional_in_prepare_examples() -> None:
    bundle = _make_bundle([_make_record("c1", "test_provisional")])
    with pytest.raises(ValueError, match="Disallowed split"):
        prepare_examples(bundle, allowed_splits=("train", "test_provisional"))


def test_context_fallback_rules() -> None:
    # 1. UNVERIFIED_POST_FILTER_ADJACENCY -> fallback
    r_unver, _ = _make_record(
        "c_unver",
        units=[
            {"unit_id": "u_prev", "unit_index": 0, "text_base": "سابق"},
            {"unit_id": "u0", "unit_index": 1, "text_base": "الهدف"},
        ],
        target_unit_id="u0",
    )
    txt, status, has_ctx = build_verified_context_input(r_unver, frozenset({"c_unver"}))
    assert has_ctx is False
    assert status == "FALLBACK_UNVERIFIED_POST_FILTER_ADJACENCY"
    assert "[PREV]" not in txt

    # 2. u_prev named unit with unit_index >= target_unit_index -> fallback
    r_bad_order, _ = _make_record(
        "c_bad",
        units=[
            {"unit_id": "u0", "unit_index": 0, "text_base": "الهدف"},
            {"unit_id": "u_prev", "unit_index": 1, "text_base": "سابق مزعوم"},
        ],
        target_unit_id="u0",
    )
    txt2, status2, has_ctx2 = build_verified_context_input(r_bad_order)
    assert has_ctx2 is False
    assert status2 == "FALLBACK_CONTRADICTORY_U_PREV_ORDER"

    # 3. Valid context preserves unit_index order
    r_valid, _ = _make_record(
        "c_ok",
        units=[
            {"unit_id": "u_next", "unit_index": 2, "text_base": "لاحق"},
            {"unit_id": "u_prev", "unit_index": 0, "text_base": "سابق"},
            {"unit_id": "u0", "unit_index": 1, "text_base": "الشمس ضاحكة"},
        ],
        target_unit_id="u0",
    )
    txt3, status3, has_ctx3 = build_verified_context_input(r_valid)
    assert has_ctx3 is True
    assert status3 == "VERIFIED_CONTEXT"
    assert txt3 == "[PREV] سابق [/PREV] [TARGET] الشمس ضاحكة [/TARGET] [NEXT] لاحق [/NEXT]"


def test_multilabel_metrics_fixed_vs_supported() -> None:
    y_true = [["ISTIARA"], ["TASHBIH"], []]
    y_pred = [["ISTIARA"], ["ISTIARA"], []]
    m = compute_task_b_metrics(y_true, y_pred)
    assert m["supported_families"] == ["TASHBIH", "ISTIARA"]
    assert m["unsupported_families"] == ["MAJAZ_MURSAL", "KINAYA", "MAJAZ_AQLI"]
    assert m["per_family"]["KINAYA"]["status"] == "ABSENT_IN_EVAL"
    assert m["macro_f1_supported_families"] > m["macro_f1_all_5_families"]
    assert m["exact_set_match"] == pytest.approx(2 / 3, abs=1e-5)


def test_task_a_metrics_and_pos_weights() -> None:
    m = compute_task_a_metrics(["LITERAL_NEGATIVE", "FIGURATIVE"], ["LITERAL_NEGATIVE", "FIGURATIVE"])
    assert m["accuracy"] == 1.0
    assert m["macro_f1"] == 1.0
    pw = compute_multilabel_pos_weights([(0, 1, 0, 0, 0), (0, 0, 0, 0, 0), (0, 0, 0, 0, 0), (0, 0, 0, 0, 0)])
    assert len(pw) == 5
    assert pw[1] > 1.0


class _DummyTokenizer:
    pad_token_id = 0

    def __call__(self, texts, truncation=True, max_length=32, padding=False, return_tensors=None):
        if isinstance(texts, str):
            ids = [min(len(w) + 1, 99) for w in texts.split()][:max_length] or [1]
            mask = [1] * len(ids)
            if return_tensors == "pt":
                return {
                    "input_ids": torch.tensor([ids], dtype=torch.long),
                    "attention_mask": torch.tensor([mask], dtype=torch.long),
                }
            return {"input_ids": ids, "attention_mask": mask}
        all_ids, all_masks = [], []
        for t in texts:
            ids = [min(len(w) + 1, 99) for w in t.split()][:max_length] or [1]
            all_ids.append(ids)
            all_masks.append([1] * len(ids))
        return {"input_ids": all_ids, "attention_mask": all_masks}

    def save_pretrained(self, path: Path) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)


def test_tiny_transformer_pipeline_and_inference_smoke(tmp_path: Path) -> None:
    recs = [
        _make_record("tr1", "train", preferred_families=["ISTIARA"]),
        _make_record("tr2", "train", preferred_families=[]),
        _make_record("dv1", "dev", preferred_families=["ISTIARA"]),
        _make_record("dv2", "dev", preferred_families=[]),
    ]
    bundle = _make_bundle(recs)
    examples = prepare_examples(bundle)
    train_ex = [e for e in examples if e.split == "train"]
    dev_ex = [e for e in examples if e.split == "dev"]

    tiny_cfg_a = BertConfig(vocab_size=128, hidden_size=16, num_hidden_layers=1, num_attention_heads=2, intermediate_size=32, num_labels=1)
    tiny_model_a = BertForSequenceClassification(tiny_cfg_a)
    tiny_cfg_b = BertConfig(vocab_size=128, hidden_size=16, num_hidden_layers=1, num_attention_heads=2, intermediate_size=32, num_labels=len(FAMILIES))
    tiny_model_b = BertForSequenceClassification(tiny_cfg_b)
    tok = _DummyTokenizer()

    res_a = run_transformer_experiment(
        TransformerTrainConfig(experiment_id="smoke_a1", task="task_a", input_mode="target_only", max_epochs=1, batch_size=2, fp16=False),
        train_ex,
        dev_ex,
        tmp_path,
        model=tiny_model_a,
        tokenizer=tok,
    )
    res_b = run_transformer_experiment(
        TransformerTrainConfig(experiment_id="smoke_b1", task="task_b", input_mode="target_only", max_epochs=1, batch_size=2, fp16=False),
        train_ex,
        dev_ex,
        tmp_path,
        model=tiny_model_b,
        tokenizer=tok,
    )
    assert [p["candidate_id"] for p in res_a["dev_predictions"]] == ["dv1", "dv2"]
    assert [p["candidate_id"] for p in res_b["dev_predictions"]] == ["dv1", "dv2"]

    predictor = BayanTransformerPredictor(task_a_model=tiny_model_a, task_b_model=tiny_model_b, tokenizer=tok)
    pred = predictor.predict("أنشبت المنية أظفارها")
    assert pred.predicted_binary_decision in ("FIGURATIVE", "LITERAL_NEGATIVE")
    assert set(pred.family_probabilities.keys()) == set(FAMILIES)
