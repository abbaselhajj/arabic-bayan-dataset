"""Tests for BAYAN-014I language screening and frozen-holdout CV isolation."""

from __future__ import annotations

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from run_bayan_014i import screen_unit_language


def test_screen_unit_language_arabic_vs_persian():
    ar1 = screen_unit_language("فإن يك من جن لأبرح طارقا وإن يك إنسا ما كها الإنس تفعل")
    assert ar1["status"] == "ARABIC"

    ar2 = screen_unit_language("ونظرا للمفهوم الفني للون وعلاقته بالسيمياء نجد ان من ضمن أهدافه اما هذا أو ذاك")
    assert ar2["status"] == "ARABIC"

    fa = screen_unit_language("فقر از يكي از مراحل سير وسلوك عرفاني در ادب فارسي قديم ومفهوم آن در شعر")
    assert fa["status"] == "NON_ARABIC"
    assert fa["suspected_language"] == "PERSIAN"

    bad = screen_unit_language("نص معطل \ufffd")
    assert bad["status"] == "MALFORMED"
