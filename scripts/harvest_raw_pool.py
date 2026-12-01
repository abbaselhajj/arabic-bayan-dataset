#!/usr/bin/env python3
"""Deterministic Phase-2 raw passage pool harvester (`COMMERCIAL_CORE` only).

Fetches unannotated Layer-1 `PassageRecord` objects into `data/raw_pool/passages_raw.jsonl`
from two 100% commercial-clean sources:

1. **Classical Fuṣḥā (`Public-Domain` pre-1920, ~30 passages):**
   - Arabic Wikisource MediaWiki API (`https://ar.wikisource.org/w/api.php`)
   - Verified pre-1920 Public-Domain works:
     * *Kalīla wa Dimna* (1816 Paris Silvestre de Sacy edition & classical chapters, Ibn al-Muqaffaʿ, d. 759 CE)
     * *Al-Amālī* (Abū ʿAlī al-Qālī, d. 967 CE, Būlāq 1324 AH / 1906 CE edition)
     * Pre-Islamic *Muʿallaqāt* (Imruʾ al-Qays, Zuhayr ibn Abī Sulmā, Ṭarafa ibn al-ʿAbd)
   - Stores exact Wikisource page URL + `revid` in `source_provenance`.

2. **Modern Standard Arabic (`CC-BY-4.0`, ~30 passages):**
   - DOAJ API (`https://doaj.org/api/search/journals/...` + `https://doaj.org/api/search/articles/...`)
   - Strictly verifies `bibjson.language` includes Arabic AND `bibjson.license` is pure `CC BY` 4.0,
     programmatically rejecting any `NC`, `ND`, or `SA` flag or URL substring.
   - Extracts clean Arabic prose sentences (1–3 units per passage), normalizes Persian
     ye/kaf (`ی`->`ي`, `ک`->`ك`), rejects dialectal markers and non-Arabic noise,
     and stores exact DOI + article URL + DOAJ ID in `source_provenance`.
"""

import argparse
from collections import Counter
import html
import json
from pathlib import Path
import re
import socket
import sys
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import (  # noqa: E402
    HemistichSpans,
    PassageRecord,
    PassageUnit,
    TextRegister,
)

USER_AGENT = (
    "ArabicBayanDatasetHarvester/2.1 "
    "(+https://github.com/abbaselhajj/arabic-bayan-dataset; COMMERCIAL_CORE)"
)

WIKISOURCE_API = "https://ar.wikisource.org/w/api.php"
DOAJ_API_BASE = "https://doaj.org/api"

# Verified pre-1920 Public-Domain Classical Fuṣḥā sources on Arabic Wikisource
CLASSICAL_WIKISOURCE_SOURCES: List[Dict[str, str]] = [
    {
        "page": "كليلة ودمنة (1816)/باب الحمامة المطوقة",
        "doc_work_id": "kalila_wa_dimna_1816_hamama",
        "author_id": "auth_ibn_al_muqaffa",
        "cluster_prefix": "cl_ws_kalila1816_hamama",
        "register": "CLASSICAL_PROSE",
        "mode": "html_prose",
        "max_passages": 6,
    },
    {
        "page": "كليلة ودمنة/باب الفحص عن أمر دمنة",
        "doc_work_id": "kalila_wa_dimna_fahs_dimna",
        "author_id": "auth_ibn_al_muqaffa",
        "cluster_prefix": "cl_ws_kalila_fahs",
        "register": "CLASSICAL_PROSE",
        "mode": "html_prose",
        "max_passages": 5,
    },
    {
        "page": "كليلة ودمنة/باب البوم والغربان",
        "doc_work_id": "kalila_wa_dimna_bum_ghirban",
        "author_id": "auth_ibn_al_muqaffa",
        "cluster_prefix": "cl_ws_kalila_bum",
        "register": "CLASSICAL_PROSE",
        "mode": "html_prose",
        "max_passages": 5,
    },
    {
        "page": "الأمالي (القالي)/الجزء الأول",
        "doc_work_id": "amali_alqali_vol1_bulaq1906",
        "author_id": "auth_abu_ali_alqali",
        "cluster_prefix": "cl_ws_amali_qali_v1",
        "register": "CLASSICAL_PROSE",
        "mode": "html_prose",
        "max_passages": 6,
    },
    {
        "page": "معلقة امرئ القيس",
        "doc_work_id": "muallaqat_imru_alqays",
        "author_id": "auth_imru_alqays",
        "cluster_prefix": "cl_ws_muallaqa_imru",
        "register": "CLASSICAL_POETRY",
        "mode": "wikitext_poetry",
        "max_passages": 3,
    },
    {
        "page": "معلقة زهير بن أبي سلمى",
        "doc_work_id": "muallaqat_zuhayr",
        "author_id": "auth_zuhayr_ibn_abi_sulma",
        "cluster_prefix": "cl_ws_muallaqa_zuhayr",
        "register": "CLASSICAL_POETRY",
        "mode": "wikitext_poetry",
        "max_passages": 3,
    },
    {
        "page": "معلقة طرفة بن العبد",
        "doc_work_id": "muallaqat_tarafa",
        "author_id": "auth_tarafa_ibn_alabd",
        "cluster_prefix": "cl_ws_muallaqa_tarafa",
        "register": "CLASSICAL_POETRY",
        "mode": "wikitext_poetry",
        "max_passages": 2,
    },
]

# Orthographic normalization for Persian/Urdu Arabic-script codepoints common in EKB/DOAJ metadata
ORTHO_CHAR_MAP = str.maketrans(
    {
        "\u06cc": "\u064a",  # Farsi Yeh (ی) -> Arabic Yeh (ي)
        "\u06a9": "\u0643",  # Keheh (ک) -> Arabic Kaf (ك)
        "\u06c1": "\u0647",  # Heh Goal (ہ) -> Arabic Heh (ه)
        "\u06be": "\u0647",  # Heh Doachashmee -> Arabic Heh (ه)
    }
)

ARABIC_LETTER_RE = re.compile(r"[\u0621-\u064A]")
LATIN_LETTER_RE = re.compile(r"[A-Za-z]")

# High-precision dialectal markers to reject non-Fuṣḥā sentences
DIALECT_TOKEN_RE = re.compile(
    r"(?<![\u0621-\u064A])"
    r"(?:عشان|علشان|دلوقتي|كده|عايز|عاوز|إزيك|بتاع|اللي|مش|برضه|هيك|شنو|ليش|وايد|أكو|ماكو)"
    r"(?![\u0621-\u064A])"
)

# Broken PDF/OCR single-letter split detector (e.g. "الإس ا رئيلي", "نفر ق"):
# Rejects isolated single Arabic letters flanked by whitespace/punctuation (excluding standalone conjunction 'و').
PDF_SINGLE_LETTER_SPLIT_RE = re.compile(
    r"(?:^|[\s،؛:.!؟?])[\u0621-\u0647\u0649-\u064A](?=$|[\s،؛:.!؟?])"
)

META_HEADER_PREFIXES = (
    "هدف البحث",
    "أهداف البحث",
    "ملخص البحث",
    "الملخص:",
    "الكلمات المفتاحية",
    "تاريخ الاستلام",
    "المستخلص",
    "هذه المقالة بعنوان",
    "هذا البحث بعنوان",
)


def _prefer_ipv4_getaddrinfo() -> None:
    """Prefer IPv4 sockets when the sandbox container lacks an IPv6 route."""
    orig_getaddrinfo = socket.getaddrinfo

    def ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
        res = orig_getaddrinfo(host, port, family, type, proto, flags)
        v4 = [r for r in res if r[0] == socket.AF_INET]
        return v4 if v4 else res

    socket.getaddrinfo = ipv4_first  # type: ignore[assignment]


def http_get_json(url: str, timeout: int = 25) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def normalize_arabic_surface(raw: str) -> str:
    txt = html.unescape(raw).translate(ORTHO_CHAR_MAP)
    txt = sanitize_display_text(txt)
    txt = re.sub(r"[ \t\r\n]+", " ", txt).strip()
    return sanitize_display_text(txt)


def has_broken_pdf_letter_splits(text: str) -> bool:
    """Return True if `text` contains broken PDF single-letter splits (e.g. `الإس ا رئيلي` or `نفر ق`)."""
    base, _ = project_to_base(normalize_arabic_surface(text))
    return PDF_SINGLE_LETTER_SPLIT_RE.search(base) is not None


def is_clean_fusha_unit(
    text_display: str,
    min_chars: int = 35,
    max_chars: int = 340,
    allow_digits: bool = True,
) -> bool:
    if not (min_chars <= len(text_display) <= max_chars):
        return False
    base, _ = project_to_base(text_display)
    if len(base) < min_chars - 10:
        return False
    ar_count = len(ARABIC_LETTER_RE.findall(base))
    lat_count = len(LATIN_LETTER_RE.findall(base))
    if ar_count < 25 or lat_count > 0:
        return False
    if not allow_digits and re.search(r"[0-9\u0660-\u0669]", base):
        return False
    # Reject editorial brackets, URLs, or residual markup
    if any(tok in base for tok in ("http", "www", "{{", "}}", "[[", "]]", "ﷺ", "|", "_")):
        return False
    if ar_count / max(len(base.replace(" ", "")), 1) < 0.80:
        return False
    if DIALECT_TOKEN_RE.search(base):
        return False
    if PDF_SINGLE_LETTER_SPLIT_RE.search(base):
        return False
    for pref in META_HEADER_PREFIXES:
        if base.startswith(pref):
            return False
    return True


def split_prose_sentences(paragraph: str) -> List[str]:
    """Split an Arabic prose paragraph into clean sentence-sized units."""
    norm = normalize_arabic_surface(paragraph)
    if not norm:
        return []
    # Split on Arabic/ASCII sentence-ending punctuation
    parts = re.split(r"(?<=[\.\!\؟\?؛])\s+", norm)
    sentences: List[str] = []
    for part in parts:
        p = part.strip(" -–—•*،:")
        if not p:
            continue
        # If a classical paragraph has few periods (e.g. 1816 edition), split gently on " قال "
        if len(p) > 320:
            subparts = re.split(r"\s+(?=(?:قال|فقال|قالت|فقالت|وزعموا أن)\s)", p)
        else:
            subparts = [p]
        for sp in subparts:
            sp_clean = normalize_arabic_surface(sp.strip())
            if sp_clean:
                sentences.append(sp_clean)
    return sentences


def load_existing_base_texts() -> Set[str]:
    """Load existing `text_base` strings from `data/samples/` and `data/pilot_50/` to avoid duplicates."""
    seen: Set[str] = set()
    for rel in ("data/samples/passages.jsonl", "data/pilot_50/passages.jsonl"):
        p = REPO_ROOT / rel
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            for u in obj.get("units", []):
                tb = u.get("text_base")
                if tb:
                    seen.add(tb)
    return seen


# ============================================================================
# 1. Classical Fuṣḥā Harvester (Arabic Wikisource — Public-Domain pre-1920)
# ============================================================================


def _clean_wikisource_html_paragraphs(raw_html: str) -> List[str]:
    h = re.sub(r"<(style|script|sup|table)[^>]*>.*?</\1>", "", raw_html, flags=re.DOTALL)
    h = re.sub(
        r'<div[^>]*id="(?:headertemplate|footertemplate)"[^>]*>.*?</div>',
        "",
        h,
        flags=re.DOTALL,
    )
    paras: List[str] = []
    for raw_p in re.findall(r"<p[^>]*>(.*?)</p>", h, flags=re.DOTALL):
        no_tags = re.sub(r"<[^>]+>", " ", raw_p)
        # Remove bracketed editorial glosses like [وفيها ذكر الحج]
        no_brackets = re.sub(r"\[[^\]]*\]", " ", no_tags)
        norm = normalize_arabic_surface(no_brackets)
        if len(norm) >= 50:
            paras.append(norm)
    return paras


def _extract_wikisource_poetic_bayts(wikitext: str) -> List[Tuple[str, str]]:
    bayts: List[Tuple[str, str]] = []
    for raw_line in wikitext.splitlines():
        if "\\\\" not in raw_line:
            continue
        line = raw_line.strip()
        line = re.sub(r"^\{\{أبيات\|", "", line)
        line = re.sub(r"\}\}$", "", line)
        line = line.lstrip("|").strip()
        parts = line.split("\\\\")
        if len(parts) != 2:
            continue
        # Strip wikilinks [[target|label]] -> label or [[target]] -> target
        cleaned_halves: List[str] = []
        for half in parts:
            h = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", half)
            h = re.sub(r"\{\{[^}]*\}\}", "", h)
            h = normalize_arabic_surface(h)
            cleaned_halves.append(h)
        sadr_d, ajuz_d = cleaned_halves
        if sadr_d and ajuz_d:
            bayts.append((sadr_d, ajuz_d))
    return bayts


def harvest_wikisource_classical(
    target_count: int, seen_bases: Set[str]
) -> List[PassageRecord]:
    records: List[PassageRecord] = []
    seq = 1

    for src in CLASSICAL_WIKISOURCE_SOURCES:
        if len(records) >= target_count:
            break
        page_title = src["page"]
        max_for_src = min(int(src["max_passages"]), target_count - len(records))
        prop = "text|revid" if src["mode"] == "html_prose" else "wikitext|revid"
        params = urllib.parse.urlencode(
            {
                "action": "parse",
                "page": page_title,
                "prop": prop,
                "format": "json",
            }
        )
        data = http_get_json(f"{WIKISOURCE_API}?{params}")
        parse_obj = data.get("parse")
        if not parse_obj:
            continue
        revid = parse_obj["revid"]
        encoded_title = urllib.parse.quote(page_title.replace(" ", "_"), safe="/:()")
        provenance = (
            f"Wikisource-PD-Pre1920 | https://ar.wikisource.org/wiki/{encoded_title}"
            f"?oldid={revid} (revid={revid})"
        )

        added_here = 0
        if src["mode"] == "html_prose":
            paras = _clean_wikisource_html_paragraphs(parse_obj["text"]["*"])
            all_sents: List[str] = []
            for para in paras:
                for sent in split_prose_sentences(para):
                    # Skip isnad-heavy chains ("حدثنا ... أخبرنا ...") to keep rich Bayan prose
                    base_cand, _ = project_to_base(sent)
                    if base_cand.count("حدثنا") + base_cand.count("أخبرنا") >= 2:
                        continue
                    if is_clean_fusha_unit(sent, min_chars=45, max_chars=280, allow_digits=False):
                        if base_cand not in seen_bases:
                            all_sents.append(sent)

            # Group into deterministic 1–2 unit passages
            idx = 0
            while idx < len(all_sents) and added_here < max_for_src:
                group_size = 2 if (added_here % 2 == 1 and idx + 1 < len(all_sents)) else 1
                chunk = all_sents[idx : idx + group_size]
                idx += group_size
                units: List[PassageUnit] = []
                for u_idx, s_disp in enumerate(chunk):
                    s_base, _ = project_to_base(s_disp)
                    seen_bases.add(s_base)
                    units.append(
                        PassageUnit(
                            unit_id=f"u{u_idx}",
                            unit_index=u_idx,
                            unit_kind="PROSE_SENTENCE",
                            text_display=s_disp,
                            text_base=s_base,
                        )
                    )
                rec = PassageRecord(
                    passage_id=f"psg_raw_cls_{seq:03d}",
                    doc_work_id=src["doc_work_id"],
                    author_id=src["author_id"],
                    split_cluster_id=f"{src['cluster_prefix']}_{added_here + 1:02d}",
                    stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                    license_tier="COMMERCIAL_CORE",
                    license_spdx="Public-Domain",
                    source_provenance=provenance,
                    text_register=src["register"],  # type: ignore[arg-type]
                    units=units,
                )
                records.append(rec)
                seq += 1
                added_here += 1
        else:
            bayts = _extract_wikisource_poetic_bayts(parse_obj["wikitext"]["*"])
            clean_bayts: List[Tuple[str, str, Tuple[int, int], Tuple[int, int]]] = []
            for sadr_d, ajuz_d in bayts:
                full_disp = sanitize_display_text(f"{sadr_d} {ajuz_d}")
                sadr_b, _ = project_to_base(sadr_d)
                ajuz_b, _ = project_to_base(ajuz_d)
                full_base, _ = project_to_base(full_disp)
                if full_base != f"{sadr_b} {ajuz_b}":
                    continue
                if full_base in seen_bases:
                    continue
                if not is_clean_fusha_unit(
                    full_disp, min_chars=30, max_chars=180, allow_digits=False
                ):
                    continue
                s_span = (0, len(sadr_b))
                a_span = (len(sadr_b) + 1, len(full_base))
                clean_bayts.append((full_disp, full_base, s_span, a_span))

            # Take 2-bayt poetic passages (or 1-bayt) skipping opening verse if already canonical
            b_idx = 2
            while b_idx < len(clean_bayts) and added_here < max_for_src:
                group_size = 2 if (added_here == 0 and b_idx + 1 < len(clean_bayts)) else 1
                chunk_b = clean_bayts[b_idx : b_idx + group_size]
                b_idx += group_size + 1
                units = []
                for u_idx, (f_disp, f_base, s_sp, a_sp) in enumerate(chunk_b):
                    seen_bases.add(f_base)
                    units.append(
                        PassageUnit(
                            unit_id=f"u{u_idx}",
                            unit_index=u_idx,
                            unit_kind="POETIC_BAYT",
                            text_display=f_disp,
                            text_base=f_base,
                            hemistich_spans=HemistichSpans(sadr=s_sp, ajuz=a_sp),
                        )
                    )
                rec = PassageRecord(
                    passage_id=f"psg_raw_cls_{seq:03d}",
                    doc_work_id=src["doc_work_id"],
                    author_id=src["author_id"],
                    split_cluster_id=f"{src['cluster_prefix']}_{added_here + 1:02d}",
                    stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                    license_tier="COMMERCIAL_CORE",
                    license_spdx="Public-Domain",
                    source_provenance=provenance,
                    text_register="CLASSICAL_POETRY",
                    units=units,
                )
                records.append(rec)
                seq += 1
                added_here += 1

    return records


# ============================================================================
# 2. Modern MSA Harvester (DOAJ Search API — Strictly Verified CC-BY-4.0)
# ============================================================================


def is_strictly_cc_by_40_journal(journal_bibjson: dict) -> Tuple[bool, str]:
    """Programmatically verify that a DOAJ journal is 100% pure CC-BY-4.0 (zero NC/ND/SA)."""
    langs = [str(x).upper() for x in (journal_bibjson.get("language") or [])]
    if "AR" not in langs:
        return False, ""

    licenses = journal_bibjson.get("license") or []
    if not licenses:
        return False, ""

    verified_url = ""
    for lic in licenses:
        ltype = str(lic.get("type") or "").strip().upper()
        lurl = str(lic.get("url") or "").strip()
        lurl_lower = lurl.lower()
        # Reject any NC, ND, or SA boolean or string indicator
        if (
            ltype != "CC BY"
            or lic.get("BY") is not True
            or lic.get("NC") is not False
            or lic.get("ND") is not False
            or lic.get("SA") is not False
            or "nc" in ltype.lower()
            or "nd" in ltype.lower()
            or "sa" in ltype.lower()
            or "nc" in lurl_lower
            or "nd" in lurl_lower
            or "sa" in lurl_lower
            or "creativecommons.org/licenses/by/4.0" not in lurl_lower
        ):
            return False, ""
        verified_url = lurl

    return True, verified_url


def discover_doaj_cc_by_arabic_journals(max_journals: int = 12) -> List[dict]:
    """Query DOAJ Journals API and filter strictly to pure CC-BY-4.0 Arabic journals."""
    query = urllib.parse.quote('bibjson.language:AR AND bibjson.license.type:"CC BY"')
    url = f"{DOAJ_API_BASE}/search/journals/{query}?pageSize=100&page=1"
    data = http_get_json(url)
    verified: List[dict] = []
    seen_issns: Set[str] = set()

    for item in data.get("results", []):
        jb = item.get("bibjson") or {}
        ok, lic_url = is_strictly_cc_by_40_journal(jb)
        if not ok:
            continue
        issns = [x for x in (jb.get("eissn"), jb.get("pissn")) if x]
        if not issns:
            continue
        primary_issn = issns[0]
        if primary_issn in seen_issns:
            continue
        seen_issns.add(primary_issn)
        verified.append(
            {
                "journal_id": item.get("id", primary_issn),
                "issn": primary_issn,
                "title": jb.get("title", ""),
                "license_url": lic_url,
            }
        )
        if len(verified) >= max_journals:
            break

    # Deterministic ordering by ISSN
    verified.sort(key=lambda j: j["issn"])
    return verified


def _extract_article_provenance_and_id(article: dict, issn: str) -> Optional[Tuple[str, str]]:
    art_id = str(article.get("id") or "").strip()
    bj = article.get("bibjson") or {}

    # Double-check article-level license if present
    art_lics = bj.get("license") or []
    for lic in art_lics:
        ltype = str(lic.get("type") or "").strip().upper()
        lurl = str(lic.get("url") or "").lower()
        if ltype != "CC BY" or any(bad in lurl for bad in ("nc", "nd", "sa")):
            return None

    doi = ""
    for ident in bj.get("identifier") or []:
        if ident.get("type") == "doi" and ident.get("id"):
            raw_doi = str(ident["id"]).strip()
            raw_doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw_doi)
            doi = urllib.parse.quote(raw_doi, safe="/:._-()")
            break

    fulltext_url = ""
    for lnk in bj.get("link") or []:
        u = str(lnk.get("url") or "").strip()
        if u:
            fulltext_url = u
            break

    anchor = f"https://doi.org/{doi}" if doi else fulltext_url
    if not anchor:
        return None
    # Guard against forbidden substrings (e.g. accidental 'nc' token)
    prov = f"DOAJ-CC-BY-4.0 | ISSN:{issn} | DOAJ:{art_id} | {anchor}"
    if any(bad in prov.lower() for bad in ("openiti", "aramip", "bayan_")):
        return None
    if re.search(r"(?<![a-z0-9])nc(?![a-z0-9])", prov.lower()):
        return None

    short_id = art_id[:12] if art_id else re.sub(r"[^a-zA-Z0-9]", "", anchor)[-12:]
    return prov, short_id


def harvest_doaj_msa(target_count: int, seen_bases: Set[str]) -> List[PassageRecord]:
    journals = discover_doaj_cc_by_arabic_journals(max_journals=18)
    records: List[PassageRecord] = []
    seq = 1

    for j in journals:
        if len(records) >= target_count:
            break
        issn = j["issn"]
        # Query DOAJ articles endpoint with language + ISSN filter
        aq = urllib.parse.quote(f'bibjson.journal.language:AR AND issn:"{issn}"')
        art_url = f"{DOAJ_API_BASE}/search/articles/{aq}?pageSize=35&page=1"
        adata = http_get_json(art_url)
        results = sorted(adata.get("results", []), key=lambda r: str(r.get("id", "")))

        added_for_journal = 0
        max_per_journal = 7
        for art in results:
            if len(records) >= target_count or added_for_journal >= max_per_journal:
                break
            bj = art.get("bibjson") or {}
            abstract = str(bj.get("abstract") or "").strip()
            if len(ARABIC_LETTER_RE.findall(abstract)) < 120:
                continue
            if has_broken_pdf_letter_splits(abstract):
                continue

            prov_info = _extract_article_provenance_and_id(art, issn=issn)
            if prov_info is None:
                continue
            provenance, short_art_id = prov_info

            cand_sents: List[str] = []
            for s in split_prose_sentences(abstract):
                # Strip parenthetical numeric sample counts like "(30)" if isolated, or keep clean prose
                s_clean = normalize_arabic_surface(re.sub(r"\(\s*\d+\s*\)", "", s))
                if not is_clean_fusha_unit(
                    s_clean, min_chars=55, max_chars=300, allow_digits=True
                ):
                    continue
                b_clean, _ = project_to_base(s_clean)
                if b_clean not in seen_bases:
                    cand_sents.append(s_clean)

            if not cand_sents:
                continue

            # Build a 1–3 unit passage from this article abstract
            desired_units = min(len(cand_sents), (seq % 3) + 1)
            chosen = cand_sents[:desired_units]
            units: List[PassageUnit] = []
            for u_idx, s_disp in enumerate(chosen):
                s_base, _ = project_to_base(s_disp)
                seen_bases.add(s_base)
                units.append(
                    PassageUnit(
                        unit_id=f"u{u_idx}",
                        unit_index=u_idx,
                        unit_kind="PROSE_SENTENCE",
                        text_display=s_disp,
                        text_base=s_base,
                    )
                )

            issn_slug = issn.replace("-", "")
            rec = PassageRecord(
                passage_id=f"psg_raw_msa_{seq:03d}",
                doc_work_id=f"doaj_{issn_slug}_{short_art_id}",
                split_cluster_id=f"cl_doaj_{issn_slug}_{short_art_id}",
                stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                license_tier="COMMERCIAL_CORE",
                license_spdx="CC-BY-4.0",
                source_provenance=provenance,
                text_register="MSA_EXPOSITORY",
                units=units,
            )
            records.append(rec)
            seq += 1
            added_for_journal += 1

    return records


def write_and_validate_raw_pool(
    records: Sequence[PassageRecord], output_path: Path
) -> Dict[str, int]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    seen_pids: Set[str] = set()
    spdx_counts: Counter = Counter()
    register_counts: Counter = Counter()
    total_units = 0

    for rec in records:
        # Re-validate round-trip JSON through PassageRecord.model_validate
        dumped = json.dumps(rec.model_dump(exclude_none=True), ensure_ascii=False)
        validated = PassageRecord.model_validate(json.loads(dumped))
        if validated.license_tier != "COMMERCIAL_CORE":
            raise ValueError(f"Non-COMMERCIAL_CORE record: {validated.passage_id}")
        if validated.passage_id in seen_pids:
            raise ValueError(f"Duplicate passage_id: {validated.passage_id}")
        seen_pids.add(validated.passage_id)
        spdx_counts[validated.license_spdx] += 1
        register_counts[validated.text_register] += 1
        total_units += len(validated.units)
        lines.append(dumped)

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "passages": len(lines),
        "units": total_units,
        **{f"spdx_{k}": v for k, v in spdx_counts.items()},
        **{f"reg_{k}": v for k, v in register_counts.items()},
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Harvest verified COMMERCIAL_CORE raw passages from Arabic Wikisource (PD) and DOAJ (CC-BY-4.0)."
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl"),
        help="Destination JSONL path (default: data/raw_pool/passages_raw.jsonl)",
    )
    parser.add_argument(
        "--classical-count",
        type=int,
        default=30,
        help="Target number of Classical Public-Domain passages (default: 30)",
    )
    parser.add_argument(
        "--msa-count",
        type=int,
        default=30,
        help="Target number of Modern MSA CC-BY-4.0 passages (default: 30)",
    )
    args = parser.parse_args(argv)

    _prefer_ipv4_getaddrinfo()
    seen_bases = load_existing_base_texts()

    print(f"Harvesting ~{args.classical_count} Classical Public-Domain passages from Arabic Wikisource...")
    classical_records = harvest_wikisource_classical(args.classical_count, seen_bases)
    print(f"  -> Harvested {len(classical_records)} Classical PD passages.")

    print(f"Harvesting ~{args.msa_count} Modern MSA CC-BY-4.0 passages from DOAJ...")
    msa_records = harvest_doaj_msa(args.msa_count, seen_bases)
    print(f"  -> Harvested {len(msa_records)} Modern MSA CC-BY-4.0 passages.")

    all_records = [*classical_records, *msa_records]
    out_path = Path(args.output)
    stats = write_and_validate_raw_pool(all_records, out_path)

    print(f"\n=== Raw Pool Harvest Summary ({out_path}) ===")
    for k, v in sorted(stats.items()):
        print(f"  {k:28s}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
