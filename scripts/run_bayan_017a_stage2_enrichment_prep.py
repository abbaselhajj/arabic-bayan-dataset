#!/usr/bin/env python3
"""BAYAN-017A Stages 3-6: Full-corpus enrichment prep, Task F recovery/prototype, and Wave 001 staging."""

from __future__ import annotations

from collections import Counter, defaultdict
import datetime as dt
import json
from pathlib import Path
import random
import re
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.compiler import SourceMetadataInput
from bayan_dataset.consolidation import load_jsonl, sha256_file, write_jsonl
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base, sanitize_display_text


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _extract_texts_from_candidate(cand: Dict[str, Any]) -> Dict[str, Any]:
    """Recover existing interpretation/gloss/evidence strings from a candidate dict."""
    field_notes: List[Dict[str, Any]] = []
    source_locators: List[str] = []
    for fe in cand.get("field_evidence", []):
        if fe.get("note"):
            field_notes.append({"field_path": fe["field_path"], "status": fe["status"], "note": fe["note"]})
        if fe.get("source_locator"):
            source_locators.append(fe["source_locator"])

    explanations_ar: List[str] = []
    concept_glosses: List[str] = []
    other_glosses: List[str] = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            if obj.get("explanation_ar"):
                explanations_ar.append(obj["explanation_ar"])
            if obj.get("concept_gloss_ar"):
                concept_glosses.append(obj["concept_gloss_ar"])
            for gk in ("gloss_ar", "implied_sifa_gloss_ar", "implied_mawsuf_gloss_ar", "proposition_gloss_ar", "interpretation_note_ar"):
                if obj.get(gk):
                    other_glosses.append(obj[gk])
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(cand.get("interpretations", []))
    raw_rn = cand.get("review_notes")
    if isinstance(raw_rn, list):
        review_notes = " | ".join(str(x).strip() for x in raw_rn if str(x).strip())
    else:
        review_notes = (raw_rn or "").strip()
    return {
        "field_notes": field_notes,
        "source_locators": source_locators,
        "review_notes": review_notes,
        "explanations_ar": explanations_ar,
        "concept_glosses": concept_glosses,
        "other_glosses": other_glosses,
    }


def _cand_pid(cand: Dict[str, Any]) -> str:
    units = [(u["unit_kind"], project_to_base(sanitize_display_text(u["text_display"]))[0]) for u in cand["units"]]
    return compute_passage_id(cand["source"]["doc_work_id"], cand["source"]["text_register"], units)


def main() -> int:
    v071_root = Path("/home/antigravity/bayan_017a_work/v071_unpacked/BAYAN_internal_research_v0.7.1")
    b016a_dl = Path("/home/antigravity/bayan_016b_work/downloads/bayan_016a")
    out_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-017A"
    task_f_docs = REPO_ROOT / "docs" / "task_f"
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Copy Task F docs/schemas to BAYAN-017A output folder
    for fname in (
        "interpretation_sidecar_schema.json",
        "interpretation_sidecar_guidelines.md",
        "task_f_export_contract.json",
        "task_f_export_specification.md",
        "task_f_evaluation_protocol.md",
        "enrichment_protocol.md",
    ):
        shutil.copy2(task_f_docs / fname, out_dir / fname)

    sidecar_schema = json.loads((task_f_docs / "interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    sidecar_validator = jsonschema.Draft202012Validator(sidecar_schema)

    # Load v0.7.1 authoritative tables
    cands = load_jsonl(v071_root / "consolidated_primary_candidates.jsonl")
    anns_by_id = {a["annotation_id"]: a for a in load_jsonl(v071_root / "annotations.jsonl")}
    quar_by_cid = {q["candidate_id"]: q for q in load_jsonl(v071_root / "quarantined.jsonl")}
    t1_by_cid = {r["candidate_id"]: r for r in load_jsonl(v071_root / "exports/task1_figurative_vs_literal.jsonl")}
    holdout_pids = {r["passage_id"] for r in load_jsonl(v071_root / "frozen_holdout_registry.jsonl")}
    dev_exp_pids = {r["passage_id"] for r in load_jsonl(b016a_dl / "development_expansion_reservation.jsonl")}
    scholarly_comp_by_cid = {
        r["candidate_id"]: r for r in load_jsonl(v071_root / "scholarly_annotation_comparison.jsonl")
    }

    inventory_rows: List[Dict[str, Any]] = []
    audit_rows: List[Dict[str, Any]] = []
    recovery_rows: List[Dict[str, Any]] = []
    progress_rows: List[Dict[str, Any]] = []
    readiness_rows: List[Dict[str, Any]] = []
    prototype_rows: List[Dict[str, Any]] = []

    ref_groups: Dict[str, Dict[str, Any]] = {}
    rec_counts = Counter()

    for cand in cands:
        cid = cand["candidate_id"]
        pid = _cand_pid(cand)
        aid = cand.get("annotation_id") or f"ann_{pid}_{cand['target_unit_id']}"
        t_uid = cand["target_unit_id"]
        target_unit = next(u for u in cand["units"] if u["unit_id"] == t_uid)
        src = cand["source"]
        doc_work_id = src["doc_work_id"]

        t1_row = t1_by_cid.get(cid)
        split = t1_row["proposed_split"] if t1_row else "quarantined"
        is_protected = (pid in holdout_pids) or (split in ("dev", "test_provisional")) or (pid in dev_exp_pids)
        protection_stream = "EVALUATION_MAINTENANCE_STREAM" if is_protected else "ORDINARY_ENRICHMENT_STREAM"

        rec = _extract_texts_from_candidate(cand)
        has_field_notes = len(rec["field_notes"]) > 0
        has_review_notes = bool(rec["review_notes"])
        has_glosses = bool(rec["concept_glosses"] or rec["other_glosses"])
        has_expl = bool(rec["explanations_ar"])
        has_locators = len(rec["source_locators"]) > 0

        if has_field_notes:
            rec_counts["with_field_evidence_notes"] += 1
        if has_review_notes:
            rec_counts["with_nonempty_review_notes"] += 1
        if has_glosses or has_expl:
            rec_counts["with_semantic_glosses_or_explanations"] += 1
        if rec["concept_glosses"]:
            rec_counts["with_concept_gloss_ar"] += 1
        if has_expl:
            rec_counts["with_explanation_ar"] += 1
        if has_locators:
            rec_counts["with_field_source_locators"] += 1

        completeness = "PARTIAL" if (has_glosses or has_expl or has_review_notes) else "ABSENT"
        ev_status = "PARTIALLY_SOURCE_SUPPORTED" if has_locators else ("ANNOTATOR_INFERRED" if (has_field_notes or has_glosses) else "UNVERIFIED")
        rev_status = "UNRESOLVED" if cid in quar_by_cid else "NOT_REVIEWED"

        # Automated audit hypotheses (never auto-modifying linguistic labels)
        flags: List[Dict[str, Any]] = []
        if cid in quar_by_cid:
            flags.append({"category": "LINGUISTIC_COMPLETENESS", "code": "QUARANTINED_CANDIDATE", "field_path": "review_status"})
        if not src.get("author_id"):
            flags.append({"category": "SOURCE_INTEGRITY", "code": "MISSING_AUTHOR_ID", "field_path": "source.author_id"})
        if not has_expl and not has_glosses:
            flags.append({"category": "INTERPRETATION_QUALITY", "code": "ABSENT_GENERAL_AND_RHETORICAL_EXPLANATION", "field_path": "interpretations"})
        if len(cand["units"]) == 1 and cand["source"]["text_register"] in ("CLASSICAL_POETRY", "MSA_LITERARY"):
            flags.append({"category": "SOURCE_INTEGRITY", "code": "SINGLE_UNIT_CONTEXT_LIMITATION", "field_path": "units"})

        # Priority
        if cid in quar_by_cid:
            priority = "HIGH_QUARANTINED"
        elif any(
            a["frame"]["frame_type"] in ("MAJAZ_MURSAL", "MAJAZ_AQLI")
            for it in cand.get("interpretations", [])
            for loc in it.get("loci", [])
            for a in loc.get("analyses", [])
        ):
            priority = "HIGH_RARE_FAMILY"
        elif flags:
            priority = "MEDIUM_FLAGGED"
        else:
            priority = "STANDARD_CONTROL"

        inventory_rows.append({
            "candidate_id": cid,
            "annotation_id": aid,
            "passage_id": pid,
            "target_unit_id": t_uid,
            "exact_text": target_unit["text_display"],
            "source_identity": {"doc_work_id": doc_work_id, "author_id": src.get("author_id"), "split_cluster_id": src["split_cluster_id"]},
            "original_acquisition_stream": src["stream_pool"],
            "original_annotator": "Wave007_Neon" if "016C" in cid else ("Wave007_Sol" if "016D" in cid else "Historical_BAYAN"),
            "existing_review_status": cand["review_status"],
            "experimental_partition": split,
            "protection_status": protection_stream,
            "prior_linguistic_review_history": "QUARANTINED" if cid in quar_by_cid else "COMPILED_DRAFT",
            "available_scholarly_evidence": cid in scholarly_comp_by_cid or has_locators,
            "existing_interpretation_material": has_glosses or has_expl or has_review_notes,
            "interpretation_completeness": completeness,
            "potential_source_integrity_problems": [f["code"] for f in flags if f["category"] == "SOURCE_INTEGRITY"],
            "context_limitations": "SINGLE_UNIT_NO_COTEXT" if len(cand["units"]) == 1 else "MULTI_UNIT_COTEXT_PRESENT",
            "enrichment_priority": priority,
            "assigned_review_batch": None,
            "enrichment_completion_status": "PENDING_ENRICHMENT",
            "outstanding_review_requirements": ["INDEPENDENT_STAGE1_INTERPRETATION", "SCHOLARLY_SEARCH", "TASK_F_SIDECAR"],
        })

        if flags:
            audit_rows.append({"candidate_id": cid, "passage_id": pid, "flags": flags})

        recovery_rows.append({
            "candidate_id": cid,
            "annotation_id": aid,
            "passage_id": pid,
            "completeness": completeness,
            "evidence_status": ev_status,
            "review_status": rev_status,
            "recovered_material": rec,
        })

        progress_rows.append({
            "candidate_id": cid,
            "enrichment_status": "PENDING_ENRICHMENT",
            "task_f_completeness": completeness,
            "task_f_evidence": ev_status,
            "task_f_review": rev_status,
            "task_f_training_eligible": False,
        })

        readiness_rows.append({
            "candidate_id": cid,
            "passage_id": pid,
            "completeness": completeness,
            "evidence": ev_status,
            "review": rev_status,
            "task_f_training_eligible": False,
        })

        # Scholarly reference grouping
        if doc_work_id not in ref_groups:
            ref_groups[doc_work_id] = {
                "doc_work_id": doc_work_id,
                "author_id": src.get("author_id"),
                "text_register": src["text_register"],
                "source_provenance_sample": src["source_provenance"],
                "license_spdx": src["license_spdx"],
                "retrieval_status": "LOCAL_CACHE_OR_PROVENANCE_AVAILABLE",
                "candidate_ids": [],
            }
        ref_groups[doc_work_id]["candidate_ids"].append(cid)

        # Structural prototype (first 10 candidates with recovered material, clearly marked incomplete)
        if len(prototype_rows) < 10 and (has_glosses or has_expl):
            proto = {
                "sidecar_schema_version": "bayan-source-grounded-interpretation/v1",
                "candidate_id": cid,
                "annotation_id": aid,
                "passage_id": pid,
                "target_unit_id": t_uid,
                "annotation_revision": "v0.7.1-draft",
                "dataset_version": "BAYAN_internal_research_v0.7.1",
                "passage_interpretation": {
                    "general_meaning_ar": None,
                    "contextual_meaning_ar": None,
                    "difficult_vocabulary": [],
                    "relevant_grammatical_structure_ar": None,
                    "verified_original_context": None,
                    "contextual_limitations": "Pending Stage 1 independent analysis",
                    "literal_vs_figurative_reasoning_ar": rec["review_notes"] or None,
                    "overall_rhetorical_interpretation_ar": None,
                },
                "locus_interpretations": [],
                "evidence_provenance": [
                    {
                        "evidence_scope": "recovered_draft_notes",
                        "evidence_status": "ANNOTATOR_INFERRED",
                        "work": doc_work_id,
                        "author": src.get("author_id"),
                        "edition": None,
                        "locator": rec["source_locators"][0] if rec["source_locators"] else None,
                        "url": None,
                        "source_supported_claim_ar": None,
                        "annotator_inference_ar": rec["explanations_ar"][0] if rec["explanations_ar"] else (rec["concept_glosses"][0] if rec["concept_glosses"] else None),
                        "competing_interpretation_ar": None,
                        "verification_outcome": "PENDING_INDEPENDENT_VERIFICATION",
                        "rights_limitations": src["license_spdx"],
                    }
                ],
                "search_activity": [],
                "readiness_status": {
                    "completeness": completeness,
                    "evidence": ev_status,
                    "review": rev_status,
                    "task_f_training_eligible": False,
                },
            }
            errs = list(sidecar_validator.iter_errors(proto))
            assert not errs, f"Prototype schema error for {cid}: {errs}"
            prototype_rows.append(proto)

    # Stage 100-target enrichment wave 001 (ONLY from ORDINARY_ENRICHMENT_STREAM!)
    ordinary_inv = [r for r in inventory_rows if r["protection_status"] == "ORDINARY_ENRICHMENT_STREAM"]
    cands_by_id = {c["candidate_id"]: c for c in cands}
    audit_by_id = {a["candidate_id"]: a for a in audit_rows}
    rec_by_id = {r["candidate_id"]: r for r in recovery_rows}

    rng = random.Random(20261204)
    by_prio: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in ordinary_inv:
        by_prio[r["enrichment_priority"]].append(r)
    for k in by_prio:
        rng.shuffle(by_prio[k])

    wave_selected: List[Dict[str, Any]] = []
    for prio, quota in [("HIGH_QUARANTINED", 20), ("HIGH_RARE_FAMILY", 30), ("MEDIUM_FLAGGED", 30), ("STANDARD_CONTROL", 20)]:
        wave_selected.extend(by_prio[prio][:quota])
    if len(wave_selected) < 100:
        seen = {r["candidate_id"] for r in wave_selected}
        for r in ordinary_inv:
            if r["candidate_id"] not in seen:
                wave_selected.append(r)
                seen.add(r["candidate_id"])
                if len(wave_selected) >= 100:
                    break

    rng.shuffle(wave_selected)
    # Group A (Neon): pkg_01 (25), pkg_02 (25); Group B (GPT-6.2 Sol): pkg_03 (25), pkg_04 (25)
    pkgs = {
        "group_a_pkg_01": wave_selected[0:25],
        "group_a_pkg_02": wave_selected[25:50],
        "group_b_pkg_03": wave_selected[50:75],
        "group_b_pkg_04": wave_selected[75:100],
    }

    assign_manifest: List[Dict[str, Any]] = []
    blind_files: List[Path] = []
    comp_files: List[Path] = []

    counter = 1
    for pkg_key, rows in pkgs.items():
        grp = "Group_A_Neon" if "group_a" in pkg_key else "Group_B_Sol"
        b_name = f"enrichment_{pkg_key.replace('pkg_', 'blind_pkg_')}.jsonl"
        c_name = f"enrichment_{pkg_key.replace('pkg_', 'comparison_pkg_')}.jsonl"
        b_rows: List[Dict[str, Any]] = []
        c_rows: List[Dict[str, Any]] = []
        for inv_r in rows:
            cid = inv_r["candidate_id"]
            cand = cands_by_id[cid]
            opaque_id = f"enr_w001_{counter:03d}"
            counter += 1
            inv_r["assigned_review_batch"] = f"enrichment_wave_001::{pkg_key}"

            src_clean = dict(cand["source"])
            src_clean["page_locators"] = ["unspecified"]
            SourceMetadataInput.model_validate(src_clean)

            b_rows.append({
                "enrichment_target_id": opaque_id,
                "passage_id": inv_r["passage_id"],
                "target_unit_id": inv_r["target_unit_id"],
                "units": cand["units"],
                "source": src_clean,
                "text_register": src_clean["text_register"],
            })
            c_rows.append({
                "enrichment_target_id": opaque_id,
                "candidate_id": cid,
                "passage_id": inv_r["passage_id"],
                "original_candidate": cand,
                "recovered_material": rec_by_id[cid],
                "audit_findings": audit_by_id.get(cid, {"flags": []})["flags"],
                "scholarly_comparison": scholarly_comp_by_cid.get(cid),
            })
            assign_manifest.append({
                "enrichment_target_id": opaque_id,
                "candidate_id": cid,
                "passage_id": inv_r["passage_id"],
                "assigned_group": grp,
                "package": pkg_key,
                "priority": inv_r["enrichment_priority"],
            })

        bp = out_dir / b_name
        cp = out_dir / c_name
        write_jsonl(bp, b_rows)
        write_jsonl(cp, c_rows)
        blind_files.append(bp)
        comp_files.append(cp)

    # Write full-corpus files
    write_jsonl(out_dir / "full_corpus_enrichment_inventory.jsonl", inventory_rows)
    write_jsonl(out_dir / "automated_enrichment_audit.jsonl", audit_rows)
    write_jsonl(out_dir / "scholarly_reference_retrieval_manifest.jsonl", list(ref_groups.values()))
    write_jsonl(out_dir / "existing_interpretation_recovery_inventory.jsonl", recovery_rows)
    write_json(out_dir / "existing_interpretation_coverage_report.json", {
        "dataset_version": "BAYAN_internal_research_v0.7.1",
        "total_candidates": len(cands),
        "recovered_counts": dict(rec_counts),
    })
    write_jsonl(out_dir / "enrichment_progress_ledger.jsonl", progress_rows)
    write_jsonl(out_dir / "task_f_readiness_inventory.jsonl", readiness_rows)
    write_jsonl(out_dir / "task_f_structural_prototype.jsonl", prototype_rows)
    write_jsonl(out_dir / "private_enrichment_assignment_manifest.jsonl", assign_manifest)

    # Build Wave 001 Blind ZIP & Comparison ZIP
    infra_files = [
        ("pyproject.toml", REPO_ROOT / "pyproject.toml"),
        ("docs/annotation_compiler.md", REPO_ROOT / "docs/annotation_compiler.md"),
        ("lexicons/frozen_urfiyya_lexicon.json", REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json"),
        ("scripts/compile_candidates.py", REPO_ROOT / "scripts/compile_candidates.py"),
        ("src/bayan_dataset/__init__.py", REPO_ROOT / "src/bayan_dataset/__init__.py"),
        ("src/bayan_dataset/schema.py", REPO_ROOT / "src/bayan_dataset/schema.py"),
        ("src/bayan_dataset/compiler.py", REPO_ROOT / "src/bayan_dataset/compiler.py"),
        ("src/bayan_dataset/projection.py", REPO_ROOT / "src/bayan_dataset/projection.py"),
        ("src/bayan_dataset/identity.py", REPO_ROOT / "src/bayan_dataset/identity.py"),
        ("src/bayan_dataset/store_validator.py", REPO_ROOT / "src/bayan_dataset/store_validator.py"),
        ("docs/task_f/interpretation_sidecar_schema.json", task_f_docs / "interpretation_sidecar_schema.json"),
        ("docs/task_f/enrichment_protocol.md", task_f_docs / "enrichment_protocol.md"),
    ]
    blind_sha = {arc: sha256_file(p) for arc, p in infra_files}
    for bf in blind_files:
        blind_sha[bf.name] = sha256_file(bf)
    sha_tmp = out_dir / "wave_001_sha256.json"
    write_json(sha_tmp, blind_sha)

    blind_zip = out_dir / "enrichment_wave_001_blind_inputs.zip"
    with zipfile.ZipFile(blind_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arc, src_p in infra_files:
            zf.write(src_p, arcname=arc)
        for bf in blind_files:
            zf.write(bf, arcname=bf.name)
        zf.write(sha_tmp, arcname="infrastructure_and_package_sha256.json")
    sha_tmp.unlink()

    comp_zip = out_dir / "enrichment_wave_001_comparison_inputs.zip"
    with zipfile.ZipFile(comp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for cf in comp_files:
            zf.write(cf, arcname=cf.name)

    enr_val = {
        "task": "BAYAN-017A",
        "generated_utc": now_utc,
        "total_primary_candidates": len(inventory_rows),
        "protected_eval_maintenance_count": sum(1 for r in inventory_rows if r["protection_status"] == "EVALUATION_MAINTENANCE_STREAM"),
        "ordinary_enrichment_pool_count": len(ordinary_inv),
        "wave_001_staged_count": len(wave_selected),
        "wave_001_blind_zip_sha256": sha256_file(blind_zip),
        "wave_001_comparison_zip_sha256": sha256_file(comp_zip),
        "recovered_counts": dict(rec_counts),
        "task_f_prototypes_validated": len(prototype_rows),
    }
    write_json(out_dir / "enrichment_validation_report.json", enr_val)
    write_json(out_dir / "continuation_checkpoint.json", {
        "task": "BAYAN-017A",
        "checkpoint_utc": now_utc,
        "v071_zip": "BAYAN_internal_research_v0.7.1.zip",
        "wave_001_blind_zip": "enrichment_wave_001_blind_inputs.zip",
        "wave_001_comparison_zip": "enrichment_wave_001_comparison_inputs.zip",
        "next_step": "Execute Stage 1 blind enrichment and Stage 2 comparison on Wave 001 (100 targets) using Group A (Neon) and Group B (GPT-6.2 Sol).",
    })
    (out_dir / "README.md").write_text(
        "# BAYAN-017A — Comprehensive Corpus Enrichment, Task F & v0.7.1 Repair\n\n"
        f"- Engineering Checkpoint: `BAYAN_internal_research_v0.7.1.zip` (103 dev-expansion targets isolated from train)\n"
        f"- Full-Corpus Inventory: {len(inventory_rows)} primary candidates ({len(ordinary_inv)} ordinary + {len(inventory_rows)-len(ordinary_inv)} eval-maintenance)\n"
        f"- Wave 001 Staged: {len(wave_selected)} targets (Group A Neon: 50, Group B Sol: 50) in separate blind & comparison ZIPs\n",
        encoding="utf-8",
    )
    print(json.dumps(enr_val, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
