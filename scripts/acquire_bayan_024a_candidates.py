#!/usr/bin/env python3
"""BAYAN-024A: Acquire genuinely novel, source-verified candidate inputs (W01-W05).

Fetches permissive COMMERCIAL_CORE Arabic texts from ar.wikisource.org (pre-1920 PD works)
and ar.wikinews.org (CC-BY-2.5), screens strictly against the BAYAN-024A text-only
exclusion inventory, preserves exact wording + neighboring cotext + provenance + rights,
and outputs zero-label candidate inputs (NOT admitted to canonical dataset).
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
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
    segment_poetry_ordered,
    segment_prose_ordered,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A"
CACHE_DIR_DEFAULT = SCRATCH_DEFAULT / "raw_source_cache_024a"

USER_AGENT = "arabic-bayan-dataset/2.2 (BAYAN-024A; https://github.com/abbaselhajj/arabic-bayan-dataset)"

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo


def get_json(url: str, sleep_s: float = 0.8, retries: int = 4) -> Dict[str, Any]:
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


def fetch_pages(api_base: str, titles: List[str], cache: Dict[str, Any]) -> Dict[str, Any]:
    todo = [t for t in titles if t not in cache]
    for i in range(0, len(todo), 12):
        chunk = todo[i : i + 12]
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


def list_allpages(api_base: str, prefix: str, limit: int = 25) -> List[str]:
    d = get_json(
        f"{api_base}?"
        + urllib.parse.urlencode({
            "action": "query",
            "list": "allpages",
            "apprefix": prefix,
            "aplimit": limit,
            "apfilterredir": "nonredirects",
            "format": "json",
        })
    )
    return [p["title"] for p in d.get("query", {}).get("allpages", []) if "/" in p["title"]]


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


def extract_poetry_abyat(wikitext: str) -> List[str]:
    """Extract formatted poetry abyat from Wikisource {{أبيات|...}} or {{بيت|...}} or lines with '=' / '...'."""
    abyat: List[str] = []
    # {{بيت|sadr|ajuz}}
    for m in re.finditer(r"\{\{بيت\|([^|}]+)\|([^}]+)\}\}", wikitext):
        s1 = clean_wikisource_surface(m.group(1))
        s2 = clean_wikisource_surface(m.group(2))
        if s1 and s2:
            abyat.append(f"{s1} *** {s2}")
    # {{أبيات|...}}
    for m in re.finditer(r"\{\{أبيات\|(.*?)\}\}", wikitext, flags=re.DOTALL):
        body = m.group(1)
        for ln in body.splitlines():
            ln = ln.strip()
            if not ln or ln.startswith(("|", "!")):
                continue
            if "=" in ln and not ln.startswith(("http", "style")):
                parts = [clean_wikisource_surface(x) for x in ln.split("=", 1)]
                if len(parts) == 2 and parts[0] and parts[1]:
                    abyat.append(f"{parts[0]} *** {parts[1]}")
            elif "..." in ln:
                parts = [clean_wikisource_surface(x) for x in ln.split("...", 1)]
                if len(parts) == 2 and parts[0] and parts[1]:
                    abyat.append(f"{parts[0]} *** {parts[1]}")
    return abyat


def load_exclusion_sets(excl_path: Path) -> Tuple[Set[str], Set[str]]:
    pids: Set[str] = set()
    norm_hashes: Set[str] = set()
    for ln in excl_path.read_text("utf-8").splitlines():
        if not ln.strip():
            continue
        r = json.loads(ln)
        if r.get("passage_id"):
            pids.add(r["passage_id"])
        for u in r.get("units") or []:
            if u.get("norm_ar_sha256"):
                norm_hashes.add(u["norm_ar_sha256"])
    return pids, norm_hashes


def build_candidate_record(
    *,
    idx: int,
    assignment_id: str,
    stream_pool: str,
    text_register: str,
    unit_kind: str,
    doc_work_id: str,
    author_id: str,
    work_title_ar: str,
    author_name_ar: str,
    source_url: str,
    revid: Any,
    license_spdx: str,
    license_tier: str,
    edition_note: str,
    units_text: List[str],
    target_idx: int,
) -> Optional[Dict[str, Any]]:
    units: List[PassageUnit] = []
    for i, td_raw in enumerate(units_text):
        td = sanitize_display_text(td_raw)
        if not td:
            return None
        tb, _ = project_to_base(td)
        units.append(
            PassageUnit(
                unit_id=f"u{i}",
                unit_index=i,
                unit_kind=unit_kind,
                text_display=td,
                text_base=tb,
            )
        )
    pid = compute_passage_id(doc_work_id, text_register, units)
    return {
        "candidate_input_version": "bayan-novel-candidate-input/v1",
        "candidate_input_id": f"cand_024a_{idx:04d}",
        "reserved_assignment_id": assignment_id,
        "stream_pool": stream_pool,
        "passage_id": pid,
        "target_unit_id": f"u{target_idx}",
        "text_register": text_register,
        "doc_work_id": doc_work_id,
        "author_id": author_id,
        "split_cluster_id": f"cluster_{doc_work_id}",
        "license_spdx": license_spdx,
        "license_tier": license_tier,
        "source_provenance": {
            "source_url": source_url,
            "revision_id": revid,
            "work_title_ar": work_title_ar,
            "author_name_ar": author_name_ar,
            "edition_and_rights_note": edition_note,
            "acquired_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "units": [u.model_dump() for u in units],
        "admitted_to_canonical": False,
        "labels_forced": False,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    ap.add_argument("--cache-dir", type=Path, default=CACHE_DIR_DEFAULT)
    args = ap.parse_args()
    args.cache_dir.mkdir(parents=True, exist_ok=True)

    excl_pids, excl_norm_hashes = load_exclusion_sets(args.out_dir / "exclusion_inventory_text_only.jsonl")
    print(f"Loaded exclusion inventory: {len(excl_pids)} pids, {len(excl_norm_hashes)} norm_ar hashes")

    ws_cache_path = args.cache_dir / "wikisource_pages.json"
    wn_cache_path = args.cache_dir / "wikinews_pages.json"
    ws_cache: Dict[str, Any] = json.loads(ws_cache_path.read_text("utf-8")) if ws_cache_path.is_file() else {}
    wn_cache: Dict[str, Any] = json.loads(wn_cache_path.read_text("utf-8")) if wn_cache_path.is_file() else {}

    # 1. Fetch Wikinews (CC-BY-2.5, MSA_JOURNALISTIC)
    wn_ap = get_json("https://ar.wikinews.org/w/api.php?action=query&list=allpages&apnamespace=0&aplimit=60&apfilterredir=nonredirects&format=json")
    wn_titles = [
        p["title"] for p in wn_ap.get("query", {}).get("allpages", [])
        if not p["title"].startswith(("الصفحة الرئيسية", "بوابة:", "تصنيف:"))
    ][:50]
    wn_cache = fetch_pages("https://ar.wikinews.org/w/api.php", wn_titles, wn_cache)
    wn_cache_path.write_text(json.dumps(wn_cache, ensure_ascii=False), encoding="utf-8")
    print(f"Wikinews cached pages: {len(wn_cache)}")

    # 2. Fetch Wikisource pre-1920 works (PD-old-100, COMMERCIAL_CORE)
    ws_specs = [
        # (prefix, limit, register, doc_work_id, author_id, work_title_ar, author_name_ar, is_poetry)
        ("النظرات/", 20, "MSA_LITERARY", "manfaluti_nazarat", "mustafa_lutfi_al_manfaluti", "النظرات", "مصطفى لطفي المنفلوطي", False),
        ("الأجنحة المتكسرة/", 15, "MSA_LITERARY", "gibran_al_ajniha_al_mutakassira", "gibran_khalil_gibran", "الأجنحة المتكسرة", "جبران خليل جبران", False),
        ("مجلة المقتبس/", 20, "MSA_JOURNALISTIC", "majallat_al_muqtabas", "muhammad_kurd_ali", "مجلة المقتبس", "محمد كرد علي (محرر)", False),
        ("العقد الفريد/", 25, "CLASSICAL_PROSE", "ibn_abd_rabbih_al_iqd_al_farid", "ibn_abd_rabbih", "العقد الفريد", "ابن عبد ربه الأندلسي", False),
        ("ديوان أبي تمام/", 25, "CLASSICAL_POETRY", "diwan_abi_tammam", "abu_tammam", "ديوان أبي تمام", "أبو تمام", True),
        ("ديوان أبي فراس الحمداني/", 25, "CLASSICAL_POETRY", "diwan_abi_firas_al_hamdani", "abi_firas_al_hamdani", "ديوان أبي فراس الحمداني", "أبو فراس الحمداني", True),
    ]
    ws_titles_meta: List[Tuple[str, Tuple[Any, ...]]] = []
    for pref, lim, reg, wid, aid, wtitle, aname, is_poet in ws_specs:
        titles = list_allpages("https://ar.wikisource.org/w/api.php", pref, lim)
        for t in titles:
            ws_titles_meta.append((t, (reg, wid, aid, wtitle, aname, is_poet)))

    ws_cache = fetch_pages("https://ar.wikisource.org/w/api.php", [t for t, _ in ws_titles_meta], ws_cache)
    ws_cache_path.write_text(json.dumps(ws_cache, ensure_ascii=False), encoding="utf-8")
    print(f"Wikisource cached pages: {len(ws_cache)}")

    # Extract & screen novel candidates
    import hashlib
    def sha256_str(s: str) -> str:
        return hashlib.sha256(s.encode("utf-8")).hexdigest()

    seen_pids: Set[str] = set(excl_pids)
    seen_norm_hashes: Set[str] = set(excl_norm_hashes)

    buckets: Dict[str, List[Dict[str, Any]]] = {
        "BAYAN-024B-W01": [],  # 50 MSA_LITERARY (NATURAL_PREVALENCE_BENCHMARK)
        "BAYAN-024B-W02": [],  # 50 MSA_JOURNALISTIC (NATURAL_PREVALENCE_BENCHMARK)
        "BAYAN-024B-W03": [],  # 50 CLASSICAL_PROSE (NATURAL_PREVALENCE_BENCHMARK)
        "BAYAN-024B-W04": [],  # 50 CLASSICAL_POETRY (NATURAL_PREVALENCE_BENCHMARK)
        "BAYAN-024B-W05": [],  # 50 HARD_NEGATIVE_AND_DIAGNOSTIC (mixed registers)
    }
    caps = {k: 50 for k in buckets}
    global_idx = 0

    def try_add(
        bucket: str,
        *,
        stream_pool: str,
        reg: str,
        unit_kind: str,
        wid: str,
        aid: str,
        wtitle: str,
        aname: str,
        url: str,
        revid: Any,
        lic: str,
        tier: str,
        ed_note: str,
        units_text: List[str],
        target_idx: int,
    ) -> bool:
        nonlocal global_idx
        if len(buckets[bucket]) >= caps[bucket]:
            return False
        target_text = units_text[target_idx]
        scr = screen_arabic_unit(target_text, min_chars=20, max_chars=280)
        if scr["status"] != "VALID_ARABIC":
            return False
        nh = sha256_str(norm_ar(target_text))
        if nh in seen_norm_hashes:
            return False
        global_idx += 1
        rec = build_candidate_record(
            idx=global_idx,
            assignment_id=bucket,
            stream_pool=stream_pool,
            text_register=reg,
            unit_kind=unit_kind,
            doc_work_id=wid,
            author_id=aid,
            work_title_ar=wtitle,
            author_name_ar=aname,
            source_url=url,
            revid=revid,
            license_spdx=lic,
            license_tier=tier,
            edition_note=ed_note,
            units_text=units_text,
            target_idx=target_idx,
        )
        if rec is None or rec["passage_id"] in seen_pids:
            return False
        seen_pids.add(rec["passage_id"])
        seen_norm_hashes.add(nh)
        buckets[bucket].append(rec)
        return True

    # Process Wikinews -> W02 (up to 50) and W05 (up to 15)
    for title, pdata in wn_cache.items():
        paras = extract_prose_paragraphs(pdata["wikitext"])
        url = f"https://ar.wikinews.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        for p in paras:
            sents = [u["text_display"] for u in segment_prose_ordered([p])]
            for si, s in enumerate(sents):
                win = sents[max(0, si - 1) : min(len(sents), si + 2)]
                t_idx = si - max(0, si - 1)
                if len(buckets["BAYAN-024B-W02"]) < caps["BAYAN-024B-W02"]:
                    try_add(
                        "BAYAN-024B-W02",
                        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                        reg="MSA_JOURNALISTIC",
                        unit_kind="PROSE_SENTENCE",
                        wid=f"wikinews_{sha256_str(title)[:10]}",
                        aid="wikinews_contributors",
                        wtitle=title,
                        aname="ويكي الأخبار",
                        url=url,
                        revid=pdata.get("revid"),
                        lic="CC-BY-2.5",
                        tier="COMMERCIAL_CORE",
                        ed_note="Arabic Wikinews CC-BY-2.5",
                        units_text=win,
                        target_idx=t_idx,
                    )
                    break
                elif len(buckets["BAYAN-024B-W05"]) < 15:
                    try_add(
                        "BAYAN-024B-W05",
                        stream_pool="HARD_NEGATIVE_AND_DIAGNOSTIC",
                        reg="MSA_JOURNALISTIC",
                        unit_kind="PROSE_SENTENCE",
                        wid=f"wikinews_{sha256_str(title)[:10]}",
                        aid="wikinews_contributors",
                        wtitle=title,
                        aname="ويكي الأخبار",
                        url=url,
                        revid=pdata.get("revid"),
                        lic="CC-BY-2.5",
                        tier="COMMERCIAL_CORE",
                        ed_note="Arabic Wikinews CC-BY-2.5",
                        units_text=win,
                        target_idx=t_idx,
                    )
                    break

    # Process Wikisource -> W01, W02, W03, W04, W05
    for title, (reg, wid, aid, wtitle, aname, is_poet) in ws_titles_meta:
        pdata = ws_cache.get(title)
        if not pdata:
            continue
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        if is_poet:
            abyat = extract_poetry_abyat(pdata["wikitext"])
            for bi, b in enumerate(abyat):
                win = abyat[max(0, bi - 1) : min(len(abyat), bi + 2)]
                t_idx = bi - max(0, bi - 1)
                if len(buckets["BAYAN-024B-W04"]) < caps["BAYAN-024B-W04"]:
                    try_add(
                        "BAYAN-024B-W04",
                        stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                        reg="CLASSICAL_POETRY",
                        unit_kind="POETIC_BAYT",
                        wid=wid,
                        aid=aid,
                        wtitle=title,
                        aname=aname,
                        url=url,
                        revid=pdata.get("revid"),
                        lic="PD-old-100",
                        tier="COMMERCIAL_CORE",
                        ed_note="Wikisource pre-1920 public domain",
                        units_text=win,
                        target_idx=t_idx,
                    )
                elif len(buckets["BAYAN-024B-W05"]) < 30:
                    try_add(
                        "BAYAN-024B-W05",
                        stream_pool="HARD_NEGATIVE_AND_DIAGNOSTIC",
                        reg="CLASSICAL_POETRY",
                        unit_kind="POETIC_BAYT",
                        wid=wid,
                        aid=aid,
                        wtitle=title,
                        aname=aname,
                        url=url,
                        revid=pdata.get("revid"),
                        lic="PD-old-100",
                        tier="COMMERCIAL_CORE",
                        ed_note="Wikisource pre-1920 public domain",
                        units_text=win,
                        target_idx=t_idx,
                    )
        else:
            paras = extract_prose_paragraphs(pdata["wikitext"])
            for p in paras:
                sents = [u["text_display"] for u in segment_prose_ordered([p])]
                for si, s in enumerate(sents):
                    win = sents[max(0, si - 1) : min(len(sents), si + 2)]
                    t_idx = si - max(0, si - 1)
                    target_bucket = {
                        "MSA_LITERARY": "BAYAN-024B-W01",
                        "MSA_JOURNALISTIC": "BAYAN-024B-W02",
                        "CLASSICAL_PROSE": "BAYAN-024B-W03",
                    }.get(reg)
                    if target_bucket and len(buckets[target_bucket]) < caps[target_bucket]:
                        if try_add(
                            target_bucket,
                            stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                            reg=reg,
                            unit_kind="PROSE_SENTENCE",
                            wid=wid,
                            aid=aid,
                            wtitle=title,
                            aname=aname,
                            url=url,
                            revid=pdata.get("revid"),
                            lic="PD-old-100",
                            tier="COMMERCIAL_CORE",
                            ed_note="Wikisource pre-1920 public domain",
                            units_text=win,
                            target_idx=t_idx,
                        ):
                            break
                    elif len(buckets["BAYAN-024B-W05"]) < caps["BAYAN-024B-W05"]:
                        if try_add(
                            "BAYAN-024B-W05",
                            stream_pool="HARD_NEGATIVE_AND_DIAGNOSTIC",
                            reg=reg,
                            unit_kind="PROSE_SENTENCE",
                            wid=wid,
                            aid=aid,
                            wtitle=title,
                            aname=aname,
                            url=url,
                            revid=pdata.get("revid"),
                            lic="PD-old-100",
                            tier="COMMERCIAL_CORE",
                            ed_note="Wikisource pre-1920 public domain",
                            units_text=win,
                            target_idx=t_idx,
                        ):
                            break

    all_cands = []
    for k in sorted(buckets.keys()):
        all_cands.extend(buckets[k])

    out_jsonl = args.out_dir / "novel_source_verified_candidates.jsonl"
    out_jsonl.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in all_cands), encoding="utf-8")

    manifest = {
        "manifest_version": "bayan-novel-candidates/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_novel_candidates": len(all_cands),
        "counts_by_assignment": {k: len(v) for k, v in buckets.items()},
        "counts_by_register": dict(Counter(r["text_register"] for r in all_cands)),
        "counts_by_stream_pool": dict(Counter(r["stream_pool"] for r in all_cands)),
        "counts_by_license_tier": dict(Counter(r["license_tier"] for r in all_cands)),
        "admitted_to_canonical": False,
        "labels_forced": False,
        "screened_against_exclusion_inventory": True,
    }
    (args.out_dir / "novel_candidates_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
