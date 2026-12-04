"""Regression tests for BAYAN-014M canonical work resolution and blind staging."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from run_bayan_014m_eligibility_and_wave5 import (  # noqa: E402
    resolve_canonical_work,
    to_blind_wave5_record,
)


def test_resolve_canonical_work_unifies_chapters_and_doaj():
    c1 = resolve_canonical_work("tabai_alistibdad_kawakibi_eval", "auth_al_kawakibi")
    c2 = resolve_canonical_work("tabai_alistibdad_kawakibi_ch3", "auth_al_kawakibi")
    assert c1["canonical_work_id"] == c2["canonical_work_id"] == "canon_tabai_alistibdad_kawakibi"

    t1 = resolve_canonical_work("tawq_alhamama_ibn_hazm", "auth_ibn_hazm")
    t2 = resolve_canonical_work("tawq_alhamama_poetry_bayn", "auth_ibn_hazm")
    assert t1["canonical_work_id"] == t2["canonical_work_id"] == "canon_tawq_alhamama_ibn_hazm"

    d1 = resolve_canonical_work("0544df233a27", None, "https://doaj.org/article/0544df233a274d0db582a89dc4ba56ba")
    d2 = resolve_canonical_work("doaj_27354997_0544df233a27", None, "")
    assert d1["canonical_work_id"] == d2["canonical_work_id"] == "canon_doaj_0544df233a27"


def test_to_blind_wave5_record_strips_private_signals():
    rec = {
        "passage_id": "psg_v1_abc",
        "target_unit_id": "u_target",
        "target_text_display": "نص",
        "target_text_base": "نص",
        "units": [],
        "context_continuity": "SINGLE_UNIT_NO_CONTEXT",
        "rights_verification_status": "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED",
        "commercial_release_eligible": False,
        "acquisition_stream": "STREAM_B_TARGETED",
        "sampling_stratum": "MAJAZ_MURSAL",
        "expected_family": "MAJAZ_MURSAL",
        "source": {"doc_work_id": "w1", "text_register": "CLASSICAL_POETRY"},
    }
    blind = to_blind_wave5_record(rec, "wave_005_pkg_01")
    assert blind["work_package_id"] == "wave_005_pkg_01"
    assert "acquisition_stream" not in blind
    assert "sampling_stratum" not in blind
    assert "expected_family" not in blind
