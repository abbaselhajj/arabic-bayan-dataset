#!/usr/bin/env python3
"""Deterministic Phase-2 raw passage pool harvester (`COMMERCIAL_CORE` only).

Fetches ~150 high-rhetoric unannotated Layer-1 `PassageRecord` objects into
`data/raw_pool/passages_raw.jsonl` (deduplicated against `samples/`, `pilot_50/`,
`wild_batch_01/`, and `wild_batch_02/`):

1. **100 Classical Poetry & Literary Prose (`Public-Domain` pre-1920, Arabic Wikisource):**
   - Full *Muʿallaqāt* (Imruʾ al-Qays, Zuhayr, Ṭarafa, ʿAntara, Labīd, ʿAmr ibn Kulthūm),
     *Lāmiyyat al-ʿArab* (al-Shanfarā), and pre-1920 classical *dīwān* odes (al-Mutanabbī,
     al-Buḥturī, Abū Tammām) with exact `hemistich_spans` on every `POETIC_BAYT`.
   - High-literary punctuated Public-Domain prose (*al-Bayān wa-l-Tabyīn* by al-Jāḥiẓ,
     *Nahj al-Balāgha*, punctuated *Kalīla wa Dimna*, and *al-Amālī* by al-Qālī — dropping
     the unpunctuated 1816 Paris run-ons).
   - Stores exact Wikisource URL + `revid` in `source_provenance`.

2. **50 Modern Standard Arabic (`CC-BY-4.0`, DOAJ):**
   - Strict `is_strictly_cc_by_40_journal` (`BY=True`, `NC=False`, `ND=False`, `SA=False`,
     `/licenses/by/4.0/`) + `has_broken_pdf_letter_splits` gates.
   - Rejects sentences >250 characters as well as broken grammar/transliteration noise.
   - Stores exact DOI/URL + ISSN + DOAJ ID in `source_provenance`.
"""

import argparse
from collections import Counter
import html
import json
from pathlib import Path
import re
import socket
import sys
import time
from typing import Dict, List, Optional, Sequence, Set, Tuple
import urllib.parse
import urllib.request

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.identity import (  # noqa: E402
    canonical_passage_preimage,
    compute_passage_id,
)
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import (  # noqa: E402
    HemistichSpans,
    PassageRecord,
    PassageUnit,
)

USER_AGENT = (
    "ArabicBayanDatasetHarvester/2.1 "
    "(+https://github.com/abbaselhajj/arabic-bayan-dataset; COMMERCIAL_CORE)"
)

WIKISOURCE_API = "https://ar.wikisource.org/w/api.php"
DOAJ_API_BASE = "https://doaj.org/api"

EXISTING_STORE_REL_PATHS: Tuple[str, ...] = (
    "data/samples/passages.jsonl",
    "data/pilot_50/passages.jsonl",
    "data/wild_batch_01/passages.jsonl",
    "data/wild_batch_02/passages.jsonl",
    "data/gold_batch_03/passages.jsonl",
)


def discover_annotated_store_paths(repo_root: Path = REPO_ROOT) -> List[Path]:
    """Return all annotated/sample `passages.jsonl` files under `data/` (excluding `raw_pool`)."""
    data_dir = repo_root / "data"
    discovered: List[Path] = []
    if data_dir.is_dir():
        for p in sorted(data_dir.glob("*/passages.jsonl")):
            if p.parent.name == "raw_pool":
                continue
            discovered.append(p)
    for rel in EXISTING_STORE_REL_PATHS:
        p = repo_root / rel
        if p.is_file() and p not in discovered:
            discovered.append(p)
    return discovered

# 100 Classical Public-Domain targets (65 poetry + 35 punctuated literary prose)
CLASSICAL_WIKISOURCE_SOURCES: List[Dict[str, object]] = [
    # --- Mu'allaqat & Lamiyyat al-'Arab ---
    {
        "page": "معلقة امرئ القيس",
        "doc_work_id": "muallaqat_imru_alqays",
        "author_id": "auth_imru_alqays",
        "cluster_prefix": "cl_ws_muallaqa_imru",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 8,
    },
    {
        "page": "معلقة زهير بن أبي سلمى",
        "doc_work_id": "muallaqat_zuhayr",
        "author_id": "auth_zuhayr_ibn_abi_sulma",
        "cluster_prefix": "cl_ws_muallaqa_zuhayr",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 7,
    },
    {
        "page": "معلقة طرفة بن العبد",
        "doc_work_id": "muallaqat_tarafa",
        "author_id": "auth_tarafa_ibn_alabd",
        "cluster_prefix": "cl_ws_muallaqa_tarafa",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 7,
    },
    {
        "page": "معلقة عنترة بن شداد",
        "doc_work_id": "muallaqat_antara",
        "author_id": "auth_antara_ibn_shaddad",
        "cluster_prefix": "cl_ws_muallaqa_antara",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 7,
    },
    {
        "page": "معلقة لبيد بن ربيعة",
        "doc_work_id": "muallaqat_labid",
        "author_id": "auth_labid_ibn_rabia",
        "cluster_prefix": "cl_ws_muallaqa_labid",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 7,
    },
    {
        "page": "معلقة عمرو بن كلثوم",
        "doc_work_id": "muallaqat_amr_ibn_kulthum",
        "author_id": "auth_amr_ibn_kulthum",
        "cluster_prefix": "cl_ws_muallaqa_amr",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 6,
    },
    {
        "page": "لامية العرب",
        "doc_work_id": "lamiyyat_alarab_shanfara",
        "author_id": "auth_al_shanfara",
        "cluster_prefix": "cl_ws_lamiyyat_alarab",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 6,
    },
    # --- Pre-1920 Classical Diwans (al-Mutanabbi, al-Buhturi, Abu Tammam) ---
    {
        "page": "على قدر أهل العزم تأتي العزائم",
        "doc_work_id": "diwan_almutanabbi_azaim",
        "author_id": "auth_al_mutanabbi",
        "cluster_prefix": "cl_ws_mutanabbi_azaim",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 5,
    },
    {
        "page": "وا حر قلباه ممن قلبه شبم",
        "doc_work_id": "diwan_almutanabbi_waharra",
        "author_id": "auth_al_mutanabbi",
        "cluster_prefix": "cl_ws_mutanabbi_waharra",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 4,
    },
    {
        "page": "صنت نفسي عما يدنس نفسي",
        "doc_work_id": "diwan_albuhturi_suntu_nafsi",
        "author_id": "auth_al_buhturi",
        "cluster_prefix": "cl_ws_buhturi_suntu",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 4,
    },
    {
        "page": "أأخي نهنه دمعك المسفوكا",
        "doc_work_id": "diwan_albuhturi_nahnih",
        "author_id": "auth_al_buhturi",
        "cluster_prefix": "cl_ws_buhturi_nahnih",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 3,
    },
    {
        "page": "السيف أصدق إنباء من الكتب",
        "doc_work_id": "diwan_abu_tammam_ammuriyya",
        "author_id": "auth_abu_tammam",
        "cluster_prefix": "cl_ws_abutammam_sayf",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 5,
    },
    {
        "page": "آلت أمور الشرك شر مآل",
        "doc_work_id": "diwan_abu_tammam_babak",
        "author_id": "auth_abu_tammam",
        "cluster_prefix": "cl_ws_abutammam_alat",
        "register": "CLASSICAL_POETRY",
        "mode": "poetry",
        "max_passages": 4,
    },
    # --- High-Literary Punctuated Classical Prose (al-Jahiz, Nahj al-Balagha, Kalila, al-Qali) ---
    {
        "page": "البيان والتبيين",
        "doc_work_id": "albayan_wal_tabyin_jahiz",
        "author_id": "auth_al_jahiz",
        "cluster_prefix": "cl_ws_jahiz_bayan",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 9,
    },
    {
        "page": "نهج البلاغة/خطبة يذكر فيها ابتداء خلق السماء والارض، وخلق آدم عليه الصلاة والسلام",
        "doc_work_id": "nahj_albalagha_khutba_1",
        "author_id": "auth_sharif_al_radi",
        "cluster_prefix": "cl_ws_nahj_khutba1",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 6,
    },
    {
        "page": "نهج البلاغة/بعد انصرافه من صفين",
        "doc_work_id": "nahj_albalagha_siffin",
        "author_id": "auth_sharif_al_radi",
        "cluster_prefix": "cl_ws_nahj_siffin",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 4,
    },
    {
        "page": "كليلة ودمنة/باب الفحص عن أمر دمنة",
        "doc_work_id": "kalila_wa_dimna_fahs_dimna",
        "author_id": "auth_ibn_al_muqaffa",
        "cluster_prefix": "cl_ws_kalila_fahs",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 5,
    },
    {
        "page": "كليلة ودمنة/باب الحمامة المطوقة",
        "doc_work_id": "kalila_wa_dimna_hamama",
        "author_id": "auth_ibn_al_muqaffa",
        "cluster_prefix": "cl_ws_kalila_hamama",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 5,
    },
    {
        "page": "كليلة ودمنة/باب البوم والغربان",
        "doc_work_id": "kalila_wa_dimna_bum_ghirban",
        "author_id": "auth_ibn_al_muqaffa",
        "cluster_prefix": "cl_ws_kalila_bum",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 5,
    },
    {
        "page": "الأمالي (القالي)/الجزء الأول",
        "doc_work_id": "amali_alqali_vol1_bulaq1906",
        "author_id": "auth_abu_ali_alqali",
        "cluster_prefix": "cl_ws_amali_qali_v1",
        "register": "CLASSICAL_PROSE",
        "mode": "prose",
        "max_passages": 5,
    },
]

# Orthographic normalization for Persian/Urdu Arabic-script codepoints common in DOAJ metadata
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
PDF_SINGLE_LETTER_SPLIT_RE = re.compile(
    r"(?:^|[\s،؛:.!؟?])[\u0621-\u0647\u0649-\u064A](?=$|[\s،؛:.!؟?])"
)

# Broken grammar / transliteration / OCR corruption patterns in DOAJ abstracts
BROKEN_GRAMMAR_OR_TRANSLIT_RE = re.compile(
    r"(?:"
    r"[\u067E\u0686\u0698\u06AF\u06A4\u0679\u0688\u0691\u06BA\u06D2]"  # Non-Arabic Persian/Urdu letters (پ چ ژ گ ٹ ڈ ڑ ں ے)
    r"|(?:^|\s)ؤ[ذتثدذرزسشصضطظعغفقكلمنهوي]"                           # OCR typo like "ؤذاك" for "وذاك"
    r"|(?<![\u0621-\u064A])(?:الال|و\s+و|في\s+في|من\s+من|على\s+على)(?![\u0621-\u064A])"
    r"|[،؛]{2,}"
    r")"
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
    "يتناول هذا البحث",
    "تتناول هذه الدراسة",
    "هدفت الدراسة",
    "هدف الدراسة",
    "استهدفت هذه الدراسة",
    "يرمي هذا البحث",
)


def _prefer_ipv4_getaddrinfo() -> None:
    """Prefer IPv4 sockets when the sandbox container lacks an IPv6 route."""
    orig_getaddrinfo = socket.getaddrinfo

    def ipv4_first(host, port, family=0, type=0, proto=0, flags=0):
        res = orig_getaddrinfo(host, port, family, type, proto, flags)
        v4 = [r for r in res if r[0] == socket.AF_INET]
        return v4 if v4 else res

    socket.getaddrinfo = ipv4_first  # type: ignore[assignment]


def http_get_json(url: str, timeout: int = 30, retries: int = 3) -> dict:
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            if attempt + 1 < retries:
                time.sleep(1.0 * (attempt + 1))
    assert last_err is not None
    raise last_err


def normalize_arabic_surface(raw: str) -> str:
    txt = html.unescape(raw).translate(ORTHO_CHAR_MAP)
    # Strip tatweel kashidas used for poetic justification (e.g. "عـفـتِ الـديـارُ")
    txt = txt.replace("\u0640", "")
    txt = sanitize_display_text(txt)
    txt = re.sub(r"[ \t\r\n]+", " ", txt).strip()
    return sanitize_display_text(txt)


def has_broken_pdf_letter_splits(text: str) -> bool:
    """Return True if `text` contains broken PDF single-letter splits (e.g. `الإس ا رئيلي` or `نفر ق`)."""
    base, _ = project_to_base(normalize_arabic_surface(text))
    return PDF_SINGLE_LETTER_SPLIT_RE.search(base) is not None


def has_broken_grammar_or_translit_noise(text: str) -> bool:
    """Return True if `text` contains non-Arabic script letters, OCR word-gluing, or transliteration noise."""
    if BROKEN_GRAMMAR_OR_TRANSLIT_RE.search(text):
        return True
    norm = normalize_arabic_surface(text)
    base, _ = project_to_base(norm)
    if BROKEN_GRAMMAR_OR_TRANSLIT_RE.search(base):
        return True
    # Reject glued words (>18 consecutive Arabic base letters without a space) or excessive quotes/parens
    if re.search(r"[\u0621-\u064A]{18,}", base):
        return True
    if base.count("(") != base.count(")") or base.count('"') % 2 != 0:
        return True
    return False


def is_clean_fusha_unit(
    text_display: str,
    min_chars: int = 35,
    max_chars: int = 250,
    allow_digits: bool = True,
) -> bool:
    if not (min_chars <= len(text_display) <= max_chars):
        return False
    if has_broken_grammar_or_translit_noise(text_display):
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
    if any(tok in base for tok in ("http", "www", "{{", "}}", "[[", "]]", "ﷺ", "|", "_", "=")):
        return False
    if ar_count / max(len(base.replace(" ", "")), 1) < 0.82:
        return False
    if DIALECT_TOKEN_RE.search(base):
        return False
    if PDF_SINGLE_LETTER_SPLIT_RE.search(base):
        return False
    for pref in META_HEADER_PREFIXES:
        if base.startswith(pref):
            return False
    return True


def split_prose_sentences(paragraph: str, max_len: int = 250) -> List[str]:
    """Split an Arabic prose paragraph into clean sentence-sized units."""
    norm = normalize_arabic_surface(paragraph)
    if not norm:
        return []
    parts = re.split(r"(?<=[\.\!\؟\?؛])\s+", norm)
    sentences: List[str] = []
    for part in parts:
        p = part.strip(" -–—•*،:")
        if not p:
            continue
        if len(p) > max_len:
            subparts = re.split(r"(?<=،)\s+(?=(?:فإن|وإن|ولكن|غير أن|بل|وهو|وهي|وذلك|كما)\s)", p)
        else:
            subparts = [p]
        for sp in subparts:
            sp_clean = normalize_arabic_surface(sp.strip())
            if sp_clean:
                sentences.append(sp_clean)
    return sentences


def load_existing_payload_index(
    repo_root: Path = REPO_ROOT,
    store_paths: Optional[Sequence[Path]] = None,
) -> Tuple[Dict[str, bytes], Set[str]]:
    """Load canonical payload preimages and unit `text_base` strings across all annotated stores."""
    paths = list(store_paths) if store_paths is not None else discover_annotated_store_paths(repo_root)
    payloads: Dict[str, bytes] = {}
    seen_bases: Set[str] = set()

    for p in paths:
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s:
                continue
            obj = json.loads(s)
            rec = PassageRecord.model_validate(obj)
            preimage = canonical_passage_preimage(
                doc_work_id=rec.doc_work_id,
                text_register=rec.text_register,
                units=rec.units,
            )
            payload_id = compute_passage_id(
                doc_work_id=rec.doc_work_id,
                text_register=rec.text_register,
                units=rec.units,
            )
            if payload_id in payloads and payloads[payload_id] != preimage:
                raise ValueError(
                    f"Conflicting payload preimage in annotated stores for {payload_id}"
                )
            payloads[payload_id] = preimage
            if rec.passage_id != payload_id:
                raise ValueError(
                    f"Annotated store '{p}' contains non-canonical passage_id '{rec.passage_id}' "
                    f"(expected '{payload_id}')"
                )
            for u in rec.units:
                if u.text_base:
                    seen_bases.add(u.text_base)

    return payloads, seen_bases


def load_existing_base_texts(
    repo_root: Path = REPO_ROOT,
    store_paths: Optional[Sequence[Path]] = None,
) -> Set[str]:
    """Load existing `text_base` strings across all annotated/sample stores to prevent duplicates."""
    _, seen_bases = load_existing_payload_index(repo_root=repo_root, store_paths=store_paths)
    return seen_bases


def filter_unannotated_candidates(
    records: Sequence[PassageRecord],
    annotated_payloads: Dict[str, bytes],
) -> Tuple[List[PassageRecord], List[PassageRecord]]:
    """Separate unannotated candidates from already-annotated payloads; fail on ID conflicts."""
    unannotated: List[PassageRecord] = []
    already_annotated: List[PassageRecord] = []
    seen_batch: Dict[str, bytes] = {}

    for rec in records:
        preimage = canonical_passage_preimage(
            doc_work_id=rec.doc_work_id,
            text_register=rec.text_register,
            units=rec.units,
        )
        expected_id = compute_passage_id(
            doc_work_id=rec.doc_work_id,
            text_register=rec.text_register,
            units=rec.units,
        )
        if rec.passage_id != expected_id:
            raise ValueError(
                f"Candidate record passage_id '{rec.passage_id}' != deterministic '{expected_id}'"
            )
        if rec.passage_id in seen_batch:
            if seen_batch[rec.passage_id] != preimage:
                raise ValueError(
                    f"Conflicting payload identity within harvested batch for {rec.passage_id}"
                )
            raise ValueError(f"Duplicate passage_id within harvested batch: {rec.passage_id}")
        seen_batch[rec.passage_id] = preimage

        if rec.passage_id in annotated_payloads:
            if annotated_payloads[rec.passage_id] != preimage:
                raise ValueError(
                    f"Conflicting payload identity against annotated store for {rec.passage_id}"
                )
            already_annotated.append(rec)
        else:
            unannotated.append(rec)

    return unannotated, already_annotated


# ============================================================================
# 1. Classical Fuṣḥā Harvester (Arabic Wikisource — Public-Domain pre-1920)
# ============================================================================


def fetch_wikisource_revisions_batch(titles: Sequence[str]) -> Dict[str, Tuple[int, str]]:
    """Fetch raw wikitext and `revid` for multiple Wikisource pages in batches."""
    out: Dict[str, Tuple[int, str]] = {}
    batch_size = 10
    for i in range(0, len(titles), batch_size):
        chunk = titles[i : i + batch_size]
        params = urllib.parse.urlencode(
            {
                "action": "query",
                "titles": "|".join(chunk),
                "prop": "revisions",
                "rvprop": "ids|content",
                "rvslots": "main",
                "formatversion": "2",
                "format": "json",
            }
        )
        data = http_get_json(f"{WIKISOURCE_API}?{params}")
        for page in data.get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            rev = (page.get("revisions") or [{}])[0]
            revid = int(rev["revid"])
            content = rev.get("slots", {}).get("main", {}).get("content", "")
            out[page["title"]] = (revid, content)
    return out


def _strip_wikimarkup_inline(text: str) -> str:
    t = re.sub(r"<ref[^>]*>.*?</ref>", " ", text, flags=re.DOTALL)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"\[\[(?:ملف|File|تصنيف|Category):[^\]]+\]\]", " ", t)
    t = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"\{\{[^}]*\}\}", " ", t)
    t = re.sub(r"\[[^\]]*\]", " ", t)
    return normalize_arabic_surface(t)


def extract_wikisource_poetic_bayts(wikitext: str) -> List[Tuple[str, str]]:
    """Extract `(sadr, ajuz)` pairs across `{{أبيات|sadr\\\\ajuz}}`, Wiki-table `||`, and `{{قصيدة1|...}}`."""
    bayts: List[Tuple[str, str]] = []

    # Format C: {{قصيدة1|sadr1|ajuz1|sadr2|ajuz2|...}}
    for q_match in re.finditer(r"\{\{قصيدة1\|(.*?)\}\}", wikitext, flags=re.DOTALL):
        body = q_match.group(1)
        raw_cells = [
            _strip_wikimarkup_inline(c)
            for c in body.split("|")
            if _strip_wikimarkup_inline(c)
        ]
        for j in range(0, len(raw_cells) - 1, 2):
            sadr, ajuz = raw_cells[j], raw_cells[j + 1]
            if sadr and ajuz and "ـ" not in sadr:
                bayts.append((sadr, ajuz))

    # Formats A & B: line-oriented `sadr\\ajuz` or table `|sadr || ajuz`
    for raw_line in wikitext.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("{{قصيدة1"):
            continue
        parts: Optional[List[str]] = None
        if "\\\\" in line:
            ln = re.sub(r"^\{\{أبيات\|?", "", line)
            ln = re.sub(r"\}\}$", "", ln)
            ln = ln.lstrip("|").strip()
            if "=" in ln.split("\\\\")[0] and len(ln.split("\\\\")[0]) < 25:
                continue
            cand = ln.split("\\\\")
            if len(cand) == 2:
                parts = cand
        elif "||" in line and line.startswith("|"):
            ln = line.lstrip("|").strip()
            cand = ln.split("||")
            if len(cand) == 2:
                parts = cand

        if parts is not None:
            sadr = _strip_wikimarkup_inline(parts[0])
            ajuz = _strip_wikimarkup_inline(parts[1])
            # Skip Mudawwar split markers where word was hyphenated with tatweel/dash
            if sadr and ajuz:
                bayts.append((sadr, ajuz))

    return bayts


def extract_wikisource_prose_paragraphs(wikitext: str) -> List[str]:
    """Extract clean prose paragraphs directly from punctuated Arabic Wikisource wikitext."""
    # Remove multi-line templates like {{ترويسة ... }} or {{رأسية ... }}
    wt = re.sub(r"\{\{(?:ترويسة|رأسية|تصفحية).*?\}\}", " ", wikitext, flags=re.DOTALL)
    wt = re.sub(r"\{\|.*?\|\}", " ", wt, flags=re.DOTALL)
    paras: List[str] = []
    # Limit huge books (like al-Bayan wa-l-Tabyin) to first 90k chars for fast deterministic parsing
    for block in re.split(r"\n\s*\n|<br\s*/?>", wt[:90000]):
        b = block.strip()
        if not b or b.startswith("==") or b.startswith("*") or b.startswith("{"):
            continue
        cleaned = _strip_wikimarkup_inline(b)
        if len(cleaned) >= 55:
            paras.append(cleaned)
    return paras


def harvest_wikisource_classical(
    target_count: int,
    seen_bases: Set[str],
    annotated_payloads: Optional[Dict[str, bytes]] = None,
) -> List[PassageRecord]:
    titles = [str(s["page"]) for s in CLASSICAL_WIKISOURCE_SOURCES]
    rev_map = fetch_wikisource_revisions_batch(titles)
    existing_payloads = annotated_payloads or {}

    records: List[PassageRecord] = []

    for src in CLASSICAL_WIKISOURCE_SOURCES:
        if len(records) >= target_count:
            break
        page_title = str(src["page"])
        if page_title not in rev_map:
            continue
        revid, wikitext = rev_map[page_title]
        max_for_src = min(int(src["max_passages"]), target_count - len(records))  # type: ignore[arg-type]

        encoded_title = urllib.parse.quote(page_title.replace(" ", "_"), safe="/:()")
        provenance = (
            f"Wikisource-PD-Pre1920 | https://ar.wikisource.org/wiki/{encoded_title}"
            f"?oldid={revid} (revid={revid})"
        )

        added_here = 0
        if src["mode"] == "poetry":
            bayts = extract_wikisource_poetic_bayts(wikitext)
            clean_bayts: List[Tuple[str, str, Tuple[int, int], Tuple[int, int]]] = []
            for sadr_d, ajuz_d in bayts:
                full_disp = sanitize_display_text(f"{sadr_d} {ajuz_d}")
                sadr_b, _ = project_to_base(sadr_d)
                ajuz_b, _ = project_to_base(ajuz_d)
                full_base, _ = project_to_base(full_disp)
                if not sadr_b or not ajuz_b or full_base != f"{sadr_b} {ajuz_b}":
                    continue
                if full_base in seen_bases:
                    continue
                if not is_clean_fusha_unit(
                    full_disp, min_chars=28, max_chars=180, allow_digits=False
                ):
                    continue
                s_span = (0, len(sadr_b))
                a_span = (len(sadr_b) + 1, len(full_base))
                clean_bayts.append((full_disp, full_base, s_span, a_span))

            b_idx = 0
            while b_idx < len(clean_bayts) and added_here < max_for_src:
                group_size = 2 if (added_here % 2 == 0 and b_idx + 1 < len(clean_bayts)) else 1
                chunk_b = clean_bayts[b_idx : b_idx + group_size]
                b_idx += group_size
                units: List[PassageUnit] = []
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
                doc_work_id = str(src["doc_work_id"])
                text_register = "CLASSICAL_POETRY"
                pid = compute_passage_id(doc_work_id, text_register, units)
                preimage = canonical_passage_preimage(doc_work_id, text_register, units)
                if pid in existing_payloads:
                    if existing_payloads[pid] != preimage:
                        raise ValueError(f"Conflicting payload identity for {pid}")
                    continue
                rec = PassageRecord(
                    passage_id=pid,
                    doc_work_id=doc_work_id,
                    author_id=str(src["author_id"]),
                    split_cluster_id=f"{src['cluster_prefix']}_{added_here + 1:02d}",
                    stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                    license_tier="COMMERCIAL_CORE",
                    license_spdx="Public-Domain",
                    source_provenance=provenance,
                    text_register=text_register,
                    units=units,
                )
                records.append(rec)
                added_here += 1
        else:
            paras = extract_wikisource_prose_paragraphs(wikitext)
            all_sents: List[str] = []
            for para in paras:
                for sent in split_prose_sentences(para, max_len=240):
                    base_cand, _ = project_to_base(sent)
                    if base_cand.count("حدثنا") + base_cand.count("أخبرنا") >= 2:
                        continue
                    if base_cand.startswith("بسم الله الرحمن الرحيم") or base_cand.startswith("وصلى الله على"):
                        continue
                    if is_clean_fusha_unit(
                        sent, min_chars=45, max_chars=245, allow_digits=False
                    ):
                        if base_cand not in seen_bases:
                            all_sents.append(sent)

            idx = 0
            while idx < len(all_sents) and added_here < max_for_src:
                group_size = 2 if (added_here % 2 == 1 and idx + 1 < len(all_sents)) else 1
                chunk = all_sents[idx : idx + group_size]
                idx += group_size
                units = []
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
                doc_work_id = str(src["doc_work_id"])
                text_register = "CLASSICAL_PROSE"
                pid = compute_passage_id(doc_work_id, text_register, units)
                preimage = canonical_passage_preimage(doc_work_id, text_register, units)
                if pid in existing_payloads:
                    if existing_payloads[pid] != preimage:
                        raise ValueError(f"Conflicting payload identity for {pid}")
                    continue
                rec = PassageRecord(
                    passage_id=pid,
                    doc_work_id=doc_work_id,
                    author_id=str(src["author_id"]),
                    split_cluster_id=f"{src['cluster_prefix']}_{added_here + 1:02d}",
                    stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                    license_tier="COMMERCIAL_CORE",
                    license_spdx="Public-Domain",
                    source_provenance=provenance,
                    text_register=text_register,
                    units=units,
                )
                records.append(rec)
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


def discover_doaj_cc_by_arabic_journals(max_journals: int = 35) -> List[dict]:
    """Query DOAJ Journals API across pages and filter strictly to pure CC-BY-4.0 Arabic journals."""
    query = urllib.parse.quote('bibjson.language:AR AND bibjson.license.type:"CC BY"')
    verified: List[dict] = []
    seen_issns: Set[str] = set()

    for page_no in (1, 2, 3):
        if len(verified) >= max_journals:
            break
        url = f"{DOAJ_API_BASE}/search/journals/{query}?pageSize=100&page={page_no}"
        data = http_get_json(url)
        results = data.get("results") or []
        if not results:
            break
        for item in results:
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

    verified.sort(key=lambda j: j["issn"])
    return verified


def _extract_article_provenance_and_id(article: dict, issn: str) -> Optional[Tuple[str, str]]:
    art_id = str(article.get("id") or "").strip()
    bj = article.get("bibjson") or {}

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
    prov = f"DOAJ-CC-BY-4.0 | ISSN:{issn} | DOAJ:{art_id} | {anchor}"
    if any(bad in prov.lower() for bad in ("openiti", "aramip", "bayan_")):
        return None
    if re.search(r"(?<![a-z0-9])nc(?![a-z0-9])", prov.lower()):
        return None

    short_id = art_id[:12] if art_id else re.sub(r"[^a-zA-Z0-9]", "", anchor)[-12:]
    return prov, short_id


def harvest_doaj_msa(
    target_count: int,
    seen_bases: Set[str],
    annotated_payloads: Optional[Dict[str, bytes]] = None,
) -> List[PassageRecord]:
    journals = discover_doaj_cc_by_arabic_journals(max_journals=35)
    existing_payloads = annotated_payloads or {}
    records: List[PassageRecord] = []
    seq = 1

    for j in journals:
        if len(records) >= target_count:
            break
        issn = j["issn"]
        aq = urllib.parse.quote(f'bibjson.journal.language:AR AND issn:"{issn}"')
        art_url = f"{DOAJ_API_BASE}/search/articles/{aq}?pageSize=45&page=1"
        adata = http_get_json(art_url)
        results = sorted(adata.get("results", []), key=lambda r: str(r.get("id", "")))

        added_for_journal = 0
        max_per_journal = 8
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
            for s in split_prose_sentences(abstract, max_len=250):
                s_clean = normalize_arabic_surface(re.sub(r"\(\s*\d+\s*\)", "", s))
                # Strictly enforce <= 250 chars and clean grammar/transliteration
                if not is_clean_fusha_unit(
                    s_clean, min_chars=50, max_chars=250, allow_digits=True
                ):
                    continue
                b_clean, _ = project_to_base(s_clean)
                if b_clean not in seen_bases:
                    cand_sents.append(s_clean)

            if not cand_sents:
                continue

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
            doc_work_id = f"doaj_{issn_slug}_{short_art_id}"
            text_register = "MSA_EXPOSITORY"
            pid = compute_passage_id(doc_work_id, text_register, units)
            preimage = canonical_passage_preimage(doc_work_id, text_register, units)
            if pid in existing_payloads:
                if existing_payloads[pid] != preimage:
                    raise ValueError(f"Conflicting payload identity for {pid}")
                continue

            rec = PassageRecord(
                passage_id=pid,
                doc_work_id=doc_work_id,
                split_cluster_id=f"cl_doaj_{issn_slug}_{short_art_id}",
                stream_pool="NATURAL_PREVALENCE_BENCHMARK",
                license_tier="COMMERCIAL_CORE",
                license_spdx="CC-BY-4.0",
                source_provenance=provenance,
                text_register=text_register,
                units=units,
            )
            records.append(rec)
            seq += 1
            added_for_journal += 1

    return records


def write_and_validate_raw_pool(
    records: Sequence[PassageRecord],
    output_path: Path,
    annotated_payloads: Optional[Dict[str, bytes]] = None,
) -> Dict[str, int]:
    existing_payloads = annotated_payloads or {}
    unannotated, already_annotated = filter_unannotated_candidates(records, existing_payloads)
    if already_annotated:
        raise ValueError(
            f"Refusing to write {len(already_annotated)} already-annotated payload(s) into raw pool: "
            f"{[r.passage_id for r in already_annotated[:5]]}"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = []
    seen_pids: Set[str] = set()
    spdx_counts: Counter = Counter()
    register_counts: Counter = Counter()
    work_counts: Counter = Counter()
    total_units = 0

    for rec in unannotated:
        dumped = json.dumps(rec.model_dump(exclude_none=True), ensure_ascii=False)
        validated = PassageRecord.model_validate(json.loads(dumped))
        if validated.license_tier != "COMMERCIAL_CORE":
            raise ValueError(f"Non-COMMERCIAL_CORE record: {validated.passage_id}")
        if validated.passage_id in seen_pids:
            raise ValueError(f"Duplicate passage_id: {validated.passage_id}")
        seen_pids.add(validated.passage_id)
        spdx_counts[validated.license_spdx] += 1
        register_counts[validated.text_register] += 1
        work_counts[validated.doc_work_id] += 1
        total_units += len(validated.units)
        lines.append(dumped)

    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "passages": len(lines),
        "units": total_units,
        "distinct_works": len(work_counts),
        **{f"spdx_{k}": v for k, v in spdx_counts.items()},
        **{f"reg_{k}": v for k, v in register_counts.items()},
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Harvest ~150 high-rhetoric COMMERCIAL_CORE passages (100 Wikisource PD + 50 DOAJ CC-BY-4.0)."
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl"),
        help="Destination JSONL path (default: data/raw_pool/passages_raw.jsonl)",
    )
    parser.add_argument(
        "--classical-count",
        type=int,
        default=100,
        help="Target number of Classical Public-Domain passages (default: 100)",
    )
    parser.add_argument(
        "--msa-count",
        type=int,
        default=50,
        help="Target number of Modern MSA CC-BY-4.0 passages (default: 50)",
    )
    args = parser.parse_args(argv)

    _prefer_ipv4_getaddrinfo()
    annotated_payloads, seen_bases = load_existing_payload_index()
    print(
        f"Loaded {len(annotated_payloads)} existing annotated payloads "
        f"({len(seen_bases)} unit base-texts) across all annotated stores for exclusion."
    )

    print(f"Harvesting {args.classical_count} Classical Public-Domain passages from Arabic Wikisource...")
    classical_records = harvest_wikisource_classical(
        args.classical_count, seen_bases, annotated_payloads=annotated_payloads
    )
    print(f"  -> Harvested {len(classical_records)} Classical PD passages.")

    print(f"Harvesting {args.msa_count} Modern MSA CC-BY-4.0 passages from DOAJ...")
    msa_records = harvest_doaj_msa(
        args.msa_count, seen_bases, annotated_payloads=annotated_payloads
    )
    print(f"  -> Harvested {len(msa_records)} Modern MSA CC-BY-4.0 passages.")

    all_records = [*classical_records, *msa_records]
    out_path = Path(args.output)
    stats = write_and_validate_raw_pool(
        all_records, out_path, annotated_payloads=annotated_payloads
    )

    print(f"\n=== Raw Pool Harvest Summary ({out_path}) ===")
    for k, v in sorted(stats.items()):
        print(f"  {k:28s}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
