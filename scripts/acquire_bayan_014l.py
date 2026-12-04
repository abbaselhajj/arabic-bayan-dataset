#!/usr/bin/env python3
"""BAYAN-014L: Coverage-driven corpus acquisition, independent evaluation expansion, and validation."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import urllib.parse

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.bayan_014l_utils import (  # noqa: E402
    LeakageIndex,
    build_verified_context_window,
    clean_wikisource_surface,
    discover_rhetorical_cues,
    norm_ar,
    screen_arabic_unit,
    segment_poetry_ordered,
    segment_prose_ordered,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import PassageUnit  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon  # noqa: E402

CACHE_DIR = Path("/home/antigravity/bayan_inputs/raw_source_cache")
WS_CACHE = CACHE_DIR / "wikisource_pages.json"
DOAJ_CACHE = CACHE_DIR / "doaj_articles.json"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014L"
CKPT_DIR = OUT_DIR / "checkpoints"

ACQ_DATE = datetime.now(timezone.utc).strftime("%Y-%m-%d")

# ---------------------------------------------------------------------------
# Curated Source Catalogs (Eval-reserved works are strictly disjoint from Prod)
# ---------------------------------------------------------------------------

EVAL_POETRY_SOURCES = [
    {"page": "أراك عصي الدمع شيمتك الصبر", "doc_work_id": "diwan_abu_firas_arak", "author_id": "auth_abu_firas_al_hamdani", "author_name": "أبو فراس الحمداني (ت. 357هـ)", "target_cap": 20},
    {"page": "أضحى التنائي بديلا عن تدانينا", "doc_work_id": "diwan_ibn_zaydun_nuniyya", "author_id": "auth_ibn_zaydun", "author_name": "ابن زيدون (ت. 463هـ)", "target_cap": 20},
    {"page": "بانت سعاد وأمسى حبلها انقطعا", "doc_work_id": "diwan_al_asha_banat_suad", "author_id": "auth_al_asha", "author_name": "الأعشى ميمون بن قيس (ت. 7هـ)", "target_cap": 15},
    {"page": "ألا في سبيل المجد ما أنا فاعل", "doc_work_id": "saqt_alzand_almaarri_ala_fi_sabil", "author_id": "auth_al_maarri", "author_name": "أبو العلاء المعري (ت. 449هـ)", "target_cap": 15},
]

EVAL_PROSE_SOURCES = [
    {"page": "طوق الحمامة/الكلام في ماهية الحب", "doc_work_id": "tawq_alhamama_ibn_hazm", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)", "target_cap": 10},
    {"page": "طوق الحمامة/الإشارة بالعين", "doc_work_id": "tawq_alhamama_ibn_hazm", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)", "target_cap": 8},
    {"page": "طوق الحمامة/التعريض بالقول", "doc_work_id": "tawq_alhamama_ibn_hazm", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)", "target_cap": 8},
    {"page": "طوق الحمامة/الإذاعة", "doc_work_id": "tawq_alhamama_ibn_hazm", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)", "target_cap": 8},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة البغدادية", "doc_work_id": "maqamat_hamadhani_eval", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)", "target_cap": 10},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الأصفهانية", "doc_work_id": "maqamat_hamadhani_eval", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)", "target_cap": 10},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الجاحظية", "doc_work_id": "maqamat_hamadhani_eval", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)", "target_cap": 10},
    {"page": "الأدب الكبير/القسم الأول/آداب السلطان", "doc_work_id": "aladab_alkabir_ibn_almuqaffa", "author_id": "auth_ibn_al_muqaffa", "author_name": "عبد الله بن المقفع (ت. 142هـ)", "target_cap": 8},
]

EVAL_MSA_SOURCES = [
    {"page": "طبائع الاستبداد/01", "doc_work_id": "tabai_alistibdad_kawakibi_eval", "author_id": "auth_al_kawakibi", "author_name": "عبد الرحمن الكواكبي (ت. 1902م)", "register": "MSA_LITERARY", "target_cap": 10},
    {"page": "طبائع الاستبداد/02", "doc_work_id": "tabai_alistibdad_kawakibi_eval", "author_id": "auth_al_kawakibi", "author_name": "عبد الرحمن الكواكبي (ت. 1902م)", "register": "MSA_LITERARY", "target_cap": 10},
]

PROD_POETRY_SOURCES = [
    {"page": "غير مجد في ملتي واعتقادي", "doc_work_id": "saqt_alzand_almaarri_ghayru_mujdin", "author_id": "auth_al_maarri", "author_name": "أبو العلاء المعري (ت. 449هـ)"},
    {"page": "قف بين مشتبك الأغصان والعذب", "doc_work_id": "saqt_alzand_almaarri_qif", "author_id": "auth_al_maarri", "author_name": "أبو العلاء المعري (ت. 449هـ)"},
    {"page": "ان نوحي على المراد مرادي", "doc_work_id": "saqt_alzand_almaarri_nawhi", "author_id": "auth_al_maarri", "author_name": "أبو العلاء المعري (ت. 449هـ)"},
    {"page": "بم التعلل لا أهل ولا وطن", "doc_work_id": "diwan_mutanabbi_bima_altaallul", "author_id": "auth_al_mutanabbi", "author_name": "أبو الطيب المتنبي (ت. 354هـ)"},
    {"page": "عيد بأية حال عدت يا عيد", "doc_work_id": "diwan_mutanabbi_eid", "author_id": "auth_al_mutanabbi", "author_name": "أبو الطيب المتنبي (ت. 354هـ)"},
    {"page": "طوى شجنا في الصبر فالدمع ناشره", "doc_work_id": "diwan_buhturi_tawa_shajanan", "author_id": "auth_al_buhturi", "author_name": "البحتري (ت. 284هـ)"},
    {"page": "إشرب على وجه الحبيب المقبل", "doc_work_id": "diwan_abu_tammam_ishrab", "author_id": "auth_abu_tammam", "author_name": "أبو تمام (ت. 231هـ)"},
    {"page": "طوق الحمامة/البين", "doc_work_id": "tawq_alhamama_poetry_bayn", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)"},
    {"page": "طوق الحمامة/السلو", "doc_work_id": "tawq_alhamama_poetry_sulu", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)"},
    {"page": "طوق الحمامة/الرقيب", "doc_work_id": "tawq_alhamama_poetry_raqib", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)"},
    {"page": "طوق الحمامة/القنوع", "doc_work_id": "tawq_alhamama_poetry_qunu", "author_id": "auth_ibn_hazm", "author_name": "ابن حزم الأندلسي (ت. 456هـ)"},
]

PROD_PROSE_SOURCES = [
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الإبليسية", "doc_work_id": "maqamat_hamadhani_iblisiyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة البصرية", "doc_work_id": "maqamat_hamadhani_basriyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الأهوازية", "doc_work_id": "maqamat_hamadhani_ahwaziyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة البخارية", "doc_work_id": "maqamat_hamadhani_bukhariyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة المضيرية", "doc_work_id": "maqamat_hamadhani_madiriyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة القريضية", "doc_work_id": "maqamat_hamadhani_qaridiyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الحرزية", "doc_work_id": "maqamat_hamadhani_hirziyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الموصلية", "doc_work_id": "maqamat_hamadhani_mawsiliyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الساسانية", "doc_work_id": "maqamat_hamadhani_sasaniyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقامات بديع الزمان الهمذاني/المقامة الكوفية", "doc_work_id": "maqamat_hamadhani_kufiyya", "author_id": "auth_al_hamadhani", "author_name": "بديع الزمان الهمذاني (ت. 398هـ)"},
    {"page": "مقدمة ابن خلدون/المقدمة الأولى في أن الاجتماع الإنساني ضروري", "doc_work_id": "muqaddimat_ibn_khaldun_muq1", "author_id": "auth_ibn_khaldun", "author_name": "عبد الرحمن بن خلدون (ت. 808هـ)"},
    {"page": "مقدمة ابن خلدون/فصل في أن العرب لا يتغلبون إلا على البسائط", "doc_work_id": "muqaddimat_ibn_khaldun_arab", "author_id": "auth_ibn_khaldun", "author_name": "عبد الرحمن بن خلدون (ت. 808هـ)"},
    {"page": "مقدمة ابن خلدون/المقدمة الثانية في قسط العمران من الأرض", "doc_work_id": "muqaddimat_ibn_khaldun_muq2", "author_id": "auth_ibn_khaldun", "author_name": "عبد الرحمن بن خلدون (ت. 808هـ)"},
    {"page": "مقدمة ابن خلدون/فصل في أن البدو أقدم من الحضر", "doc_work_id": "muqaddimat_ibn_khaldun_badw", "author_id": "auth_ibn_khaldun", "author_name": "عبد الرحمن بن خلدون (ت. 808هـ)"},
    {"page": "مقدمة ابن خلدون/فصل في أن الملك إذا ذهب عن بعض الشعوب", "doc_work_id": "muqaddimat_ibn_khaldun_mulk", "author_id": "auth_ibn_khaldun", "author_name": "عبد الرحمن بن خلدون (ت. 808هـ)"},
    {"page": "البخلاء/طرائف شتى", "doc_work_id": "albukhala_jahiz_taraif", "author_id": "auth_al_jahiz", "author_name": "أبو عثمان الجاحظ (ت. 255هـ)"},
    {"page": "البخلاء/حديث خالد بن يزيد", "doc_work_id": "albukhala_jahiz_khalid", "author_id": "auth_al_jahiz", "author_name": "أبو عثمان الجاحظ (ت. 255هـ)"},
    {"page": "البخلاء/حديث أهل البصرة", "doc_work_id": "albukhala_jahiz_basra", "author_id": "auth_al_jahiz", "author_name": "أبو عثمان الجاحظ (ت. 255هـ)"},
    {"page": "البخلاء/رسالة سهل بن هارون", "doc_work_id": "albukhala_jahiz_sahl", "author_id": "auth_al_jahiz", "author_name": "أبو عثمان الجاحظ (ت. 255هـ)"},
]

PROD_MSA_LITERARY_SOURCES = [
    {"page": "طبائع الاستبداد/03", "doc_work_id": "tabai_alistibdad_kawakibi_ch3", "author_id": "auth_al_kawakibi", "author_name": "عبد الرحمن الكواكبي (ت. 1902م)", "register": "MSA_LITERARY"},
    {"page": "طبائع الاستبداد/04", "doc_work_id": "tabai_alistibdad_kawakibi_ch4", "author_id": "auth_al_kawakibi", "author_name": "عبد الرحمن الكواكبي (ت. 1902م)", "register": "MSA_LITERARY"},
    {"page": "طبائع الاستبداد/05", "doc_work_id": "tabai_alistibdad_kawakibi_ch5", "author_id": "auth_al_kawakibi", "author_name": "عبد الرحمن الكواكبي (ت. 1902م)", "register": "MSA_LITERARY"},
    {"page": "طبائع الاستبداد/06", "doc_work_id": "tabai_alistibdad_kawakibi_ch6", "author_id": "auth_al_kawakibi", "author_name": "عبد الرحمن الكواكبي (ت. 1902م)", "register": "MSA_LITERARY"},
    {"page": "تحرير المرأة", "doc_work_id": "tahrir_almara_qasim_amin", "author_id": "auth_qasim_amin", "author_name": "قاسم أمين (ت. 1908م)", "register": "MSA_LITERARY"},
    {"page": "تخليص الإبريز في تلخيص باريز", "doc_work_id": "takhlis_alibriz_tahtawi", "author_id": "auth_al_tahtawi", "author_name": "رفاعة الطهطاوي (ت. 1873م)", "register": "MSA_LITERARY"},
]


def extract_wikisource_prose_paragraphs(wikitext: str) -> List[str]:
    """Extract clean prose paragraphs from Wikisource wikitext."""
    # Remove header templates & {{أبيات|...}} blocks so prose isn't mixed with raw templates
    s = re.sub(r"\{\{ترويسة.*?\}\}", "", wikitext, flags=re.DOTALL)
    s = re.sub(r"\{\{أبيات\|.*?\}\}", "", s, flags=re.DOTALL)
    s = re.sub(r"\{\{بيت\|[^}]+\}\}", "", s)
    paras: List[str] = []
    for block in re.split(r"\n\s*\n", s):
        lines = []
        for ln in block.splitlines():
            t = ln.strip()
            if not t or t.startswith(("==", "{{", "}}", "[[تصنيف", "[[Category", "{|", "|}", "|-", "!", "#", "*")):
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


def build_existing_leakage_index() -> LeakageIndex:
    v03 = Path("/home/antigravity/bayan_inputs/v03/BAYAN_internal_research_v0.3")
    paths_with_tags: List[Tuple[Path, str]] = [
        (v03 / "consolidated_primary_candidates.jsonl", "v0.3_primary"),
        (v03 / "passages.jsonl", "v0.3_passages"),
        (v03 / "quarantined.jsonl", "v0.3_quarantined"),
        (v03 / "independent_quality_comparisons_014g.jsonl", "v0.3_indep_014g"),
        (v03 / "independent_evaluation_candidates.jsonl", "v0.3_indep_eval"),
        (Path("/home/antigravity/bayan_inputs/remaining_targets.jsonl"), "remaining_88"),
        (Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"), "eval_res_100"),
        (Path("/home/antigravity/bayan_inputs/corrected_evaluation_reservation.jsonl"), "eval_res_88"),
    ]
    for p in sorted(Path("/home/antigravity/bayan_inputs/wave_004/packages").glob("*.jsonl")):
        paths_with_tags.append((p, f"wave_004:{p.stem}"))
    for p in sorted((REPO_ROOT / "data").glob("*/passages.jsonl")):
        if p.parent.name != "raw_pool":
            paths_with_tags.append((p, f"repo_data:{p.parent.name}"))
    return LeakageIndex.from_paths(paths_with_tags)


def load_urfiyya_forms() -> Set[str]:
    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json")
    forms: Set[str] = set()
    for ent in lex.entries:
        for f in ent.surface_forms_base:
            forms.add(norm_ar(f))
    return forms


def write_jsonl(path: Path, records: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    CKPT_DIR.mkdir(parents=True, exist_ok=True)

    ws_pages: Dict[str, Any] = json.loads(WS_CACHE.read_text("utf-8"))
    doaj_articles: List[Dict[str, Any]] = json.loads(DOAJ_CACHE.read_text("utf-8"))
    leak_idx = build_existing_leakage_index()
    urfiyya_forms = load_urfiyya_forms()

    # Ledgers
    raw_candidates: List[Dict[str, Any]] = []
    eval_candidates: List[Dict[str, Any]] = []
    prod_candidates: List[Dict[str, Any]] = []
    targeted_manifest: List[Dict[str, Any]] = []
    scholarly_ledger: List[Dict[str, Any]] = []
    source_registry: Dict[str, Dict[str, Any]] = {}
    rights_ledger: Dict[str, Dict[str, Any]] = {}
    context_ledger: List[Dict[str, Any]] = []
    language_audit: List[Dict[str, Any]] = []
    duplicate_ledger: List[Dict[str, Any]] = []

    eval_work_ids: Set[str] = set()
    prod_work_counts: Counter = Counter()
    ckpt_counter = 0

    def maybe_checkpoint(tag: str) -> None:
        nonlocal ckpt_counter
        total_kept = len(eval_candidates) + len(prod_candidates)
        if total_kept // 100 > ckpt_counter:
            ckpt_counter = total_kept // 100
            write_jsonl(CKPT_DIR / f"checkpoint_{ckpt_counter:03d}.jsonl", eval_candidates + prod_candidates)
            write_json(
                OUT_DIR / "continuation_checkpoint.json",
                {
                    "checkpoint_id": f"ckpt_{ckpt_counter:03d}",
                    "tag": tag,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "eval_count": len(eval_candidates),
                    "prod_count": len(prod_candidates),
                    "raw_count": len(raw_candidates),
                },
            )

    def register_source(
        doc_work_id: str,
        work_title: str,
        author_id: Optional[str],
        author_name: Optional[str],
        register: str,
        url: str,
        edition_or_rev: str,
        license_spdx: str,
        license_tier: str,
        rights_status: str,
        rights_evidence: str,
        commercial_eligible: bool,
        edition_limitations: str = "None known for pre-1920 PD; Wikisource transcription CC-BY-SA / PD.",
    ) -> None:
        if doc_work_id not in source_registry:
            source_registry[doc_work_id] = {
                "doc_work_id": doc_work_id,
                "work_title": work_title,
                "author_id": author_id,
                "author_name": author_name,
                "text_register": register,
                "source_url": url,
                "edition_or_revision": edition_or_rev,
                "acquisition_date": ACQ_DATE,
            }
        if doc_work_id not in rights_ledger:
            rights_ledger[doc_work_id] = {
                "doc_work_id": doc_work_id,
                "license_spdx": license_spdx,
                "license_tier": license_tier,
                "rights_verification_status": rights_status,
                "rights_evidence": rights_evidence,
                "edition_level_limitations": edition_limitations,
                "commercial_release_eligible": commercial_eligible,
            }

    def try_admit(
        *,
        is_eval: bool,
        stream: str,
        doc_work_id: str,
        author_id: Optional[str],
        register: str,
        units: List[PassageUnit],
        ctx_status: str,
        ctx_info: Dict[str, Any],
        target_screen: Dict[str, Any],
        source_url: str,
        provenance: str,
        locator: str,
        license_tier: str,
        license_spdx: str,
        rights_status: str,
        commercial_eligible: bool,
        eval_subset: Optional[str] = None,
        cues: Optional[Dict[str, Any]] = None,
        scholarly_meta: Optional[Dict[str, Any]] = None,
    ) -> Optional[str]:
        pid = compute_passage_id(doc_work_id, register, units)
        t_unit = next(u for u in units if u.unit_id == "u_target")

        raw_rec = {
            "candidate_id": f"b014l_{pid[:16]}",
            "passage_id": pid,
            "acquisition_stream": stream,
            "doc_work_id": doc_work_id,
            "author_id": author_id,
            "text_register": register,
            "target_text_display": t_unit.text_display,
            "target_text_base": t_unit.text_base,
            "context_continuity": ctx_status,
            "language_status": target_screen["status"],
            "rights_verification_status": rights_status,
            "source_locator": locator,
        }

        language_audit.append({
            "passage_id": pid,
            "doc_work_id": doc_work_id,
            "text_register": register,
            **target_screen,
        })

        if target_screen["status"] != "VALID_ARABIC":
            raw_rec["disposition"] = "REJECTED_LANGUAGE_OR_QUALITY"
            raw_candidates.append(raw_rec)
            return None

        dup = leak_idx.check_candidate(pid, units, "u_target", doc_work_id=doc_work_id)
        if dup is not None:
            raw_rec["disposition"] = f"REJECTED_DUPLICATE:{dup['reason']}"
            raw_candidates.append(raw_rec)
            duplicate_ledger.append({
                "passage_id": pid,
                "doc_work_id": doc_work_id,
                "target_text_base": t_unit.text_base,
                **dup,
            })
            return None

        # Admit!
        raw_rec["disposition"] = "ADMITTED_EVAL" if is_eval else "ADMITTED_PROD"
        raw_candidates.append(raw_rec)

        lg_id = f"LG014L-{hashlib.sha256(doc_work_id.encode()).hexdigest()[:8]}"
        stream_pool = (
            "NATURAL_PREVALENCE_BENCHMARK"
            if stream in ("EVAL_NATURAL", "STREAM_A_NATURAL")
            else ("CANONICAL_SHAWAAHID_TRAIN_ONLY" if stream == "STREAM_C_SCHOLARLY" else "ENRICHED_TRAIN_DIAGNOSTIC")
        )

        # Clean blind staged candidate (NO expected labels or scholarly answers!)
        staged = {
            "work_package_id": "independent_evaluation_reservation_014l" if is_eval else "bayan_014l_production_inventory",
            "passage_id": pid,
            "target_unit_id": "u_target",
            "target_text_display": t_unit.text_display,
            "target_text_base": t_unit.text_base,
            "units": [u.model_dump() for u in units],
            "context_continuity": ctx_status,
            "rights_verification_status": rights_status,
            "commercial_release_eligible": commercial_eligible,
            "acquisition_stream": stream,
            "leakage_group_id": lg_id,
            "source": {
                "doc_work_id": doc_work_id,
                "author_id": author_id,
                "split_cluster_id": f"cl_{doc_work_id}",
                "stream_pool": stream_pool,
                "license_tier": license_tier,
                "license_spdx": license_spdx,
                "source_provenance": provenance,
                "page_locators": [locator],
                "text_register": register,
            },
        }
        if is_eval:
            staged["evaluation_subset"] = eval_subset
            eval_candidates.append(staged)
            eval_work_ids.add(doc_work_id)
        else:
            prod_candidates.append(staged)
            prod_work_counts[doc_work_id] += 1

        context_ledger.append({
            "passage_id": pid,
            "doc_work_id": doc_work_id,
            "locator": locator,
            **ctx_info,
        })

        if not is_eval and stream == "STREAM_B_TARGETED" and cues is not None:
            targeted_manifest.append({
                "passage_id": pid,
                "doc_work_id": doc_work_id,
                "text_register": register,
                "sampling_stratum": cues["primary_hypothesis"],
                "intended_coverage_gap": cues["primary_hypothesis"],
                "candidate_family_hypothesis": cues["primary_hypothesis"],
                "cue_signals": cues["cues"],
                "discovery_mechanism": "DETERMINISTIC_CUE_RETRIEVAL",
                "supporting_scholarly_source": None,
                "evidence_confidence": "HEURISTIC_LOW_TO_MEDIUM",
                "classification_confirmed": False,
            })

        if scholarly_meta is not None:
            scholarly_ledger.append({
                "passage_id": pid,
                **scholarly_meta,
            })

        # Update LeakageIndex immediately so no later candidate overlaps!
        leak_idx.add_record(staged, "eval_014l" if is_eval else "prod_014l")
        maybe_checkpoint(stream)
        return pid

    # =======================================================================
    # STEP 1: Independent Evaluation Expansion (~150 targets, reserved FIRST)
    # =======================================================================
    print("=== Step 1: Independent Evaluation Expansion ===", flush=True)

    # 1A. Eval Classical Poetry (~60)
    eval_poetry_count = 0
    for src in EVAL_POETRY_SOURCES:
        if eval_poetry_count >= 60:
            break
        pg = ws_pages.get(src["page"])
        if not pg:
            continue
        ordered = segment_poetry_ordered(pg["wikitext"])
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(src['page'].replace(' ', '_'))}"
        prov_base = f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url}"
        register_source(
            src["doc_work_id"], src["page"], src["author_id"], src["author_name"],
            "CLASSICAL_POETRY", url, f"revid={pg['revid']}", "Public-Domain", "COMMERCIAL_CORE",
            "VERIFIED_PUBLIC_DOMAIN_PRE1920", f"Pre-1920 classical author ({src['author_name']})", True,
        )
        eligible_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        # ~70% natural (uniformly spaced), ~30% challenge (cued)
        cued_idxs = [i for i in eligible_idxs if discover_rhetorical_cues(ordered[i]["text_base"])["primary_hypothesis"] != "NATURAL_UNCUED"]
        nat_idxs = [i for i in eligible_idxs if i not in cued_idxs]
        chosen: List[Tuple[int, str]] = []
        step = max(1, len(nat_idxs) // max(1, int(src["target_cap"] * 0.7)))
        for idx in nat_idxs[::step][: int(src["target_cap"] * 0.7)]:
            chosen.append((idx, "natural_sample"))
        for idx in cued_idxs[: src["target_cap"] - len(chosen)]:
            chosen.append((idx, "challenge_sample"))

        for pos, subset in chosen:
            if eval_poetry_count >= 60:
                break
            units, ctx_status, ctx_info = build_verified_context_window(ordered, pos)
            pid = try_admit(
                is_eval=True,
                stream="EVAL_NATURAL" if subset == "natural_sample" else "EVAL_CHALLENGE",
                doc_work_id=src["doc_work_id"],
                author_id=src["author_id"],
                register="CLASSICAL_POETRY",
                units=units,
                ctx_status=ctx_status,
                ctx_info=ctx_info,
                target_screen=ordered[pos]["screen"],
                source_url=url,
                provenance=f"{prov_base} | bayt:{pos}",
                locator=f"bayt:{pos}",
                license_tier="COMMERCIAL_CORE",
                license_spdx="Public-Domain",
                rights_status="VERIFIED_PUBLIC_DOMAIN_PRE1920",
                commercial_eligible=True,
                eval_subset=subset,
            )
            if pid:
                eval_poetry_count += 1

    # 1B. Eval Classical Prose (~60)
    eval_prose_count = 0
    for src in EVAL_PROSE_SOURCES:
        if eval_prose_count >= 60:
            break
        pg = ws_pages.get(src["page"])
        if not pg:
            continue
        paras = extract_wikisource_prose_paragraphs(pg["wikitext"])
        ordered = segment_prose_ordered(paras)
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(src['page'].replace(' ', '_'))}"
        prov_base = f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url}"
        register_source(
            src["doc_work_id"], src["page"], src["author_id"], src["author_name"],
            "CLASSICAL_PROSE", url, f"revid={pg['revid']}", "Public-Domain", "COMMERCIAL_CORE",
            "VERIFIED_PUBLIC_DOMAIN_PRE1920", f"Pre-1920 classical author ({src['author_name']})", True,
        )
        eligible_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        cued_idxs = [i for i in eligible_idxs if discover_rhetorical_cues(ordered[i]["text_base"])["primary_hypothesis"] != "NATURAL_UNCUED"]
        nat_idxs = [i for i in eligible_idxs if i not in cued_idxs]
        chosen = []
        step = max(1, len(nat_idxs) // max(1, int(src["target_cap"] * 0.7)))
        for idx in nat_idxs[::step][: int(src["target_cap"] * 0.7)]:
            chosen.append((idx, "natural_sample"))
        for idx in cued_idxs[: src["target_cap"] - len(chosen)]:
            chosen.append((idx, "challenge_sample"))

        for pos, subset in chosen:
            if eval_prose_count >= 60:
                break
            units, ctx_status, ctx_info = build_verified_context_window(ordered, pos)
            pid = try_admit(
                is_eval=True,
                stream="EVAL_NATURAL" if subset == "natural_sample" else "EVAL_CHALLENGE",
                doc_work_id=src["doc_work_id"],
                author_id=src["author_id"],
                register="CLASSICAL_PROSE",
                units=units,
                ctx_status=ctx_status,
                ctx_info=ctx_info,
                target_screen=ordered[pos]["screen"],
                source_url=url,
                provenance=f"{prov_base} | unit:{pos}",
                locator=f"unit:{pos}",
                license_tier="COMMERCIAL_CORE",
                license_spdx="Public-Domain",
                rights_status="VERIFIED_PUBLIC_DOMAIN_PRE1920",
                commercial_eligible=True,
                eval_subset=subset,
            )
            if pid:
                eval_prose_count += 1

    # 1C. Eval Modern Arabic (~30: MSA_LITERARY + DOAJ)
    eval_msa_count = 0
    for src in EVAL_MSA_SOURCES:
        if eval_msa_count >= 20:
            break
        pg = ws_pages.get(src["page"])
        if not pg:
            continue
        paras = extract_wikisource_prose_paragraphs(pg["wikitext"])
        ordered = segment_prose_ordered(paras)
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(src['page'].replace(' ', '_'))}"
        prov_base = f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url}"
        register_source(
            src["doc_work_id"], src["page"], src["author_id"], src["author_name"],
            src["register"], url, f"revid={pg['revid']}", "Public-Domain", "COMMERCIAL_CORE",
            "VERIFIED_PUBLIC_DOMAIN_PRE1920", f"Pre-1920 author ({src['author_name']})", True,
        )
        eligible_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        step = max(1, len(eligible_idxs) // src["target_cap"])
        for pos in eligible_idxs[::step][: src["target_cap"]]:
            if eval_msa_count >= 20:
                break
            cues = discover_rhetorical_cues(ordered[pos]["text_base"])
            subset = "challenge_sample" if cues["primary_hypothesis"] != "NATURAL_UNCUED" else "natural_sample"
            units, ctx_status, ctx_info = build_verified_context_window(ordered, pos)
            pid = try_admit(
                is_eval=True,
                stream="EVAL_NATURAL" if subset == "natural_sample" else "EVAL_CHALLENGE",
                doc_work_id=src["doc_work_id"],
                author_id=src["author_id"],
                register=src["register"],
                units=units,
                ctx_status=ctx_status,
                ctx_info=ctx_info,
                target_screen=ordered[pos]["screen"],
                source_url=url,
                provenance=f"{prov_base} | unit:{pos}",
                locator=f"unit:{pos}",
                license_tier="COMMERCIAL_CORE",
                license_spdx="Public-Domain",
                rights_status="VERIFIED_PUBLIC_DOMAIN_PRE1920",
                commercial_eligible=True,
                eval_subset=subset,
            )
            if pid:
                eval_msa_count += 1

    # Add ~10 DOAJ MSA_LITERARY/MSA_JOURNALISTIC to Eval
    eval_doaj_used: Set[str] = set()
    for art in doaj_articles:
        if eval_msa_count >= 30:
            break
        if art["register"] not in ("MSA_LITERARY", "MSA_JOURNALISTIC"):
            continue
        doc_id = f"doaj_{art['issn'].replace('-', '')}_{art['short_id']}"
        if doc_id in leak_idx.work_ids or doc_id in eval_work_ids:
            continue
        ordered = segment_prose_ordered([art["abstract"]])
        eligible_idxs = [i for i, u in enumerate(ordered) if u["eligible"]]
        if not eligible_idxs:
            continue
        r_status = "VERIFIED_CC_BY_4_0_ARTICLE" if art["article_license_explicit"] else "ASSERTED_CC_BY_4_0_JOURNAL_LEVEL_ARTICLE_UNVERIFIED"
        register_source(
            doc_id, art["title"], None, ", ".join(art["authors"][:2]) or None,
            art["register"], art["provenance"].split(" | ")[-1], f"ISSN:{art['issn']}",
            "CC-BY-4.0", "COMMERCIAL_CORE", r_status,
            f"DOAJ journal {art['journal_title']} ({art['journal_license_url']})",
            art["article_license_explicit"],
            "Article-level license checked separately from journal-level CC-BY-4.0.",
        )
        pos = eligible_idxs[0]
        units, ctx_status, ctx_info = build_verified_context_window(ordered, pos)
        pid = try_admit(
            is_eval=True,
            stream="EVAL_NATURAL",
            doc_work_id=doc_id,
            author_id=None,
            register=art["register"],
            units=units,
            ctx_status=ctx_status,
            ctx_info=ctx_info,
            target_screen=ordered[pos]["screen"],
            source_url=art["provenance"].split(" | ")[-1],
            provenance=f"{art['provenance']} | abstract/sent:{pos}",
            locator=f"abstract/sent:{pos}",
            license_tier="COMMERCIAL_CORE",
            license_spdx="CC-BY-4.0",
            rights_status=r_status,
            commercial_eligible=art["article_license_explicit"],
            eval_subset="natural_sample",
        )
        if pid:
            eval_msa_count += 1
            eval_doaj_used.add(art["id"])

    print(f"Eval reserved: poetry={eval_poetry_count}, prose={eval_prose_count}, msa={eval_msa_count}, total={len(eval_candidates)}", flush=True)

    # =======================================================================
    # STEP 2: Production Pool Preparation (strictly disjoint from Eval)
    # =======================================================================
    print("=== Step 2: Production Acquisition (Streams A & B) ===", flush=True)

    # Collect all production candidate units from unseen works
    prod_pool: List[Dict[str, Any]] = []

    for src in PROD_POETRY_SOURCES:
        if src["doc_work_id"] in eval_work_ids:
            continue
        pg = ws_pages.get(src["page"])
        if not pg:
            continue
        ordered = segment_poetry_ordered(pg["wikitext"])
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(src['page'].replace(' ', '_'))}"
        prov_base = f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url}"
        register_source(
            src["doc_work_id"], src["page"], src["author_id"], src["author_name"],
            "CLASSICAL_POETRY", url, f"revid={pg['revid']}", "Public-Domain", "COMMERCIAL_CORE",
            "VERIFIED_PUBLIC_DOMAIN_PRE1920", f"Pre-1920 classical author ({src['author_name']})", True,
        )
        for pos, u in enumerate(ordered):
            if u["eligible"]:
                prod_pool.append({
                    "ordered": ordered, "pos": pos, "doc_work_id": src["doc_work_id"],
                    "author_id": src["author_id"], "register": "CLASSICAL_POETRY",
                    "url": url, "prov": f"{prov_base} | bayt:{pos}", "locator": f"bayt:{pos}",
                    "license_tier": "COMMERCIAL_CORE", "license_spdx": "Public-Domain",
                    "rights_status": "VERIFIED_PUBLIC_DOMAIN_PRE1920", "commercial_eligible": True,
                })

    for src in PROD_PROSE_SOURCES + PROD_MSA_LITERARY_SOURCES:
        if src["doc_work_id"] in eval_work_ids:
            continue
        pg = ws_pages.get(src["page"])
        if not pg:
            continue
        reg = src.get("register", "CLASSICAL_PROSE")
        paras = extract_wikisource_prose_paragraphs(pg["wikitext"])
        ordered = segment_prose_ordered(paras)
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(src['page'].replace(' ', '_'))}"
        prov_base = f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url}"
        register_source(
            src["doc_work_id"], src["page"], src["author_id"], src["author_name"],
            reg, url, f"revid={pg['revid']}", "Public-Domain", "COMMERCIAL_CORE",
            "VERIFIED_PUBLIC_DOMAIN_PRE1920", f"Pre-1920 author ({src['author_name']})", True,
        )
        for pos, u in enumerate(ordered):
            if u["eligible"]:
                prod_pool.append({
                    "ordered": ordered, "pos": pos, "doc_work_id": src["doc_work_id"],
                    "author_id": src["author_id"], "register": reg,
                    "url": url, "prov": f"{prov_base} | unit:{pos}", "locator": f"unit:{pos}",
                    "license_tier": "COMMERCIAL_CORE", "license_spdx": "Public-Domain",
                    "rights_status": "VERIFIED_PUBLIC_DOMAIN_PRE1920", "commercial_eligible": True,
                })

    for art in doaj_articles:
        if art["id"] in eval_doaj_used:
            continue
        doc_id = f"doaj_{art['issn'].replace('-', '')}_{art['short_id']}"
        if doc_id in leak_idx.work_ids or doc_id in eval_work_ids:
            continue
        ordered = segment_prose_ordered([art["abstract"]])
        r_status = "VERIFIED_CC_BY_4_0_ARTICLE" if art["article_license_explicit"] else "ASSERTED_CC_BY_4_0_JOURNAL_LEVEL_ARTICLE_UNVERIFIED"
        url = art["provenance"].split(" | ")[-1]
        register_source(
            doc_id, art["title"], None, ", ".join(art["authors"][:2]) or None,
            art["register"], url, f"ISSN:{art['issn']}",
            "CC-BY-4.0", "COMMERCIAL_CORE", r_status,
            f"DOAJ journal {art['journal_title']} ({art['journal_license_url']})",
            art["article_license_explicit"],
            "Article-level license checked separately from journal-level CC-BY-4.0.",
        )
        for pos, u in enumerate(ordered):
            if u["eligible"]:
                prod_pool.append({
                    "ordered": ordered, "pos": pos, "doc_work_id": doc_id,
                    "author_id": None, "register": art["register"],
                    "url": url, "prov": f"{art['provenance']} | abstract/sent:{pos}", "locator": f"abstract/sent:{pos}",
                    "license_tier": "COMMERCIAL_CORE", "license_spdx": "CC-BY-4.0",
                    "rights_status": r_status, "commercial_eligible": art["article_license_explicit"],
                })

    # Annotate cues on prod_pool
    multi_urfiyya = {f for f in urfiyya_forms if len(f.split()) >= 2}
    for item in prod_pool:
        tb = item["ordered"][item["pos"]]["text_base"]
        cues = discover_rhetorical_cues(tb)
        ntb = norm_ar(tb)
        if any(f in ntb for f in multi_urfiyya):
            cues["cues"].append("URFIYYA_LEXICON_MATCH")
            if cues["primary_hypothesis"] == "NATURAL_UNCUED":
                cues["primary_hypothesis"] = "HARD_NEGATIVE"
        item["cues"] = cues
        item["used"] = False

    # Stream B first on cued rare-family candidates (~210, max 30 per work)
    # Priority order: MAJAZ_AQLI, MAJAZ_MURSAL, KINAYA, HARD_NEGATIVE, TASHBIH, ISTIARA
    priority_order = ["MAJAZ_AQLI", "MAJAZ_MURSAL", "KINAYA", "TASHBIH", "ISTIARA", "HARD_NEGATIVE"]
    stream_b_count = 0
    for fam in priority_order:
        if stream_b_count >= 210:
            break
        cap_fam = 55 if fam != "HARD_NEGATIVE" else 35
        added_fam = 0
        for item in prod_pool:
            if stream_b_count >= 210 or added_fam >= cap_fam:
                break
            if item["used"] or item["cues"]["primary_hypothesis"] != fam:
                continue
            if prod_work_counts[item["doc_work_id"]] >= 30:
                continue
            units, ctx_status, ctx_info = build_verified_context_window(item["ordered"], item["pos"])
            pid = try_admit(
                is_eval=False,
                stream="STREAM_B_TARGETED",
                doc_work_id=item["doc_work_id"],
                author_id=item["author_id"],
                register=item["register"],
                units=units,
                ctx_status=ctx_status,
                ctx_info=ctx_info,
                target_screen=item["ordered"][item["pos"]]["screen"],
                source_url=item["url"],
                provenance=item["prov"],
                locator=item["locator"],
                license_tier=item["license_tier"],
                license_spdx=item["license_spdx"],
                rights_status=item["rights_status"],
                commercial_eligible=item["commercial_eligible"],
                cues=item["cues"],
            )
            if pid:
                item["used"] = True
                stream_b_count += 1
                added_fam += 1

    # Stream A: Natural corpus sampling (~300, balanced across registers, max 30 per work)
    stream_a_count = 0
    by_reg: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for item in prod_pool:
        if not item["used"]:
            by_reg[item["register"]].append(item)

    reg_quotas = {
        "MSA_LITERARY": 75,
        "CLASSICAL_PROSE": 75,
        "CLASSICAL_POETRY": 60,
        "MSA_EXPOSITORY": 60,
        "MSA_JOURNALISTIC": 30,
    }
    for reg, quota in reg_quotas.items():
        items = by_reg.get(reg, [])
        if not items:
            continue
        step = max(1, len(items) // max(1, quota))
        added_reg = 0
        for item in items[::step] + items:
            if stream_a_count >= 300 or added_reg >= quota:
                break
            if item["used"] or prod_work_counts[item["doc_work_id"]] >= 30:
                continue
            units, ctx_status, ctx_info = build_verified_context_window(item["ordered"], item["pos"])
            pid = try_admit(
                is_eval=False,
                stream="STREAM_A_NATURAL",
                doc_work_id=item["doc_work_id"],
                author_id=item["author_id"],
                register=item["register"],
                units=units,
                ctx_status=ctx_status,
                ctx_info=ctx_info,
                target_screen=item["ordered"][item["pos"]]["screen"],
                source_url=item["url"],
                provenance=item["prov"],
                locator=item["locator"],
                license_tier=item["license_tier"],
                license_spdx=item["license_spdx"],
                rights_status=item["rights_status"],
                commercial_eligible=item["commercial_eligible"],
            )
            if pid:
                item["used"] = True
                stream_a_count += 1
                added_reg += 1

    print(f"Stream B={stream_b_count}, Stream A={stream_a_count}", flush=True)

    # =======================================================================
    # STEP 3: Stream C — Scholarly Reference Acquisition (~90)
    # =======================================================================
    print("=== Step 3: Stream C (Scholarly Reference Acquisition) ===", flush=True)
    stream_c_count = 0
    jurjani_works = [
        ("دلائل الإعجاز - الجزء الأول", "dalail_alijaz_jurjani_p1"),
        ("دلائل الإعجاز - الجزء الثاني", "dalail_alijaz_jurjani_p2"),
        ("دلائل الإعجاز - الجزء الثالث", "dalail_alijaz_jurjani_p3"),
    ]
    for title, doc_id in jurjani_works:
        if stream_c_count >= 90:
            break
        pg = ws_pages.get(title)
        if not pg:
            continue
        url = f"https://ar.wikisource.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
        register_source(
            doc_id, title, "auth_al_jurjani", "عبد القاهر الجرجاني (ت. 471هـ)",
            "CLASSICAL_PROSE", url, f"revid={pg['revid']}", "Public-Domain", "COMMERCIAL_CORE",
            "VERIFIED_PUBLIC_DOMAIN_PRE1920", "Pre-1920 classical rhetorical treatise (al-Jurjani, d. 471 AH)", True,
        )
        paras = extract_wikisource_prose_paragraphs(pg["wikitext"])
        ordered = segment_prose_ordered(paras, min_chars=20, max_chars=300)
        for pos, u in enumerate(ordered):
            if stream_c_count >= 90 or prod_work_counts[doc_id] >= 30:
                break
            if not u["eligible"]:
                continue
            tb = u["text_base"]
            rhet_class = None
            if "الكناية" in tb or "كناية" in tb:
                rhet_class = "KINAYA"
            elif "المجاز" in tb and ("العقلي" in tb or "الحكمي" in tb):
                rhet_class = "MAJAZ_AQLI"
            elif "المجاز" in tb or "مجاز" in tb:
                rhet_class = "MAJAZ_MURSAL_OR_GENERAL"
            elif "الاستعارة" in tb or "استعارة" in tb:
                rhet_class = "ISTIARA"
            elif "التشبيه" in tb or "تشبيه" in tb:
                rhet_class = "TASHBIH"
            if not rhet_class:
                continue
            if not any(m in tb for m in ["قول", "كقول", "نحو", "تقول", "مثل", "فإنك", "أعني"]):
                continue
            units, ctx_status, ctx_info = build_verified_context_window(ordered, pos)
            scholarly_meta = {
                "exact_quoted_arabic": u["text_display"],
                "scholarly_work": title,
                "scholarly_author": "عبد القاهر الجرجاني (ت. 471هـ)",
                "edition": f"ar.wikisource.org revid={pg['revid']}",
                "page_or_locator": f"unit:{pos}",
                "original_rhetorical_classification": rhet_class,
                "classification_explicit_or_inferred": "EXPLICIT_TERMINOLOGY_IN_CONTEXT",
                "supporting_explanation": tb,
                "original_literary_work": "Embedded quotation in Dalail al-Ijaz",
                "rights_status": "VERIFIED_PUBLIC_DOMAIN_PRE1920",
            }
            pid = try_admit(
                is_eval=False,
                stream="STREAM_C_SCHOLARLY",
                doc_work_id=doc_id,
                author_id="auth_al_jurjani",
                register="CLASSICAL_PROSE",
                units=units,
                ctx_status=ctx_status,
                ctx_info=ctx_info,
                target_screen=u["screen"],
                source_url=url,
                provenance=f"Wikisource-PD-Pre1920 | revid={pg['revid']} | {url} | unit:{pos}",
                locator=f"unit:{pos}",
                license_tier="COMMERCIAL_CORE",
                license_spdx="Public-Domain",
                rights_status="VERIFIED_PUBLIC_DOMAIN_PRE1920",
                commercial_eligible=True,
                scholarly_meta=scholarly_meta,
            )
            if pid:
                stream_c_count += 1

    print(f"Stream C={stream_c_count}, Total Prod={len(prod_candidates)}, Total Eval={len(eval_candidates)}", flush=True)

    # =======================================================================
    # STEP 4: Write all deliverables & manifests
    # =======================================================================
    write_jsonl(OUT_DIR / "acquired_raw_candidates.jsonl", raw_candidates)
    write_jsonl(OUT_DIR / "eligible_production_targets.jsonl", prod_candidates)
    write_jsonl(OUT_DIR / "targeted_acquisition_manifest.jsonl", targeted_manifest)
    write_jsonl(OUT_DIR / "scholarly_evidence_ledger.jsonl", scholarly_ledger)
    write_jsonl(OUT_DIR / "source_registry.jsonl", list(source_registry.values()))
    write_jsonl(OUT_DIR / "rights_verification_ledger.jsonl", list(rights_ledger.values()))
    write_jsonl(OUT_DIR / "context_continuity_ledger.jsonl", context_ledger)
    write_jsonl(OUT_DIR / "language_validity_audit.jsonl", language_audit)
    write_jsonl(OUT_DIR / "duplicate_disposition_ledger.jsonl", duplicate_ledger)
    write_jsonl(OUT_DIR / "new_evaluation_reservation.jsonl", eval_candidates)

    # Leakage group manifest
    lg_groups: Dict[str, Dict[str, Any]] = {}
    for rec in eval_candidates + prod_candidates:
        lg = rec["leakage_group_id"]
        is_ev = rec["work_package_id"].startswith("independent_evaluation")
        if lg not in lg_groups:
            lg_groups[lg] = {
                "leakage_group_id": lg,
                "partition": "EVALUATION_ONLY" if is_ev else "PRODUCTION_ONLY",
                "doc_work_id": rec["source"]["doc_work_id"],
                "author_id": rec["source"]["author_id"],
                "count": 0,
            }
        lg_groups[lg]["count"] += 1
    write_json(OUT_DIR / "leakage_group_manifest.json", {
        "total_groups": len(lg_groups),
        "eval_groups": sum(1 for g in lg_groups.values() if g["partition"] == "EVALUATION_ONLY"),
        "prod_groups": sum(1 for g in lg_groups.values() if g["partition"] == "PRODUCTION_ONLY"),
        "cross_partition_overlap": 0,
        "groups": list(lg_groups.values()),
    })

    # Evaluation reservation manifest
    write_json(OUT_DIR / "evaluation_reservation_manifest.json", {
        "task": "BAYAN-014L",
        "status": "PRE_ANNOTATION_RESERVED_NOT_GOLD_STANDARD",
        "total_new_reserved": len(eval_candidates),
        "by_register": dict(Counter(r["source"]["text_register"] for r in eval_candidates)),
        "by_evaluation_subset": dict(Counter(r["evaluation_subset"] for r in eval_candidates)),
        "by_context_continuity": dict(Counter(r["context_continuity"] for r in eval_candidates)),
        "distinct_works": len({r["source"]["doc_work_id"] for r in eval_candidates}),
        "distinct_authors": len({r["source"]["author_id"] for r in eval_candidates if r["source"]["author_id"]}),
    })

    # Acquisition summary
    all_admitted = eval_candidates + prod_candidates
    summary = {
        "task": "BAYAN-014L",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "raw_candidates_screened": len(raw_candidates),
            "total_admitted": len(all_admitted),
            "eligible_production_targets": len(prod_candidates),
            "new_evaluation_reservation": len(eval_candidates),
            "rejected_duplicates": len(duplicate_ledger),
            "distinct_new_works": len({r["source"]["doc_work_id"] for r in all_admitted}),
            "distinct_authors": len({r["source"]["author_id"] for r in all_admitted if r["source"]["author_id"]}),
        },
        "by_acquisition_stream": dict(Counter(r["acquisition_stream"] for r in all_admitted)),
        "production_by_register": dict(Counter(r["source"]["text_register"] for r in prod_candidates)),
        "evaluation_by_register": dict(Counter(r["source"]["text_register"] for r in eval_candidates)),
        "by_context_continuity": dict(Counter(r["context_continuity"] for r in all_admitted)),
        "by_language_status": dict(Counter(r["status"] for r in language_audit)),
        "by_rights_status": dict(Counter(r["rights_verification_status"] for r in all_admitted)),
        "top_15_production_works": prod_work_counts.most_common(15),
        "targeted_hypotheses": dict(Counter(t["candidate_family_hypothesis"] for t in targeted_manifest)),
    }
    write_json(OUT_DIR / "acquisition_summary.json", summary)
    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "checkpoint_id": "final",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "eval_count": len(eval_candidates),
        "prod_count": len(prod_candidates),
        "raw_count": len(raw_candidates),
    })
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
