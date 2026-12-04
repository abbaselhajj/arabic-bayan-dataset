"""Regression tests for BAYAN-016B external dataset adapter and blind pilot packages."""

import json
from pathlib import Path
import zipfile

import pytest

from bayan_dataset.external_adapter import (
    adapt_figure_to_bayan,
    classify_context_field,
    infer_register_and_units,
    map_orig_span_to_unit_base,
    normalize_arabic_for_dedup,
)
from bayan_dataset.identity import compute_passage_id


def _make_ext_rec(
    rec_id: str,
    text: str,
    figures: list,
    work: str = "البلاغة الواضحة",
    ctx_before: str = "",
    ctx_after: str = "",
) -> dict:
    return {
        "schema_version": "1.1",
        "id": rec_id,
        "text": text,
        "context": {"before": ctx_before, "after": ctx_after},
        "source": {
            "origin": "authentic",
            "work": work,
            "author": "علي الجارم ومصطفى أمين",
            "locator": "ص 1",
            "url": None,
            "license_or_permission": None,
            "source_group_id": "sg_1",
            "leakage_group_id": "lg_1",
        },
        "split": "unassigned",
        "figures": figures,
        "annotation": {
            "guide_version": "1.1",
            "status": "draft",
            "annotator_ids": ["draft_1"],
            "adjudicator_id": None,
            "notes": "",
        },
    }


def test_offset_migration_with_diacritics_and_repeated_expressions():
    text = "الْأَسَدُ يَزْأَرُ وَالْأَسَدُ يُقَاتِلُ"
    rec = _make_ext_rec("r_rep", text, [])
    reg, units, char_map = infer_register_and_units(rec, {})
    assert reg == "CLASSICAL_PROSE"
    assert len(units) == 1

    # Second occurrence of الْأَسَدُ
    second_start = text.index("الْأَسَدُ", 5)
    second_end = second_start + len("الْأَسَدُ")
    mapped, err = map_orig_span_to_unit_base(second_start, second_end, text, units, char_map)
    assert err is None
    assert mapped["base_text"] == "الأسد"
    assert mapped["selector"]["occurrence"] == 2
    assert mapped["total_occurrences_in_unit"] == 2


def test_discontinuous_spans_and_unsupported_relations():
    text = "وكم علمته نظم القوافي فلما قال قافية هجاني"
    # Discontinuous span across two parts
    s1 = text.index("علمته")
    s2 = text.index("هجاني")
    fig = {
        "id": "f_mm",
        "spans": [
            {"start": s1, "end": s1 + len("علمته"), "text": "علمته"},
            {"start": s2, "end": s2 + len("هجاني"), "text": "هجاني"},
        ],
        "type": "مجاز",
        "subtype": "مرسل",
        "roles": {
            "expression": {"status": "explicit", "value": "قافية", "spans": [{"start": text.index("قافية"), "end": text.index("قافية") + len("قافية"), "text": "قافية"}], "omitted": False, "acceptable_alternatives": []},
            "literal_meaning": {"status": "inferred", "value": "البيت الأخير", "spans": [], "omitted": False, "acceptable_alternatives": []},
            "intended_meaning": {"status": "inferred", "value": "القصيدة", "spans": [], "omitted": True, "acceptable_alternatives": []},
            "relation": {"status": "inferred", "value": "الملزومية: ذكر القافية وإرادة القصيدة", "spans": [], "omitted": False, "acceptable_alternatives": []},
            "contextual_clue": {"status": "explicit", "value": "قال", "spans": [{"start": text.index("قال"), "end": text.index("قال") + len("قال"), "text": "قال"}], "omitted": False, "acceptable_alternatives": []},
        },
        "interpretation": "تفسير",
        "justification": "تعليل",
        "acceptable_interpretations": [],
        "difficulty": "medium",
        "difficulty_reasons": [],
        "annotation_notes": "",
    }
    rec = _make_ext_rec("r_disc", text, [fig])
    _, units, char_map = infer_register_and_units(rec, {})
    adapted = adapt_figure_to_bayan(fig, text, units, char_map, 1)
    assert len(adapted["locus_selectors"]) == 2
    assert adapted["mechanically_compilable"] is False
    assert any(b["code"] == "UNSUPPORTED_MAJAZ_MURSAL_ALAQA" for b in adapted["blockers"])

    # Majaz Aqli unsupported relation الآلية
    fig_aqli = {
        "id": "f_ma",
        "spans": [{"start": 0, "end": 3, "text": "وكم"}],
        "type": "مجاز",
        "subtype": "عقلي",
        "roles": {
            "attribution": {"status": "explicit", "value": "وكم", "spans": [{"start": 0, "end": 3, "text": "وكم"}], "omitted": False, "acceptable_alternatives": []},
            "predicate": {"status": "explicit", "value": "وكم", "spans": [{"start": 0, "end": 3, "text": "وكم"}], "omitted": False, "acceptable_alternatives": []},
            "stated_participant": {"status": "explicit", "value": "وكم", "spans": [{"start": 0, "end": 3, "text": "وكم"}], "omitted": False, "acceptable_alternatives": []},
            "intended_participant": {"status": "inferred", "value": "الشاعر", "spans": [], "omitted": True, "acceptable_alternatives": []},
            "relation": {"status": "inferred", "value": "الآلية", "spans": [], "omitted": False, "acceptable_alternatives": []},
            "contextual_clue": {"status": "inferred", "value": "قرينة عقلية", "spans": [], "omitted": False, "acceptable_alternatives": []},
        },
        "interpretation": "تفسير",
        "justification": "تعليل",
        "acceptable_interpretations": [],
        "difficulty": "medium",
        "difficulty_reasons": [],
        "annotation_notes": "",
    }
    adapted_aqli = adapt_figure_to_bayan(fig_aqli, text, units, char_map, 2)
    assert any(b["code"] == "UNSUPPORTED_MAJAZ_AQLI_ALAQA" for b in adapted_aqli["blockers"])


def test_multiline_poetic_units_two_bayt_vs_single_bayt():
    two_bayt = _make_ext_rec(
        "wadiha-06-0079",
        "رُبَّ لَيْل كأَنَّه الصُّبْحُ في الْحُسن وإنْ كانَ أَسْوَدَ الطِّيْلَسان\nوسهيْلٌ كَوجْنَةِ الْحِبِّ في اللَّوْنِ وقَلْبِ الْمُحِبِّ فِي الخفقان",
        [],
        ctx_before="قال الْمعَريُّ:",
    )
    reg2, units2, _ = infer_register_and_units(two_bayt, {})
    assert reg2 == "CLASSICAL_POETRY"
    assert len(units2) == 2
    assert all(u["unit_kind"] == "POETIC_BAYT" for u in units2)
    assert classify_context_field("قال الْمعَريُّ:", False) == "ATTRIBUTION_PHRASE"

    one_bayt = _make_ext_rec(
        "pilot002-simile-003",
        "كأَنَّ أَخْلاقَكَ فِي لُطْفِها\nورقَّةٍ فِيها نَسِيمُ الصَّباحْ",
        [],
    )
    reg1, units1, _ = infer_register_and_units(one_bayt, {})
    assert reg1 == "CLASSICAL_POETRY"
    assert len(units1) == 1
    assert units1[0]["unit_kind"] == "POETIC_BAYT"


def test_missing_inferred_components_and_deterministic_identity():
    text = "رأيت أسدا يخطب"
    fig_ist = {
        "id": "f_ist",
        "spans": [{"start": 5, "end": 9, "text": "أسدا"}],
        "type": "استعارة",
        "subtype": "تصريحية",
        "roles": {
            "source_concept": {"status": "inferred", "value": "الأسد", "spans": [], "omitted": False, "acceptable_alternatives": []},
            "target_concept": {"status": "inferred", "value": "الشجاع", "spans": [], "omitted": True, "acceptable_alternatives": []},
            "figurative_expression": {"status": "explicit", "value": "أسدا", "spans": [{"start": 5, "end": 9, "text": "أسدا"}], "omitted": False, "acceptable_alternatives": []},
            "contextual_clue": {"status": "explicit", "value": "يخطب", "spans": [{"start": 10, "end": 14, "text": "يخطب"}], "omitted": False, "acceptable_alternatives": []},
        },
        "interpretation": "تفسير",
        "justification": "تعليل",
        "acceptable_interpretations": [],
        "difficulty": "easy",
        "difficulty_reasons": [],
        "annotation_notes": "",
    }
    rec = _make_ext_rec("r_ist", text, [fig_ist])
    reg, units, char_map = infer_register_and_units(rec, {})
    adapted = adapt_figure_to_bayan(fig_ist, text, units, char_map, 1)
    assert adapted["mechanically_compilable"] is False
    codes = {b["code"] for b in adapted["blockers"]}
    assert "MISSING_ISTIARA_JAMI" in codes
    assert "MISSING_ISTIARA_MORPHOLOGY" in codes

    pid1 = compute_passage_id("albalagha_alwadiha_jarim_amin", reg, [(u["unit_kind"], u["text_base"]) for u in units])
    pid2 = compute_passage_id("albalagha_alwadiha_jarim_amin", reg, [(u["unit_kind"], u["text_base"]) for u in units])
    assert pid1 == pid2


def test_blind_pilot_packages_zero_answer_leakage():
    out_dir = Path(__file__).resolve().parents[1] / "_inbox_from_task/BAYAN-016B"
    if not (out_dir / "external_validation_pilot_inputs.zip").exists():
        pytest.skip("BAYAN-016B output directory not generated in this environment")

    forbidden_keys = {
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
    for fname in ("external_pilot_package_a.jsonl", "external_pilot_package_b.jsonl"):
        rows = [json.loads(l) for l in (out_dir / fname).read_text(encoding="utf-8").splitlines() if l.strip()]
        assert 1 <= len(rows) <= 25
        for row in rows:
            assert not (set(row.keys()) & forbidden_keys), f"Answer leakage in {fname}: {row.keys()}"

    with zipfile.ZipFile(out_dir / "external_validation_pilot_inputs.zip", "r") as zf:
        names = set(zf.namelist())
        assert "private_external_pilot_comparison_key.jsonl" not in names
        assert "external_pilot_package_a.jsonl" in names
        assert "external_pilot_package_b.jsonl" in names
