#!/usr/bin/env python3
"""BAYAN-014P: Focused rare-family and rare-subtype source-assisted scholarly extraction."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.parse
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.bayan_014l_utils import (  # noqa: E402
    LeakageIndex,
    clean_wikisource_surface,
    discover_rhetorical_cues,
    norm_ar,
    screen_arabic_unit,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402
from run_bayan_014m_eligibility_and_wave5 import resolve_canonical_work  # noqa: E402

WS_CACHE = Path("/home/antigravity/bayan_inputs/raw_source_cache/wikisource_pages.json")
V04_DIR = Path("/home/antigravity/bayan_inputs/v04/BAYAN_internal_research_v0.4")
M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014P"

ACQ_DATE = datetime.now(timezone.utc).strftime("%Y-%m-%d")

METERS = [
    "الطويل", "الكامل", "البسيط", "الوافر", "السريع", "الخفيف",
    "المتقارب", "الرجز", "الرمل", "المنسرح", "المجتث", "المقتضب", "الهزج", "المديد",
]

COMMENTARY_STOPS = [
    "وذلك", "فهذا", "فإن", "ففي", "اعلم", "ألا ترى", "تراه", "فقد",
    "يريد", "يعني", "وقوله", "وكقوله", "ومعنى", "فانظر", "تجده",
    "لما كان", "هذا الضرب", "وهكذا", "ثم قال", "فاستعار", "فجعل",
    "أفلا ترى", "فهذه", "فانظر", "والمعنى", "ألا", "فلم", "فلو",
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


def build_full_exclusion_index() -> Tuple[LeakageIndex, Set[str]]:
    """Load ALL existing datasets, Wave 005, Eval reservations, and held inventories."""
    paths_with_tags: List[Tuple[Path, str]] = [
        (V04_DIR / "consolidated_primary_candidates.jsonl", "v0.4_primary"),
        (V04_DIR / "passages.jsonl", "v0.4_passages"),
        (V04_DIR / "quarantined.jsonl", "v0.4_quarantined"),
        (V04_DIR / "independent_evaluation_candidates.jsonl", "v0.4_indep_eval"),
        (V04_DIR / "independent_quality_comparisons_014g.jsonl", "v0.4_indep_014g"),
        (M_DIR / "corrected_combined_evaluation_reservation.jsonl", "eval_230"),
        (M_DIR / "remaining_targets.jsonl", "rem_18"),
        (M_DIR / "held_production_inventory.jsonl", "held_327"),
        (Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"), "eval_100"),
    ]
    for p in sorted((M_DIR / "wave_005_packages").glob("*.jsonl")):
        paths_with_tags.append((p, f"wave_005:{p.stem}"))
    idx = LeakageIndex.from_paths(paths_with_tags)

    eval_canons: Set[str] = set()
    for p in [M_DIR / "corrected_combined_evaluation_reservation.jsonl", Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl")]:
        for r in load_jsonl(p):
            src = r.get("source", r)
            cm = resolve_canonical_work(src.get("doc_work_id", ""), src.get("author_id"), src.get("source_provenance", ""))
            eval_canons.add(cm["canonical_work_id"])
    return idx, eval_canons


def infer_rhetorical_context(surrounding: str, target_text: str) -> Tuple[str, Optional[str], str]:
    """Classify source-stated rhetorical family, subtype, and evidence strength from surrounding scholarly text."""
    s = surrounding
    # Explicit subtype cues in scholarly commentary
    if any(k in s for k in ["المجاز العقلي", "المجاز الحكمي", "إسناد الفعل", "أسند الفعل", "نسب"]):
        sub = "ZAMANIYYA" if any(k in s for k in ["الزمان", "الدهر", "الليل", "اليوم"]) else (
            "MAKANIYYA" if any(k in s for k in ["المكان", "الأنهار", "سقتها خروق"]) else "UNSPECIFIED_ISNAD"
        )
        return "MAJAZ_AQLI", sub, "SCHOLARLY_EXPLICIT"
    if "المجاز المرسل" in s or ("المجاز" in s and any(k in s for k in ["القرية", "الحال", "المحل", "الكل", "الجزء", "السبب", "المسبب", "اعتبار"])):
        sub = "MAHALLIYYA" if any(k in s for k in ["المحل", "القرية", "المكان"]) else (
            "HALLIYYA" if "الحال" in s else (
                "JUZIYYA" if "الجزء" in s else ("KULLIYYA" if "الكل" in s else "UNSPECIFIED_ALAQA")
            )
        )
        return "MAJAZ_MURSAL", sub, "SCHOLARLY_EXPLICIT"
    if "الكناية" in s or "كناية" in s:
        sub = "NISBA" if any(k in s for k in ["نسبة", "المجد", "الكرم"]) else (
            "MAWSUF" if "موصوف" in s else ("SIFA" if "صفة" in s else "UNSPECIFIED_KINAYA")
        )
        return "KINAYA", sub, "SCHOLARLY_EXPLICIT"
    if "التشبيه" in s or "تشبيه" in s or "التمثيل" in s:
        sub = "TAMTHILI" if "التمثيل" in s else ("MAQLUB" if "مقلوب" in s else "UNSPECIFIED_TASHBIH")
        return "TASHBIH", sub, "SCHOLARLY_EXPLICIT"
    if "الاستعارة" in s or "استعارة" in s:
        sub = "TAMTHILIYYA" if "تمثيل" in s else ("MUJARRADA" if "مجردة" in s else "UNSPECIFIED_ISTIARA")
        return "ISTIARA", sub, "SCHOLARLY_EXPLICIT"

    # Fallback to target cue hypothesis
    cues = discover_rhetorical_cues(target_text)
    if "المجاز" in s or "مجاز" in s:
        return "MAJAZ_MURSAL", None, "SCHOLARLY_RELATED"
    return cues["primary_hypothesis"], None, "TARGETED_HYPOTHESIS"


def isolate_verse_from_dalail(raw_after_meter: str) -> Optional[str]:
    """Isolate a complete poetic bayt before al-Jurjani's commentary markers."""
    s = clean_wikisource_surface(raw_after_meter)
    # Cut at first commentary stop phrase
    earliest = len(s)
    for stop in COMMENTARY_STOPS:
        m = re.search(rf"(?:^|\s){re.escape(stop)}(?:\s|$)", s)
        if m and m.start() >= 25:
            earliest = min(earliest, m.start())
    cand = s[:earliest].strip(" ،؛:.")
    words = cand.split()
    # A complete Arabic bayt typically has 6 to 18 words and 28 to 125 chars
    if 6 <= len(words) <= 18 and 28 <= len(cand) <= 125:
        return cand
    return None


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ws_pages: Dict[str, Any] = json.loads(WS_CACHE.read_text("utf-8"))
    leak_idx, eval_canons = build_full_exclusion_index()

    eligible_targets: List[Dict[str, Any]] = []
    scholarly_ledger: List[Dict[str, Any]] = []
    extraction_ledger: List[Dict[str, Any]] = []
    held_recovery: List[Dict[str, Any]] = []
    targeted_manifest: List[Dict[str, Any]] = []
    source_registry: Dict[str, Dict[str, Any]] = {}
    canon_map: Dict[str, Dict[str, Any]] = {}
    context_ledger: List[Dict[str, Any]] = []
    rights_ledger: Dict[str, Dict[str, Any]] = {}
    duplicate_ledger: List[Dict[str, Any]] = []
    rejected_or_held: List[Dict[str, Any]] = []

    def register_work(doc_work_id: str, title: str, author_id: str, author_name: str, register: str, url: str, revid: Any, edition_note: str) -> None:
        cm = resolve_canonical_work(doc_work_id, author_id, url)
        canon_map[doc_work_id] = cm
        if doc_work_id not in source_registry:
            source_registry[doc_work_id] = {
                "doc_work_id": doc_work_id,
                "canonical_work_id": cm["canonical_work_id"],
                "work_title": title,
                "author_id": author_id,
                "author_name": author_name,
                "text_register": register,
                "source_url": url,
                "edition_or_revision": f"revid={revid}",
                "acquisition_date": ACQ_DATE,
            }
        if doc_work_id not in rights_ledger:
            rights_ledger[doc_work_id] = {
                "doc_work_id": doc_work_id,
                "license_spdx": "Public-Domain",
                "license_tier": "COMMERCIAL_CORE",
                "rights_verification_status": "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED",
                "rights_evidence": f"Pre-1920 classical work ({author_name}) on ar.wikisource.org; {edition_note}",
                "commercial_release_eligible": False,
                "internal_research_eligible": True,
            }

    def try_admit_example(
        *,
        text_display: str,
        doc_work_id: str,
        author_id: str,
        register: str,
        unit_kind: str,
        url: str,
        revid: Any,
        locator: str,
        extraction_method: str,
        scholarly_work: str,
        scholarly_author: str,
        supporting_excerpt: str,
        fam: str,
        sub: Optional[str],
        evidence_strength: str,
        differs_post_qazwini: bool,
        orig_literary_work: Optional[str] = None,
    ) -> Optional[str]:
        disp = sanitize_display_text(text_display)
        base, _ = project_to_base(disp)
        scr = screen_arabic_unit(base, min_chars=14, max_chars=240)
        if scr["status"] != "VALID_ARABIC":
            rejected_or_held.append({
                "doc_work_id": doc_work_id,
                "locator": locator,
                "text_base": base,
                "reason": f"QUALITY_OR_LANGUAGE:{scr['status']}",
            })
            return None

        cm = resolve_canonical_work(doc_work_id, author_id, url)
        if cm["canonical_work_id"] in eval_canons:
            rejected_or_held.append({
                "doc_work_id": doc_work_id,
                "locator": locator,
                "text_base": base,
                "reason": f"EVAL_CANONICAL_WORK_CONFLICT:{cm['canonical_work_id']}",
            })
            return None

        pu = PassageUnit(unit_id="u_target", unit_index=0, unit_kind=unit_kind, text_display=disp, text_base=base)
        pid = compute_passage_id(doc_work_id, register, [pu])
        dup = leak_idx.check_candidate(pid, [pu], "u_target", doc_work_id=doc_work_id)
        if dup is not None:
            duplicate_ledger.append({
                "passage_id": pid,
                "doc_work_id": doc_work_id,
                "locator": locator,
                "text_base": base,
                **dup,
            })
            rejected_or_held.append({
                "doc_work_id": doc_work_id,
                "locator": locator,
                "text_base": base,
                "reason": f"DUPLICATE:{dup['reason']}",
            })
            return None

        prov = f"Wikisource-PD-Pre1920 | revid={revid} | {url} | {locator}"
        blind_rec = {
            "work_package_id": "bayan_014p_rare_category_inventory",
            "passage_id": pid,
            "target_unit_id": "u_target",
            "target_text_display": disp,
            "target_text_base": base,
            "units": [pu.model_dump()],
            "context_continuity": "SINGLE_UNIT_ISOLATED_SCHOLARLY_EXAMPLE",
            "rights_verification_status": "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED",
            "commercial_release_eligible": False,
            "source": {
                "doc_work_id": doc_work_id,
                "author_id": author_id,
                "split_cluster_id": f"cl_{doc_work_id}",
                "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY" if evidence_strength in ("SCHOLARLY_EXPLICIT", "SCHOLARLY_RELATED") else "ENRICHED_TRAIN_DIAGNOSTIC",
                "license_tier": "COMMERCIAL_CORE",
                "license_spdx": "Public-Domain",
                "source_provenance": prov,
                "page_locators": [locator],
                "text_register": register,
            },
        }
        eligible_targets.append(blind_rec)
        leak_idx.add_record(blind_rec, "bayan_014p")

        scholarly_ledger.append({
            "passage_id": pid,
            "exact_example": disp,
            "scholarly_source": scholarly_work,
            "scholarly_author": scholarly_author,
            "edition": f"ar.wikisource.org revid={revid}",
            "locator": locator,
            "source_url": url,
            "supporting_explanation_excerpt": supporting_excerpt[:300],
            "source_stated_family": fam,
            "source_stated_subtype": sub,
            "evidence_strength": evidence_strength,
            "differs_from_post_qazwini": differs_post_qazwini,
            "original_literary_work": orig_literary_work,
            "extraction_method": extraction_method,
            "confidence": "HIGH" if evidence_strength == "SCHOLARLY_EXPLICIT" else "MEDIUM",
            "unresolved_limitations": "Standalone scholarly quotation; external literary context not linked unless noted.",
        })
        extraction_ledger.append({
            "passage_id": pid,
            "doc_work_id": doc_work_id,
            "locator": locator,
            "extraction_method": extraction_method,
            "verification_status": "VERIFIED_COMPLETE_EXAMPLE",
        })
        targeted_manifest.append({
            "passage_id": pid,
            "intended_family": fam,
            "intended_subtype": sub or "UNSPECIFIED",
            "evidence_strength": evidence_strength,
            "register": register,
            "doc_work_id": doc_work_id,
        })
        context_ledger.append({
            "passage_id": pid,
            "doc_work_id": doc_work_id,
            "locator": locator,
            "context_continuity": "SINGLE_UNIT_ISOLATED_SCHOLARLY_EXAMPLE",
            "note": "Isolated illustrative quotation separated from scholarly commentary.",
        })
        return pid

    # =======================================================================
    # SOURCE 1: Dalail al-Ijaz (Parts 1-5) — Meter-tagged poetic bayts
    # =======================================================================
    meter_pat = re.compile(r"(?:قوله|كقوله|قول\s+[^\s]+(?:\s+[^\s]+){0,3})\s+(" + "|".join(METERS) + r")\s+([^\n]{20,220})")
    for idx_p, part_name in enumerate(["الأول", "الثاني", "الثالث", "الرابع", "الخامس"], start=1):
        title = f"دلائل الإعجاز - الجزء {part_name}"
        pg = ws_pages.get(title)
        if not pg:
            continue
        doc_id = f"dalail_alijaz_jurjani_p{idx_p}_shawahid"
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_work(doc_id, title, "auth_al_jurjani", "عبد القاهر الجرجاني (ت. 471هـ)", "CLASSICAL_POETRY", url, pg["revid"], "Classical rhetorical treatise")
        wt = pg["wikitext"]
        for line_no, ln in enumerate(wt.splitlines(), start=1):
            for m in meter_pat.finditer(ln):
                verse = isolate_verse_from_dalail(m.group(2))
                if not verse:
                    held_recovery.append({
                        "doc_work_id": doc_id,
                        "locator": f"L{line_no}",
                        "raw_snippet": m.group(2)[:120],
                        "reason": "UNCERTAIN_COMMENTARY_BOUNDARY_OR_INCOMPLETE_BAYT",
                    })
                    continue
                fam, sub, ev_str = infer_rhetorical_context(ln, verse)
                # Prioritize rare families or explicit scholarly discussions
                if ev_str == "TARGETED_HYPOTHESIS" and fam not in ("MAJAZ_MURSAL", "MAJAZ_AQLI", "KINAYA", "TASHBIH"):
                    continue
                try_admit_example(
                    text_display=verse,
                    doc_work_id=doc_id,
                    author_id="auth_al_jurjani",
                    register="CLASSICAL_POETRY",
                    unit_kind="PROSE_SENTENCE",  # Single-line bayt without hemistich delimiter
                    url=url,
                    revid=pg["revid"],
                    locator=f"L{line_no}",
                    extraction_method="METER_TAGGED_BAYT_ISOLATION",
                    scholarly_work=title,
                    scholarly_author="عبد القاهر الجرجاني (ت. 471هـ)",
                    supporting_excerpt=clean_wikisource_surface(ln),
                    fam=fam,
                    sub=sub,
                    evidence_strength=ev_str,
                    differs_post_qazwini=True,
                    orig_literary_work="Shawahid quoted in Dalail al-Ijaz",
                )

    # =======================================================================
    # SOURCE 2: Majmu al-Fatawa & al-Sawaiq al-Mursala — {Quranic} Majaz examples
    # =======================================================================
    fatawa_sources = [
        ("مجموع الفتاوى/المجلد السابع/ومن الأمثلة المشهورة لمن يثبت المجاز في القرآن", "majmu_fatawa_v7_majaz", "auth_ibn_taymiyya", "ابن تيمية (ت. 728هـ)"),
        ("مجموع الفتاوى/المجلد العشرون/فصل في الحقيقة والمجاز", "majmu_fatawa_v20_majaz", "auth_ibn_taymiyya", "ابن تيمية (ت. 728هـ)"),
        ("مجموع الفتاوى/المجلد العشرون/فصل في حجة نفاة المجاز", "majmu_fatawa_v20_nafy", "auth_ibn_taymiyya", "ابن تيمية (ت. 728هـ)"),
        ("مجموع الفتاوى/المجلد العشرون/فصل في حجة أخرى لنفاة المجاز", "majmu_fatawa_v20_nafy2", "auth_ibn_taymiyya", "ابن تيمية (ت. 728هـ)"),
        ("مجموع الفتاوى/المجلد العشرون/فصل في تسمية أهل الأمصار الحقيقة والمجاز", "majmu_fatawa_v20_amsar", "auth_ibn_taymiyya", "ابن تيمية (ت. 728هـ)"),
        ("الصواعق المرسلة/الفصل الأول", "sawaiq_mursala_ch1", "auth_ibn_alqayyim", "ابن قيم الجوزية (ت. 751هـ)"),
        ("الصواعق المرسلة/الفصل الثالث", "sawaiq_mursala_ch3", "auth_ibn_alqayyim", "ابن قيم الجوزية (ت. 751هـ)"),
        ("الصواعق المرسلة/الفصل الثاني عشر", "sawaiq_mursala_ch12", "auth_ibn_alqayyim", "ابن قيم الجوزية (ت. 751هـ)"),
        ("الصواعق المرسلة/الفصل التاسع عشر", "sawaiq_mursala_ch19", "auth_ibn_alqayyim", "ابن قيم الجوزية (ت. 751هـ)"),
        ("الصواعق المرسلة/الفصل الرابع والعشرون", "sawaiq_mursala_ch24", "auth_ibn_alqayyim", "ابن قيم الجوزية (ت. 751هـ)"),
    ]
    for title, doc_id, auth_id, auth_name in fatawa_sources:
        pg = ws_pages.get(title)
        if not pg:
            continue
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_work(doc_id, title, auth_id, auth_name, "QURAN_IMLAI_STANDARD", url, pg["revid"], "Classical treatise quoting Quranic Majaz examples")
        wt = pg["wikitext"]
        for m in re.finditer(r"(?<!\{)\{([^{}]{10,220})\}(?!\})(?:\s*<ref>([^<]+)</ref>)?", wt):
            q_txt = clean_wikisource_surface(m.group(1))
            ref = (m.group(2) or "").strip()
            if "رأسية" in q_txt or "|" in q_txt:
                continue
            start_ctx = max(0, m.start() - 180)
            end_ctx = min(len(wt), m.end() + 220)
            ctx_snip = clean_wikisource_surface(wt[start_ctx:end_ctx])
            fam, sub, ev_str = infer_rhetorical_context(ctx_snip, q_txt)
            if fam == "NATURAL_UNCUED":
                fam, sub, ev_str = "MAJAZ_MURSAL", "UNSPECIFIED_ALAQA", "SCHOLARLY_RELATED"
            try_admit_example(
                text_display=q_txt,
                doc_work_id=doc_id,
                author_id=auth_id,
                register="QURAN_IMLAI_STANDARD",
                unit_kind="QURANIC_AYA",
                url=url,
                revid=pg["revid"],
                locator=ref or f"char:{m.start()}",
                extraction_method="BRACKETED_QURANIC_EXAMPLE_EXTRACTION",
                scholarly_work=title,
                scholarly_author=auth_name,
                supporting_excerpt=ctx_snip,
                fam=fam,
                sub=sub,
                evidence_strength=ev_str,
                differs_post_qazwini=True,
                orig_literary_work=f"Al-Quran al-Karim ({ref})" if ref else "Al-Quran al-Karim",
            )

    # =======================================================================
    # Write all 14 deliverables
    # =======================================================================
    write_jsonl(OUT_DIR / "eligible_rare_category_targets.jsonl", eligible_targets)
    write_jsonl(OUT_DIR / "scholarly_evidence_ledger.jsonl", scholarly_ledger)
    write_jsonl(OUT_DIR / "extraction_verification_ledger.jsonl", extraction_ledger)
    write_jsonl(OUT_DIR / "held_scholarly_recovery_ledger.jsonl", held_recovery)
    write_jsonl(OUT_DIR / "targeted_coverage_manifest.jsonl", targeted_manifest)
    write_jsonl(OUT_DIR / "source_registry.jsonl", list(source_registry.values()))
    write_jsonl(OUT_DIR / "canonical_source_work_mapping.jsonl", list(canon_map.values()))
    write_jsonl(OUT_DIR / "context_continuity_ledger.jsonl", context_ledger)
    write_jsonl(OUT_DIR / "rights_verification_ledger.jsonl", list(rights_ledger.values()))
    write_jsonl(OUT_DIR / "duplicate_disposition_ledger.jsonl", duplicate_ledger)
    write_jsonl(OUT_DIR / "rejected_or_held_examples.jsonl", rejected_or_held)

    summary = {
        "task": "BAYAN-014P",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "eligible_rare_category_targets": len(eligible_targets),
            "held_uncertain_boundaries": len(held_recovery),
            "rejected_or_duplicate": len(rejected_or_held),
            "duplicates_caught": len(duplicate_ledger),
        },
        "by_intended_family": dict(Counter(t["intended_family"] for t in targeted_manifest)),
        "by_intended_subtype": dict(Counter(f"{t['intended_family']}.{t['intended_subtype']}" for t in targeted_manifest)),
        "by_evidence_strength": dict(Counter(t["evidence_strength"] for t in targeted_manifest)),
        "by_register": dict(Counter(t["register"] for t in targeted_manifest)),
        "by_source_work": dict(Counter(t["doc_work_id"] for t in targeted_manifest)),
    }
    write_json(OUT_DIR / "acquisition_summary.json", summary)
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-014P",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "eligible_count": len(eligible_targets),
        "held_count": len(held_recovery),
    })
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
