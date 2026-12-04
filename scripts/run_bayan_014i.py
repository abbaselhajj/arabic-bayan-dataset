#!/usr/bin/env python3
"""BAYAN-014I: Incremental v0.3 consolidation, language/leakage audits, and Wave 004 staging."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import (  # noqa: E402
    classify_and_compile,
    extract_target_unit,
    load_incremental_base,
    load_jsonl,
    norm_ar,
    run_incremental_consolidation,
    sha256_file,
    tok_jaccard,
    write_jsonl,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon  # noqa: E402

CONSOLIDATION_COMMIT = "1ca320b915dda24d2950731eb4bc61505fed6f29"
ACQUISITION_COMMIT = "27a32fb38ec33af02f94e489b7c529223d24e778"

PINNED_BUNDLE_FILES = [
    "pyproject.toml",
    "docs/annotation_compiler.md",
    "lexicons/frozen_urfiyya_lexicon.json",
    "scripts/compile_candidates.py",
    "src/bayan_dataset/__init__.py",
    "src/bayan_dataset/compiler.py",
    "src/bayan_dataset/identity.py",
    "src/bayan_dataset/projection.py",
    "src/bayan_dataset/schema.py",
    "src/bayan_dataset/store_validator.py",
]

CONTRACT_CORRECTION_NOTE_MD = """# BAYAN-014I Wave 004 Annotation Contract Correction Note (`bayan-review-candidate/v1`)

Use `src/bayan_dataset/schema.py`, `src/bayan_dataset/compiler.py`, and `docs/annotation_compiler.md` as the authoritative contract (`ConfigDict(extra="forbid")`).

1. **Five Operational Families (`frame_type`)**: `TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `KINAYA`, `MAJAZ_AQLI` (no separate `TAMTHIL` family; use `TASHBIH.scope="TAMTHILI"` or `ISTIARA.mention_mode="TAMTHILIYYA"`).
2. **Candidate Selectors vs. Compiled Slices**: Submit `SurfaceSelector`s (`{"unit_id", "text", "granularity", "occurrence?"}`) in `extent_selectors` / `locus_selectors` / `anchor_selectors`; `compile_candidates.py` generates `BaseSlice` offsets (`extent_slices`, etc.).
3. **Supported `pairing_topology` Values (`TASHBIH`)**: `SINGLE`, `PARALLEL`, `COMPOUND` (with `shared_wajh` / `pair_wajh`).
4. **`MAJAZ_AQLI` Relation Field**: Use `isnad_alaqa` (not `alaqa`) with `musnad`, `musnad_ilayhi_zahir`, `musnad_ilayhi_haqiqi`, `qarina`.
5. **Valid Realization & Morphology Enums**:
   - `RealizationKind`: `SURFACE`, `COVERT_PRONOUN`, `ELIDED_CONCEPT` (with `concept_gloss_ar`), `NOT_APPLICABLE`.
   - `SliceGranularity`: `WORD`, `SUBWORD_PROCLITIC`, `SUBWORD_STEM`, `SUBWORD_ENCLITIC`, `PHRASE`, `CLAUSE` (no `SENTENCE`).
   - `ISTIARA.locus_morphology`: `ISM_JAMID_ASLIYYA`, `FIL_TABAIYYA`, `MUSHTAQ_TABAIYYA`, `HARF_TABAIYYA`, `TARKIB_TAMTHILIYYA`.
6. **Locus vs. Components**: Anchor `locus_selectors` to the figurative locus span; anchor `lafz_mustaar` / `lafz_majazi` / `musnad` strictly to the specific borrowed/shifted component.
7. **Conventionalized Expressions vs. Active Transfer**: Check `lexicons/frozen_urfiyya_lexicon.json`; do not label frozen conventionalized idioms as active figurative transfer (`hard_negative_cues` if relevant).
8. **Appropriate `KINAYA` Inference**: Only mark `KINAYA` where the surface expression (`makni_bihi_surface`) genuinely conveys a non-literal concomitant implication (`target.makni_anhu`), omitting `null` fields.
9. **Unverified External Context**: Context windows carry `UNVERIFIED_POST_FILTER_ADJACENCY`; do not assume unverified adjacency if context is insufficient (`REQUIRES_EXTERNAL_CONTEXT`).
10. **Unresolved vs. Literal-Negative & Alternatives**: Set `confirmed_literal_negative: true` with `loci: []` only for genuine literal passages; set `review_status: "UNRESOLVED"` with `unresolved_fields` when blocked. Preserve defensible alternatives in ranked `analyses[]` / `interpretations[]`.
"""

# Distinctive Persian/Urdu markers excluding homographic Arabic tokens like ان, اما, يك
PERSIAN_MARKERS = {
    "از", "است", "در", "این", "آن", "که", "را", "با", "یک", "یکی", "شود", "شد", "بود",
    "نیست", "هست", "های", "برای", "براي", "خود", "دیگر", "همه", "چون", "اگر",
    "می", "می‌", "نیز", "کنند", "کرد", "دارد", "دارند", "باشد", "باشند", "گفت",
    "شده", "گردید", "توان", "می‌توان", "بسیار", "يكي", "هاي", "مي", "نيست", "ديگر",
    "اين", "كه", "چيست", "سخن", "چنين", "همين",
}
URDU_MARKERS = {"ہے", "ہیں", "کا", "کی", "کے", "کو", "سے", "میں", "اور", "نہیں", "تھا", "تھی", "تھے"}
ARABIC_MARKERS = {
    "في", "من", "على", "إلى", "الى", "عن", "مع", "هذا", "هذه", "ذلك", "تلك", "التي", "الذي",
    "الذين", "أن", "إن", "كان", "كانت", "لم", "لن", "قد", "لا", "ما", "هو", "هي",
    "هم", "نحن", "أنت", "بين", "عند", "بعد", "قبل", "كل", "بعض", "غير", "أو", "ثم", "حتى",
    "كما", "لأن", "إذا", "لكن", "وقد", "ولم", "وهو", "وهي", "وفي", "ومن", "وعلى",
}
PERSIAN_CHARS = set("پچژگ")
URDU_CHARS = set("ٹڈڑںےھہ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_show_bytes(commit: str, rel_path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{commit}:{rel_path}"], cwd=REPO_ROOT)


def screen_unit_language(text: str) -> Dict[str, Any]:
    """Deterministic Arabic vs. Persian/Urdu/malformed/mixed language screener."""
    if not text or not text.strip():
        return {"status": "MALFORMED", "suspected_language": "EMPTY", "confidence": 1.0, "evidence": ["empty_text"]}
    if "\ufffd" in text:
        return {"status": "MALFORMED", "suspected_language": "REPLACEMENT_CHAR", "confidence": 1.0, "evidence": ["U+FFFD"]}

    ar_chars = sum(1 for c in text if "\u0600" <= c <= "\u06FF")
    lat_chars = sum(1 for c in text if "a" <= c.lower() <= "z")
    other_chars = sum(1 for c in text if c.isalpha() and not ("\u0600" <= c <= "\u06FF") and not ("a" <= c.lower() <= "z"))
    total_alpha = ar_chars + lat_chars + other_chars
    if total_alpha == 0:
        return {"status": "MALFORMED", "suspected_language": "NO_ALPHA", "confidence": 1.0, "evidence": ["no_alpha"]}

    lat_ratio = lat_chars / total_alpha
    other_ratio = other_chars / total_alpha
    p_chars = sum(1 for c in text if c in PERSIAN_CHARS)
    u_chars = sum(1 for c in text if c in URDU_CHARS)
    kaf_ye_p = sum(1 for c in text if c in ("ک", "ی"))

    raw_toks = re.findall(r"[\u0600-\u06FF\u200c]+", text)
    norm_toks = [re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t).replace("ی", "ي").replace("ک", "ك") for t in raw_toks]
    fa_norm = {s.replace("ی", "ي").replace("ک", "ك") for s in PERSIAN_MARKERS}
    fa_hits = [t for t in norm_toks if t in fa_norm]
    ur_hits = [t for t in raw_toks if t in URDU_MARKERS]
    ar_hits = [t for t in norm_toks if t in ARABIC_MARKERS]
    al_prefix = sum(1 for t in norm_toks if t.startswith("ال") and len(t) > 3)

    n_toks = max(1, len(raw_toks))
    fa_score = (len(fa_hits) + 0.5 * p_chars + 0.25 * kaf_ye_p) / n_toks
    ur_score = (len(ur_hits) + 0.5 * u_chars) / n_toks
    ar_score = (len(ar_hits) + 0.5 * al_prefix) / n_toks

    evidence: List[str] = []
    if p_chars:
        evidence.append(f"persian_chars={p_chars}")
    if kaf_ye_p:
        evidence.append(f"persian_kaf_ye={kaf_ye_p}")
    if fa_hits:
        evidence.append(f"fa_markers={fa_hits[:6]}")
    if ur_hits:
        evidence.append(f"ur_markers={ur_hits[:6]}")
    if lat_ratio > 0.2:
        evidence.append(f"latin_ratio={lat_ratio:.2f}")

    if other_ratio > 0.3 or lat_ratio > 0.5:
        return {"status": "NON_ARABIC", "suspected_language": "LATIN_OR_OTHER_SCRIPT", "confidence": 0.95, "evidence": evidence}
    if ur_score >= 0.20 and len(ur_hits) >= 2 and ur_score > ar_score:
        return {"status": "NON_ARABIC", "suspected_language": "URDU", "confidence": round(min(0.99, 0.6 + ur_score), 3), "evidence": evidence}
    if (len(fa_hits) >= 3 and fa_score >= 0.20 and ar_score < 0.25) or (kaf_ye_p >= 3 and len(fa_hits) >= 2 and len(ar_hits) == 0):
        return {"status": "NON_ARABIC", "suspected_language": "PERSIAN", "confidence": round(min(0.99, 0.6 + fa_score), 3), "evidence": evidence}
    if (p_chars >= 2 and len(fa_hits) >= 2) or (lat_ratio > 0.2 and ar_score >= 0.15):
        return {"status": "MIXED_OR_AMBIGUOUS", "suspected_language": "ARABIC_MIXED", "confidence": 0.70, "evidence": evidence}
    return {"status": "ARABIC", "suspected_language": "ARABIC", "confidence": 0.95, "evidence": evidence}


def summarize_30(recs: List[Dict[str, Any]], comp_info: Dict[str, Any]) -> Dict[str, Any]:
    fig = sum(
        1 for r in recs
        if r.get("review_status") != "UNRESOLVED"
        and not r.get("confirmed_literal_negative")
        and any(loc for it in r.get("interpretations", []) for loc in it.get("loci", []))
    )
    neg = sum(1 for r in recs if r.get("confirmed_literal_negative"))
    unr = sum(1 for r in recs if r.get("review_status") == "UNRESOLVED")
    loci = sum(len(it.get("loci", [])) for r in recs for it in r.get("interpretations", []))
    tech_rep = sum(1 for r in recs if r["candidate_id"] in comp_info["test_approved_cids"])
    return {
        "total": len(recs),
        "figurative": fig,
        "confirmed_negative": neg,
        "unresolved": unr,
        "primary_loci_count": loci,
        "technically_representable": tech_rep,
    }


def to_blind_wave4_input(r: Dict[str, Any], pkg_id: str) -> Dict[str, Any]:
    return {
        "work_package_id": pkg_id,
        "passage_id": r["passage_id"],
        "target_unit_id": r["target_unit_id"],
        "target_text_display": r["target_text_display"],
        "target_text_base": r["target_text_base"],
        "units": r["units"],
        "context_continuity": r["context_continuity"],
        "rights_verification_status": r["rights_verification_status"],
        "commercial_release_eligible": r["commercial_release_eligible"],
        "source": r["source"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="BAYAN-014I pipeline.")
    parser.add_argument("--v02-zip", type=Path, required=True)
    parser.add_argument("--w3-zip", type=Path, required=True)
    parser.add_argument("--sol-w3", type=Path, required=True)
    parser.add_argument("--neon-w3", type=Path, required=True)
    parser.add_argument("--hydrogen-w2", type=Path, required=True)
    parser.add_argument("--hydrogen-mapping", type=Path, required=True)
    parser.add_argument("--adj-n", type=Path, required=True)
    parser.add_argument("--adj-s", type=Path, required=True)
    parser.add_argument("--adj-n-ledger", type=Path, required=True)
    parser.add_argument("--adj-s-ledger", type=Path, required=True)
    parser.add_argument("--adj-n-corr", type=Path, required=True)
    parser.add_argument("--adj-s-corr", type=Path, required=True)
    parser.add_argument("--remaining-288", type=Path, required=True)
    parser.add_argument("--reserved-eval-100", type=Path, required=True)
    parser.add_argument("--reserved-eval-manifest", type=Path, required=True)
    parser.add_argument("--identity-mapping", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Load all inputs
    v02_prim, indep_50, _ = load_incremental_base(args.v02_zip)
    adj_n = load_jsonl(args.adj_n)
    adj_s = load_jsonl(args.adj_s)
    adj_30 = adj_n + adj_s
    w3_e = load_jsonl(args.sol_w3)
    w3_f = load_jsonl(args.neon_w3)
    w2_g = load_jsonl(args.hydrogen_w2)
    res_100 = load_jsonl(args.reserved_eval_100)
    res_100_manifest = json.loads(args.reserved_eval_manifest.read_text(encoding="utf-8"))
    rem_288 = load_jsonl(args.remaining_288)

    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json")
    lex_ids = {e.entry_id for e in lex.entries}

    # 1. Verify 30 adjudicated Wave 002 replacements against frozen v0.2
    v02_by_cid = {r["candidate_id"]: r for r in v02_prim}
    adj_cids = {r["candidate_id"] for r in adj_30}
    assert len(adj_30) == 30 and adj_cids.issubset(v02_by_cid.keys())

    adj_mismatches = []
    replacements_payload = []
    for rep in adj_30:
        cid = rep["candidate_id"]
        orig = v02_by_cid[cid]
        if [u["text_display"] for u in rep["units"]] != [u["text_display"] for u in orig["units"]]:
            adj_mismatches.append((cid, "TEXT_DISPLAY_MISMATCH"))
        if rep["target_unit_id"] != orig["target_unit_id"]:
            adj_mismatches.append((cid, "TARGET_UNIT_MISMATCH"))
        if rep["source"]["doc_work_id"] != orig["source"]["doc_work_id"]:
            adj_mismatches.append((cid, "DOC_WORK_MISMATCH"))
        replacements_payload.append({
            "candidate_id": cid,
            "revision_kind": "BAYAN_014H_ADJUDICATED_REPLACEMENT",
            "reason": "Replaced Wave 002 primary record with adjudicated 014H-N/014H-S version.",
            "repaired_record": rep,
        })
    assert not adj_mismatches, f"Adjudication input mismatches: {adj_mismatches}"

    before_comp = classify_and_compile([v02_by_cid[c] for c in sorted(adj_cids)], lex_ids)
    after_comp = classify_and_compile(adj_30, lex_ids)
    adj_report = {
        "task": "BAYAN-014I",
        "replaced_count": len(adj_30),
        "input_alignment_mismatches": 0,
        "before_adjudication": summarize_30([v02_by_cid[c] for c in sorted(adj_cids)], before_comp),
        "after_adjudication": summarize_30(adj_30, after_comp),
        "retained_unresolved_candidates": sorted(r["candidate_id"] for r in adj_30 if r.get("review_status") == "UNRESOLVED"),
    }
    (out_dir / "adjudication_integration_report.json").write_text(
        json.dumps(adj_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 2. Verify Wave 003 (200) against wave_003_inputs.zip & isolate BAYAN-014E-05-013 duplicate
    w3_by_pid = {}
    with zipfile.ZipFile(args.w3_zip, "r") as zf:
        for n in zf.namelist():
            if n.startswith("packages/") and n.endswith(".jsonl"):
                for ln in zf.read(n).decode("utf-8").splitlines():
                    if ln.strip():
                        obj = json.loads(ln)
                        w3_by_pid[obj["passage_id"]] = obj

    w3_mismatches = 0
    for r in w3_e + w3_f:
        src = r["source"]
        up = [{"unit_kind": u["unit_kind"], "text_base": project_to_base(u["text_display"])[0]} for u in r["units"]]
        pid = compute_passage_id(src["doc_work_id"], src["text_register"], up)
        if pid not in w3_by_pid:
            w3_mismatches += 1
    assert w3_mismatches == 0, f"Wave 003 input mismatches: {w3_mismatches}"

    dup_e_rec = next(r for r in w3_e if r["candidate_id"] == "BAYAN-014E-05-013")
    w3_e_dedup = [r for r in w3_e if r["candidate_id"] != "BAYAN-014E-05-013"]
    dup_comparisons = [{
        "comparison_kind": "EXACT_NORMALIZED_TARGET_DUPLICATE",
        "retained_primary_candidate_id": "BAYAN-014C-P06-12",
        "secondary_candidate_id": "BAYAN-014E-05-013",
        "secondary_record": dup_e_rec,
    }]

    # 3. Language-validity screening across primary (1018), reserved (100), remaining (288)
    adj_map = {r["candidate_id"]: r for r in adj_30}
    v03_prim_1018 = [adj_map.get(r["candidate_id"], r) for r in v02_prim] + w3_e_dedup + w3_f

    lang_audit: List[Dict[str, Any]] = []
    lang_summary_counts: Dict[str, Counter] = defaultdict(Counter)
    non_arabic_res_pids: Set[str] = set()
    non_arabic_prim_cids: Set[str] = set()
    non_arabic_rem_pids: Set[str] = set()

    for ds_label, recs in [("v03_primary_1018", v03_prim_1018), ("reserved_100", res_100), ("remaining_288", rem_288)]:
        for r in recs:
            rid = r.get("candidate_id") or r.get("passage_id")
            tuid = r.get("target_unit_id", "u0")
            rec_worst = "ARABIC"
            for u in r.get("units", []):
                txt = u.get("text_display") or u.get("text_base") or ""
                res = screen_unit_language(txt)
                if res["status"] != "ARABIC":
                    is_tgt = (u["unit_id"] == tuid)
                    lang_audit.append({
                        "dataset": ds_label,
                        "record_id": rid,
                        "unit_id": u["unit_id"],
                        "is_target_unit": is_tgt,
                        "status": res["status"],
                        "suspected_language": res["suspected_language"],
                        "confidence": res["confidence"],
                        "evidence": res["evidence"],
                        "text_excerpt": txt[:120],
                    })
                    if res["status"] == "NON_ARABIC":
                        rec_worst = "NON_ARABIC"
                        if is_tgt:
                            if ds_label == "reserved_100":
                                non_arabic_res_pids.add(rid)
                            elif ds_label == "v03_primary_1018":
                                non_arabic_prim_cids.add(rid)
                            elif ds_label == "remaining_288":
                                non_arabic_rem_pids.add(rid)
                    elif rec_worst == "ARABIC":
                        rec_worst = res["status"]
            lang_summary_counts[ds_label][rec_worst] += 1

    write_jsonl(out_dir / "language_validity_audit.jsonl", lang_audit)
    lang_summary = {
        "task": "BAYAN-014I",
        "method": "Deterministic orthographic, script-ratio, and Arabic/Persian/Urdu lexical-grammatical marker screening (homographic Arabic tokens excluded from Persian marker list).",
        "limitations": [
            "Heuristic lexical/script screening may not catch short code-switched phrases without distinctive stopwords or script markers.",
            "Single loanwords or foreign proper names are intentionally not flagged as non-Arabic.",
        ],
        "counts_by_dataset": {k: dict(v) for k, v in lang_summary_counts.items()},
        "flagged_units_count": len(lang_audit),
        "non_arabic_target_exclusions": {
            "v03_primary_1018": sorted(non_arabic_prim_cids),
            "reserved_100": sorted(non_arabic_res_pids),
            "remaining_288": sorted(non_arabic_rem_pids),
        },
    }
    (out_dir / "language_validity_summary.json").write_text(
        json.dumps(lang_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 4. Evaluation reservation leakage audit & corrected_evaluation_reservation.jsonl
    corp_units: Dict[str, List[Tuple[str, bool]]] = defaultdict(list)
    corp_works: Dict[str, List[str]] = defaultdict(list)
    for r in v03_prim_1018 + dup_comparisons[0:0]:
        cid = r["candidate_id"]
        dw = r.get("source", {}).get("doc_work_id")
        if dw:
            corp_works[dw].append(cid)
        for u in r.get("units", []):
            un = norm_ar(u.get("text_display") or u.get("text_base") or "")
            if un:
                corp_units[un].append((cid, u["unit_id"] == r.get("target_unit_id")))

    eval_leakage_audit: List[Dict[str, Any]] = []
    contaminated_works: Set[str] = set()
    for r in res_100:
        pid = r["passage_id"]
        dw = r["source"]["doc_work_id"]
        if pid in non_arabic_res_pids:
            contaminated_works.add(dw)
            eval_leakage_audit.append({
                "passage_id": pid,
                "doc_work_id": dw,
                "issue_kind": "NON_ARABIC_TARGET",
                "disposition": "EXCLUDED_WITH_WORK_GROUP",
            })
        for u in r["units"]:
            un = norm_ar(u.get("text_base") or u.get("text_display") or "")
            if un in corp_units:
                contaminated_works.add(dw)
                eval_leakage_audit.append({
                    "passage_id": pid,
                    "doc_work_id": dw,
                    "unit_id": u["unit_id"],
                    "issue_kind": "SHARED_NORMALIZED_TEXT_WITH_PRIMARY_CORPUS",
                    "matched_primary_candidates": [c for c, _ in corp_units[un]],
                    "disposition": "EXCLUDED_WITH_WORK_GROUP",
                })

    corrected_eval = [r for r in res_100 if r["source"]["doc_work_id"] not in contaminated_works]
    for r in res_100:
        if r["source"]["doc_work_id"] in contaminated_works and not any(a["passage_id"] == r["passage_id"] for a in eval_leakage_audit):
            eval_leakage_audit.append({
                "passage_id": r["passage_id"],
                "doc_work_id": r["source"]["doc_work_id"],
                "issue_kind": "CONNECTED_LEAKAGE_GROUP_MEMBER",
                "disposition": "EXCLUDED_WITH_WORK_GROUP",
            })

    write_jsonl(out_dir / "evaluation_leakage_audit.jsonl", eval_leakage_audit)
    corr_eval_path = out_dir / "corrected_evaluation_reservation.jsonl"
    write_jsonl(corr_eval_path, corrected_eval)

    corr_eval_manifest = {
        "task": "BAYAN-014I",
        "status": "PRE_ANNOTATION_RESERVED_NOT_GOLD_STANDARD",
        "original_reserved_count": len(res_100),
        "excluded_count": len(res_100) - len(corrected_eval),
        "excluded_works": sorted(contaminated_works),
        "corrected_reserved_count": len(corrected_eval),
        "corrected_works_count": len({r["source"]["doc_work_id"] for r in corrected_eval}),
        "counts_by_register": dict(Counter(r["source"]["text_register"] for r in corrected_eval)),
        "counts_by_evaluation_subset": dict(Counter(r["evaluation_subset"] for r in corrected_eval)),
        "shortfall_report": {
            "MSA_EXPOSITORY": f"{len(corrected_eval)} clean source-disjoint targets across {len({r['source']['doc_work_id'] for r in corrected_eval})} works.",
            "CLASSICAL_POETRY": "0 source-disjoint works available; new classical poetry acquisition is required for independent evaluation.",
            "CLASSICAL_PROSE": "0 source-disjoint works available; new classical prose acquisition is required for independent evaluation.",
        },
        "frozen_holdout_policy": "All corrected_evaluation_reservation groups and test_provisional holdout groups are strictly excluded from training, tuning, feature fitting, lexicon construction, and CV training.",
    }
    (out_dir / "corrected_evaluation_manifest.json").write_text(
        json.dumps(corr_eval_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 5. Build BAYAN_internal_research_v0.3.zip via run_incremental_consolidation
    inc_work = out_dir / "_v03_work"
    extra_dir = out_dir / "_v03_extra"
    extra_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(extra_dir / "independent_quality_comparisons_014g.jsonl", w2_g)
    write_jsonl(extra_dir / "duplicate_comparisons.jsonl", dup_comparisons)

    extra_snapshot_files = [
        ("adjudication_integration_report.json", out_dir / "adjudication_integration_report.json"),
        ("language_validity_audit.jsonl", out_dir / "language_validity_audit.jsonl"),
        ("language_validity_summary.json", out_dir / "language_validity_summary.json"),
        ("evaluation_leakage_audit.jsonl", out_dir / "evaluation_leakage_audit.jsonl"),
        ("corrected_evaluation_manifest.json", out_dir / "corrected_evaluation_manifest.json"),
        ("independent_quality_comparisons_014g.jsonl", extra_dir / "independent_quality_comparisons_014g.jsonl"),
        ("independent_quality_mapping_014g.jsonl", args.hydrogen_mapping),
        ("duplicate_comparisons.jsonl", extra_dir / "duplicate_comparisons.jsonl"),
        ("adjudication_ledger_014h_n.jsonl", args.adj_n_ledger),
        ("adjudication_ledger_014h_s.jsonl", args.adj_s_ledger),
        ("component_precision_corrections_014h_n.jsonl", args.adj_n_corr),
        ("component_precision_corrections_014h_s.jsonl", args.adj_s_corr),
    ]

    inc_res = run_incremental_consolidation(
        base_archive_path=args.v02_zip,
        new_candidate_batches=[],
        new_candidate_records=[("BAYAN-014E_dedup", w3_e_dedup), ("BAYAN-014F", w3_f)],
        replacements=replacements_payload,
        out_dir=inc_work,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.3",
        task_label="BAYAN-014I",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_eval_014i": corr_eval_path,
            "original_eval_014a": args.reserved_eval_100,
        },
        isolate_holdout_from_cv=True,
        extra_snapshot_files=extra_snapshot_files,
        build_reviewer_snapshot=True,
    )
    shutil.copy2(inc_work / "BAYAN_internal_research_v0.3.zip", out_dir / "BAYAN_internal_research_v0.3.zip")

    ce = inc_res["validation_report"]["compiler_eligibility"]
    e_acc = sum(1 for r in w3_e if r["candidate_id"] in inc_res["comp_info"]["test_approved_cids"] or r["candidate_id"] == "BAYAN-014E-05-013")
    f_acc = sum(1 for r in w3_f if r["candidate_id"] in inc_res["comp_info"]["test_approved_cids"])

    inc_val_report = {
        "task": "BAYAN-014I",
        "dataset_version": "BAYAN_internal_research_v0.3",
        "wave_003_input_mismatches": w3_mismatches,
        "inventory_counts": {
            "primary_candidates": inc_res["validation_report"]["inventory_counts"]["consolidated_primary_inventory"],
            "compiled_annotations": ce["compiled_annotations_count"],
            "compiled_passages": ce["compiled_passages_count"],
            "quarantined_candidates": ce["quarantined_count"],
            "historical_independent_comparisons": len(indep_50),
            "wave_002_independent_comparisons": len(w2_g),
            "duplicate_cross_annotator_comparisons": len(dup_comparisons),
            "bayan_014e_accepted_including_dup": e_acc,
            "bayan_014f_accepted": f_acc,
        },
        "frozen_holdout_cv_intersections": inc_res["grouped_cv_manifest"]["leakage_group_intersections"],
        "proposed_split_counts": inc_res["split_manifest"]["split_counts"],
        "grouped_cv_feasible": inc_res["grouped_cv_manifest"]["feasible"],
        "export_fidelity": inc_res["fidelity_report"],
        "reviewer_snapshot_validation": inc_res["validation_report"].get("reviewer_snapshot_validation"),
    }
    (out_dir / "incremental_validation_report.json").write_text(
        json.dumps(inc_val_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # 6. Stage Wave 004 from remaining 288 targets
    raw_bytes = git_show_bytes(ACQUISITION_COMMIT, "_inbox_from_task/BAYAN-010A-R2/raw_candidates.jsonl")
    raw_by_pid = {r["passage_id"]: r for r in (json.loads(ln) for ln in raw_bytes.decode("utf-8").splitlines() if ln.strip())}
    id_map = load_jsonl(args.identity_mapping)
    new_to_old = {x["new_passage_id"]: x["old_passage_id"] for x in id_map}

    def get_stratum(pid: str) -> str:
        old_pid = new_to_old.get(pid, pid)
        raw = raw_by_pid.get(old_pid)
        return raw["sampling_stratum"] if raw else "UNKNOWN"

    seen_t_norms = {norm_ar(extract_target_unit(r)[2]) for r in v03_prim_1018 + [dup_e_rec]}
    res_works_all = {r["source"]["doc_work_id"] for r in res_100}
    res_units_all = {norm_ar(u["text_base"]) for r in res_100 for u in r["units"] if u.get("text_base")}

    w4_ledger: List[Dict[str, Any]] = []
    w4_eligible: List[Dict[str, Any]] = []
    for r in rem_288:
        pid = r["passage_id"]
        if pid in non_arabic_rem_pids:
            w4_ledger.append({"passage_id": pid, "overlap_kind": "NON_ARABIC_TARGET", "disposition": "EXCLUDED_FROM_WAVE_004"})
            continue
        if norm_ar(r["target_text_base"]) in seen_t_norms:
            w4_ledger.append({"passage_id": pid, "overlap_kind": "EXACT_TARGET_IN_V03", "disposition": "EXCLUDED_FROM_WAVE_004"})
            continue
        if r["source"]["doc_work_id"] in res_works_all or any(norm_ar(u["text_base"]) in res_units_all for u in r["units"]):
            w4_ledger.append({"passage_id": pid, "overlap_kind": "RESERVED_EVAL_LEAKAGE", "disposition": "EXCLUDED_FROM_WAVE_004"})
            continue
        w4_eligible.append(r)

    # Hold one side of any internal near-dup pair
    w4_eligible.sort(key=lambda x: x["passage_id"])
    blocked_nd: Set[str] = set()
    for i in range(len(w4_eligible)):
        pa = w4_eligible[i]["passage_id"]
        if pa in blocked_nd:
            continue
        nta = norm_ar(w4_eligible[i]["target_text_base"])
        for j in range(i + 1, len(w4_eligible)):
            pb = w4_eligible[j]["passage_id"]
            if tok_jaccard(nta, norm_ar(w4_eligible[j]["target_text_base"])) >= 0.75:
                blocked_nd.add(pb)
                w4_ledger.append({"passage_id": pb, "related_passage_id": pa, "overlap_kind": "INTERNAL_NEAR_DUPLICATE", "disposition": "HELD_IN_REMAINING"})

    w4_pool = [r for r in w4_eligible if r["passage_id"] not in blocked_nd]
    priority_order = ["RARE_FAMILY_CANDIDATE", "POTENTIAL_HARD_NEGATIVE", "CONTEXT_DEPENDENT", "MULTI_LOCUS_CANDIDATE", "FIGURATIVE_ENRICHED", "NATURAL"]
    st_rank = {s: i for i, s in enumerate(priority_order)}

    def sel_w4_reg(reg: str, quota: int) -> List[Dict[str, Any]]:
        cands = [r for r in w4_pool if r["source"]["text_register"] == reg]
        cands.sort(key=lambda r: (st_rank.get(get_stratum(r["passage_id"]), 99), r["source"]["doc_work_id"], r["passage_id"]))
        assert len(cands) >= quota, f"Wave 004 {reg}: need {quota}, have {len(cands)}"
        return cands[:quota]

    # 80 CLASSICAL_PROSE, 96 CLASSICAL_POETRY, 24 MSA_EXPOSITORY = 200 (10+12+3 = 25 per pkg)
    w4_prose = sel_w4_reg("CLASSICAL_PROSE", 80)
    w4_poetry = sel_w4_reg("CLASSICAL_POETRY", 96)
    w4_msa = sel_w4_reg("MSA_EXPOSITORY", 24)

    pkg_order = [0, 4, 1, 5, 2, 6, 3, 7]
    w4_packages: List[List[Dict[str, Any]]] = [[] for _ in range(8)]
    for idx, r in enumerate(w4_prose):
        w4_packages[pkg_order[idx % 8]].append(r)
    for idx, r in enumerate(w4_poetry):
        w4_packages[pkg_order[idx % 8]].append(r)
    for idx, r in enumerate(w4_msa):
        w4_packages[pkg_order[idx % 8]].append(r)

    pkg_dir = out_dir / "wave_004_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    w4_pkg_paths: List[Path] = []
    w4_sel_manifest: List[Dict[str, Any]] = []
    for i, pkg in enumerate(w4_packages, start=1):
        assert len(pkg) == 25
        pkg_id = f"wave_004_pkg_{i:02d}"
        grp = "Batch_A_01_04" if i <= 4 else "Batch_B_05_08"
        p_path = pkg_dir / f"{pkg_id}.jsonl"
        write_jsonl(p_path, [to_blind_wave4_input(r, pkg_id) for r in pkg])
        w4_pkg_paths.append(p_path)
        for r in pkg:
            w4_sel_manifest.append({
                "work_package_id": pkg_id,
                "assignment_group": grp,
                "passage_id": r["passage_id"],
                "target_unit_id": r["target_unit_id"],
                "doc_work_id": r["source"]["doc_work_id"],
                "split_cluster_id": r["source"]["split_cluster_id"],
                "text_register": r["source"]["text_register"],
                "sampling_stratum_internal": get_stratum(r["passage_id"]),
                "unit_count": len(r["units"]),
                "context_continuity": r["context_continuity"],
            })

    w4_sel_pids = {m["passage_id"] for m in w4_sel_manifest}
    w4_remaining = [to_blind_wave4_input(r, "continuation_queue_wave_005") for r in w4_eligible if r["passage_id"] not in w4_sel_pids]
    write_jsonl(out_dir / "production_selection_manifest.jsonl", w4_sel_manifest)
    write_jsonl(out_dir / "remaining_targets.jsonl", w4_remaining)
    write_jsonl(out_dir / "overlap_disposition_ledger.jsonl", w4_ledger)

    # Build wave_004_inputs.zip
    (out_dir / "_contract_note.md").write_text(CONTRACT_CORRECTION_NOTE_MD, encoding="utf-8")
    w4_zip_path = out_dir / "wave_004_inputs.zip"
    chk_lines: List[str] = []
    with zipfile.ZipFile(w4_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_path in w4_pkg_paths:
            arc = f"packages/{p_path.name}"
            data = p_path.read_bytes()
            zf.writestr(arc, data)
            chk_lines.append(f"{sha256_bytes(data)}  {arc}")
        for rel in PINNED_BUNDLE_FILES:
            data = git_show_bytes(CONSOLIDATION_COMMIT, rel)
            zf.writestr(rel, data)
            chk_lines.append(f"{sha256_bytes(data)}  {rel}")
        note_bytes = (out_dir / "_contract_note.md").read_bytes()
        zf.writestr("annotation_contract_correction_note.md", note_bytes)
        chk_lines.append(f"{sha256_bytes(note_bytes)}  annotation_contract_correction_note.md")
        zf.writestr("SHA256SUMS.txt", "\n".join(chk_lines) + "\n")

    # Clean temp dirs
    shutil.rmtree(inc_work)
    shutil.rmtree(extra_dir)
    (out_dir / "_contract_note.md").unlink()

    hashes = {p.name: sha256_file(p) for p in w4_pkg_paths}
    hashes["wave_004_inputs.zip"] = sha256_file(w4_zip_path)
    hashes["BAYAN_internal_research_v0.3.zip"] = sha256_file(out_dir / "BAYAN_internal_research_v0.3.zip")

    wave_summary = {
        "task": "BAYAN-014I",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "v03_consolidation": inc_val_report["inventory_counts"],
        "adjudication_integration": adj_report,
        "language_validity": lang_summary["counts_by_dataset"],
        "evaluation_reservation_corrected": corr_eval_manifest["corrected_reserved_count"],
        "wave_004_staging": {
            "input_remaining": len(rem_288),
            "eligible": len(w4_eligible),
            "selected": len(w4_sel_manifest),
            "counts_by_register": dict(Counter(m["text_register"] for m in w4_sel_manifest)),
            "counts_by_stratum_internal": dict(Counter(m["sampling_stratum_internal"] for m in w4_sel_manifest)),
            "remaining_for_wave_005": len(w4_remaining),
            "remaining_by_register": dict(Counter(r["source"]["text_register"] for r in w4_remaining)),
        },
        "sha256_hashes": hashes,
    }
    (out_dir / "wave_summary.json").write_text(json.dumps(wave_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    checkpoint = {
        "task": "BAYAN-014I",
        "dataset_version": "BAYAN_internal_research_v0.3",
        "primary_candidates": inc_val_report["inventory_counts"]["primary_candidates"],
        "compiled_annotations": inc_val_report["inventory_counts"]["compiled_annotations"],
        "compiled_passages": inc_val_report["inventory_counts"]["compiled_passages"],
        "quarantined_candidates": inc_val_report["inventory_counts"]["quarantined_candidates"],
        "corrected_evaluation_reserved": corr_eval_manifest["corrected_reserved_count"],
        "wave_004_targets": len(w4_sel_manifest),
        "remaining_targets": len(w4_remaining),
        "v03_zip_sha256": hashes["BAYAN_internal_research_v0.3.zip"],
        "wave_004_zip_sha256": hashes["wave_004_inputs.zip"],
    }
    (out_dir / "continuation_checkpoint.json").write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    readme = f"""# BAYAN-014I — Incremental v0.3 Consolidation, Evaluation Integrity & Wave 004 Staging

- **BAYAN v0.3 (`BAYAN_internal_research_v0.3.zip`)**:
  - `1,018` primary candidates (`819` v0.2 with `30` adjudicated `014H-N/S` replacements + `199` Wave 003; `BAYAN-014E-05-013` moved to `duplicate_comparisons.jsonl`).
  - `952` compiled annotations, `906` compiled passages, `66` quarantined (`BAYAN-014E`: `91/100` incl. duplicate, `BAYAN-014F`: `100/100`).
  - `50` historical independent comparisons, `30` Wave 002 `014G` independent comparisons, `1` duplicate comparison.
  - Frozen `test_provisional` holdout isolated from all 5 CV folds (`0` leakage-group intersections).
- **Language & Evaluation Audits**:
  - `1` Persian target (`psg_v1_019889ce990671e04176eb5cedd470a96b62ac9231cadd39593cf1ea4c147ae6`) and `4` leaked DOAJ works (`12` total targets) excluded from `corrected_evaluation_reservation.jsonl` (`88` clean `MSA_EXPOSITORY` targets across `38` works).
- **Wave 004 (`wave_004_inputs.zip`)**:
  - `200` targets in `8 x 25` blind packages (`80` `CLASSICAL_PROSE`, `96` `CLASSICAL_POETRY`, `24` `MSA_EXPOSITORY`); `88` targets remain in `remaining_targets.jsonl`.
"""
    (out_dir / "README.md").write_text(readme, encoding="utf-8")

    print(json.dumps(wave_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
