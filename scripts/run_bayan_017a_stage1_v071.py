#!/usr/bin/env python3
"""BAYAN-017A Stage 1 & 2: Bounded v0.7.1 Engineering Repair & Complete Family/Subtype Inventory."""

from __future__ import annotations

from collections import Counter
import datetime as dt
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Set

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import (
    load_jsonl,
    run_incremental_consolidation,
    sha256_file,
    write_jsonl,
)


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def compute_complete_family_subtype_inventory(v071_root: Path) -> Dict[str, Any]:
    passages = {p["passage_id"]: p for p in load_jsonl(v071_root / "passages.jsonl")}
    annotations = load_jsonl(v071_root / "annotations.jsonl")
    quarantined = load_jsonl(v071_root / "quarantined.jsonl")

    primary_families: Counter[str] = Counter()
    alt_families: Counter[str] = Counter()
    subtype_dims: Dict[str, Counter[str]] = {
        "tashbih_scope": Counter(),
        "tashbih_pairing_topology": Counter(),
        "tashbih_adat_pos": Counter(),
        "istiara_mention_mode": Counter(),
        "istiara_locus_morphology": Counter(),
        "majaz_mursal_alaqa": Counter(),
        "majaz_aqli_isnad_alaqa": Counter(),
        "kinaya_target_kind": Counter(),
        "kinaya_inference_tier": Counter(),
    }
    realizations: Counter[str] = Counter()
    hard_negatives: Counter[str] = Counter()
    registers: Counter[str] = Counter()
    sources: Counter[str] = Counter()
    multi_locus_targets = 0
    context_dependent_loci = 0
    figurative_targets = 0
    literal_negative_targets = 0
    primary_loci_total = 0

    def walk_realizations(obj: Any) -> None:
        if isinstance(obj, dict):
            if "realization" in obj and isinstance(obj["realization"], str):
                realizations[obj["realization"]] += 1
            for v in obj.values():
                walk_realizations(v)
        elif isinstance(obj, list):
            for item in obj:
                walk_realizations(item)

    def record_frame_dims(frame: Dict[str, Any]) -> None:
        ft = frame["frame_type"]
        if ft == "TASHBIH":
            subtype_dims["tashbih_scope"][frame["scope"]] += 1
            subtype_dims["tashbih_pairing_topology"][frame.get("pairing_topology", "SINGLE")] += 1
            if frame.get("adat_pos"):
                subtype_dims["tashbih_adat_pos"][frame["adat_pos"]] += 1
        elif ft == "ISTIARA":
            subtype_dims["istiara_mention_mode"][frame["mention_mode"]] += 1
            subtype_dims["istiara_locus_morphology"][frame["locus_morphology"]] += 1
        elif ft == "MAJAZ_MURSAL":
            subtype_dims["majaz_mursal_alaqa"][frame["alaqa"]] += 1
        elif ft == "MAJAZ_AQLI":
            subtype_dims["majaz_aqli_isnad_alaqa"][frame["isnad_alaqa"]] += 1
        elif ft == "KINAYA":
            subtype_dims["kinaya_target_kind"][frame["target"]["target_kind"]] += 1
            if frame.get("inference_tier"):
                subtype_dims["kinaya_inference_tier"][frame["inference_tier"]] += 1

    for ann in annotations:
        p = passages[ann["passage_id"]]
        registers[p["text_register"]] += 1
        sources[p["doc_work_id"]] += 1
        for hnc in ann.get("hard_negative_cues", []):
            hard_negatives[hnc["trap_type"]] += 1

        prim_it = ann["interpretations"][0]
        loci = prim_it.get("loci", [])
        if loci:
            figurative_targets += 1
        else:
            literal_negative_targets += 1
        if len(loci) > 1:
            multi_locus_targets += 1

        for loc in loci:
            primary_loci_total += 1
            if loc["context_sufficiency"] == "CONTEXT_DEPENDENT":
                context_dependent_loci += 1
            for a in loc["analyses"]:
                ft = a["frame"]["frame_type"]
                if a["rank"] == 1:
                    primary_families[ft] += 1
                    record_frame_dims(a["frame"])
                    walk_realizations(a["frame"])
                else:
                    alt_families[ft] += 1

        for it in ann["interpretations"][1:]:
            for loc in it.get("loci", []):
                for a in loc["analyses"]:
                    alt_families[a["frame"]["frame_type"]] += 1

    unresolved_reasons: Counter[str] = Counter()
    for q in quarantined:
        for r in q.get("reasons", []):
            unresolved_reasons[r[:100]] += 1

    return {
        "dataset_version": "BAYAN_internal_research_v0.7.1",
        "compiled_annotations": len(annotations),
        "compiled_passages": len(passages),
        "quarantined_candidates": len(quarantined),
        "figurative_targets": figurative_targets,
        "literal_negative_targets": literal_negative_targets,
        "primary_loci_total": primary_loci_total,
        "multi_locus_targets": multi_locus_targets,
        "context_dependent_primary_loci": context_dependent_loci,
        "primary_families": dict(primary_families),
        "alternative_families": dict(alt_families),
        "subtype_dimensions": {k: dict(v) for k, v in subtype_dims.items()},
        "component_realizations": dict(realizations),
        "hard_negative_categories": dict(hard_negatives),
        "registers": dict(registers),
        "top_sources": dict(sources.most_common(30)),
        "quarantined_reason_summary": dict(unresolved_reasons.most_common(15)),
    }


def main() -> int:
    b016e_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-016E"
    v07_zip = b016e_dir / "BAYAN_internal_research_v0.7.zip"
    v07_root = Path("/home/antigravity/bayan_016e_work/v07_unpacked/BAYAN_internal_research_v0.7")
    b016a_dl = Path("/home/antigravity/bayan_016b_work/downloads/bayan_016a")
    out_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-017A"
    out_dir.mkdir(parents=True, exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Compute protected passage sets
    holdout_pids = {r["passage_id"] for r in load_jsonl(v07_root / "frozen_holdout_registry.jsonl")}
    v061_dir = Path("/home/antigravity/bayan_016b_work/bayan_v061/BAYAN_internal_research_v0.6.1")
    v061_t1 = load_jsonl(v061_dir / "exports/task1_figurative_vs_literal.jsonl")
    v061_dev_pids = {r["passage_id"] for r in v061_t1 if r["proposed_split"] == "dev"}

    # Exact v0.5 74-target dev set (from v0.6.1 fixed_development_comparison_manifest / dev split)
    dev_exp_rows = load_jsonl(b016a_dl / "development_expansion_reservation.jsonl")
    mig = load_jsonl(b016e_dir / "source_context_identity_migration_ledger.jsonl")
    old_to_new_pid = {r["old_passage_id"]: r["new_passage_id"] for r in mig if "old_passage_id" in r}
    dev_exp_pids = {old_to_new_pid.get(r["passage_id"], r["passage_id"]) for r in dev_exp_rows}

    all_dev_pids = v061_dev_pids | dev_exp_pids

    # 2. Rebuild v0.7.1 with corrected frozen_dev_passage_ids
    work_dir = Path("/home/antigravity/bayan_017a_work/_v071_work")
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    inc_res = run_incremental_consolidation(
        base_archive_path=v07_zip,
        new_candidate_batches=[],
        new_candidate_records=[],
        out_dir=work_dir,
        lexicon_path=REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools/reviewer/bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.7.1",
        task_label="BAYAN-017A",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_combined_eval": v07_root / "corrected_combined_evaluation_reservation.jsonl",
        },
        isolate_holdout_from_cv=True,
        extra_snapshot_files=[],
        build_reviewer_snapshot=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=all_dev_pids,
        carry_forward_archival_files=True,
    )

    v071_zip = out_dir / "BAYAN_internal_research_v0.7.1.zip"
    shutil.copy2(work_dir / "BAYAN_internal_research_v0.7.1.zip", v071_zip)
    v071_extract = Path("/home/antigravity/bayan_017a_work/v071_unpacked")
    if v071_extract.exists():
        shutil.rmtree(v071_extract)
    shutil.unpack_archive(str(v071_zip), str(v071_extract))
    v071_root = v071_extract / "BAYAN_internal_research_v0.7.1"

    # 3. Verify actual exported task rows obey reservation policy
    t1_v071 = load_jsonl(v071_root / "exports/task1_figurative_vs_literal.jsonl")
    split_counts = Counter(r["proposed_split"] for r in t1_v071)
    dev_exp_in_train = [r["candidate_id"] for r in t1_v071 if r["passage_id"] in dev_exp_pids and r["proposed_split"] == "train"]
    dev_exp_in_dev = [r["candidate_id"] for r in t1_v071 if r["passage_id"] in dev_exp_pids and r["proposed_split"] == "dev"]
    holdout_drift = [r["passage_id"] for r in t1_v071 if r["passage_id"] in holdout_pids and r["proposed_split"] != "test_provisional"]

    assert len(dev_exp_in_train) == 0, f"Dev expansion leaked into train: {dev_exp_in_train}"
    assert len(holdout_drift) == 0, f"Holdout drift: {holdout_drift}"

    # 4. Complete family & subtype inventory + coverage gap report
    fam_inv = compute_complete_family_subtype_inventory(v071_root)
    write_json(out_dir / "complete_family_subtype_inventory.json", fam_inv)
    write_json(out_dir / "complete_coverage_gap_report.json", {
        "dataset_version": "BAYAN_internal_research_v0.7.1",
        "generated_utc": now_utc,
        "total_compiled_annotations": fam_inv["compiled_annotations"],
        "primary_families": fam_inv["primary_families"],
        "registers": fam_inv["registers"],
        "quarantined_candidates": fam_inv["quarantined_candidates"],
        "underrepresented_families": [k for k, v in fam_inv["primary_families"].items() if v < 150],
    })

    write_json(out_dir / "fixed_development_comparison_manifest.json", {
        "protocol": "FIXED_HISTORICAL_DEV_COMPARISON",
        "v061_dev_passage_count": len(v061_dev_pids),
        "v071_preserved_historical_dev_count": sum(1 for r in t1_v071 if r["passage_id"] in v061_dev_pids and r["proposed_split"] == "dev"),
        "historical_holdout_count": len(holdout_pids),
    })
    write_json(out_dir / "expanded_development_manifest.json", {
        "protocol": "BAYAN_017A_CORRECTED_DEVELOPMENT_EXPANSION",
        "total_reserved_targets": len(dev_exp_rows),
        "natural_sample_targets": sum(1 for r in dev_exp_rows if r["dev_subset"] == "natural_sample"),
        "challenge_scholarly_targets": sum(1 for r in dev_exp_rows if r["dev_subset"] == "challenge_scholarly"),
        "compiled_in_dev_split": len(dev_exp_in_dev),
        "quarantined_in_reserved": len(dev_exp_rows) - len(dev_exp_in_dev),
        "leaked_into_train_split": len(dev_exp_in_train),
    })
    write_json(out_dir / "corrected_experimental_split_validation.json", {
        "dataset_version": "BAYAN_internal_research_v0.7.1",
        "split_counts": dict(split_counts),
        "dev_exp_in_train_count": len(dev_exp_in_train),
        "dev_exp_in_dev_count": len(dev_exp_in_dev),
        "holdout_drift_count": len(holdout_drift),
    })
    repair_val = {
        "task": "BAYAN-017A",
        "dataset_version": "BAYAN_internal_research_v0.7.1",
        "generated_utc": now_utc,
        "v071_zip_sha256": sha256_file(v071_zip),
        "split_counts": dict(split_counts),
        "dev_exp_in_train": len(dev_exp_in_train),
        "dev_exp_in_dev": len(dev_exp_in_dev),
        "primary_families": fam_inv["primary_families"],
    }
    write_json(out_dir / "engineering_repair_validation.json", repair_val)
    print(json.dumps(repair_val, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
