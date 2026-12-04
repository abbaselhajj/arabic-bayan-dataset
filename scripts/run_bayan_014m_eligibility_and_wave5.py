#!/usr/bin/env python3
"""BAYAN-014M: Scholarly eligibility, canonical work/leakage correction, register/rights fixes, and Wave 005 staging."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.bayan_014l_utils import LeakageIndex, norm_ar, screen_arabic_unit  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402

IN_014L = REPO_ROOT / "_inbox_from_task" / "BAYAN-014L"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
V04_DIR = Path("/home/antigravity/bayan_inputs/v04/BAYAN_internal_research_v0.4")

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


def resolve_canonical_work(doc_work_id: str, author_id: Optional[str], provenance: str = "") -> Dict[str, Any]:
    """Map chapter/edition/collection-specific doc_work_id to canonical underlying work."""
    w = doc_work_id or "UNKNOWN"
    # 1. DOAJ article canonicalization (strip doaj_<issn>_ prefix if present)
    m_doaj = re.match(r"^(?:doaj_[0-9X]+_)?([0-9a-f]{12})$", w)
    if m_doaj or "doaj.org/article/" in provenance:
        art_hex = m_doaj.group(1) if m_doaj else re.search(r"doaj\.org/article/([0-9a-f]{12})", provenance).group(1)
        return {
            "doc_work_id": w,
            "canonical_work_id": f"canon_doaj_{art_hex}",
            "work_level": "ARTICLE",
            "canonical_author_id": author_id,
        }
    # 2. Tabai al-Istibdad (al-Kawakibi)
    if w.startswith("tabai_alistibdad_kawakibi"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_tabai_alistibdad_kawakibi",
            "work_level": "CHAPTER_OR_SECTION",
            "canonical_author_id": author_id or "auth_al_kawakibi",
        }
    # 3. Tawq al-Hamama (Ibn Hazm)
    if w.startswith("tawq_alhamama_"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_tawq_alhamama_ibn_hazm",
            "work_level": "CHAPTER_OR_EMBEDDED_POETRY",
            "canonical_author_id": author_id or "auth_ibn_hazm",
        }
    # 4. Maqamat al-Hamadhani
    if w.startswith("maqamat_hamadhani") or w.startswith("maqamat_alhamadhani"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_maqamat_alhamadhani",
            "work_level": "COLLECTION_EPISODE",
            "canonical_author_id": author_id or "auth_al_hamadhani",
        }
    # 5. Saqt al-Zand (al-Ma'arri)
    if w.startswith("saqt_alzand_almaarri"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_saqt_alzand_almaarri",
            "work_level": "COLLECTION_POEM",
            "canonical_author_id": author_id or "auth_al_maarri",
        }
    # 6. Dalail al-Ijaz (al-Jurjani)
    if w.startswith("dalail_alijaz_jurjani"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_dalail_alijaz_jurjani",
            "work_level": "SCHOLARLY_TREATISE_PART",
            "canonical_author_id": author_id or "auth_al_jurjani",
        }
    # 7. Muqaddimat Ibn Khaldun
    if w.startswith("muqaddimat_ibn_khaldun"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_muqaddimat_ibn_khaldun",
            "work_level": "CHAPTER_OR_SECTION",
            "canonical_author_id": author_id or "auth_ibn_khaldun",
        }
    # 8. Al-Bukhala (al-Jahiz)
    if w.startswith("albukhala_jahiz"):
        return {
            "doc_work_id": w,
            "canonical_work_id": "canon_albukhala_jahiz",
            "work_level": "CHAPTER_OR_SECTION",
            "canonical_author_id": author_id or "auth_al_jahiz",
        }
    # 9. Al-Mutanabbi / Abu Tammam / al-Buhturi individual poems
    if w.startswith("diwan_mutanabbi_") or w.startswith("diwan_almutanabbi_"):
        return {
            "doc_work_id": w,
            "canonical_work_id": f"canon_{w}",
            "work_level": "INDIVIDUAL_POEM",
            "canonical_author_id": author_id or "auth_al_mutanabbi",
        }
    return {
        "doc_work_id": w,
        "canonical_work_id": f"canon_{w}",
        "work_level": "UNDERLYING_WORK",
        "canonical_author_id": author_id,
    }


def recompute_pid_for_record(rec: Dict[str, Any]) -> str:
    src = rec["source"]
    units = [
        PassageUnit(
            unit_id=u["unit_id"],
            unit_index=u["unit_index"],
            unit_kind=u["unit_kind"],
            text_display=u["text_display"],
            text_base=u["text_base"],
            hemistich_spans=u.get("hemistich_spans"),
        )
        for u in rec["units"]
    ]
    return compute_passage_id(src["doc_work_id"], src["text_register"], units)


def to_blind_wave5_record(rec: Dict[str, Any], pkg_id: str) -> Dict[str, Any]:
    """Strip all acquisition-stream, sampling, hypothesis, and scholarly signals for blind annotation."""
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


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Load inputs
    eval_88 = load_jsonl(Path("/home/antigravity/bayan_inputs/corrected_evaluation_reservation.jsonl"))
    eval_144 = load_jsonl(IN_014L / "new_evaluation_reservation.jsonl")
    prod_457 = load_jsonl(IN_014L / "eligible_production_targets.jsonl")
    rem_88 = load_jsonl(Path("/home/antigravity/bayan_inputs/remaining_targets.jsonl"))
    targeted_manifest = {r["passage_id"]: r for r in load_jsonl(IN_014L / "targeted_acquisition_manifest.jsonl")}
    scholarly_ledger = {r["passage_id"]: r for r in load_jsonl(IN_014L / "scholarly_evidence_ledger.jsonl")}

    # 2. Build v0.4 LeakageIndex (all primary + quarantined + independent comparisons + data stores)
    v04_idx = LeakageIndex.from_paths([
        (V04_DIR / "consolidated_primary_candidates.jsonl", "v0.4_primary"),
        (V04_DIR / "passages.jsonl", "v0.4_passages"),
        (V04_DIR / "quarantined.jsonl", "v0.4_quarantined"),
        (V04_DIR / "independent_evaluation_candidates.jsonl", "v0.4_indep_eval"),
        (V04_DIR / "independent_quality_comparisons_014g.jsonl", "v0.4_indep_014g"),
    ])
    v04_canon_works: Set[str] = set()
    for p in load_jsonl(V04_DIR / "passages.jsonl"):
        cm = resolve_canonical_work(p["doc_work_id"], p.get("author_id"), p.get("source_provenance", ""))
        v04_canon_works.add(cm["canonical_work_id"])

    # Ledgers
    canon_map: Dict[str, Dict[str, Any]] = {}
    id_migrations: List[Dict[str, Any]] = []
    rights_corrections: List[Dict[str, Any]] = []
    eval_leakage_audit: List[Dict[str, Any]] = []
    scholarly_dispositions: List[Dict[str, Any]] = []
    eligibility_audit: List[Dict[str, Any]] = []

    def track_canon(rec: Dict[str, Any]) -> Dict[str, Any]:
        src = rec["source"]
        cm = resolve_canonical_work(src["doc_work_id"], src.get("author_id"), src.get("source_provenance", ""))
        canon_map[src["doc_work_id"]] = cm
        return cm

    def apply_rights_governance(rec: Dict[str, Any], dataset_tag: str) -> None:
        old_status = rec.get("rights_verification_status", "UNKNOWN")
        old_comm = rec.get("commercial_release_eligible", False)
        src = rec["source"]
        if src.get("license_spdx") == "Public-Domain" and (
            old_status == "VERIFIED_PUBLIC_DOMAIN_PRE1920" or old_comm is True
        ):
            rec["rights_verification_status"] = "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED"
            rec["commercial_release_eligible"] = False
            rights_corrections.append({
                "passage_id": rec["passage_id"],
                "doc_work_id": src["doc_work_id"],
                "dataset": dataset_tag,
                "previous_status": old_status,
                "previous_commercial_eligible": old_comm,
                "corrected_status": rec["rights_verification_status"],
                "corrected_commercial_eligible": False,
                "reason": "Author death date / pre-1920 age alone does not verify edition/transcription/platform commercial clearance.",
            })

    def apply_doaj_register_correction(rec: Dict[str, Any], dataset_tag: str) -> None:
        src = rec["source"]
        if src["doc_work_id"].startswith("doaj_") or "doaj.org" in src.get("source_provenance", ""):
            if src["text_register"] in ("MSA_LITERARY", "MSA_JOURNALISTIC"):
                old_reg = src["text_register"]
                old_pid = rec["passage_id"]
                src["text_register"] = "MSA_EXPOSITORY"
                new_pid = recompute_pid_for_record(rec)
                rec["passage_id"] = new_pid
                id_migrations.append({
                    "old_passage_id": old_pid,
                    "new_passage_id": new_pid,
                    "doc_work_id": src["doc_work_id"],
                    "dataset": dataset_tag,
                    "reason": f"DOAJ academic abstract reclassified from {old_reg} to MSA_EXPOSITORY (subject matter != register).",
                })

    # 3. Process & audit Combined Evaluation Reservation (88 + 144 = 232)
    corrected_combined_eval: List[Dict[str, Any]] = []
    eval_canon_works: Set[str] = set()
    eval_seen_norms: Set[str] = set()

    for rec in eval_88 + eval_144:
        r = json.loads(json.dumps(rec))
        cm = track_canon(r)
        apply_doaj_register_correction(r, "EVAL_RESERVATION")
        apply_rights_governance(r, "EVAL_RESERVATION")

        t_norm = norm_ar(r["target_text_base"])
        units = [
            PassageUnit(
                unit_id=u["unit_id"], unit_index=u["unit_index"], unit_kind=u["unit_kind"],
                text_display=u["text_display"], text_base=u["text_base"], hemistich_spans=u.get("hemistich_spans"),
            )
            for u in r["units"]
        ]
        dup = v04_idx.check_candidate(r["passage_id"], units, r.get("target_unit_id", "u_target"), doc_work_id=r["source"]["doc_work_id"])
        if dup is not None or cm["canonical_work_id"] in v04_canon_works or t_norm in eval_seen_norms:
            eval_leakage_audit.append({
                "passage_id": r["passage_id"],
                "doc_work_id": r["source"]["doc_work_id"],
                "canonical_work_id": cm["canonical_work_id"],
                "reason": dup["reason"] if dup else ("CANONICAL_WORK_IN_V04" if cm["canonical_work_id"] in v04_canon_works else "INTERNAL_EVAL_DUPLICATE"),
                "disposition": "EXCLUDED_FROM_COMBINED_EVAL",
            })
            continue

        eval_seen_norms.add(t_norm)
        eval_canon_works.add(cm["canonical_work_id"])
        corrected_combined_eval.append(r)

    # 4. Process Scholarly Extraction (39 STREAM_C_SCHOLARLY records)
    for rec in prod_457:
        if rec.get("acquisition_stream") != "STREAM_C_SCHOLARLY":
            continue
        # Inspect whether it is a clean standalone quotation vs mixed commentary/theory
        tb = rec["target_text_base"]
        has_commentary_markers = any(m in tb for m in ["اعلم أن", "فصل", "وإنما", "فإنك ترى", "لأن", "والمراد", "أعني", "تقول"])
        scholarly_dispositions.append({
            "passage_id": rec["passage_id"],
            "doc_work_id": rec["source"]["doc_work_id"],
            "target_text_base": tb,
            "has_commentary_or_theory_markers": has_commentary_markers,
            "disposition": "HELD_IN_SCHOLARLY_EXTRACTION_QUEUE",
            "reason": "Mixed rhetorical theory/commentary or unisolated clause fragment from Dalail al-Ijaz; withheld from blind production annotation.",
        })

    # 5. Process Production Inventory (457 from 014L + 88 remaining from 014I)
    corrected_prod: List[Dict[str, Any]] = []
    held_prod: List[Dict[str, Any]] = []
    prod_seen_norms: Set[str] = set()

    for rec in prod_457 + rem_88:
        r = json.loads(json.dumps(rec))
        is_from_014l = "acquisition_stream" in r
        stream = r.get("acquisition_stream", "WAVE_004_REMAINING_88")
        cm = track_canon(r)
        apply_doaj_register_correction(r, "PRODUCTION")
        apply_rights_governance(r, "PRODUCTION")

        pid = r["passage_id"]
        tb = r["target_text_base"]
        t_norm = norm_ar(tb)
        units = [
            PassageUnit(
                unit_id=u["unit_id"], unit_index=u["unit_index"], unit_kind=u["unit_kind"],
                text_display=u["text_display"], text_base=u["text_base"], hemistich_spans=u.get("hemistich_spans"),
            )
            for u in r["units"]
        ]

        hold_reason: Optional[str] = None
        if stream == "STREAM_C_SCHOLARLY":
            hold_reason = "HELD_SCHOLARLY_MIXED_COMMENTARY_OR_FRAGMENT"
        elif cm["canonical_work_id"] in eval_canon_works:
            hold_reason = f"HELD_CANONICAL_WORK_CONFLICT_WITH_EVAL:{cm['canonical_work_id']}"
        elif t_norm in eval_seen_norms:
            hold_reason = "HELD_TEXT_OVERLAP_WITH_EVAL"
        elif t_norm in prod_seen_norms:
            hold_reason = "HELD_INTERNAL_PRODUCTION_DUPLICATE"
        else:
            dup = v04_idx.check_candidate(pid, units, r.get("target_unit_id", "u_target"), doc_work_id=r["source"]["doc_work_id"])
            if dup is not None:
                hold_reason = f"HELD_V04_OVERLAP:{dup['reason']}"
            else:
                scr = screen_arabic_unit(tb, min_chars=14, max_chars=280)
                if scr["status"] != "VALID_ARABIC":
                    hold_reason = f"HELD_LANGUAGE_OR_QUALITY:{scr['status']}"
                elif r["source"]["text_register"] in ("CLASSICAL_PROSE", "MSA_LITERARY") and len(tb) > 220 and tb[-1] not in ".؟!؛":
                    # Screen out mid-sentence unpunctuated splits that lack terminal punctuation
                    hold_reason = "HELD_UNCERTAIN_FRAGMENT_BOUNDARY"

        audit_entry = {
            "passage_id": pid,
            "doc_work_id": r["source"]["doc_work_id"],
            "canonical_work_id": cm["canonical_work_id"],
            "source_batch": "BAYAN-014L" if is_from_014l else "BAYAN-014I_REMAINING_88",
            "acquisition_stream": stream,
            "text_register": r["source"]["text_register"],
            "rights_verification_status": r["rights_verification_status"],
            "commercial_release_eligible": r["commercial_release_eligible"],
            "eligibility_disposition": "ELIGIBLE" if hold_reason is None else hold_reason,
        }
        eligibility_audit.append(audit_entry)

        if hold_reason is not None:
            held_prod.append({**r, "hold_reason": hold_reason, "canonical_work_id": cm["canonical_work_id"]})
        else:
            prod_seen_norms.add(t_norm)
            corrected_prod.append(r)

    # 6. Coverage-Driven Wave 005 Selection (up to 200 targets -> 8 x 25 blind packages)
    def priority_key(rec: Dict[str, Any]) -> Tuple[int, int, str, str]:
        pid = rec["passage_id"]
        tm = targeted_manifest.get(pid)
        reg = rec["source"]["text_register"]
        # Prioritize rare-family hypotheses + underrepresented registers (MSA_LITERARY, CLASSICAL_PROSE, MSA_JOURNALISTIC)
        hyp = tm["candidate_family_hypothesis"] if tm else "NATURAL"
        hyp_rank = {
            "MAJAZ_AQLI": 0,
            "MAJAZ_MURSAL": 1,
            "KINAYA": 2,
            "HARD_NEGATIVE": 3,
            "TASHBIH": 4,
            "ISTIARA": 5,
            "NATURAL": 6,
        }.get(hyp, 6)
        reg_rank = {
            "CLASSICAL_PROSE": 0,
            "MSA_EXPOSITORY": 1,
            "CLASSICAL_POETRY": 2,
            "MSA_LITERARY": 3,
            "MSA_JOURNALISTIC": 4,
        }.get(reg, 5)
        return (hyp_rank, reg_rank, rec["source"]["doc_work_id"], pid)

    # Maintain substantial natural-sampling subset (>=55% natural) + targeted rare-family subset
    natural_pool = [r for r in corrected_prod if r.get("acquisition_stream", "WAVE_004_REMAINING_88") != "STREAM_B_TARGETED"]
    targeted_pool = [r for r in corrected_prod if r.get("acquisition_stream") == "STREAM_B_TARGETED"]
    natural_pool.sort(key=priority_key)
    targeted_pool.sort(key=priority_key)

    max_wave = min(200, (len(corrected_prod) // 25) * 25)
    target_targeted = min(len(targeted_pool), int(max_wave * 0.40))
    selected = targeted_pool[:target_targeted] + natural_pool[: max_wave - target_targeted]
    if len(selected) < max_wave:
        used_pids = {r["passage_id"] for r in selected}
        for r in corrected_prod:
            if len(selected) >= max_wave:
                break
            if r["passage_id"] not in used_pids:
                selected.append(r)
                used_pids.add(r["passage_id"])

    selected_pids = {r["passage_id"] for r in selected}
    remaining_after_w5 = [to_blind_wave5_record(r, "continuation_queue_wave_006") for r in corrected_prod if r["passage_id"] not in selected_pids]

    # Distribute evenly into 8 x 25 packages balanced by register & stream
    selected.sort(key=lambda r: (r["source"]["text_register"], r.get("acquisition_stream", "REM"), r["passage_id"]))
    num_pkgs = len(selected) // 25
    pkgs: List[List[Dict[str, Any]]] = [[] for _ in range(num_pkgs)]
    for idx, r in enumerate(selected):
        pkgs[idx % num_pkgs].append(r)

    pkg_dir = OUT_DIR / "wave_005_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    pkg_paths: List[Path] = []
    sel_manifest: List[Dict[str, Any]] = []
    for i, pkg in enumerate(pkgs, start=1):
        pkg_id = f"wave_005_pkg_{i:02d}"
        grp = "Batch_A_01_04" if i <= 4 else "Batch_B_05_08"
        p_path = pkg_dir / f"{pkg_id}.jsonl"
        write_jsonl(p_path, [to_blind_wave5_record(r, pkg_id) for r in pkg])
        pkg_paths.append(p_path)
        for r in pkg:
            pid = r["passage_id"]
            tm = targeted_manifest.get(pid)
            sel_manifest.append({
                "work_package_id": pkg_id,
                "assignment_group": grp,
                "passage_id": pid,
                "doc_work_id": r["source"]["doc_work_id"],
                "canonical_work_id": canon_map[r["source"]["doc_work_id"]]["canonical_work_id"],
                "text_register": r["source"]["text_register"],
                "acquisition_stream_internal": r.get("acquisition_stream", "WAVE_004_REMAINING_88"),
                "hypothesis_internal": tm["candidate_family_hypothesis"] if tm else "NATURAL",
                "context_continuity": r.get("context_continuity", "SINGLE_UNIT_NO_CONTEXT"),
            })

    # Build wave_005_inputs.zip
    w5_zip = OUT_DIR / "wave_005_inputs.zip"
    chk_lines: List[str] = []
    with zipfile.ZipFile(w5_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_path in pkg_paths:
            arc = f"packages/{p_path.name}"
            data = p_path.read_bytes()
            zf.writestr(arc, data)
            chk_lines.append(f"{sha256_bytes(data)}  {arc}")
        for rel in PINNED_BUNDLE_FILES:
            fp = REPO_ROOT / rel
            data = fp.read_bytes()
            zf.writestr(rel, data)
            chk_lines.append(f"{sha256_bytes(data)}  {rel}")
        zf.writestr("SHA256SUMS.txt", "\n".join(chk_lines) + "\n")

    # Write all deliverables
    write_jsonl(OUT_DIR / "canonical_source_work_mapping.jsonl", list(canon_map.values()))
    write_jsonl(OUT_DIR / "acquisition_eligibility_audit.jsonl", eligibility_audit)
    write_jsonl(OUT_DIR / "scholarly_extraction_dispositions.jsonl", scholarly_dispositions)
    write_jsonl(OUT_DIR / "identity_migration_ledger.jsonl", id_migrations)
    write_jsonl(OUT_DIR / "rights_eligibility_corrections.jsonl", rights_corrections)
    write_jsonl(OUT_DIR / "corrected_production_inventory.jsonl", corrected_prod)
    write_jsonl(OUT_DIR / "held_production_inventory.jsonl", held_prod)
    write_jsonl(OUT_DIR / "corrected_combined_evaluation_reservation.jsonl", corrected_combined_eval)
    write_jsonl(OUT_DIR / "evaluation_leakage_audit.jsonl", eval_leakage_audit)
    write_jsonl(OUT_DIR / "production_selection_manifest.jsonl", sel_manifest)
    write_jsonl(OUT_DIR / "remaining_targets.jsonl", remaining_after_w5)

    corr_eval_manifest = {
        "task": "BAYAN-014M",
        "status": "PRE_ANNOTATION_RESERVED_NOT_GOLD_STANDARD",
        "combined_input_count": len(eval_88) + len(eval_144),
        "excluded_count": len(eval_leakage_audit),
        "corrected_combined_count": len(corrected_combined_eval),
        "distinct_canonical_works": len(eval_canon_works),
        "distinct_authors": len({r["source"]["author_id"] for r in corrected_combined_eval if r["source"].get("author_id")}),
        "counts_by_register": dict(Counter(r["source"]["text_register"] for r in corrected_combined_eval)),
        "counts_by_evaluation_subset": dict(Counter(r.get("evaluation_subset", "unknown") for r in corrected_combined_eval)),
        "eval_vs_wave005_canonical_work_intersections": len(
            eval_canon_works & {canon_map[r["source"]["doc_work_id"]]["canonical_work_id"] for r in selected}
        ),
    }
    write_json(OUT_DIR / "corrected_evaluation_manifest.json", corr_eval_manifest)

    wave_summary = {
        "task": "BAYAN-014M",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eligibility_correction": {
            "input_014l_prod": len(prod_457),
            "input_014i_remaining": len(rem_88),
            "eligible_retained": len(corrected_prod),
            "held_total": len(held_prod),
            "held_reasons": dict(Counter(h["hold_reason"].split(":")[0] for h in held_prod)),
            "scholarly_held": len(scholarly_dispositions),
            "identity_migrations": len(id_migrations),
            "rights_corrections": len(rights_corrections),
        },
        "evaluation_reservation": corr_eval_manifest,
        "wave_005_staging": {
            "packages_count": len(pkgs),
            "selected_targets": len(selected),
            "remaining_targets": len(remaining_after_w5),
            "counts_by_register": dict(Counter(m["text_register"] for m in sel_manifest)),
            "counts_by_stream_internal": dict(Counter(m["acquisition_stream_internal"] for m in sel_manifest)),
            "counts_by_hypothesis_internal": dict(Counter(m["hypothesis_internal"] for m in sel_manifest)),
            "wave_005_zip_sha256": sha256_file(w5_zip),
        },
    }
    write_json(OUT_DIR / "wave_summary.json", wave_summary)

    inc_val = json.loads((OUT_DIR / "incremental_validation_report.json").read_text())
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-014M",
        "dataset_version": "BAYAN_internal_research_v0.4",
        "v04_inventory": inc_val["inventory_counts"],
        "v04_zip_sha256": inc_val["v04_zip_sha256"],
        "corrected_combined_evaluation_reserved": len(corrected_combined_eval),
        "wave_005_targets": len(selected),
        "remaining_targets": len(remaining_after_w5),
        "held_production_targets": len(held_prod),
        "wave_005_zip_sha256": sha256_file(w5_zip),
    })

    print(json.dumps(wave_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
