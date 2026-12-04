"""Deterministic external dataset adapter and pilot packager for BAYAN-016B.

Adapts the authorized external Arabic rhetoric dataset (`arabic-rhetoric-run-023`)
into BAYAN's BGRG v2.1-Core research infrastructure while preserving immutable
external originals, contributor attribution, field-level adaptation statuses,
cross-corpus deduplication/isolation, and blind independent validation packages.
"""

from __future__ import annotations

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
import unicodedata
import zipfile

import jsonschema

from bayan_dataset.compiler import compile_candidate
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_span_to_display, project_to_base, sanitize_display_text

ADAPTER_VERSION = "bayan-016b-adapter/1.0.0"
MAPPING_REGISTRY_VERSION = "bayan-016b-mapping/v1.0.0"

ADAPTATION_STATUSES = {
    "LOSSLESS_DIRECT_MAPPING",
    "DETERMINISTIC_DERIVATION",
    "REQUIRES_LINGUISTIC_REVIEW",
    "MISSING_REQUIRED_COMPONENT",
    "OUT_OF_SCHEMA",
    "DISPUTED",
    "NOT_APPLICABLE",
}

# Canonical scholarly source mapping: external source.work -> metadata
CANONICAL_SOURCE_MAP: Dict[str, Dict[str, Any]] = {
    "إعراب القرآن وبيانه": {
        "doc_work_id": "irab_alquran_wa_bayanuhu_darwish",
        "scholarly_source": "إعراب القرآن وبيانه لمحيي الدين الدرويش",
        "scholarly_author": "محيي الدين الدرويش",
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "جواهر البلاغة": {
        "doc_work_id": "jawahir_albalagha_alhashimi",
        "scholarly_source": "جواهر البلاغة في المعاني والبيان والبديع لأحمد الهاشمي",
        "scholarly_author": "أحمد الهاشمي",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "البلاغة الواضحة": {
        "doc_work_id": "albalagha_alwadiha_jarim_amin",
        "scholarly_source": "البلاغة الواضحة لعلي الجارم ومصطفى أمين",
        "scholarly_author": "علي الجارم ومصطفى أمين",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "التحرير والتنوير": {
        "doc_work_id": "altahrir_waltanwir_ibn_ashur",
        "scholarly_source": "التحرير والتنوير للطاهر بن عاشور",
        "scholarly_author": "محمد الطاهر بن عاشور",
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "القرآن الكريم، نسخة برهان المحلية": {
        "doc_work_id": "quran_karim",
        "scholarly_source": "القرآن الكريم (نسخة برهان المحلية)",
        "scholarly_author": None,
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": False,
    },
    "القرآن الكريم؛ نسخة برهان المحلية": {
        "doc_work_id": "quran_karim",
        "scholarly_source": "القرآن الكريم (نسخة برهان المحلية)",
        "scholarly_author": None,
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": False,
    },
    "القرآن الكريم؛ مجموعة برهان": {
        "doc_work_id": "quran_karim",
        "scholarly_source": "القرآن الكريم (مجموعة برهان)",
        "scholarly_author": None,
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": False,
    },
    "القرآن الكريم؛ برهان ملف الاستعارات": {
        "doc_work_id": "quran_karim",
        "scholarly_source": "القرآن الكريم (برهان ملف الاستعارات)",
        "scholarly_author": None,
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": False,
    },
    "القرآن الكريم": {
        "doc_work_id": "quran_karim",
        "scholarly_source": "القرآن الكريم",
        "scholarly_author": None,
        "default_original_work": "القرآن الكريم",
        "default_original_author": None,
        "is_commentary_or_textbook": False,
    },
    "الإيضاح في علوم البلاغة": {
        "doc_work_id": "alidah_fi_ulum_albalagha_qazwini",
        "scholarly_source": "الإيضاح في علوم البلاغة للخطيب القزويني",
        "scholarly_author": "الخطيب القزويني",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "الصناعتين: الكتابة والشعر": {
        "doc_work_id": "kitab_alsinaatayn_alaskari",
        "scholarly_source": "كتاب الصناعتين: الكتابة والشعر لأبي هلال العسكري",
        "scholarly_author": "أبو هلال العسكري",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "المثل السائر في أدب الكاتب والشاعر": {
        "doc_work_id": "almathal_alsair_ibn_alathir",
        "scholarly_source": "المثل السائر في أدب الكاتب والشاعر لابن الأثير",
        "scholarly_author": "ضياء الدين ابن الأثير",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "العمدة في محاسن الشعر وآدابه": {
        "doc_work_id": "alumda_ibn_rashiq",
        "scholarly_source": "العمدة في محاسن الشعر وآدابه لابن رشيق",
        "scholarly_author": "ابن رشيق القيرواني",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "دلائل الإعجاز": {
        "doc_work_id": "dalail_alijaz_aljurjani",
        "scholarly_source": "دلائل الإعجاز لعبد القاهر الجرجاني",
        "scholarly_author": "عبد القاهر الجرجاني",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
    "الكناية والتعريض، ضمن رسائل الثعالبي": {
        "doc_work_id": "alkinaya_waltarid_althaalibi",
        "scholarly_source": "الكناية والتعريض للثعالبي",
        "scholarly_author": "أبو منصور الثعالبي",
        "default_original_work": None,
        "default_original_author": None,
        "is_commentary_or_textbook": True,
    },
}

# Known two-bayt multiline external passages (verified by content inspection)
TWO_BAYT_MULTILINE_IDS = {
    "wadiha-06-0079",
    "darwish-ch008-b1533-u0",
    "wadiha-20-0084",
    "run005-simile-focused-001",
}

# Majaz Mursal supported BAYAN alaqa prefixes
MAJAZ_MURSAL_ALAQA_PREFIXES: List[Tuple[Tuple[str, ...], str]] = [
    (("السببية", "سببية"), "SABABIYYA"),
    (("المسببية", "المسبَّبية", "المسبّبية", "مسببية"), "MUSABBABIYYA"),
    (("الجزئية", "جزئية"), "JUZIYYA"),
    (("الكلية", "كلية"), "KULLIYYA"),
    (("المحلية", "المحلّية", "محلية"), "MAHALLIYYA"),
    (("الحالية", "الحالّية", "حالية"), "HALLIYYA"),
    (("اعتبار ما كان", "ما كان"), "ITIBAR_MA_KANA"),
    (("اعتبار ما يكون", "اعتبار ما يؤول", "ما يكون"), "ITIBAR_MA_YAKUNU"),
    (("الآلية", "آلية"), "ALIYYA"),
    (("المجاورة", "مجاورة"), "MUJAWARA"),
]

# Majaz Aqli supported BAYAN isnad_alaqa prefixes
MAJAZ_AQLI_ALAQA_PREFIXES: List[Tuple[Tuple[str, ...], str]] = [
    (("السببية", "سببية"), "SABABIYYA"),
    (("الزمانية", "الزمان:", "الزمان؛", "الظرفية الزمانية"), "ZAMANIYYA"),
    (("المكانية", "المكان:", "المكان؛"), "MAKANIYYA"),
    (("المصدرية", "المصدر:"), "MASDARIYYA"),
    (("الفاعلية", "فاعلية"), "FAILIYYA"),
    (("المفعولية", "مفعولية"), "MAFULIYYA"),
]

TASHBIH_SUBTYPE_MAP: Dict[Optional[str], Dict[str, Any]] = {
    "مرسل مفصل": {"scope": "MUFRAD", "pairing_topology": "SINGLE", "completeness": "MURSAL_MUFASSAL", "status": "DETERMINISTIC_DERIVATION"},
    "مرسل مجمل": {"scope": "MUFRAD", "pairing_topology": "SINGLE", "completeness": "MURSAL_MUJMAL", "status": "DETERMINISTIC_DERIVATION"},
    "مؤكد مفصل": {"scope": "MUFRAD", "pairing_topology": "SINGLE", "completeness": "MUAKKAD_MUFASSAL", "status": "DETERMINISTIC_DERIVATION"},
    "مؤكد مجمل": {"scope": "MUFRAD", "pairing_topology": "SINGLE", "completeness": "BALIGH", "status": "REQUIRES_LINGUISTIC_REVIEW"},
    "مؤكد": {"scope": "MUFRAD", "pairing_topology": "SINGLE", "completeness": None, "status": "REQUIRES_LINGUISTIC_REVIEW"},
    "بليغ": {"scope": "MUFRAD", "pairing_topology": "SINGLE", "completeness": "BALIGH", "status": "DETERMINISTIC_DERIVATION"},
    "تمثيلي": {"scope": "TAMTHILI", "pairing_topology": "SINGLE", "completeness": "TAMTHILI", "status": "DETERMINISTIC_DERIVATION"},
    "تمثيل": {"scope": "TAMTHILI", "pairing_topology": "SINGLE", "completeness": "TAMTHILI", "status": "DETERMINISTIC_DERIVATION"},
    "تمثيلي مرسل": {"scope": "TAMTHILI", "pairing_topology": "SINGLE", "completeness": "TAMTHILI", "status": "DETERMINISTIC_DERIVATION"},
    "تمثيلي مرسل مجمل": {"scope": "TAMTHILI", "pairing_topology": "SINGLE", "completeness": "TAMTHILI", "status": "DETERMINISTIC_DERIVATION"},
    "تمثيلي مرسل مفصل": {"scope": "TAMTHILI", "pairing_topology": "SINGLE", "completeness": "TAMTHILI", "status": "DETERMINISTIC_DERIVATION"},
    "ضمني": {"scope": "DIMNI", "pairing_topology": "SINGLE", "completeness": "DIMNI", "status": "DETERMINISTIC_DERIVATION"},
    "مقلوب مرسل": {"scope": "MAQLUB", "pairing_topology": "SINGLE", "completeness": None, "status": "DETERMINISTIC_DERIVATION"},
    "مقلوب مرسل مجمل": {"scope": "MAQLUB", "pairing_topology": "SINGLE", "completeness": "MURSAL_MUJMAL", "status": "DETERMINISTIC_DERIVATION"},
    "تسوية مرسل مفصل": {"scope": "MUFRAD", "pairing_topology": "TASWIYA", "completeness": "MURSAL_MUFASSAL", "status": "REQUIRES_LINGUISTIC_REVIEW"},
    None: {"scope": None, "pairing_topology": None, "completeness": None, "status": "MISSING_REQUIRED_COMPONENT"},
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalize_arabic_for_dedup(text: str) -> str:
    """Normalize Arabic text for cross-corpus duplicate and containment screening."""
    base, _ = project_to_base(sanitize_display_text(text))
    base = re.sub(
        r"[\(\)（）\[\]\{\}«»\"'،؛:.!؟\?\-\u06dd\u06de\u0660-\u0669\d…]+",
        " ",
        base,
    )
    base = base.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    base = base.replace("ى", "ي").replace("ة", "ه")
    base = re.sub(r"\s+", " ", base).strip()
    return base


def token_jaccard(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def verify_external_archive_and_manifest(
    archive_path: Optional[Path],
    unpacked_dir: Path,
    expected_archive_size: int = 332739,
    expected_archive_sha256: str = "636287393c468452385f3079049efd96df4d2a0f5c8df067b420eabf86daf21e",
) -> Dict[str, Any]:
    """Verify original archive size/SHA-256 and all manifest.json file checksums."""
    manifest = json.loads((unpacked_dir / "manifest.json").read_text(encoding="utf-8"))
    archive_info: Dict[str, Any] = {
        "expected_size": expected_archive_size,
        "expected_sha256": expected_archive_sha256,
        "verified": False,
    }
    if archive_path is not None and archive_path.exists():
        actual_size = archive_path.stat().st_size
        actual_sha = sha256_file(archive_path)
        archive_info.update(
            {
                "actual_size": actual_size,
                "actual_sha256": actual_sha,
                "verified": (actual_size == expected_archive_size and actual_sha == expected_archive_sha256),
            }
        )

    mismatches: List[Dict[str, str]] = []
    verified_files = 0
    for rel, expected_sha in manifest["files_sha256"].items():
        p = unpacked_dir / rel
        if not p.exists():
            mismatches.append({"file": rel, "expected": expected_sha, "actual": "MISSING"})
        else:
            actual_sha = sha256_file(p)
            if actual_sha != expected_sha:
                mismatches.append({"file": rel, "expected": expected_sha, "actual": actual_sha})
            else:
                verified_files += 1

    return {
        "archive": archive_info,
        "manifest_snapshot_id": manifest.get("snapshot_id"),
        "manifest_snapshot_date": manifest.get("snapshot_date"),
        "manifest_files_total": len(manifest["files_sha256"]),
        "manifest_files_verified": verified_files,
        "manifest_mismatches": mismatches,
        "manifest_verified": len(mismatches) == 0,
    }


def audit_external_master(
    records: List[Dict[str, Any]],
    schema: Dict[str, Any],
    csv_row_count: Optional[int] = None,
) -> Dict[str, Any]:
    """Perform independent structural and offset integrity audit on external records."""
    validator = jsonschema.Draft202012Validator(schema)
    schema_errors: List[Dict[str, Any]] = []
    passage_ids: List[str] = []
    figure_ids: List[str] = []
    invalid_spans: List[Dict[str, Any]] = []
    discontinuous_fig_spans = 0
    discontinuous_role_spans = 0
    repeated_span_occurrences = 0
    overlapping_figure_passages = 0
    nested_figure_passages = 0
    fig_spans_total = 0
    role_spans_total = 0
    type_counts: Counter[str] = Counter()
    subtype_counts: Counter[str] = Counter()

    for rec in records:
        pid = rec.get("id", "<missing>")
        passage_ids.append(pid)
        errs = list(validator.iter_errors(rec))
        if errs:
            schema_errors.append({"passage_id": pid, "errors": [e.message for e in errs]})

        txt = rec.get("text", "")
        fig_ranges: List[Tuple[str, int, int]] = []
        for fig in rec.get("figures", []):
            fid = fig.get("id", "<missing>")
            figure_ids.append(fid)
            t = fig["type"]
            st = fig.get("subtype")
            key = f"{t}:{st}" if t == "مجاز" else t
            type_counts[key] += 1
            subtype_counts[f"{t}::{st}"] += 1

            f_spans = fig.get("spans", [])
            if len(f_spans) > 1:
                discontinuous_fig_spans += 1
            for sp in f_spans:
                fig_spans_total += 1
                s, e, stxt = sp["start"], sp["end"], sp["text"]
                if not (0 <= s < e <= len(txt)) or txt[s:e] != stxt:
                    invalid_spans.append({"kind": "figure", "passage_id": pid, "figure_id": fid, "span": sp})
                if txt.count(stxt) > 1:
                    repeated_span_occurrences += 1
                fig_ranges.append((fid, s, e))

            for rname, rval in fig.get("roles", {}).items():
                r_spans = rval.get("spans", [])
                if len(r_spans) > 1:
                    discontinuous_role_spans += 1
                for sp in r_spans:
                    role_spans_total += 1
                    s, e, stxt = sp["start"], sp["end"], sp["text"]
                    if not (0 <= s < e <= len(txt)) or txt[s:e] != stxt:
                        invalid_spans.append(
                            {"kind": "role", "passage_id": pid, "figure_id": fid, "role": rname, "span": sp}
                        )
                    if txt.count(stxt) > 1:
                        repeated_span_occurrences += 1

        has_overlap = False
        has_nested = False
        for i in range(len(fig_ranges)):
            fid1, s1, e1 = fig_ranges[i]
            for j in range(i + 1, len(fig_ranges)):
                fid2, s2, e2 = fig_ranges[j]
                if fid1 != fid2 and s1 < e2 and s2 < e1:
                    has_overlap = True
                    if (s1 <= s2 and e2 <= e1) or (s2 <= s1 and e1 <= e2):
                        has_nested = True
        if has_overlap:
            overlapping_figure_passages += 1
        if has_nested:
            nested_figure_passages += 1

    return {
        "passages_total": len(records),
        "unique_passage_ids": len(set(passage_ids)),
        "duplicate_passage_ids": len(passage_ids) - len(set(passage_ids)),
        "figures_total": len(figure_ids),
        "unique_figure_ids": len(set(figure_ids)),
        "duplicate_figure_ids": len(figure_ids) - len(set(figure_ids)),
        "csv_row_count": csv_row_count,
        "csv_matches_figure_count": (csv_row_count == len(figure_ids)) if csv_row_count is not None else None,
        "schema_validation_errors": len(schema_errors),
        "schema_error_details": schema_errors[:20],
        "figure_spans_total": fig_spans_total,
        "role_spans_total": role_spans_total,
        "total_spans": fig_spans_total + role_spans_total,
        "invalid_spans_count": len(invalid_spans),
        "invalid_span_details": invalid_spans[:20],
        "discontinuous_figure_spans": discontinuous_fig_spans,
        "discontinuous_role_spans": discontinuous_role_spans,
        "repeated_span_text_occurrences": repeated_span_occurrences,
        "passages_with_overlapping_figures": overlapping_figure_passages,
        "passages_with_nested_figures": nested_figure_passages,
        "figures_by_external_category": dict(type_counts),
        "figures_by_external_subtype": dict(subtype_counts),
    }


def classify_context_field(text: str, is_quran: bool) -> str:
    s = (text or "").strip()
    if not s:
        return "EMPTY"
    if re.fullmatch(r"[\(\)（）\u0660-\u0669\d\s]+", s):
        return "VERSE_NUMBER_ONLY"
    attribution_prefixes = (
        "قال ", "وقال ", "قالت ", "تقول ", "يقول ", "وصف ", "وصفَ ",
        "سئل ", "في الحديث", "وفي الحديث", "عن ", "روي ",
    )
    if any(s.startswith(p) for p in attribution_prefixes):
        return "ATTRIBUTION_PHRASE"
    if is_quran and len(s) >= 12:
        return "ORIGINAL_COTEXT"
    if len(s) < 60 and (s.endswith(":") or s.endswith("：") or "فقال" in s):
        return "ATTRIBUTION_PHRASE"
    return "EDITORIAL_OR_EXPLANATORY"


def infer_register_and_units(
    rec: Dict[str, Any],
    quran_identity_map: Dict[str, Any],
) -> Tuple[str, List[Dict[str, Any]], List[Tuple[str, int]]]:
    """Determine BAYAN TextRegister, PassageUnits, and char-by-char index map.

    Returns:
        (text_register, units_list, char_map)
        where char_map[orig_idx] = (unit_id, unit_disp_idx) or ("", -1) if stripped whitespace.
    """
    pid = rec["id"]
    orig_text = rec["text"]
    src_work = rec["source"].get("work") or ""
    ctx_before = (rec.get("context") or {}).get("before") or ""

    is_quran = pid in quran_identity_map or src_work.startswith("القرآن الكريم")
    # Note: darwish-ch008-b1533-u0 is Al-Buhturi poetry quoted in Darwish!
    if "قال البحتري" in ctx_before or "..." in orig_text:
        is_quran = False

    is_poetry = (
        pid in TWO_BAYT_MULTILINE_IDS
        or "\n" in orig_text
        or "..." in orig_text
        or any(k in ctx_before for k in ("الشاعر", "المتنبي", "البحتري", "المعري", "شوقي", "الفرزدق", "جرير"))
    )

    if is_quran:
        register = "QURAN_IMLAI_STANDARD"
        unit_kind = "QURANIC_AYA"
    elif is_poetry:
        register = "CLASSICAL_POETRY"
        unit_kind = "POETIC_BAYT"
    elif any(k in ctx_before for k in ("صلى الله عليه وسلم", "الحديث", "رسول الله")):
        register = "HADITH"
        unit_kind = "PROSE_SENTENCE"
    else:
        register = "CLASSICAL_PROSE"
        unit_kind = "PROSE_SENTENCE"

    char_map: List[Tuple[str, int]] = [("", -1)] * len(orig_text)
    units: List[Dict[str, Any]] = []

    if "\n" in orig_text and pid in TWO_BAYT_MULTILINE_IDS:
        # Split into 2 poetic bayts
        offset = 0
        lines = orig_text.split("\n")
        for u_idx, line in enumerate(lines):
            uid = f"u{u_idx}"
            raw_start = offset
            # Trim leading/trailing spaces if any, preserving exact char map
            l_strip = line.lstrip()
            lead_ws = len(line) - len(l_strip)
            clean_line = l_strip.rstrip()
            disp = sanitize_display_text(clean_line)
            # Map each char in clean_line
            disp_cursor = 0
            for j, ch in enumerate(clean_line):
                orig_i = raw_start + lead_ws + j
                if ch in ("\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u061c", "\ufeff"):
                    continue
                char_map[orig_i] = (uid, disp_cursor)
                disp_cursor += 1
            base, _ = project_to_base(disp)
            units.append(
                {
                    "unit_id": uid,
                    "unit_index": u_idx,
                    "unit_kind": "POETIC_BAYT",
                    "text_display": disp,
                    "text_base": base,
                }
            )
            offset += len(line) + 1  # +1 for '\n'
    elif "\n" in orig_text:
        # Single poetic bayt split across 2 hemistich lines: join cleanly into u0
        uid = "u0"
        disp_chars: List[str] = []
        i = 0
        n = len(orig_text)
        while i < n:
            ch = orig_text[i]
            if ch in ("\n", "\r") or (ch == " " and (not disp_chars or disp_chars[-1] == " ")):
                if disp_chars and disp_chars[-1] != " ":
                    char_map[i] = (uid, len(disp_chars))
                    disp_chars.append(" ")
                i += 1
                continue
            if ch in ("\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u061c", "\ufeff"):
                i += 1
                continue
            norm_ch = " " if ch in ("\u00a0", "\u202f", "\u2009") else ch
            char_map[i] = (uid, len(disp_chars))
            disp_chars.append(norm_ch)
            i += 1
        disp = unicodedata.normalize("NFC", "".join(disp_chars).rstrip())
        base, _ = project_to_base(disp)
        units.append(
            {
                "unit_id": uid,
                "unit_index": 0,
                "unit_kind": unit_kind,
                "text_display": disp,
                "text_base": base,
            }
        )
    else:
        uid = "u0"
        disp_chars = []
        for i, ch in enumerate(orig_text):
            if ch in ("\u200b", "\u200c", "\u200d", "\u200e", "\u200f", "\u061c", "\ufeff"):
                continue
            norm_ch = " " if ch in ("\u00a0", "\u202f", "\u2009") else ch
            char_map[i] = (uid, len(disp_chars))
            disp_chars.append(norm_ch)
        disp = unicodedata.normalize("NFC", "".join(disp_chars))
        base, _ = project_to_base(disp)
        units.append(
            {
                "unit_id": uid,
                "unit_index": 0,
                "unit_kind": unit_kind,
                "text_display": disp,
                "text_base": base,
            }
        )

    return register, units, char_map


def map_orig_span_to_unit_base(
    orig_start: int,
    orig_end: int,
    orig_text: str,
    units: List[Dict[str, Any]],
    char_map: List[Tuple[str, int]],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Map [orig_start, orig_end) on orig_text to unit base offsets & SurfaceSelector."""
    mapped_indices = [char_map[i] for i in range(orig_start, orig_end) if char_map[i][0]]
    if not mapped_indices:
        return None, "SPAN_MAPS_TO_EMPTY_AFTER_SANITIZATION"
    unit_ids = {uid for uid, _ in mapped_indices}
    if len(unit_ids) > 1:
        return None, "SPAN_CROSSES_UNIT_BOUNDARY"

    uid = mapped_indices[0][0]
    disp_start = mapped_indices[0][1]
    disp_end = mapped_indices[-1][1] + 1

    unit = next(u for u in units if u["unit_id"] == uid)
    disp = unit["text_display"]
    base, clusters = project_to_base(disp)

    # Find base indices whose cluster overlaps [disp_start, disp_end)
    base_indices = [
        b_idx for b_idx, (c_s, c_e) in enumerate(clusters) if c_s < disp_end and disp_start < c_e
    ]
    if not base_indices:
        return None, "SPAN_NO_BASE_GRAPHEMES"

    b_start = base_indices[0]
    b_end = base_indices[-1] + 1
    b_slice = base[b_start:b_end]
    if not b_slice:
        return None, "EMPTY_BASE_SLICE"

    # Compute 1-based occurrence in unit.text_base
    occ = 1
    pos = 0
    found_exact = False
    while True:
        idx = base.find(b_slice, pos)
        if idx == -1:
            break
        if idx == b_start:
            found_exact = True
            break
        occ += 1
        pos = idx + 1

    if not found_exact:
        return None, "SELECTOR_OCCURRENCE_MISMATCH"

    total_occ = base.count(b_slice)
    granularity = "PHRASE" if " " in b_slice.strip() else "WORD"
    selector: Dict[str, Any] = {
        "unit_id": uid,
        "text": b_slice,
        "granularity": granularity,
    }
    if total_occ > 1:
        selector["occurrence"] = occ

    return {
        "unit_id": uid,
        "display_start": disp_start,
        "display_end": disp_end,
        "display_text": disp[disp_start:disp_end],
        "base_start": b_start,
        "base_end": b_end,
        "base_text": b_slice,
        "selector": selector,
        "total_occurrences_in_unit": total_occ,
    }, None


def _match_alaqa(val: Optional[str], prefixes: List[Tuple[Tuple[str, ...], str]]) -> Optional[str]:
    if not val:
        return None
    v = val.strip()
    for keys, enum_val in prefixes:
        if any(v.startswith(k) for k in keys):
            return enum_val
    return None


def adapt_figure_to_bayan(
    fig: Dict[str, Any],
    orig_text: str,
    units: List[Dict[str, Any]],
    char_map: List[Tuple[str, int]],
    locus_idx: int,
) -> Dict[str, Any]:
    """Deterministically adapt one external figure into BAYAN frame + field statuses."""
    ext_type = fig["type"]
    ext_sub = fig.get("subtype")
    roles = fig["roles"]
    field_statuses: List[Dict[str, Any]] = []
    blockers: List[Dict[str, Any]] = []

    def map_spans(span_list: List[Dict[str, Any]], label: str) -> List[Dict[str, Any]]:
        out = []
        for sp in span_list:
            mapped, err = map_orig_span_to_unit_base(sp["start"], sp["end"], orig_text, units, char_map)
            if err:
                blockers.append({"field": label, "code": err, "orig_span": sp})
            else:
                out.append(mapped)
        return out

    fig_mapped_spans = map_spans(fig["spans"], f"figure[{fig['id']}].spans")
    locus_selectors = [m["selector"] for m in fig_mapped_spans]

    def map_role(role_key: str, target_path: str) -> Tuple[Optional[Dict[str, Any]], str]:
        r = roles[role_key]
        st = r["status"]
        if st == "explicit":
            ms = map_spans(r["spans"], target_path)
            if not ms:
                field_statuses.append({"field_path": target_path, "status": "MISSING_REQUIRED_COMPONENT", "external_role": role_key})
                return None, "MISSING_REQUIRED_COMPONENT"
            field_statuses.append({"field_path": target_path, "status": "LOSSLESS_DIRECT_MAPPING", "external_role": role_key})
            return {"realization": "SURFACE", "extent_selectors": [m["selector"] for m in ms]}, "LOSSLESS_DIRECT_MAPPING"
        if st == "inferred":
            if r.get("omitted") is True:
                field_statuses.append({"field_path": target_path, "status": "DETERMINISTIC_DERIVATION", "external_role": role_key, "note": "omitted=true -> ELIDED_CONCEPT"})
                return {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": r["value"]}, "DETERMINISTIC_DERIVATION"
            field_statuses.append({"field_path": target_path, "status": "REQUIRES_LINGUISTIC_REVIEW", "external_role": role_key, "note": "inferred with omitted=false"})
            return {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": r["value"]}, "REQUIRES_LINGUISTIC_REVIEW"
        if st == "not_applicable":
            field_statuses.append({"field_path": target_path, "status": "NOT_APPLICABLE", "external_role": role_key})
            return {"realization": "NOT_APPLICABLE"}, "NOT_APPLICABLE"
        # unresolved
        field_statuses.append({"field_path": target_path, "status": "REQUIRES_LINGUISTIC_REVIEW", "external_role": role_key, "note": "external status=unresolved"})
        blockers.append({"field": target_path, "code": "EXTERNAL_ROLE_UNRESOLVED", "external_role": role_key})
        return None, "REQUIRES_LINGUISTIC_REVIEW"

    bayan_family: str
    frame_draft: Dict[str, Any] = {}
    compilable = True

    if ext_type == "تشبيه":
        bayan_family = "TASHBIH"
        sub_info = TASHBIH_SUBTYPE_MAP.get(ext_sub, {"scope": None, "pairing_topology": None, "completeness": None, "status": "OUT_OF_SCHEMA"})
        field_statuses.append({"field_path": "frame.scope", "status": sub_info["status"], "external_subtype": ext_sub})
        if sub_info["scope"] is None:
            compilable = False
            blockers.append({"field": "frame.scope", "code": "UNMAPPED_TASHBIH_SUBTYPE", "external_subtype": ext_sub})

        tenor_arg, _ = map_role("tenor", "frame.pairings[0].mushabbah")
        veh_arg, _ = map_role("vehicle", "frame.pairings[0].mushabbah_bihi")
        adat_arg, _ = map_role("comparison_marker", "frame.pairings[0].pair_adat")
        wajh_arg, _ = map_role("ground", "frame.pairings[0].pair_wajh")

        if tenor_arg is None or veh_arg is None:
            compilable = False

        # adat_pos and baligh_syntax are not in external schema
        has_surface_adat = adat_arg is not None and adat_arg["realization"] == "SURFACE"
        if has_surface_adat:
            field_statuses.append({"field_path": "frame.adat_pos", "status": "MISSING_REQUIRED_COMPONENT", "note": "adat_pos (HARF/ISM/FIL) not in external schema"})
            compilable = False
            blockers.append({"field": "frame.adat_pos", "code": "MISSING_ADAT_POS"})
        else:
            field_statuses.append({"field_path": "frame.adat_pos", "status": "NOT_APPLICABLE"})

        if sub_info.get("completeness") == "BALIGH":
            field_statuses.append({"field_path": "frame.pairings[0].baligh_syntax", "status": "MISSING_REQUIRED_COMPONENT", "note": "baligh_syntax not in external schema"})
            compilable = False
            blockers.append({"field": "frame.pairings[0].baligh_syntax", "code": "MISSING_BALIGH_SYNTAX"})

        frame_draft = {
            "frame_type": "TASHBIH",
            "scope": sub_info["scope"],
            "pairing_topology": sub_info["pairing_topology"] or "SINGLE",
            "pairings": [
                {
                    "pair_id": "p1",
                    "mushabbah": tenor_arg,
                    "mushabbah_bihi": veh_arg,
                    "pair_adat": adat_arg,
                    "pair_wajh": wajh_arg,
                }
            ],
        }

    elif ext_type == "استعارة":
        bayan_family = "ISTIARA"
        if ext_sub == "مكنية":
            mention_mode = "MAKNIYYA"
        elif ext_sub == "تمثيلية":
            mention_mode = "TAMTHILIYYA"
        elif ext_sub in ("تصريحية", "تصريحية أصلية", "تصريحية تبعية"):
            mention_mode = "TASRIHIYYA"
        else:
            mention_mode = None

        field_statuses.append({"field_path": "frame.mention_mode", "status": "DETERMINISTIC_DERIVATION" if mention_mode else "MISSING_REQUIRED_COMPONENT", "external_subtype": ext_sub})
        if ext_sub == "تصريحية أصلية":
            morph = "ISM_JAMID_ASLIYYA"
            field_statuses.append({"field_path": "frame.locus_morphology", "status": "DETERMINISTIC_DERIVATION", "external_subtype": ext_sub})
        elif ext_sub == "تمثيلية":
            morph = "TARKIB_TAMTHILIYYA"
            field_statuses.append({"field_path": "frame.locus_morphology", "status": "DETERMINISTIC_DERIVATION", "external_subtype": ext_sub})
        else:
            morph = None
            field_statuses.append({"field_path": "frame.locus_morphology", "status": "MISSING_REQUIRED_COMPONENT", "external_subtype": ext_sub})
            compilable = False
            blockers.append({"field": "frame.locus_morphology", "code": "MISSING_ISTIARA_MORPHOLOGY"})

        src_arg, _ = map_role("source_concept", "frame.mustaar_minhu")
        tgt_arg, _ = map_role("target_concept", "frame.mustaar_lahu")
        qarina_arg, _ = map_role("contextual_clue", "frame.qarina")
        if mention_mode in ("TASRIHIYYA", "TAMTHILIYYA"):
            lafz_arg, _ = map_role("figurative_expression", "frame.lafz_mustaar")
            lazima_arg = {"realization": "NOT_APPLICABLE"}
            field_statuses.append({"field_path": "frame.lazima_takhyiliyya", "status": "NOT_APPLICABLE"})
        else:
            # MAKNIYYA: do not blindly copy figurative_expression as lafz_mustaar or lazima_takhyiliyya without review
            lafz_arg = {"realization": "NOT_APPLICABLE"}
            lazima_arg = None
            field_statuses.append({"field_path": "frame.lafz_mustaar", "status": "NOT_APPLICABLE"})
            field_statuses.append({"field_path": "frame.lazima_takhyiliyya", "status": "REQUIRES_LINGUISTIC_REVIEW", "note": "MAKNIYYA figurative_expression requires review to separate lazima_takhyiliyya"})
            compilable = False
            blockers.append({"field": "frame.lazima_takhyiliyya", "code": "MAKNIYYA_LAZIMA_REQUIRES_REVIEW"})

        field_statuses.append({"field_path": "frame.jami", "status": "MISSING_REQUIRED_COMPONENT", "note": "jami not separated in external Istiara schema"})
        compilable = False
        blockers.append({"field": "frame.jami", "code": "MISSING_ISTIARA_JAMI"})

        frame_draft = {
            "frame_type": "ISTIARA",
            "mention_mode": mention_mode,
            "locus_morphology": morph,
            "lafz_mustaar": lafz_arg,
            "mustaar_lahu": tgt_arg,
            "mustaar_minhu": src_arg,
            "lazima_takhyiliyya": lazima_arg,
            "qarina_source": qarina_arg,
        }

    elif ext_type == "مجاز" and ext_sub == "مرسل":
        bayan_family = "MAJAZ_MURSAL"
        rel_val = roles["relation"]["value"]
        alaqa = _match_alaqa(rel_val, MAJAZ_MURSAL_ALAQA_PREFIXES)
        if alaqa:
            field_statuses.append({"field_path": "frame.alaqa", "status": "DETERMINISTIC_DERIVATION", "external_value": rel_val, "mapped": alaqa})
        else:
            field_statuses.append({"field_path": "frame.alaqa", "status": "OUT_OF_SCHEMA", "external_value": rel_val})
            compilable = False
            blockers.append({"field": "frame.alaqa", "code": "UNSUPPORTED_MAJAZ_MURSAL_ALAQA", "external_value": rel_val})

        expr_arg, _ = map_role("expression", "frame.lafz_majazi")
        int_arg, _ = map_role("intended_meaning", "frame.mana_haqiqi_murad")
        q_arg, _ = map_role("contextual_clue", "frame.qarina")
        field_statuses.append({"field_path": "provenance.literal_meaning", "status": "LOSSLESS_DIRECT_MAPPING", "external_value": roles["literal_meaning"]["value"]})

        if expr_arg is None or expr_arg["realization"] != "SURFACE" or int_arg is None or int_arg["realization"] != "ELIDED_CONCEPT":
            compilable = False
        if q_arg is None or q_arg["realization"] != "SURFACE":
            compilable = False
            blockers.append({"field": "frame.qarina", "code": "NON_SURFACE_QARINA_NEEDS_REVIEW"})

        qarina_obj = None
        if q_arg is not None and q_arg["realization"] == "SURFACE":
            qarina_obj = {
                "clue_nature": "LAFZIYYA",
                "blocks_literal_meaning": True,
                "anchor_selectors": q_arg["extent_selectors"],
                "explanation_ar": fig["justification"],
            }

        frame_draft = {
            "frame_type": "MAJAZ_MURSAL",
            "alaqa": alaqa,
            "lafz_majazi": expr_arg,
            "mana_haqiqi_murad": int_arg,
            "qarina": qarina_obj,
        }

    elif ext_type == "مجاز" and ext_sub == "عقلي":
        bayan_family = "MAJAZ_AQLI"
        rel_val = roles["relation"]["value"]
        isnad_alaqa = _match_alaqa(rel_val, MAJAZ_AQLI_ALAQA_PREFIXES)
        if isnad_alaqa:
            field_statuses.append({"field_path": "frame.isnad_alaqa", "status": "DETERMINISTIC_DERIVATION", "external_value": rel_val, "mapped": isnad_alaqa})
        else:
            field_statuses.append({"field_path": "frame.isnad_alaqa", "status": "OUT_OF_SCHEMA", "external_value": rel_val})
            compilable = False
            blockers.append({"field": "frame.isnad_alaqa", "code": "UNSUPPORTED_MAJAZ_AQLI_ALAQA", "external_value": rel_val})

        pred_arg, _ = map_role("predicate", "frame.musnad")
        zahir_arg, _ = map_role("stated_participant", "frame.musnad_ilayhi_zahir")
        haqiqi_arg, _ = map_role("intended_participant", "frame.musnad_ilayhi_haqiqi")
        q_arg, _ = map_role("contextual_clue", "frame.qarina")
        field_statuses.append({"field_path": "provenance.attribution", "status": "LOSSLESS_DIRECT_MAPPING", "external_value": roles["attribution"]["value"]})

        if pred_arg is None or pred_arg["realization"] != "SURFACE" or zahir_arg is None or haqiqi_arg is None:
            compilable = False
        if q_arg is None or q_arg["realization"] != "SURFACE":
            compilable = False
            blockers.append({"field": "frame.qarina", "code": "NON_SURFACE_QARINA_NEEDS_REVIEW"})

        qarina_obj = None
        if q_arg is not None and q_arg["realization"] == "SURFACE":
            qarina_obj = {
                "clue_nature": "LAFZIYYA",
                "blocks_literal_meaning": True,
                "anchor_selectors": q_arg["extent_selectors"],
                "explanation_ar": fig["justification"],
            }

        frame_draft = {
            "frame_type": "MAJAZ_AQLI",
            "isnad_alaqa": isnad_alaqa,
            "musnad": pred_arg,
            "musnad_ilayhi_zahir": zahir_arg,
            "musnad_ilayhi_haqiqi": haqiqi_arg,
            "qarina": qarina_obj,
        }

    else:  # كناية
        bayan_family = "KINAYA"
        expr_arg, _ = map_role("expression", "frame.makni_bihi_surface")
        int_val = roles["intended_meaning"]["value"]
        q_arg, _ = map_role("contextual_clue", "frame.qarina")

        if ext_sub == "عن موصوف":
            target_obj = {"target_kind": "MAWSUF", "implied_mawsuf_gloss_ar": int_val}
            field_statuses.append({"field_path": "frame.target", "status": "DETERMINISTIC_DERIVATION", "external_subtype": ext_sub})
        elif ext_sub == "عن صفة":
            target_obj = {"target_kind": "SIFA", "implied_sifa_gloss_ar": int_val, "mawsuf_bearer": None}
            field_statuses.append({"field_path": "frame.target.mawsuf_bearer", "status": "MISSING_REQUIRED_COMPONENT", "note": "Kinaya عن صفة external schema lacks mawsuf_bearer"})
            compilable = False
            blockers.append({"field": "frame.target.mawsuf_bearer", "code": "MISSING_KINAYA_MAWSUF_BEARER"})
        elif ext_sub == "عن نسبة":
            target_obj = {"target_kind": "NISBA", "proposition_gloss_ar": int_val}
            field_statuses.append({"field_path": "frame.target", "status": "MISSING_REQUIRED_COMPONENT", "note": "Kinaya عن نسبة external schema lacks explicit_sifa, explicit_locus_container, mawsuf_anchor, polarity"})
            compilable = False
            blockers.append({"field": "frame.target", "code": "MISSING_KINAYA_NISBA_COMPONENTS"})
        else:
            target_obj = None
            field_statuses.append({"field_path": "frame.target", "status": "MISSING_REQUIRED_COMPONENT", "note": "Kinaya subtype is null"})
            compilable = False
            blockers.append({"field": "frame.target", "code": "MISSING_KINAYA_SUBTYPE"})

        if expr_arg is None or expr_arg["realization"] != "SURFACE":
            compilable = False

        qarina_obj = None
        if q_arg is not None and q_arg["realization"] == "SURFACE":
            qarina_obj = {
                "clue_nature": "LAFZIYYA",
                "blocks_literal_meaning": False,
                "anchor_selectors": q_arg["extent_selectors"],
                "explanation_ar": fig["justification"],
            }

        frame_draft = {
            "frame_type": "KINAYA",
            "makni_bihi_surface": expr_arg,
            "target": target_obj,
            "qarina": qarina_obj,
        }

    return {
        "external_figure_id": fig["id"],
        "external_type": ext_type,
        "external_subtype": ext_sub,
        "bayan_family": bayan_family,
        "locus_id": f"loc_{locus_idx}",
        "locus_selectors": locus_selectors,
        "frame_draft": frame_draft,
        "field_statuses": field_statuses,
        "blockers": blockers,
        "mechanically_compilable": compilable and len(blockers) == 0 and len(locus_selectors) > 0,
    }
