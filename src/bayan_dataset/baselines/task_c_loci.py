"""Task C: Typed figurative locus extraction baselines (trainable token-window & retrieval)."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression

from .data import FAMILIES, DatasetBundle, FoldData
from .metrics import compute_span_metrics, slices_to_char_set

TOKEN_RE = re.compile(r"\S+")


def tokenize_with_offsets(text: str) -> list[tuple[str, int, int]]:
    """Tokenize text into whitespace-delimited tokens with exact character offsets."""
    return [(m.group(0), m.start(), m.end()) for m in TOKEN_RE.finditer(text)]


def _token_features(
    tokens: list[tuple[str, int, int]],
    idx: int,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    tok, _, _ = tokens[idx]
    n = len(tokens)
    feats: dict[str, Any] = {
        "bias": 1.0,
        "word": tok,
        "len": min(len(tok), 12),
        "p2": tok[:2],
        "p3": tok[:3],
        "s2": tok[-2:],
        "s3": tok[-3:],
        "is_first": idx == 0,
        "is_last": idx == n - 1,
        "pos_bin": int(4 * idx / max(n, 1)),
        "prev_word": tokens[idx - 1][0] if idx > 0 else "<BOS>",
        "next_word": tokens[idx + 1][0] if idx + 1 < n else "<EOS>",
    }
    if len(tok) >= 3:
        for j in range(len(tok) - 2):
            feats[f"c3={tok[j:j+3]}"] = 1.0
    if extra:
        feats.update(extra)
    return feats


def _gold_loci_for_record(record_t3: dict[str, Any]) -> list[tuple[frozenset[tuple[str, int]], str]]:
    out: list[tuple[frozenset[tuple[str, int]], str]] = []
    for loc in record_t3["primary_view"]["loci"]:
        chars = slices_to_char_set(loc["locus_slices"])
        fam = loc["analyses"][0]["frame_type"]
        out.append((chars, fam))
    return out


def _assign_token_labels(
    unit_id: str,
    tokens: list[tuple[str, int, int]],
    gold_loci: list[tuple[frozenset[tuple[str, int]], str]],
) -> list[str]:
    labels: list[str] = []
    for _, start, end in tokens:
        tok_chars = frozenset((unit_id, pos) for pos in range(start, end))
        assigned = "O"
        for g_chars, fam in gold_loci:
            if tok_chars & g_chars:
                assigned = fam
                break
        labels.append(assigned)
    return labels


def _merge_token_predictions(
    unit_id: str,
    text_base: str,
    tokens: list[tuple[str, int, int]],
    pred_labels: list[str],
) -> list[dict[str, Any]]:
    spans: list[dict[str, Any]] = []
    cur_lbl = "O"
    cur_start = -1
    cur_end = -1
    for (tok, start, end), lbl in zip(tokens, pred_labels):
        if lbl == "O":
            if cur_lbl != "O":
                spans.append(
                    {
                        "unit_id": unit_id,
                        "start": cur_start,
                        "end": cur_end,
                        "text": text_base[cur_start:cur_end],
                        "family": cur_lbl,
                    }
                )
                cur_lbl = "O"
        else:
            if lbl == cur_lbl:
                cur_end = end
            else:
                if cur_lbl != "O":
                    spans.append(
                        {
                            "unit_id": unit_id,
                            "start": cur_start,
                            "end": cur_end,
                            "text": text_base[cur_start:cur_end],
                            "family": cur_lbl,
                        }
                    )
                cur_lbl = lbl
                cur_start = start
                cur_end = end
    if cur_lbl != "O":
        spans.append(
            {
                "unit_id": unit_id,
                "start": cur_start,
                "end": cur_end,
                "text": text_base[cur_start:cur_end],
                "family": cur_lbl,
            }
        )
    return spans


def _build_training_lexicon(
    train_records: list[dict[str, Any]],
    min_count: int = 2,
    min_precision: float = 0.4,
) -> dict[str, str]:
    """Build a surface-span -> family lexicon strictly from training records."""
    fam_counts: dict[str, Counter[str]] = defaultdict(Counter)
    all_texts: list[str] = []
    for rec in train_records:
        all_texts.append(rec["text_base"])
        for loc in rec["primary_view"]["loci"]:
            fam = loc["analyses"][0]["frame_type"]
            slices = loc["locus_slices"]
            # Use contiguous span text if single-unit, otherwise individual slices
            unit_ids = {s["unit_id"] for s in slices}
            if len(unit_ids) == 1:
                uid = next(iter(unit_ids))
                u_map = {u["unit_id"]: u["text_base"] for u in rec.get("units", [])}
                u_text = u_map.get(uid, rec["text_base"])
                s_min = min(s["start"] for s in slices)
                s_max = max(s["end"] for s in slices)
                span_str = u_text[s_min:s_max].strip()
                if len(span_str) >= 3:
                    fam_counts[span_str][fam] += 1
            for s in slices:
                st = s["text"].strip()
                if len(st) >= 3:
                    fam_counts[st][fam] += 1

    lexicon: dict[str, str] = {}
    for span_str, counts in fam_counts.items():
        total_locus = sum(counts.values())
        if total_locus < min_count:
            continue
        # Count total occurrences in training target texts
        total_occ = sum(t.count(span_str) for t in all_texts)
        if total_occ == 0:
            continue
        if (total_locus / total_occ) >= min_precision:
            best_fam = counts.most_common(1)[0][0]
            lexicon[span_str] = best_fam
    return lexicon


def _predict_with_lexicon(
    unit_id: str,
    text_base: str,
    lexicon: dict[str, str],
) -> list[dict[str, Any]]:
    if not lexicon:
        return []
    spans: list[dict[str, Any]] = []
    occupied = [False] * len(text_base)
    for phrase in sorted(lexicon.keys(), key=len, reverse=True):
        fam = lexicon[phrase]
        pattern = re.compile(rf"(?<!\S){re.escape(phrase)}(?!\S)")
        for m in pattern.finditer(text_base):
            s, e = m.start(), m.end()
            if any(occupied[s:e]):
                continue
            for pos in range(s, e):
                occupied[pos] = True
            spans.append(
                {
                    "unit_id": unit_id,
                    "start": s,
                    "end": e,
                    "text": text_base[s:e],
                    "family": fam,
                }
            )
    spans.sort(key=lambda x: x["start"])
    return spans


def run_task_c_cv(
    bundle: DatasetBundle,
    folds: list[FoldData],
    seed: int = 42,
) -> dict[str, Any]:
    """Run Task C typed locus extraction baselines across 5-fold grouped CV."""
    variants: dict[str, Any] = {}
    all_predictions: list[dict[str, Any]] = []

    for variant_key in ("token_window_logreg", "training_lexicon_retrieval"):
        gold_all: list[list[tuple[frozenset[tuple[str, int]], str]]] = []
        pred_all: list[list[tuple[frozenset[tuple[str, int]], str]]] = []
        fold_metrics: list[dict[str, Any]] = []

        for fold_data in folds:
            train_t3 = [bundle.by_cid_t3[c] for c in fold_data.train_cids]
            eval_t3 = [bundle.by_cid_t3[c] for c in fold_data.eval_cids]

            if variant_key == "token_window_logreg":
                x_dicts: list[dict[str, Any]] = []
                y_toks: list[str] = []
                for rec in train_t3:
                    gold_loci = _gold_loci_for_record(rec)
                    uid = rec["target_unit_id"]
                    toks = tokenize_with_offsets(rec["text_base"])
                    lbls = _assign_token_labels(uid, toks, gold_loci)
                    for idx in range(len(toks)):
                        x_dicts.append(_token_features(toks, idx))
                        y_toks.append(lbls[idx])

                vec = DictVectorizer(sparse=True)
                x_tr = vec.fit_transform(x_dicts)
                clf = LogisticRegression(
                    max_iter=500,
                    class_weight="balanced",
                    random_state=seed,
                )
                clf.fit(x_tr, y_toks)
            else:
                lexicon = _build_training_lexicon(train_t3)

            gold_fold: list[list[tuple[frozenset[tuple[str, int]], str]]] = []
            pred_fold: list[list[tuple[frozenset[tuple[str, int]], str]]] = []

            for rec in eval_t3:
                g_loci = _gold_loci_for_record(rec)
                uid = rec["target_unit_id"]
                text_base = rec["text_base"]

                if variant_key == "token_window_logreg":
                    toks = tokenize_with_offsets(text_base)
                    if toks:
                        f_dicts = [_token_features(toks, idx) for idx in range(len(toks))]
                        p_lbls = list(clf.predict(vec.transform(f_dicts)))
                        pred_spans = _merge_token_predictions(uid, text_base, toks, p_lbls)
                    else:
                        pred_spans = []
                else:
                    pred_spans = _predict_with_lexicon(uid, text_base, lexicon)

                p_loci = [
                    (
                        frozenset((sp["unit_id"], pos) for pos in range(sp["start"], sp["end"])),
                        sp["family"],
                    )
                    for sp in pred_spans
                ]

                gold_fold.append(g_loci)
                pred_fold.append(p_loci)
                gold_all.append(g_loci)
                pred_all.append(p_loci)

                all_predictions.append(
                    {
                        "task": "task_c",
                        "variant": variant_key,
                        "fold": fold_data.fold,
                        "candidate_id": rec["candidate_id"],
                        "text_register": rec["text_register"],
                        "text_base": text_base,
                        "target_unit_id": uid,
                        "gold_loci": [
                            {
                                "family": loc["analyses"][0]["frame_type"],
                                "slices": loc["locus_slices"],
                                "discontinuous": len(loc["locus_slices"]) > 1,
                            }
                            for loc in rec["primary_view"]["loci"]
                        ],
                        "predicted_loci": pred_spans,
                    }
                )

            fm = compute_span_metrics(gold_fold, pred_fold, label_vocab=FAMILIES)
            fm["fold"] = fold_data.fold
            fold_metrics.append(fm)

        overall = compute_span_metrics(gold_all, pred_all, label_vocab=FAMILIES)
        variants[variant_key] = {
            "overall": overall,
            "folds": fold_metrics,
            "discontinuous_simplification_note": (
                "Contiguous token-merging baseline cannot emit discontinuous multi-slice spans "
                "or overlapping spans on the same characters; evaluation preserves exact "
                "discontinuous and overlapping gold BaseSlice sets."
            ),
        }

    return {
        "variants": variants,
        "predictions": all_predictions,
    }
