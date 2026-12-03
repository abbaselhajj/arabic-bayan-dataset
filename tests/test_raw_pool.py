"""Tests for Phase-2 raw passage pool (`data/raw_pool/passages_raw.jsonl`) and harvester guards."""

import json
import sys
from pathlib import Path

from bayan_dataset import PassageRecord
from tests.conftest import REPO_ROOT

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import harvest_raw_pool as harvester  # noqa: E402


def test_raw_pool_jsonl_validates_strictly_commercial_core():
    raw_path = REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl"
    assert raw_path.is_file(), f"Missing raw pool file: {raw_path}"

    lines = [ln for ln in raw_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 150

    pre_batch03_stores = [
        REPO_ROOT / rel
        for rel in (
            "data/samples/passages.jsonl",
            "data/pilot_50/passages.jsonl",
            "data/wild_batch_01/passages.jsonl",
            "data/wild_batch_02/passages.jsonl",
        )
    ]
    existing_bases = harvester.load_existing_base_texts(store_paths=pre_batch03_stores)
    assert "data/gold_batch_03/passages.jsonl" in harvester.EXISTING_STORE_REL_PATHS
    records = [PassageRecord.model_validate(json.loads(ln)) for ln in lines]
    seen_ids = set()
    pd_count = 0
    ccby_count = 0

    for rec in records:
        assert rec.license_tier == "COMMERCIAL_CORE"
        assert rec.passage_id not in seen_ids
        seen_ids.add(rec.passage_id)
        assert 1 <= len(rec.units) <= 3
        assert "1816" not in rec.source_provenance

        for u in rec.units:
            assert len(u.text_display) <= 250
            assert u.text_base not in existing_bases, (
                f"Duplicate unit text_base vs annotated stores in {rec.passage_id}/{u.unit_id}"
            )
            if u.unit_kind == "POETIC_BAYT":
                assert u.hemistich_spans is not None

        if rec.license_spdx == "Public-Domain":
            pd_count += 1
            assert "ar.wikisource.org/wiki/" in rec.source_provenance
            assert "revid=" in rec.source_provenance
            assert rec.text_register in ("CLASSICAL_PROSE", "CLASSICAL_POETRY")
        elif rec.license_spdx == "CC-BY-4.0":
            ccby_count += 1
            assert "DOAJ-CC-BY-4.0" in rec.source_provenance
            assert "https://" in rec.source_provenance or "http://" in rec.source_provenance
            assert rec.text_register in ("MSA_EXPOSITORY", "MSA_JOURNALISTIC")
        else:
            raise AssertionError(f"Unexpected license_spdx in raw pool: {rec.license_spdx}")

    assert pd_count == 100
    assert ccby_count == 50


def test_doaj_license_guard_rejects_nc_nd_sa_and_non_arabic():
    # Pure CC BY 4.0 Arabic journal -> True
    valid_jb = {
        "language": ["AR", "EN"],
        "license": [
            {
                "type": "CC BY",
                "BY": True,
                "NC": False,
                "ND": False,
                "SA": False,
                "url": "https://creativecommons.org/licenses/by/4.0/",
            }
        ],
    }
    ok, url = harvester.is_strictly_cc_by_40_journal(valid_jb)
    assert ok is True
    assert "by/4.0" in url

    # Reject CC BY-NC, CC BY-SA, CC BY-ND, or non-Arabic journals
    for bad_lic in (
        {"type": "CC BY-NC", "BY": True, "NC": True, "ND": False, "SA": False, "url": "https://creativecommons.org/licenses/by-nc/4.0/"},
        {"type": "CC BY-SA", "BY": True, "NC": False, "ND": False, "SA": True, "url": "https://creativecommons.org/licenses/by-sa/4.0/"},
        {"type": "CC BY-ND", "BY": True, "NC": False, "ND": True, "SA": False, "url": "https://creativecommons.org/licenses/by-nd/4.0/"},
        {"type": "CC BY", "BY": True, "NC": False, "ND": False, "SA": False, "url": "https://creativecommons.org/licenses/by-nc/4.0/"},
    ):
        ok_bad, _ = harvester.is_strictly_cc_by_40_journal(
            {"language": ["AR"], "license": [bad_lic]}
        )
        assert ok_bad is False

    ok_non_ar, _ = harvester.is_strictly_cc_by_40_journal(
        {"language": ["EN"], "license": valid_jb["license"]}
    )
    assert ok_non_ar is False


def test_clean_fusha_unit_rejects_dialect_latin_and_pdf_letter_splits():
    assert harvester.is_clean_fusha_unit(
        "تسهم السياسات الاقتصادية الرشيدة في تعزيز الاستقرار المالي و التنمية المستدامة."
    )
    assert not harvester.has_broken_pdf_letter_splits(
        "تسهم السياسات الاقتصادية الرشيدة في تعزيز الاستقرار المالي و التنمية المستدامة."
    )
    # Dialectal marker ("عشان" / "اللي") rejected
    assert not harvester.is_clean_fusha_unit(
        "الناس اللي بتشتغل عشان تحقق مكاسب سريعة في السوق المحلي النهارده."
    )
    # Embedded Latin tokens rejected
    assert not harvester.is_clean_fusha_unit(
        "اعتمدت الدراسة على نموذج Statistical Regression في تحليل البيانات المالية."
    )
    # Broken PDF single-letter splits ("الإس ا رئيلي", "نفر ق") rejected
    assert harvester.has_broken_pdf_letter_splits(
        "تعتبر قضية الأسرى داخل سجون الاحتلال الإس ا رئيلي قضية إنسانية بامتياز."
    )
    assert harvester.has_broken_pdf_letter_splits(
        "فيجب أن نفر ق بين هذا وذاك في التحليل المنهجي الدقيق."
    )
    assert not harvester.is_clean_fusha_unit(
        "تعتبر قضية الأسرى داخل سجون الاحتلال الإس ا رئيلي قضية إنسانية بامتياز."
    )
    assert not harvester.is_clean_fusha_unit(
        "فيجب أن نفر ق بين هذا وذاك في التحليل المنهجي الدقيق."
    )

    # Confirm zero broken PDF splits exist anywhere in data/raw_pool/passages_raw.jsonl
    raw_path = REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl"
    for ln in raw_path.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        rec = PassageRecord.model_validate(json.loads(ln))
        for u in rec.units:
            assert not harvester.has_broken_pdf_letter_splits(u.text_display), (
                f"Broken PDF split found in {rec.passage_id}/{u.unit_id}: {u.text_display}"
            )

