"""Unit tests for BAYAN-014P scholarly example isolation and context inference."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from acquire_bayan_014p import infer_rhetorical_context, isolate_verse_from_dalail  # noqa: E402


def test_isolate_verse_from_dalail_stops_before_commentary():
    raw = "وصدر أراح الليل عازب همه تضاعف فيه الحزن من كل جانب وذلك أنه أراد الاستعارة"
    verse = isolate_verse_from_dalail(raw)
    assert verse == "وصدر أراح الليل عازب همه تضاعف فيه الحزن من كل جانب"


def test_infer_rhetorical_context_detects_explicit_scholarly_terms():
    fam, sub, ev = infer_rhetorical_context("فصل في المجاز العقلي وإسناد الفعل إلى الزمان", "من سره زمن ساءته أزمان")
    assert fam == "MAJAZ_AQLI"
    assert sub == "ZAMANIYYA"
    assert ev == "SCHOLARLY_EXPLICIT"

    fam2, sub2, ev2 = infer_rhetorical_context("ومن أمثلة المجاز المرسل في القرية والمحل", "واسأل القرية")
    assert fam2 == "MAJAZ_MURSAL"
    assert sub2 == "MAHALLIYYA"
    assert ev2 == "SCHOLARLY_EXPLICIT"
