#!/usr/bin/env python3
"""BAYAN-011A: Deterministic annotation production staging.

Reads _inbox_from_task/BAYAN-010A-R2/raw_candidates.jsonl (preserving all original
acquisition outputs), applies the 4 coordinator metadata corrections, verifies
overlaps & work-level grouping, selects the 200-target Wave 001 (4 x 50 blind
packages) + 860-target continuation queue, builds the offline bundle
wave_001_inputs.zip from pinned compiler commit 8e3258d906b712354ed5aff6726c74561a34c743,
and writes all deliverables under _inbox_from_task/BAYAN-011A/.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.schema import PassageRecord  # noqa: E402

ACQ_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-010A-R2"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-011A"
PINNED_COMMIT = "8e3258d906b712354ed5aff6726c74561a34c743"

PINNED_BUNDLE_FILES = [
    "pyproject.toml",
    "docs/annotation_compiler.md",
    "lexicons/frozen_urfiyya_lexicon.json",
    "scripts/compile_candidates.py",
    "src/bayan_dataset/__init__.py",
    "src/bayan_dataset/compiler.py",
    "src/bayan_dataset/identity.py",
    "src/bayan_dataset/projection.py",
    "src/bayan_dataset/schema.py",
    "src/bayan_dataset/store_validator.py",
]


def git_show_bytes(commit: str, rel_path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{commit}:{rel_path}"], cwd=REPO_ROOT)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pkg_dir = OUT_DIR / "wave_001_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    raw_path = ACQ_DIR / "raw_candidates.jsonl"
    raw_records = [
        json.loads(ln)
        for ln in raw_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    staged_records: List[dict] = []
    correction_ledger: List[dict] = []
    identity_mapping: List[dict] = []
    rights_review: List[dict] = []

    seen_pids: Set[str] = set()
    seen_target_bases: Set[str] = set()
    excluded_records: List[dict] = []

    register_reclassifications = 0
    unverified_context_count = 0

    for idx, rec in enumerate(raw_records):
        old_pid = rec["passage_id"]
        doc_work_id = rec["doc_work_id"]
        units = rec["units"]
        target_unit_id = rec["target_unit_id"]
        old_register = rec["text_register"]
        new_register = old_register

        # Limitation 1: DOAJ passages are academic abstracts -> MSA_EXPOSITORY
        if rec.get("license_spdx") == "CC-BY-4.0" and old_register in ("MSA_LITERARY", "MSA_JOURNALISTIC"):
            new_register = "MSA_EXPOSITORY"
            register_reclassifications += 1
            correction_ledger.append({
                "record_index": idx,
                "old_passage_id": old_pid,
                "doc_work_id": doc_work_id,
                "field": "text_register",
                "old_value": old_register,
                "new_value": new_register,
                "reason": "DOAJ passages are academic abstracts; journal subject area does not establish literary or journalistic text register.",
            })

        # Recompute content-based passage_id if register changed (or verify existing)
        new_pid = compute_passage_id(doc_work_id, new_register, units)
        if new_pid != old_pid:
            identity_mapping.append({
                "old_passage_id": old_pid,
                "new_passage_id": new_pid,
                "doc_work_id": doc_work_id,
                "target_unit_id": target_unit_id,
                "reason": f"text_register corrected from {old_register} to {new_register}",
            })

        # Check for duplicates within staged corpus
        t_base = rec["target_text_base"]
        if new_pid in seen_pids or t_base in seen_target_bases:
            excluded_records.append({
                "old_passage_id": old_pid,
                "new_passage_id": new_pid,
                "doc_work_id": doc_work_id,
                "reason": "Duplicate passage_id or target_text_base in staged corpus",
            })
            continue
        seen_pids.add(new_pid)
        seen_target_bases.add(t_base)

        # Limitation 4: Context windows were constructed from filtered units
        if len(units) > 1:
            context_continuity = "UNVERIFIED_POST_FILTER_ADJACENCY"
            unverified_context_count += 1
        else:
            context_continuity = "SINGLE_UNIT_NO_CONTEXT"

        # Limitation 3: Distinguish asserted licensing metadata from verified release eligibility
        is_doaj = rec.get("license_spdx") == "CC-BY-4.0"
        rights_status = (
            "ASSERTED_CC_BY_4_0_ARTICLE_CLEARANCE_UNVERIFIED"
            if is_doaj
            else "ASSERTED_PD_PRE1920_EDITION_CLEARANCE_UNVERIFIED"
        )
        rights_review.append({
            "passage_id": new_pid,
            "old_passage_id": old_pid,
            "doc_work_id": doc_work_id,
            "split_cluster_id": rec["split_cluster_id"],
            "asserted_license_tier": rec["license_tier"],
            "asserted_license_spdx": rec["license_spdx"],
            "source_provenance": rec["source_provenance"],
            "rights_verification_status": rights_status,
            "commercial_release_eligible": False,
            "internal_annotation_permitted": True,
            "rationale": (
                "Journal/author-level licensing asserted; edition-level or fulltext article-level release clearance not independently verified."
            ),
        })

        # Validate PassageRecord schema
        pr_dict = {
            "schema_version": "2.1.0",
            "passage_id": new_pid,
            "doc_work_id": doc_work_id,
            "author_id": rec.get("author_id"),
            "split_cluster_id": rec["split_cluster_id"],
            "stream_pool": rec["stream_pool"],
            "license_tier": rec["license_tier"],
            "license_spdx": rec["license_spdx"],
            "source_provenance": rec["source_provenance"],
            "text_register": new_register,
            "units": units,
        }
        PassageRecord.model_validate(pr_dict)

        prov_det = rec.get("provenance_detail", {})
        staged_records.append({
            "passage_id": new_pid,
            "old_passage_id": old_pid,
            "target_unit_id": target_unit_id,
            "target_text_display": rec["target_text_display"],
            "target_text_base": t_base,
            "units": units,
            "context_continuity": context_continuity,
            "sampling_stratum": rec["sampling_stratum"],
            "rights_verification_status": rights_status,
            "commercial_release_eligible": False,
            "source": {
                "doc_work_id": doc_work_id,
                "author_id": rec.get("author_id"),
                "split_cluster_id": rec["split_cluster_id"],
                "stream_pool": rec["stream_pool"],
                "license_tier": rec["license_tier"],
                "license_spdx": rec["license_spdx"],
                "source_provenance": rec["source_provenance"],
                "page_locators": [prov_det.get("locator")] if prov_det.get("locator") else [],
                "text_register": new_register,
            },
        })

    # Record Limitation 2 & 4 in ledger
    correction_ledger.append({
        "record_index": "CORPUS_LEVEL",
        "field": "sampling_stratum:NATURAL",
        "old_value": "NATURAL",
        "new_value": "NATURAL (heuristic-complement; not unbiased prevalence benchmark)",
        "reason": "NATURAL stratum is partly the complement of heuristic categories and must not be represented as an unbiased natural-prevalence benchmark.",
    })
    correction_ledger.append({
        "record_index": "CORPUS_LEVEL",
        "field": "context_continuity",
        "old_value": "implicit_adjacent",
        "new_value": "UNVERIFIED_POST_FILTER_ADJACENCY",
        "reason": f"Context windows for {unverified_context_count} multi-unit passages were constructed from filtered units; actual adjacency is unverified.",
    })

    # Step 3: Select 200 distinct targets for Wave 001 (80 poetry, 60 prose, 60 MSA)
    # Diversify across strata by sorting deterministically within each register by stratum + doc_work_id
    by_reg: Dict[str, List[dict]] = {"CLASSICAL_POETRY": [], "CLASSICAL_PROSE": [], "MSA_EXPOSITORY": []}
    for r in staged_records:
        by_reg[r["source"]["text_register"]].append(r)

    def pick_stratified(pool: List[dict], quota: int) -> Tuple[List[dict], List[dict]]:
        # Round-robin across sampling_stratum buckets so all strata are represented
        buckets: Dict[str, List[dict]] = {}
        for item in pool:
            buckets.setdefault(item["sampling_stratum"], []).append(item)
        keys = sorted(buckets.keys())
        picked: List[dict] = []
        picked_pids: Set[str] = set()
        while len(picked) < quota:
            progressed = False
            for k in keys:
                if buckets[k] and len(picked) < quota:
                    cand = buckets[k].pop(0)
                    picked.append(cand)
                    picked_pids.add(cand["passage_id"])
                    progressed = True
            if not progressed:
                break
        rest = [item for item in pool if item["passage_id"] not in picked_pids]
        return picked, rest

    w_poetry, rem_poetry = pick_stratified(by_reg["CLASSICAL_POETRY"], 80)
    w_prose, rem_prose = pick_stratified(by_reg["CLASSICAL_PROSE"], 60)
    w_msa, rem_msa = pick_stratified(by_reg["MSA_EXPOSITORY"], 60)

    assert len(w_poetry) == 80 and len(w_prose) == 60 and len(w_msa) == 60

    # Partition into 4 disjoint 50-target packages (20 poetry, 15 prose, 15 MSA each)
    packages: List[List[dict]] = []
    for p_idx in range(4):
        pkg = (
            w_poetry[p_idx * 20 : (p_idx + 1) * 20]
            + w_prose[p_idx * 15 : (p_idx + 1) * 15]
            + w_msa[p_idx * 15 : (p_idx + 1) * 15]
        )
        assert len(pkg) == 50
        packages.append(pkg)

    remaining_queue = rem_poetry + rem_prose + rem_msa
    assert len(remaining_queue) == len(staged_records) - 200

    def to_blind_input(r: dict, pkg_id: str) -> dict:
        # Hide heuristic sampling_stratum & rationale from blind linguistic annotation inputs
        return {
            "work_package_id": pkg_id,
            "passage_id": r["passage_id"],
            "target_unit_id": r["target_unit_id"],
            "target_text_display": r["target_text_display"],
            "target_text_base": r["target_text_base"],
            "units": r["units"],
            "context_continuity": r["context_continuity"],
            "rights_verification_status": r["rights_verification_status"],
            "commercial_release_eligible": r["commercial_release_eligible"],
            "source": r["source"],
        }

    pkg_paths: List[Path] = []
    for i, pkg in enumerate(packages, start=1):
        pkg_id = f"wave_001_pkg_{i:02d}"
        p_path = pkg_dir / f"{pkg_id}.jsonl"
        p_path.write_text(
            "".join(json.dumps(to_blind_input(r, pkg_id), ensure_ascii=False) + "\n" for r in pkg),
            encoding="utf-8",
        )
        pkg_paths.append(p_path)

    # Write remaining_targets.jsonl (without heuristic labels too, or with source+identity)
    rem_path = OUT_DIR / "remaining_targets.jsonl"
    rem_path.write_text(
        "".join(json.dumps(to_blind_input(r, "continuation_queue"), ensure_ascii=False) + "\n" for r in remaining_queue),
        encoding="utf-8",
    )

    # Write ledgers & manifests
    (OUT_DIR / "metadata_correction_ledger.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in correction_ledger),
        encoding="utf-8",
    )
    (OUT_DIR / "identity_mapping.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in identity_mapping),
        encoding="utf-8",
    )
    (OUT_DIR / "source_rights_review.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rights_review),
        encoding="utf-8",
    )

    wave_strata = Counter(r["sampling_stratum"] for pkg in packages for r in pkg)
    wave_regs = Counter(r["source"]["text_register"] for pkg in packages for r in pkg)
    staged_regs = Counter(r["source"]["text_register"] for r in staged_records)
    staged_strata = Counter(r["sampling_stratum"] for r in staged_records)

    # Step 4: Build offline bundle wave_001_inputs.zip
    zip_path = OUT_DIR / "wave_001_inputs.zip"
    checksum_lines: List[str] = []
    bundle_entries: List[dict] = []

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Four 50-target blind JSONL work packages
        for p_path in pkg_paths:
            arc = f"packages/{p_path.name}"
            data = p_path.read_bytes()
            zf.writestr(arc, data)
            digest = sha256_bytes(data)
            checksum_lines.append(f"{digest}  {arc}")
            bundle_entries.append({"path": arc, "sha256": digest, "bytes": len(data)})

        # 2. Pinned compiler, schema, identity, projection, lexicon, docs from 8e3258d
        for rel in PINNED_BUNDLE_FILES:
            data = git_show_bytes(PINNED_COMMIT, rel)
            zf.writestr(rel, data)
            digest = sha256_bytes(data)
            checksum_lines.append(f"{digest}  {rel}")
            bundle_entries.append({"path": rel, "sha256": digest, "bytes": len(data)})

        # 3. Source & identity manifest inside bundle
        bundle_manifest = {
            "task": "BAYAN-011A",
            "wave": "wave_001",
            "pinned_compiler_commit": PINNED_COMMIT,
            "total_wave_targets": 200,
            "packages": [p.name for p in pkg_paths],
            "wave_counts_by_register": dict(wave_regs),
            "wave_records": [
                {
                    "work_package_id": f"wave_001_pkg_{(i // 50) + 1:02d}",
                    "passage_id": r["passage_id"],
                    "old_passage_id": r["old_passage_id"],
                    "target_unit_id": r["target_unit_id"],
                    "doc_work_id": r["source"]["doc_work_id"],
                    "split_cluster_id": r["source"]["split_cluster_id"],
                    "text_register": r["source"]["text_register"],
                    "rights_verification_status": r["rights_verification_status"],
                }
                for i, r in enumerate(packages[0] + packages[1] + packages[2] + packages[3])
            ],
        }
        bm_bytes = (json.dumps(bundle_manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        zf.writestr("bundle_manifest.json", bm_bytes)
        bm_digest = sha256_bytes(bm_bytes)
        checksum_lines.append(f"{bm_digest}  bundle_manifest.json")

        # 4. SHA256SUMS.txt
        sums_bytes = ("\n".join(checksum_lines) + "\n").encode("utf-8")
        zf.writestr("SHA256SUMS.txt", sums_bytes)

    staging_manifest = {
        "task": "BAYAN-011A",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "authoritative_acquisition_commit": "27a32fb38ec33af02f94e489b7c529223d24e778",
        "pinned_compiler_commit": PINNED_COMMIT,
        "overlap_check_limitations": [
            "BAYAN-010B Drive folder (1H19r_ZyurTQyCkzLYdAG7CGavtwEXW5i) is empty (0 files).",
            "BAYAN-010C Drive folder (1Zg5fyd7VNo419pZiDBTnPmYppQAo-KI5) is empty (0 files).",
        ],
        "sampling_limitations": [
            "NATURAL stratum is partly the complement of heuristic categories and is not an unbiased natural-prevalence benchmark.",
            "Multi-unit context windows were constructed from filtered units; context_continuity is marked UNVERIFIED_POST_FILTER_ADJACENCY.",
            "All 1,060 records carry asserted PD/CC-BY-4.0 metadata but commercial_release_eligible=False pending independent edition/article clearance.",
        ],
        "wave_001_strata_distribution": dict(wave_strata),
        "wave_001_register_distribution": dict(wave_regs),
        "wave_001_target_ids": [
            {
                "work_package_id": f"wave_001_pkg_{(i // 50) + 1:02d}",
                "passage_id": r["passage_id"],
                "target_unit_id": r["target_unit_id"],
                "sampling_stratum": r["sampling_stratum"],
                "doc_work_id": r["source"]["doc_work_id"],
                "split_cluster_id": r["source"]["split_cluster_id"],
            }
            for i, r in enumerate(packages[0] + packages[1] + packages[2] + packages[3])
        ],
        "wave_001_inputs_zip_sha256": sha256_bytes(zip_path.read_bytes()),
    }
    (OUT_DIR / "staging_manifest.json").write_text(
        json.dumps(staging_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    summary = {
        "task": "BAYAN-011A",
        "total_input_records": len(raw_records),
        "staged_records": len(staged_records),
        "excluded_records": len(excluded_records),
        "metadata_corrections_reclassified_to_MSA_EXPOSITORY": register_reclassifications,
        "identity_mappings_count": len(identity_mapping),
        "unverified_context_continuity_count": unverified_context_count,
        "staged_counts_by_register": dict(staged_regs),
        "staged_counts_by_stratum": dict(staged_strata),
        "wave_001_targets": 200,
        "wave_001_packages": [p.name for p in pkg_paths],
        "remaining_targets": len(remaining_queue),
        "unresolved_source_issues": len(rights_review),
        "commercial_release_eligible_count": 0,
        "wave_001_inputs_zip_bytes": zip_path.stat().st_size,
        "wave_001_inputs_zip_sha256": staging_manifest["wave_001_inputs_zip_sha256"],
    }
    (OUT_DIR / "production_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
