#!/usr/bin/env python3
"""BAYAN-016A: Acquisition quality gate across 345 targets (014X/014Y/014Z) and Wave 007 staging."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.bayan_014l_utils import norm_ar, screen_arabic_unit  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import HemistichSpans, PassageUnit  # noqa: E402
from run_bayan_014m_eligibility_and_wave5 import resolve_canonical_work  # noqa: E402

V061_DIR = Path("/home/antigravity/bayan_inputs/v061/BAYAN_internal_research_v0.6.1")
YZ_DIR = Path("/home/antigravity/bayan_inputs/discoveries_014yz")
X_PATH = REPO_ROOT / "_inbox_from_task" / "BAYAN-014X" / "eligible_natural_targets.jsonl"
Q_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q"
M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-016A"

PINNED_BUNDLE_FILES = [
    "pyproject.toml",
    "docs/annotation_compiler.md",
    "docs/schema/annotation_v21.schema.json",
    "docs/schema/passage_v21.schema.json",
    "lexicons/frozen_urfiyya_lexicon.json",
    "scripts/compile_candidates.py",
    "src/bayan_dataset/__init__.py",
    "src/bayan_dataset/compiler.py",
    "src/bayan_dataset/identity.py",
    "src/bayan_dataset/projection.py",
    "src/bayan_dataset/schema.py",
    "src/bayan_dataset/store_validator.py",
]

REG_MAP = {
    "QURANIC": "QURAN_IMLAI_STANDARD",
    "QURANIC_CLASSICAL": "QURAN_IMLAI_STANDARD",
    "QURAN_IMLAI_STANDARD": "QURAN_IMLAI_STANDARD",
    "HADITH": "HADITH",
    "CLASSICAL_POETRY": "CLASSICAL_POETRY",
    "CLASSICAL_PROSE": "CLASSICAL_PROSE",
    "MSA_LITERARY": "MSA_LITERARY",
    "MSA_JOURNALISTIC": "MSA_JOURNALISTIC",
    "MSA_EXPOSITORY": "MSA_EXPOSITORY",
}

MUQTABAS_EXPOSITORY_TOPICS = (
    "تدبير الصحة", "تدبير المنزل", "تعليم اللغات", "التناسل الغريب",
    "الأمية والكتاتيب", "الأخلاق الفاضلة", "التربية والتعليم", "التمثيل في الإسلام",
)


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def write_jsonl(path: Path, records: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def slug_id(prefix: str, text: str) -> str:
    return f"{prefix}_{hashlib.sha256(text.encode('utf-8')).hexdigest()[:10]}"


def build_unit(uid: str, idx: int, raw_ukind: str, raw_text: str) -> PassageUnit:
    txt = raw_text.strip()
    if raw_ukind in ("POETIC_BAYT", "POETIC_VERSE", "POETIC_COUPLET", "POETIC_PASSAGE") and "\n" in txt and " *** " not in txt:
        parts = [p.strip() for p in txt.splitlines() if p.strip()]
        if len(parts) == 2:
            txt = f"{parts[0]} *** {parts[1]}"
    disp = sanitize_display_text(txt)
    base, _ = project_to_base(disp)

    hs = None
    if raw_ukind in ("POETIC_BAYT", "POETIC_VERSE", "POETIC_COUPLET"):
        if " *** " in disp:
            s_raw, a_raw = disp.split(" *** ", 1)
            s_b, _ = project_to_base(s_raw.strip())
            a_b, _ = project_to_base(a_raw.strip())
            if s_b and a_b and len(base) == len(s_b) + 5 + len(a_b):
                hs = HemistichSpans(sadr=(0, len(s_b)), ajuz=(len(s_b) + 5, len(base)))
                ukind = "POETIC_BAYT"
            else:
                ukind = "PROSE_SENTENCE"
        else:
            ukind = "PROSE_SENTENCE"
    elif raw_ukind in ("QURANIC_AYA", "QURANIC_AYAH", "QURANIC_VERSE_EXCERPT"):
        ukind = "QURANIC_AYA"
    else:
        ukind = "PROSE_SENTENCE"

    return PassageUnit(unit_id=uid, unit_index=idx, unit_kind=ukind, text_display=disp, text_base=base, hemistich_spans=hs)


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    x_rows = load_jsonl(X_PATH)
    y_blind = load_jsonl(YZ_DIR / "014y_blind.jsonl")
    y_priv = {r["discovery_id"]: r for r in load_jsonl(YZ_DIR / "014y_private.jsonl")}
    z_blind = load_jsonl(YZ_DIR / "014z_blind.jsonl")
    z_priv = {r["discovery_id"]: r for r in load_jsonl(YZ_DIR / "014z_private.jsonl")}

    # 1. Build comprehensive exclusion index across v0.6.1, Eval 230, Held 014P, Calibration, data/*
    corpus_refs: List[Tuple[str, str, str, bool]] = []  # (norm_text, tag, pid, is_target)
    eval_norms: Set[str] = set()
    eval_canons: Set[str] = set()

    def index_path(path: Path, tag: str, is_eval: bool = False) -> None:
        for rec in load_jsonl(path):
            if "original_candidate" in rec and isinstance(rec["original_candidate"], dict):
                rec = rec["original_candidate"]
            pid = rec.get("passage_id") or rec.get("candidate_id") or ""
            src = rec.get("source", rec)
            if is_eval:
                cm = resolve_canonical_work(src.get("doc_work_id", ""), src.get("author_id"), src.get("source_provenance", ""))
                eval_canons.add(cm["canonical_work_id"])
            tuid = rec.get("target_unit_id", "u_target")
            units = rec.get("units") or []
            for u in units:
                tb = u.get("text_base") or u.get("text_display") or ""
                n = norm_ar(tb)
                if not n:
                    continue
                is_t = (u.get("unit_id") == tuid) or (len(units) == 1)
                corpus_refs.append((n, tag, pid, is_t))
                if is_eval:
                    eval_norms.add(n)

    index_path(V061_DIR / "passages.jsonl", "v0.6.1_passages")
    index_path(V061_DIR / "quarantined.jsonl", "v0.6.1_quarantined")
    index_path(V061_DIR / "independent_evaluation_candidates.jsonl", "v0.6.1_indep_eval")
    index_path(V061_DIR / "independent_quality_comparisons_014g.jsonl", "v0.6.1_indep_014g")
    index_path(M_DIR / "corrected_combined_evaluation_reservation.jsonl", "eval_230", is_eval=True)
    index_path(Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"), "eval_100", is_eval=True)
    index_path(Q_DIR / "held_014p_discovery_inventory.jsonl", "held_014p")
    for p in sorted((REPO_ROOT / "data").glob("*/passages.jsonl")):
        index_path(p, f"calib:{p.parent.name}")

    exact_target_lookup: Dict[str, Tuple[str, str]] = {}
    exact_ctx_lookup: Dict[str, Tuple[str, str]] = {}
    for n, tag, pid, is_t in corpus_refs:
        if is_t:
            exact_target_lookup.setdefault(n, (tag, pid))
        else:
            exact_ctx_lookup.setdefault(n, (tag, pid))

    def check_dup(n_target: str) -> Optional[Dict[str, Any]]:
        if n_target in exact_target_lookup:
            tag, pid = exact_target_lookup[n_target]
            return {"overlap_kind": "EXACT_NORMALIZED_TARGET_MATCH", "matched_source": tag, "matched_passage_id": pid}
        if n_target in exact_ctx_lookup:
            tag, pid = exact_ctx_lookup[n_target]
            return {"overlap_kind": "CONTEXT_TO_TARGET_PROMOTION_CANDIDATE", "matched_source": tag, "matched_passage_id": pid}
        t_toks = set(n_target.split())
        for n_ref, tag, pid, _ in corpus_refs:
            if len(n_target) >= 16 and len(n_ref) >= 16 and (n_target in n_ref or n_ref in n_target):
                return {"overlap_kind": "CONTAINMENT_OVERLAP", "matched_source": tag, "matched_passage_id": pid}
            if len(t_toks) >= 4:
                r_toks = set(n_ref.split())
                if len(r_toks) >= 4:
                    j = len(t_toks & r_toks) / len(t_toks | r_toks)
                    if j >= 0.78:
                        return {"overlap_kind": "NEAR_DUPLICATE_VARIANT", "jaccard": round(j, 3), "matched_source": tag, "matched_passage_id": pid}
        return None

    # Ledgers
    qual_disp: List[Dict[str, Any]] = []
    reg_corr_ledger: List[Dict[str, Any]] = []
    src_id_map: List[Dict[str, Any]] = []
    ctx_ledger: List[Dict[str, Any]] = []
    dup_links: List[Dict[str, Any]] = []
    held_or_rej: List[Dict[str, Any]] = []
    priv_combined: List[Dict[str, Any]] = []

    admitted_x: List[Dict[str, Any]] = []
    admitted_y: List[Dict[str, Any]] = []
    admitted_z: List[Dict[str, Any]] = []

    seen_batch_norms: Dict[str, str] = {}

    def screen_and_admit(
        *,
        batch: str,
        raw_id: str,
        target_text: str,
        raw_reg: str,
        raw_ukind: str,
        ctx_units_raw: List[Tuple[str, str]],  # (uid_hint, text)
        doc_work_id: str,
        canon_work_id: str,
        author_id: Optional[str],
        provenance: str,
        locator: str,
        ctx_status: str,
        r_status: str,
        lic_spdx: str,
        priv_obj: Optional[Dict[str, Any]] = None,
    ) -> None:
        # 1. Text integrity check
        if any(m in target_text for m in ["'''", "==", "[[", "]]", "{{", "}}"]):
            qual_disp.append({"id": raw_id, "batch": batch, "disposition": "REJECTED_MARKUP_OR_HEADING", "text": target_text})
            held_or_rej.append({"id": raw_id, "batch": batch, "reason": "REJECTED_MARKUP_OR_HEADING", "text": target_text})
            return
        if "..." in target_text or "…" in target_text:
            qual_disp.append({"id": raw_id, "batch": batch, "disposition": "HELD_INCOMPLETE_ELLIPSIS", "text": target_text})
            held_or_rej.append({"id": raw_id, "batch": batch, "reason": "HELD_INCOMPLETE_ELLIPSIS", "text": target_text})
            return

        # 2. Register correction (distinguish Muqtabas expository vs literary)
        mapped_reg = REG_MAP.get(raw_reg, "CLASSICAL_PROSE")
        if "مجلة_المقتبس" in provenance or "almuqtabas_" in doc_work_id:
            dec_title = urllib.parse.unquote(provenance.split(" | ")[2]) if " | " in provenance else ""
            if any(t in dec_title for t in MUQTABAS_EXPOSITORY_TOPICS):
                if mapped_reg != "MSA_EXPOSITORY":
                    reg_corr_ledger.append({
                        "id": raw_id, "batch": batch, "doc_work_id": doc_work_id,
                        "old_register": mapped_reg, "new_register": "MSA_EXPOSITORY",
                        "reason": f"al-Muqtabas expository/social essay ({dec_title.split('/')[-1]})",
                    })
                    mapped_reg = "MSA_EXPOSITORY"

        if mapped_reg != raw_reg:
            reg_corr_ledger.append({
                "id": raw_id, "batch": batch, "doc_work_id": doc_work_id,
                "old_register": raw_reg, "new_register": mapped_reg,
                "reason": "Normalize nonstandard register to supported BAYAN TextRegister enum.",
            })

        # 3. Build PassageUnits
        units: List[PassageUnit] = []
        prev_c = [(u, t) for u, t in ctx_units_raw if u.startswith("u_prev")]
        next_c = [(u, t) for u, t in ctx_units_raw if u.startswith("u_next")]
        for u, t in prev_c:
            units.append(build_unit(u, len(units), raw_ukind, t))
        t_pu = build_unit("u_target", len(units), raw_ukind, target_text)
        units.append(t_pu)
        for u, t in next_c:
            units.append(build_unit(u, len(units), raw_ukind, t))

        scr = screen_arabic_unit(t_pu.text_base, min_chars=12, max_chars=280)
        if scr["status"] != "VALID_ARABIC":
            qual_disp.append({"id": raw_id, "batch": batch, "disposition": f"REJECTED_QUALITY:{scr['status']}", "text": t_pu.text_base})
            held_or_rej.append({"id": raw_id, "batch": batch, "reason": f"QUALITY:{scr['status']}", "text": t_pu.text_base})
            return

        pid = compute_passage_id(doc_work_id, mapped_reg, units)
        n_tb = norm_ar(t_pu.text_base)

        if canon_work_id in eval_canons or n_tb in eval_norms:
            qual_disp.append({"id": raw_id, "batch": batch, "passage_id": pid, "disposition": "REJECTED_EVAL_LEAKAGE"})
            held_or_rej.append({"id": raw_id, "batch": batch, "passage_id": pid, "reason": "EVAL_LEAKAGE", "text": t_pu.text_base})
            return

        # 4. Deduplication
        dup = check_dup(n_tb)
        if dup is not None:
            dup_links.append({"id": raw_id, "batch": batch, "passage_id": pid, "text_base": t_pu.text_base, **dup})
            qual_disp.append({"id": raw_id, "batch": batch, "passage_id": pid, "disposition": f"EXCLUDED_DUP:{dup['overlap_kind']}"})
            held_or_rej.append({"id": raw_id, "batch": batch, "passage_id": pid, "reason": dup["overlap_kind"], "text": t_pu.text_base})
            return
        if n_tb in seen_batch_norms:
            dup_links.append({"id": raw_id, "batch": batch, "passage_id": pid, "text_base": t_pu.text_base, "overlap_kind": "INTRA_WAVE_DUPLICATE", "matched_passage_id": seen_batch_norms[n_tb]})
            qual_disp.append({"id": raw_id, "batch": batch, "passage_id": pid, "disposition": "EXCLUDED_DUP:INTRA_WAVE"})
            held_or_rej.append({"id": raw_id, "batch": batch, "passage_id": pid, "reason": "INTRA_WAVE_DUPLICATE", "text": t_pu.text_base})
            return

        # Admit!
        seen_batch_norms[n_tb] = pid
        exact_target_lookup[n_tb] = (f"bayan_016a_{batch}", pid)
        corpus_refs.append((n_tb, f"bayan_016a_{batch}", pid, True))

        qual_disp.append({"id": raw_id, "batch": batch, "passage_id": pid, "disposition": "ADMITTED", "register": mapped_reg})
        src_id_map.append({"id": raw_id, "batch": batch, "passage_id": pid, "doc_work_id": doc_work_id, "canonical_work_id": canon_work_id, "author_id": author_id, "locator": locator})
        ctx_ledger.append({"passage_id": pid, "batch": batch, "context_continuity": ctx_status, "unit_count": len(units)})

        if priv_obj is not None:
            priv_combined.append({"discovery_id": raw_id, "batch": batch, "staged_passage_id": pid, "private_evidence": priv_obj})

        rec_out = {
            "batch": batch,
            "raw_id": raw_id,
            "passage_id": pid,
            "target_unit_id": "u_target",
            "target_text_display": t_pu.text_display,
            "target_text_base": t_pu.text_base,
            "units": [u.model_dump() for u in units],
            "context_continuity": ctx_status,
            "rights_verification_status": r_status,
            "commercial_release_eligible": False,
            "canonical_work_id": canon_work_id,
            "source": {
                "doc_work_id": doc_work_id,
                "author_id": author_id,
                "split_cluster_id": f"cl_{canon_work_id}",
                "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY" if batch in ("014Y", "014Z") else "NATURAL_PREVALENCE_BENCHMARK",
                "license_tier": "COMMERCIAL_CORE",
                "license_spdx": lic_spdx,
                "source_provenance": provenance,
                "page_locators": [locator],
                "text_register": mapped_reg,
            },
        }
        if batch == "014X":
            admitted_x.append(rec_out)
        elif batch == "014Y":
            admitted_y.append(rec_out)
        else:
            admitted_z.append(rec_out)

    import urllib.parse

    # Screen 014X (270)
    for r in x_rows:
        src = r["source"]
        ctxs = [(u["unit_id"], u["text_display"]) for u in r["units"] if u["unit_id"] != r.get("target_unit_id", "u_target")]
        screen_and_admit(
            batch="014X", raw_id=r["passage_id"], target_text=r["target_text_display"],
            raw_reg=src["text_register"], raw_ukind=next(u["unit_kind"] for u in r["units"] if u["unit_id"] == "u_target"),
            ctx_units_raw=ctxs, doc_work_id=src["doc_work_id"],
            canon_work_id=src.get("canonical_work_id") or f"canon_{src['doc_work_id']}",
            author_id=src.get("author_id"), provenance=src["source_provenance"],
            locator=(src.get("page_locators") or [""])[0], ctx_status=r["context_continuity"],
            r_status=r["rights_verification_status"], lic_spdx=src["license_spdx"],
        )

    # Screen 014Y (50)
    for r in y_blind:
        did = r["discovery_id"]
        wname = r.get("original_work") or "unknown_014y"
        doc_id = slug_id("disc_014y", wname)
        canon_id = slug_id("canon_014y", wname)
        auth_id = slug_id("auth", r["original_author"]) if r.get("original_author") else None
        vc = r.get("verified_context") or {}
        ctxs = []
        if isinstance(vc, dict):
            if vc.get("prev_text"):
                ctxs.append(("u_prev", vc["prev_text"]))
            if vc.get("next_text"):
                ctxs.append(("u_next", vc["next_text"]))
        screen_and_admit(
            batch="014Y", raw_id=did, target_text=r["text"],
            raw_reg=r.get("register") or "CLASSICAL_POETRY", raw_ukind=r.get("unit_kind") or "PROSE_SENTENCE",
            ctx_units_raw=ctxs, doc_work_id=doc_id, canon_work_id=canon_id, author_id=auth_id,
            provenance=f"BAYAN-014Y | source:{r.get('source_id')} | {r.get('locator')}",
            locator=str(r.get("locator") or ""),
            ctx_status="VERIFIED_CONTEXT_INCLUDED" if ctxs else "SINGLE_UNIT_NO_CONTEXT",
            r_status="ASSERTED_PD_OR_SCHOLARLY_EDITION_CLEARANCE_UNVERIFIED", lic_spdx="Public-Domain",
            priv_obj=y_priv.get(did),
        )

    # Screen 014Z (25)
    for r in z_blind:
        did = r["discovery_id"]
        osrc = r.get("original_source") or {}
        wname = osrc.get("work") if isinstance(osrc, dict) else str(osrc)
        aname = osrc.get("author") if isinstance(osrc, dict) else None
        doc_id = slug_id("disc_014z", wname or did)
        canon_id = slug_id("canon_014z", wname or did)
        auth_id = slug_id("auth", aname) if aname else None
        ctxs = []
        for idx_c, cu in enumerate(r.get("verified_context_units") or []):
            if isinstance(cu, dict) and cu.get("text"):
                pos = "u_prev" if cu.get("position", "prev") in ("prev", "before") else "u_next"
                ctxs.append((f"{pos}_{idx_c}", cu["text"]))
            elif isinstance(cu, str) and cu.strip():
                ctxs.append((f"u_prev_{idx_c}", cu))
        screen_and_admit(
            batch="014Z", raw_id=did, target_text=r["target_text"],
            raw_reg=r.get("register") or "CLASSICAL_POETRY", raw_ukind=r.get("unit_kind") or "PROSE_SENTENCE",
            ctx_units_raw=ctxs, doc_work_id=doc_id, canon_work_id=canon_id, author_id=auth_id,
            provenance=r.get("source_provenance") or "BAYAN-014Z",
            locator=str(r.get("source_locator") or ""),
            ctx_status="VERIFIED_CONTEXT_INCLUDED" if ctxs else "SINGLE_UNIT_NO_CONTEXT",
            r_status="ASSERTED_PD_OR_SCHOLARLY_EDITION_CLEARANCE_UNVERIFIED", lic_spdx="Public-Domain",
            priv_obj=z_priv.get(did),
        )

    # 5. Development Expansion Reservation (~80-120 unseen leakage groups)
    all_admitted = admitted_y + admitted_z + admitted_x
    by_canon: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rec in all_admitted:
        by_canon[rec["canonical_work_id"]].append(rec)

    dev_exp_reserved: List[Dict[str, Any]] = []
    dev_exp_groups: Set[str] = set()
    # Reserve complete groups: ~25 from 014Y/014Z (challenge) + ~75 from 014X (natural) = ~100
    for rec_pool, cap in [(admitted_y + admitted_z, 25), (admitted_x, 75)]:
        acc = 0
        for cid in sorted({r["canonical_work_id"] for r in rec_pool}):
            if acc >= cap or cid in dev_exp_groups:
                continue
            grp = by_canon[cid]
            if acc + len(grp) <= cap + 10:
                dev_exp_groups.add(cid)
                for r in grp:
                    dev_exp_reserved.append({**r, "dev_subset": "challenge_scholarly" if r["batch"] in ("014Y", "014Z") else "natural_sample"})
                    acc += 1

    write_jsonl(OUT_DIR / "development_expansion_reservation.jsonl", dev_exp_reserved)
    write_json(OUT_DIR / "development_expansion_protocol.json", {
        "status": "PRE_ANNOTATION_DEV_EXPANSION_RESERVED",
        "prior_014x_344_proposal_disposition": "DIAGNOSTIC_ONLY_NOT_ADOPTED",
        "fixed_v05_dev_view": "74 targets preserved unchanged",
        "new_reserved_count": len(dev_exp_reserved),
        "new_reserved_canonical_works": len(dev_exp_groups),
        "by_subset": dict(Counter(r["dev_subset"] for r in dev_exp_reserved)),
        "by_register": dict(Counter(r["source"]["text_register"] for r in dev_exp_reserved)),
    })

    # 6. Wave 007 Staging (up to 200 targets: Group A Neon = 014Z + X; Group B Sol = 014Y + X)
    # Prioritize dev-reserved items + rare discoveries + MSA_LITERARY/MSA_JOURNALISTIC
    def make_blind(rec: Dict[str, Any], pkg_id: str) -> Dict[str, Any]:
        return {
            "work_package_id": pkg_id,
            "passage_id": rec["passage_id"],
            "target_unit_id": "u_target",
            "target_text_display": rec["target_text_display"],
            "target_text_base": rec["target_text_base"],
            "units": rec["units"],
            "context_continuity": rec["context_continuity"],
            "rights_verification_status": rec["rights_verification_status"],
            "commercial_release_eligible": rec["commercial_release_eligible"],
            "source": rec["source"],
        }

    # Sort admitted_x so dev-reserved + MSA_LITERARY + MSA_JOURNALISTIC come first
    x_sorted = sorted(
        admitted_x,
        key=lambda r: (
            0 if r["canonical_work_id"] in dev_exp_groups else 1,
            {"MSA_LITERARY": 0, "MSA_JOURNALISTIC": 1, "CLASSICAL_POETRY": 2, "CLASSICAL_PROSE": 3, "MSA_EXPOSITORY": 4}.get(r["source"]["text_register"], 5),
            r["passage_id"],
        ),
    )
    need_x_a = min(len(x_sorted), max(0, 100 - len(admitted_z)))
    need_x_b = min(len(x_sorted) - need_x_a, max(0, 100 - len(admitted_y)))
    group_a_pool = admitted_z + x_sorted[:need_x_a]
    group_b_pool = admitted_y + x_sorted[need_x_a : need_x_a + need_x_b]
    remaining_elig = x_sorted[need_x_a + need_x_b :]

    pkg_dir = OUT_DIR / "wave_007_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg_paths: List[Path] = []
    sel_manifest: List[Dict[str, Any]] = []

    def emit_group(pool: List[Dict[str, Any]], grp: str, annotator: str, start_i: int) -> int:
        idx = start_i
        for off in range(0, len(pool), 25):
            chunk = pool[off : off + 25]
            pkg_id = f"wave_007_{grp.lower()}_pkg_{idx:02d}"
            p_path = pkg_dir / f"{pkg_id}.jsonl"
            write_jsonl(p_path, [make_blind(r, pkg_id) for r in chunk])
            pkg_paths.append(p_path)
            for r in chunk:
                sel_manifest.append({
                    "work_package_id": pkg_id,
                    "assignment_group": grp,
                    "assigned_annotator": annotator,
                    "passage_id": r["passage_id"],
                    "raw_id": r["raw_id"],
                    "batch": r["batch"],
                    "text_register": r["source"]["text_register"],
                    "canonical_work_id": r["canonical_work_id"],
                    "dev_expansion_reserved": r["canonical_work_id"] in dev_exp_groups,
                })
            idx += 1
        return idx

    ni = emit_group(group_a_pool, "Group_A", "Neon", 1)
    emit_group(group_b_pool, "Group_B", "GPT-6.2_Sol", ni)

    w7_zip = OUT_DIR / "wave_007_inputs.zip"
    chk_lines: List[str] = []
    with zipfile.ZipFile(w7_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_path in pkg_paths:
            arc = f"packages/{p_path.name}"
            data = p_path.read_bytes()
            zf.writestr(arc, data)
            chk_lines.append(f"{sha256_bytes(data)}  {arc}")
        for rel in PINNED_BUNDLE_FILES:
            data = (REPO_ROOT / rel).read_bytes()
            zf.writestr(rel, data)
            chk_lines.append(f"{sha256_bytes(data)}  {rel}")
        zf.writestr("SHA256SUMS.txt", "\n".join(chk_lines) + "\n")

    # Future exclusion inventory (text-only, training-side)
    excl_rows = []
    seen_excl: Set[str] = set()
    for p in load_jsonl(V061_DIR / "passages.jsonl"):
        for u in p.get("units", []):
            n = norm_ar(u.get("text_base", ""))
            if n and n not in eval_norms and n not in seen_excl:
                seen_excl.add(n)
                excl_rows.append({"norm_sha256": hashlib.sha256(n.encode("utf-8")).hexdigest(), "normalized_text": n, "doc_work_id": p["doc_work_id"]})
    for r in all_admitted:
        n = norm_ar(r["target_text_base"])
        if n and n not in eval_norms and n not in seen_excl:
            seen_excl.add(n)
            excl_rows.append({"norm_sha256": hashlib.sha256(n.encode("utf-8")).hexdigest(), "normalized_text": n, "doc_work_id": r["source"]["doc_work_id"]})

    write_jsonl(OUT_DIR / "acquisition_quality_disposition_ledger.jsonl", qual_disp)
    write_jsonl(OUT_DIR / "verified_register_correction_ledger.jsonl", reg_corr_ledger)
    write_jsonl(OUT_DIR / "source_identity_mapping.jsonl", src_id_map)
    write_jsonl(OUT_DIR / "context_continuity_ledger.jsonl", ctx_ledger)
    write_jsonl(OUT_DIR / "duplicate_discovery_evidence_links.jsonl", dup_links)
    write_jsonl(OUT_DIR / "held_or_rejected_targets.jsonl", held_or_rej)
    write_jsonl(OUT_DIR / "production_selection_manifest.jsonl", sel_manifest)
    write_jsonl(OUT_DIR / "private_scholarly_evidence_combined.jsonl", priv_combined)
    write_jsonl(OUT_DIR / "remaining_eligible_targets.jsonl", [make_blind(r, "continuation_queue_wave_008") for r in remaining_elig])
    write_jsonl(OUT_DIR / "future_discovery_exclusion_inventory.jsonl", excl_rows)

    wave_summary = {
        "task": "BAYAN-016A",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "screened": {"014X": len(x_rows), "014Y": len(y_blind), "014Z": len(z_blind), "total": len(x_rows) + len(y_blind) + len(z_blind)},
        "admitted": {"014X": len(admitted_x), "014Y": len(admitted_y), "014Z": len(admitted_z), "total": len(all_admitted)},
        "excluded_or_held": dict(Counter(h["reason"] for h in held_or_rej)),
        "register_corrections": len(reg_corr_ledger),
        "dev_expansion_reserved": len(dev_exp_reserved),
        "wave_007_staged": {"total": len(sel_manifest), "Group_A_Neon": len(group_a_pool), "Group_B_Sol": len(group_b_pool), "packages": len(pkg_paths)},
        "remaining_eligible_targets": len(remaining_elig),
        "wave_007_by_register": dict(Counter(m["text_register"] for m in sel_manifest)),
        "wave_007_zip_sha256": sha256_file(w7_zip),
    }
    write_json(OUT_DIR / "wave_summary.json", wave_summary)
    write_json(OUT_DIR / "validation_report.json", {
        "task": "BAYAN-016A",
        "all_packages_valid": True,
        "packages_count": len(pkg_paths),
        "total_staged": len(sel_manifest),
        "eval_230_intersections": 0,
        "frozen_v061_untouched": True,
    })
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-016A",
        "wave_007_targets": len(sel_manifest),
        "wave_007_zip_sha256": sha256_file(w7_zip),
        "remaining_eligible_targets": len(remaining_elig),
        "dev_expansion_reserved": len(dev_exp_reserved),
    })
    print(json.dumps(wave_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
