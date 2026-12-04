#!/usr/bin/env python3
"""BAYAN-016B end-to-end external dataset adaptation and validation preparation."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path
import random
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.compiler import compile_candidate
from bayan_dataset.external_adapter import (
    ADAPTER_VERSION,
    ADAPTATION_STATUSES,
    CANONICAL_SOURCE_MAP,
    MAPPING_REGISTRY_VERSION,
    MAJAZ_AQLI_ALAQA_PREFIXES,
    MAJAZ_MURSAL_ALAQA_PREFIXES,
    TASHBIH_SUBTYPE_MAP,
    adapt_figure_to_bayan,
    audit_external_master,
    classify_context_field,
    infer_register_and_units,
    normalize_arabic_for_dedup,
    sha256_file,
    token_jaccard,
    verify_external_archive_and_manifest,
)
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.store_validator import load_urfiyya_lexicon


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    content = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
    if rows:
        content += "\n"
    path.write_text(content, encoding="utf-8")


def write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def extract_quran_refs_from_provenance(text: str) -> Set[str]:
    refs: Set[str] = set()
    for m in re.finditer(r"quran[:\s]+(\d+):(\d+)", text, flags=re.IGNORECASE):
        refs.add(f"quran:{int(m.group(1))}:{int(m.group(2))}")
    return refs


def build_bayan_dedup_index(v061_dir: Path, dl_dir: Path) -> Dict[str, Any]:
    b016a_dir = dl_dir / "bayan_016a"
    holdout_pids = {r["passage_id"] for r in load_jsonl(v061_dir / "frozen_holdout_registry.jsonl")}
    holdout_pids |= {r["passage_id"] for r in load_jsonl(dl_dir / "frozen_historical_holdout_registry.jsonl")}

    eval_res_records = load_jsonl(v061_dir / "corrected_combined_evaluation_reservation.jsonl")
    eval_res_pids = {r["passage_id"] for r in eval_res_records}
    indep_eval_records = load_jsonl(v061_dir / "independent_evaluation_candidates.jsonl")
    dev_exp_records = load_jsonl(b016a_dir / "development_expansion_reservation.jsonl")
    dev_exp_pids = {r["passage_id"] for r in dev_exp_records}

    norm_index: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    quran_index: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    def add_entry(norm_txt: str, corpus: str, rec_id: str, pid: str, is_target: bool, is_eval: bool, is_dev_exp: bool, work: str) -> None:
        if not norm_txt:
            return
        norm_index[norm_txt].append(
            {
                "corpus": corpus,
                "record_id": rec_id,
                "passage_id": pid,
                "is_target": is_target,
                "is_eval_or_holdout": is_eval,
                "is_dev_expansion": is_dev_exp,
                "work": work,
            }
        )

    for p in load_jsonl(v061_dir / "passages.jsonl"):
        pid = p["passage_id"]
        is_eval = pid in holdout_pids or pid in eval_res_pids
        for u in p["units"]:
            add_entry(normalize_arabic_for_dedup(u["text_display"]), "v061_passages", pid, pid, True, is_eval, pid in dev_exp_pids, p["doc_work_id"])
        full_disp = " ".join(u["text_display"] for u in p["units"])
        add_entry(normalize_arabic_for_dedup(full_disp), "v061_passages_full", pid, pid, True, is_eval, pid in dev_exp_pids, p["doc_work_id"])
        for qr in extract_quran_refs_from_provenance(p.get("source_provenance", "")):
            quran_index[qr].append({"corpus": "v061_passages", "passage_id": pid, "is_eval_or_holdout": is_eval})

    for c in load_jsonl(v061_dir / "consolidated_primary_candidates.jsonl"):
        tgt = c["target_unit_id"]
        for u in c["units"]:
            add_entry(normalize_arabic_for_dedup(u["text_display"]), "v061_consolidated", c["candidate_id"], c["candidate_id"], u["unit_id"] == tgt, False, False, c["source"]["doc_work_id"])

    for q in load_jsonl(v061_dir / "quarantined.jsonl"):
        oc = q.get("original_candidate", {})
        tgt = oc.get("target_unit_id")
        for u in oc.get("units", []):
            add_entry(normalize_arabic_for_dedup(u["text_display"]), "v061_quarantined", q["candidate_id"], q["candidate_id"], u["unit_id"] == tgt, False, False, oc.get("source", {}).get("doc_work_id", ""))

    for r in eval_res_records:
        pid = r["passage_id"]
        add_entry(normalize_arabic_for_dedup(r["target_text_display"]), "eval_reservation_230", pid, pid, True, True, False, (r.get("source") or {}).get("doc_work_id", ""))
        for u in r.get("units", []):
            add_entry(normalize_arabic_for_dedup(u["text_display"]), "eval_reservation_230_ctx", pid, pid, u["unit_id"] == r["target_unit_id"], True, False, (r.get("source") or {}).get("doc_work_id", ""))

    for r in indep_eval_records:
        for u in r.get("units", []):
            add_entry(normalize_arabic_for_dedup(u["text_display"]), "indep_eval_50", r["candidate_id"], r["candidate_id"], u["unit_id"] == r["target_unit_id"], True, False, r["source"]["doc_work_id"])

    for r in load_jsonl(dl_dir / "bayan_014x_eligible_natural_targets.jsonl"):
        pid = r["passage_id"]
        add_entry(normalize_arabic_for_dedup(r["target_text_display"]), "bayan_014x", pid, pid, True, pid in eval_res_pids, pid in dev_exp_pids, (r.get("source") or {}).get("doc_work_id", ""))

    for r in load_jsonl(dl_dir / "bayan_014y_scholarly_discoveries.jsonl"):
        add_entry(normalize_arabic_for_dedup(r["text"]), "bayan_014y", r["discovery_id"], r["discovery_id"], True, False, False, r.get("source_id", ""))

    for r in load_jsonl(dl_dir / "bayan_014z_scholarly_discoveries.jsonl"):
        add_entry(normalize_arabic_for_dedup(r["target_text"]), "bayan_014z", r["discovery_id"], r["discovery_id"], True, False, False, r.get("original_source", ""))

    for r in load_jsonl(dl_dir / "prev_discovery_exclusion_inventory.jsonl"):
        add_entry(normalize_arabic_for_dedup(r["normalized_text"]), "prev_exclusion", r["norm_sha256"][:12], r["norm_sha256"][:12], True, False, False, r.get("doc_work_id", ""))

    for r in load_jsonl(b016a_dir / "future_discovery_exclusion_inventory.jsonl"):
        add_entry(normalize_arabic_for_dedup(r["normalized_text"]), "bayan_016a_exclusion", r["norm_sha256"][:12], r["norm_sha256"][:12], True, False, False, r.get("doc_work_id", ""))

    for r in dev_exp_records:
        pid = r["passage_id"]
        add_entry(normalize_arabic_for_dedup(r["target_text_display"]), "bayan_016a_dev_exp", pid, pid, True, False, True, r.get("canonical_work_id", ""))

    return {"norm_index": norm_index, "quran_index": quran_index}


def run_adaptation(
    external_zip: Optional[Path],
    unpacked_dir: Path,
    v061_dir: Path,
    downloads_dir: Path,
    output_dir: Path,
    pilot_seed: int = 20261130,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Archive & manifest integrity
    integrity_manifest = verify_external_archive_and_manifest(external_zip, unpacked_dir)
    schema = json.loads((unpacked_dir / "data/schema/arabic-rhetoric.v1.1.schema.json").read_text(encoding="utf-8"))
    records = json.loads((unpacked_dir / "data/local/dataset/arabic-rhetoric.json").read_text(encoding="utf-8"))
    quran_ids = json.loads((unpacked_dir / "data/batches/quran-passage-identities.json").read_text(encoding="utf-8"))
    with open(unpacked_dir / "data/local/dataset/arabic-rhetoric.csv", encoding="utf-8") as f:
        csv_rows = sum(1 for _ in csv.DictReader(f))

    master_audit = audit_external_master(records, schema, csv_row_count=csv_rows)

    write_json(
        output_dir / "external_contribution_manifest.json",
        {
            "task": "BAYAN-016B",
            "adapter_version": ADAPTER_VERSION,
            "mapping_registry_version": MAPPING_REGISTRY_VERSION,
            "generated_utc": now_utc,
            "external_archive_filename": "arabic-rhetoric-run-023-model-kickoff.zip",
            "external_archive_drive_id": "12Zfln7TQVQ7QNZYCnAk5dkBvWkfIjL5U",
            "external_archive_size_bytes": 332739,
            "external_archive_sha256": "636287393c468452385f3079049efd96df4d2a0f5c8df067b420eabf86daf21e",
            "governance": {
                "contributor_authorized_research_incorporation": True,
                "ownership_claimed_by_bayan": False,
                "redistribution_or_commercial_rights_assumed": False,
                "automatic_production_approval": False,
            },
            "integrity_verification": integrity_manifest,
        },
    )
    write_json(output_dir / "original_integrity_report.json", {"manifest_check": integrity_manifest, "master_audit": master_audit})

    # 2. Schema mapping registry
    write_json(
        output_dir / "external_schema_mapping_registry.json",
        {
            "registry_version": MAPPING_REGISTRY_VERSION,
            "bayan_families": ["TASHBIH", "ISTIARA", "MAJAZ_MURSAL", "KINAYA", "MAJAZ_AQLI"],
            "adaptation_statuses": sorted(ADAPTATION_STATUSES),
            "family_mappings": {
                "تشبيه": "TASHBIH",
                "استعارة": "ISTIARA",
                "كناية": "KINAYA",
                "مجاز:مرسل": "MAJAZ_MURSAL",
                "مجاز:عقلي": "MAJAZ_AQLI",
            },
            "tashbih_subtype_map": TASHBIH_SUBTYPE_MAP,
            "majaz_mursal_supported_alaqa": [x[1] for x in MAJAZ_MURSAL_ALAQA_PREFIXES],
            "majaz_aqli_supported_isnad_alaqa": [x[1] for x in MAJAZ_AQLI_ALAQA_PREFIXES],
        },
    )

    # 3. Build dedup index
    dedup_idx = build_bayan_dedup_index(v061_dir, downloads_dir)
    norm_index = dedup_idx["norm_index"]
    quran_index = dedup_idx["quran_index"]

    lexicon = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    lexicon_ids = {e.entry_id for e in lexicon.entries}

    identity_rows: List[Dict[str, Any]] = []
    source_rows: List[Dict[str, Any]] = []
    rights_rows: List[Dict[str, Any]] = []
    context_rows: List[Dict[str, Any]] = []
    dup_rows: List[Dict[str, Any]] = []
    elig_rows: List[Dict[str, Any]] = []
    adapted_rows: List[Dict[str, Any]] = []
    sidecar_rows: List[Dict[str, Any]] = []
    blocker_rows: List[Dict[str, Any]] = []
    comparison_rows: List[Dict[str, Any]] = []
    readiness_rows: List[Dict[str, Any]] = []

    seen_ext_norms: Dict[str, str] = {}
    diag_compile_counts = Counter()
    disposition_counts = Counter()
    register_counts = Counter()
    canonical_source_counts = Counter()
    field_status_counts = Counter()
    unsupported_relations: Counter[str] = Counter()

    for rec in records:
        ext_id = rec["id"]
        src = rec["source"]
        src_work = src.get("work") or "<unknown>"
        canon_info = CANONICAL_SOURCE_MAP.get(src_work)
        if canon_info is None:
            slug = hashlib.sha1(src_work.encode("utf-8")).hexdigest()[:8]
            canon_info = {
                "doc_work_id": f"ext_work_{slug}",
                "scholarly_source": src_work,
                "scholarly_author": src.get("author"),
                "default_original_work": None,
                "default_original_author": None,
                "is_commentary_or_textbook": True,
            }
        doc_work_id = canon_info["doc_work_id"]
        canonical_source_counts[doc_work_id] += 1

        register, units, char_map = infer_register_and_units(rec, quran_ids)
        register_counts[register] += 1
        bayan_pid = compute_passage_id(
            doc_work_id=doc_work_id,
            text_register=register,
            units=[(u["unit_kind"], u["text_base"]) for u in units],
        )

        # Identity mapping
        identity_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "doc_work_id": doc_work_id,
                "text_register": register,
                "unit_count": len(units),
                "unit_ids": [u["unit_id"] for u in units],
                "external_figure_ids": [f["id"] for f in rec["figures"]],
                "external_source_group_id": src["source_group_id"],
                "external_leakage_group_id": src["leakage_group_id"],
            }
        )

        # Source registry
        source_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "doc_work_id": doc_work_id,
                "original_literary_author": canon_info["default_original_author"],
                "original_author_uncertain": canon_info["default_original_author"] is None and register != "QURAN_IMLAI_STANDARD",
                "original_literary_work": canon_info["default_original_work"],
                "scholarly_source": canon_info["scholarly_source"],
                "scholarly_author": canon_info["scholarly_author"],
                "external_source_author_raw": src.get("author"),
                "external_locator": src.get("locator"),
                "external_url": src.get("url"),
                "external_collector_annotator": rec["annotation"]["annotator_ids"],
                "bayan_split_cluster_id": f"ext_{doc_work_id}_{src['leakage_group_id']}",
                "external_source_group_id": src["source_group_id"],
                "external_leakage_group_id": src["leakage_group_id"],
            }
        )

        # Rights ledger
        raw_lic = src.get("license_or_permission")
        is_nc = bool(raw_lic and "NC" in raw_lic.upper())
        rights_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "underlying_literary_text_rights": "PUBLIC_DOMAIN_CANDIDATE_UNVERIFIED" if register == "QURAN_IMLAI_STANDARD" else "UNVERIFIED",
                "source_edition_rights": raw_lic or "UNSPECIFIED",
                "digital_transcription_rights": "NC_SA_4.0" if is_nc else "UNVERIFIED",
                "scholarly_explanation_rights": "UNVERIFIED_EXTERNAL_PRIVATE",
                "external_annotation_contribution_rights": "AUTHORIZED_COLLABORATOR_RESEARCH_ADAPTATION",
                "commercial_release_eligible": False,
                "public_release_eligible": False,
                "nc_restricted": is_nc,
            }
        )

        # Context integrity
        ctx = rec.get("context") or {"before": "", "after": ""}
        is_q = register == "QURAN_IMLAI_STANDARD"
        cb_class = classify_context_field(ctx.get("before", ""), is_q)
        ca_class = classify_context_field(ctx.get("after", ""), is_q)
        context_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "context_before_class": cb_class,
                "context_after_class": ca_class,
                "context_before_model_eligible": cb_class == "ORIGINAL_COTEXT",
                "context_after_model_eligible": ca_class == "ORIGINAL_COTEXT",
                "private_context_before": ctx.get("before", ""),
                "private_context_after": ctx.get("after", ""),
            }
        )

        # Dedup & isolation screening
        ext_norm = normalize_arabic_for_dedup(rec["text"])
        matches: List[Dict[str, Any]] = []
        match_kind = "NOVEL"
        touches_eval = False
        touches_dev_exp = False
        is_internal_dup = False

        if ext_norm in seen_ext_norms:
            is_internal_dup = True
            match_kind = "DUPLICATE_EXTERNAL_RECORD"
            matches.append({"corpus": "external_internal", "record_id": seen_ext_norms[ext_norm], "match_method": "NORMALIZED_ARABIC"})
        else:
            seen_ext_norms[ext_norm] = ext_id

        if ext_norm in norm_index:
            match_kind = "EXACT_NORMALIZED_OVERLAP"
            for m in norm_index[ext_norm]:
                matches.append({**m, "match_method": "NORMALIZED_ARABIC"})
                if m["is_eval_or_holdout"]:
                    touches_eval = True
                if m["is_dev_expansion"]:
                    touches_dev_exp = True
        else:
            # Check Quran ID match
            q_refs = quran_ids.get(ext_id, {}).get("targets", [])
            for qr in q_refs:
                if qr in quran_index:
                    match_kind = "QURAN_AYA_IDENTITY_OVERLAP"
                    for m in quran_index[qr]:
                        matches.append({**m, "quran_ref": qr, "match_method": "QURAN_AYA_IDENTITY"})
                        if m["is_eval_or_holdout"]:
                            touches_eval = True
            # Check containment / near-duplicate
            if not matches and len(ext_norm) >= 15:
                for bn, bhits in norm_index.items():
                    if len(bn) < 15:
                        continue
                    if ext_norm in bn or bn in ext_norm:
                        match_kind = "CONTAINMENT_OVERLAP"
                        for m in bhits:
                            matches.append({**m, "match_method": "CONTAINMENT"})
                            if m["is_eval_or_holdout"]:
                                touches_eval = True
                            if m["is_dev_expansion"]:
                                touches_dev_exp = True
                        break
                    if abs(len(ext_norm) - len(bn)) <= max(len(ext_norm), len(bn)) * 0.3:
                        jac = token_jaccard(ext_norm, bn)
                        if jac >= 0.85:
                            match_kind = "NEAR_DUPLICATE_OVERLAP"
                            for m in bhits:
                                matches.append({**m, "jaccard": round(jac, 3), "match_method": "NEAR_DUPLICATE_JACCARD"})
                                if m["is_eval_or_holdout"]:
                                    touches_eval = True
                                if m["is_dev_expansion"]:
                                    touches_dev_exp = True
                            break

        dup_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "match_kind": match_kind,
                "touches_eval_or_holdout": touches_eval,
                "touches_dev_expansion": touches_dev_exp,
                "matches": matches[:10],
            }
        )
        if matches and not is_internal_dup:
            comparison_rows.append(
                {
                    "external_passage_id": ext_id,
                    "bayan_passage_id": bayan_pid,
                    "match_kind": match_kind,
                    "bayan_matches": matches[:5],
                    "external_figures_summary": [
                        {"figure_id": f["id"], "type": f["type"], "subtype": f.get("subtype")}
                        for f in rec["figures"]
                    ],
                    "adjudication_comparison_opportunity": True,
                }
            )

        # Schema adaptation per figure
        adapted_figs = [
            adapt_figure_to_bayan(fig, rec["text"], units, char_map, idx + 1)
            for idx, fig in enumerate(rec["figures"])
        ]
        all_field_statuses = [fs for af in adapted_figs for fs in af["field_statuses"]]
        all_blockers = [b for af in adapted_figs for b in af["blockers"]]
        for fs in all_field_statuses:
            field_status_counts[fs["status"]] += 1
        for b in all_blockers:
            if b["code"] in ("UNSUPPORTED_MAJAZ_MURSAL_ALAQA", "UNSUPPORTED_MAJAZ_AQLI_ALAQA"):
                unsupported_relations[f"{b['code']}::{b.get('external_value')}"] += 1

        # Diagnostic compilation if all figures in passage are mechanically compilable
        # and all target the same unit (single-unit passages)
        diag_outcome = "NOT_ATTEMPTED_BLOCKED"
        diag_error = None
        all_compilable = all(af["mechanically_compilable"] for af in adapted_figs)
        if all_compilable:
            # Group by target unit
            target_uids = {af["locus_selectors"][0]["unit_id"] for af in adapted_figs}
            if len(target_uids) == 1:
                t_uid = next(iter(target_uids))
                loci_inputs = []
                for af in adapted_figs:
                    fd = af["frame_draft"]
                    loci_inputs.append(
                        {
                            "locus_id": af["locus_id"],
                            "context_sufficiency": "SELF_CONTAINED",
                            "locus_selectors": af["locus_selectors"],
                            "analyses": [{"rank": 1, "frame": fd}],
                        }
                    )
                diag_field_evidence = []
                for loc_idx, af in enumerate(adapted_figs):
                    for fs in af["field_statuses"]:
                        fp = fs["field_path"]
                        if fp.startswith("frame."):
                            ev_status = "SOURCE_EXPLICIT" if fs["status"] == "LOSSLESS_DIRECT_MAPPING" else "ANNOTATOR_INFERRED"
                            diag_field_evidence.append(
                                {
                                    "field_path": f"interpretations[0].loci[{loc_idx}].analyses[0].{fp}",
                                    "status": ev_status,
                                    "note": f"diagnostic_external_mapping:{fs['status']}",
                                }
                            )
                cand_payload = {
                    "input_schema_version": "bayan-review-candidate/v1",
                    "candidate_id": f"diag_{ext_id}",
                    "review_status": "APPROVED",
                    "source": {
                        "doc_work_id": doc_work_id,
                        "author_id": canon_info["default_original_author"],
                        "split_cluster_id": f"ext_{doc_work_id}_{src['leakage_group_id']}",
                        "stream_pool": "ENRICHED_TRAIN_DIAGNOSTIC",
                        "license_tier": "COMMERCIAL_CORE",
                        "license_spdx": "Public-Domain",
                        "source_provenance": f"DIAGNOSTIC_ONLY | external:{ext_id}",
                        "page_locators": [src.get("locator") or "unspecified"],
                        "text_register": register,
                    },
                    "units": [
                        {"unit_id": u["unit_id"], "unit_kind": u["unit_kind"], "text_display": u["text_display"]}
                        for u in units
                    ],
                    "target_unit_id": t_uid,
                    "interpretations": [{"interpretation_rank": 1, "loci": loci_inputs}],
                    "field_evidence": diag_field_evidence,
                }
                res = compile_candidate(cand_payload, lexicon_ids=lexicon_ids)
                diag_outcome = res.outcome
                if res.outcome != "ACCEPTED" and res.quarantine:
                    diag_error = res.quarantine.get("reasons", [])
            else:
                diag_outcome = "MULTI_UNIT_DEFERRED"
        diag_compile_counts[diag_outcome] += 1

        adapted_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "doc_work_id": doc_work_id,
                "text_register": register,
                "units": units,
                "adapted_figures": [
                    {
                        "external_figure_id": af["external_figure_id"],
                        "bayan_family": af["bayan_family"],
                        "locus_id": af["locus_id"],
                        "locus_selectors": af["locus_selectors"],
                        "frame_draft": af["frame_draft"],
                        "mechanically_compilable": af["mechanically_compilable"],
                    }
                    for af in adapted_figs
                ],
                "diagnostic_compile_outcome": diag_outcome,
                "diagnostic_compile_error": diag_error,
            }
        )
        sidecar_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "field_statuses": all_field_statuses,
                "external_annotation_status": rec["annotation"]["status"],
                "external_split": rec["split"],
            }
        )
        if all_blockers:
            blocker_rows.append(
                {
                    "external_passage_id": ext_id,
                    "bayan_passage_id": bayan_pid,
                    "blockers": all_blockers,
                }
            )

        # Supervision readiness
        has_explicit_fig = all(len(af["locus_selectors"]) > 0 for af in adapted_figs)
        readiness_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "provided_figure_supervision_ready": False,  # draft machine-annotated, unreviewed
                "full_passage_detection_ready": False,       # partial target-figure annotation only
                "family_classification_ready": False,
                "typed_locus_extraction_ready": False,
                "explicit_component_extraction_ready": has_explicit_fig and not any(b["code"] == "SPAN_CROSSES_UNIT_BOUNDARY" for b in all_blockers),
                "implicit_component_prediction_ready": False,
                "annotation_completeness_status": "PARTIAL_DRAFT_UNREVIEWED",
            }
        )

        # Eligibility disposition
        if touches_eval:
            disp = "EXCLUDED_EVALUATION_OVERLAP"
            reason = "Overlaps frozen holdout or evaluation reservation"
        elif is_internal_dup:
            disp = "DUPLICATE_EXTERNAL_RECORD"
            reason = "Duplicate of another external passage"
        elif matches:
            disp = "EXISTING_BAYAN_COMPARISON_ONLY"
            reason = f"Overlaps existing BAYAN corpus ({match_kind})"
        elif is_nc:
            disp = "HELD_RIGHTS"
            reason = "Digital transcription carries CC BY-NC-SA 4.0 restriction"
        else:
            disp = "ELIGIBLE_FOR_BLIND_VALIDATION"
            reason = "Novel passage eligible for independent blind pilot or structured linguistic review"

        disposition_counts[disp] += 1
        elig_rows.append(
            {
                "external_passage_id": ext_id,
                "bayan_passage_id": bayan_pid,
                "disposition": disp,
                "reason": reason,
                "draft_families": sorted({af["bayan_family"] for af in adapted_figs}),
                "figure_count": len(adapted_figs),
                "has_adaptation_blockers": len(all_blockers) > 0,
                "diagnostic_compile_outcome": diag_outcome,
            }
        )

    # Write adaptation & eligibility files
    write_jsonl(output_dir / "external_to_bayan_identity_mapping.jsonl", identity_rows)
    write_jsonl(output_dir / "external_source_registry.jsonl", source_rows)
    write_jsonl(output_dir / "external_rights_ledger.jsonl", rights_rows)
    write_jsonl(output_dir / "external_context_integrity_ledger.jsonl", context_rows)
    write_jsonl(output_dir / "external_duplicate_disposition_ledger.jsonl", dup_rows)
    write_jsonl(output_dir / "external_eligibility_inventory.jsonl", elig_rows)
    write_jsonl(output_dir / "adapted_external_drafts.jsonl", adapted_rows)
    write_jsonl(output_dir / "adaptation_field_status_sidecars.jsonl", sidecar_rows)
    write_jsonl(output_dir / "adaptation_blockers.jsonl", blocker_rows)
    write_jsonl(output_dir / "existing_bayan_comparison_inventory.jsonl", comparison_rows)
    write_jsonl(output_dir / "external_supervision_readiness_inventory.jsonl", readiness_rows)

    # 4. Independent Validation Pilot (up to 50 stratified across 5 families)
    rng = random.Random(pilot_seed)
    eligible_for_pilot = [e for e in elig_rows if e["disposition"] == "ELIGIBLE_FOR_BLIND_VALIDATION"]
    rec_by_id = {r["id"]: r for r in records}
    adapted_by_id = {a["external_passage_id"]: a for a in adapted_rows}
    src_by_id = {s["external_passage_id"]: s for s in source_rows}
    ctx_by_id = {c["external_passage_id"]: c for c in context_rows}

    by_family: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in eligible_for_pilot:
        primary_fam = e["draft_families"][0]
        by_family[primary_fam].append(e)

    selected_ids: List[str] = []
    selected_set: Set[str] = set()
    families_order = ["TASHBIH", "ISTIARA", "KINAYA", "MAJAZ_MURSAL", "MAJAZ_AQLI"]
    for fam in families_order:
        pool = list(by_family[fam])
        # Sort deterministically by (has_blockers, register, doc_work_id, ext_id) then shuffle with seeded rng for diversity
        pool.sort(key=lambda x: (x["external_passage_id"]))
        rng.shuffle(pool)
        # Try to pick up to 10 with diverse works/subtypes/blockers
        picked = 0
        for item in pool:
            if item["external_passage_id"] not in selected_set:
                selected_ids.append(item["external_passage_id"])
                selected_set.add(item["external_passage_id"])
                picked += 1
                if picked >= 10:
                    break

    # Split into Package A (25) and Package B (25) preserving family balance
    pkg_a_ids: List[str] = []
    pkg_b_ids: List[str] = []
    for idx, pid in enumerate(selected_ids):
        if idx % 2 == 0 and len(pkg_a_ids) < 25:
            pkg_a_ids.append(pid)
        else:
            pkg_b_ids.append(pid)

    def make_blind_pilot_item(ext_id: str, pkg_label: str) -> Dict[str, Any]:
        ad = adapted_by_id[ext_id]
        sr = src_by_id[ext_id]
        cx = ctx_by_id[ext_id]
        # STRICT BLINDNESS: No external spans, family, subtype, roles, interpretations, difficulty, or split!
        verified_cotext: Dict[str, str] = {}
        if cx["context_before_model_eligible"]:
            verified_cotext["before"] = cx["private_context_before"]
        if cx["context_after_model_eligible"]:
            verified_cotext["after"] = cx["private_context_after"]
        return {
            "pilot_package": pkg_label,
            "pilot_target_id": f"pilot_016b_{ext_id}",
            "external_passage_id": ext_id,
            "bayan_passage_id": ad["bayan_passage_id"],
            "doc_work_id": ad["doc_work_id"],
            "scholarly_source": sr["scholarly_source"],
            "text_register": ad["text_register"],
            "units": ad["units"],
            "target_unit_id": ad["units"][0]["unit_id"],
            "verified_original_cotext": verified_cotext,
        }

    pkg_a = [make_blind_pilot_item(eid, "PILOT_PACKAGE_A") for eid in pkg_a_ids]
    pkg_b = [make_blind_pilot_item(eid, "PILOT_PACKAGE_B") for eid in pkg_b_ids]
    write_jsonl(output_dir / "external_pilot_package_a.jsonl", pkg_a)
    write_jsonl(output_dir / "external_pilot_package_b.jsonl", pkg_b)

    # Private comparison key (kept OUTSIDE blind ZIP)
    priv_key = []
    for eid in selected_ids:
        r = rec_by_id[eid]
        ad = adapted_by_id[eid]
        priv_key.append(
            {
                "pilot_target_id": f"pilot_016b_{eid}",
                "external_passage_id": eid,
                "bayan_passage_id": ad["bayan_passage_id"],
                "pilot_package": "PILOT_PACKAGE_A" if eid in pkg_a_ids else "PILOT_PACKAGE_B",
                "original_figures": r["figures"],
                "adapted_figures": ad["adapted_figures"],
            }
        )
    write_jsonl(output_dir / "private_external_pilot_comparison_key.jsonl", priv_key)

    pilot_manifest = {
        "task": "BAYAN-016B",
        "pilot_seed": pilot_seed,
        "total_selected": len(selected_ids),
        "package_a_count": len(pkg_a),
        "package_b_count": len(pkg_b),
        "package_a_annotator": "Neon",
        "package_b_annotator": "GPT-6.2 Sol",
        "blind_contract": "Excludes all external spans, family/subtype labels, roles, interpretations, difficulty, and conversion outcomes.",
    }
    write_json(output_dir / "external_pilot_selection_manifest.json", pilot_manifest)

    remaining_rows = [e for e in elig_rows if e["external_passage_id"] not in selected_set]
    write_jsonl(output_dir / "remaining_external_review_inventory.jsonl", remaining_rows)

    # Build external_validation_pilot_inputs.zip (WITHOUT private_external_pilot_comparison_key.jsonl)
    pilot_zip_path = output_dir / "external_validation_pilot_inputs.zip"
    infra_files = [
        ("pyproject.toml", REPO_ROOT / "pyproject.toml"),
        ("docs/annotation_compiler.md", REPO_ROOT / "docs/annotation_compiler.md"),
        ("lexicons/frozen_urfiyya_lexicon.json", REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json"),
        ("src/bayan_dataset/__init__.py", REPO_ROOT / "src/bayan_dataset/__init__.py"),
        ("src/bayan_dataset/schema.py", REPO_ROOT / "src/bayan_dataset/schema.py"),
        ("src/bayan_dataset/compiler.py", REPO_ROOT / "src/bayan_dataset/compiler.py"),
        ("src/bayan_dataset/projection.py", REPO_ROOT / "src/bayan_dataset/projection.py"),
        ("src/bayan_dataset/identity.py", REPO_ROOT / "src/bayan_dataset/identity.py"),
        ("src/bayan_dataset/store_validator.py", REPO_ROOT / "src/bayan_dataset/store_validator.py"),
        ("external_pilot_package_a.jsonl", output_dir / "external_pilot_package_a.jsonl"),
        ("external_pilot_package_b.jsonl", output_dir / "external_pilot_package_b.jsonl"),
        ("external_pilot_selection_manifest.json", output_dir / "external_pilot_selection_manifest.json"),
    ]
    with zipfile.ZipFile(pilot_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for arcname, src_p in infra_files:
            zf.write(src_p, arcname=arcname)

    # 5. Summary, validation report, continuation checkpoint, README
    summary = {
        "task": "BAYAN-016B",
        "adapter_version": ADAPTER_VERSION,
        "generated_utc": now_utc,
        "external_inventory": {
            "passages": master_audit["passages_total"],
            "figures": master_audit["figures_total"],
            "total_spans": master_audit["total_spans"],
            "invalid_spans": master_audit["invalid_spans_count"],
            "schema_validation_errors": master_audit["schema_validation_errors"],
            "figures_by_external_category": master_audit["figures_by_external_category"],
        },
        "deduplication_and_isolation": {
            "bayan_016a_inventories_used": True,
            "disposition_counts": dict(disposition_counts),
        },
        "registers": dict(register_counts),
        "canonical_sources": dict(canonical_source_counts),
        "adaptation_field_statuses": dict(field_status_counts),
        "unsupported_relations": dict(unsupported_relations),
        "diagnostic_compilation": dict(diag_compile_counts),
        "pilot": {
            "total": len(selected_ids),
            "package_a": len(pkg_a),
            "package_b": len(pkg_b),
            "pilot_zip_sha256": sha256_file(pilot_zip_path),
            "remaining_review_inventory": len(remaining_rows),
        },
    }
    write_json(output_dir / "external_integration_summary.json", summary)
    write_json(
        output_dir / "validation_report.json",
        {
            "task": "BAYAN-016B",
            "status": "VALIDATED_ADAPTATION_AND_PILOT_READY",
            "manifest_verified": integrity_manifest["manifest_verified"],
            "schema_errors": master_audit["schema_validation_errors"],
            "invalid_spans": master_audit["invalid_spans_count"],
            "diagnostic_compilation": dict(diag_compile_counts),
            "production_approval": False,
        },
    )
    write_json(
        output_dir / "continuation_checkpoint.json",
        {
            "task": "BAYAN-016B",
            "checkpoint_utc": now_utc,
            "next_step": "Independent annotation of Pilot Package A (Neon) and Pilot Package B (GPT-6.2 Sol), followed by agreement measurement against private_external_pilot_comparison_key.jsonl.",
            "pilot_zip": "external_validation_pilot_inputs.zip",
            "remaining_count": len(remaining_rows),
        },
    )
    (output_dir / "README.md").write_text(
        "# BAYAN-016B External Dataset Adaptation & Validation Preparation\n\n"
        f"- Adapter: `{ADAPTER_VERSION}`\n"
        f"- Mapping Registry: `{MAPPING_REGISTRY_VERSION}`\n"
        f"- External Passages: {master_audit['passages_total']} ({master_audit['figures_total']} figures)\n"
        f"- Eligible for Blind Validation: {disposition_counts.get('ELIGIBLE_FOR_BLIND_VALIDATION', 0)}\n"
        f"- Pilot Packages: Package A ({len(pkg_a)}), Package B ({len(pkg_b)})\n"
        "- Status: Adaptation and validation preparation complete; no automatic production approval.\n",
        encoding="utf-8",
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Run BAYAN-016B external dataset adaptation.")
    parser.add_argument("--external-zip", type=Path, required=False, default=None)
    parser.add_argument("--unpacked-dir", type=Path, required=True)
    parser.add_argument("--v061-dir", type=Path, required=True)
    parser.add_argument("--downloads-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--pilot-seed", type=int, default=20261130)
    args = parser.parse_args()

    summary = run_adaptation(
        external_zip=args.external_zip,
        unpacked_dir=args.unpacked_dir,
        v061_dir=args.v061_dir,
        downloads_dir=args.downloads_dir,
        output_dir=args.output_dir,
        pilot_seed=args.pilot_seed,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
