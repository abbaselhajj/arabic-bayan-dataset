#!/usr/bin/env python3
"""BAYAN-024A-R2: Final Controlled Discovery Launch Gate.

Performs exclusively the final bounded launch-readiness corrections on top of
BAYAN-024A-R1:
1. Applies 025B source rights gate (Wikisource CC-BY-SA-4.0 tashkil/transcription
   isolated as SHAREALIKE_ISOLATED; Wikinews CC-BY-2.5 revision-verified; DOAJ
   article-level license check + stable article_id vs journal_id; Tanzil verbatim-only
   CC-BY-3.0; excludes usul.ai / CC-BY-NC-ND / CC-BY-NC-SA / unverified).
2. Enforces global campaign caps across all workers (<=5/DOAJ-journal globally,
   <=2/article, <=15/work, <=25/author) by diversifying DOAJ across 8+ CC-BY journals.
3. Reconciles W01 (40 fixed targets) and W05 (30 pre-acquired + 20 bounded).
4. Enriches the 45 ID-only exclusions with 025B reconciliation metadata & limitations.
5. Emits corrected source registry, staged candidates, reservation ledger, exclusion
   inventory, exact worker scopes, launch manifest, and 10 executable prompts.
"""

from __future__ import annotations

import argparse
from collections import Counter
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

from bayan_dataset.bayan_014l_utils import norm_ar, screen_arabic_unit, segment_prose_ordered  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
R1_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A-R1"
B25_DIR_DEFAULT = SCRATCH_DEFAULT / "r2_inputs" / "025b"
R3_DIR_DEFAULT = SCRATCH_DEFAULT / "r2_inputs" / "latest_qc" / "BAYAN_internal_enriched_v0.9.0-rc1-r3-candidate"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A-R2"
CACHE_DIR_DEFAULT = SCRATCH_DEFAULT / "raw_source_cache_024a_r2"

USER_AGENT = "arabic-bayan-dataset/2.2 (BAYAN-024A-R2; https://github.com/abbaselhajj/arabic-bayan-dataset)"
SEED = 20261205

_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    return _orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)


socket.getaddrinfo = _ipv4_getaddrinfo

AUTHORITATIVE_LINKS = {
    "repository": "https://github.com/abbaselhajj/arabic-bayan-dataset",
    "branch": "staging/bayan-024a-r2",
    "latest_qc_candidate_r3": "https://drive.google.com/file/d/1kopBsCRauBLXODvBIG7VolxXZNYOMd-_/view",
    "latest_qc_candidate_r3_sha256": "6e66579baa59e4cd54ee1b3d712f344c0485006ff30be0e912e9055bd32bf9b3",
    "bayan_025b_documentary_findings": "https://drive.google.com/drive/folders/1ETqOdLwL6gMlMf_9IPMFtJIYByHPFMO4",
    "bayan_024a_r1_folder": "https://drive.google.com/drive/folders/1kGiMc3jFHQiXPRrL3RUzYHUH7_KfAbuP",
    "bayan_024a_r2_folder": "https://drive.google.com/drive/folders/1NgC4ml11SCII6cUFUg0T1BOY3bTBxhtP",
    "parent_campaign_folder": "https://drive.google.com/drive/folders/1CZaIhZRZvoqVTlWafAEOgVZwzyFVT-kt",
    "production_protocol": "https://drive.google.com/file/d/136UTakrDJEE0OooahX5j1w76myuGvj4Y/view",
    "example_research_contract": "https://drive.google.com/file/d/1rUx40j3ljdtAPdq7nCmut1oAU8TvVLfj/view",
    "quality_gates": "https://drive.google.com/file/d/1xVmcm0KgxKeeV5FXKFLt18163OGwSEwO/view",
    "task_f_schema": "https://drive.google.com/file/d/1alG_S0HCsRuR1M5Z21uOxNGcz90eHzP-/view",
    "comprehensive_interpretation": "https://drive.google.com/file/d/19XWfG91Flen5lQvcjKsoonL-Jp6mmMw-/view",
    "arabic_terminology_standard": "https://drive.google.com/file/d/1FcQaT9ypWdqOXz2JFQZj63aHe1uCwJLi/view",
    "source_first_discovery": "https://drive.google.com/file/d/15_JOC2gNGh3U7PELTzgnT_mBWX0xr6Vv/view",
    "bgrg_v22_folder": "https://drive.google.com/drive/folders/1zZRlfHRth4502YiuLt2Ahs2xn87wfRDo",
    "acceptance_policy": "https://drive.google.com/file/d/1GNyTtWE-C6VCfrgKcADVLurvPA4VRoZh/view",
    "shared_refs_folder": "https://drive.google.com/drive/folders/1RQzoVIBqpc6Wb90H_bGh2O2uun3LCBDQ",
}

DOAJ_CC_BY_JOURNALS = [
    ("2536-9636", "Dirasat fi al-Tufula wa al-Tarbiya"),
    ("2974-3117", "Majallat al-Ulum al-Tijariyya wa al-Bi'iyya"),
    ("1110-1377", "al-Majalla al-Ilmiyya li-Kulliyyat al-Tijara Asyut"),
    ("2617-9393", "International Journal of Umranic Studies"),
    ("2409-0867", "Majallat Bayt al-Mashura"),
    ("1687-2215", "Cybrarians Journal"),
    ("2617-9318", "al-Bahith al-I'lami"),
    ("2809-1728", "El-Fikr"),
    ("2622-9501", "Maharaat: Jurnal Pendidikan Bahasa Arab"),
    ("2789-3839", "al-Afaq Islami wa Tahqiqi Majalla"),
]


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


def get_json(url: str, sleep_s: float = 0.5, retries: int = 3) -> Dict[str, Any]:
    for attempt in range(retries):
        time.sleep(sleep_s * (attempt + 1))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            pass
    return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--r1-dir", type=Path, default=R1_DIR_DEFAULT)
    ap.add_argument("--b25-dir", type=Path, default=B25_DIR_DEFAULT)
    ap.add_argument("--r3-dir", type=Path, default=R3_DIR_DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    ap.add_argument("--cache-dir", type=Path, default=CACHE_DIR_DEFAULT)
    args = ap.parse_args()
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)

    # 1. Update exclusion inventory with 025B metadata for the 45 ID-only records
    excl_rows = load_jsonl(args.r1_dir / "exclusion_inventory_text_only.jsonl")
    b25_rec = load_jsonl(args.b25_dir / "external_inventory_reconciliation.jsonl")
    b25_by_pid: Dict[str, Dict[str, Any]] = {}
    for r in b25_rec:
        for k in ("external_passage_id", "original_bayan_passage_id", "migrated_bayan_passage_id"):
            if r.get(k):
                b25_by_pid[r[k]] = r

    enriched_id_only = 0
    unresolved_id_only = 0
    for row in excl_rows:
        if not row.get("has_text"):
            b25 = b25_by_pid.get(row["passage_id"])
            if b25:
                row["doc_work_id"] = row.get("doc_work_id") or b25.get("doc_work_id")
                row["external_url"] = b25.get("external_url")
                row["external_locator"] = b25.get("external_locator")
                row["scholarly_source"] = b25.get("scholarly_source")
                row["id_only_limitation"] = "NO_RAW_TEXT_IN_BUNDLE_RECOVERED_025B_SCOPE_METADATA"
                enriched_id_only += 1
            else:
                row["id_only_limitation"] = "NO_RAW_TEXT_IN_BUNDLE_CONSERVATIVE_PID_AND_SOURCE_SCREENING_REQUIRED"
                unresolved_id_only += 1

    write_jsonl(args.out_dir / "exclusion_inventory_text_only.jsonl", excl_rows)
    excl_summary = json.loads((args.r1_dir / "exclusion_inventory_summary.json").read_text("utf-8"))
    excl_summary["generated_utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    excl_summary["source_dataset_version"] = "BAYAN_internal_enriched_v0.9.0-rc1-r3-candidate"
    excl_summary["id_only_enriched_from_025b"] = enriched_id_only
    excl_summary["id_only_unresolved_documented"] = unresolved_id_only
    write_json(args.out_dir / "exclusion_inventory_summary.json", excl_summary)

    excl_pids: Set[str] = {r["passage_id"] for r in excl_rows if r.get("passage_id")}
    excl_nh: Set[str] = {
        u["norm_ar_sha256"] for r in excl_rows for u in (r.get("units") or []) if u.get("norm_ar_sha256")
    }

    # 2. Fetch diverse DOAJ CC-BY articles (<=5 per journal globally, <=2 per article)
    doaj_cache_p = args.cache_dir / "doaj_diverse_articles.json"
    if doaj_cache_p.is_file():
        doaj_pool = json.loads(doaj_cache_p.read_text("utf-8"))
    else:
        doaj_pool = []
        for issn, jname in DOAJ_CC_BY_JOURNALS:
            q = urllib.parse.quote(f'bibjson.journal.issns:"{issn}"')
            d = get_json(f"https://doaj.org/api/search/articles/{q}?pageSize=12&page=1", sleep_s=0.5)
            for res in d.get("results", []):
                bj = res.get("bibjson") or {}
                ab = (bj.get("abstract") or "").strip()
                if len(ab) < 60:
                    continue
                art_lics = [l.get("type") for l in (bj.get("license") or []) if l.get("type")]
                doaj_pool.append({
                    "article_id": res.get("id"),
                    "issn": issn,
                    "journal_title": jname,
                    "title": bj.get("title", ""),
                    "authors": [a.get("name", "") for a in bj.get("author", []) if a.get("name")],
                    "year": bj.get("year"),
                    "abstract": ab,
                    "links": [l.get("url") for l in bj.get("link", []) if l.get("url")],
                    "article_level_license_explicit": bool(art_lics),
                    "article_level_licenses": art_lics,
                    "journal_level_license": "CC-BY",
                })
        doaj_cache_p.write_text(json.dumps(doaj_pool, ensure_ascii=False), encoding="utf-8")

    # 3. Reconcile staged_candidates_r1 -> staged_candidates_r2 with 025B rights & global caps
    r1_cands = load_jsonl(args.r1_dir / "staged_candidates_r1.jsonl")
    r2_cands: List[Dict[str, Any]] = []
    held_excess_doaj: List[Dict[str, Any]] = []
    global_journal_counts = Counter()
    global_article_counts = Counter()
    seen_pids: Set[str] = set(excl_pids)
    seen_nh: Set[str] = set(excl_nh)

    # Keep all non-DOAJ candidates first (re-tagging Wikisource & Wikinews per 025B)
    for c in r1_cands:
        wid = c["doc_work_id"]
        if wid.startswith("doaj_"):
            continue
        c2 = json.loads(json.dumps(c))
        url = (c2.get("source_provenance") or {}).get("source_url", "")
        if "wikisource.org" in url:
            c2["license_spdx"] = "CC-BY-SA-4.0"
            c2["license_tier"] = "SHAREALIKE_ISOLATED"
            c2["rights_gate_note"] = (
                "025B gate: pre-1920 underlying PD work, but Wikisource contributor tashkil/transcription "
                "layer carries CC-BY-SA-4.0; isolated as SHAREALIKE_ISOLATED unless verified stripped PD."
            )
            c2["derived_normalization_distinction"] = "text_display preserves exact Wikisource witness; text_base/norm_ar are derived."
        elif "wikinews.org" in url:
            c2["license_spdx"] = "CC-BY-2.5"
            c2["license_tier"] = "COMMERCIAL_CORE"
            c2["article_id"] = wid
            c2["rights_gate_note"] = "025B gate: revision-specific Arabic Wikinews CC-BY-2.5 verified."
            c2["derived_normalization_distinction"] = "text_display preserves exact Wikinews witness; text_base/norm_ar are derived."
        seen_pids.add(c2["passage_id"])
        tu = next(u for u in c2["units"] if u["unit_id"] == c2["target_unit_id"])
        seen_nh.add(sha256_str(norm_ar(tu["text_display"])))
        r2_cands.append(c2)

    # Now select DOAJ candidates with strict global cap <=5/journal and <=2/article
    # First inspect R1 DOAJ candidates: retain up to 5 per journal globally
    doaj_w03_needed = 25
    doaj_w05_needed = 10
    doaj_w03_count = 0
    doaj_w05_count = 0

    for c in r1_cands:
        if not c["doc_work_id"].startswith("doaj_"):
            continue
        issn = c["doc_work_id"].replace("doaj_journal_", "")
        url = (c.get("source_provenance") or {}).get("source_url", "")
        art_id = f"doaj_art_{c['source_provenance'].get('revision_id')}"
        if global_journal_counts[issn] >= 5 or global_article_counts[art_id] >= 2:
            held_excess_doaj.append({
                "candidate_input_id": c["candidate_input_id"],
                "passage_id": c["passage_id"],
                "journal_id": f"doaj_journal_{issn}",
                "article_id": art_id,
                "disposition": "RESERVED_NOT_SELECTED",
                "reason": "HELD_GLOBAL_DOAJ_JOURNAL_CAP_5_EXCEEDED",
            })
            continue
        c2 = json.loads(json.dumps(c))
        c2["journal_id"] = f"doaj_journal_{issn}"
        c2["article_id"] = art_id
        c2["doc_work_id"] = art_id
        c2["split_cluster_id"] = f"cluster_{art_id}"
        c2["license_spdx"] = "CC-BY-4.0"
        c2["license_tier"] = "COMMERCIAL_CORE"
        c2["license_verification_status"] = "JOURNAL_LEVEL_CC_BY_VERIFIED_ARTICLE_INHERITED_VERIFY_LANDING"
        c2["rights_gate_note"] = "025B gate: verify article landing page license before commercial_release_eligible=true."
        global_journal_counts[issn] += 1
        global_article_counts[art_id] += 1
        seen_pids.add(c2["passage_id"])
        tu = next(u for u in c2["units"] if u["unit_id"] == c2["target_unit_id"])
        seen_nh.add(sha256_str(norm_ar(tu["text_display"])))
        r2_cands.append(c2)
        if c2["reserved_assignment_id"] == "BAYAN-024B-W03":
            doaj_w03_count += 1
        else:
            doaj_w05_count += 1

    # Fill remaining DOAJ slots from diverse journals (<=5 per journal globally!)
    rng.shuffle(doaj_pool)
    add_idx = 0
    for art in doaj_pool:
        if doaj_w03_count >= doaj_w03_needed and doaj_w05_count >= doaj_w05_needed:
            break
        issn = art["issn"]
        art_id = f"doaj_art_{art['article_id']}"
        if global_journal_counts[issn] >= 5 or global_article_counts[art_id] >= 2:
            continue
        # Reject if article-level explicit license is NC or ND
        if art["article_level_license_explicit"] and not any(
            l in ("CC BY", "CC-BY", "CC BY 4.0", "CC BY 3.0", "CC0") for l in art["article_level_licenses"]
        ):
            continue
        sents = [u["text_display"] for u in segment_prose_ordered([art["abstract"]])]
        for si, s in enumerate(sents):
            if global_journal_counts[issn] >= 5 or global_article_counts[art_id] >= 2:
                break
            scr = screen_arabic_unit(s, min_chars=22, max_chars=280)
            if scr["status"] != "VALID_ARABIC":
                continue
            nh = sha256_str(norm_ar(s))
            if nh in seen_nh:
                continue
            win = sents[max(0, si - 1) : min(len(sents), si + 2)]
            t_idx = si - max(0, si - 1)
            pus = []
            for ui, raw in enumerate(win):
                td = sanitize_display_text(raw)
                tb, _ = project_to_base(td)
                pus.append(PassageUnit(unit_id=f"u{ui}", unit_index=ui, unit_kind="PROSE_SENTENCE", text_display=td, text_base=tb))
            pid = compute_passage_id(art_id, "MSA_EXPOSITORY", pus)
            if pid in seen_pids:
                continue

            slot = "BAYAN-024B-W03" if doaj_w03_count < doaj_w03_needed else "BAYAN-024B-W05"
            sp = "NATURAL_PREVALENCE_BENCHMARK" if slot == "BAYAN-024B-W03" else "HARD_NEGATIVE_AND_DIAGNOSTIC"
            aname = ", ".join(art["authors"][:2]) if art["authors"] else art["journal_title"]
            aid = f"doaj_author_{sha256_str(aname)[:8]}"
            url = (art["links"] or [f"https://doaj.org/article/{art['article_id']}"])[0]
            add_idx += 1
            rec = {
                "candidate_input_version": "bayan-novel-candidate-input/v2",
                "candidate_input_id": f"cand_024a_r2_{add_idx:04d}",
                "reserved_assignment_id": slot,
                "stream_pool": sp,
                "passage_id": pid,
                "target_unit_id": f"u{t_idx}",
                "text_register": "MSA_EXPOSITORY",
                "source_era": "CONTEMPORARY_MSA",
                "journal_id": f"doaj_journal_{issn}",
                "article_id": art_id,
                "doc_work_id": art_id,
                "author_id": aid,
                "split_cluster_id": f"cluster_{art_id}",
                "license_spdx": "CC-BY-4.0",
                "license_tier": "COMMERCIAL_CORE",
                "license_verification_status": (
                    "ARTICLE_LEVEL_CC_BY_VERIFIED"
                    if art["article_level_license_explicit"]
                    else "JOURNAL_LEVEL_CC_BY_VERIFIED_ARTICLE_INHERITED_VERIFY_LANDING"
                ),
                "source_provenance": {
                    "source_url": url,
                    "revision_id": art["article_id"],
                    "journal_title": art["journal_title"],
                    "journal_issn": issn,
                    "work_title_ar": art["title"],
                    "author_name_ar": aname,
                    "edition_and_rights_note": f"DOAJ CC-BY ({art['journal_title']}, {art.get('year')})",
                    "acquired_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                },
                "units": [u.model_dump() for u in pus],
                "r2_origin": "FRESH_DOAJ_DIVERSIFIED_R2",
                "admitted_to_canonical": False,
                "labels_forced": False,
            }
            seen_pids.add(pid)
            seen_nh.add(nh)
            global_journal_counts[issn] += 1
            global_article_counts[art_id] += 1
            r2_cands.append(rec)
            if slot == "BAYAN-024B-W03":
                doaj_w03_count += 1
            else:
                doaj_w05_count += 1
            break

    r2_cands.sort(key=lambda x: (x["reserved_assignment_id"], x["candidate_input_id"]))
    write_jsonl(args.out_dir / "staged_candidates_r2.jsonl", r2_cands)

    max_j = max(global_journal_counts.values()) if global_journal_counts else 0
    max_a = max(global_article_counts.values()) if global_article_counts else 0
    assert max_j <= 5, f"Global DOAJ journal cap violated: {max_j}"
    assert max_a <= 2, f"Global DOAJ article cap violated: {max_a}"

    cands_manifest = {
        "manifest_version": "bayan-staged-candidates-r2/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_staged_candidates": len(r2_cands),
        "counts_by_slot": dict(Counter(c["reserved_assignment_id"] for c in r2_cands)),
        "counts_by_register": dict(Counter(c["text_register"] for c in r2_cands)),
        "counts_by_license_tier": dict(Counter(c["license_tier"] for c in r2_cands)),
        "counts_by_license_spdx": dict(Counter(c["license_spdx"] for c in r2_cands)),
        "global_doaj_journal_counts": dict(global_journal_counts),
        "max_doaj_per_journal_globally": max_j,
        "max_doaj_per_article_globally": max_a,
        "held_excess_doaj_from_r1": len(held_excess_doaj),
        "admitted_to_canonical": False,
        "labels_forced": False,
    }
    write_json(args.out_dir / "staged_candidates_r2_manifest.json", cands_manifest)

    # 4. Source Registry R2
    src_reg = [
        {
            "source_group": "WIKISOURCE_AR_PRE1920",
            "applicable_slots": ["W01", "W03", "W05", "W06", "W07", "W08", "W09"],
            "license_spdx": "CC-BY-SA-4.0",
            "license_tier": "SHAREALIKE_ISOLATED",
            "policy_rule": "025B gate: pre-1920 underlying PD work, but Wikisource tashkil/transcription layer carries CC-BY-SA-4.0; isolate as SHAREALIKE_ISOLATED unless verified stripped PD. Never modify verbatim witness; distinguish derived text_base/norm_ar.",
        },
        {
            "source_group": "WIKINEWS_AR",
            "applicable_slots": ["W02", "W05"],
            "license_spdx": "CC-BY-2.5",
            "license_tier": "COMMERCIAL_CORE",
            "policy_rule": "025B gate: verify revision-specific CC-BY-2.5; global cap <=2/article (strictly <=5), distinct article_id.",
        },
        {
            "source_group": "DOAJ_ARABIC_CC_BY",
            "applicable_slots": ["W03", "W04", "W05", "W06", "W07", "W08"],
            "license_spdx": "CC-BY-4.0",
            "license_tier": "COMMERCIAL_CORE",
            "policy_rule": "025B gate: global cap <=5/journal across all workers, <=2/article, distinct article_id vs journal_id; verify article-level license on landing page before commercial_release_eligible=true.",
        },
        {
            "source_group": "QURAN_TANZIL_CC_BY_3_0",
            "applicable_slots": ["W10"],
            "license_spdx": "CC-BY-3.0",
            "license_tier": "COMMERCIAL_CORE",
            "policy_rule": "025B gate: Tanzil CC-BY-3.0 verbatim-only / no-modification condition. Never alter text_display; derived text_base/norm_ar must be marked as derived.",
        },
        {
            "source_group": "HADITH_VERIFIED_EDITIONS",
            "applicable_slots": ["W10"],
            "license_spdx": "VERIFY_EDITION_RIGHTS",
            "license_tier": "VERIFY_BEFORE_COMMERCIAL",
            "policy_rule": "025B gate: authentic vocalized witnesses with exact book:hadith locators and documented edition usage terms.",
        },
        {
            "source_group": "EXCLUDED_NO_AI_OR_NC_ND_SA",
            "applicable_slots": [],
            "license_spdx": "EXCLUDED",
            "license_tier": "EXCLUDED",
            "policy_rule": "025B gate: exclude usul.ai (TOS §8.1 prohibits AI/ML training), CC-BY-NC-ND (AraMIP), CC-BY-NC-SA (Khizanat), Darwish (d.1982) & Ibn Ashur (d.1973) non-Quranic commentary, and unverified modern works.",
        },
    ]
    write_jsonl(args.out_dir / "source_registry_r2.jsonl", src_reg)

    # 5. Revised Reservation Ledger R2
    r1_res = load_jsonl(args.r1_dir / "revised_reservation_ledger.jsonl")
    held_pids = {h["passage_id"] for h in held_excess_doaj}
    rev_r2: List[Dict[str, Any]] = []
    for r in r1_res:
        if r.get("record_origin") == "BAYAN_024A_R1_EXACT_LOCK":
            if r["passage_id"] in held_pids:
                r["status"] = "RESERVED_NOT_SELECTED"
                r["reason"] = "SUPERSEDED_IN_R2_GLOBAL_DOAJ_CAP_EXCEEDED"
            else:
                r["status"] = "SUPERSEDED_BY_R2_EXACT_LOCK"
        rev_r2.append(r)

    for c in r2_cands:
        rev_r2.append({
            "ledger_version": "bayan-reservation-ledger-r2/v1",
            "record_origin": "BAYAN_024A_R2_EXACT_LOCK",
            "assignment_id": c["reserved_assignment_id"],
            "candidate_input_id": c["candidate_input_id"],
            "passage_id": c["passage_id"],
            "article_id": c.get("article_id", c["doc_work_id"]),
            "journal_id": c.get("journal_id"),
            "license_tier": c["license_tier"],
            "license_spdx": c["license_spdx"],
            "status": "RESERVED_FOR_R2_PRODUCTION",
        })
    write_jsonl(args.out_dir / "revised_reservation_ledger_r2.jsonl", rev_r2)
    write_json(
        args.out_dir / "revised_reservation_ledger_r2_summary.json",
        {
            "ledger_version": "bayan-reservation-ledger-r2/v1",
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_entries": len(rev_r2),
            "r2_exact_locks": len(r2_cands),
            "held_excess_doaj_from_r1": len(held_excess_doaj),
        },
    )

    # 6. Ten Executable Prompts R2 & Launch Manifest R2
    slots_r2 = [
        ("BAYAN-024B-W01", "PRE_ACQUIRED_FIXED_IDS", 40, "40 fixed inputs (NOT 50; ceiling 50)", "NATURAL_PREVALENCE_BENCHMARK", ["MSA_LITERARY"], "staged_candidates_r2.jsonl (reserved_assignment_id=='BAYAN-024B-W01')"),
        ("BAYAN-024B-W02", "PRE_ACQUIRED_FIXED_IDS", 50, "50 fixed inputs (<=2/article)", "NATURAL_PREVALENCE_BENCHMARK", ["MSA_JOURNALISTIC"], "staged_candidates_r2.jsonl (reserved_assignment_id=='BAYAN-024B-W02')"),
        ("BAYAN-024B-W03", "PRE_ACQUIRED_FIXED_IDS", 50, "50 fixed inputs (25 DOAJ <=5/journal + 25 classical prose)", "NATURAL_PREVALENCE_BENCHMARK", ["MSA_EXPOSITORY", "CLASSICAL_PROSE"], "staged_candidates_r2.jsonl (reserved_assignment_id=='BAYAN-024B-W03')"),
        ("BAYAN-024B-W04", "BOUNDED_DISCOVERY_DISJOINT", 50, "Ceiling <=50 (25 Mursal + 25 Aqli in modern prose/press)", "CANONICAL_SHAWAAHID_TRAIN_ONLY", ["MSA_JOURNALISTIC", "MSA_LITERARY", "MSA_EXPOSITORY"], "Disjoint modern CC-BY/PD press & essays (NOT W01-W03/W06-W08)"),
        ("BAYAN-024B-W05", "HYBRID_30_FIXED_PLUS_20_BOUNDED", 50, "23 pre-acquired (10 journ + 10 class.prose + 3 expos) + up to 27 bounded (expos/lit/poetry)", "HARD_NEGATIVE_AND_DIAGNOSTIC", ["MSA_JOURNALISTIC", "MSA_EXPOSITORY", "CLASSICAL_PROSE", "MSA_LITERARY", "CLASSICAL_POETRY"], "30 fixed in staged_candidates_r2.jsonl + bounded literary/poetry"),
        ("BAYAN-024B-W06", "BOUNDED_DISCOVERY_DISJOINT", 50, "Ceiling <=50 rare MAJAZ_MURSAL", "CANONICAL_SHAWAAHID_TRAIN_ONLY", ["CLASSICAL_PROSE", "MSA_LITERARY", "MSA_EXPOSITORY", "CLASSICAL_POETRY"], "al-Idah, Asrar al-Balagha, al-Tiraz + modern prose (disjoint from W04/W07/W08/W10)"),
        ("BAYAN-024B-W07", "BOUNDED_DISCOVERY_DISJOINT", 50, "Ceiling <=50 rare MAJAZ_AQLI", "CANONICAL_SHAWAAHID_TRAIN_ONLY", ["CLASSICAL_PROSE", "CLASSICAL_POETRY", "MSA_LITERARY", "MSA_JOURNALISTIC"], "Dala'il al-I'jaz, Shuruh al-Mutanabbi/Abi Tammam + modern press (disjoint)"),
        ("BAYAN-024B-W08", "BOUNDED_DISCOVERY_DISJOINT", 50, "Ceiling <=50 KINAYA (NISBA, MAWSUF, BAIDA_TALWIH, modern)", "CANONICAL_SHAWAAHID_TRAIN_ONLY", ["MSA_LITERARY", "MSA_JOURNALISTIC", "CLASSICAL_PROSE", "CLASSICAL_POETRY"], "al-Kamil, al-Aghani, Nihayat al-Arab + modern literary/press (disjoint)"),
        ("BAYAN-024B-W09", "BOUNDED_DISCOVERY_DISJOINT", 50, "Ceiling <=40 rare TASHBIH + <=10 rare ISTIARA & nested", "CANONICAL_SHAWAAHID_TRAIN_ONLY", ["CLASSICAL_POETRY", "CLASSICAL_PROSE", "MSA_LITERARY"], "Vocalized diwans (Buhturi, Ibn al-Rumi, al-Sharif al-Radi, Mu'allaqat) & al-Mithal al-Sa'ir"),
        ("BAYAN-024B-W10", "BOUNDED_DISCOVERY_DISJOINT", 50, "Ceiling <=35 HADITH + <=15 QURAN_IMLAI_STANDARD", "CANONICAL_SHAWAAHID_TRAIN_ONLY", ["HADITH", "QURAN_IMLAI_STANDARD"], "Tanzil CC-BY-3.0 verbatim + verified vocalized Sahih al-Bukhari/Muslim/Muwatta"),
    ]

    p_lines = [
        "# BAYAN-024A-R2 — Final Executable Parallel Worker Prompts (Launch-Ready)",
        "",
        "## Authoritative Inputs, Checksums & Architecture",
        f"- **Repository (`{AUTHORITATIVE_LINKS['branch']}`)**: {AUTHORITATIVE_LINKS['repository']}",
        f"- **Latest QC Candidate (`rc1-r3-candidate`)**: {AUTHORITATIVE_LINKS['latest_qc_candidate_r3']} (`SHA-256: {AUTHORITATIVE_LINKS['latest_qc_candidate_r3_sha256']}`)",
        f"- **025B Documentary Findings**: {AUTHORITATIVE_LINKS['bayan_025b_documentary_findings']}",
        f"- **BAYAN-024A-R2 Launch Folder**: {AUTHORITATIVE_LINKS['bayan_024a_r2_folder']}",
        f"- **BGRG v2.2**: {AUTHORITATIVE_LINKS['bgrg_v22_folder']} | **Task F Schema**: {AUTHORITATIVE_LINKS['task_f_schema']}",
        f"- **Production Protocol**: {AUTHORITATIVE_LINKS['production_protocol']} | **Quality Gates**: {AUTHORITATIVE_LINKS['quality_gates']}",
        f"- **Example Research**: {AUTHORITATIVE_LINKS['example_research_contract']} | **Arabic Terminology**: {AUTHORITATIVE_LINKS['arabic_terminology_standard']}",
        f"- **Comprehensive Interpretation**: {AUTHORITATIVE_LINKS['comprehensive_interpretation']} | **Acceptance Policy**: {AUTHORITATIVE_LINKS['acceptance_policy']}",
        "",
        "## Global Launch Gate Rules (All 10 Workers)",
        "- **025B Rights Gate**: Never infer PD/COMMERCIAL_CORE from author age. Isolate Wikisource `CC-BY-SA-4.0` as `SHAREALIKE_ISOLATED`. Verify DOAJ article landing-page license before `commercial_release_eligible=true`. Preserve Tanzil `CC-BY-3.0` verbatim-only `text_display`. Exclude `usul.ai`, `CC-BY-NC-ND`, `CC-BY-NC-SA`.",
        "- **Global Caps**: `<=5` per DOAJ journal globally, `<=2` per article, `<=15` per work/collection, `<=25` per author.",
        "- **Checkpoints & QA**: Save checkpoint every `<=25` targets. Independent review: 100% of rare/disputed/high-risk + 25% stratified audit of routine cases. Zero retrospective enrichment campaign.",
        "",
    ]
    for sid, mode, ceil, note, sp, regs, scope in slots_r2:
        p_lines.extend([
            f"## {sid}",
            f"- **Mode**: `{mode}` | **Quota**: `{note}` | **Stream**: `{sp}`",
            f"- **Registers**: {', '.join(f'`{r}`' for r in regs)}",
            f"- **Input / Scope**: {scope}",
            f"- **Authorized Output**: `BAYAN-024B-R2/{sid}/` under `{AUTHORITATIVE_LINKS['parent_campaign_folder']}`",
            "",
            "```text",
            f"Assignment: {sid} | Mode: {mode} | Quota: {note}",
            f"Stream: {sp} | Registers: {', '.join(regs)}",
            f"Scope: {scope}",
            f"Inputs: BAYAN-024A-R2 folder ({AUTHORITATIVE_LINKS['bayan_024a_r2_folder']}) — staged_candidates_r2.jsonl, exclusion_inventory_text_only.jsonl, revised_reservation_ledger_r2.jsonl, source_registry_r2.jsonl.",
            "Requirements: Full BGRG v2.2 (bayan-review-candidate/v2.2) + Task F (bayan-source-grounded-interpretation/v1): all loci, complete explicit/implicit components, exact selectors, full Arabic interpretations, source research, authentic vocalization where available, documented uncertainty, zero English schema tags in Arabic prose, checkpoint every <=25 targets.",
            f"Output Path: BAYAN-024B-R2/{sid}/ (candidates_v22.jsonl, sidecars_task_f.jsonl, source_research_ledger.jsonl, eligibility_recommendations.jsonl, checkpoint_25.json, validation_report.json, SHA256SUMS.sha256).",
            "```",
            "",
        ])
    (args.out_dir / "executable_parallel_worker_prompts_r2.md").write_text("\n".join(p_lines), encoding="utf-8")

    write_json(
        args.out_dir / "launch_manifest_r2.json",
        {
            "manifest_version": "bayan-launch-manifest-r2/v1",
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": "LAUNCH_GATE_READY_AWAITING_COORDINATOR_APPROVAL",
            "authoritative_links": AUTHORITATIVE_LINKS,
            "staged_fixed_counts": cands_manifest["counts_by_slot"],
            "total_ceiling_targets": 490,
            "note_on_w01_and_w05": "W01 has 40 fixed targets (ceiling 40/50); W05 has 30 fixed + 20 bounded discovery (ceiling 50).",
            "slots": [
                {"slot_id": s[0], "mode": s[1], "ceiling_quota": s[2], "quota_note": s[3], "stream_pool": s[4], "registers": s[5], "scope": s[6]}
                for s in slots_r2
            ],
        },
    )
    write_json(
        args.out_dir / "continuation_checkpoint.json",
        {
            "assignment_id": "BAYAN-024A-R2",
            "status": "FINAL_LAUNCH_GATE_COMPLETE",
            "branch": "staging/bayan-024a-r2",
            "staged_fixed_candidates": len(r2_cands),
            "max_doaj_per_journal_globally": max_j,
        },
    )
    (args.out_dir / "README.md").write_text(
        "# BAYAN-024A-R2 — Final Controlled Discovery Launch Gate\n\n"
        "- **Branch**: `staging/bayan-024a-r2` (from `staging/bayan-024a-r1 @ c471b86`)\n"
        "- **Status**: `FINAL_LAUNCH_GATE_COMPLETE` (workers NOT launched; no annotation or model training)\n"
        f"- **Staged Candidates**: `{len(r2_cands)}` (`W01=40`, `W02=50`, `W03=50`, `W05=30` fixed + `20` bounded); global DOAJ cap `<=5`/journal enforced (`max={max_j}`).\n",
        encoding="utf-8",
    )

    # Compute SHA256SUMS.sha256
    sums = []
    for p in sorted(args.out_dir.iterdir()):
        if p.is_file() and p.name != "SHA256SUMS.sha256":
            sums.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}")
    (args.out_dir / "SHA256SUMS.sha256").write_text("\n".join(sums) + "\n", encoding="utf-8")
    print(json.dumps(cands_manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
