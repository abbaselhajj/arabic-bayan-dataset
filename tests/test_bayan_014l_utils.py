"""Tests for BAYAN-014L acquisition, segmentation, language screening, and leakage utilities."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.bayan_014l_utils import (
    LeakageIndex,
    build_verified_context_window,
    discover_rhetorical_cues,
    norm_ar,
    screen_arabic_unit,
    segment_poetry_ordered,
    segment_prose_ordered,
)
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base
from bayan_dataset.schema import PassageUnit


def test_screen_arabic_unit_valid_and_non_arabic():
    ar = screen_arabic_unit("إن البلاغة هي مطابقة الكلام لمقتضى الحال مع فصاحته.")
    assert ar["status"] == "VALID_ARABIC"

    fa = screen_arabic_unit("این کتاب برای آموزش زبان فارسی است و بسیار مفید می‌باشد.")
    assert fa["status"] == "NON_ARABIC"
    assert fa["language"] == "PERSIAN"

    ur = screen_arabic_unit("یہ کتاب اردو زبان کے لیے ہے اور اس میں بہت سی باتیں ہیں")
    assert ur["status"] == "NON_ARABIC"
    assert ur["language"] == "URDU"

    # Arabic with a foreign loanword / proper name must NOT be rejected
    ar_loan = screen_arabic_unit("أشار الباحث إلى نظرية تشومسكي في النحو التوليدي الحديث.")
    assert ar_loan["status"] == "VALID_ARABIC"


def test_verified_context_window_never_skips_rejected_neighbor():
    paras = [
        "الجملة الأولى صحيحة وواضحة في المعنى العربي. قصيرة. الجملة الثالثة طويلة وواضحة في السياق العربي."
    ]
    ordered = segment_prose_ordered(paras, min_chars=15, max_chars=250)
    assert len(ordered) == 3
    assert ordered[0]["eligible"] is True
    assert ordered[1]["eligible"] is False  # "قصيرة." is rejected!
    assert ordered[2]["eligible"] is True

    # Target at index 2 must NOT skip index 1 to grab index 0!
    units, status, ledger = build_verified_context_window(ordered, 2, same_para_only=True)
    assert status == "VERIFIED_CONTIGUOUS_PREV_ONLY" or status == "SINGLE_UNIT_NO_CONTEXT"
    assert status == "SINGLE_UNIT_NO_CONTEXT"
    assert len(units) == 1
    assert ledger["prev_rejected_reason"] == "TRUNCATED_OR_SHORT"


def test_segment_poetry_ordered_hemistichs():
    wikitext = """
{{بيت|أَرقٌ عَلى أَرقٍ وَمِثلي يَأرَقُ|وَجَوىً يَزيدُ وَعَبرَةٌ تَتَرَقرَقُ}}
{{بيت|جُهدُ الصَبابَةِ أَن تَكونَ كَما أُرى|عَينٌ مُسَهَّدَةٌ وَقَلبٌ يَخفِقُ}}
"""
    ordered = segment_poetry_ordered(wikitext)
    assert len(ordered) == 2
    assert ordered[0]["eligible"] is True
    units, status, _ = build_verified_context_window(ordered, 0)
    assert status == "VERIFIED_CONTIGUOUS_NEXT_ONLY"
    assert len(units) == 2
    assert units[0].unit_id == "u_target"
    assert units[1].unit_id == "u_next"


def test_leakage_index_detects_exact_and_near_duplicates():
    idx = LeakageIndex()
    disp = "السيف أصدق إنباء من الكتب في حده الحد بين الجد واللعب"
    base, _ = project_to_base(disp)
    pu = PassageUnit(unit_id="u_target", unit_index=0, unit_kind="PROSE_SENTENCE", text_display=disp, text_base=base)
    pid = compute_passage_id("work_a", "CLASSICAL_POETRY", [pu])
    idx.add_record({"passage_id": pid, "target_unit_id": "u_target", "source": {"doc_work_id": "work_a"}, "units": [pu.model_dump()]}, "v0.3")

    # Exact duplicate
    assert idx.check_candidate(pid, [pu]) is not None
    # Different work_id, same normalized text -> EXACT_NORMALIZED_TARGET_DUPLICATE
    pid2 = compute_passage_id("work_b", "CLASSICAL_POETRY", [pu])
    res = idx.check_candidate(pid2, [pu])
    assert res is not None and res["reason"] == "EXACT_NORMALIZED_TARGET_DUPLICATE"


def test_discover_rhetorical_cues():
    c1 = discover_rhetorical_cues("بنى الأمير المدينة وشيد الحصون")
    assert c1["primary_hypothesis"] == "MAJAZ_AQLI"
    c2 = discover_rhetorical_cues("واسأل القرية التي كنا فيها")
    assert c2["primary_hypothesis"] == "MAJAZ_MURSAL"
