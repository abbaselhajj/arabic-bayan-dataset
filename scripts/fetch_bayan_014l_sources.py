#!/usr/bin/env python3
"""Fetch and cache Wikisource pages and DOAJ CC-BY-4.0 Arabic articles for BAYAN-014L."""

from __future__ import annotations

import json
from pathlib import Path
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

# Force IPv4 if IPv6 is unreachable in container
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


def main() -> None:
    ws_pages: Dict[str, Any] = json.loads(WS_CACHE.read_text("utf-8")) if WS_CACHE.is_file() else {}

    # Curated list of unseen Wikisource pages
    target_titles = [
        # --- Classical Poetry (Eval + Prod) ---
        "أراك عصي الدمع",
        "أراك عصي الدمع شيمتك الصبر",
        "أضحى التنائي بديلا عن تدانينا",
        "نونية ابن زيدون",
        "بانت سعاد وأمسى حبلها انقطعا",
        "ألا في سبيل المجد ما أنا فاعل",
        "غير مجد في ملتي واعتقادي",
        "قف بين مشتبك الأغصان والعذب",
        "ان نوحي على المراد مرادي",
        "بم التعلل لا أهل ولا وطن",
        "عيد بأية حال عدت يا عيد",
        "طوى شجنا في الصبر فالدمع ناشره",
        "إشرب على وجه الحبيب المقبل",
        "قصيدة البردة (البوصيري)",
        # --- Classical Prose: طوق الحمامة (ابن حزم) ---
        "طوق الحمامة/الكلام في ماهية الحب",
        "طوق الحمامة/الإشارة بالعين",
        "طوق الحمامة/البين",
        "طوق الحمامة/التعريض بالقول",
        "طوق الحمامة/السلو",
        "طوق الحمامة/القنوع",
        "طوق الحمامة/الإذاعة",
        "طوق الحمامة/الرقيب",
        "طوق الحمامة/الغدر",
        "طوق الحمامة/المراسلة",
        # --- Classical Prose: مقامات بديع الزمان الهمذاني ---
        "مقامات بديع الزمان الهمذاني/المقامة البغدادية",
        "مقامات بديع الزمان الهمذاني/المقامة الأصفهانية",
        "مقامات بديع الزمان الهمذاني/المقامة الجاحظية",
        "مقامات بديع الزمان الهمذاني/المقامة الأسدية",
        "مقامات بديع الزمان الهمذاني/المقامة الإبليسية",
        "مقامات بديع الزمان الهمذاني/المقامة البصرية",
        "مقامات بديع الزمان الهمذاني/المقامة الأهوازية",
        "مقامات بديع الزمان الهمذاني/المقامة البخارية",
        # --- Classical Prose: الأدب الكبير / الأدب الصغير (ابن المقفع) ---
        "الأدب الكبير/القسم الأول/آداب السلطان",
        "الأدب الكبير/القسم الأول/صحبة السلطان",
        "الأدب الكبير/القسم الثاني/في معاملة الأصدقاء",
        "الأدب الصغير (1911)/قال ابن المقفع",
        # --- Classical Prose: مقدمة ابن خلدون & البخلاء & نهج البلاغة ---
        "مقدمة ابن خلدون/المقدمة الأولى في أن الاجتماع الإنساني ضروري",
        "مقدمة ابن خلدون/فصل في أن العرب لا يتغلبون إلا على البسائط",
        "البخلاء/طرائف شتى",
        "البخلاء/قصة أهل البصرة من المسجديين",
        # --- Pre-1920 MSA Literary (الكواكبي ت. 1902, قاسم أمين ت. 1908) ---
        "طبائع الاستبداد/01",
        "طبائع الاستبداد/02",
        "طبائع الاستبداد/03",
        "طبائع الاستبداد/04",
        "طبائع الاستبداد/05",
        "طبائع الاستبداد/06",
        # --- Scholarly Rhetorical Works (الجرجاني ت. 471هـ) ---
        "أسرار البلاغة في علم البيان",
        "دلائل الإعجاز - الجزء الأول",
    ]

    ws_pages = fetch_wikisource_batch(target_titles, ws_pages)
    WS_CACHE.write_text(json.dumps(ws_pages, ensure_ascii=False), encoding="utf-8")

    # Fetch DOAJ CC-BY-4.0 Arabic articles
    doaj_articles: List[Dict[str, Any]] = json.loads(DOAJ_CACHE.read_text("utf-8")) if DOAJ_CACHE.is_file() else []
    seen_ids = {a["id"] for a in doaj_articles}
    if len(doaj_articles) < 120:
        for query in [
            "language:ar",
            'language:ar AND (الأدب OR البلاغة OR الشعر OR الرواية)',
            'language:ar AND (الإعلام OR الصحافة OR الخطاب)',
        ]:
            for page in [1, 2, 3]:
                url = f"https://doaj.org/api/search/articles/{urllib.parse.quote(query)}?page={page}&pageSize=50"
                d = get_json(url, sleep_s=0.6)
                for res in d.get("results", []):
                    aid = res.get("id")
                    if not aid or aid in seen_ids:
                        continue
                    bib = res.get("bibjson", {})
                    j = bib.get("journal", {})
                    lics = j.get("license", [])
                    is_ccby = any(
                        l.get("type") == "CC BY" or "/licenses/by/4.0" in (l.get("url") or "")
                        for l in lics
                    )
                    if is_ccby and bib.get("abstract") and len(bib["abstract"]) > 100:
                        seen_ids.add(aid)
                        doaj_articles.append({
                            "id": aid,
                            "title": bib.get("title"),
                            "abstract": bib.get("abstract"),
                            "journal": j.get("title"),
                            "issns": j.get("issns", []),
                            "license": lics,
                            "keywords": bib.get("keywords", []),
                            "year": bib.get("year"),
                            "query": query,
                        })
        DOAJ_CACHE.write_text(json.dumps(doaj_articles, ensure_ascii=False), encoding="utf-8")
    print(f"DONE: ws_pages={len(ws_pages)}, doaj_articles={len(doaj_articles)}")


if __name__ == "__main__":
    main()
