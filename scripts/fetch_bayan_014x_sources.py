#!/usr/bin/env python3
"""Fetch and cache unseen MSA_LITERARY, MSA_JOURNALISTIC, CLASSICAL_PROSE, and CLASSICAL_POETRY sources for BAYAN-014X."""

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
WS_CACHE = CACHE_DIR / "wikisource_pages.json"
WN_CACHE = CACHE_DIR / "wikinews_pages.json"

USER_AGENT = "arabic-bayan-dataset/2.1 (BAYAN-014X; https://github.com/abbaselhajj/arabic-bayan-dataset)"

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo


def get_json(url: str, sleep_s: float = 0.7, retries: int = 4) -> Dict[str, Any]:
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


def fetch_batch(api_base: str, titles: List[str], cache: Dict[str, Any]) -> Dict[str, Any]:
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
        data = get_json(url, sleep_s=0.9)
        for pinfo in data.get("query", {}).get("pages", {}).values():
            t = pinfo.get("title")
            revs = pinfo.get("revisions") or []
            if t and revs:
                txt = revs[0].get("slots", {}).get("main", {}).get("*", "")
                if txt:
                    cache[t] = {"revid": revs[0].get("revid"), "wikitext": txt}
    return cache


def main() -> None:
    ws: Dict[str, Any] = json.loads(WS_CACHE.read_text("utf-8")) if WS_CACHE.is_file() else {}
    wn: Dict[str, Any] = json.loads(WN_CACHE.read_text("utf-8")) if WN_CACHE.is_file() else {}

    # 1. Wikinews Arabic (CC-BY-2.5 authentic journalism)
    wn_ap = get_json("https://ar.wikinews.org/w/api.php?action=query&list=allpages&apnamespace=0&aplimit=45&apfilterredir=nonredirects&format=json")
    wn_titles = [
        p["title"] for p in wn_ap.get("query", {}).get("allpages", [])
        if not p["title"].startswith(("الصفحة الرئيسية", "بوابة:", "تصنيف:"))
    ][:35]
    wn = fetch_batch("https://ar.wikinews.org/w/api.php", wn_titles, wn)
    WN_CACHE.write_text(json.dumps(wn, ensure_ascii=False), encoding="utf-8")
    print(f"Wikinews cached: {len(wn)}", flush=True)

    # 2. Wikisource pre-1920 literary, journalistic & classical works
    ws_titles: List[str] = []
    for pref, lim in [
        ("مجلة المقتبس/", 25),
        ("مجلة المنار/", 15),
        ("العقد الفريد/", 15),
        ("الأغاني/", 10),
        ("تاريخ آداب اللغة العربية/", 15),
    ]:
        d = get_json("https://ar.wikisource.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "list": "allpages", "apprefix": pref, "aplimit": lim, "format": "json"
        }))
        ws_titles.extend([p["title"] for p in d.get("query", {}).get("allpages", []) if "/" in p["title"]])

    ws = fetch_batch("https://ar.wikisource.org/w/api.php", ws_titles, ws)
    WS_CACHE.write_text(json.dumps(ws, ensure_ascii=False), encoding="utf-8")
    print(f"Wikisource cached: {len(ws)}", flush=True)


if __name__ == "__main__":
    main()
