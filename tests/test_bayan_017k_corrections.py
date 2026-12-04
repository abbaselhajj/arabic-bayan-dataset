import json
import unicodedata
from pathlib import Path

V2_OUT_DIR = Path("/home/antigravity/bayan017k_work/output/BAYAN-017K_v2")


def _load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def test_v2_retained_and_held_counts():
    inv = _load_jsonl(V2_OUT_DIR / "integrated_pilot_eligible_inventory_v2.jsonl")
    man = _load_jsonl(V2_OUT_DIR / "integrated_pilot_private_assignment_manifest_v2.jsonl")
    held = _load_jsonl(V2_OUT_DIR / "held_pilot_targets.jsonl")
    mappings = _load_jsonl(V2_OUT_DIR / "passage_id_migration_mapping_v2.jsonl")

    assert len(inv) == 21
    assert len(man) == 21
    assert len(held) == 5
    assert {h["pilot_target_id"] for h in held} == {
        "plt_tb_009",
        "plt_tb_015",
        "plt_tb_017",
        "plt_tb_021",
        "plt_tb_023",
    }
    assert len(mappings) == 21
    assert sum(1 for m in mappings if m["recomputed"]) == 5
    assert all(m["v080_rc1_and_eval_overlap"] is False for m in mappings)


def test_v2_poetic_unit_kind_and_wikinews_spdx():
    inv = _load_jsonl(V2_OUT_DIR / "integrated_pilot_eligible_inventory_v2.jsonl")
    for r in inv:
        if r["source"]["text_register"] == "CLASSICAL_POETRY":
            for u in r["units"]:
                assert u["unit_kind"] == "POETIC_BAYT"
                assert " *** " in u["text_display"]
        if "Wikinews-CC-BY-2.5" in r["source"].get("source_provenance", ""):
            assert r["source"]["license_spdx"] == "CC-BY-2.5"
            assert r["source"].get("attribution_required") is True
        for u in r["units"]:
            assert unicodedata.normalize("NFC", u["text_display"]) == u["text_display"]


def test_v2_stage1_blinding_utf8_folders_and_separate_reveal():
    for folder_name, jsonl_name, expected_n in [
        ("group_a_neon_blind", "pilot_group_a_blind_v2.jsonl", 12),
        ("group_b_sol_blind", "pilot_group_b_blind_v2.jsonl", 9),
    ]:
        gdir = V2_OUT_DIR / folder_name
        assert gdir.is_dir()
        assert (gdir / "README_STAGE1_BLIND.md").is_file()
        assert (gdir / "INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md").is_file()
        assert (gdir / "compiler.py").is_file()
        assert (gdir / "annotation_v21.schema.json").is_file()
        assert not any("reveal" in p.name for p in gdir.iterdir())

        rows = _load_jsonl(gdir / jsonl_name)
        assert len(rows) == expected_n
        for r in rows:
            assert r["blinding_stage"] == "STAGE_1_INDEPENDENT_BLIND"
            assert "scholarly_reveal" not in r
            assert "pilot_stream" not in r
            sc = r["source_context"]
            assert "stream_pool" not in sc
            assert "dalail_alijaz" not in json.dumps(sc, ensure_ascii=False)

    rev_dir = V2_OUT_DIR / "evidence_reveal_separate"
    assert len(_load_jsonl(rev_dir / "pilot_group_a_evidence_reveal_v2.jsonl")) == 12
    assert len(_load_jsonl(rev_dir / "pilot_group_b_evidence_reveal_v2.jsonl")) == 9

    hindawi = _load_jsonl(V2_OUT_DIR / "hindawi_jawahir_rights_resolutions_record.jsonl")
    assert len(hindawi) == 11
    assert all(h["edition_evidence_reusable"] and h["target_specific_verification_required"] for h in hindawi)
