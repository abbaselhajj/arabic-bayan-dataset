"""Focused regression tests for BAYAN-008D Arabic Bayan BGRG Reviewer."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys
import threading
import urllib.request

from playwright.sync_api import sync_playwright
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.compiler import compile_candidates  # noqa: E402
import launch_reviewer  # noqa: E402


ORIGINAL_HTML = REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer_original.html"
UPGRADED_HTML = REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html"

EXPECTED_ORIGINAL_SIZE = 403687
EXPECTED_ORIGINAL_SHA256 = "bd90fff9a31001631b11ee1d31118e53bd8abd62a893807e6a51debb780e1b63"


def test_original_snapshot_immutable() -> None:
    assert ORIGINAL_HTML.exists()
    raw = ORIGINAL_HTML.read_bytes()
    assert len(raw) == EXPECTED_ORIGINAL_SIZE
    assert hashlib.sha256(raw).hexdigest() == EXPECTED_ORIGINAL_SHA256


def test_upgraded_reviewer_offline_and_clean_labels() -> None:
    text = UPGRADED_HTML.read_text(encoding="utf-8")
    # Zero runtime CDN dependencies
    assert "cdn.tailwindcss.com" not in text
    assert "fonts.googleapis.com" not in text
    assert "fonts.gstatic.com" not in text
    assert not re.search(r'<script[^>]+src=["\']https?://', text)
    assert not re.search(r'<link[^>]+href=["\']https?://', text)

    # Zero stale Batch 04 / embedded presets
    assert "EMBEDDED_PRESETS" not in text
    assert "gold04" not in text
    assert "ChatGPT 6.2" not in text

    # Fixed Arabic label: no علم البديع confusion
    assert "ابتكار بديعي جديد" not in text
    assert "ابتكار بياني جديد" in text

    # Never equate structural validity with scientific correctness
    assert "التدقيق الآلي سليم" not in text
    assert "لا يغني عن التحكيم العلمي" in text


def test_launcher_http_endpoints() -> None:
    server = launch_reviewer.build_server(host="127.0.0.1", port=0, default_store="gold_batch_03")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "مُراجِع مدونة البيان العربي" in html

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/config") as resp:
            cfg = json.loads(resp.read().decode("utf-8"))
            assert cfg["default_store"] == "gold_batch_03"
            store_names = {s["name"] for s in cfg["stores"]}
            assert {"samples", "pilot_50", "wild_batch_01", "wild_batch_02", "gold_batch_03"} <= store_names

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/store/gold_batch_03") as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            assert payload["origin"] == "repo:data/gold_batch_03"
            assert len(payload["passages"]) == 25
            assert len(payload["annotations"]) == 26
    finally:
        server.shutdown()
        server.server_close()


def test_browser_repo_store_and_display_highlight() -> None:
    server = launch_reviewer.build_server(host="127.0.0.1", port=0, default_store="gold_batch_03")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.wait_for_selector("#recordList .rec-item")

            origin_badge = page.locator("#datasetOriginBadge").inner_text()
            assert "repo:data/gold_batch_03" in origin_badge

            detail_text = page.locator("#detailPanel").inner_text()
            assert "بدون ملف أدلة جانبي" in detail_text
            assert "لا يغني عن التحكيم العلمي" in detail_text

            # Click a slice chip and switch to vocalized text_display mode
            first_chip = page.locator(".hl-trigger").first
            first_chip.click()
            page.locator('button.mode-btn[data-mode="display"]').click()
            assert page.locator("#detailPanel mark").count() >= 1

            # Structured review decision + field note
            page.locator('button.decision-btn[data-decision="ACCEPT"]').click()
            page.fill("#fieldNotePathInput", "frame.qarina")
            page.fill("#fieldNoteTextInput", "قرينة واضحة")
            page.click("#addFieldNoteBtn")
            assert "frame.qarina" in page.locator("#detailPanel").inner_text()

            assert console_errors == []
            assert page_errors == []
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_browser_compiler_outputs_nullable_kinaya_quarantine_and_xss(tmp_path: Path) -> None:
    candidates = [
        {
            "input_schema_version": "bayan-review-candidate/v1",
            "candidate_id": "cand_kinaya_nullable",
            "annotation_id": "ann_kinaya_nullable_u0",
            "review_status": "APPROVED",
            "source": {
                "doc_work_id": "jawahir_al_balagha",
                "author_id": "<script>window.__xss=1</script>أحمد الهاشمي",
                "split_cluster_id": "cl_jawahir_test",
                "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
                "license_tier": "COMMERCIAL_CORE",
                "license_spdx": "Public-Domain",
                "source_provenance": "Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf",
                "page_locators": ["p.295"],
                "text_register": "CLASSICAL_PROSE",
            },
            "units": [
                {
                    "unit_id": "u0",
                    "unit_kind": "PROSE_SENTENCE",
                    "text_display": "فلانٌ نَؤُومُ الضُّحَى",
                }
            ],
            "target_unit_id": "u0",
            "interpretations": [
                {
                    "interpretation_rank": 1,
                    "loci": [
                        {
                            "locus_id": "loc_1",
                            "locus_selectors": [{"text": "نؤوم الضحى", "granularity": "PHRASE"}],
                            "context_sufficiency": "SELF_CONTAINED",
                            "analyses": [
                                {
                                    "rank": 1,
                                    "frame": {
                                        "frame_type": "KINAYA",
                                        "makni_bihi_surface": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [{"text": "نؤوم الضحى", "granularity": "PHRASE"}],
                                        },
                                        "target": {
                                            "target_kind": "SIFA",
                                            "implied_sifa_gloss_ar": "النعمة والترف والخدمة",
                                            "mawsuf_bearer": {
                                                "realization": "SURFACE",
                                                "extent_selectors": [{"text": "فلان", "granularity": "WORD"}],
                                            },
                                        },
                                        "inference_tier": None,
                                        "qarina": None,
                                    },
                                }
                            ],
                        }
                    ],
                }
            ],
            "field_evidence": [
                {
                    "field_path": "interpretations[0].loci[0].analyses[0].frame",
                    "status": "SOURCE_EXPLICIT",
                    "source_locator": "p.295",
                    "note": "كناية عن الترف والنعمة",
                }
            ],
        },
        {
            "input_schema_version": "bayan-review-candidate/v1",
            "candidate_id": "cand_quarantined_incomplete",
            "review_status": "APPROVED",
            "source": {
                "doc_work_id": "jawahir_al_balagha",
                "split_cluster_id": "cl_jawahir_test",
                "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
                "license_tier": "COMMERCIAL_CORE",
                "license_spdx": "Public-Domain",
                "source_provenance": "Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf",
                "page_locators": ["p.200"],
                "text_register": "CLASSICAL_PROSE",
            },
            "units": [
                {
                    "unit_id": "u0",
                    "unit_kind": "PROSE_SENTENCE",
                    "text_display": "رَأَيْتُ أَسَداً",
                }
            ],
            "target_unit_id": "u0",
            "interpretations": [
                {
                    "interpretation_rank": 1,
                    "loci": [
                        {
                            "locus_id": "loc_1",
                            "locus_selectors": [{"text": "أسدا", "granularity": "WORD"}],
                            "context_sufficiency": "SELF_CONTAINED",
                            "analyses": [
                                {
                                    "rank": 1,
                                    "frame": {
                                        "frame_type": "ISTIARA",
                                        "mention_mode": "TASRIHIYYA",
                                        "locus_morphology": "ISM_JAMID_ASLIYYA",
                                        "lafz_mustaar": {
                                            "realization": "SURFACE",
                                            "extent_selectors": [{"text": "أسدا", "granularity": "WORD"}],
                                        },
                                    },
                                }
                            ],
                        }
                    ],
                }
            ],
        },
    ]
    res = compile_candidates(candidates)
    assert len(res["passages"]) == 1
    assert len(res["annotations"]) == 1
    assert len(res["quarantined"]) == 1

    p_path = tmp_path / "passages.jsonl"
    a_path = tmp_path / "annotations.jsonl"
    s_path = tmp_path / "evidence_sidecars.jsonl"
    q_path = tmp_path / "quarantined.jsonl"
    p_path.write_text("\n".join(json.dumps(x.model_dump(mode="json", exclude_none=True), ensure_ascii=False) for x in res["passages"]) + "\n", encoding="utf-8")
    a_path.write_text("\n".join(json.dumps(x.model_dump(mode="json", exclude_none=True), ensure_ascii=False) for x in res["annotations"]) + "\n", encoding="utf-8")
    s_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in res["sidecars"]) + "\n", encoding="utf-8")
    q_path.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in res["quarantined"]) + "\n", encoding="utf-8")

    server = launch_reviewer.build_server(
        host="127.0.0.1",
        port=0,
        passages_path=p_path,
        annotations_path=a_path,
        sidecars_path=s_path,
        quarantined_path=q_path,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.wait_for_selector("#recordList .rec-item")

            # XSS payload must be escaped, never executed
            assert page.evaluate("window.__xss") is None

            detail_text = page.locator("#detailPanel").inner_text()
            assert "✓ صالح بنيوياً" in detail_text
            assert "bayan-compiler/1.0.0" in detail_text
            assert "كناية عن الترف والنعمة" in detail_text
            assert "غير محدد (null)" in detail_text

            # Switch to quarantined record
            page.select_option("#frameFilter", "QUARANTINED")
            page.wait_for_timeout(100)
            q_detail = page.locator("#detailPanel").inner_text()
            assert "cand_quarantined_incomplete" in q_detail
            assert "QUARANTINED" in q_detail

            browser.close()
    finally:
        server.shutdown()
        server.server_close()
