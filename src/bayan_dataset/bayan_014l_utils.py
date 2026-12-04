"""Reusable acquisition, segmentation, language screening, and leakage utilities for BAYAN-014L."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base, sanitize_display_text
from bayan_dataset.schema import HemistichSpans, PassageUnit

try:
    import langid  # type: ignore

    _HAS_LANGID = True
except Exception:
    _HAS_LANGID = False

PERSIAN_MARKERS = {
    "از", "است", "در", "این", "آن", "که", "را", "با", "یک", "یکی", "شود", "شد", "بود",
    "نیست", "هست", "های", "برای", "براي", "خود", "دیگر", "همه", "چون", "اگر",
    "می", "می‌", "نیز", "کنند", "کرد", "دارد", "دارند", "باشد", "باشند", "گفت",
    "شده", "گردید", "توان", "می‌توان", "بسیار", "يكي", "هاي", "مي", "نيست", "ديگر",
    "اين", "كه", "چيست", "سخن", "چنين", "همين",
}
URDU_MARKERS = {"ہے", "ہیں", "کا", "کی", "کے", "کو", "سے", "میں", "اور", "نہیں", "تھا", "تھی", "تھے"}
ARABIC_MARKERS = {
    "في", "من", "على", "إلى", "الى", "عن", "مع", "هذا", "هذه", "ذلك", "تلك", "التي", "الذي",
    "الذين", "أن", "إن", "كان", "كانت", "لم", "لن", "قد", "لا", "ما", "هو", "هي",
    "هم", "نحن", "أنت", "بين", "عند", "بعد", "قبل", "كل", "بعض", "غير", "أو", "ثم", "حتى",
    "كما", "لأن", "إذا", "لكن", "وقد", "ولم", "وهو", "وهي", "وفي", "ومن", "وعلى",
}
PERSIAN_CHARS = set("پچژگ")
URDU_CHARS = set("ٹڈڑںےھہ")


def norm_ar(text: str) -> str:
    """Normalize Arabic text for deterministic duplicate & overlap checks."""
    try:
        base, _ = project_to_base(text)
    except Exception:
        base = text
    s = base.replace("\u0640", "")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\u0600-\u06FF0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tok_jaccard(a: str, b: str) -> float:
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def screen_arabic_unit(text: str, min_chars: int = 16, max_chars: int = 320) -> Dict[str, Any]:
    """Screen a unit for Arabic language validity, malformed text, metadata, or truncation."""
    if not text or not text.strip():
        return {"status": "MALFORMED", "language": "EMPTY", "confidence": 1.0, "evidence": ["empty"]}
    if "\ufffd" in text:
        return {"status": "MALFORMED", "language": "REPLACEMENT_CHAR", "confidence": 1.0, "evidence": ["U+FFFD"]}

    stripped = text.strip()
    if len(stripped) < min_chars:
        return {"status": "TRUNCATED_OR_SHORT", "language": "ARABIC_SHORT", "confidence": 0.9, "evidence": [f"len={len(stripped)}<{min_chars}"]}
    if len(stripped) > max_chars:
        return {"status": "TOO_LONG", "language": "ARABIC_LONG", "confidence": 0.9, "evidence": [f"len={len(stripped)}>{max_chars}"]}

    # Reject obvious metadata / bibliography / table lines
    if re.search(r"(https?://|www\.|DOI:|ISSN|ISBN|\|\s*\||={3,})", stripped, re.IGNORECASE):
        return {"status": "METADATA_OR_NOISE", "language": "NON_PROSE", "confidence": 0.95, "evidence": ["url_or_markup"]}

    ar_chars = sum(1 for c in stripped if "\u0600" <= c <= "\u06FF")
    lat_chars = sum(1 for c in stripped if "a" <= c.lower() <= "z")
    other_chars = sum(1 for c in stripped if c.isalpha() and not ("\u0600" <= c <= "\u06FF") and not ("a" <= c.lower() <= "z"))
    total_alpha = ar_chars + lat_chars + other_chars
    if total_alpha == 0 or ar_chars < 10:
        return {"status": "MALFORMED", "language": "NO_ARABIC_ALPHA", "confidence": 0.95, "evidence": [f"ar_chars={ar_chars}"]}

    lat_ratio = lat_chars / total_alpha
    other_ratio = other_chars / total_alpha
    if other_ratio > 0.25 or lat_ratio > 0.35:
        return {"status": "NON_ARABIC", "language": "LATIN_OR_OTHER_SCRIPT", "confidence": 0.95, "evidence": [f"lat_ratio={lat_ratio:.2f}"]}

    # Check broken PDF letter splits (e.g. single-letter tokens repeated)
    raw_toks = re.findall(r"[\u0600-\u06FF\u200c]+", stripped)
    if len(raw_toks) < 3:
        return {"status": "TRUNCATED_OR_SHORT", "language": "TOO_FEW_TOKENS", "confidence": 0.9, "evidence": [f"tokens={len(raw_toks)}"]}
    single_char_toks = sum(1 for t in raw_toks if len(re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)) == 1)
    if len(raw_toks) >= 6 and (single_char_toks / len(raw_toks)) > 0.35:
        return {"status": "MALFORMED", "language": "BROKEN_LETTER_SPLITS", "confidence": 0.9, "evidence": [f"single_char_ratio={single_char_toks/len(raw_toks):.2f}"]}

    p_chars = sum(1 for c in stripped if c in PERSIAN_CHARS)
    u_chars = sum(1 for c in stripped if c in URDU_CHARS)
    kaf_ye_p = sum(1 for c in stripped if c in ("ک", "ی"))
    norm_toks = [re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t).replace("ی", "ي").replace("ک", "ك") for t in raw_toks]
    fa_norm = {s.replace("ی", "ي").replace("ک", "ك") for s in PERSIAN_MARKERS}
    fa_hits = [t for t in norm_toks if t in fa_norm]
    ur_hits = [t for t in raw_toks if t in URDU_MARKERS]
    ar_hits = [t for t in norm_toks if t in ARABIC_MARKERS]
    al_prefix = sum(1 for t in norm_toks if t.startswith("ال") and len(t) > 3)

    n_toks = max(1, len(raw_toks))
    fa_score = (len(fa_hits) + 0.5 * p_chars + 0.25 * kaf_ye_p) / n_toks
    ur_score = (len(ur_hits) + 0.5 * u_chars) / n_toks
    ar_score = (len(ar_hits) + 0.5 * al_prefix) / n_toks

    evidence: List[str] = []
    if p_chars:
        evidence.append(f"persian_chars={p_chars}")
    if kaf_ye_p:
        evidence.append(f"persian_kaf_ye={kaf_ye_p}")
    if fa_hits:
        evidence.append(f"fa_markers={fa_hits[:5]}")
    if ur_hits:
        evidence.append(f"ur_markers={ur_hits[:5]}")

    if ur_score >= 0.20 and len(ur_hits) >= 2 and ur_score > ar_score:
        return {"status": "NON_ARABIC", "language": "URDU", "confidence": round(min(0.99, 0.6 + ur_score), 3), "evidence": evidence}
    if (len(fa_hits) >= 3 and fa_score >= 0.20 and ar_score < 0.25) or (kaf_ye_p >= 3 and len(fa_hits) >= 2 and len(ar_hits) == 0):
        return {"status": "NON_ARABIC", "language": "PERSIAN", "confidence": round(min(0.99, 0.6 + fa_score), 3), "evidence": evidence}

    if _HAS_LANGID and ar_score == 0 and (fa_hits or ur_hits or p_chars or u_chars):
        lang, _ = langid.classify(stripped)
        if lang in ("fa", "ur"):
            return {"status": "QUARANTINE_AMBIGUOUS", "language": lang.upper(), "confidence": 0.7, "evidence": evidence + [f"langid={lang}"]}

    if lat_ratio > 0.15:
        return {"status": "QUARANTINE_MIXED", "language": "MIXED_ARABIC_LATIN", "confidence": 0.8, "evidence": [f"lat_ratio={lat_ratio:.2f}"]}

    return {"status": "VALID_ARABIC", "language": "ARABIC", "confidence": round(min(0.99, 0.75 + 0.25 * min(1.0, ar_score + 0.2)), 3), "evidence": evidence}


def clean_wikisource_surface(text: str) -> str:
    """Clean Wikisource markup while preserving exact Arabic orthography and diacritics."""
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.DOTALL)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\[\[([^|\]]+\|)?([^\]]+)\]\]", r"\2", s)
    s = re.sub(r"\{\{[^}]*\}\}", " ", s)
    s = re.sub(r"\[\d+\]", "", s)
    s = re.sub(r"[«»\"“”]", lambda m: m.group(0), s)
    s = re.sub(r"\s+", " ", s).strip()
    return sanitize_display_text(s)


def segment_poetry_ordered(wikitext: str) -> List[Dict[str, Any]]:
    """Segment a Wikisource poem into ordered bayt records BEFORE any target filtering."""
    ordered: List[Dict[str, Any]] = []
    pos = 0

    def add_bayt(sadr_raw: str, ajuz_raw: str) -> None:
        nonlocal pos
        sadr = clean_wikisource_surface(sadr_raw)
        ajuz = clean_wikisource_surface(ajuz_raw)
        if not sadr or not ajuz:
            return
        disp = sanitize_display_text(f"{sadr} *** {ajuz}")
        s_base, _ = project_to_base(sadr)
        a_base, _ = project_to_base(ajuz)
        t_base, _ = project_to_base(disp)
        expected_len = len(s_base) + 5 + len(a_base)
        if len(t_base) != expected_len or not s_base or not a_base:
            return
        scr = screen_arabic_unit(t_base, min_chars=14, max_chars=240)
        ordered.append({
            "source_unit_position": pos,
            "unit_kind": "POETIC_BAYT",
            "text_display": disp,
            "text_base": t_base,
            "hemistich_spans": {"sadr": [0, len(s_base)], "ajuz": [len(s_base) + 5, len(t_base)]},
            "screen": scr,
            "eligible": scr["status"] == "VALID_ARABIC",
        })
        pos += 1

    # Strip {{أبيات| and trailing }} wrappers while preserving inner lines
    norm_wt = re.sub(r"\{\{أبيات\|", "", wikitext)
    lines = norm_wt.splitlines()
    pending_sadr: Optional[str] = None
    in_header = False

    for raw_line in lines:
        ln = raw_line.strip()
        if ln.startswith("{{ترويسة"):
            in_header = True
            continue
        if in_header:
            if ln.startswith("}}"):
                in_header = False
            continue
        if not ln or ln in ("}}", "|}") or ln.startswith(("==", "{{تصنيف", "[[تصنيف", "[[Category", "{|", "|-", "!", "#", "'''")):
            pending_sadr = None
            continue

        # Format 1: {{بيت|sadr|ajuz}}
        m_bayt = re.search(r"\{\{بيت\|([^|{}]+)\|([^|{}]+)\}\}", ln)
        if m_bayt:
            pending_sadr = None
            add_bayt(m_bayt.group(1), m_bayt.group(2))
            continue

        # Format 2: sadr\\ajuz
        if "\\\\" in ln:
            pending_sadr = None
            parts = [p.strip().rstrip("}") for p in ln.split("\\\\", 1)]
            if len(parts) == 2:
                add_bayt(parts[0], parts[1])
            continue

        # Format 3: alternating sadr| \n ajuz|
        if ln.endswith("|"):
            half = ln[:-1].strip()
            if pending_sadr is None:
                pending_sadr = half
            else:
                add_bayt(pending_sadr, half)
                pending_sadr = None
            continue

        # Format 4: *** / ... / double-space
        pending_sadr = None
        cleaned = clean_wikisource_surface(ln)
        for sep in (" *** ", " ... ", "   ", "  "):
            if sep in cleaned:
                p = [x.strip() for x in cleaned.split(sep) if x.strip()]
                if len(p) == 2:
                    add_bayt(p[0], p[1])
                break
    return ordered


def split_prose_sentences_ordered(text: str, max_len: int = 260) -> List[str]:
    """Deterministic Arabic prose sentence splitter preserving order."""
    s = re.sub(r"\s+", " ", text).strip()
    if not s:
        return []
    raw_parts = re.split(r"(?<=[.؟!؛])\s+", s)
    out: List[str] = []
    for part in raw_parts:
        p = part.strip()
        if not p:
            continue
        if len(p) <= max_len:
            out.append(p)
        else:
            # Split at Arabic comma if too long
            sub = re.split(r"(?<=،)\s+", p)
            buf = ""
            for chunk in sub:
                if not buf:
                    buf = chunk
                elif len(buf) + 1 + len(chunk) <= max_len:
                    buf = f"{buf} {chunk}"
                else:
                    out.append(buf)
                    buf = chunk
            if buf:
                out.append(buf)
    # Final safety split for unpunctuated classical prose blocks
    final_out: List[str] = []
    for item in out:
        if len(item) <= max_len:
            final_out.append(item)
        else:
            words = item.split()
            buf = ""
            for w in words:
                if not buf:
                    buf = w
                elif len(buf) + 1 + len(w) <= max_len:
                    buf = f"{buf} {w}"
                else:
                    final_out.append(buf)
                    buf = w
            if buf:
                final_out.append(buf)
    return final_out


def segment_prose_ordered(paragraphs: Sequence[str], min_chars: int = 20, max_chars: int = 260) -> List[Dict[str, Any]]:
    """Segment prose paragraphs into ordered sentences BEFORE target filtering."""
    ordered: List[Dict[str, Any]] = []
    pos = 0
    for para_idx, para in enumerate(paragraphs):
        sents = split_prose_sentences_ordered(para, max_len=max_chars)
        for sent_idx, raw_sent in enumerate(sents):
            disp = sanitize_display_text(raw_sent)
            t_base, _ = project_to_base(disp)
            scr = screen_arabic_unit(t_base, min_chars=min_chars, max_chars=max_chars)
            ordered.append({
                "source_unit_position": pos,
                "para_idx": para_idx,
                "sent_idx": sent_idx,
                "unit_kind": "PROSE_SENTENCE",
                "text_display": disp,
                "text_base": t_base,
                "hemistich_spans": None,
                "screen": scr,
                "eligible": scr["status"] == "VALID_ARABIC",
            })
            pos += 1
    return ordered


def build_verified_context_window(
    ordered_units: Sequence[Dict[str, Any]],
    pos: int,
    same_para_only: bool = True,
) -> Tuple[List[PassageUnit], str, Dict[str, Any]]:
    """Build PassageUnit list using ONLY true immediately adjacent units (pos-1, pos, pos+1).

    Never skips a rejected neighbor to pick pos-2 or pos+2.
    """
    cur = ordered_units[pos]
    prev_u = ordered_units[pos - 1] if pos > 0 else None
    next_u = ordered_units[pos + 1] if pos + 1 < len(ordered_units) else None

    if same_para_only and "para_idx" in cur:
        if prev_u is not None and prev_u.get("para_idx") != cur["para_idx"]:
            prev_u = None
        if next_u is not None and next_u.get("para_idx") != cur["para_idx"]:
            next_u = None

    prev_ok = prev_u is not None and prev_u["eligible"]
    next_ok = next_u is not None and next_u["eligible"]

    units: List[PassageUnit] = []
    idx = 0

    def to_pu(u: Dict[str, Any], uid: str, uidx: int) -> PassageUnit:
        hs = HemistichSpans(**u["hemistich_spans"]) if u.get("hemistich_spans") else None
        return PassageUnit(
            unit_id=uid,
            unit_index=uidx,
            unit_kind=u["unit_kind"],
            text_display=u["text_display"],
            text_base=u["text_base"],
            hemistich_spans=hs,
        )

    if prev_ok and prev_u is not None:
        units.append(to_pu(prev_u, "u_prev", idx))
        idx += 1
    units.append(to_pu(cur, "u_target", idx))
    idx += 1
    if next_ok and next_u is not None:
        units.append(to_pu(next_u, "u_next", idx))

    if prev_ok and next_ok:
        status = "VERIFIED_CONTIGUOUS_PREV_NEXT"
    elif prev_ok:
        status = "VERIFIED_CONTIGUOUS_PREV_ONLY"
    elif next_ok:
        status = "VERIFIED_CONTIGUOUS_NEXT_ONLY"
    else:
        status = "SINGLE_UNIT_NO_CONTEXT"

    ledger_info = {
        "source_unit_position": cur["source_unit_position"],
        "prev_position": prev_u["source_unit_position"] if prev_ok and prev_u else None,
        "next_position": next_u["source_unit_position"] if next_ok and next_u else None,
        "prev_rejected_reason": None if (prev_u is None or prev_ok) else prev_u["screen"]["status"],
        "next_rejected_reason": None if (next_u is None or next_ok) else next_u["screen"]["status"],
        "context_continuity": status,
    }
    return units, status, ledger_info


class LeakageIndex:
    """Cross-dataset duplicate, overlap, containment, and leakage-group detector."""

    def __init__(self) -> None:
        self.passage_ids: Set[str] = set()
        self.norm_targets: Dict[str, Tuple[str, Optional[str]]] = {}  # norm -> (source_tag, work_id)
        self.norm_units: Dict[str, Tuple[str, Optional[str]]] = {}    # norm -> (source_tag, work_id)
        self.work_ids: Set[str] = set()
        self.author_ids: Set[str] = set()
        self.token_buckets: Dict[str, List[Tuple[str, Set[str], str]]] = defaultdict(list)

    def add_record(self, rec: Dict[str, Any], source_tag: str) -> None:
        pid = rec.get("passage_id")
        if pid:
            self.passage_ids.add(pid)
        src = rec.get("source", rec)
        wid = src.get("doc_work_id")
        if wid:
            self.work_ids.add(wid)
        if src.get("author_id"):
            self.author_ids.add(src["author_id"])

        units = rec.get("units") or []
        tuid = rec.get("target_unit_id", "u_target")
        for u in units:
            txt = u.get("text_base") or u.get("text_display") or ""
            n = norm_ar(txt)
            if not n:
                continue
            self.norm_units.setdefault(n, (source_tag, wid))
            if u.get("unit_id") == tuid or len(units) == 1:
                self.norm_targets.setdefault(n, (source_tag, wid))
                toks = set(n.split())
                if len(toks) >= 4:
                    for tok in sorted(toks)[:3]:
                        self.token_buckets[tok].append((n, toks, source_tag))

    @classmethod
    def from_paths(cls, paths_with_tags: Sequence[Tuple[Path, str]]) -> "LeakageIndex":
        idx = cls()
        for path, tag in paths_with_tags:
            if not path.is_file():
                continue
            for ln in path.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                obj = json.loads(ln)
                if "original_candidate" in obj and isinstance(obj["original_candidate"], dict):
                    idx.add_record(obj["original_candidate"], tag)
                else:
                    idx.add_record(obj, tag)
        return idx

    def check_candidate(
        self,
        passage_id: str,
        units: Sequence[PassageUnit],
        target_unit_id: str = "u_target",
        doc_work_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        if passage_id in self.passage_ids:
            return {"reason": "EXACT_PASSAGE_ID_DUPLICATE", "matched_source": "existing_passage_id"}

        for u in units:
            n = norm_ar(u.text_base)
            if not n:
                continue
            if u.unit_id == target_unit_id and n in self.norm_targets:
                tag, _ = self.norm_targets[n]
                return {"reason": "EXACT_NORMALIZED_TARGET_DUPLICATE", "matched_source": tag}
            if n in self.norm_units:
                tag, m_wid = self.norm_units[n]
                if doc_work_id is None or m_wid != doc_work_id:
                    kind = "TARGET_TO_CONTEXT_OVERLAP" if u.unit_id == target_unit_id else "CONTEXT_OVERLAP"
                    return {"reason": kind, "matched_source": tag}

            if u.unit_id == target_unit_id:
                toks = set(n.split())
                if len(toks) >= 4:
                    checked: Set[str] = set()
                    for tok in sorted(toks)[:4]:
                        for cand_n, cand_toks, tag in self.token_buckets.get(tok, []):
                            if cand_n in checked:
                                continue
                            checked.add(cand_n)
                            if len(n) >= 24 and len(cand_n) >= 24 and (n in cand_n or cand_n in n):
                                return {"reason": "CONTAINMENT_OVERLAP", "matched_source": tag}
                            jacc = len(toks & cand_toks) / len(toks | cand_toks)
                            if jacc >= 0.80:
                                return {"reason": "NEAR_DUPLICATE_JACCARD", "score": round(jacc, 3), "matched_source": tag}
        return None


def discover_rhetorical_cues(text_base: str) -> Dict[str, Any]:
    """Deterministic hypothesis-only rhetorical cue detector for Stream B & Challenge Eval."""
    cues: List[Tuple[str, str]] = []

    # MAJAZ_AQLI cues (check before MAJAZ_MURSAL so attribution patterns aren't shadowed)
    ma_patterns = [
        (r"\b(بنى الأمير|بنى الملك|أجرى الخليفة|هزم الأمير)\b", "MAJAZ_AQLI_SABABIYYA"),
        (r"\b(الدهر|الزمان|الليالي|الأيام|الربيع|الصيف|الشتاء)\b.*\b(أشاب|أفنى|أنبت|سر|ساء|أضحك|أبكى|فرق|جمع)\b", "MAJAZ_AQLI_ZAMANIYYA"),
        (r"\b(نهاره صائم|ليله قائم|عيشة راضية|سيل مفعم|نهر جار)\b", "MAJAZ_AQLI_ZAMANIYYA_OR_PARTICIPLE"),
    ]
    for pat, label in ma_patterns:
        if re.search(pat, text_base):
            cues.append(("MAJAZ_AQLI", label))

    # MAJAZ_MURSAL cues
    mm_patterns = [
        (r"\b(أيديهم|يده|يديك|كف|كفيه|أصابعهم|أناملهم|لسانه|عينه|عيونهم|رقبة)\b", "MAJAZ_MURSAL_JUZIYYA_OR_SABABIYYA"),
        (r"\b(القرية|المدينة|المجلس|النادي|الدار|القوم|الأرض|السماء)\b", "MAJAZ_MURSAL_MAHALLIYYA_OR_HALLIYYA"),
        (r"\b(غيث|مطر|كأس|خمرا|يتامى)\b", "MAJAZ_MURSAL_CAUSE_OR_STATE"),
    ]
    for pat, label in mm_patterns:
        if re.search(pat, text_base):
            cues.append(("MAJAZ_MURSAL", label))

    # KINAYA cues
    kin_patterns = [
        (r"\b(كثير الرماد|جبان الكلب|نؤوم الضحى|طويل النجاد|نقي الثوب|بيض الوجوه|صفر الأنامل|عض أصابعه|قلب كفيه)\b", "KINAYA_SIFA"),
        (r"\b(المجد في ركابه|الكرم بين برديه|العز في بيته|الجود في كفه)\b", "KINAYA_NISBA"),
        (r"\b(موطن الأسرار|بنت الشفة|أبناء السبيل|أم القرى)\b", "KINAYA_MAWSUF"),
    ]
    for pat, label in kin_patterns:
        if re.search(pat, text_base):
            cues.append(("KINAYA", label))

    # TASHBIH cues
    if re.search(r"\b(كأن|كأنما|كأنهم|كأنها|كأنه|مثلما|يشبه|يحاكي|يضاهي)\b", text_base):
        cues.append(("TASHBIH", "TASHBIH_ADAT_CUE"))
    elif re.search(r"\bو[ال]?[أ-ي]+\s+ك[ال]?[أ-ي]+", text_base):
        cues.append(("TASHBIH", "TASHBIH_KAF_CUE"))

    # ISTIARA cues
    if re.search(r"\b(بكت السماء|ضحك الصبح|ابتسم الزهر|أنّ|ناجى|اشتكى|تنفس الصبح|عانق|انقض|افترس)\b", text_base):
        cues.append(("ISTIARA", "ISTIARA_PERSONIFICATION_OR_VERB"))

    # HARD_NEGATIVE cues
    if re.search(r"\b(على سبيل المثال|مثل هذه|مثل هذا|كما ذكرنا|يبدو كأنه|في هذا الإطار|من ناحية أخرى)\b", text_base):
        cues.append(("HARD_NEGATIVE", "LITERAL_TAXONOMIC_OR_EPISTEMIC_CUE"))

    primary_hyp = cues[0][0] if cues else "NATURAL_UNCUED"
    return {
        "primary_hypothesis": primary_hyp,
        "cues": [c[1] for c in cues],
        "is_unconfirmed_hypothesis": True,
    }
