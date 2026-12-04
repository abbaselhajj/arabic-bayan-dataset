"""BAYAN-016B-R1 bounded external pilot integrity correction helpers."""

from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
from pathlib import Path
import random
import re
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

from bayan_dataset.compiler import SourceMetadataInput
from bayan_dataset.external_adapter import (
    CANONICAL_SOURCE_MAP,
    TWO_BAYT_MULTILINE_IDS,
    normalize_arabic_for_dedup,
    sha256_file,
)
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base, sanitize_display_text

R1_VERSION = "bayan-016b-r1/1.0.0"

# Verified poetic single-bayt passages that appeared without newline in external prose fields
KNOWN_SINGLE_BAYT_POETRY_IDS: Set[str] = {
    "run009-archive-reserve-001",
    "run009-archive-reserve-002",
    "run022-umda-009",
    "run019-source-reserve-001",
    "run017-recent-006",
    "run023-poetics-003",
    "run023-poetics-011",
    "run005-simile-013",
    "run005-simile-014",
    "run003-metaphor-extra-016",
    "run006-wadiha-001",
    "run022-umda-011",
    "run014-jurjani-aqli-02",
}


def normalize_uthmani_for_comparison(text: str) -> str:
    """Normalize Uthmani/Imlai orthographic differences solely for verse-boundary verification."""
    s = text.replace("\u0670", "ا").replace("ءا", "ا").replace("ـ", "")
    for ch in ("\u06e1", "\u06df", "\u06e2", "\u06e5", "\u06e6", "\u06d6", "\u06d7", "\u06d8", "\u06d9", "\u06da", "\u06db", "\u06dc"):
        s = s.replace(ch, "")
    return normalize_arabic_for_dedup(s)


def detect_poetic_register(
    ext_id: str,
    text: str,
    scholarly_source: str,
    current_register: str,
) -> Tuple[str, str]:
    """Verify whether a passage is CLASSICAL_POETRY (POETIC_BAYT) without manufacturing hemistichs."""
    if current_register == "QURAN_IMLAI_STANDARD":
        return "QURAN_IMLAI_STANDARD", "QURANIC_AYA"
    if current_register == "CLASSICAL_POETRY" or ext_id in KNOWN_SINGLE_BAYT_POETRY_IDS:
        return "CLASSICAL_POETRY", "POETIC_BAYT"
    if any(k in scholarly_source for k in ("العمدة", "ديوان", "شعر")):
        return "CLASSICAL_POETRY", "POETIC_BAYT"
    # Multi-space hemistich separator (e.g. 3+ spaces inside a single line)
    if re.search(r"\S\s{3,}\S", text.strip()):
        return "CLASSICAL_POETRY", "POETIC_BAYT"
    if current_register == "HADITH":
        return "HADITH", "PROSE_SENTENCE"
    return "CLASSICAL_PROSE", "PROSE_SENTENCE"


def compute_conservative_split_cluster(
    ext_id: str,
    doc_work_id: str,
    register: str,
    original_author: Optional[str],
    original_work: Optional[str],
    quran_refs: List[str],
) -> Dict[str, Any]:
    """Assign conservative split_cluster_id without using individual quotation hashes."""
    if register == "QURAN_IMLAI_STANDARD" and quran_refs:
        surah = quran_refs[0].split(":")[1]
        return {
            "split_cluster_id": f"quran_surah_{surah}",
            "grouping_basis": "QURAN_SURAH",
            "independent_split_eligible": True,
            "prohibit_eval_or_indep_dev_claims": False,
        }
    if original_work and original_author:
        slug = hashlib.sha1(f"{original_work}::{original_author}".encode("utf-8")).hexdigest()[:10]
        return {
            "split_cluster_id": f"work_{slug}",
            "grouping_basis": "VERIFIED_ORIGINAL_WORK_AUTHOR",
            "independent_split_eligible": True,
            "prohibit_eval_or_indep_dev_claims": False,
        }
    return {
        "split_cluster_id": f"unresolved_witness_{doc_work_id}",
        "grouping_basis": "CONSERVATIVE_SCHOLARLY_WITNESS",
        "independent_split_eligible": False,
        "prohibit_eval_or_indep_dev_claims": True,
    }


def verify_and_expand_quran_verse(
    ext_id: str,
    orig_text: str,
    quran_ids: Dict[str, Any],
    ayah_map: Dict[str, str],
) -> Dict[str, Any]:
    """Verify Qur'anic passage completeness against verified quran-simple text.

    Returns dict with status:
    - COMPLETE_AYA
    - PARTIAL_AYA_EXPANDED (with verified_full_text and old_to_new_offset_shift)
    - HELD_UNVERIFIED_QURAN (if missing identity or cannot match cleanly)
    """
    entry = quran_ids.get(ext_id)
    if not entry:
        return {"status": "HELD_UNVERIFIED_QURAN", "reason": "Missing entry in quran-passage-identities.json"}
    targets = entry.get("targets", [])
    if len(targets) != 1:
        return {"status": "HELD_UNVERIFIED_QURAN", "reason": f"Multi-aya or empty targets ({len(targets)})"}
    ref = targets[0]
    full_aya = ayah_map.get(ref)
    if not full_aya:
        return {"status": "HELD_UNVERIFIED_QURAN", "reason": f"Missing {ref} in verified Quran cache"}

    n_ext = normalize_uthmani_for_comparison(orig_text)
    n_full = normalize_uthmani_for_comparison(full_aya)
    if n_ext == n_full:
        return {
            "status": "COMPLETE_AYA",
            "quran_ref": ref,
            "verified_full_text": full_aya,
        }

    # Check if partial excerpt matches inside the verified full aya (base-projected)
    ext_base, _ = project_to_base(sanitize_display_text(orig_text))
    full_disp = sanitize_display_text(full_aya)
    full_base, _ = project_to_base(full_disp)

    # Try exact base substring first, then normalized token-span alignment
    idx = full_base.find(ext_base.strip())
    if idx != -1:
        return {
            "status": "PARTIAL_AYA_EXPANDED",
            "quran_ref": ref,
            "verified_full_text": full_disp,
            "verified_full_base": full_base,
            "matched_base_start": idx,
            "matched_base_end": idx + len(ext_base.strip()),
            "match_method": "EXACT_BASE_SUBSTRING",
        }

    if n_ext in n_full:
        return {
            "status": "PARTIAL_AYA_EXPANDED",
            "quran_ref": ref,
            "verified_full_text": full_disp,
            "verified_full_base": full_base,
            "matched_base_start": None,
            "matched_base_end": None,
            "match_method": "NORMALIZED_CONTAINMENT",
        }

    return {"status": "HELD_UNVERIFIED_QURAN", "quran_ref": ref, "reason": "Excerpt does not align cleanly inside verified aya"}
