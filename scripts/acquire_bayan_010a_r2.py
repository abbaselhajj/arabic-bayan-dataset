#!/usr/bin/env python3
"""BAYAN-010A-R2: Deterministic large-scale authentic Arabic corpus acquisition.

Acquires >= 1,000 unique, previously unannotated Arabic target units across:
- CLASSICAL_POETRY (Wikisource pre-1920 Public Domain)
- CLASSICAL_PROSE (Wikisource pre-1920 Public Domain)
- MSA_EXPOSITORY / MSA_LITERARY / MSA_JOURNALISTIC (DOAJ strictly CC-BY-4.0)

Persists incremental checkpoints (~200-250 targets) and writes all deliverables under:
_inbox_from_task/BAYAN-010A-R2/
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import HemistichSpans, PassageRecord, PassageUnit  # noqa: E402
import harvest_raw_pool as hrp  # noqa: E402

OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-010A-R2"
CHECKPOINT_DIR = OUT_DIR / "checkpoints"
BATCH_DIR = OUT_DIR / "annotation_batches"

USER_AGENT = "arabic-bayan-dataset/2.1 (+https://github.com/abbaselhajj/arabic-bayan-dataset; BAYAN-010A-R2)"
WIKISOURCE_API = "https://ar.wikisource.org/w/api.php"
DOAJ_API_BASE = "https://doaj.org/api"

# Verified pre-1920 classical poetry pages on ar.wikisource.org
VERIFIED_CLASSICAL_POETRY_PAGES: List[Dict[str, str]] = [
    {"page": "معلقة امرئ القيس", "doc_work_id": "muallaqat_imru_alqays", "author_id": "auth_imru_alqays", "author_name": "امرؤ القيس (ت. نحو 540م)"},
    {"page": "معلقة زهير بن أبي سلمى", "doc_work_id": "muallaqat_zuhayr", "author_id": "auth_zuhayr_ibn_abi_sulma", "author_name": "زهير بن أبي سلمى (ت. نحو 609م)"},
    {"page": "معلقة طرفة بن العبد", "doc_work_id": "muallaqat_tarafa", "author_id": "auth_tarafa_ibn_alabd", "author_name": "طرفة بن العبد (ت. نحو 569م)"},
    {"page": "معلقة عنترة بن شداد", "doc_work_id": "muallaqat_antara", "author_id": "auth_antara_ibn_shaddad", "author_name": "عنترة بن شداد (ت. نحو 608م)"},
    {"page": "معلقة لبيد بن ربيعة", "doc_work_id": "muallaqat_labid", "author_id": "auth_labid_ibn_rabia", "author_name": "لبيد بن ربيعة (ت. 41هـ)"},
    {"page": "معلقة عمرو بن كلثوم", "doc_work_id": "muallaqat_amr_ibn_kulthum", "author_id": "auth_amr_ibn_kulthum", "author_name": "عمرو بن كلثوم (ت. نحو 584م)"},
    {"page": "معلقة الحارث بن حلزة اليشكري", "doc_work_id": "muallaqat_alharith", "author_id": "auth_alharith_ibn_hilliza", "author_name": "الحارث بن حلزة اليشكري (ت. نحو 580م)"},
    {"page": "معلقة الأعشى", "doc_work_id": "muallaqat_alasha", "author_id": "auth_al_asha", "author_name": "الأعشى ميمون بن قيس (ت. 7هـ)"},
    {"page": "معلقة النابغة الذبياني", "doc_work_id": "muallaqat_alnabigha", "author_id": "auth_al_nabigha_al_dhubyani", "author_name": "النابغة الذبياني (ت. نحو 604م)"},
    {"page": "لامية العرب", "doc_work_id": "lamiyyat_alarab_shanfara", "author_id": "auth_al_shanfara", "author_name": "الشنفرى (ت. نحو 525م)"},
    {"page": "لامية العجم", "doc_work_id": "lamiyyat_alajam_tughrai", "author_id": "auth_al_tughrai", "author_name": "الطغرائي (ت. 515هـ)"},
    {"page": "على قدر أهل العزم تأتي العزائم", "doc_work_id": "diwan_almutanabbi_azaim", "author_id": "auth_al_mutanabbi", "author_name": "أبو الطيب المتنبي (ت. 354هـ)"},
    {"page": "وا حر قلباه ممن قلبه شبم", "doc_work_id": "diwan_almutanabbi_waharra", "author_id": "auth_al_mutanabbi", "author_name": "أبو الطيب المتنبي (ت. 354هـ)"},
    {"page": "أرق على أرق ومثلي يأرق", "doc_work_id": "diwan_almutanabbi_araq", "author_id": "auth_al_mutanabbi", "author_name": "أبو الطيب المتنبي (ت. 354هـ)"},
    {"page": "صنت نفسي عما يدنس نفسي", "doc_work_id": "diwan_albuhturi_suntu_nafsi", "author_id": "auth_al_buhturi", "author_name": "البحتري (ت. 284هـ)"},
    {"page": "أأخي نهنه دمعك المسفوكا", "doc_work_id": "diwan_albuhturi_nahnih", "author_id": "auth_al_buhturi", "author_name": "البحتري (ت. 284هـ)"},
    {"page": "السيف أصدق إنباء من الكتب", "doc_work_id": "diwan_abu_tammam_ammuriyya", "author_id": "auth_abu_tammam", "author_name": "أبو تمام (ت. 231هـ)"},
    {"page": "آلت أمور الشرك شر مآل", "doc_work_id": "diwan_abu_tammam_babak", "author_id": "auth_abu_tammam", "author_name": "أبو تمام (ت. 231هـ)"},
    {"page": "بانت سعاد", "doc_work_id": "banat_suad_kaab", "author_id": "auth_kaab_ibn_zuhayr", "author_name": "كعب بن زهير (ت. 26هـ)"},
    {"page": "غير مجد في ملتي واعتقادي", "doc_work_id": "saqt_alzand_almaarri_ghayru_mujdin", "author_id": "auth_al_maarri", "author_name": "أبو العلاء المعري (ت. 449هـ)"},
    {"page": "ألا في سبيل المجد ما أنا فاعل", "doc_work_id": "saqt_alzand_almaarri_ala_fi_sabil", "author_id": "auth_al_maarri", "author_name": "أبو العلاء المعري (ت. 449هـ)"},
    {"page": "قصيدة البردة (البوصيري)", "doc_work_id": "burda_albusiri", "author_id": "auth_al_busiri", "author_name": "البوصيري (ت. 696هـ)"},
]

# Verified pre-1920 classical prose categories & pages on ar.wikisource.org
VERIFIED_CLASSICAL_PROSE_CATEGORIES: List[Dict[str, str]] = [
    {"category": "تصنيف:مقامات الحريري", "doc_work_id": "maqamat_alhariri", "author_id": "auth_al_hariri", "author_name": "أبو محمد القاسم الحريري (ت. 516هـ)"},
    {"category": "تصنيف:مقامات بديع الزمان الهمذاني", "doc_work_id": "maqamat_alhamadhani", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"category": "تصنيف:كليلة ودمنة", "doc_work_id": "kalila_wa_dimna", "author_id": "auth_ibn_al_muqaffa", "author_name": "عبد الله بن المقفع (ت. 142هـ)"},
    {"category": "تصنيف:نهج البلاغة", "doc_work_id": "nahj_albalagha", "author_id": "auth_sharif_al_radi", "author_name": "الشريف الرضي (ت. 406هـ)"},
]

VERIFIED_CLASSICAL_PROSE_PREFIXES: List[Dict[str, str]] = [
    {"prefix": "مقدمة ابن خلدون/", "doc_work_id": "muqaddimat_ibn_khaldun", "author_id": "auth_ibn_khaldun", "author_name": "عبد الرحمن بن خلدون (ت. 808هـ)"},
    {"prefix": "نهج البلاغة/", "doc_work_id": "nahj_albalagha", "author_id": "auth_sharif_al_radi", "author_name": "الشريف الرضي (ت. 406هـ)"},
]

VERIFIED_CLASSICAL_PROSE_PAGES: List[Dict[str, str]] = [
    {"page": "البيان والتبيين", "doc_work_id": "albayan_wal_tabyin_jahiz", "author_id": "auth_al_jahiz", "author_name": "أبو عثمان الجاحظ (ت. 255هـ)"},
    {"page": "البخلاء/طرائف شتى", "doc_work_id": "albukhala_jahiz", "author_id": "auth_al_jahiz", "author_name": "أبو عثمان الجاحظ (ت. 255هـ)"},
]


def http_get_json_polite(url: str, sleep_s: float = 0.35, retries: int = 4) -> dict:
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        time.sleep(sleep_s * (attempt + 1))
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code == 429:
                time.sleep(2.5 * (attempt + 1))
            elif exc.code in (404, 400):
                raise
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"GET failed for {url}: {last_err}")


def normalize_for_dedup(text: str) -> str:
    """Aggressive Arabic normalization for duplicate & near-duplicate detection."""
    base, _ = project_to_base(text)
    s = base.replace("\u0640", "")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\u0600-\u06FF0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def token_jaccard(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


class DeduplicationIndex:
    """Checks exact, normalized, containment, and near-duplicate overlap."""

    def __init__(self) -> None:
        self.exact_bases: Dict[str, str] = {}
        self.norm_texts: Dict[str, str] = {}
        self.norm_by_len_bucket: Dict[int, List[Tuple[str, str]]] = {}
        self.checked_sources: List[str] = []
        self.unavailable_sources: List[str] = []

    def add_reference(self, text: str, origin: str) -> None:
        if not text or len(text.strip()) < 8:
            return
        try:
            base, _ = project_to_base(text.strip())
        except Exception:
            base = text.strip()
        if base not in self.exact_bases:
            self.exact_bases[base] = origin
        norm = normalize_for_dedup(base)
        if len(norm) >= 10 and norm not in self.norm_texts:
            self.norm_texts[norm] = origin
            bucket = len(norm) // 25
            self.norm_by_len_bucket.setdefault(bucket, []).append((norm, origin))

    def load_jsonl_units(self, path: Path, label: str) -> int:
        if not path.is_file():
            self.unavailable_sources.append(f"{label} ({path})")
            return 0
        count = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            for u in obj.get("units", []):
                txt = u.get("text_base") or u.get("text_display") or u.get("text") or ""
                if txt:
                    self.add_reference(txt, label)
                    count += 1
        self.checked_sources.append(f"{label} ({count} units)")
        return count

    def load_markdown_arabic_lines(self, path: Path, label: str) -> int:
        if not path.is_file():
            self.unavailable_sources.append(f"{label} ({path})")
            return 0
        count = 0
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if len(re.findall(r"[\u0600-\u06FF]", s)) >= 12:
                # strip markdown prefixes
                s_clean = re.sub(r"^[\-\*\d\.\>\s#]+", "", s).strip()
                if len(s_clean) >= 12:
                    self.add_reference(s_clean, label)
                    count += 1
        self.checked_sources.append(f"{label} ({count} lines)")
        return count

    def check_duplicate(self, text_base: str) -> Optional[Tuple[str, str]]:
        if text_base in self.exact_bases:
            return ("EXACT_BASE", self.exact_bases[text_base])
        norm = normalize_for_dedup(text_base)
        if norm in self.norm_texts:
            return ("NORMALIZED_EXACT", self.norm_texts[norm])
        if len(norm) >= 20:
            bucket = len(norm) // 25
            for b in (bucket - 1, bucket, bucket + 1):
                for ref_norm, ref_origin in self.norm_by_len_bucket.get(b, []):
                    if norm in ref_norm or ref_norm in norm:
                        if min(len(norm), len(ref_norm)) >= 20:
                            return ("CONTAINMENT", ref_origin)
                    if token_jaccard(norm, ref_norm) >= 0.85:
                        return ("NEAR_DUPLICATE_JACCARD", ref_origin)
        return None


def classify_sampling_stratum(
    text_base: str,
    unit_kind: str,
    register: str,
    has_context: bool,
    idx_in_source: int,
) -> Tuple[str, str]:
    """Deterministic lexical/structural stratum heuristic (NOT rhetorical ground truth)."""
    # Rare family lexical cues (kinaya / majaz mursal / majaz aqli)
    rare_cues = (
        "الرماد", "النجاد", "الضحى", "الأيادي", "الرقاب", "القرية",
        "سالت", "بنو", "بنى الأمير", "نهر", "عيون", "كأس", "يد ", "وجه ",
    )
    if any(c in text_base for c in rare_cues):
        return ("RARE_FAMILY_CANDIDATE", "Lexical/idiomatic cue compatible with kinaya or majaz mursal/aqli")

    # Simile / comparison particles
    sim_cues = ("كأن", "مثل", "شبه", "يحكي", "يضاهي", "كال", "كأنما")
    has_sim = any(c in text_base for c in sim_cues)
    if has_sim and register.startswith("MSA_"):
        return ("POTENTIAL_HARD_NEGATIVE", "Expository MSA with simile/comparison particle (often literal taxonomic)")
    if has_sim:
        return ("FIGURATIVE_ENRICHED", "Contains comparison/simile particle in literary register")

    if len(text_base) >= 110 and ("،" in text_base or "؛" in text_base or unit_kind == "POETIC_BAYT"):
        return ("MULTI_LOCUS_CANDIDATE", "Extended multi-clause unit suitable for multi-locus inspection")

    if has_context and any(p in text_base for p in ("هذا ", "هذه ", "ذلك ", "تلك ", "هو ", "هي ", "هم ")):
        return ("CONTEXT_DEPENDENT", "Contains anaphoric/demonstrative reference relying on adjacent context")

    if idx_in_source % 5 == 0:
        return ("NATURAL", "Uniform baseline sample from source sequence")

    return ("NATURAL", "Baseline authentic sample")


def fetch_wikisource_category_pages(category: str, limit: int = 60) -> List[str]:
    d = http_get_json_polite(
        f"{WIKISOURCE_API}?" + urllib.parse.urlencode({
            "action": "query",
            "list": "categorymembers",
            "cmtitle": category,
            "cmnamespace": 0,
            "cmlimit": limit,
            "format": "json",
        })
    )
    return [x["title"] for x in d.get("query", {}).get("categorymembers", [])]


def fetch_wikisource_prefix_pages(prefix: str, limit: int = 60) -> List[str]:
    d = http_get_json_polite(
        f"{WIKISOURCE_API}?" + urllib.parse.urlencode({
            "action": "query",
            "list": "allpages",
            "apprefix": prefix,
            "aplimit": limit,
            "format": "json",
        })
    )
    return [x["title"] for x in d.get("query", {}).get("allpages", [])]


def fetch_wikisource_revisions_polite(titles: Sequence[str]) -> Dict[str, Tuple[int, str]]:
    out: Dict[str, Tuple[int, str]] = {}
    for i in range(0, len(titles), 10):
        batch = titles[i : i + 10]
        d = http_get_json_polite(
            f"{WIKISOURCE_API}?" + urllib.parse.urlencode({
                "action": "query",
                "titles": "|".join(batch),
                "prop": "revisions",
                "rvprop": "ids|content",
                "rvslots": "main",
                "redirects": 1,
                "format": "json",
            })
        )
        for p in d.get("query", {}).get("pages", {}).values():
            if "missing" in p:
                continue
            revs = p.get("revisions", [])
            if not revs:
                continue
            revid = int(revs[0].get("revid", 0))
            content = revs[0].get("slots", {}).get("main", {}).get("*", "")
            if content:
                out[p["title"]] = (revid, content)
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="BAYAN-010A-R2 large-scale Arabic corpus acquisition.")
    parser.add_argument("--poetry-target", type=int, default=420)
    parser.add_argument("--prose-target", type=int, default=320)
    parser.add_argument("--msa-target", type=int, default=320)
    args = parser.parse_args(argv)

    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    hrp._prefer_ipv4_getaddrinfo()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CHECKPOINT_DIR.mkdir(parents=True, exist_ok=True)
    BATCH_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Build deduplication index
    dedup = DeduplicationIndex()
    for p in hrp.discover_annotated_store_paths(REPO_ROOT):
        dedup.load_jsonl_units(p, f"historical_store:{p.parent.name}")
    dedup.load_jsonl_units(REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl", "existing_raw_pool")
    dedup.load_jsonl_units(Path("/tmp/bayan_dedup_refs/gold_batch04_passages.jsonl"), "batch04")
    dedup.load_jsonl_units(
        REPO_ROOT / "_inbox_from_task" / "BAYAN-010A-R1" / "BAYAN-009B_internal_calibration_candidates.jsonl",
        "bayan_009b_calibration",
    )
    dedup.load_markdown_arabic_lines(Path("/tmp/bayan_dedup_refs/BAYAN-007A_BLIND_INPUT.md"), "bayan_007a_blind")
    dedup.load_markdown_arabic_lines(Path("/tmp/bayan_dedup_refs/BAYAN-007A_REFERENCE_KEY.md"), "bayan_007a_refkey")
    for p in sorted(Path("/tmp/bayan_dedup_refs/010D").glob("*.jsonl")):
        dedup.load_jsonl_units(p, f"bayan_010d:{p.name}")
    dedup.unavailable_sources.extend(["BAYAN-010B (Drive folder empty)", "BAYAN-010C (Drive folder empty)"])

    source_registry: List[dict] = []
    raw_candidates: List[dict] = []
    rights_pending: List[dict] = []
    duplicates: List[dict] = []
    failures: List[dict] = []
    checkpoint_files: List[str] = []

    reg_counts: Counter = Counter()
    stratum_counts: Counter = Counter()
    distinct_works: Set[str] = set()
    seen_passage_ids: Set[str] = set()
    checkpoint_idx = 0

    def maybe_save_checkpoint(force: bool = False) -> None:
        nonlocal checkpoint_idx
        if force or (len(raw_candidates) > 0 and len(raw_candidates) % 220 == 0):
            checkpoint_idx += 1
            cp_path = CHECKPOINT_DIR / f"checkpoint_{checkpoint_idx:03d}.jsonl"
            cp_path.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in raw_candidates),
                encoding="utf-8",
            )
            checkpoint_files.append(str(cp_path.relative_to(REPO_ROOT)))
            print(f"[checkpoint] Saved {len(raw_candidates)} targets -> {cp_path.name}", flush=True)

    def try_add_candidate(
        *,
        doc_work_id: str,
        author_id: Optional[str],
        author_name: Optional[str],
        work_title: str,
        edition_or_rev: str,
        source_url: str,
        locator: str,
        stream_pool: str,
        license_tier: str,
        license_spdx: str,
        rights_status: str,
        rights_evidence: str,
        text_register: str,
        units: List[PassageUnit],
        target_unit_id: str,
        stratum: str,
        stratum_rationale: str,
    ) -> bool:
        target_unit = next(u for u in units if u.unit_id == target_unit_id)
        dup = dedup.check_duplicate(target_unit.text_base)
        if dup is not None:
            duplicates.append({
                "doc_work_id": doc_work_id,
                "source_url": source_url,
                "locator": locator,
                "text_register": text_register,
                "text_display": target_unit.text_display,
                "text_base": target_unit.text_base,
                "match_type": dup[0],
                "matched_origin": dup[1],
            })
            return False

        pid = compute_passage_id(doc_work_id, text_register, units)
        if pid in seen_passage_ids:
            return False
        seen_passage_ids.add(pid)
        prov = f"{edition_or_rev} | {source_url} | {locator}"
        # Validate against PassageRecord schema
        rec_obj = PassageRecord(
            passage_id=pid,
            doc_work_id=doc_work_id,
            author_id=author_id,
            split_cluster_id=f"cl_{doc_work_id}",
            stream_pool=stream_pool,
            license_tier=license_tier,
            license_spdx=license_spdx,
            source_provenance=prov,
            text_register=text_register,
            units=units,
        )

        source_checksum = hashlib.sha256(target_unit.text_display.encode("utf-8")).hexdigest()
        record = {
            **rec_obj.model_dump(mode="json", exclude_none=True),
            "target_unit_id": target_unit_id,
            "target_text_display": target_unit.text_display,
            "target_text_base": target_unit.text_base,
            "sampling_stratum": stratum,
            "sampling_rationale": stratum_rationale,
            "provenance_detail": {
                "source_id": doc_work_id,
                "author_name": author_name,
                "work_title": work_title,
                "edition_or_revision": edition_or_rev,
                "source_url": source_url,
                "locator": locator,
                "retrieval_date_utc": start_utc,
                "target_sha256": source_checksum,
                "license_declaration": license_spdx,
                "license_evidence": rights_evidence,
                "rights_status": rights_status,
            },
        }
        dedup.add_reference(target_unit.text_base, f"new:{doc_work_id}:{pid}")
        raw_candidates.append(record)
        reg_counts[text_register] += 1
        stratum_counts[stratum] += 1
        distinct_works.add(doc_work_id)
        maybe_save_checkpoint()
        return True

    # 2. Acquire Classical Poetry from Wikisource (pre-1920 PD)
    print("=== Step 2A: Classical Poetry (Wikisource PD) ===", flush=True)
    poetry_titles = [s["page"] for s in VERIFIED_CLASSICAL_POETRY_PAGES]
    poetry_meta = {s["page"]: s for s in VERIFIED_CLASSICAL_POETRY_PAGES}
    try:
        poetry_revs = fetch_wikisource_revisions_polite(poetry_titles)
    except Exception as exc:
        poetry_revs = {}
        failures.append({"source": "wikisource_poetry_batch", "error": str(exc)})

    for title, (revid, wikitext) in poetry_revs.items():
        if reg_counts["CLASSICAL_POETRY"] >= args.poetry_target:
            break
        meta = poetry_meta.get(title)
        if not meta:
            continue
        bayts = hrp.extract_wikisource_poetic_bayts(wikitext)
        encoded_title = urllib.parse.quote(title.replace(" ", "_"))
        src_url = f"https://ar.wikisource.org/wiki/{encoded_title}"
        source_registry.append({
            "source_id": meta["doc_work_id"],
            "work_title": title,
            "author_name": meta["author_name"],
            "register": "CLASSICAL_POETRY",
            "url": src_url,
            "revision_id": revid,
            "bayts_extracted": len(bayts),
            "rights_status": "VERIFIED_COMMERCIAL_CORE",
            "license_spdx": "Public-Domain",
        })
        # Clean bayts first
        clean_bayts: List[Tuple[int, str, str, str, str]] = []
        for b_idx, (sadr_raw, ajuz_raw) in enumerate(bayts, start=1):
            sadr = hrp.normalize_arabic_surface(sadr_raw)
            ajuz = hrp.normalize_arabic_surface(ajuz_raw)
            if not sadr or not ajuz:
                continue
            disp = f"{sadr}   {ajuz}"
            if not hrp.is_clean_fusha_unit(disp, min_chars=14, max_chars=200):
                continue
            s_base, _ = project_to_base(sadr)
            a_base, _ = project_to_base(ajuz)
            t_base, _ = project_to_base(disp)
            if t_base != f"{s_base}   {a_base}":
                continue
            clean_bayts.append((b_idx, disp, t_base, s_base, a_base))

        for pos, (b_idx, disp, t_base, s_base, a_base) in enumerate(clean_bayts):
            if reg_counts["CLASSICAL_POETRY"] >= args.poetry_target:
                break
            units: List[PassageUnit] = []
            u_idx = 0
            if pos > 0:
                _, p_disp, p_base, p_s, p_a = clean_bayts[pos - 1]
                units.append(PassageUnit(
                    unit_id="u_prev",
                    unit_index=u_idx,
                    unit_kind="POETIC_BAYT",
                    text_display=p_disp,
                    text_base=p_base,
                    hemistich_spans=HemistichSpans(sadr=(0, len(p_s)), ajuz=(len(p_s) + 3, len(p_base))),
                ))
                u_idx += 1
            units.append(PassageUnit(
                unit_id="u_target",
                unit_index=u_idx,
                unit_kind="POETIC_BAYT",
                text_display=disp,
                text_base=t_base,
                hemistich_spans=HemistichSpans(sadr=(0, len(s_base)), ajuz=(len(s_base) + 3, len(t_base))),
            ))
            u_idx += 1
            if pos + 1 < len(clean_bayts):
                _, n_disp, n_base, n_s, n_a = clean_bayts[pos + 1]
                units.append(PassageUnit(
                    unit_id="u_next",
                    unit_index=u_idx,
                    unit_kind="POETIC_BAYT",
                    text_display=n_disp,
                    text_base=n_base,
                    hemistich_spans=HemistichSpans(sadr=(0, len(n_s)), ajuz=(len(n_s) + 3, len(n_base))),
                ))

            stratum, rationale = classify_sampling_stratum(
                t_base, "POETIC_BAYT", "CLASSICAL_POETRY", len(units) > 1, pos
            )
            try_add_candidate(
                doc_work_id=meta["doc_work_id"],
                author_id=meta["author_id"],
                author_name=meta["author_name"],
                work_title=title,
                edition_or_rev=f"Wikisource-PD-Pre1920 | revid={revid}",
                source_url=src_url,
                locator=f"bayt:{b_idx}",
                stream_pool="ENRICHED_TRAIN_DIAGNOSTIC" if stratum != "NATURAL" else "NATURAL_PREVALENCE_BENCHMARK",
                license_tier="COMMERCIAL_CORE",
                license_spdx="Public-Domain",
                rights_status="VERIFIED_PUBLIC_DOMAIN",
                rights_evidence=f"Pre-1920 classical author ({meta['author_name']}) on ar.wikisource.org",
                text_register="CLASSICAL_POETRY",
                units=units,
                target_unit_id="u_target",
                stratum=stratum,
                stratum_rationale=rationale,
            )

    print(f"Poetry acquired: {reg_counts['CLASSICAL_POETRY']}", flush=True)

    # 3. Acquire Classical Prose from Wikisource (pre-1920 PD)
    print("=== Step 2B: Classical Prose (Wikisource PD) ===", flush=True)
    prose_entries: List[Dict[str, str]] = list(VERIFIED_CLASSICAL_PROSE_PAGES)
    for cat_spec in VERIFIED_CLASSICAL_PROSE_CATEGORIES:
        try:
            pages = fetch_wikisource_category_pages(cat_spec["category"], limit=60)
            for pg in pages:
                if pg == cat_spec["category"].replace("تصنيف:", ""):
                    continue
                prose_entries.append({
                    "page": pg,
                    "doc_work_id": cat_spec["doc_work_id"],
                    "author_id": cat_spec["author_id"],
                    "author_name": cat_spec["author_name"],
                })
        except Exception as exc:
            failures.append({"source": cat_spec["category"], "error": str(exc)})

    for pref_spec in VERIFIED_CLASSICAL_PROSE_PREFIXES:
        try:
            pages = fetch_wikisource_prefix_pages(pref_spec["prefix"], limit=50)
            for pg in pages:
                prose_entries.append({
                    "page": pg,
                    "doc_work_id": pref_spec["doc_work_id"],
                    "author_id": pref_spec["author_id"],
                    "author_name": pref_spec["author_name"],
                })
        except Exception as exc:
            failures.append({"source": pref_spec["prefix"], "error": str(exc)})

    # Deduplicate page titles
    seen_prose_pages: Set[str] = set()
    unique_prose_entries: List[Dict[str, str]] = []
    for ent in prose_entries:
        if ent["page"] not in seen_prose_pages:
            seen_prose_pages.add(ent["page"])
            unique_prose_entries.append(ent)

    prose_meta = {e["page"]: e for e in unique_prose_entries}
    prose_revs = fetch_wikisource_revisions_polite([e["page"] for e in unique_prose_entries])

    for title, (revid, wikitext) in prose_revs.items():
        if reg_counts["CLASSICAL_PROSE"] >= args.prose_target:
            break
        meta = prose_meta.get(title)
        if not meta:
            continue
        paras = hrp.extract_wikisource_prose_paragraphs(wikitext)
        encoded_title = urllib.parse.quote(title.replace(" ", "_"))
        src_url = f"https://ar.wikisource.org/wiki/{encoded_title}"
        source_registry.append({
            "source_id": meta["doc_work_id"],
            "work_title": title,
            "author_name": meta["author_name"],
            "register": "CLASSICAL_PROSE",
            "url": src_url,
            "revision_id": revid,
            "paragraphs_extracted": len(paras),
            "rights_status": "VERIFIED_COMMERCIAL_CORE",
            "license_spdx": "Public-Domain",
        })
        per_page_added = 0
        for p_idx, para in enumerate(paras):
            if reg_counts["CLASSICAL_PROSE"] >= args.prose_target or per_page_added >= 8:
                break
            sents = [
                hrp.normalize_arabic_surface(s)
                for s in hrp.split_prose_sentences(para, max_len=240)
            ]
            clean_sents: List[Tuple[str, str]] = []
            for s in sents:
                if hrp.is_clean_fusha_unit(s, min_chars=22, max_chars=240):
                    sb, _ = project_to_base(s)
                    clean_sents.append((s, sb))
            if not clean_sents:
                continue
            for s_idx, (disp, t_base) in enumerate(clean_sents):
                if reg_counts["CLASSICAL_PROSE"] >= args.prose_target or per_page_added >= 8:
                    break
                units: List[PassageUnit] = []
                u_idx = 0
                if s_idx > 0:
                    p_disp, p_base = clean_sents[s_idx - 1]
                    units.append(PassageUnit(
                        unit_id="u_prev", unit_index=u_idx, unit_kind="PROSE_SENTENCE",
                        text_display=p_disp, text_base=p_base,
                    ))
                    u_idx += 1
                units.append(PassageUnit(
                    unit_id="u_target", unit_index=u_idx, unit_kind="PROSE_SENTENCE",
                    text_display=disp, text_base=t_base,
                ))
                u_idx += 1
                if s_idx + 1 < len(clean_sents):
                    n_disp, n_base = clean_sents[s_idx + 1]
                    units.append(PassageUnit(
                        unit_id="u_next", unit_index=u_idx, unit_kind="PROSE_SENTENCE",
                        text_display=n_disp, text_base=n_base,
                    ))
                stratum, rationale = classify_sampling_stratum(
                    t_base, "PROSE_SENTENCE", "CLASSICAL_PROSE", len(units) > 1, s_idx
                )
                if try_add_candidate(
                    doc_work_id=meta["doc_work_id"],
                    author_id=meta["author_id"],
                    author_name=meta["author_name"],
                    work_title=title,
                    edition_or_rev=f"Wikisource-PD-Pre1920 | revid={revid}",
                    source_url=src_url,
                    locator=f"para:{p_idx+1}/sent:{s_idx+1}",
                    stream_pool="ENRICHED_TRAIN_DIAGNOSTIC" if stratum != "NATURAL" else "NATURAL_PREVALENCE_BENCHMARK",
                    license_tier="COMMERCIAL_CORE",
                    license_spdx="Public-Domain",
                    rights_status="VERIFIED_PUBLIC_DOMAIN",
                    rights_evidence=f"Pre-1920 classical author ({meta['author_name']}) on ar.wikisource.org",
                    text_register="CLASSICAL_PROSE",
                    units=units,
                    target_unit_id="u_target",
                    stratum=stratum,
                    stratum_rationale=rationale,
                ):
                    per_page_added += 1

    print(f"Classical prose acquired: {reg_counts['CLASSICAL_PROSE']}", flush=True)

    # 4. Acquire Modern Standard Arabic from DOAJ (strictly CC-BY-4.0)
    print("=== Step 2C: Modern Standard Arabic (DOAJ CC-BY-4.0) ===", flush=True)
    journals = hrp.discover_doaj_cc_by_arabic_journals(max_journals=100)
    msa_total = lambda: reg_counts["MSA_EXPOSITORY"] + reg_counts["MSA_LITERARY"] + reg_counts["MSA_JOURNALISTIC"]

    for j in journals:
        if msa_total() >= args.msa_target:
            break
        issn = j["issn"]
        j_title = j["title"]
        j_lower = j_title.lower()
        if any(k in j_lower for k in ("adab", "literature", "arabic", "islamic", "balagha", "humanities", "arts", "لغ", "أدب")):
            register = "MSA_LITERARY"
        elif any(k in j_lower for k in ("media", "journalism", "communication", "إعلام", "صحاف")):
            register = "MSA_JOURNALISTIC"
        else:
            register = "MSA_EXPOSITORY"

        art_url = f"{DOAJ_API_BASE}/search/articles/issn:{urllib.parse.quote(issn)}?page=1&pageSize=30"
        try:
            data = http_get_json_polite(art_url, sleep_s=0.25)
        except Exception as exc:
            failures.append({"source": f"doaj:{issn}", "error": str(exc)})
            continue

        articles = data.get("results", [])
        source_registry.append({
            "source_id": f"doaj_{issn.replace('-', '')}",
            "work_title": j_title,
            "author_name": None,
            "register": register,
            "url": f"https://doaj.org/toc/{issn}",
            "articles_fetched": len(articles),
            "rights_status": "VERIFIED_COMMERCIAL_CORE",
            "license_spdx": "CC-BY-4.0",
        })

        per_journal_added = 0
        for art in articles:
            if msa_total() >= args.msa_target or per_journal_added >= 20:
                break
            bib = art.get("bibjson", {})
            abstract = (bib.get("abstract") or "").strip()
            if not abstract or len(re.findall(r"[\u0600-\u06FF]", abstract)) < 35:
                continue

            # Verify article-level license if present
            art_lics = [str(l.get("type", "")).strip() for l in bib.get("license", [])]
            if art_lics and not any(l.upper() in ("CC BY", "CC-BY", "CC BY 4.0", "CC-BY-4.0") for l in art_lics):
                rights_pending.append({
                    "source_id": f"doaj_{issn.replace('-', '')}",
                    "article_id": art.get("id"),
                    "title": bib.get("title"),
                    "license_declared": art_lics,
                    "reason": "Article-level license differs from CC-BY-4.0; routed to rights_pending",
                })
                continue

            prov_pair = hrp._extract_article_provenance_and_id(art, issn)
            if not prov_pair:
                continue
            art_prov, work_id = prov_pair
            art_title = str(bib.get("title") or j_title)
            sents = [
                hrp.normalize_arabic_surface(s)
                for s in hrp.split_prose_sentences(abstract, max_len=240)
            ]
            clean_sents: List[Tuple[str, str]] = []
            for s in sents:
                if hrp.is_clean_fusha_unit(s, min_chars=24, max_chars=240):
                    sb, _ = project_to_base(s)
                    clean_sents.append((s, sb))
            if not clean_sents:
                continue

            for s_idx, (disp, t_base) in enumerate(clean_sents):
                if msa_total() >= args.msa_target or per_journal_added >= 20:
                    break
                units: List[PassageUnit] = []
                u_idx = 0
                if s_idx > 0:
                    p_disp, p_base = clean_sents[s_idx - 1]
                    units.append(PassageUnit(
                        unit_id="u_prev", unit_index=u_idx, unit_kind="PROSE_SENTENCE",
                        text_display=p_disp, text_base=p_base,
                    ))
                    u_idx += 1
                units.append(PassageUnit(
                    unit_id="u_target", unit_index=u_idx, unit_kind="PROSE_SENTENCE",
                    text_display=disp, text_base=t_base,
                ))
                u_idx += 1
                if s_idx + 1 < len(clean_sents):
                    n_disp, n_base = clean_sents[s_idx + 1]
                    units.append(PassageUnit(
                        unit_id="u_next", unit_index=u_idx, unit_kind="PROSE_SENTENCE",
                        text_display=n_disp, text_base=n_base,
                    ))
                stratum, rationale = classify_sampling_stratum(
                    t_base, "PROSE_SENTENCE", register, len(units) > 1, s_idx
                )
                if try_add_candidate(
                    doc_work_id=work_id,
                    author_id=None,
                    author_name=None,
                    work_title=art_title,
                    edition_or_rev=f"DOAJ-CC-BY-4.0 | issn:{issn}",
                    source_url=f"https://doaj.org/article/{art.get('id', '')}",
                    locator=f"abstract/sent:{s_idx+1}",
                    stream_pool="ENRICHED_TRAIN_DIAGNOSTIC" if stratum != "NATURAL" else "NATURAL_PREVALENCE_BENCHMARK",
                    license_tier="COMMERCIAL_CORE",
                    license_spdx="CC-BY-4.0",
                    rights_status="VERIFIED_CC_BY_4_0",
                    rights_evidence=art_prov,
                    text_register=register,
                    units=units,
                    target_unit_id="u_target",
                    stratum=stratum,
                    stratum_rationale=rationale,
                ):
                    per_journal_added += 1

    maybe_save_checkpoint(force=True)
    end_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 5. Write deliverables
    (OUT_DIR / "source_registry.jsonl").write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in source_registry),
        encoding="utf-8",
    )
    (OUT_DIR / "raw_candidates.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in raw_candidates),
        encoding="utf-8",
    )
    (OUT_DIR / "rights_pending.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rights_pending),
        encoding="utf-8",
    )
    (OUT_DIR / "duplicate_registry.jsonl").write_text(
        "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in duplicates),
        encoding="utf-8",
    )

    # Disjoint blind annotation batches (~50 records each, no heuristic rationale)
    batch_files: List[str] = []
    batch_size = 50
    for b_idx, start in enumerate(range(0, len(raw_candidates), batch_size), start=1):
        chunk = raw_candidates[start : start + batch_size]
        b_path = BATCH_DIR / f"batch_{b_idx:03d}.jsonl"
        lines: List[str] = []
        for r in chunk:
            blind_rec = {
                "batch_id": f"bayan_010a_r2_batch_{b_idx:03d}",
                "passage_id": r["passage_id"],
                "target_unit_id": r["target_unit_id"],
                "target_text_display": r["target_text_display"],
                "target_text_base": r["target_text_base"],
                "units": r["units"],
                "doc_work_id": r["doc_work_id"],
                "author_id": r.get("author_id"),
                "split_cluster_id": r["split_cluster_id"],
                "text_register": r["text_register"],
                "sampling_stratum": r["sampling_stratum"],
                "license_tier": r["license_tier"],
                "license_spdx": r["license_spdx"],
                "rights_status": r["provenance_detail"]["rights_status"],
                "source_provenance": r["source_provenance"],
            }
            lines.append(json.dumps(blind_rec, ensure_ascii=False) + "\n")
        b_path.write_text("".join(lines), encoding="utf-8")
        batch_files.append(str(b_path.relative_to(REPO_ROOT)))

    manifest = {
        "task": "BAYAN-010A-R2",
        "start_utc": start_utc,
        "end_utc": end_utc,
        "dedup_checked_sources": dedup.checked_sources,
        "dedup_unavailable_sources": dedup.unavailable_sources,
        "checkpoints": checkpoint_files,
        "annotation_batches": batch_files,
        "failures": failures,
    }
    (OUT_DIR / "acquisition_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    summary = {
        "task": "BAYAN-010A-R2",
        "start_utc": start_utc,
        "end_utc": end_utc,
        "sources_accessed": len(source_registry),
        "source_retrieval_failures": len(failures),
        "distinct_source_works": len(distinct_works),
        "raw_passages_acquired": len(raw_candidates),
        "unique_target_units_acquired": len(raw_candidates),
        "counts_by_register": dict(reg_counts),
        "counts_by_stratum": dict(stratum_counts),
        "duplicate_exclusions": len(duplicates),
        "verified_rights_count": len(raw_candidates),
        "pending_rights_count": len(rights_pending),
        "annotation_batches_produced": len(batch_files),
        "checkpoints_persisted": len(checkpoint_files),
    }
    (OUT_DIR / "production_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
