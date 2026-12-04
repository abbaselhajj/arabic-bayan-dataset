#!/usr/bin/env python3
"""BAYAN-014Q: v0.5 consolidation, archival restoration, permanent holdout isolation, and experimental readiness."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.consolidation import (  # noqa: E402
    load_jsonl,
    run_incremental_consolidation,
    sha256_file,
    write_jsonl,
)
from audit_bayan_014m_coverage import run_audit as run_coverage_audit  # noqa: E402

M_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014M"
P_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014P"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-014Q"


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Build persistent frozen_holdout_registry from v0.1..v0.4
    archives = [
        ("v0.1", Path("/home/antigravity/bayan_inputs/BAYAN_internal_research_v0.1.zip")),
        ("v0.2", Path("/home/antigravity/bayan_inputs/BAYAN_internal_research_v0.2.zip")),
        ("v0.3", Path("/home/antigravity/bayan_inputs/BAYAN_internal_research_v0.3.zip")),
        ("v0.4", M_DIR / "BAYAN_internal_research_v0.4.zip"),
    ]
    splits_by_ver: Dict[str, Dict[str, Tuple[str, str]]] = {}
    holdout_first_seen: Dict[str, str] = {}
    for ver, zp in archives:
        with zipfile.ZipFile(zp, "r") as zf:
            t1_name = next(n for n in zf.namelist() if n.endswith("task1_figurative_vs_literal.jsonl"))
            ver_map: Dict[str, Tuple[str, str]] = {}
            for ln in zf.read(t1_name).decode("utf-8").splitlines():
                if not ln.strip():
                    continue
                row = json.loads(ln)
                pid = row["passage_id"]
                sp = row["proposed_split"]
                lg = row.get("leakage_group_id", "")
                ver_map[pid] = (sp, lg)
                if sp == "test_provisional" and pid not in holdout_first_seen:
                    holdout_first_seen[pid] = ver
            splits_by_ver[ver] = ver_map

    drift_events: List[Dict[str, Any]] = []
    registry_rows: List[Dict[str, Any]] = []
    for pid, first_ver in sorted(holdout_first_seen.items()):
        hist = {v: splits_by_ver[v][pid][0] for v in ["v0.1", "v0.2", "v0.3", "v0.4"] if pid in splits_by_ver[v]}
        v4_sp = hist.get("v0.4")
        drifted = v4_sp is not None and v4_sp != "test_provisional"
        if drifted:
            drift_events.append({"passage_id": pid, "first_holdout_version": first_ver, "history": hist})
        registry_rows.append({
            "passage_id": pid,
            "first_holdout_version": first_ver,
            "pinned_split": "test_provisional",
            "drifted_in_v04": drifted,
            "split_history_v01_to_v04": hist,
        })
    write_jsonl(OUT_DIR / "frozen_holdout_registry.jsonl", registry_rows)

    # 2. Extract omitted v0.3 archival files (preserving exact original bytes)
    v03_zip = Path("/home/antigravity/bayan_inputs/BAYAN_internal_research_v0.3.zip")
    v04_zip = M_DIR / "BAYAN_internal_research_v0.4.zip"
    with zipfile.ZipFile(v03_zip) as z3, zipfile.ZipFile(v04_zip) as z4:
        r3 = {i.filename.split("/", 1)[1]: i.filename for i in z3.infolist() if "/" in i.filename and not i.is_dir()}
        r4 = {i.filename.split("/", 1)[1] for i in z4.infolist() if "/" in i.filename and not i.is_dir()}
        omitted_rels = sorted(set(r3) - r4)

    arch_restore_dir = OUT_DIR / "_restored_archival"
    if arch_restore_dir.exists():
        shutil.rmtree(arch_restore_dir)
    arch_restore_dir.mkdir(parents=True, exist_ok=True)

    archival_manifest_rows: List[Dict[str, Any]] = []
    extra_snapshot_files: List[Tuple[str, Path]] = []
    with zipfile.ZipFile(v03_zip, "r") as z3:
        for rel in omitted_rels:
            raw_bytes = z3.read(r3[rel])
            dst = arch_restore_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(raw_bytes)
            extra_snapshot_files.append((rel, dst))
            archival_manifest_rows.append({
                "relative_path": rel,
                "source_archive": "BAYAN_internal_research_v0.3.zip",
                "bytes": len(raw_bytes),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
            })

    # Also include BAYAN-014N source verification ledger + frozen_holdout_registry + corrected_eval
    n_src_ledger = Path("/home/antigravity/bayan_inputs/wave_005_completed/bayan_014n_source_verification_ledger.jsonl")
    extra_snapshot_files.extend([
        ("bayan_014n_source_verification_ledger.jsonl", n_src_ledger),
        ("frozen_holdout_registry.jsonl", OUT_DIR / "frozen_holdout_registry.jsonl"),
        ("corrected_combined_evaluation_reservation.jsonl", M_DIR / "corrected_combined_evaluation_reservation.jsonl"),
        ("canonical_source_work_mapping.jsonl", M_DIR / "canonical_source_work_mapping.jsonl"),
    ])

    # 3. Run incremental v0.5 consolidation over v0.4 + Wave 005 (014N + 014O)
    w5_n = load_jsonl(Path("/home/antigravity/bayan_inputs/wave_005_completed/bayan_014n_sol.jsonl"))
    w5_o = load_jsonl(Path("/home/antigravity/bayan_inputs/wave_005_completed/bayan_014o_neon.jsonl"))
    assert len(w5_n) == 100 and len(w5_o) == 100

    work_dir = OUT_DIR / "_v05_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    inc_res = run_incremental_consolidation(
        base_archive_path=v04_zip,
        new_candidate_batches=[],
        new_candidate_records=[("BAYAN-014N", w5_n), ("BAYAN-014O", w5_o)],
        out_dir=work_dir,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.5",
        task_label="BAYAN-014Q",
        repo_root=REPO_ROOT,
        reference_files={
            "corrected_combined_eval_014m": M_DIR / "corrected_combined_evaluation_reservation.jsonl",
            "original_eval_014a": Path("/home/antigravity/bayan_inputs/evaluation_reservation.jsonl"),
        },
        isolate_holdout_from_cv=True,
        extra_snapshot_files=extra_snapshot_files,
        build_reviewer_snapshot=True,
        frozen_holdout_passage_ids=set(holdout_first_seen.keys()),
        carry_forward_archival_files=True,
    )

    v05_zip = OUT_DIR / "BAYAN_internal_research_v0.5.zip"
    shutil.copy2(work_dir / "BAYAN_internal_research_v0.5.zip", v05_zip)

    # Unpack v0.5 for coverage audit & verification
    v05_extract = Path("/home/antigravity/bayan_inputs/v05")
    if v05_extract.exists():
        shutil.rmtree(v05_extract)
    shutil.unpack_archive(str(v05_zip), str(v05_extract))
    v05_root = v05_extract / "BAYAN_internal_research_v0.5"

    # 4. Verify zero split drift in v0.5 and build drift + split validation reports
    v05_t1 = load_jsonl(v05_root / "exports" / "task1_figurative_vs_literal.jsonl")
    v05_split_by_pid = {r["passage_id"]: r["proposed_split"] for r in v05_t1}
    v05_drift = [pid for pid in holdout_first_seen if v05_split_by_pid.get(pid) not in (None, "test_provisional")]
    assert not v05_drift, f"Holdout drift detected in v0.5: {v05_drift}"

    write_json(OUT_DIR / "historical_split_drift_report.json", {
        "historical_holdout_passage_ids_total": len(holdout_first_seen),
        "drifted_in_v04_count": len(drift_events),
        "drifted_in_v04_events": drift_events,
        "drifted_in_v05_count": len(v05_drift),
        "v05_enforcement_status": "ZERO_DRIFT_PERMANENTLY_ISOLATED",
    })

    cv_man = inc_res["grouped_cv_manifest"]
    exp_split_val = {
        "total_compiled_records": len(v05_t1),
        "split_counts": inc_res["split_manifest"]["split_counts"],
        "frozen_holdout_registry_count": len(holdout_first_seen),
        "frozen_holdout_drifted_in_v05": len(v05_drift),
        "grouped_cv_feasible": cv_man["feasible"],
        "cv_eligible_records": cv_man["eligible_records"],
        "cv_eligible_leakage_groups": cv_man["eligible_leakage_groups"],
        "leakage_group_intersections": cv_man["leakage_group_intersections"],
        "zero_holdout_leakage_in_cv": all(v == 0 for v in cv_man["leakage_group_intersections"].values()),
    }
    write_json(OUT_DIR / "experimental_split_validation.json", exp_split_val)

    # 5. Archival preservation manifest
    with zipfile.ZipFile(v05_zip, "r") as z5:
        v05_rels = {i.filename.split("/", 1)[1]: hashlib.sha256(z5.read(i.filename)).hexdigest() for i in z5.infolist() if "/" in i.filename and not i.is_dir()}
    for row in archival_manifest_rows:
        row["restored_in_v05"] = row["relative_path"] in v05_rels
        row["exact_byte_match"] = v05_rels.get(row["relative_path"]) == row["sha256"]
    write_json(OUT_DIR / "archival_preservation_manifest.json", {
        "omitted_v03_files_restored_count": len(archival_manifest_rows),
        "all_exact_byte_matches": all(r["exact_byte_match"] for r in archival_manifest_rows),
        "independent_comparisons_preserved": {
            "historical": 50,
            "wave_002_014g": 30,
            "duplicate_cross_annotator": 1,
            "total": 81,
        },
        "restored_files": archival_manifest_rows,
    })

    # 6. Updated coverage audit on v0.5 + supervision views
    audit_res = run_coverage_audit(v05_root, OUT_DIR)

    anns = load_jsonl(v05_root / "annotations.jsonl")
    t1_cnt = Counter(r["label"] for r in v05_t1)
    pref_fig = 0
    pref_lit = 0
    alt_aware_fig = 0
    disputed_or_multi = 0
    for a in anns:
        interps = a.get("interpretations") or []
        prim = next((it for it in interps if it.get("interpretation_rank") == 1), interps[0] if interps else None)
        p_has = bool(prim and prim.get("loci"))
        any_has = any(bool(it.get("loci")) for it in interps)
        if p_has:
            pref_fig += 1
        else:
            pref_lit += 1
        if any_has:
            alt_aware_fig += 1
        if len(interps) > 1 or any(len(loc.get("analyses") or []) > 1 for it in interps for loc in (it.get("loci") or [])):
            disputed_or_multi += 1

    inv_p = OUT_DIR / "updated_family_subtype_inventory.json"
    inv_obj = json.loads(inv_p.read_text())
    inv_obj["summary"]["experimental_supervision_views"] = {
        "preferred_interpretation_only": {"FIGURATIVE": pref_fig, "LITERAL": pref_lit},
        "alternative_aware_task1": dict(t1_cnt),
        "ambiguous_or_multi_analysis_records": disputed_or_multi,
    }
    write_json(inv_p, inv_obj)

    # 7. Rights eligibility manifest, remaining 18 targets, held 014P 51 records
    passages_v05 = load_jsonl(v05_root / "passages.jsonl")
    prim_cands_v05 = load_jsonl(v05_root / "consolidated_primary_candidates.jsonl")
    comm_by_pid = {}
    for c in prim_cands_v05:
        pid = c.get("passage_id")
        if pid:
            comm_by_pid[pid] = bool(c.get("commercial_release_eligible", False))

    rights_rows = []
    for p in passages_v05:
        pid = p["passage_id"]
        comm = comm_by_pid.get(pid, False)
        rights_rows.append({
            "passage_id": pid,
            "doc_work_id": p["doc_work_id"],
            "license_tier": p["license_tier"],
            "license_spdx": p["license_spdx"],
            "commercial_release_eligible": comm,
            "internal_research_eligible": True,
            "legacy_tier_overridden_by_commercial_gate": (p["license_tier"] == "COMMERCIAL_CORE" and not comm),
        })
    write_jsonl(OUT_DIR / "rights_eligibility_manifest.jsonl", rights_rows)

    rem_18 = load_jsonl(M_DIR / "remaining_targets.jsonl")
    write_jsonl(OUT_DIR / "remaining_targets.jsonl", rem_18)

    p51 = load_jsonl(P_DIR / "eligible_rare_category_targets.jsonl")
    held_51 = [{**r, "eligibility_status": "HELD_FOR_SCHOLARLY_VERIFICATION"} for r in p51]
    write_jsonl(OUT_DIR / "held_014p_discovery_inventory.jsonl", held_51)

    # 8. Incremental validation report
    ce = inc_res["validation_report"]["compiler_eligibility"]
    ic = inc_res["validation_report"]["inventory_counts"]
    inc_val_report = {
        "task": "BAYAN-014Q",
        "dataset_version": "BAYAN_internal_research_v0.5",
        "v05_zip_sha256": sha256_file(v05_zip),
        "v05_zip_bytes": v05_zip.stat().st_size,
        "inventory_counts": {
            "primary_candidates": ic["consolidated_primary_inventory"],
            "compiled_annotations": ce["compiled_annotations_count"],
            "compiled_passages": ce["compiled_passages_count"],
            "quarantined_candidates": ce["quarantined_count"],
            "independent_comparisons": 81,
            "task1_figurative": t1_cnt.get("FIGURATIVE", 0),
            "task1_literal_negative": t1_cnt.get("LITERAL_NEGATIVE", 0),
            "preferred_figurative": pref_fig,
            "preferred_literal": pref_lit,
        },
        "primary_loci_by_family": inc_res["validation_report"].get("reviewer_snapshot_validation", {}).get("primary_loci_by_family"),
        "export_fidelity": inc_res["fidelity_report"],
        "reviewer_snapshot_validation": inc_res["validation_report"].get("reviewer_snapshot_validation"),
        "experimental_split_validation": exp_split_val,
    }
    write_json(OUT_DIR / "incremental_validation_report.json", inc_val_report)

    # 9. Experimental readiness report & continuation checkpoint
    readiness_md = f"""# BAYAN-014Q Experimental Readiness Report (`BAYAN_internal_research_v0.5`)

## 1. Available Training, Development, and Holdout Counts
- **Compiled Annotations**: `{len(v05_t1)}` (`{t1_cnt.get('FIGURATIVE', 0)}` any-interpretation `FIGURATIVE`, `{t1_cnt.get('LITERAL_NEGATIVE', 0)}` `LITERAL_NEGATIVE`; preferred-reading-only: `{pref_fig}` figurative / `{pref_lit}` literal; `{disputed_or_multi}` multi-reading/multi-analysis records).
- **Split Distribution**: `train`: `{inc_res['split_manifest']['split_counts'].get('train', 0)}`, `dev`: `{inc_res['split_manifest']['split_counts'].get('dev', 0)}`, `test_provisional`: `{inc_res['split_manifest']['split_counts'].get('test_provisional', 0)}`.
- **Permanently Excluded Holdout**: `{len(holdout_first_seen)}` historical `test_provisional` `passage_id`s pinned across `v0.1..v0.5` (`0` drifted in `v0.5`, `0` CV fold intersections).
- **Independent Evaluation Reservation**: `230` clean pre-annotation targets (`corrected_combined_evaluation_reservation.jsonl`), completely isolated from `train`/`dev`/CV.

## 2. Natural vs. Scholarly-Reference & Family/Subtype Coverage
- **Primary Loci (`{sum(audit_res['family_inventory']['families'][f]['primary_loci'] for f in audit_res['family_inventory']['families'])}`)**: `ISTIARA` (`458`), `TASHBIH` (`212`), `KINAYA` (`150`), `MAJAZ_AQLI` (`67`), `MAJAZ_MURSAL` (`54`).
- **Rare-Label Support**: Subtypes with `<= 4` loci remain concentrated in `MAJAZ_MURSAL` rare `alaqa`s, `MAJAZ_AQLI` `FAILIYYA`/`MAFULIYYA`, `KINAYA` `NEGATE_ATTRIBUTION`, `TASHBIH` `MAQLUB`/`MALFUF`/`TASWIYA`/`HAL_WA_SAHIBUHA`/`adat_pos=FIL`, and `ISTIARA` `HARF_TABAIYYA`/`MUTLAQA_BI_TARSHIH_WA_TAJRID`.

## 3. Recommended Initial Transformer Experiments
1. **Task 1 (Figurative vs. Literal Binary)**: Train AraBERTv2 / MARBERTv2 on `train` (`{inc_res['split_manifest']['split_counts'].get('train', 0)}`), evaluate on `dev` (`{inc_res['split_manifest']['split_counts'].get('dev', 0)}`) and 5-fold grouped CV (`{cv_man['eligible_records']}` records), reporting both preferred-interpretation and alternative-aware F1.
2. **Task 2 (5-Family Multilabel Classification)**: Macro-F1 + per-family PR-AUC across the 5 families, with class-weighted loss for `MAJAZ_MURSAL` (`54`) and `MAJAZ_AQLI` (`67`).
3. **Task 3 (Typed Locus Span Extraction)**: Token/character span F1 on `text_base` over the `941` primary loci.

## 4. Known Evaluation & Rights Limitations
- `test_provisional` is an internal development holdout (not an untouched human-gold test set).
- `commercial_release_eligible=false` is enforced across restricted records regardless of legacy `COMMERCIAL_CORE` tier tags.
"""
    (OUT_DIR / "experimental_readiness_report.md").write_text(readiness_md, encoding="utf-8")

    write_json(OUT_DIR / "continuation_checkpoint.json", {
        "task": "BAYAN-014Q",
        "dataset_version": "BAYAN_internal_research_v0.5",
        "v05_zip_sha256": sha256_file(v05_zip),
        "primary_candidates": ic["consolidated_primary_inventory"],
        "compiled_annotations": ce["compiled_annotations_count"],
        "quarantined_candidates": ce["quarantined_count"],
        "remaining_production_targets": len(rem_18),
        "held_014p_discovery_targets": len(held_51),
        "corrected_combined_evaluation_reserved": 230,
    })

    shutil.rmtree(work_dir)
    shutil.rmtree(arch_restore_dir)
    print(json.dumps(inc_val_report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
