"""Unicode NFC sanitization, hamza/madda preservation, and span projection tests."""

import unicodedata
import pytest
from pydantic import ValidationError

from bayan_dataset import (
    HemistichSpans,
    PassageUnit,
    project_span_to_display,
    project_to_base,
    sanitize_display_text,
)


def test_nfd_hamzas_and_maddas_are_never_stripped():
    sample_nfc = "أَنْشَبَتِ آللَّهُ إِيمَانٌ يُؤْمِنُ بِيئَةٌ"
    sample_nfd = unicodedata.normalize("NFD", sample_nfc)
    assert "\u0654" in sample_nfd  # Hamza above
    assert "\u0653" in sample_nfd  # Madda above
    assert "\u0655" in sample_nfd  # Hamza below

    base_from_nfd, clusters = project_to_base(sample_nfd)
    assert base_from_nfd == "أنشبت آلله إيمان يؤمن بيئة"
    assert len(clusters) == len(base_from_nfd)


def test_combining_hamza_blocked_by_quranic_mark_still_composes():
    # U+06DC (Quranic small high seen, CCC=230) before U+0654 (hamza above, CCC=230)
    tricky = "ا\u06dc\u0654ن"
    base, clusters = project_to_base(tricky)
    assert base == "أن"
    assert len(clusters) == 2


def test_sanitize_display_text_strips_invisible_bidi_and_zw_chars():
    dirty = "\ufeffأَنْشَبَتِ\u200f المَنِيَّةُ\u200c\u202b أَظْفَارَهَا\u2069"
    clean_disp = sanitize_display_text(dirty)
    assert clean_disp == "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا"
    assert clean_disp == unicodedata.normalize("NFC", clean_disp)
    assert project_to_base(dirty)[0] == "أنشبت المنية أظفارها"


def test_sanitize_display_text_normalizes_non_breaking_and_narrow_spaces():
    # NBSP (\u00a0), NNBSP (\u202f), and Thin Space (\u2009) -> regular ASCII " " before NFC
    raw = unicodedata.normalize(
        "NFD", "أَنْشَبَتِ\u00a0المَنِيَّةُ\u202fأَظْفَارَهَا\u2009سَرِيعًا"
    )
    clean_disp = sanitize_display_text(raw)
    assert clean_disp == "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا سَرِيعًا"
    assert "\u00a0" not in clean_disp
    assert "\u202f" not in clean_disp
    assert "\u2009" not in clean_disp
    base, _ = project_to_base(clean_disp)
    assert base == "أنشبت المنية أظفارها سريعا"


def test_tatweel_dagger_alef_and_alef_wasla_projection():
    # Tatweel (\u0640) and dagger alef (\u0670) stripped; Alef Wasla (\u0671) -> bare Alef (\u0627)
    display = "بِـسْمِ ٱللهِ الرَّحْمٰنِ"
    base, clusters = project_to_base(display)
    assert base == "بسم الله الرحمن"
    assert len(clusters) == len(base)
    # Verify monotonic contiguous cluster coverage
    for (s0, e0), (s1, e1) in zip(clusters, clusters[1:]):
        assert 0 <= s0 < e0 <= s1 < e1 <= len(display)


def test_project_span_to_display_subwords_and_bounds():
    display = "أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا"
    base, _ = project_to_base(display)
    assert base == "أنشبت المنية أظفارها"

    # Subword stem "أظفار" [13:18] and enclitic "ها" [18:20]
    s_stem, e_stem, disp_stem = project_span_to_display(13, 18, display)
    s_enc, e_enc, disp_enc = project_span_to_display(18, 20, display)
    assert disp_stem == "أَظْفَارَ"
    assert disp_enc == "هَا"
    assert e_stem == s_enc
    assert display[s_stem:e_enc] == "أَظْفَارَهَا"

    with pytest.raises(ValueError, match="out of bounds"):
        project_span_to_display(5, 5, display)
    with pytest.raises(ValueError, match="out of bounds"):
        project_span_to_display(-1, 3, display)
    with pytest.raises(ValueError, match="out of bounds"):
        project_span_to_display(0, len(base) + 1, display)


def test_reject_hamza_corrupted_text_base_or_dirty_display_in_passage_unit():
    # 1. Hamza-stripped text_base ("انشبت" instead of "أنشبت") MUST fail
    with pytest.raises(ValidationError, match="text_base mismatch"):
        PassageUnit(
            unit_id="u0",
            unit_index=0,
            unit_kind="PROSE_SENTENCE",
            text_display="أَنْشَبَتِ المَنِيَّةُ أَظْفَارَهَا",
            text_base="انشبت المنية اظفارها",
        )

    # 2. Un-sanitized invisible chars in stored text_display MUST fail
    with pytest.raises(ValidationError, match="invisible formatting characters"):
        PassageUnit(
            unit_id="u0",
            unit_index=0,
            unit_kind="PROSE_SENTENCE",
            text_display="أَنْشَبَتِ\u200f المَنِيَّةُ",
            text_base="أنشبت المنية",
        )

    # 3. Unnormalized NFD in stored text_display MUST fail
    with pytest.raises(ValidationError, match="NFC-normalized"):
        PassageUnit(
            unit_id="u0",
            unit_index=0,
            unit_kind="PROSE_SENTENCE",
            text_display=unicodedata.normalize("NFD", "أَنْشَبَتِ"),
            text_base="أنشبت",
        )


def test_hemistich_spans_validation_on_passage_unit():
    d = "كَأَنَّ قُلُوبَ الطَّيْرِ رَطْبًا وَيَابِسًا لَدَى وَكْرِهَا العُنَّابُ وَالحَشَفُ البَالِي"
    b, _ = project_to_base(d)

    # Valid poetic bayt with hemistich_spans
    unit = PassageUnit(
        unit_id="u0",
        unit_index=0,
        unit_kind="POETIC_BAYT",
        text_display=d,
        text_base=b,
        hemistich_spans=HemistichSpans(sadr=(0, 26), ajuz=(27, 57)),
    )
    assert unit.text_base[unit.hemistich_spans.sadr[0] : unit.hemistich_spans.sadr[1]] == (
        "كأن قلوب الطير رطبا ويابسا"
    )

    # Invalid on PROSE_SENTENCE
    with pytest.raises(ValidationError, match="POETIC_BAYT"):
        PassageUnit(
            unit_id="u0",
            unit_index=0,
            unit_kind="PROSE_SENTENCE",
            text_display=d,
            text_base=b,
            hemistich_spans=HemistichSpans(sadr=(0, 26), ajuz=(27, 57)),
        )

    # Invalid hemistich ordering or out-of-bounds ajuz
    with pytest.raises(ValidationError, match="Invalid hemistich spans"):
        HemistichSpans(sadr=(20, 30), ajuz=(25, 40))

    with pytest.raises(ValidationError, match="exceeds text_base length"):
        PassageUnit(
            unit_id="u0",
            unit_index=0,
            unit_kind="POETIC_BAYT",
            text_display=d,
            text_base=b,
            hemistich_spans=HemistichSpans(sadr=(0, 26), ajuz=(27, 99)),
        )
