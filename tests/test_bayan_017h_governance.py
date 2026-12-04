"""Regression tests for BAYAN-017H cumulative enrichment governance and Wave 002 staging."""

from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import zipfile

import jsonschema
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.enrichment_consolidation import (  # noqa: E402
    RHETORICAL_LEAK_RE,
    _scrub_source_for_stage1_blind,
    is_eligible_for_canonical_integration,
)

OUT_017H = Path("/home/antigravity/bayan017h_output/BAYAN-017H")
V071_ZIP = Path("/home/antigravity/bayan017g_work/inputs/017A/BAYAN_internal_research_v0.7.1.zip")
INV_017A = Path("/home/antigravity/bayan017g_work/inputs/017A/full_corpus_enrichment_inventory.jsonl")
G_DIR = Path("/home/antigravity/bayan017g_work/BAYAN-017G")


def _load_jsonl(path: Path):
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def test_canonical_integration_gate_rejects_unresolved_and_holds():
    assert is_eligible_for_canonical_integration(
        {"review_status": "NEEDS_REVIEW", "unresolved_fields": [], "field_evidence": []},
        "ACCEPTED_ENRICHED_ANALYSIS",
    )
    assert not is_eligible_for_canonical_integration(
        {"review_status": "UNRESOLVED", "unresolved_fields": [], "field_evidence": []},
        "ADJUDICATED_CORRECTED_ANALYSIS",
    )
    assert not is_eligible_for_canonical_integration(
        {"review_status": "NEEDS_REVIEW", "unresolved_fields": ["source.license_tier"], "field_evidence": []},
        "RIGHTS_OR_PROVENANCE_HOLD",
    )
    assert not is_eligible_for_canonical_integration(
        {"review_status": "NEEDS_REVIEW", "unresolved_fields": [], "field_evidence": [{"status": "OUT_OF_SCHEMA"}]},
        "GENUINE_SCHEMA_LIMITATION",
    )


def test_stage1_blind_source_scrubber_redacts_rhetorical_terms():
    src = {
        "doc_work_id": "disc_014y_f8e2058e77",
        "author_id": "auth_x",
        "split_cluster_id": "cl_x",
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "license_tier": "COMMERCIAL_CORE",
        "license_spdx": "Public-Domain",
        "source_provenance": "بنية المجاز المرسل والعقلي في شعر العزازي",
        "page_locators": ["p. 12"],
        "text_register": "CLASSICAL_POETRY",
        "maqam_note_ar": "ملاحظة كاشفة",
    }
    clean, redacted = _scrub_source_for_stage1_blind(src)
    assert redacted is True
    assert clean["page_locators"] == ["unspecified"]
    assert clean["maqam_note_ar"] is None
    assert not RHETORICAL_LEAK_RE.search(clean["source_provenance"])


@pytest.mark.skipif(not (OUT_017H / "cumulative_snapshot_manifest.json").is_file(), reason="017H staging outputs not present")
def test_cumulative_snapshot_identity_archival_and_reviewer_compatibility():
    rc1_zip = OUT_017H / "BAYAN_internal_enriched_v0.8.0-rc1.zip"
    assert rc1_zip.is_file()
    assert V071_ZIP.is_file()

    with zipfile.ZipFile(V071_ZIP, "r") as z0, zipfile.ZipFile(rc1_zip, "r") as z1:
        f0 = {n.split("/", 1)[1] for n in z0.namelist() if "/" in n and not n.endswith("/")}
        f1 = {n.split("/", 1)[1] for n in z1.namelist() if "/" in n and not n.endswith("/")}
        assert not (f0 - f1), f"Missing archival files from v0.7.1: {sorted(f0 - f1)}"

        prim0 = [json.loads(l) for l in z0.read("BAYAN_internal_research_v0.7.1/consolidated_primary_candidates.jsonl").decode("utf-8").splitlines() if l.strip()]
        prim1 = [json.loads(l) for l in z1.read("BAYAN_internal_enriched_v0.8.0-rc1/consolidated_primary_candidates.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert len(prim0) == 1684
        assert len(prim1) == 1684
        assert [c["candidate_id"] for c in prim0] == [c["candidate_id"] for c in prim1]

        indep0 = [json.loads(l) for l in z0.read("BAYAN_internal_research_v0.7.1/independent_evaluation_candidates.jsonl").decode("utf-8").splitlines() if l.strip()]
        indep1 = [json.loads(l) for l in z1.read("BAYAN_internal_enriched_v0.8.0-rc1/independent_evaluation_candidates.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert len(indep0) == 50 and indep0 == indep1

        # Verify reviewer HTML preserved untouched without embedded dataset content
        rev_html = z1.read("BAYAN_internal_enriched_v0.8.0-rc1/bayan_bgrg_reviewer.html").decode("utf-8")
        assert "passages.jsonl" in rev_html and "annotations.jsonl" in rev_html
        assert "cand_b010d_psg_raw_cls" not in rev_html

        # Verify all 100 Task F sidecars preserved & valid
        sidecars = [json.loads(l) for l in z1.read("BAYAN_internal_enriched_v0.8.0-rc1/interpretation_sidecars_wave001.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert len(sidecars) == 100
        schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
        for sc in sidecars:
            jsonschema.validate(instance=sc, schema=schema)

        # Verify 6-representation lineage
        lineages = [json.loads(l) for l in z1.read("BAYAN_internal_enriched_v0.8.0-rc1/enrichment_lineages_wave001.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert len(lineages) == 100
        assert sum(1 for r in lineages if r["integrated_into_v080_rc1"]) == 68


@pytest.mark.skipif(not (OUT_017H / "task_specific_eligibility_manifest.jsonl").is_file(), reason="017H manifests not present")
def test_task_eligibility_and_frozen_evaluation_isolation():
    elig = _load_jsonl(OUT_017H / "task_specific_eligibility_manifest.jsonl")
    reg = _load_jsonl(OUT_017H / "full_corpus_enrichment_registry.jsonl")
    assert len(elig) == 1684
    assert len(reg) == 1684

    eval_rows = [r for r in elig if r["protection_status"] == "EVALUATION_MAINTENANCE_STREAM"]
    assert len(eval_rows) == 290
    for r in eval_rows:
        assert r["tasks_1_to_5_training_eligible"] is False
        assert r["task_f_training_eligible"] is False

    # Questioned Wave 001 originals must never be retained as training eligible
    questioned = [r for r in elig if r["original_called_into_question"]]
    assert len(questioned) == 32
    for r in questioned:
        assert r["tasks_1_to_5_training_eligible"] is False
        assert r["task_f_training_eligible"] is False

    # Registry accounting: 100 Wave 001 + 100 Wave 002 + 1094 NOT_STARTED + 290 EVAL = 1684
    w1 = [r for r in reg if r["enrichment_wave"] == "Wave_001"]
    w2 = [r for r in reg if r["enrichment_wave"] == "Wave_002_Staged"]
    ns = [r for r in reg if r["enrichment_state"] == "NOT_STARTED"]
    ev = [r for r in reg if r["enrichment_state"] == "EVALUATION_MAINTENANCE_PROTECTED"]
    assert len(w1) == 100
    assert len(w2) == 100
    assert len(ns) == 1194
    assert len(ev) == 290

    # Verify eligible_only exports exclude all 290 eval and all 32 questioned Wave 001 targets
    elig_set = {r["candidate_id"] for r in elig if r["tasks_1_to_5_training_eligible"]}
    with zipfile.ZipFile(OUT_017H / "BAYAN_internal_enriched_v0.8.0-rc1.zip", "r") as z1:
        t1_elig = [json.loads(l) for l in z1.read("BAYAN_internal_enriched_v0.8.0-rc1/exports/eligible_only/task1_figurative_vs_literal.jsonl").decode("utf-8").splitlines() if l.strip()]
        assert all(r["candidate_id"] in elig_set for r in t1_elig)
        assert all(r["proposed_split"] == "train" for r in t1_elig)


@pytest.mark.skipif(not (OUT_017H / "wave002_private_assignment_manifest.jsonl").is_file(), reason="Wave 002 staging not present")
def test_wave002_staging_independence_and_blinding():
    w2_man = _load_jsonl(OUT_017H / "wave002_private_assignment_manifest.jsonl")
    assert len(w2_man) == 100
    assert len({r["candidate_id"] for r in w2_man}) == 100

    # No overlap with Wave 001 or protected evaluation stream
    w1_cids = {r["candidate_id"] for r in _load_jsonl(G_DIR / "canonical_identity_mapping.jsonl")}
    inv_by_cid = {r["candidate_id"]: r for r in _load_jsonl(INV_017A)}
    for r in w2_man:
        cid = r["candidate_id"]
        assert cid not in w1_cids
        assert inv_by_cid[cid]["protection_status"] == "ORDINARY_ENRICHMENT_STREAM"
        # No Wave007 self-assignment
        if r["original_annotator"] == "Wave007_Neon":
            assert r["assigned_group"] == "Group_B_Sol"
        if r["original_annotator"] == "Wave007_Sol":
            assert r["assigned_group"] == "Group_A_Neon"

    # Verify Stage 1 Blind ZIPs contain self-contained schemas/appendix and zero rhetorical leaks
    for zname, expected_pkgs in [
        ("BAYAN_Wave002_Group_A_Stage1_Blind.zip", ["wave002_group_a_blind_pkg_01.jsonl", "wave002_group_a_blind_pkg_02.jsonl"]),
        ("BAYAN_Wave002_Group_B_Stage1_Blind.zip", ["wave002_group_b_blind_pkg_03.jsonl", "wave002_group_b_blind_pkg_04.jsonl"]),
    ]:
        zp = OUT_017H / zname
        assert zp.is_file()
        with zipfile.ZipFile(zp, "r") as zf:
            names = set(zf.namelist())
            assert "docs/task_f/ADJUDICATION_AND_CONVERSION_APPENDIX.md" in names
            assert "docs/task_f/ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md" in names
            assert "docs/task_f/INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md" in names
            assert "docs/task_f/example_level_source_research_contract.json" in names
            assert "docs/task_f/future_production_quality_gates.json" in names
            assert "docs/task_f/integrated_production_annotation_prompt.md" in names
            assert "src/bayan_dataset/compiler.py" in names
            for pkg in expected_pkgs:
                assert pkg in names
                rows = [json.loads(l) for l in zf.read(pkg).decode("utf-8").splitlines() if l.strip()]
                assert len(rows) == 25
                for row in rows:
                    assert "interpretations" not in row
                    assert "candidate_id" not in row
                    assert not RHETORICAL_LEAK_RE.search(row["source"].get("source_provenance") or "")
                    assert row["source"]["page_locators"] == ["unspecified"]
                    assert row["source"]["maqam_note_ar"] is None


@pytest.mark.skipif(not (OUT_017H / "wave001_remaining_blocker_inventory.jsonl").is_file(), reason="017H closure outputs not present")
def test_wave001_closure_and_human_observation_preserved():
    blockers = _load_jsonl(OUT_017H / "wave001_remaining_blocker_inventory.jsonl")
    assert len(blockers) == 45
    b_by_tid = {r["enrichment_target_id"]: r for r in blockers}
    assert b_by_tid["enr_w001_015"]["assigned_specialist"] == "Sol"
    assert b_by_tid["enr_w001_033"]["assigned_specialist"] == "Neon"
    schema_flagged = sorted(tid for tid, r in b_by_tid.items() if r["overlap_flags"]["genuine_schema_limitation"])
    assert schema_flagged == ["enr_w001_005", "enr_w001_052", "enr_w001_071", "enr_w001_077", "enr_w001_087", "enr_w001_095"]


def test_governance_extension_contracts_reconciled_with_schema_and_compiler():
    from typing import get_args
    from bayan_dataset.compiler import EvidenceStatus

    task_f = REPO_ROOT / "docs" / "task_f"
    sidecar_schema = json.loads((task_f / "interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    src_contract = json.loads((task_f / "example_level_source_research_contract.json").read_text(encoding="utf-8"))
    gates = json.loads((task_f / "future_production_quality_gates.json").read_text(encoding="utf-8"))

    # Mandatory example-level source research contract checks
    assert src_contract["mandatory_scope"]["required_for_every_newly_produced_target"] is True
    assert src_contract["mandatory_scope"]["restricted_to_disputed_or_difficult_only"] is False
    assert src_contract["search_execution_rules"]["forbid_fabricating_scholarly_support"] is True
    assert src_contract["search_execution_rules"]["require_preexisting_published_rhetorical_classification"] is False

    # Evidentiary taxonomy must align 1:1 with interpretation_sidecar_schema.json & compiler.EvidenceStatus
    sidecar_ev_enums = set(sidecar_schema["properties"]["evidence_provenance"]["items"]["properties"]["evidence_status"]["enum"])
    tax = src_contract["evidentiary_distinction_taxonomy"]
    assert set(tax.keys()) == sidecar_ev_enums
    compiler_ev_enums = set(get_args(EvidenceStatus))
    for entry in tax.values():
        assert entry["maps_to_compiler_evidence_status"] in compiler_ev_enums

    # Future production quality gates checks
    assert gates["tracks"]["Track_B_Integrated_Source_Grounded_Production"]["defer_task_f_or_source_research_allowed"] is False
    assert gates["tracks"]["Track_B_Integrated_Source_Grounded_Production"]["must_enter_canonical_only_after_passing_gates"] is True
    gate_ids = [g["gate_id"] for g in gates["mandatory_gates"]]
    assert len(gate_ids) == 9
    assert (task_f / "INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md").is_file()
    assert (task_f / "integrated_production_annotation_prompt.md").is_file()

