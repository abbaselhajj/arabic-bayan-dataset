#!/usr/bin/env python3
"""Fetch unseen DOAJ CC-BY-4.0 Arabic articles using harvest_raw_pool's strict journal & article checks."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import sys
import time
import urllib.parse

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import harvest_raw_pool as hrp  # noqa: E402

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo

DOAJ_CACHE = Path("/home/antigravity/bayan_inputs/raw_source_cache/doaj_articles.json")


def classify_doaj_register(journal_title: str, title: str, abstract: str) -> str:
    combined = f"{journal_title} {title} {abstract}"
    if any(k in combined for k in ["الأدب", "البلاغة", "الشعر", "الرواية", "القصة", "النقد الأدبي", "البيان", "الأسلوب"]):
        return "MSA_LITERARY"
    if any(k in combined for k in ["الإعلام", "الصحافة", "الصحفي", "الإخباري", "الخطاب الإعلامي", "وسائل التواصل"]):
        return "MSA_JOURNALISTIC"
    return "MSA_EXPOSITORY"


def main() -> None:
    journals = hrp.discover_doaj_cc_by_arabic_journals(max_journals=60)
    print(f"Discovered {len(journals)} strictly CC-BY-4.0 Arabic journals", flush=True)

    articles = []
    seen_ids = set()
    for j in journals:
        issn = j["issn"]
        q = urllib.parse.quote(f'bibjson.journal.issns:"{issn}"')
        url = f"{hrp.DOAJ_API_BASE}/search/articles/{q}?pageSize=15&page=1"
        try:
            time.sleep(0.35)
            data = hrp.http_get_json(url)
        except Exception as e:
            print(f"WARN journal {issn}: {e}", flush=True)
            continue
        for art in data.get("results") or []:
            aid = str(art.get("id") or "")
            if not aid or aid in seen_ids:
                continue
            bj = art.get("bibjson") or {}
            abs_txt = str(bj.get("abstract") or "").strip()
            ar_chars = sum(1 for c in abs_txt if "\u0600" <= c <= "\u06FF")
            if ar_chars < 120:
                continue
            prov_res = hrp._extract_article_provenance_and_id(art, issn)
            if not prov_res:
                continue
            prov, short_id = prov_res
            art_lics = bj.get("license") or []
            has_explicit_art_ccby = any(
                str(l.get("type") or "").strip().upper() == "CC BY"
                for l in art_lics
            )
            reg = classify_doaj_register(j["title"], str(bj.get("title") or ""), abs_txt)
            seen_ids.add(aid)
            articles.append({
                "id": aid,
                "short_id": short_id,
                "issn": issn,
                "journal_title": j["title"],
                "journal_license_url": j["license_url"],
                "article_license_explicit": has_explicit_art_ccby,
                "title": str(bj.get("title") or ""),
                "abstract": abs_txt,
                "year": bj.get("year"),
                "authors": [a.get("name") for a in (bj.get("author") or []) if a.get("name")],
                "provenance": prov,
                "register": reg,
            })
        if len(articles) >= 180:
            break

    DOAJ_CACHE.write_text(json.dumps(articles, ensure_ascii=False, indent=2), encoding="utf-8")
    from collections import Counter
    print("Saved", len(articles), "DOAJ articles; registers:", Counter(a["register"] for a in articles))


if __name__ == "__main__":
    main()
