#!/usr/bin/env python3
"""BAYAN-016E Part B: Bounded external pilot finalization (leakage sanitization + multi-unit coverage)."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
import random
import re
import sys
from typing import Any, Dict, List, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.compiler import SourceMetadataInput
from bayan_dataset.consolidation import load_jsonl, sha256_file, write_jsonl
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base, sanitize_display_text


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def normalize_ar_simple(text: str) -> str:
    base, _ = project_to_base(sanitize_display_text(text))
    base = re.sub(r"[\(\)（）\[\]\{\}«»\"'،؛:.!؟\?\-\u06dd\u06de\u0660-\u0669\d…]+", " ", base)
    base = base.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    base = base.replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", base).strip()


LEAK_PATTERNS = [
    r"rhetorical_analysis",
    r"similes?",
    r"metaphors?",
    r"kinaya",
    r"majaz",
    r"mursal",
    r"aqli",
    r"record_id=",
    r"\.json",
    r"تشبيه",
    r"استعار[ةا]ت?",
    r"كناي[ةه]",
    r"مجاز",
    r"المجاز الحكمي",
]
LEAK_RE = re.compile("|".join(LEAK_PATTERNS), flags=re.IGNORECASE)


def sanitize_locator_and_provenance(
    page_locators: List[str],
    source_provenance: str,
) -> Tuple[List[str], str, bool, str]:
    """Remove any rhetorical family/analysis hypotheses from locators and provenance."""
    changed = False
    reasons: List[str] = []

    new_locs: List[str] = []
    for loc in page_locators:
        s = loc
        if LEAK_RE.search(s):
            changed = True
            reasons.append("hypothesis_in_page_locator")
            # Preserve neutral ayah or page reference if present, else 'unspecified'
            m_aya = re.search(r"الآية\s*\d+:\d+|تفسير\s*\d+:\d+|\d+:\d+", s)
            m_page = re.search(r"ص\s*\d+", s)
            if "دلائل الإعجاز" in s and m_page:
                s = f"دلائل الإعجاز، {m_page.group(0)}"
            elif "التحرير والتنوير" in s and m_aya:
                s = f"التحرير والتنوير، {m_aya.group(0)}"
            elif "المثل السائر" in s:
                s = "المثل السائر (نسخة إلكترونية)"
            elif m_aya:
                s = m_aya.group(0)
            else:
                s = "unspecified"
        new_locs.append(s)

    new_prov = source_provenance
    if LEAK_RE.search(new_prov):
        changed = True
        reasons.append("hypothesis_in_source_provenance")
        if "القرآن الكريم" in new_prov:
            new_prov = "EXTERNAL_PILOT_WITNESS | القرآن الكريم"
        elif "الكناية" in new_prov:
            new_prov = "EXTERNAL_PILOT_WITNESS | رسائل الثعالبي"
        else:
            new_prov = "EXTERNAL_PILOT_WITNESS"

    return new_locs, new_prov, changed, "; ".join(sorted(set(reasons)))


def main() -> int:
    r1_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-016B-R1"
    out_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-016E"
    v07_root = Path("/home/antigravity/bayan_016e_work/v07_unpacked/BAYAN_internal_research_v0.7")
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    pkg_a_r1 = load_jsonl(r1_dir / "external_pilot_package_a_r1.jsonl")
    pkg_b_r1 = load_jsonl(r1_dir / "external_pilot_package_b_r1.jsonl")
    priv_r1 = {r["pilot_target_id"]: r for r in load_jsonl(r1_dir / "private_external_pilot_comparison_key_r1.jsonl")}

    # Build v0.7 + Wave 008 dedup sets
    v07_norms: Set[str] = set()
    for p in load_jsonl(v07_root / "passages.jsonl"):
        for u in p["units"]:
            v07_norms.add(normalize_ar_simple(u["text_display"]))
    for r in load_jsonl(out_dir / "remaining_eligible_targets.jsonl"):
        v07_norms.add(normalize_ar_simple(r["target_text_display"]))

    sanitization_ledger: List[Dict[str, Any]] = []
    coverage_mapping: List[Dict[str, Any]] = []
    all_targets_a: List[Dict[str, Any]] = []
    all_targets_b: List[Dict[str, Any]] = []
    priv_records_by_old_id: Dict[str, Dict[str, Any]] = {}
    v07_overlap_count = 0

    def process_r1_record(rec: Dict[str, Any], pkg_label: str) -> List[Dict[str, Any]]:
        nonlocal v07_overlap_count
        old_tid = rec["pilot_target_id"]
        pr = priv_r1[old_tid]
        ext_id = pr["external_passage_id"]

        # 1. Sanitize locators & provenance
        orig_locs = list(rec["source"]["page_locators"])
        orig_prov = rec["source"]["source_provenance"]
        new_locs, new_prov, changed, reason = sanitize_locator_and_provenance(orig_locs, orig_prov)
        if changed:
            sanitization_ledger.append({
                "external_passage_id": ext_id,
                "r1_pilot_target_id": old_tid,
                "original_page_locators": orig_locs,
                "sanitized_page_locators": new_locs,
                "original_source_provenance": orig_prov,
                "sanitized_source_provenance": new_prov,
                "reason": reason,
            })

        new_src = dict(rec["source"])
        new_src["page_locators"] = new_locs
        new_src["source_provenance"] = new_prov
        SourceMetadataInput.model_validate(new_src)

        units = [dict(u) for u in rec["units"]]
        bayan_pid = rec["bayan_passage_id"]

        # 2. Multi-unit target coverage check
        if old_tid == "ext_pilot_031" and len(units) == 2:
            # Single bayt split across u0 and u1 -> merge into 1 POETIC_BAYT unit
            merged_disp = sanitize_display_text(f"{units[0]['text_display']} {units[1]['text_display']}")
            merged_base, _ = project_to_base(merged_disp)
            units = [{
                "unit_id": "u0",
                "unit_index": 0,
                "unit_kind": "POETIC_BAYT",
                "text_display": merged_disp,
                "text_base": merged_base,
            }]
            bayan_pid = compute_passage_id(
                doc_work_id=new_src["doc_work_id"],
                text_register=rec["text_register"],
                units=[("POETIC_BAYT", merged_base)],
            )
            target_uids = ["u0"]
            cov_note = "Merged single poetic bayt (sadr+ajuz) into 1 POETIC_BAYT unit u0."
        elif len(units) > 1:
            # Genuine multi-bayt passages (ext_pilot_008, ext_pilot_010, ext_pilot_025): cover all units
            target_uids = [u["unit_id"] for u in units]
            cov_note = f"Genuine multi-bayt passage: expanded target coverage to {target_uids}."
        else:
            target_uids = [rec["target_unit_id"]]
            cov_note = "Single-unit target."

        for u in units:
            if normalize_ar_simple(u["text_display"]) in v07_norms:
                v07_overlap_count += 1

        out_targets: List[Dict[str, Any]] = []
        for t_uid in target_uids:
            t_obj = copy.deepcopy(rec)
            t_obj["pilot_package"] = pkg_label
            t_obj["bayan_passage_id"] = bayan_pid
            t_obj["source"] = new_src
            t_obj["units"] = units
            t_obj["target_unit_id"] = t_uid
            t_obj["_temp_key"] = f"{old_tid}::{t_uid}"
            out_targets.append(t_obj)

        coverage_mapping.append({
            "external_passage_id": ext_id,
            "r1_pilot_target_id": old_tid,
            "bayan_passage_id": bayan_pid,
            "unit_count": len(units),
            "target_unit_ids": target_uids,
            "note": cov_note,
        })
        priv_records_by_old_id[old_tid] = pr
        return out_targets

    for r in pkg_a_r1:
        all_targets_a.extend(process_r1_record(r, "PILOT_PACKAGE_A_FINAL"))
    for r in pkg_b_r1:
        all_targets_b.extend(process_r1_record(r, "PILOT_PACKAGE_B_FINAL"))

    # Shuffle deterministically and assign final opaque IDs
    rng = random.Random(20261205)
    rng.shuffle(all_targets_a)
    rng.shuffle(all_targets_b)

    priv_final: List[Dict[str, Any]] = []
    counter = 1
    for t_list in (all_targets_a, all_targets_b):
        for t in t_list:
            old_key = t.pop("_temp_key")
            old_tid, t_uid = old_key.split("::")
            opaque_id = f"bayan_ext_pilot_{counter:03d}"
            counter += 1
            t["pilot_target_id"] = opaque_id
            pr = priv_records_by_old_id[old_tid]
            priv_final.append({
                "pilot_target_id": opaque_id,
                "pilot_package": t["pilot_package"],
                "external_passage_id": pr["external_passage_id"],
                "bayan_passage_id": t["bayan_passage_id"],
                "target_unit_id": t_uid,
                "original_figures": pr["original_figures"],
                "adapted_figures": pr["adapted_figures"],
            })

    # Verify zero residual leakage across all string fields in final blind packages
    residual_leaks = 0
    for t in all_targets_a + all_targets_b:
        blob = json.dumps(t, ensure_ascii=False)
        if LEAK_RE.search(blob):
            residual_leaks += 1

    write_jsonl(out_dir / "external_pilot_package_a_final.jsonl", all_targets_a)
    write_jsonl(out_dir / "external_pilot_package_b_final.jsonl", all_targets_b)
    write_jsonl(out_dir / "private_external_pilot_comparison_key_final.jsonl", priv_final)
    write_jsonl(out_dir / "pilot_metadata_sanitization_ledger.jsonl", sanitization_ledger)
    write_jsonl(out_dir / "pilot_target_coverage_mapping.jsonl", coverage_mapping)

    # Package final blind ZIP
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
        ("external_pilot_package_a_final.jsonl", out_dir / "external_pilot_package_a_final.jsonl"),
        ("external_pilot_package_b_final.jsonl", out_dir / "external_pilot_package_b_final.jsonl"),
    ]
    sha_manifest = {arc: sha256_file(src_p) for arc, src_p in infra_files}
    sha_path = out_dir / "pilot_final_sha256_manifest.json"
    write_json(sha_path, sha_manifest)

    final_zip = out_dir / "external_validation_pilot_inputs_final.zip"
    with zipfile.ZipFile(final_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src_p in infra_files:
            zf.write(src_p, arcname=arcname)
        zf.write(sha_path, arcname="infrastructure_and_package_sha256.json")
    sha_path.unlink()

    pilot_val = {
        "task": "BAYAN-016E",
        "generated_utc": now_utc,
        "unique_passages": len(coverage_mapping),
        "total_targets": len(all_targets_a) + len(all_targets_b),
        "package_a_targets": len(all_targets_a),
        "package_b_targets": len(all_targets_b),
        "metadata_sanitizations_applied": len(sanitization_ledger),
        "residual_hypothesis_leaks": residual_leaks,
        "v07_and_wave008_overlaps": v07_overlap_count,
        "final_pilot_zip_sha256": sha256_file(final_zip),
    }
    write_json(out_dir / "external_pilot_validation_report.json", pilot_val)
    write_json(
        out_dir / "continuation_checkpoint.json",
        {
            "task": "BAYAN-016E",
            "checkpoint_utc": now_utc,
            "v07_zip": "BAYAN_internal_research_v0.7.zip",
            "final_pilot_zip": "external_validation_pilot_inputs_final.zip",
            "next_step": "Independent annotation of external_pilot_package_a_final.jsonl and external_pilot_package_b_final.jsonl.",
        },
    )
    (out_dir / "README.md").write_text(
        "# BAYAN-016E — Wave 007 Consolidation & External Pilot Finalization\n\n"
        "- Consolidated Dataset: `BAYAN_internal_research_v0.7.zip` (1,684 primary candidates; 1,590 compiled annotations; 94 quarantined)\n"
        f"- Final Blind Pilot: `external_validation_pilot_inputs_final.zip` ({pilot_val['unique_passages']} passages, {pilot_val['total_targets']} targets: A={pilot_val['package_a_targets']}, B={pilot_val['package_b_targets']})\n"
        f"- Residual Hypothesis Leaks: {residual_leaks}; v0.7/Wave008 Overlaps: {v07_overlap_count}\n",
        encoding="utf-8",
    )
    print(json.dumps(pilot_val, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
