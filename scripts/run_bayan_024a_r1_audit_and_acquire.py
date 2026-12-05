#!/usr/bin/env python3
"""BAYAN-024A-R1 Step 2: Audit 200 prior candidates & acquire source-diversified R1 pools.

Audits all 200 BAYAN-024A candidates mechanically & source-wise, enforces strict
source-diversity caps (<=15/work, <=25/author, <=2/journalism-article), separates
source_era from text_register, fetches fresh contemporary DOAJ CC-BY + Wikisource +
Wikinews sources with reproducible sampling, and writes:
- pre_acquired_disposition_and_repaired_ledger.jsonl
- staged_candidates_r1.jsonl
- staged_candidates_r1_manifest.json
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import re
import socket
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.bayan_014l_utils import (  # noqa: E402
    clean_wikisource_surface,
    norm_ar,
    screen_arabic_unit,
    segment_prose_ordered,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
PRIOR_CANDS_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A" / "novel_source_verified_candidates.jsonl"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A-R1"
CACHE_DIR_DEFAULT = SCRATCH_DEFAULT / "raw_source_cache_024a_r1"

USER_AGENT = "arabic-bayan-dataset/2.2 (BAYAN-024A-R1; https://github.com/abbaselhajj/arabic-bayan-dataset)"
SEED = 20261205

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get_json(url: str, sleep_s: float = 0.6, retries: int = 4) -> Dict[str, Any]:
    for attempt in range(retries):
        time.sleep(sleep_s * (attempt + 1))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(2.5 * (attempt + 1))
                continue
            if e.code in (400, 404):
                return {}
        except Exception:
            pass
    return {}


def fetch_wiki_pages(api_base: str, titles: List[str], cache: Dict[str, Any]) -> Dict[str, Any]:
    todo = [t for t in titles if t not in cache]
    for i in range(0, len(todo), 15):
        chunk = todo[i : i + 15]
        url = f"{api_base}?" + urllib.parse.urlencode({
            "action": "query",
            "prop": "revisions",
            "rvprop": "ids|content",
            "rvslots": "main",
            "titles": "|".join(chunk),
            "format": "json",
        })
        data = get_json(url, sleep_s=0.7)
        for pinfo in data.get("query", {}).get("pages", {}).values():
            t = pinfo.get("title")
            revs = pinfo.get("revisions") or []
            if t and revs:
                txt = revs[0].get("slots", {}).get("main", {}).get("*", "")
                if txt:
                    cache[t] = {"revid": revs[0].get("revid"), "wikitext": txt}
    return cache


def list_allpages(api_base: str, prefix: str, limit: int = 30, apfrom: str = "") -> List[str]:
    params = {
        "action": "query",
        "list": "allpages",
        "aplimit": limit,
        "apfilterredir": "nonredirects",
        "format": "json",
    }
    if prefix:
        params["apprefix"] = prefix
    if apfrom:
        params["apfrom"] = apfrom
    d = get_json(f"{api_base}?" + urllib.parse.urlencode(params), sleep_s=0.5)
    return [p["title"] for p in d.get("query", {}).get("allpages", [])]


def extract_prose_paragraphs(wikitext: str) -> List[str]:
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


def has_mechanical_defect(text: str) -> Optional[str]:
    if not text or len(text.strip()) < 20:
        return "TOO_SHORT_OR_EMPTY"
    if re.match(r"^[^\s][\u064B-\u065F\u0670]*\u0651", text):
        return "LEADING_SHADDA_TRUNCATED_WORD"
    if re.match(r"^[\u064B-\u065F\u0670،؛\.:\)\]»\"]", text):
        return "LEADING_DIACRITIC_OR_PUNCT"
    if any(tok in text for tok in ("[[", "]]", "{{", "}}", "==")):
        return "WIKI_MARKUP_REMNANT"
    return None


def infer_era_from_candidate(c: Dict[str, Any]) -> str:
    reg = c.get("text_register", "")
    wid = (c.get("doc_work_id") or "").lower()
    if reg == "CLASSICAL_PROSE" or reg == "CLASSICAL_POETRY":
        return "PRE_MODERN_CLASSICAL"
    if any(k in wid for k in ("manfaluti", "gibran", "muqtabas", "manar", "muwaylihi")):
        return "EARLY_20TH_CENTURY_MSA"
    if "wikinews" in wid or "doaj" in wid:
        return "CONTEMPORARY_MSA"
    return "UNKNOWN"


def make_unit_objs(units_text: List[str], unit_kind: str = "PROSE_SENTENCE") -> Optional[List[PassageUnit]]:
    out: List[PassageUnit] = []
    for i, raw in enumerate(units_text):
        td = sanitize_display_text(raw)
        if not td:
            return None
        tb, _ = project_to_base(td)
        out.append(PassageUnit(unit_id=f"u{i}", unit_index=i, unit_kind=unit_kind, text_display=td, text_base=tb))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prior-cands", type=Path, default=PRIOR_CANDS_DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    ap.add_argument("--cache-dir", type=Path, default=CACHE_DIR_DEFAULT)
    args = ap.parse_args()
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)

    # Load exclusion inventory
    excl_pids: Set[str] = set()
    excl_norm_hashes: Set[str] = set()
    for r in load_jsonl(args.out_dir / "exclusion_inventory_text_only.jsonl"):
        if r.get("passage_id"):
            excl_pids.add(r["passage_id"])
        for u in r.get("units") or []:
            if u.get("norm_ar_sha256"):
                excl_norm_hashes.add(u["norm_ar_sha256"])

    # 1. Audit 200 prior candidates
    prior_cands = load_jsonl(args.prior_cands)
    disposition_rows: List[Dict[str, Any]] = []
    retained_pool: List[Dict[str, Any]] = []

    work_counts = Counter()
    author_counts = Counter()
    article_counts = Counter()  # for wikinews / page-level url

    for c in prior_cands:
        cid = c["candidate_input_id"]
        old_pid = c["passage_id"]
        wid = c["doc_work_id"]
        aid = c["author_id"]
        url = (c.get("source_provenance") or {}).get("source_url", "")
        tuid = c["target_unit_id"]
        tunit = next(u for u in c["units"] if u["unit_id"] == tuid)
        td = tunit["text_display"]
        defect = has_mechanical_defect(td)
        era = infer_era_from_candidate(c)

        # Check exclusion inventory
        nh = sha256_str(norm_ar(td))
        if old_pid in excl_pids or nh in excl_norm_hashes:
            disposition_rows.append({
                "old_candidate_input_id": cid,
                "old_passage_id": old_pid,
                "repaired_passage_id": old_pid,
                "doc_work_id": wid,
                "author_id": aid,
                "disposition": "SUPERSEDED_WITH_EVIDENCE",
                "reason": "EXCLUDED_IN_R2_OR_HELD_INVENTORY",
                "source_era": era,
            })
            continue

        if defect:
            disposition_rows.append({
                "old_candidate_input_id": cid,
                "old_passage_id": old_pid,
                "repaired_passage_id": None,
                "doc_work_id": wid,
                "author_id": aid,
                "disposition": "SUPERSEDED_WITH_EVIDENCE",
                "reason": f"MECHANICAL_OR_WITNESS_DEFECT:{defect}",
                "source_era": era,
            })
            continue

        # Enforce diversity caps on retained pool
        is_wn = wid.startswith("wikinews_")
        if is_wn and article_counts[url] >= 2:
            disposition_rows.append({
                "old_candidate_input_id": cid,
                "old_passage_id": old_pid,
                "repaired_passage_id": old_pid,
                "doc_work_id": wid,
                "author_id": aid,
                "disposition": "RESERVED_NOT_SELECTED",
                "reason": "HELD_ARTICLE_CAP_EXCEEDED_MAX_2_PER_ARTICLE",
                "source_era": era,
            })
            continue
        if not is_wn and (work_counts[wid] >= 15 or author_counts[aid] >= 25):
            disposition_rows.append({
                "old_candidate_input_id": cid,
                "old_passage_id": old_pid,
                "repaired_passage_id": old_pid,
                "doc_work_id": wid,
                "author_id": aid,
                "disposition": "RESERVED_NOT_SELECTED",
                "reason": "HELD_SOURCE_DIVERSITY_CAP_EXCEEDED",
                "source_era": era,
            })
            continue

        # Retain!
        work_counts[wid] += 1
        author_counts[aid] += 1
        if is_wn:
            article_counts[url] += 1
        c_copy = dict(c)
        c_copy["source_era"] = era
        c_copy["r1_origin"] = "RETAINED_FROM_024A"
        retained_pool.append(c_copy)
        disposition_rows.append({
            "old_candidate_input_id": cid,
            "old_passage_id": old_pid,
            "repaired_passage_id": old_pid,
            "doc_work_id": wid,
            "author_id": aid,
            "disposition": "RETAINED_VERIFIED",
            "reason": "PASSED_MECHANICAL_AND_DIVERSITY_CAP_AUDIT",
            "source_era": era,
        })

    # 2. Fetch fresh diverse sources (Wikinews, Wikisource, DOAJ CC-BY)
    ws_cache_p = args.cache_dir / "ws_pages.json"
    wn_cache_p = args.cache_dir / "wn_pages.json"
    doaj_cache_p = args.cache_dir / "doaj_articles.json"
    ws_cache: Dict[str, Any] = json.loads(ws_cache_p.read_text("utf-8")) if ws_cache_p.is_file() else {}
    wn_cache: Dict[str, Any] = json.loads(wn_cache_p.read_text("utf-8")) if wn_cache_p.is_file() else {}
    doaj_cache: List[Dict[str, Any]] = json.loads(doaj_cache_p.read_text("utf-8")) if doaj_cache_p.is_file() else []

    # 2a. Wikinews (get diverse articles across multiple alphabet offsets)
    wn_titles: List[str] = []
    for apfrom in ["", "إ", "ا", "ت", "ح", "س", "ع", "ف", "م", "ن"]:
        ts = list_allpages("https://ar.wikinews.org/w/api.php", "", limit=15, apfrom=apfrom)
        for t in ts:
            if not t.startswith(("الصفحة الرئيسية", "بوابة:", "تصنيف:")) and t not in wn_titles:
                wn_titles.append(t)
    wn_cache = fetch_wiki_pages("https://ar.wikinews.org/w/api.php", wn_titles[:90], wn_cache)
    wn_cache_p.write_text(json.dumps(wn_cache, ensure_ascii=False), encoding="utf-8")

    # 2b. Wikisource additional works
    ws_specs = [
        ("دمعة وابتسامة (1914)/", 20, "MSA_LITERARY", "EARLY_20TH_CENTURY_MSA", "gibran_dama_wa_ibtisama", "gibran_khalil_gibran", "دمعة وابتسامة", "جبران خليل جبران"),
        ("الأجنحة المتكسرة/", 20, "MSA_LITERARY", "EARLY_20TH_CENTURY_MSA", "gibran_al_ajniha_al_mutakassira", "gibran_khalil_gibran", "الأجنحة المتكسرة", "جبران خليل جبران"),
        ("مجلة المقتبس/", 25, "MSA_JOURNALISTIC", "EARLY_20TH_CENTURY_MSA", "majallat_al_muqtabas", "muhammad_kurd_ali", "مجلة المقتبس", "محمد كرد علي (محرر)"),
        ("مقدمة ابن خلدون/", 20, "CLASSICAL_PROSE", "PRE_MODERN_CLASSICAL", "ibn_khaldun_muqaddima", "ibn_khaldun", "مقدمة ابن خلدون", "ابن خلدون"),
        ("نهج البلاغة/", 20, "CLASSICAL_PROSE", "PRE_MODERN_CLASSICAL", "nahj_al_balagha", "al_sharif_al_radi_comp", "نهج البلاغة", "الشريف الرضي (جامع)"),
        ("ألف ليلة وليلة/", 10, "CLASSICAL_PROSE", "PRE_MODERN_CLASSICAL", "alf_layla_wa_layla", "anonymous_classical", "ألف ليلة وليلة", "مجهول"),
    ]
    ws_meta: List[Tuple[str, Tuple[Any, ...]]] = []
    for pref, lim, reg, era, wid, aid, wtitle, aname in ws_specs:
        for t in list_allpages("https://ar.wikisource.org/w/api.php", pref, limit=lim):
            if "/" in t:
                ws_meta.append((t, (reg, era, wid, aid, wtitle, aname)))
    ws_cache = fetch_wiki_pages("https://ar.wikisource.org/w/api.php", [t for t, _ in ws_meta], ws_cache)
    ws_cache_p.write_text(json.dumps(ws_cache, ensure_ascii=False), encoding="utf-8")

    # 2c. DOAJ CC-BY contemporary Arabic journals
    if not doaj_cache:
        cc_by_issns = [
            ("1112-7082", "مجلة الخطاب", "MSA_LITERARY"),
            ("2617-9393", "International Journal of Umranic Studies", "MSA_EXPOSITORY"),
            ("2536-9636", "Dirasat fi al-Tufula wa al-Tarbiya", "MSA_EXPOSITORY"),
            ("2974-3117", "مجلة العلوم التجارية والبيئية", "MSA_EXPOSITORY"),
            ("1110-1377", "المجلة العلمية لكلية التجارة أسيوط", "MSA_EXPOSITORY"),
        ]
        for issn, jname, reg in cc_by_issns:
            q = urllib.parse.quote(f'bibjson.journal.issns:"{issn}"')
            d = get_json(f"https://doaj.org/api/search/articles/{q}?pageSize=15&page=1", sleep_s=0.6)
            for res in d.get("results", []):
                bj = res.get("bibjson") or {}
                ab = (bj.get("abstract") or "").strip()
                if len(ab) >= 60:
                    doaj_cache.append({
                        "id": res.get("id"),
                        "issn": issn,
                        "journal_title": jname,
                        "default_register": reg,
                        "title": bj.get("title", ""),
                        "authors": [a.get("name", "") for a in bj.get("author", []) if a.get("name")],
                        "year": bj.get("year"),
                        "abstract": ab,
                        "links": [l.get("url") for l in bj.get("link", []) if l.get("url")],
                    })
        doaj_cache_p.write_text(json.dumps(doaj_cache, ensure_ascii=False), encoding="utf-8")

    # 3. Assemble diversified candidate pool across W01, W02, W03, W05
    seen_pids: Set[str] = set(excl_pids)
    seen_nh: Set[str] = set(excl_norm_hashes)
    for c in retained_pool:
        seen_pids.add(c["passage_id"])
        tu = next(u for u in c["units"] if u["unit_id"] == c["target_unit_id"])
        seen_nh.add(sha256_str(norm_ar(tu["text_display"])))

    final_by_slot: Dict[str, List[Dict[str, Any]]] = {
        "BAYAN-024B-W01": [],  # up to 50 MSA_LITERARY
        "BAYAN-024B-W02": [],  # up to 50 MSA_JOURNALISTIC
        "BAYAN-024B-W03": [],  # up to 25 MSA_EXPOSITORY + 25 CLASSICAL_PROSE
        "BAYAN-024B-W05": [],  # up to 40 pre-acquired stratified prose (10 each) + 10 bounded poetry
    }

    # Seed from retained_pool first (respecting slot register)
    w03_exp, w03_cls = 0, 0
    w05_regs = Counter()
    for c in retained_pool:
        reg = c["text_register"]
        sp = c["stream_pool"]
        if sp == "HARD_NEGATIVE_AND_DIAGNOSTIC" and reg in ("MSA_LITERARY", "MSA_JOURNALISTIC", "CLASSICAL_PROSE") and w05_regs[reg] < 10:
            c["reserved_assignment_id"] = "BAYAN-024B-W05"
            final_by_slot["BAYAN-024B-W05"].append(c)
            w05_regs[reg] += 1
        elif reg == "MSA_LITERARY" and len(final_by_slot["BAYAN-024B-W01"]) < 50:
            c["reserved_assignment_id"] = "BAYAN-024B-W01"
            c["stream_pool"] = "NATURAL_PREVALENCE_BENCHMARK"
            final_by_slot["BAYAN-024B-W01"].append(c)
        elif reg == "MSA_JOURNALISTIC" and len(final_by_slot["BAYAN-024B-W02"]) < 50:
            c["reserved_assignment_id"] = "BAYAN-024B-W02"
            c["stream_pool"] = "NATURAL_PREVALENCE_BENCHMARK"
            final_by_slot["BAYAN-024B-W02"].append(c)
        elif reg == "CLASSICAL_PROSE" and w03_cls < 25:
            c["reserved_assignment_id"] = "BAYAN-024B-W03"
            c["stream_pool"] = "NATURAL_PREVALENCE_BENCHMARK"
            final_by_slot["BAYAN-024B-W03"].append(c)
            w03_cls += 1

    new_idx = 0

    def try_add_fresh(
        slot: str,
        *,
        stream_pool: str,
        reg: str,
        era: str,
        wid: str,
        aid: str,
        wtitle: str,
        aname: str,
        url: str,
        revid: Any,
        lic: str,
        ed_note: str,
        units_text: List[str],
        t_idx: int,
        is_journalism_article: bool = False,
    ) -> bool:
        nonlocal new_idx
        if is_journalism_article and article_counts[url] >= 2:
            return False
        if not is_journalism_article and (work_counts[wid] >= 15 or author_counts[aid] >= 25):
            return False
        td = units_text[t_idx]
        if has_mechanical_defect(td):
            return False
        scr = screen_arabic_unit(td, min_chars=22, max_chars=280)
        if scr["status"] != "VALID_ARABIC":
            return False
        nh = sha256_str(norm_ar(td))
        if nh in seen_nh:
            return False
        pus = make_unit_objs(units_text, "PROSE_SENTENCE")
        if not pus:
            return False
        pid = compute_passage_id(wid, reg, pus)
        if pid in seen_pids:
            return False

        seen_pids.add(pid)
        seen_nh.add(nh)
        work_counts[wid] += 1
        author_counts[aid] += 1
        if is_journalism_article:
            article_counts[url] += 1
        new_idx += 1
        rec = {
            "candidate_input_version": "bayan-novel-candidate-input/v1",
            "candidate_input_id": f"cand_024a_r1_{new_idx:04d}",
            "reserved_assignment_id": slot,
            "stream_pool": stream_pool,
            "passage_id": pid,
            "target_unit_id": f"u{t_idx}",
            "text_register": reg,
            "source_era": era,
            "doc_work_id": wid,
            "author_id": aid,
            "split_cluster_id": f"cluster_{wid}",
            "license_spdx": lic,
            "license_tier": "COMMERCIAL_CORE",
            "source_provenance": {
                "source_url": url,
                "revision_id": revid,
                "work_title_ar": wtitle,
                "author_name_ar": aname,
                "edition_and_rights_note": ed_note,
                "acquired_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            "units": [u.model_dump() for u in pus],
            "r1_origin": "FRESH_ACQUIRED_R1",
            "admitted_to_canonical": False,
            "labels_forced": False,
        }
        final_by_slot[slot].append(rec)
        return True

    # Shuffle fresh pools deterministically for label-independent sampling
    wn_items = list(wn_cache.items())
    rng.shuffle(wn_items)
    for title, pdata in wn_items:
        url = f"https://ar.wikinews.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        paras = extract_prose_paragraphs(pdata["wikitext"])
        for p in paras:
            sents = [u["text_display"] for u in segment_prose_ordered([p])]
            for si in range(len(sents)):
                win = sents[max(0, si - 1) : min(len(sents), si + 2)]
                t_idx = si - max(0, si - 1)
                if len(final_by_slot["BAYAN-024B-W02"]) < 50:
                    if try_add_fresh(
                        "BAYAN-024B-W02",
                        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                        reg="MSA_JOURNALISTIC",
                        era="CONTEMPORARY_MSA",
                        wid=f"wikinews_{sha256_str(title)[:10]}",
                        aid="wikinews_contributors",
                        wtitle=title,
                        aname="ويكي الأخبار",
                        url=url,
                        revid=pdata.get("revid"),
                        lic="CC-BY-2.5",
                        ed_note="Arabic Wikinews CC-BY-2.5 (max 2/article)",
                        units_text=win,
                        t_idx=t_idx,
                        is_journalism_article=True,
                    ):
                        break
                elif w05_regs["MSA_JOURNALISTIC"] < 10:
                    if try_add_fresh(
                        "BAYAN-024B-W05",
                        stream_pool="HARD_NEGATIVE_AND_DIAGNOSTIC",
                        reg="MSA_JOURNALISTIC",
                        era="CONTEMPORARY_MSA",
                        wid=f"wikinews_{sha256_str(title)[:10]}",
                        aid="wikinews_contributors",
                        wtitle=title,
                        aname="ويكي الأخبار",
                        url=url,
                        revid=pdata.get("revid"),
                        lic="CC-BY-2.5",
                        ed_note="Arabic Wikinews CC-BY-2.5",
                        units_text=win,
                        t_idx=t_idx,
                        is_journalism_article=True,
                    ):
                        w05_regs["MSA_JOURNALISTIC"] += 1
                        break

    # Wikisource fresh pages
    rng.shuffle(ws_meta)
    for title, (reg, era, wid, aid, wtitle, aname) in ws_meta:
        pdata = ws_cache.get(title)
        if not pdata:
            continue
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        for p in extract_prose_paragraphs(pdata["wikitext"]):
            sents = [u["text_display"] for u in segment_prose_ordered([p])]
            for si in range(len(sents)):
                win = sents[max(0, si - 1) : min(len(sents), si + 2)]
                t_idx = si - max(0, si - 1)
                if reg == "MSA_LITERARY" and len(final_by_slot["BAYAN-024B-W01"]) < 50:
                    if try_add_fresh("BAYAN-024B-W01", stream_pool="NATURAL_PREVALENCE_BENCHMARK", reg=reg, era=era, wid=wid, aid=aid, wtitle=title, aname=aname, url=url, revid=pdata.get("revid"), lic="PD-old-100", ed_note="Wikisource pre-1920 PD", units_text=win, t_idx=t_idx):
                        break
                elif reg == "MSA_JOURNALISTIC" and len(final_by_slot["BAYAN-024B-W02"]) < 50:
                    if try_add_fresh("BAYAN-024B-W02", stream_pool="NATURAL_PREVALENCE_BENCHMARK", reg=reg, era=era, wid=wid, aid=aid, wtitle=title, aname=aname, url=url, revid=pdata.get("revid"), lic="PD-old-100", ed_note="Wikisource pre-1920 PD", units_text=win, t_idx=t_idx, is_journalism_article=True):
                        break
                elif reg == "CLASSICAL_PROSE" and w03_cls < 25:
                    if try_add_fresh("BAYAN-024B-W03", stream_pool="NATURAL_PREVALENCE_BENCHMARK", reg=reg, era=era, wid=wid, aid=aid, wtitle=title, aname=aname, url=url, revid=pdata.get("revid"), lic="PD-old-100", ed_note="Wikisource pre-1920 PD", units_text=win, t_idx=t_idx):
                        w03_cls += 1
                        break
                elif w05_regs[reg] < 10 and reg in ("MSA_LITERARY", "CLASSICAL_PROSE"):
                    if try_add_fresh("BAYAN-024B-W05", stream_pool="HARD_NEGATIVE_AND_DIAGNOSTIC", reg=reg, era=era, wid=wid, aid=aid, wtitle=title, aname=aname, url=url, revid=pdata.get("revid"), lic="PD-old-100", ed_note="Wikisource pre-1920 PD", units_text=win, t_idx=t_idx):
                        w05_regs[reg] += 1
                        break

    # DOAJ CC-BY contemporary MSA articles
    rng.shuffle(doaj_cache)
    for art in doaj_cache:
        reg = art["default_register"]
        issn = art["issn"]
        wid = f"doaj_{issn}_{art['id'][:8]}"
        aname = ", ".join(art["authors"][:2]) if art["authors"] else art["journal_title"]
        aid = f"doaj_author_{sha256_str(aname)[:8]}"
        url = (art["links"] or [f"https://doaj.org/article/{art['id']}"])[0]
        sents = [u["text_display"] for u in segment_prose_ordered([art["abstract"]])]
        for si in range(len(sents)):
            win = sents[max(0, si - 1) : min(len(sents), si + 2)]
            t_idx = si - max(0, si - 1)
            if reg == "MSA_LITERARY" and len(final_by_slot["BAYAN-024B-W01"]) < 50:
                if try_add_fresh("BAYAN-024B-W01", stream_pool="NATURAL_PREVALENCE_BENCHMARK", reg="MSA_LITERARY", era="CONTEMPORARY_MSA", wid=f"doaj_journal_{issn}", aid=aid, wtitle=art["title"], aname=aname, url=url, revid=art["id"], lic="CC-BY-4.0", ed_note=f"DOAJ CC-BY journal ({art['journal_title']}, {art.get('year')})", units_text=win, t_idx=t_idx):
                    break
            elif reg == "MSA_EXPOSITORY" and w03_exp < 25:
                if try_add_fresh("BAYAN-024B-W03", stream_pool="NATURAL_PREVALENCE_BENCHMARK", reg="MSA_EXPOSITORY", era="CONTEMPORARY_MSA", wid=f"doaj_journal_{issn}", aid=aid, wtitle=art["title"], aname=aname, url=url, revid=art["id"], lic="CC-BY-4.0", ed_note=f"DOAJ CC-BY journal ({art['journal_title']}, {art.get('year')})", units_text=win, t_idx=t_idx):
                    w03_exp += 1
                    break
            elif w05_regs["MSA_EXPOSITORY"] < 10:
                if try_add_fresh("BAYAN-024B-W05", stream_pool="HARD_NEGATIVE_AND_DIAGNOSTIC", reg="MSA_EXPOSITORY", era="CONTEMPORARY_MSA", wid=f"doaj_journal_{issn}", aid=aid, wtitle=art["title"], aname=aname, url=url, revid=art["id"], lic="CC-BY-4.0", ed_note=f"DOAJ CC-BY journal ({art['journal_title']}, {art.get('year')})", units_text=win, t_idx=t_idx):
                    w05_regs["MSA_EXPOSITORY"] += 1
                    break

    all_staged = []
    for k in sorted(final_by_slot):
        all_staged.extend(final_by_slot[k])

    write_jsonl(args.out_dir / "pre_acquired_disposition_and_repaired_ledger.jsonl", disposition_rows)
    write_jsonl(args.out_dir / "staged_candidates_r1.jsonl", all_staged)

    manifest = {
        "manifest_version": "bayan-staged-candidates-r1/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sampling_seed": SEED,
        "prior_200_audit_dispositions": dict(Counter(r["disposition"] for r in disposition_rows)),
        "total_staged_candidates": len(all_staged),
        "counts_by_slot": {k: len(v) for k, v in final_by_slot.items()},
        "counts_by_register": dict(Counter(r["text_register"] for r in all_staged)),
        "counts_by_source_era": dict(Counter(r["source_era"] for r in all_staged)),
        "counts_by_license_spdx": dict(Counter(r["license_spdx"] for r in all_staged)),
        "distinct_works": len({r["doc_work_id"] for r in all_staged}),
        "distinct_authors": len({r["author_id"] for r in all_staged}),
        "max_targets_per_work": max(Counter(r["doc_work_id"] for r in all_staged).values()) if all_staged else 0,
        "admitted_to_canonical": False,
        "labels_forced": False,
    }
    write_json(args.out_dir / "staged_candidates_r1_manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
