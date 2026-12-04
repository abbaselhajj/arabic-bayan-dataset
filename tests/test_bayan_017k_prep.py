import json
import unicodedata
import zipfile
from pathlib import Path

OUT_DIR = Path("/home/antigravity/bayan017k_work/output/BAYAN-017K")
V080_ZIP = Path("/home/antigravity/bayan017h_output/BAYAN-017H/BAYAN_internal_enriched_v0.8.0-rc1.zip")
INVISIBLE_CHARS = {"\u200c", "\u200d", "\u200e", "\u200f", "\ufeff", "\u00ad", "\u202a", "\u202b", "\u202c", "\u202d", "\u202e"}


def _load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_wave001_source_rights_resolution():
    results = _load_jsonl(OUT_DIR / "wave001_source_rights_resolution_results.jsonl")
    assert len(results) == 16

    status_counts = {}
    for row in results:
        st = row["resolution_status"]
        status_counts[st] = status_counts.get(st, 0) + 1

    assert status_counts["COMMERCIAL_ELIGIBILITY_INDEPENDENTLY_ESTABLISHED"] == 11
    assert status_counts["TEXTUAL_DISCREPANCY_CONFIRMED"] == 2
    assert status_counts["ORIGINAL_WORK_IDENTIFIED_EDITION_RIGHTS_UNRESOLVED"] == 1
    assert status_counts["SOURCE_INACCESSIBLE"] == 1
    assert status_counts["INSUFFICIENT_EVIDENCE"] == 1

    blockers = _load_jsonl(OUT_DIR / "remaining_source_rights_blockers.jsonl")
    assert len(blockers) == 5

    proposals = _load_jsonl(OUT_DIR / "source_identity_correction_proposals.jsonl")
    assert len(proposals) == 13

    evidence = _load_jsonl(OUT_DIR / "documentary_evidence_ledger.jsonl")
    assert len(evidence) >= 16


def test_track_b_pilot_disjointness_and_nfc():
    inv = _load_jsonl(OUT_DIR / "integrated_pilot_eligible_inventory.jsonl")
    manifest = _load_jsonl(OUT_DIR / "integrated_pilot_private_assignment_manifest.jsonl")
    assert len(inv) == 26
    assert len(manifest) == 26

    group_a = [r for r in manifest if r["assigned_group"] == "Group_A_Neon"]
    group_b = [r for r in manifest if r["assigned_group"] == "Group_B_Sol"]
    assert len(group_a) == 13
    assert len(group_b) == 13

    assert not ({r["passage_id"] for r in group_a} & {r["passage_id"] for r in group_b})

    report = json.loads((OUT_DIR / "integrated_pilot_validation_report.json").read_text(encoding="utf-8"))
    assert report["pilot_total_targets"] == 26
    assert report["overlap_with_v080_rc1_or_eval"] == 0
    assert report["stream_counts"] == {
        "SOURCE_SUPPORTED_RARE": 6,
        "NATURAL_AUTHENTIC": 12,
        "HARD_NEGATIVE_DIAGNOSTIC": 8,
    }

    if V080_ZIP.exists():
        with zipfile.ZipFile(V080_ZIP, "r") as z:
            excl_pids = set()
            for member in (
                "BAYAN_internal_enriched_v0.8.0-rc1/consolidated_primary_candidates.jsonl",
                "BAYAN_internal_enriched_v0.8.0-rc1/corrected_combined_evaluation_reservation.jsonl",
            ):
                if member in z.namelist():
                    for line in z.open(member):
                        if line.strip():
                            obj = json.loads(line)
                            for k in ("passage_id", "source_passage_id", "original_passage_id"):
                                if obj.get(k):
                                    excl_pids.add(obj[k])
            assert not ({r["passage_id"] for r in inv} & excl_pids)

    for row in inv:
        for u in row["units"]:
            txt = u["text_display"]
            assert unicodedata.normalize("NFC", txt) == txt
            assert not any(ch in INVISIBLE_CHARS for ch in txt)


def test_track_b_pilot_blinding_and_packages():
    for group_slug, expected_count in [("group_a", 13), ("group_b", 13)]:
        blind_zip = OUT_DIR / f"integrated_pilot_{group_slug}_blind.zip"
        reveal_zip = OUT_DIR / f"integrated_pilot_{group_slug}_evidence_reveal.zip"
        assert blind_zip.exists()
        assert reveal_zip.exists()

        with zipfile.ZipFile(blind_zip, "r") as zb:
            names = set(zb.namelist())
            blind_jsonl = f"pilot_{group_slug}_blind.jsonl"
            assert blind_jsonl in names
            assert "docs/task_f/INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md" in names
            assert "docs/task_f/example_level_source_research_contract.json" in names
            assert "docs/task_f/future_production_quality_gates.json" in names
            assert "docs/task_f/integrated_production_annotation_prompt.md" in names
            assert "src/bayan_dataset/compiler.py" in names
            assert "docs/schema/annotation_v21.schema.json" in names
            assert "docs/schema/passage_v21.schema.json" in names

            targets = [json.loads(line) for line in zb.open(blind_jsonl) if line.strip()]
            assert len(targets) == expected_count
            for t in targets:
                assert "scholarly_reveal" not in t

        with zipfile.ZipFile(reveal_zip, "r") as zr:
            rnames = set(zr.namelist())
            reveal_jsonl = f"pilot_{group_slug}_evidence_reveal.jsonl"
            assert reveal_jsonl in rnames
            reveals = [json.loads(line) for line in zr.open(reveal_jsonl) if line.strip()]
            assert len(reveals) == expected_count
