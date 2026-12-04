#!/usr/bin/env python3
"""Fetch and cache additional Wikisource pages and DOAJ CC-BY-4.0 Arabic articles."""

from __future__ import annotations

import json
from pathlib import Path
import re
import socket
import time
from typing import Any, Dict, List
import urllib.error
import urllib.parse
import urllib.request

CACHE_DIR = Path("/home/antigravity/bayan_inputs/raw_source_cache")
CACHE_DIR.mkdir(parents=True, exist_ok=True)
WS_CACHE = CACHE_DIR / "wikisource_pages.json"
DOAJ_CACHE = CACHE_DIR / "doaj_articles.json"

USER_AGENT = "arabic-bayan-dataset/2.1 (BAYAN-014L; https://github.com/abbaselhajj/arabic-bayan-dataset)"

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo


def get_json(url: str, sleep_s: float = 0.8, retries: int = 4) -> Dict[str, Any]:
    last_err: Exception | None = None
    for attempt in range(retries):
        time.sleep(sleep_s * (attempt + 1))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code == 429:
                time.sleep(3.0 * (attempt + 1))
                continue
            if e.code in (400, 404):
                return {}
        except Exception as e:
            last_err = e
    print(f"WARN: failed {url[:80]}: {last_err}", flush=True)
    return {}


def fetch_wikisource_batch(titles: List[str], existing: Dict[str, Any]) -> Dict[str, Any]:
    todo = [t for t in titles if t not in existing]
    for i in range(0, len(todo), 15):
        chunk = todo[i : i + 15]
        url = "https://ar.wikisource.org/w/api.php?" + urllib.parse.urlencode(
            {
                "action": "query",
                "prop": "revisions",
                "rvprop": "ids|content",
                "rvslots": "main",
                "titles": "|".join(chunk),
                "format": "json",
            }
        )
        data = get_json(url, sleep_s=1.0)
        pages = data.get("query", {}).get("pages", {})
        for pid, pinfo in pages.items():
            title = pinfo.get("title")
            revs = pinfo.get("revisions") or []
            if title and revs:
                rev = revs[0]
                content = rev.get("slots", {}).get("main", {}).get("*", "")
                if content:
                    existing[title] = {"revid": rev.get("revid"), "wikitext": content}
        print(f"WS batch {i//15 + 1}: total cached = {len(existing)}", flush=True)
    return existing


def is_strict_cc_by_40(journal_obj: Dict[str, Any]) -> bool:
    lics = journal_obj.get("license") or []
    for l in lics:
        t = (l.get("type") or "").upper()
        u = (l.get("url") or "").lower()
        if ("CC BY" == t or "CC-BY" in t) and "NC" not in t and "ND" not in t and "SA" not in t:
            if "/licenses/by/4.0" in u or t == "CC BY":
                return True
    return False


def main() -> None:
    ws_pages: Dict[str, Any] = json.loads(WS_CACHE.read_text("utf-8")) if WS_CACHE.is_file() else {}

    # Discover additional pages from prefixes
    extra_titles = [
        "البخلاء/حديث خالد بن يزيد",
        "البخلاء/حديث أهل البصرة",
        "البخلاء/حديث الكندي",
        "البخلاء/رسالة سهل بن هارون",
        "مقدمة ابن خلدون/المقدمة الثانية في قسط العمران من الأرض",
        "مقدمة ابن خلدون/فصل في أن البدو أقدم من الحضر",
        "مقدمة ابن خلدون/فصل في أن الملك إذا ذهب عن بعض الشعوب",
        "مقامات بديع الزمان الهمذاني/المقامة المضيرية",
        "مقامات بديع الزمان الهمذاني/المقامة القريضية",
        "مقامات بديع الزمان الهمذاني/المقامة الحرزية",
        "مقامات بديع الزمان الهمذاني/المقامة الموصلية",
        "مقامات بديع الزمان الهمذاني/المقامة الساسانية",
        "مقامات بديع الزمان الهمذاني/المقامة الكوفية",
        "تحرير المرأة",
        "تخليص الإبريز في تلخيص باريز",
        "دلائل الإعجاز - الجزء الثاني",
        "دلائل الإعجاز - الجزء الثالث",
    ]
    ws_pages = fetch_wikisource_batch(extra_titles, ws_pages)
    WS_CACHE.write_text(json.dumps(ws_pages, ensure_ascii=False), encoding="utf-8")

    # Fetch DOAJ CC-BY-4.0 Arabic articles using Arabic-script queries
    doaj_articles: List[Dict[str, Any]] = json.loads(DOAJ_CACHE.read_text("utf-8")) if DOAJ_CACHE.is_file() else []
    seen_ids = {a["id"] for a in doaj_articles}
    queries = [
        ("MSA_EXPOSITORY", "الدراسة"),
        ("MSA_EXPOSITORY", "البحث"),
        ("MSA_LITERARY", "الأدب"),
        ("MSA_LITERARY", "الشعر"),
        ("MSA_LITERARY", "البلاغة"),
        ("MSA_JOURNALISTIC", "الإعلام"),
        ("MSA_JOURNALISTIC", "الصحافة"),
    ]
    for reg_hint, q in queries:
        if len(doaj_articles) >= 180:
            break
        for page in [1, 2, 3]:
            url = f"https://doaj.org/api/search/articles/{urllib.parse.quote(q)}?page={page}&pageSize=50"
            d = get_json(url, sleep_s=0.5)
            for res in d.get("results", []):
                aid = res.get("id")
                if not aid or aid in seen_ids:
                    continue
                bib = res.get("bibjson", {})
                j = bib.get("journal", {})
                abs_txt = bib.get("abstract") or ""
                ar_chars = sum(1 for c in abs_txt if "\u0600" <= c <= "\u06FF")
                if ar_chars < 120:
                    continue
                if not is_strict_cc_by_40(j):
                    continue
                seen_ids.add(aid)
                doaj_articles.append({
                    "id": aid,
                    "title": bib.get("title"),
                    "abstract": abs_txt,
                    "journal": j.get("title"),
                    "issns": j.get("issns", []),
                    "license": j.get("license", []),
                    "keywords": bib.get("keywords", []),
                    "year": bib.get("year"),
                    "register_hint": reg_hint,
                })
        print(f"DOAJ query '{q}': total={len(doaj_articles)}", flush=True)
    DOAJ_CACHE.write_text(json.dumps(doaj_articles, ensure_ascii=False), encoding="utf-8")
    print(f"DONE: ws_pages={len(ws_pages)}, doaj_articles={len(doaj_articles)}")


if __name__ == "__main__":
    main()
