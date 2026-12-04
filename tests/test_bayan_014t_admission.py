"""Unit tests for BAYAN-014T discovery contract adaptation and register mapping."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from run_bayan_014t_admission_and_wave6 import REGISTER_MAP, adapt_discovery  # noqa: E402


def test_register_mapping_covers_nonstandard_discovery_registers():
    assert REGISTER_MAP["QURANIC"] == "QURAN_IMLAI_STANDARD"
    assert REGISTER_MAP["QURANIC_CLASSICAL"] == "QURAN_IMLAI_STANDARD"
    assert REGISTER_MAP["HADITH_PROSE"] == "HADITH"
    assert REGISTER_MAP["MODERN_CLASSICAL_POETRY"] == "CLASSICAL_POETRY"


def test_adapt_discovery_014r_and_014s():
    r_rec = {
        "discovery_id": "BAYAN-014R-TEST",
        "target_text": "واسأل القرية التي كنا فيها",
        "contextual_units": [],
        "unit_kind": "QURANIC_AYA",
        "text_register": "QURANIC",
        "original_author": None,
        "original_work": "القرآن الكريم",
        "original_source_locator": "12:82",
        "source_provenance": "test",
        "context_continuity_status": "SINGLE_UNIT_NO_CONTEXT",
    }
    a_r = adapt_discovery(r_rec, "014R")
    assert a_r["source"]["text_register"] == "QURAN_IMLAI_STANDARD"
    assert a_r["commercial_release_eligible"] is False
    assert a_r["passage_id"].startswith("psg_v1_")

    s_rec = {
        "discovery_id": "BAYAN014S_TEST",
        "exact_arabic_target_text": "يبيت بمنجاة من اللوم بيتها *** إذا ما بيوت بالملامة حلت",
        "verified_contextual_units": [],
        "unit_kind": "POETIC_BAYT",
        "text_register": "CLASSICAL_POETRY",
        "original_author_and_work": {"author": "الشنفرى", "work": "المفضليات"},
        "original_source_locator": "test",
        "source_provenance": "test",
        "context_continuity_status": "SINGLE_UNIT_NO_CONTEXT",
    }
    a_s = adapt_discovery(s_rec, "014S")
    assert a_s["units"][0]["unit_kind"] == "POETIC_BAYT"
    assert a_s["units"][0]["hemistich_spans"] is not None
