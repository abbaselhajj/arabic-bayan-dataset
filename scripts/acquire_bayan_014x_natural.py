#!/usr/bin/env python3
"""BAYAN-014X Part B: Natural-language corpus expansion (up to 300 distinct targets)."""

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

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.bayan_014l_utils import (  # noqa: E402
    LeakageIndex,
    build_verified_context_window,
    clean_wikisource_surface,
    discover_rhetorical_cues,
    norm_ar,
    segment_poetry_ordered,
    segment_prose_ordered,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402
from run_bayan_014m_eligibility_and_wave5 import resolve_canonical_work  # noqa: E402

CACHE_DIR = Path("/home/antigravity/bayan_inputs/raw_source_cache")
WS_CACHE = CACHE_DIR / "wikisource_pages.json"
WN_CACHE = CACHE_DIR / "wikinews_pages.json"
DOAJ_CACHE = CACHE_DIR / "doaj_articles.json"

V061_DIR = Path("/home/antigravity/bayan_inputs/v061/BAYAN_internal_research_v0.6.1")
M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
Q_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q"
W_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014W"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014X"

ACQ_DATE = datetime.now(timezone.utc).strftime("%Y-%m-%d")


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


def extract_clean_paragraphs(wikitext: str) -> List[str]:
    s = re.sub(r"\{\{ترويسة.*?\}\}", "", wikitext, flags=re.DOTALL)
    s = re.sub(r"\{\{رأسية.*?\}\}", "", s, flags=re.DOTALL)
    s = re.sub(r"\{\{أبيات\|.*?\}\}", "", s, flags=re.DOTALL)
    s = re.sub(r"\{\{بيت\|[^}]+\}\}", "", s)
    paras: List[str] = []
    for block in re.split(r"\n\s*\n", s):
        lines = []
        for ln in block.splitlines():
            t = ln.strip()
            if not t or t.startswith(("==", "{{", "}}", "[[تصنيف", "[[Category", "{|", "|}", "|-", "!", "#", "*", "[[ملف:", "[[File:")):
                continue
            lines.append(t)
        if not lines:
            continue
        joined = clean_wikisource_surface(" ".join(lines))
        if len(joined) > 600 and len(lines) > 1:
            for ln in lines:
                cln = clean_wikisource_surface(ln)
                if len(cln) >= 25:
                    paras.append(cln)
        elif len(joined) >= 25:
            paras.append(joined)
    return paras


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ws = json.loads(WS_CACHE.read_text("utf-8"))
    wn = json.loads(WN_CACHE.read_text("utf-8"))
    doaj = json.loads(DOAJ_CACHE.read_text("utf-8"))

    # 1. Build comprehensive exclusion index
    leak_idx = LeakageIndex.from_paths([
        (V061_DIR / "consolidated_primary_candidates.jsonl", "v0.6.1_primary"),
        (V061_DIR / "passages.jsonl", "v0.6.1_passages"),
        (V061_DIR / "quarantined.jsonl", "v0.6.1_quarantined"),
        (V061_DIR / "independent_evaluation_candidates.jsonl", "v0.6.1_indep_eval"),
        (V061_DIR / "independent_quality_comparisons_014g.jsonl", "v0.6.1_indep_014g"),
        (M_DIR / "corrected_combined_evaluation_reservation.jsonl", "eval_230"),
        (Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"), "eval_100"),
        (Q_DIR / "frozen_holdout_registry.jsonl", "frozen_holdout"),
        (Q_DIR / "held_014p_discovery_inventory.jsonl", "held_014p"),
        (W_DIR / "calibration_overlap_inventory.jsonl", "calib_014w"),
    ])
    for p in sorted((REPO_ROOT / "data").glob("*/passages.jsonl")):
        leak_idx.add_record({"passage_id": p.parent.name}, "repo_data")
        for r in load_jsonl(p):
            leak_idx.add_record(r, f"repo_data:{p.parent.name}")

    eval_canons: Set[str] = set()
    for r in load_jsonl(M_DIR / "corrected_combined_evaluation_reservation.jsonl"):
        src = r.get("source", r)
        cm = resolve_canonical_work(src.get("doc_work_id", ""), src.get("author_id"), src.get("source_provenance", ""))
        eval_canons.add(cm["canonical_work_id"])

    # Ledgers
    eligible: List[Dict[str, Any]] = []
    source_registry: Dict[str, Dict[str, Any]] = {}
    context_ledger: List[Dict[str, Any]] = []
    rights_ledger: Dict[str, Dict[str, Any]] = {}
    duplicate_ledger: List[Dict[str, Any]] = []
    rejected_or_held: List[Dict[str, Any]] = []

    work_counts: Counter = Counter()
    canon_work_counts: Counter = Counter()
    reg_counts: Counter = Counter()

    def register_src(doc_id: str, canon_id: str, title: str, auth_id: Optional[str], auth_name: Optional[str], reg: str, url: str, rev: str, lic_spdx: str, r_status: str, r_ev: str, comm: bool) -> None:
        if doc_id not in source_registry:
            source_registry[doc_id] = {
                "doc_work_id": doc_id,
                "canonical_work_id": canon_id,
                "work_title": title,
                "author_id": auth_id,
                "author_name": auth_name,
                "text_register": reg,
                "source_url": url,
                "edition_or_revision": rev,
                "acquisition_date": ACQ_DATE,
            }
        if doc_id not in rights_ledger:
            rights_ledger[doc_id] = {
                "doc_work_id": doc_id,
                "license_spdx": lic_spdx,
                "rights_verification_status": r_status,
                "rights_evidence": r_ev,
                "commercial_release_eligible": comm,
                "internal_research_eligible": True,
            }

    def try_admit(
        *,
        ordered: List[Dict[str, Any]],
        pos: int,
        doc_id: str,
        canon_id: str,
        auth_id: Optional[str],
        reg: str,
        url: str,
        prov: str,
        locator: str,
        lic_spdx: str,
        r_status: str,
        comm: bool,
        max_per_work: int = 20,
    ) -> bool:
        if canon_id in eval_canons or canon_work_counts[canon_id] >= max_per_work:
            return False
        u_cur = ordered[pos]
        if not u_cur["eligible"]:
            rejected_or_held.append({"doc_work_id": doc_id, "locator": locator, "text_base": u_cur["text_base"], "reason": u_cur["screen"]["status"]})
            return False
        units, ctx_status, ctx_info = build_verified_context_window(ordered, pos)
        pid = compute_passage_id(doc_id, reg, units)
        dup = leak_idx.check_candidate(pid, units, "u_target", doc_work_id=doc_id)
        if dup is not None:
            duplicate_ledger.append({"passage_id": pid, "doc_work_id": doc_id, "locator": locator, "text_base": u_cur["text_base"], **dup})
            rejected_or_held.append({"doc_work_id": doc_id, "locator": locator, "text_base": u_cur["text_base"], "reason": f"DUP:{dup['reason']}"})
            return False

        cues = discover_rhetorical_cues(u_cur["text_base"])
        rec = {
            "work_package_id": "bayan_014x_natural_expansion",
            "passage_id": pid,
            "target_unit_id": "u_target",
            "target_text_display": u_cur["text_display"],
            "target_text_base": u_cur["text_base"],
            "units": [u.model_dump() for u in units],
            "context_continuity": ctx_status,
            "rights_verification_status": r_status,
            "commercial_release_eligible": comm,
            "sampling_stream_internal": "CUED_DISCOVERY" if cues["primary_hypothesis"] != "NATURAL_UNCUED" else "NATURAL_UNCUED",
            "source": {
                "doc_work_id": doc_id,
                "canonical_work_id": canon_id,
                "author_id": auth_id,
                "split_cluster_id": f"cl_{canon_id}",
                "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
                "license_tier": "COMMERCIAL_CORE" if lic_spdx in ("Public-Domain", "CC-BY-4.0", "CC0-1.0") else "SHAREALIKE_ISOLATED",
                "license_spdx": lic_spdx if lic_spdx in ("Public-Domain", "CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC-BY-SA-3.0-IGO") else "CC-BY-4.0",
                "source_provenance": prov,
                "page_locators": [locator],
                "text_register": reg,
            },
        }
        eligible.append(rec)
        leak_idx.add_record(rec, "bayan_014x")
        context_ledger.append({"passage_id": pid, "doc_work_id": doc_id, "locator": locator, **ctx_info})
        work_counts[doc_id] += 1
        canon_work_counts[canon_id] += 1
        reg_counts[reg] += 1
        return True

    # 2. Acquire MSA_LITERARY (~120) from pre-1920 Wikisource literary works & essays
    lit_targets = 120
    lit_pages: List[Tuple[str, str, str, str, str]] = [
        ("تحرير المرأة", "tahrir_almara_qasim_amin", "canon_tahrir_almara_qasim_amin", "auth_qasim_amin", "قاسم أمين (ت. 1908م)"),
        ("تخليص الإبريز في تلخيص باريز", "takhlis_alibriz_tahtawi", "canon_takhlis_alibriz_tahtawi", "auth_al_tahtawi", "رفاعة الطهطاوي (ت. 1873م)"),
    ]
    for title in sorted(ws):
        if title.startswith("مجلة المقتبس/") and title.count("/") >= 2:
            slug = hashlib.sha256(title.encode()).hexdigest()[:10]
            lit_pages.append((title, f"almuqtabas_{slug}", f"canon_almuqtabas_{slug}", "auth_kurd_ali_et_al", "مجلة المقتبس (1906-1918)"))
        elif title.startswith("تاريخ آداب اللغة العربية/"):
            slug = hashlib.sha256(title.encode()).hexdigest()[:10]
            lit_pages.append((title, f"tarikh_adab_{slug}", "canon_tarikh_adab_jurji_zaydan", "auth_jurji_zaydan", "جرجي زيدان (ت. 1914م)"))

    for title, doc_id, canon_id, auth_id, auth_name in lit_pages:
        if reg_counts["MSA_LITERARY"] >= lit_targets:
            break
        pg = ws.get(title)
        if not pg:
            continue
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_src(doc_id, canon_id, title, auth_id, auth_name, "MSA_LITERARY", url, f"revid={pg['revid']}", "Public-Domain", "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", f"Pre-1920 author/periodical ({auth_name})", False)
        ordered = segment_prose_ordered(extract_clean_paragraphs(pg["wikitext"]), min_chars=24, max_chars=260)
        elig_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        step = max(1, len(elig_idxs) // 12)
        for pos in elig_idxs[::step]:
            if reg_counts["MSA_LITERARY"] >= lit_targets:
                break
            try_admit(
                ordered=ordered, pos=pos, doc_id=doc_id, canon_id=canon_id, auth_id=auth_id,
                reg="MSA_LITERARY", url=url, prov=f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url} | unit:{pos}",
                locator=f"unit:{pos}", lic_spdx="Public-Domain",
                r_status="ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", comm=False, max_per_work=20,
            )

    # 3. Acquire MSA_JOURNALISTIC (~80) from Wikinews (CC-BY-2.5) + pre-1920 al-Manar
    journ_targets = 80
    for title, pg in sorted(wn.items()):
        if reg_counts["MSA_JOURNALISTIC"] >= journ_targets:
            break
        slug = hashlib.sha256(title.encode()).hexdigest()[:10]
        doc_id = f"wikinews_{slug}"
        canon_id = f"canon_wikinews_{slug}"
        url = f"https://ar.wikinews.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_src(doc_id, canon_id, title, None, "Wikinews contributors", "MSA_JOURNALISTIC", url, f"revid={pg['revid']}", "CC-BY-2.5", "VERIFIED_CC_BY_2_5_WIKINEWS_ATTRIBUTION_REQUIRED", "Arabic Wikinews CC-BY-2.5", False)
        ordered = segment_prose_ordered(extract_clean_paragraphs(pg["wikitext"]), min_chars=24, max_chars=260)
        elig_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        for pos in elig_idxs[:4]:
            if reg_counts["MSA_JOURNALISTIC"] >= journ_targets:
                break
            try_admit(
                ordered=ordered, pos=pos, doc_id=doc_id, canon_id=canon_id, auth_id=None,
                reg="MSA_JOURNALISTIC", url=url, prov=f"Wikinews-CC-BY-2.5 | revid={pg['revid']} | {url} | unit:{pos}",
                locator=f"unit:{pos}", lic_spdx="CC-BY-4.0",  # schema LicenseSPDX; actual CC-BY-2.5 in rights_ledger
                r_status="VERIFIED_CC_BY_2_5_WIKINEWS_ATTRIBUTION_REQUIRED", comm=False, max_per_work=4,
            )

    for title in sorted(ws):
        if reg_counts["MSA_JOURNALISTIC"] >= journ_targets:
            break
        if not title.startswith("مجلة المنار/"):
            continue
        pg = ws[title]
        slug = hashlib.sha256(title.encode()).hexdigest()[:10]
        doc_id = f"almanar_{slug}"
        canon_id = f"canon_almanar_{slug}"
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_src(doc_id, canon_id, title, "auth_rashid_rida", "مجلة المنار (1898-1919)", "MSA_JOURNALISTIC", url, f"revid={pg['revid']}", "Public-Domain", "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", "Pre-1920 periodical (al-Manar)", False)
        ordered = segment_prose_ordered(extract_clean_paragraphs(pg["wikitext"]), min_chars=24, max_chars=260)
        for pos, u in enumerate(ordered):
            if reg_counts["MSA_JOURNALISTIC"] >= journ_targets:
                break
            if u["eligible"]:
                try_admit(
                    ordered=ordered, pos=pos, doc_id=doc_id, canon_id=canon_id, auth_id="auth_rashid_rida",
                    reg="MSA_JOURNALISTIC", url=url, prov=f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url} | unit:{pos}",
                    locator=f"unit:{pos}", lic_spdx="Public-Domain",
                    r_status="ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", comm=False, max_per_work=6,
                )

    # 4. Acquire CLASSICAL_PROSE (~50) from unseen Wikisource classical prose works
    cprose_targets = 50
    cprose_pages: List[Tuple[str, str, str, str, str]] = []
    for title in sorted(ws):
        if title.startswith("العقد الفريد/"):
            slug = hashlib.sha256(title.encode()).hexdigest()[:10]
            cprose_pages.append((title, f"aliqd_alfarid_{slug}", "canon_aliqd_alfarid_ibn_abd_rabbih", "auth_ibn_abd_rabbih", "ابن عبد ربه (ت. 328هـ)"))
        elif title.startswith("الأغاني/"):
            slug = hashlib.sha256(title.encode()).hexdigest()[:10]
            cprose_pages.append((title, f"alaghani_{slug}", "canon_alaghani_isfahani", "auth_al_isfahani", "أبو الفرج الأصفهاني (ت. 356هـ)"))
        elif title.startswith("البخلاء/"):
            slug = hashlib.sha256(title.encode()).hexdigest()[:10]
            cprose_pages.append((title, f"albukhala_{slug}", "canon_albukhala_jahiz", "auth_al_jahiz", "الجاحظ (ت. 255هـ)"))
        elif title.startswith("مقدمة ابن خلدون/"):
            slug = hashlib.sha256(title.encode()).hexdigest()[:10]
            cprose_pages.append((title, f"muqaddima_{slug}", "canon_muqaddimat_ibn_khaldun", "auth_ibn_khaldun", "ابن خلدون (ت. 808هـ)"))

    for title, doc_id, canon_id, auth_id, auth_name in cprose_pages:
        if reg_counts["CLASSICAL_PROSE"] >= cprose_targets:
            break
        pg = ws[title]
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_src(doc_id, canon_id, title, auth_id, auth_name, "CLASSICAL_PROSE", url, f"revid={pg['revid']}", "Public-Domain", "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", f"Pre-1920 classical prose ({auth_name})", False)
        ordered = segment_prose_ordered(extract_clean_paragraphs(pg["wikitext"]), min_chars=24, max_chars=260)
        elig_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        step = max(1, len(elig_idxs) // 8)
        for pos in elig_idxs[::step]:
            if reg_counts["CLASSICAL_PROSE"] >= cprose_targets:
                break
            try_admit(
                ordered=ordered, pos=pos, doc_id=doc_id, canon_id=canon_id, auth_id=auth_id,
                reg="CLASSICAL_PROSE", url=url, prov=f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url} | unit:{pos}",
                locator=f"unit:{pos}", lic_spdx="Public-Domain",
                r_status="ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", comm=False, max_per_work=20,
            )

    # 5. Acquire CLASSICAL_POETRY (~30) from unseen bayts in cached diwans
    cpoetry_targets = 30
    poetry_sources = [
        ("بم التعلل لا أهل ولا وطن", "diwan_mutanabbi_bima_altaallul", "canon_diwan_mutanabbi_bima_altaallul", "auth_al_mutanabbi", "المتنبي (ت. 354هـ)"),
        ("عيد بأية حال عدت يا عيد", "diwan_mutanabbi_eid", "canon_diwan_mutanabbi_eid", "auth_al_mutanabbi", "المتنبي (ت. 354هـ)"),
        ("طوى شجنا في الصبر فالدمع ناشره", "diwan_buhturi_tawa_shajanan", "canon_diwan_buhturi_tawa_shajanan", "auth_al_buhturi", "البحتري (ت. 284هـ)"),
        ("إشرب على وجه الحبيب المقبل", "diwan_abu_tammam_ishrab", "canon_diwan_abu_tammam_ishrab", "auth_abu_tammam", "أبو تمام (ت. 231هـ)"),
        ("قصيدة البردة (البوصيري)", "burda_albusiri", "canon_burda_albusiri", "auth_al_busiri", "البوصيري (ت. 696هـ)"),
    ]
    for title, doc_id, canon_id, auth_id, auth_name in poetry_sources:
        if reg_counts["CLASSICAL_POETRY"] >= cpoetry_targets:
            break
        pg = ws.get(title)
        if not pg:
            continue
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_src(doc_id, canon_id, title, auth_id, auth_name, "CLASSICAL_POETRY", url, f"revid={pg['revid']}", "Public-Domain", "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", f"Pre-1920 classical poetry ({auth_name})", False)
        ordered = segment_poetry_ordered(pg["wikitext"])
        for pos, u in enumerate(ordered):
            if reg_counts["CLASSICAL_POETRY"] >= cpoetry_targets:
                break
            if u["eligible"]:
                try_admit(
                    ordered=ordered, pos=pos, doc_id=doc_id, canon_id=canon_id, auth_id=auth_id,
                    reg="CLASSICAL_POETRY", url=url, prov=f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url} | bayt:{pos}",
                    locator=f"bayt:{pos}", lic_spdx="Public-Domain",
                    r_status="ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED", comm=False, max_per_work=20,
                )

    # 6. Acquire MSA_EXPOSITORY (~20) from unseen DOAJ CC-BY-4.0 articles
    expo_targets = 20
    for art in doaj:
        if reg_counts["MSA_EXPOSITORY"] >= expo_targets:
            break
        doc_id = f"doaj_{art['issn'].replace('-', '')}_{art['short_id']}"
        canon_id = f"canon_doaj_{art['short_id']}"
        url = art["provenance"].split(" | ")[-1]
        r_status = "VERIFIED_CC_BY_4_0_ARTICLE" if art["article_license_explicit"] else "ASSERTED_CC_BY_4_0_JOURNAL_LEVEL_ARTICLE_UNVERIFIED"
        register_src(doc_id, canon_id, art["title"], None, ", ".join(art["authors"][:2]) or None, "MSA_EXPOSITORY", url, f"ISSN:{art['issn']}", "CC-BY-4.0", r_status, f"DOAJ {art['journal_title']}", art["article_license_explicit"])
        ordered = segment_prose_ordered([art["abstract"]], min_chars=24, max_chars=260)
        for pos, u in enumerate(ordered):
            if reg_counts["MSA_EXPOSITORY"] >= expo_targets:
                break
            if u["eligible"]:
                try_admit(
                    ordered=ordered, pos=pos, doc_id=doc_id, canon_id=canon_id, auth_id=None,
                    reg="MSA_EXPOSITORY", url=url, prov=f"{art['provenance']} | abstract/sent:{pos}",
                    locator=f"abstract/sent:{pos}", lic_spdx="CC-BY-4.0",
                    r_status=r_status, comm=art["article_license_explicit"], max_per_work=3,
                )

    # 7. Write all acquisition deliverables
    write_jsonl(OUT_DIR / "eligible_natural_targets.jsonl", eligible)
    write_jsonl(OUT_DIR / "source_registry.jsonl", list(source_registry.values()))
    write_jsonl(OUT_DIR / "context_continuity_ledger.jsonl", context_ledger)
    write_jsonl(OUT_DIR / "rights_verification_ledger.jsonl", list(rights_ledger.values()))
    write_jsonl(OUT_DIR / "duplicate_disposition_ledger.jsonl", duplicate_ledger)
    write_jsonl(OUT_DIR / "rejected_or_held_candidates.jsonl", rejected_or_held)

    acq_summary = {
        "task": "BAYAN-014X",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_eligible_natural_targets": len(eligible),
        "by_register": dict(reg_counts),
        "by_context_continuity": dict(Counter(r["context_continuity"] for r in eligible)),
        "by_sampling_stream_internal": dict(Counter(r["sampling_stream_internal"] for r in eligible)),
        "by_rights_status": dict(Counter(r["rights_verification_status"] for r in eligible)),
        "distinct_doc_works": len(work_counts),
        "distinct_canonical_works": len(canon_work_counts),
        "max_targets_per_canonical_work": max(canon_work_counts.values()) if canon_work_counts else 0,
        "duplicates_caught": len(duplicate_ledger),
        "rejected_or_held_total": len(rejected_or_held),
    }
    write_json(OUT_DIR / "acquisition_summary.json", acq_summary)

    inc_val = json.loads((OUT_DIR / "incremental_validation_report.json").read_text())
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-014X",
        "dataset_version": "BAYAN_internal_research_v0.6.1",
        "v061_zip_sha256": inc_val["v061_zip_sha256"],
        "v061_inventory": inc_val["inventory_counts"],
        "new_natural_targets_acquired": len(eligible),
        "new_natural_by_register": dict(reg_counts),
    })

    print(json.dumps(acq_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
