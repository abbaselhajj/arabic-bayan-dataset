#!/usr/bin/env python3
"""BAYAN-012C-Prep: Unified corpus preparation & quality-review staging.

Consumes machine-readable outputs from BAYAN-010C, BAYAN-010D, BAYAN-010B,
BAYAN-011B, BAYAN-011C, and BAYAN-011D (downloaded to /tmp/bayan_012c_inputs)
and writes all preparation deliverables under _inbox_from_task/BAYAN-012C-Prep/.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from bayan_dataset.compiler import ReviewedCandidateRecord, compile_candidate  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon, validate_combined_stores  # noqa: E402
import harvest_raw_pool as hrp  # noqa: E402

IN_BASE = Path("/tmp/bayan_012c_inputs")
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-012C-Prep"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def norm_ar(text: str) -> str:
    try:
        base, _ = project_to_base(text)
    except Exception:
        base = text
    s = base.replace("\u0640", "")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\u0600-\u06FF0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tok_jaccard(a: str, b: str) -> float:
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def extract_target_unit(rec: dict) -> Tuple[str, str, str]:
    tuid = rec.get("target_unit_id", "u0")
    for u in rec.get("units", []):
        if u.get("unit_id") == tuid:
            disp = u.get("text_display") or u.get("text") or ""
            try:
                base, _ = project_to_base(disp)
            except Exception:
                base = disp
            return tuid, disp, base
    if rec.get("units"):
        u = rec["units"][0]
        disp = u.get("text_display") or u.get("text") or ""
        try:
            base, _ = project_to_base(disp)
        except Exception:
            base = disp
        return u.get("unit_id", tuid), disp, base
    return tuid, "", ""


def compute_safe_pid(rec: dict) -> str:
    src = rec.get("source", {})
    units = []
    for u in rec.get("units", []):
        disp = u.get("text_display") or u.get("text") or ""
        try:
            base, _ = project_to_base(disp)
        except Exception:
            base = disp
        units.append({"unit_kind": u.get("unit_kind", "PROSE_SENTENCE"), "text_base": base})
    if not units or not src.get("doc_work_id") or not src.get("text_register"):
        return "<uncomputable>"
    return compute_passage_id(src["doc_work_id"], src["text_register"], units)


def inspect_quality_risks(
    rec: dict,
    ws: str,
    comp_test_outcome: str,
    comp_test_reasons: List[str],
) -> Tuple[List[str], List[str]]:
    """Return (confirmed_technical_failures, heuristic_linguistic_review_flags)."""
    tech_failures: List[str] = []
    ling_flags: List[str] = []

    if rec.get("review_status") == "UNRESOLVED":
        tech_failures.append("UNRESOLVED_REVIEW_STATUS")
    if rec.get("unresolved_fields"):
        uf = rec["unresolved_fields"]
        if all(x.startswith("source.license") or x.startswith("source.rights") for x in uf):
            tech_failures.append("LICENSING_OR_RIGHTS_UNRESOLVED")
        else:
            tech_failures.append("UNRESOLVED_LINGUISTIC_OR_SCHEMA_FIELDS")

    for fe in rec.get("field_evidence", []):
        if fe.get("status") == "OUT_OF_SCHEMA":
            tech_failures.append(f"OUT_OF_SCHEMA_EVIDENCE:{fe.get('field_path')}")

    if comp_test_outcome == "QUARANTINED":
        tech_failures.append("TECHNICAL_COMPILATION_FAILURE")

    src = rec.get("source", {})
    if not src.get("page_locators"):
        ling_flags.append("MISSING_PAGE_LOCATORS")
    if any(
        fe.get("field_path", "").startswith("source.license")
        and fe.get("status") in ("DISPUTED", "UNSPECIFIED")
        for fe in rec.get("field_evidence", [])
    ):
        ling_flags.append("UNCERTAIN_OR_DISPUTED_LICENSING")

    # Inspect frames across interpretations
    interps = rec.get("interpretations", [])
    if not rec.get("field_evidence"):
        tech_failures.append("MISSING_FIELD_EVIDENCE")
    elif not any(
        fe.get("field_path", "").startswith("interpretations[")
        and fe.get("status") in ("SOURCE_EXPLICIT", "ANNOTATOR_INFERRED", "DISPUTED")
        for fe in rec.get("field_evidence", [])
    ) and not rec.get("confirmed_literal_negative"):
        ling_flags.append("WEAK_OR_MISSING_INTERPRETATION_EVIDENCE")

    if rec.get("confirmed_literal_negative"):
        _, _, t_base = extract_target_unit(rec)
        if any(c in t_base for c in ("كأن", "مثل", "شبه", "كال")) and not rec.get("hard_negative_cues"):
            ling_flags.append("NEGATIVE_WITH_POSSIBLE_FIGURATIVE_CUE_NO_TRAP")

    for it in interps:
        for loc in it.get("loci", []):
            ctx = loc.get("context_sufficiency")
            for a in loc.get("analyses", []):
                fr = a.get("frame", {})
                ft = fr.get("frame_type")
                if ft == "TASHBIH":
                    if ctx == "CONTEXT_DEPENDENT":
                        tech_failures.append("CONTEXT_DEPENDENT_TASHBIH_UNSUPPORTED")
                    sh_w = (fr.get("shared_wajh") or {}).get("realization", "NOT_APPLICABLE")
                    has_pw = any(
                        (p.get("pair_wajh") or {}).get("realization", "NOT_APPLICABLE") != "NOT_APPLICABLE"
                        for p in fr.get("pairings", [])
                    )
                    if sh_w == "NOT_APPLICABLE" and not has_pw:
                        ling_flags.append("TASHBIH_MISSING_OR_NA_WAJH")
                elif ft == "ISTIARA":
                    if (fr.get("jami") or {}).get("realization", "NOT_APPLICABLE") == "NOT_APPLICABLE":
                        ling_flags.append("ISTIARA_MISSING_OR_NA_JAMI")
                    if not fr.get("extensions"):
                        ling_flags.append("EMPTY_ISTIARA_EXTENSIONS_REVIEW")
                elif ft == "MAJAZ_MURSAL":
                    if (fr.get("mana_haqiqi_murad") or {}).get("realization", "NOT_APPLICABLE") == "NOT_APPLICABLE":
                        ling_flags.append("MAJAZ_MURSAL_MISSING_MANA_HAQIQI")
                elif ft == "MAJAZ_AQLI":
                    if (fr.get("musnad_ilayhi_haqiqi") or {}).get("realization", "NOT_APPLICABLE") == "NOT_APPLICABLE":
                        ling_flags.append("MAJAZ_AQLI_MISSING_HAQIQI_AGENT")
                elif ft == "KINAYA":
                    if fr.get("inference_tier") is None:
                        ling_flags.append("KINAYA_NULL_INFERENCE_TIER_REVIEW")

    return sorted(set(tech_failures)), sorted(set(ling_flags))


def main() -> int:
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json")
    lexicon_ids = {e.entry_id for e in lex.entries}

    # 1. Source file manifest
    workstreams = [
        ("BAYAN-010C", "HISTORICAL_REVISION", sorted((IN_BASE / "BAYAN-010C").glob("reviewed_candidates_*.jsonl"))),
        ("BAYAN-010C", "PRIMARY_CANDIDATE", [IN_BASE / "BAYAN-010C" / "new_target_candidates.jsonl"]),
        ("BAYAN-010D", "PRIMARY_CANDIDATE", sorted((IN_BASE / "BAYAN-010D").glob("natural_candidates_*.jsonl"))),
        ("BAYAN-010B", "PRIMARY_CANDIDATE", sorted((IN_BASE / "BAYAN-010B").glob("candidates_*.jsonl"))),
        ("BAYAN-011B", "PRIMARY_CANDIDATE", sorted((IN_BASE / "BAYAN-011B").glob("candidates_*.jsonl"))),
        ("BAYAN-011C", "PRIMARY_CANDIDATE", sorted((IN_BASE / "BAYAN-011C").glob("candidates_*.jsonl"))),
        ("BAYAN-011D", "INDEPENDENT_EVALUATION", sorted((IN_BASE / "BAYAN-011D").glob("independent_candidates_*.jsonl"))),
    ]

    file_manifest: List[dict] = []
    inventory: List[dict] = []

    # Load 010C historical change ledger for mapping
    ledger_010c_by_cid: Dict[str, dict] = {}
    for ln in (IN_BASE / "BAYAN-010C" / "annotation_change_ledger.jsonl").read_text(encoding="utf-8").splitlines():
        if ln.strip():
            obj = json.loads(ln)
            ledger_010c_by_cid[obj["candidate_id"]] = obj

    for ws, role, flist in workstreams:
        for fpath in flist:
            lines = [l for l in fpath.read_text(encoding="utf-8").splitlines() if l.strip()]
            file_manifest.append({
                "workstream": ws,
                "role": role,
                "file_name": fpath.name,
                "bytes": fpath.stat().st_size,
                "sha256": sha256_file(fpath),
                "record_count": len(lines),
            })
            for row_idx, ln in enumerate(lines, start=1):
                rec = json.loads(ln)
                tuid, t_disp, t_base = extract_target_unit(rec)
                cpid = compute_safe_pid(rec)
                src = rec.get("source", {})
                cid = rec.get("candidate_id")
                l_info = ledger_010c_by_cid.get(cid) if ws == "BAYAN-010C" and role == "HISTORICAL_REVISION" else None

                inv_rec = {
                    "inventory_id": f"{ws}:{cid}",
                    "workstream": ws,
                    "role": role,
                    "originating_file": fpath.name,
                    "originating_row": row_idx,
                    "candidate_id": cid,
                    "annotation_id": rec.get("annotation_id"),
                    "computed_passage_id": cpid,
                    "target_unit_id": tuid,
                    "target_text_display": t_disp,
                    "target_text_base": t_base,
                    "doc_work_id": src.get("doc_work_id"),
                    "author_id": src.get("author_id"),
                    "split_cluster_id": src.get("split_cluster_id"),
                    "text_register": src.get("text_register"),
                    "review_status": rec.get("review_status"),
                    "confirmed_literal_negative": rec.get("confirmed_literal_negative", False),
                    "unresolved_fields": rec.get("unresolved_fields", []),
                    "replaces_historical_store": l_info.get("store") if l_info else None,
                    "replaces_historical_passage_id": l_info.get("historical_passage_id") if l_info else None,
                    "replaces_historical_annotation_id": l_info.get("historical_annotation_id") if l_info else None,
                    "original_record": rec,
                }
                inventory.append(inv_rec)

    skipped_docs = json.loads((IN_BASE / "skipped_google_docs.json").read_text(encoding="utf-8"))
    (OUT_DIR / "input_manifest.json").write_text(
        json.dumps(
            {
                "task": "BAYAN-012C-Prep",
                "retrieved_utc": start_utc,
                "machine_readable_candidate_files": file_manifest,
                "excluded_google_docs_conversions": skipped_docs,
                "total_primary_and_revision_records": sum(
                    1 for r in inventory if r["role"] in ("PRIMARY_CANDIDATE", "HISTORICAL_REVISION")
                ),
                "total_independent_evaluation_records": sum(
                    1 for r in inventory if r["role"] == "INDEPENDENT_EVALUATION"
                ),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (OUT_DIR / "unified_candidate_inventory.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in inventory),
        encoding="utf-8",
    )

    # 2. Historical revision mapping (104 revisions)
    hist_mappings = [
        {
            "candidate_id": r["candidate_id"],
            "annotation_id": r["annotation_id"],
            "computed_passage_id": r["computed_passage_id"],
            "target_unit_id": r["target_unit_id"],
            "replaces_store": r["replaces_historical_store"],
            "replaces_historical_passage_id": r["replaces_historical_passage_id"],
            "replaces_historical_annotation_id": r["replaces_historical_annotation_id"],
            "review_status": r["review_status"],
            "change_types": ledger_010c_by_cid.get(r["candidate_id"], {}).get("change_types", []),
        }
        for r in inventory
        if r["role"] == "HISTORICAL_REVISION"
    ]
    (OUT_DIR / "historical_revision_mapping.jsonl").write_text(
        "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in hist_mappings),
        encoding="utf-8",
    )

    # 3. Cross-workstream deduplication & leakage registry
    ref_exact: Dict[str, List[str]] = defaultdict(list)
    ref_norm: Dict[str, List[str]] = defaultdict(list)

    for p in hrp.discover_annotated_store_paths(REPO_ROOT):
        for ln in p.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                obj = json.loads(ln)
                for u in obj.get("units", []):
                    tb = u.get("text_base") or ""
                    if tb:
                        ref_exact[tb].append(f"historical:{p.parent.name}:{obj['passage_id']}")
                        ref_norm[norm_ar(tb)].append(f"historical:{p.parent.name}:{obj['passage_id']}")

    for label, p in [
        ("raw_pool", REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl"),
        ("batch04", IN_BASE / "REFS" / "gold_batch04_passages.jsonl"),
        ("calibration_009B", REPO_ROOT / "_inbox_from_task" / "BAYAN-010A-R1" / "BAYAN-009B_internal_calibration_candidates.jsonl"),
    ]:
        if p.is_file():
            for ln in p.read_text(encoding="utf-8").splitlines():
                if ln.strip():
                    obj = json.loads(ln)
                    for u in obj.get("units", []):
                        disp = u.get("text_base") or u.get("text_display") or ""
                        if disp:
                            tb, _ = project_to_base(disp)
                            ref_exact[tb].append(f"{label}:{obj.get('passage_id') or obj.get('candidate_id')}")
                            ref_norm[norm_ar(tb)].append(f"{label}:{obj.get('passage_id') or obj.get('candidate_id')}")

    # Also BAYAN-007A reference key
    rk_path = IN_BASE / "REFS" / "BAYAN-007A_REFERENCE_KEY.md"
    if rk_path.is_file():
        for ln in rk_path.read_text(encoding="utf-8").splitlines():
            s = re.sub(r"^[\-\*\d\.\>\s#]+", "", ln.strip()).strip()
            if len(re.findall(r"[\u0600-\u06FF]", s)) >= 12:
                try:
                    tb, _ = project_to_base(s)
                    ref_exact[tb].append("benchmark_007A")
                    ref_norm[norm_ar(tb)].append("benchmark_007A")
                except Exception:
                    pass

    # Group inventory by normalized target_text_base
    by_norm_inv: Dict[str, List[dict]] = defaultdict(list)
    for r in inventory:
        if r["target_text_base"]:
            by_norm_inv[norm_ar(r["target_text_base"])].append(r)

    dup_registry: List[dict] = []
    for norm_txt, grp in by_norm_inv.items():
        ext_refs = ref_norm.get(norm_txt, [])
        if len(grp) > 1 or ext_refs:
            roles = {x["role"] for x in grp}
            wss = {x["workstream"] for x in grp}
            if len(grp) == 1 and grp[0]["role"] == "HISTORICAL_REVISION" and any(e.startswith("historical:") for e in ext_refs):
                kind = "EXPECTED_HISTORICAL_REVISION_MATCH"
            elif "INDEPENDENT_EVALUATION" in roles and len(wss - {"BAYAN-011D"}) == 1:
                kind = "EXPECTED_INDEPENDENT_EVAL_OVERLAP"
            elif any(e.startswith(("benchmark_007A", "calibration_009B")) for e in ext_refs):
                kind = "BENCHMARK_OR_CALIBRATION_OVERLAP"
            elif len(grp) > 1:
                kind = "CROSS_WORKSTREAM_DUPLICATE"
            else:
                kind = "EXISTING_POOL_OR_STORE_OVERLAP"

            dup_registry.append({
                "overlap_kind": kind,
                "normalized_text": norm_txt,
                "inventory_records": [
                    {
                        "inventory_id": x["inventory_id"],
                        "workstream": x["workstream"],
                        "role": x["role"],
                        "candidate_id": x["candidate_id"],
                        "computed_passage_id": x["computed_passage_id"],
                        "doc_work_id": x["doc_work_id"],
                    }
                    for x in grp
                ],
                "external_references": sorted(set(ext_refs))[:10],
            })

    (OUT_DIR / "duplicate_registry.jsonl").write_text(
        "".join(json.dumps(d, ensure_ascii=False) + "\n" for d in dup_registry),
        encoding="utf-8",
    )

    # 4. Annotation conflicts (011D vs 011B/011C and any cross-workstream duplicates)
    conflicts: List[dict] = []
    for norm_txt, grp in by_norm_inv.items():
        if len(grp) > 1:
            summaries = []
            for x in grp:
                orig = x["original_record"]
                frames = [
                    a.get("frame", {}).get("frame_type")
                    for it in orig.get("interpretations", [])
                    for loc in it.get("loci", [])
                    for a in loc.get("analyses", [])
                ]
                summaries.append({
                    "inventory_id": x["inventory_id"],
                    "workstream": x["workstream"],
                    "role": x["role"],
                    "review_status": x["review_status"],
                    "confirmed_literal_negative": x["confirmed_literal_negative"],
                    "frames": frames,
                    "locus_count": sum(len(it.get("loci", [])) for it in orig.get("interpretations", [])),
                })
            frame_sets = {tuple(s["frames"]) for s in summaries}
            neg_sets = {s["confirmed_literal_negative"] for s in summaries}
            conflicts.append({
                "normalized_text": norm_txt,
                "has_substantive_disagreement": len(frame_sets) > 1 or len(neg_sets) > 1,
                "records": summaries,
            })

    (OUT_DIR / "annotation_conflicts.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in conflicts),
        encoding="utf-8",
    )

    # 5. Execute actual compiler (strict original + isolated test-approval + commercial-release)
    strict_counts = Counter()
    test_approval_counts = Counter()
    commercial_counts = Counter()
    pydantic_valid = 0
    pydantic_invalid = 0
    restricted_lic_test_count = 0
    quality_queue: List[dict] = []

    for r in inventory:
        orig = r["original_record"]
        try:
            ReviewedCandidateRecord.model_validate(orig)
            pydantic_valid += 1
        except Exception:
            pydantic_invalid += 1

        res_strict = compile_candidate(orig, lexicon_ids=lexicon_ids, commercial_release=False)
        strict_counts[res_strict.outcome] += 1

        # Isolated test-approval copy ONLY for eligible NEEDS_REVIEW candidates
        # (never bypass linguistic unresolved fields or OUT_OF_SCHEMA evidence)
        test_copy = json.loads(json.dumps(orig))
        uf = list(test_copy.get("unresolved_fields") or [])
        has_oos = any(fe.get("status") == "OUT_OF_SCHEMA" for fe in test_copy.get("field_evidence", []))
        lic_only_uf = bool(uf) and all(
            x.startswith("source.license") or x.startswith("source.rights") for x in uf
        )
        if test_copy.get("review_status") == "NEEDS_REVIEW" and not has_oos and (not uf or lic_only_uf):
            test_copy["review_status"] = "APPROVED"
            if lic_only_uf:
                test_copy["unresolved_fields"] = []
                restricted_lic_test_count += 1

        res_test = compile_candidate(test_copy, lexicon_ids=lexicon_ids, commercial_release=False)
        test_approval_counts[res_test.outcome] += 1
        test_reasons = res_test.quarantine["reasons"] if res_test.quarantine else []

        res_comm = compile_candidate(test_copy, lexicon_ids=lexicon_ids, commercial_release=True)
        commercial_counts[res_comm.outcome] += 1

        tech_failures, ling_flags = inspect_quality_risks(
            orig, r["workstream"], res_test.outcome, test_reasons
        )
        if tech_failures or ling_flags:
            quality_queue.append({
                "inventory_id": r["inventory_id"],
                "workstream": r["workstream"],
                "role": r["role"],
                "candidate_id": r["candidate_id"],
                "computed_passage_id": r["computed_passage_id"],
                "doc_work_id": r["doc_work_id"],
                "text_register": r["text_register"],
                "confirmed_technical_failures": tech_failures,
                "heuristic_linguistic_review_flags": ling_flags,
                "compiler_test_outcome": res_test.outcome,
                "compiler_test_quarantine_reasons": test_reasons,
            })

    (OUT_DIR / "quality_review_queue.jsonl").write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in quality_queue),
        encoding="utf-8",
    )

    # Combined-store validation on existing production stores
    comb_rep = validate_combined_stores(
        stores=[
            REPO_ROOT / "data" / "samples",
            REPO_ROOT / "data" / "pilot_50",
            REPO_ROOT / "data" / "wild_batch_01",
            REPO_ROOT / "data" / "wild_batch_02",
            REPO_ROOT / "data" / "gold_batch_03",
        ],
        raw_pool_path=REPO_ROOT / "data" / "raw_pool" / "passages_raw.jsonl",
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        require_non_empty=True,
        expected_license_tier="COMMERCIAL_CORE",
    )

    tech_report = {
        "task": "BAYAN-012C-Prep",
        "total_inventory_records": len(inventory),
        "pydantic_v2_candidate_valid": pydantic_valid,
        "pydantic_v2_candidate_invalid": pydantic_invalid,
        "strict_original_compilation": dict(strict_counts),
        "isolated_test_approval_compilation": dict(test_approval_counts),
        "restricted_licensing_test_artifacts_count": restricted_lic_test_count,
        "commercial_release_gate_on_test_copies": dict(commercial_counts),
        "existing_production_combined_store_valid": comb_rep.is_valid,
        "existing_production_totals": {
            "passages": comb_rep.total_passages,
            "units": comb_rep.total_units,
            "annotations": comb_rep.total_annotations,
            "raw_pool_passages": comb_rep.raw_pool_passages,
        },
        "note": "Temporary test-approval copies are restricted internal technical test artifacts only and never constitute scientific or commercial clearance.",
    }
    (OUT_DIR / "technical_validation_report.json").write_text(
        json.dumps(tech_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 6. Experimental grouping manifest
    work_groups: Dict[str, dict] = {}
    for r in inventory:
        dw = r["doc_work_id"] or "<unknown>"
        g = work_groups.setdefault(dw, {
            "doc_work_id": dw,
            "split_clusters": set(),
            "workstreams": set(),
            "source_origin_class": "SCHOLARLY_TEXTBOOK_REFERENCE" if r["workstream"] in ("BAYAN-010B", "BAYAN-010C") else "NATURALLY_ACQUIRED_OR_WAVE001",
            "candidate_count": 0,
            "has_benchmark_or_calibration_overlap": False,
            "has_independent_eval": False,
        })
        if r["split_cluster_id"]:
            g["split_clusters"].add(r["split_cluster_id"])
        g["workstreams"].add(r["workstream"])
        g["candidate_count"] += 1
        if r["workstream"] == "BAYAN-011D":
            g["has_independent_eval"] = True

    overlap_works = {
        rec["doc_work_id"]
        for d in dup_registry
        if d["overlap_kind"] == "BENCHMARK_OR_CALIBRATION_OVERLAP"
        for rec in d["inventory_records"]
    }
    for dw in overlap_works:
        if dw in work_groups:
            work_groups[dw]["has_benchmark_or_calibration_overlap"] = True

    exp_groups_list = [
        {
            **{k: v for k, v in g.items() if k not in ("split_clusters", "workstreams")},
            "split_clusters": sorted(g["split_clusters"]),
            "workstreams": sorted(g["workstreams"]),
        }
        for g in sorted(work_groups.values(), key=lambda x: x["doc_work_id"])
    ]
    (OUT_DIR / "experimental_grouping_manifest.json").write_text(
        json.dumps(
            {
                "task": "BAYAN-012C-Prep",
                "distinct_source_works": len(exp_groups_list),
                "groups": exp_groups_list,
                "leakage_policy": "Group by doc_work_id + split_cluster_id; isolate SCHOLARLY_TEXTBOOK_REFERENCE from NATURALLY_ACQUIRED_OR_WAVE001; never claim untouched gold test set from flagged benchmark/calibration/eval records.",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    end_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    ws_counts = Counter(r["workstream"] for r in inventory)
    summary = {
        "task": "BAYAN-012C-Prep",
        "start_utc": start_utc,
        "end_utc": end_utc,
        "primary_and_revision_records": sum(1 for r in inventory if r["role"] != "INDEPENDENT_EVALUATION"),
        "historical_revisions_count": len(hist_mappings),
        "independent_evaluation_records": ws_counts["BAYAN-011D"],
        "counts_by_workstream": dict(ws_counts),
        "unique_normalized_targets_primary": len({norm_ar(r["target_text_base"]) for r in inventory if r["role"] != "INDEPENDENT_EVALUATION"}),
        "duplicate_and_overlap_entries": len(dup_registry),
        "overlap_kinds": dict(Counter(d["overlap_kind"] for d in dup_registry)),
        "annotation_conflicts_total": len(conflicts),
        "annotation_conflicts_substantive": sum(1 for c in conflicts if c["has_substantive_disagreement"]),
        "isolated_test_approval_compilation": dict(test_approval_counts),
        "commercial_release_gate": dict(commercial_counts),
        "quality_review_queue_size": len(quality_queue),
        "confirmed_technical_failure_records": sum(1 for q in quality_queue if q["confirmed_technical_failures"]),
        "heuristic_linguistic_flag_records": sum(1 for q in quality_queue if q["heuristic_linguistic_review_flags"]),
    }
    (OUT_DIR / "production_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
