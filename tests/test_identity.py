"""Unit tests for deterministic passage payload identity (`bayan_dataset.identity`)."""

import re
import pytest

from bayan_dataset.identity import (
    IDENTITY_FORMAT_VERSION,
    canonical_passage_preimage,
    compute_passage_id,
)
from bayan_dataset.projection import project_to_base, sanitize_display_text
from bayan_dataset.schema import PassageUnit


def test_compute_passage_id_determinism_and_input_equivalence():
    disp = "العِلْمُ نُورٌ يَهْدِي العُقُولَ."
    base, _ = project_to_base(disp)
    unit_obj = PassageUnit(
        unit_id="u0",
        unit_index=0,
        unit_kind="PROSE_SENTENCE",
        text_display=disp,
        text_base=base,
    )

    id_from_model = compute_passage_id("work_a", "MSA_EXPOSITORY", [unit_obj])
    id_from_tuple = compute_passage_id(
        "work_a", "MSA_EXPOSITORY", [("PROSE_SENTENCE", base)]
    )
    id_from_dict = compute_passage_id(
        "work_a",
        "MSA_EXPOSITORY",
        [{"unit_kind": "PROSE_SENTENCE", "text_base": base}],
    )

    assert id_from_model == id_from_tuple == id_from_dict
    assert re.fullmatch(r"psg_v1_[0-9a-f]{64}", id_from_model) is not None
    # Repeated call is identical
    assert compute_passage_id("work_a", "MSA_EXPOSITORY", [unit_obj]) == id_from_model


def test_vocalization_invariance_when_text_base_is_unchanged():
    unvocalized_disp = sanitize_display_text("قفا نبك من ذكرى حبيب ومنزل")
    vocalized_disp = sanitize_display_text("قِفَا نَبْكِ مِنْ ذِكْرَى حَبِيبٍ وَمَنْزِلِ")
    tatweel_disp = sanitize_display_text("قِـفَـا نَـبْـكِ مِـنْ ذِكْـرَى حَـبِـيـبٍ وَمَـنْـزِلِ")

    base_1, _ = project_to_base(unvocalized_disp)
    base_2, _ = project_to_base(vocalized_disp)
    base_3, _ = project_to_base(tatweel_disp)
    assert base_1 == base_2 == base_3

    u1 = PassageUnit(
        unit_id="u0", unit_index=0, unit_kind="POETIC_BAYT", text_display=unvocalized_disp, text_base=base_1
    )
    u2 = PassageUnit(
        unit_id="u0", unit_index=0, unit_kind="POETIC_BAYT", text_display=vocalized_disp, text_base=base_2
    )
    u3 = PassageUnit(
        unit_id="u0", unit_index=0, unit_kind="POETIC_BAYT", text_display=tatweel_disp, text_base=base_3
    )

    pid1 = compute_passage_id("muallaqat_imru_alqays", "CLASSICAL_POETRY", [u1])
    pid2 = compute_passage_id("muallaqat_imru_alqays", "CLASSICAL_POETRY", [u2])
    pid3 = compute_passage_id("muallaqat_imru_alqays", "CLASSICAL_POETRY", [u3])
    assert pid1 == pid2 == pid3


def test_base_text_sensitivity_and_no_silent_normalization():
    base = "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا"
    b_hamza, _ = project_to_base(base)
    b_bare = b_hamza.replace("أ", "ا", 1)
    b_double_space = b_hamza.replace(" ", "  ", 1)
    b_trailing_space = b_hamza + " "

    id_hamza = compute_passage_id("work_x", "CLASSICAL_POETRY", [("POETIC_BAYT", b_hamza)])
    id_bare = compute_passage_id("work_x", "CLASSICAL_POETRY", [("POETIC_BAYT", b_bare)])
    id_dspace = compute_passage_id("work_x", "CLASSICAL_POETRY", [("POETIC_BAYT", b_double_space)])
    id_trail = compute_passage_id("work_x", "CLASSICAL_POETRY", [("POETIC_BAYT", b_trailing_space)])

    assert len({id_hamza, id_bare, id_dspace, id_trail}) == 4


def test_unit_boundary_ordering_and_kind_sensitivity():
    s1 = "الجملة الأولى."
    s2 = "الجملة الثانية."

    id_two_units = compute_passage_id(
        "work_b",
        "CLASSICAL_PROSE",
        [("PROSE_SENTENCE", s1), ("PROSE_SENTENCE", s2)],
    )
    id_merged_one_unit = compute_passage_id(
        "work_b",
        "CLASSICAL_PROSE",
        [("PROSE_SENTENCE", f"{s1} {s2}")],
    )
    id_swapped_order = compute_passage_id(
        "work_b",
        "CLASSICAL_PROSE",
        [("PROSE_SENTENCE", s2), ("PROSE_SENTENCE", s1)],
    )
    id_shifted_boundary = compute_passage_id(
        "work_b",
        "CLASSICAL_PROSE",
        [("PROSE_SENTENCE", s1 + " "), ("PROSE_SENTENCE", s2)],
    )
    id_different_kind = compute_passage_id(
        "work_b",
        "CLASSICAL_PROSE",
        [("POETIC_BAYT", s1), ("PROSE_SENTENCE", s2)],
    )

    assert (
        len(
            {
                id_two_units,
                id_merged_one_unit,
                id_swapped_order,
                id_shifted_boundary,
                id_different_kind,
            }
        )
        == 5
    )


def test_work_register_and_version_separation():
    units = [("POETIC_BAYT", "وقوفا بها صحبي علي مطيهم يقولون لا تهلك أسى وتجلد")]

    id_imru = compute_passage_id("muallaqat_imru_alqays", "CLASSICAL_POETRY", units)
    id_tarafa = compute_passage_id("muallaqat_tarafa", "CLASSICAL_POETRY", units)
    id_prose_reg = compute_passage_id("muallaqat_imru_alqays", "CLASSICAL_PROSE", units)
    id_v2 = compute_passage_id(
        "muallaqat_imru_alqays",
        "CLASSICAL_POETRY",
        units,
        identity_version="bgrg-passage-id/v2",
    )

    assert len({id_imru, id_tarafa, id_prose_reg, id_v2}) == 4
    assert IDENTITY_FORMAT_VERSION == "bgrg-passage-id/v1"


def test_canonical_serialization_prevents_delimiter_ambiguity():
    cases = [
        # Delimiter injection across work and register
        ("work\x00A", "REG", [("PROSE_SENTENCE", "نص عربي")]),
        ("work", "A\x00REG", [("PROSE_SENTENCE", "نص عربي")]),
        # Delimiter injection across unit_kind and text_base
        ("work", "REG", [("PROSE_SENTENCE:نص", "عربي")]),
        ("work", "REG", [("PROSE_SENTENCE", "نص:عربي")]),
        # Record/unit separator injection
        ("work", "REG", [("PROSE_SENTENCE", "أ\x1fPROSE_SENTENCE:ب")]),
        ("work", "REG", [("PROSE_SENTENCE", "أ"), ("PROSE_SENTENCE", "ب")]),
        # JSON syntax characters inside text_base
        ("work", "REG", [("PROSE_SENTENCE", '["PROSE_SENTENCE","أ"]'), ("PROSE_SENTENCE", "ب")]),
        ("work", "REG", [("PROSE_SENTENCE", '["PROSE_SENTENCE","أ"],["PROSE_SENTENCE","ب"]')]),
    ]

    preimages = [canonical_passage_preimage(w, r, u) for w, r, u in cases]
    ids = [compute_passage_id(w, r, u) for w, r, u in cases]

    assert len(set(preimages)) == len(cases)
    assert len(set(ids)) == len(cases)


def test_identity_validation_rejects_empty_or_invalid_inputs():
    with pytest.raises(ValueError, match="doc_work_id"):
        compute_passage_id("", "MSA_EXPOSITORY", [("PROSE_SENTENCE", "نص")])

    with pytest.raises(ValueError, match="text_register"):
        compute_passage_id("work_a", "", [("PROSE_SENTENCE", "نص")])

    with pytest.raises(ValueError, match="identity_version"):
        compute_passage_id(
            "work_a", "MSA_EXPOSITORY", [("PROSE_SENTENCE", "نص")], identity_version=""
        )

    with pytest.raises(ValueError, match="units"):
        compute_passage_id("work_a", "MSA_EXPOSITORY", [])

    with pytest.raises(ValueError, match="text_base"):
        compute_passage_id("work_a", "MSA_EXPOSITORY", [("PROSE_SENTENCE", "")])

    with pytest.raises(ValueError, match="unit_kind"):
        compute_passage_id("work_a", "MSA_EXPOSITORY", [("", "نص")])

    with pytest.raises(TypeError, match="Unsupported unit input"):
        compute_passage_id("work_a", "MSA_EXPOSITORY", ["not_a_unit"])  # type: ignore[list-item]
