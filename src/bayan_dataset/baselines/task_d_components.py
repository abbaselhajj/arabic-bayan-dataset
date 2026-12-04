"""Task D: Explicit surface component loader, offset verifier, and oracle vs end-to-end baselines."""

from __future__ import annotations

from collections import Counter
from typing import Any

from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression

from .data import DatasetBundle, FoldData
from .metrics import compute_span_metrics, slices_to_char_set
from .task_c_loci import _merge_token_predictions, _token_features, tokenize_with_offsets

PRIORITIZED_ROLES: tuple[str, ...] = (
    "mushabbah",
    "mushabbah_bihi",
    "pair_adat",
    "lafz_mustaar",
    "lazima_takhyiliyya",
    "makni_bihi_surface",
    "lafz_majazi",
    "qarina_anchor",
)


def verify_and_extract_surface_components(
    record_t4: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Load SURFACE components and verify exact surface offsets against units[*].text_base."""
    units_map = {u["unit_id"]: u["text_base"] for u in record_t4.get("units", [])}
    if not units_map:
        units_map = {record_t4["target_unit_id"]: record_t4["text_base"]}

    stats = {"surface_total": 0, "covert_pronoun_total": 0, "offset_verified": 0, "offset_mismatches": 0}
    extracted: list[dict[str, Any]] = []

    for comp in record_t4["primary_view"]["explicit_components"]:
        realization = comp.get("realization")
        if realization == "COVERT_PRONOUN":
            stats["covert_pronoun_total"] += 1
            gov = comp.get("governor_slice")
            if gov:
                u_txt = units_map.get(gov["unit_id"], "")
                if u_txt[gov["start"]:gov["end"]] == gov["text"]:
                    stats["offset_verified"] += 1
                else:
                    stats["offset_mismatches"] += 1
            continue

        if realization != "SURFACE":
            continue

        stats["surface_total"] += 1
        slices = comp.get("extent_slices") or (
            [comp["head_slice"]] if comp.get("head_slice") else []
        )
        for sl in slices:
            u_txt = units_map.get(sl["unit_id"], "")
            if u_txt[sl["start"]:sl["end"]] == sl["text"]:
                stats["offset_verified"] += 1
            else:
                stats["offset_mismatches"] += 1

        extracted.append(
            {
                "role": comp["role"],
                "frame_type": comp["frame_type"],
                "locus_id": comp["locus_id"],
                "slices": slices,
                "char_set": slices_to_char_set(slices),
            }
        )

    return extracted, stats


def run_task_d_cv(
    bundle: DatasetBundle,
    folds: list[FoldData],
    seed: int = 42,
) -> dict[str, Any]:
    """Run Task D explicit surface component baselines (oracle-locus vs end-to-end)."""
    # Verify offsets across entire 572-record export
    offset_audit = Counter()
    role_counts_all = Counter()
    for rec in bundle.task4:
        comps, st = verify_and_extract_surface_components(rec)
        for k, v in st.items():
            offset_audit[k] += v
        for c in comps:
            role_counts_all[c["role"]] += 1

    all_roles = tuple(sorted(role_counts_all.keys()))
    variants: dict[str, Any] = {}
    all_predictions: list[dict[str, Any]] = []

    for mode in ("oracle_locus_conditioned", "end_to_end_target_unit"):
        oracle_conditioned = mode == "oracle_locus_conditioned"
        gold_all: list[list[tuple[frozenset[tuple[str, int]], str]]] = []
        pred_all: list[list[tuple[frozenset[tuple[str, int]], str]]] = []
        fold_metrics: list[dict[str, Any]] = []

        for fold_data in folds:
            train_t4 = [bundle.by_cid_t4[c] for c in fold_data.train_cids]
            eval_t4 = [bundle.by_cid_t4[c] for c in fold_data.eval_cids]

            x_dicts: list[dict[str, Any]] = []
            y_toks: list[str] = []

            for rec in train_t4:
                cid = rec["candidate_id"]
                rec_t3 = bundle.by_cid_t3[cid]
                uid = rec["target_unit_id"]
                toks = tokenize_with_offsets(rec["text_base"])
                comps, _ = verify_and_extract_surface_components(rec)

                if oracle_conditioned:
                    # Restrict training tokens to tokens inside gold loci and include gold family
                    loci = rec_t3["primary_view"]["loci"]
                    if not loci:
                        continue
                    for loc in loci:
                        loc_chars = slices_to_char_set(loc["locus_slices"])
                        fam = loc["analyses"][0]["frame_type"]
                        loc_comps = [c for c in comps if c["locus_id"] == loc["locus_id"]]
                        for idx, (_, s, e) in enumerate(toks):
                            t_chars = frozenset((uid, p) for p in range(s, e))
                            if not (t_chars & loc_chars):
                                continue
                            lbl = "O"
                            for c in loc_comps:
                                if t_chars & c["char_set"]:
                                    lbl = c["role"]
                                    break
                            x_dicts.append(_token_features(toks, idx, extra={"oracle_family": fam}))
                            y_toks.append(lbl)
                else:
                    for idx, (_, s, e) in enumerate(toks):
                        t_chars = frozenset((uid, p) for p in range(s, e))
                        lbl = "O"
                        for c in comps:
                            if t_chars & c["char_set"]:
                                lbl = c["role"]
                                break
                        x_dicts.append(_token_features(toks, idx))
                        y_toks.append(lbl)

            vec = DictVectorizer(sparse=True)
            x_tr = vec.fit_transform(x_dicts)
            clf = LogisticRegression(max_iter=500, class_weight="balanced", random_state=seed)
            clf.fit(x_tr, y_toks)

            gold_fold: list[list[tuple[frozenset[tuple[str, int]], str]]] = []
            pred_fold: list[list[tuple[frozenset[tuple[str, int]], str]]] = []

            for rec in eval_t4:
                cid = rec["candidate_id"]
                rec_t3 = bundle.by_cid_t3[cid]
                uid = rec["target_unit_id"]
                text_base = rec["text_base"]
                toks = tokenize_with_offsets(text_base)
                comps, _ = verify_and_extract_surface_components(rec)
                g_items = [(c["char_set"], c["role"]) for c in comps]

                pred_spans: list[dict[str, Any]] = []
                if oracle_conditioned:
                    for loc in rec_t3["primary_view"]["loci"]:
                        loc_chars = slices_to_char_set(loc["locus_slices"])
                        fam = loc["analyses"][0]["frame_type"]
                        loc_tok_indices = [
                            idx
                            for idx, (_, s, e) in enumerate(toks)
                            if frozenset((uid, p) for p in range(s, e)) & loc_chars
                        ]
                        if not loc_tok_indices:
                            continue
                        f_dicts = [
                            _token_features(toks, idx, extra={"oracle_family": fam})
                            for idx in loc_tok_indices
                        ]
                        p_lbls = list(clf.predict(vec.transform(f_dicts)))
                        sub_toks = [toks[idx] for idx in loc_tok_indices]
                        for sp in _merge_token_predictions(uid, text_base, sub_toks, p_lbls):
                            pred_spans.append(
                                {
                                    "unit_id": sp["unit_id"],
                                    "start": sp["start"],
                                    "end": sp["end"],
                                    "text": sp["text"],
                                    "role": sp["family"],
                                    "oracle_locus_id": loc["locus_id"],
                                }
                            )
                else:
                    if toks:
                        f_dicts = [_token_features(toks, idx) for idx in range(len(toks))]
                        p_lbls = list(clf.predict(vec.transform(f_dicts)))
                        for sp in _merge_token_predictions(uid, text_base, toks, p_lbls):
                            pred_spans.append(
                                {
                                    "unit_id": sp["unit_id"],
                                    "start": sp["start"],
                                    "end": sp["end"],
                                    "text": sp["text"],
                                    "role": sp["family"],
                                }
                            )

                p_items = [
                    (
                        frozenset((sp["unit_id"], p) for p in range(sp["start"], sp["end"])),
                        sp["role"],
                    )
                    for sp in pred_spans
                ]

                gold_fold.append(g_items)
                pred_fold.append(p_items)
                gold_all.append(g_items)
                pred_all.append(p_items)

                all_predictions.append(
                    {
                        "task": "task_d",
                        "variant": mode,
                        "oracle_conditioned": oracle_conditioned,
                        "fold": fold_data.fold,
                        "candidate_id": cid,
                        "text_base": text_base,
                        "gold_components": [
                            {"role": c["role"], "frame_type": c["frame_type"], "slices": c["slices"]}
                            for c in comps
                        ],
                        "predicted_components": pred_spans,
                    }
                )

            fm = compute_span_metrics(gold_fold, pred_fold, label_vocab=all_roles)
            fm["fold"] = fold_data.fold
            fold_metrics.append(fm)

        overall = compute_span_metrics(gold_all, pred_all, label_vocab=all_roles)
        variants[mode] = {
            "oracle_conditioned": oracle_conditioned,
            "overall": overall,
            "folds": fold_metrics,
        }

    return {
        "offset_audit": dict(offset_audit),
        "prioritized_roles": list(PRIORITIZED_ROLES),
        "variants": variants,
        "predictions": all_predictions,
    }
