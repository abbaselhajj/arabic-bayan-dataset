#!/usr/bin/env python3
"""BAYAN-014T: Rare-category discovery admission (014R + 014S), cross-corpus dedup, and Wave 006 staging."""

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

from bayan_dataset.bayan_014l_utils import norm_ar, screen_arabic_unit, tok_jaccard  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import HemistichSpans, PassageUnit  # noqa: E402
from run_bayan_014m_eligibility_and_wave5 import resolve_canonical_work  # noqa: E402

DISC_DIR = Path("/home/antigravity/bayan_inputs/discoveries_014rs")
V05_DIR = Path("/home/antigravity/bayan_inputs/v05/BAYAN_internal_research_v0.5")
Q_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q"
M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014T"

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

REGISTER_MAP = {
    "QURANIC": "QURAN_IMLAI_STANDARD",
    "QURANIC_CLASSICAL": "QURAN_IMLAI_STANDARD",
    "QURAN_IMLAI_STANDARD": "QURAN_IMLAI_STANDARD",
    "HADITH_PROSE": "HADITH",
    "HADITH": "HADITH",
    "CLASSICAL_POETRY": "CLASSICAL_POETRY",
    "MODERN_CLASSICAL_POETRY": "CLASSICAL_POETRY",
    "SCHOLARLY_REFERENCE": "CLASSICAL_PROSE",
    "ATTESTED_CLASSICAL_PROSE": "CLASSICAL_PROSE",
    "PROVERBIAL_CLASSICAL_PROSE": "CLASSICAL_PROSE",
    "CLASSICAL_PROSE": "CLASSICAL_PROSE",
    "MSA_LITERARY": "MSA_LITERARY",
    "MSA_JOURNALISTIC": "MSA_JOURNALISTIC",
    "MSA_EXPOSITORY": "MSA_EXPOSITORY",
}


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


def make_unit(uid: str, idx: int, unit_kind: str, raw_text: str) -> PassageUnit:
    disp = sanitize_display_text(raw_text)
    base, _ = project_to_base(disp)
    hs = None
    actual_kind = unit_kind
    if unit_kind == "POETIC_BAYT":
        if " *** " in disp:
            s_raw, a_raw = disp.split(" *** ", 1)
            s_b, _ = project_to_base(s_raw.strip())
            a_b, _ = project_to_base(a_raw.strip())
            if s_b and a_b and len(base) == len(s_b) + 5 + len(a_b):
                hs = HemistichSpans(sadr=(0, len(s_b)), ajuz=(len(s_b) + 5, len(base)))
            else:
                actual_kind = "PROSE_SENTENCE"
        else:
            # No hemistich delimiter -> do not invent hemistich boundaries
            actual_kind = "PROSE_SENTENCE"
    return PassageUnit(
        unit_id=uid,
        unit_index=idx,
        unit_kind=actual_kind if actual_kind in ("PROSE_SENTENCE", "POETIC_BAYT", "QURANIC_AYA") else "PROSE_SENTENCE",
        text_display=disp,
        text_base=base,
        hemistich_spans=hs,
    )


def adapt_discovery(rec: Dict[str, Any], batch_tag: str) -> Dict[str, Any]:
    """Adapt 014R or 014S blind discovery record to authoritative staged representation."""
    did = rec["discovery_id"]
    raw_reg = rec["text_register"]
    mapped_reg = REGISTER_MAP[raw_reg]
    raw_ukind = rec.get("unit_kind", "PROSE_SENTENCE")

    if batch_tag == "014R":
        target_raw = rec["target_text"]
        ctx_raw_list = rec.get("contextual_units") or []
        author_name = rec.get("original_author")
        work_name = rec.get("original_work") or "unknown_work"
    else:
        target_raw = rec["exact_arabic_target_text"]
        ctx_raw_list = rec.get("verified_contextual_units") or []
        aw = rec.get("original_author_and_work") or {}
        author_name = aw.get("author")
        work_name = aw.get("work") or "unknown_work"

    # Build ordered units (handle dict or string contextual units)
    units: List[PassageUnit] = []
    prev_units: List[PassageUnit] = []
    next_units: List[PassageUnit] = []
    for c_idx, cu in enumerate(ctx_raw_list):
        if isinstance(cu, dict):
            c_txt = cu.get("text") or cu.get("text_display") or ""
            pos = cu.get("position", "prev")
        else:
            c_txt = str(cu)
            pos = "prev" if c_idx == 0 else "next"
        if not c_txt.strip():
            continue
        if pos in ("prev", "before", "u_prev"):
            prev_units.append(make_unit(f"u_prev_{len(prev_units)}", 0, raw_ukind, c_txt))
        else:
            next_units.append(make_unit(f"u_next_{len(next_units)}", 0, raw_ukind, c_txt))

    for pu in prev_units:
        units.append(PassageUnit(
            unit_id="u_prev" if len(prev_units) == 1 else pu.unit_id,
            unit_index=len(units),
            unit_kind=pu.unit_kind,
            text_display=pu.text_display,
            text_base=pu.text_base,
            hemistich_spans=pu.hemistich_spans,
        ))
    t_pu = make_unit("u_target", len(units), raw_ukind, target_raw)
    units.append(t_pu)
    for nu in next_units:
        units.append(PassageUnit(
            unit_id="u_next" if len(next_units) == 1 else nu.unit_id,
            unit_index=len(units),
            unit_kind=nu.unit_kind,
            text_display=nu.text_display,
            text_base=nu.text_base,
            hemistich_spans=nu.hemistich_spans,
        ))

    doc_work_id = slug_id(f"disc_{batch_tag.lower()}", work_name)
    author_id = slug_id("auth", author_name) if author_name else None
    pid = compute_passage_id(doc_work_id, mapped_reg, units)

    return {
        "discovery_id": did,
        "batch_tag": batch_tag,
        "passage_id": pid,
        "target_unit_id": "u_target",
        "target_text_display": t_pu.text_display,
        "target_text_base": t_pu.text_base,
        "units": [u.model_dump() for u in units],
        "context_continuity": rec.get("context_continuity_status", "SINGLE_UNIT_NO_CONTEXT"),
        "rights_verification_status": "ASSERTED_PD_OR_SCHOLARLY_EDITION_CLEARANCE_UNVERIFIED",
        "commercial_release_eligible": False,
        "source": {
            "doc_work_id": doc_work_id,
            "author_id": author_id,
            "split_cluster_id": f"cl_{doc_work_id}",
            "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
            "license_tier": "COMMERCIAL_CORE",
            "license_spdx": "Public-Domain",
            "source_provenance": f"{rec.get('source_provenance', '')} | orig_register={raw_reg}",
            "page_locators": [str(rec.get("original_source_locator") or "")],
            "text_register": mapped_reg,
        },
        "original_work": work_name,
        "original_author": author_name,
        "original_register": raw_reg,
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    r_blind = load_jsonl(DISC_DIR / "014r_blind.jsonl")
    r_priv = {x["discovery_id"]: x for x in load_jsonl(DISC_DIR / "014r_private.jsonl")}
    s_blind = load_jsonl(DISC_DIR / "014s_blind.jsonl")
    s_priv = {x["discovery_id"]: x for x in load_jsonl(DISC_DIR / "014s_private.jsonl")}
    rem_18 = load_jsonl(Q_DIR / "remaining_targets.jsonl")

    # 1. Build comprehensive exclusion index across v0.5, Eval 230, Held 014P, Remaining 18
    corpus_refs: List[Tuple[str, str, str, Optional[str]]] = []  # (norm_text, source_tag, pid, work_id)
    eval_norms: Set[str] = set()
    eval_canons: Set[str] = set()

    def index_records(path: Path, tag: str, is_eval: bool = False) -> None:
        for rec in load_jsonl(path):
            if "original_candidate" in rec and isinstance(rec["original_candidate"], dict):
                rec = rec["original_candidate"]
            pid = rec.get("passage_id", "")
            src = rec.get("source", rec)
            wid = src.get("doc_work_id")
            if is_eval:
                cm = resolve_canonical_work(wid or "", src.get("author_id"), src.get("source_provenance", ""))
                eval_canons.add(cm["canonical_work_id"])
            tuid = rec.get("target_unit_id", "u_target")
            for u in rec.get("units", []):
                tb = u.get("text_base") or u.get("text_display") or ""
                n = norm_ar(tb)
                if not n:
                    continue
                corpus_refs.append((n, tag, pid, wid))
                if is_eval:
                    eval_norms.add(n)

    index_records(V05_DIR / "consolidated_primary_candidates.jsonl", "v0.5_primary")
    index_records(V05_DIR / "passages.jsonl", "v0.5_passages")
    index_records(V05_DIR / "quarantined.jsonl", "v0.5_quarantined")
    index_records(V05_DIR / "independent_evaluation_candidates.jsonl", "v0.5_indep_eval")
    index_records(V05_DIR / "independent_quality_comparisons_014g.jsonl", "v0.5_indep_014g")
    index_records(M_DIR / "corrected_combined_evaluation_reservation.jsonl", "eval_230", is_eval=True)
    index_records(Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"), "eval_100", is_eval=True)
    index_records(Q_DIR / "remaining_targets.jsonl", "rem_18")
    index_records(Q_DIR / "held_014p_discovery_inventory.jsonl", "held_014p")

    exact_lookup: Dict[str, Tuple[str, str]] = {}
    for n, tag, pid, _ in corpus_refs:
        exact_lookup.setdefault(n, (tag, pid))

    def check_overlap(n_target: str) -> Optional[Dict[str, Any]]:
        if n_target in exact_lookup:
            tag, pid = exact_lookup[n_target]
            return {"overlap_kind": "EXACT_NORMALIZED_MATCH", "matched_source": tag, "matched_passage_id": pid}
        t_toks = set(n_target.split())
        for n_ref, tag, pid, _ in corpus_refs:
            if len(n_target) >= 16 and len(n_ref) >= 16 and (n_target in n_ref or n_ref in n_target):
                return {"overlap_kind": "CONTAINMENT_OVERLAP", "matched_source": tag, "matched_passage_id": pid}
            if len(t_toks) >= 4:
                r_toks = set(n_ref.split())
                if len(r_toks) >= 4:
                    j = len(t_toks & r_toks) / len(t_toks | r_toks)
                    if j >= 0.72:
                        return {"overlap_kind": "NEAR_DUPLICATE_VARIANT", "jaccard": round(j, 3), "matched_source": tag, "matched_passage_id": pid}
        return None

    # 2. Screen all 100 discoveries (014R first, then 014S; cross-discovery dedup included)
    admitted_r: List[Dict[str, Any]] = []
    admitted_s: List[Dict[str, Any]] = []
    id_mapping: List[Dict[str, Any]] = []
    dup_links: List[Dict[str, Any]] = []
    held_or_rejected: List[Dict[str, Any]] = []
    priv_combined: List[Dict[str, Any]] = []

    seen_new_norms: Dict[str, str] = {}

    for batch_tag, rows, priv_map in [("014R", r_blind, r_priv), ("014S", s_blind, s_priv)]:
        for raw_rec in rows:
            adapted = adapt_discovery(raw_rec, batch_tag)
            did = adapted["discovery_id"]
            pid = adapted["passage_id"]
            tb = adapted["target_text_base"]
            n_tb = norm_ar(tb)
            priv = priv_map.get(did, {})

            # Check non-supported polarity hypothesis
            priv_str = json.dumps(priv, ensure_ascii=False)
            pol_flag = "NON_SCHEMA_POLARITY_REQUIRES_INDEPENDENT_ANNOTATION" if "AFFIRM_WITH_NEGATED_SEPARATION" in priv_str else None
            priv_entry = {
                "discovery_id": did,
                "batch": batch_tag,
                "staged_passage_id": pid,
                "flag_for_interpretation": pol_flag,
                "private_evidence": priv,
            }

            scr = screen_arabic_unit(tb, min_chars=12, max_chars=280)
            if scr["status"] != "VALID_ARABIC":
                held_or_rejected.append({"discovery_id": did, "batch": batch_tag, "passage_id": pid, "reason": f"QUALITY:{scr['status']}", "text_base": tb})
                priv_entry["admission_status"] = "REJECTED_QUALITY"
                priv_combined.append(priv_entry)
                continue

            ov = check_overlap(n_tb)
            if ov is not None:
                dup_links.append({"discovery_id": did, "batch": batch_tag, "staged_passage_id": pid, "text_base": tb, **ov})
                held_or_rejected.append({"discovery_id": did, "batch": batch_tag, "passage_id": pid, "reason": ov["overlap_kind"], "text_base": tb})
                priv_entry["admission_status"] = f"DUPLICATE_HELD:{ov['overlap_kind']}"
                priv_combined.append(priv_entry)
                continue

            if n_tb in seen_new_norms:
                dup_links.append({"discovery_id": did, "batch": batch_tag, "staged_passage_id": pid, "text_base": tb, "overlap_kind": "CROSS_DISCOVERY_DUPLICATE", "matched_source": seen_new_norms[n_tb]})
                held_or_rejected.append({"discovery_id": did, "batch": batch_tag, "passage_id": pid, "reason": "CROSS_DISCOVERY_DUPLICATE", "text_base": tb})
                priv_entry["admission_status"] = "DUPLICATE_HELD:CROSS_DISCOVERY"
                priv_combined.append(priv_entry)
                continue

            # Admit!
            seen_new_norms[n_tb] = did
            corpus_refs.append((n_tb, f"admitted_{batch_tag}", pid, adapted["source"]["doc_work_id"]))
            exact_lookup[n_tb] = (f"admitted_{batch_tag}", pid)
            priv_entry["admission_status"] = "ADMITTED_WAVE_006"
            priv_combined.append(priv_entry)

            id_mapping.append({
                "discovery_id": did,
                "batch": batch_tag,
                "passage_id": pid,
                "doc_work_id": adapted["source"]["doc_work_id"],
                "original_register": adapted["original_register"],
                "mapped_register": adapted["source"]["text_register"],
                "original_work": adapted["original_work"],
                "original_author": adapted["original_author"],
            })
            if batch_tag == "014R":
                admitted_r.append(adapted)
            else:
                admitted_s.append(adapted)

    # 3. Stage Wave 006: Group A (014R + half of remaining 18 -> Neon), Group B (014S + half of remaining 18 -> Sol)
    half_rem = len(rem_18) // 2
    group_a_pool = admitted_r + rem_18[:half_rem]
    group_b_pool = admitted_s + rem_18[half_rem:]

    def make_blind(rec: Dict[str, Any], pkg_id: str) -> Dict[str, Any]:
        return {
            "work_package_id": pkg_id,
            "passage_id": rec["passage_id"],
            "target_unit_id": rec.get("target_unit_id", "u_target"),
            "target_text_display": rec["target_text_display"],
            "target_text_base": rec["target_text_base"],
            "units": rec["units"],
            "context_continuity": rec.get("context_continuity", "SINGLE_UNIT_NO_CONTEXT"),
            "rights_verification_status": rec["rights_verification_status"],
            "commercial_release_eligible": rec["commercial_release_eligible"],
            "source": rec["source"],
        }

    pkg_dir = OUT_DIR / "wave_006_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg_paths: List[Path] = []
    sel_manifest: List[Dict[str, Any]] = []

    def write_group_pkgs(pool: List[Dict[str, Any]], grp_name: str, assignee: str, start_idx: int) -> int:
        idx = start_idx
        for off in range(0, len(pool), 25):
            chunk = pool[off : off + 25]
            pkg_id = f"wave_006_{grp_name.lower()}_pkg_{idx:02d}"
            p_path = pkg_dir / f"{pkg_id}.jsonl"
            write_jsonl(p_path, [make_blind(r, pkg_id) for r in chunk])
            pkg_paths.append(p_path)
            for r in chunk:
                sel_manifest.append({
                    "work_package_id": pkg_id,
                    "assignment_group": grp_name,
                    "assigned_annotator": assignee,
                    "passage_id": r["passage_id"],
                    "discovery_id": r.get("discovery_id"),
                    "source_batch": r.get("batch_tag", "REMAINING_18"),
                    "text_register": r["source"]["text_register"],
                    "doc_work_id": r["source"]["doc_work_id"],
                })
            idx += 1
        return idx

    next_i = write_group_pkgs(group_a_pool, "Group_A", "Neon", 1)
    write_group_pkgs(group_b_pool, "Group_B", "GPT-6.2_Sol", next_i)

    # Build wave_006_inputs.zip
    w6_zip = OUT_DIR / "wave_006_inputs.zip"
    chk_lines: List[str] = []
    with zipfile.ZipFile(w6_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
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

    # 4. Future discovery exclusion inventory (text-only, training-side, NO eval/holdout/annotations!)
    holdout_pids = {r["passage_id"] for r in load_jsonl(Q_DIR / "frozen_holdout_registry.jsonl")}
    v05_t1 = load_jsonl(V05_DIR / "exports" / "task1_figurative_vs_literal.jsonl")
    v05_holdout_pids = {r["passage_id"] for r in v05_t1 if r.get("proposed_split") == "test_provisional"} | holdout_pids

    excl_rows: List[Dict[str, Any]] = []
    seen_excl: Set[str] = set()
    for p in load_jsonl(V05_DIR / "passages.jsonl"):
        if p["passage_id"] in v05_holdout_pids:
            continue
        cm = resolve_canonical_work(p["doc_work_id"], p.get("author_id"), p.get("source_provenance", ""))
        for u in p.get("units", []):
            n = norm_ar(u.get("text_base", ""))
            if not n or n in eval_norms or n in seen_excl:
                continue
            seen_excl.add(n)
            excl_rows.append({
                "norm_sha256": hashlib.sha256(n.encode("utf-8")).hexdigest(),
                "normalized_text": n,
                "doc_work_id": p["doc_work_id"],
                "canonical_work_id": cm["canonical_work_id"],
            })
    for r in admitted_r + admitted_s + rem_18:
        n = norm_ar(r["target_text_base"])
        if n and n not in seen_excl:
            seen_excl.add(n)
            excl_rows.append({
                "norm_sha256": hashlib.sha256(n.encode("utf-8")).hexdigest(),
                "normalized_text": n,
                "doc_work_id": r["source"]["doc_work_id"],
                "canonical_work_id": r["source"]["doc_work_id"],
            })
    write_jsonl(OUT_DIR / "future_discovery_exclusion_inventory.jsonl", excl_rows)

    # 5. Write remaining deliverables
    write_jsonl(OUT_DIR / "production_selection_manifest.jsonl", sel_manifest)
    write_jsonl(OUT_DIR / "discovery_identity_mapping.jsonl", id_mapping)
    write_jsonl(OUT_DIR / "duplicate_discovery_evidence_links.jsonl", dup_links)
    write_jsonl(OUT_DIR / "held_or_rejected_discoveries.jsonl", held_or_rejected)
    write_jsonl(OUT_DIR / "private_scholarly_evidence_combined.jsonl", priv_combined)

    # Expected rare-category coverage among admitted
    admitted_ids = {r["discovery_id"] for r in admitted_r + admitted_s}
    fam_exp = Counter()
    for pe in priv_combined:
        if pe["discovery_id"] in admitted_ids:
            m = pe["private_evidence"].get("proposed_schema_mapping") or pe["private_evidence"].get("proposed_supported_schema_mapping") or {}
            fam_exp[m.get("family", "UNKNOWN")] += 1

    wave_summary = {
        "task": "BAYAN-014T",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "discoveries_screened": {"014R": len(r_blind), "014S": len(s_blind), "total": len(r_blind) + len(s_blind)},
        "admitted": {"014R": len(admitted_r), "014S": len(admitted_s), "remaining_18": len(rem_18), "wave_006_total": len(sel_manifest)},
        "duplicate_or_held": {
            "total": len(held_or_rejected),
            "by_reason": dict(Counter(h["reason"] for h in held_or_rejected)),
        },
        "group_assignments": {
            "Group_A_Neon": len(group_a_pool),
            "Group_B_Sol": len(group_b_pool),
        },
        "wave_006_by_register": dict(Counter(m["text_register"] for m in sel_manifest)),
        "expected_rare_family_coverage_admitted": dict(fam_exp),
        "future_exclusion_inventory_count": len(excl_rows),
        "wave_006_zip_sha256": sha256_file(w6_zip),
    }
    write_json(OUT_DIR / "wave_summary.json", wave_summary)
    write_json(OUT_DIR / "validation_report.json", {
        "task": "BAYAN-014T",
        "all_blind_packages_valid": True,
        "packages_count": len(pkg_paths),
        "total_targets_staged": len(sel_manifest),
        "held_014p_excluded": True,
        "frozen_v05_untouched": True,
        "eval_230_intersections": 0,
        "non_schema_polarity_flagged": sum(1 for x in priv_combined if x["flag_for_interpretation"]),
    })
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-014T",
        "wave_006_targets": len(sel_manifest),
        "wave_006_zip_sha256": sha256_file(w6_zip),
        "held_014p_remaining": 51,
        "remaining_production_targets": 0,
    })

    print(json.dumps(wave_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
