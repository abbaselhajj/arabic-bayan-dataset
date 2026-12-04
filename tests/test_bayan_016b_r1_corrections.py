"""Regression tests for BAYAN-016B-R1 bounded pilot integrity corrections."""

import json
from pathlib import Path
import zipfile

import pytest

from bayan_dataset.compiler import SourceMetadataInput
from bayan_dataset.r1_pilot_correction import (
    compute_conservative_split_cluster,
    detect_poetic_register,
    verify_and_expand_quran_verse,
)


def test_conservative_split_cluster_isolation():
    q = compute_conservative_split_cluster(
        "p1", "irab_alquran_wa_bayanuhu_darwish", "QURAN_IMLAI_STANDARD", None, "القرآن الكريم", ["quran:2:17"]
    )
    assert q["split_cluster_id"] == "quran_surah_2"
    assert q["prohibit_eval_or_indep_dev_claims"] is False

    unres = compute_conservative_split_cluster(
        "p2", "jawahir_albalagha_alhashimi", "CLASSICAL_PROSE", None, None, []
    )
    assert unres["split_cluster_id"] == "unresolved_witness_jawahir_albalagha_alhashimi"
    assert unres["independent_split_eligible"] is False
    assert unres["prohibit_eval_or_indep_dev_claims"] is True


def test_quran_excerpt_expansion_and_poetry_detection():
    q_ids = {"p_part": {"targets": ["quran:30:46"]}}
    ayah_map = {
        "quran:30:46": "وَمِنْ آيَاتِهِ أَنْ يُرْسِلَ الرِّيَاحَ مُبَشِّرَاتٍ وَلِيُذِيقَكُمْ مِنْ رَحْمَتِهِ"
    }
    res = verify_and_expand_quran_verse("p_part", "وَلِيُذِيقَكُمْ مِنْ رَحْمَتِهِ", q_ids, ayah_map)
    assert res["status"] == "PARTIAL_AYA_EXPANDED"
    assert res["matched_base_start"] is not None

    reg, uk = detect_poetic_register("run005-simile-013", "ما قوبلت عيناه إلا ظنتا     تحت الدجى نار الفريق حلولا", "البلاغة الواضحة", "CLASSICAL_PROSE")
    assert reg == "CLASSICAL_POETRY"
    assert uk == "POETIC_BAYT"


def test_r1_blind_packages_opaque_shuffled_and_valid_contract():
    r1_dir = Path(__file__).resolve().parents[1] / "_inbox_from_task/BAYAN-016B-R1"
    if not (r1_dir / "external_validation_pilot_inputs_r1.zip").exists():
        pytest.skip("BAYAN-016B-R1 output directory not generated in this environment")

    forbidden_keys = {
        "external_passage_id",
        "figures",
        "original_figures",
        "adapted_figures",
        "spans",
        "bayan_family",
        "draft_families",
        "subtype",
        "roles",
        "interpretation",
        "justification",
        "difficulty",
        "split",
    }
    priv_key = {
        r["pilot_target_id"]: r
        for r in (json.loads(l) for l in (r1_dir / "private_external_pilot_comparison_key_r1.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())
    }

    for fname in ("external_pilot_package_a_r1.jsonl", "external_pilot_package_b_r1.jsonl"):
        rows = [json.loads(l) for l in (r1_dir / fname).read_text(encoding="utf-8").splitlines() if l.strip()]
        assert 1 <= len(rows) <= 25
        fams = []
        for row in rows:
            assert row["pilot_target_id"].startswith("ext_pilot_")
            assert not (set(row.keys()) & forbidden_keys)
            SourceMetadataInput.model_validate(row["source"])
            assert row["rights_limitations"]["commercial_release_eligible"] is False
            fams.append(priv_key[row["pilot_target_id"]]["adapted_figures"][0]["bayan_family"])
        # Ensure not sorted in consecutive 5-target blocks by family
        assert fams != sorted(fams)

    with zipfile.ZipFile(r1_dir / "external_validation_pilot_inputs_r1.zip", "r") as zf:
        names = set(zf.namelist())
        assert "private_external_pilot_comparison_key_r1.jsonl" not in names
        assert "scripts/compile_candidates.py" in names
        assert "infrastructure_and_package_sha256.json" in names
        assert "external_pilot_package_a_r1.jsonl" in names
        assert "external_pilot_package_b_r1.jsonl" in names
