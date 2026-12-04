from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from run_bayan_016a_gate_and_wave7 import REG_MAP, build_unit


def test_build_unit_newline_poetic_bayt_extracts_hemistichs() -> None:
    unit = build_unit("u_target", 0, "POETIC_BAYT", "أَلا كُلُّ شَيءٍ ما خَلا اللَهَ باطِلُ\nوَكُلُّ نَعيمٍ لا مَحالَةَ زائِلُ")
    assert unit.unit_kind == "POETIC_BAYT"
    assert unit.hemistich_spans is not None
    assert " *** " in unit.text_base
    s_start, s_end = unit.hemistich_spans.sadr
    a_start, a_end = unit.hemistich_spans.ajuz
    assert s_start == 0
    assert unit.text_base[s_end:a_start] == " *** "
    assert a_end == len(unit.text_base)


def test_build_unit_star_poetic_verse_extracts_hemistichs() -> None:
    unit = build_unit("u_target", 0, "POETIC_VERSE", "قفا نبك من ذكرى حبيب ومنزل *** بسقط اللوى بين الدخول فحومل")
    assert unit.unit_kind == "POETIC_BAYT"
    assert unit.hemistich_spans is not None


def test_build_unit_single_line_poetic_falls_back_to_prose() -> None:
    unit = build_unit("u_target", 0, "POETIC_COUPLET", "بيت واحد بدون فاصل شطرين")
    assert unit.unit_kind == "PROSE_SENTENCE"
    assert unit.hemistich_spans is None


def test_build_unit_quranic_aya_mapping() -> None:
    u1 = build_unit("u_target", 0, "QURANIC_AYAH", "والعصر إن الإنسان لفي خسر")
    u2 = build_unit("u_target", 1, "QURANIC_VERSE_EXCERPT", "ألم نشرح لك صدرك")
    assert u1.unit_kind == "QURANIC_AYA"
    assert u2.unit_kind == "QURANIC_AYA"


def test_reg_map_normalizes_quranic_variants() -> None:
    assert REG_MAP["QURANIC"] == "QURAN_IMLAI_STANDARD"
    assert REG_MAP["QURANIC_CLASSICAL"] == "QURAN_IMLAI_STANDARD"
    assert REG_MAP["QURAN_IMLAI_STANDARD"] == "QURAN_IMLAI_STANDARD"
    assert REG_MAP["MSA_EXPOSITORY"] == "MSA_EXPOSITORY"
