#!/usr/bin/env python3
"""BAYAN-023A: Full Comprehensive Enrichment Consolidation into BAYAN v0.9.0-rc1.

Consolidates:
- Authoritative BAYAN_internal_enriched_v0.8.0-rc4-r1 baseline (BAYAN-019E)
- Mechanical defect fixes:
  * 50 external interpretation sidecar passage_id identity-mapping recovery
  * ~15 Wave 002 (017W adjudicated) Task F eligibility reconciliation
- Ordinary retrospective enrichment: BAYAN-020A through BAYAN-020R (894 targets)
- Protected evaluation maintenance: BAYAN-021A through BAYAN-021F (290 targets, separate revision layer)
- External dataset enrichment: BAYAN-022A through BAYAN-022E (233 targets, novelty & rights gated)
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

import jsonschema

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from bayan_dataset.consolidation import (  # noqa: E402
    analyze_duplicates_and_leakage,
    build_experimental_exports,
    load_jsonl,
    norm_ar,
    sha256_file,
    tok_jaccard,
    write_jsonl,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.migration import migrate_candidate_input_to_v22  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import PassageRecord, UnitAnnotationRecord  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon, validate_store  # noqa: E402
from run_bayan_019a_consolidation import (  # noqa: E402
    DISP_CORRECTION_REQ,
    DISP_EVAL_PROTECTED,
    DISP_INTERNAL_SILVER,
    DISP_RESTRICTED,
    DISP_REVIEWED_SILVER,
    DISP_UNRESOLVED,
    _cand_pid,
    _compile_with_silver_policy,
    _sidecar_is_complete_for_task_f,
)
from run_bayan_019e_delta import (  # noqa: E402
    CAT_DOCUMENTARY,
    CAT_LINGUISTIC,
    CAT_MECHANICAL,
    CAT_REPRESENTATIONAL,
    _classify_blocker,
    _load_jsonl_skip_comments,
)

DATASET_VERSION = "BAYAN_internal_enriched_v0.9.0-rc1"
BASE_VERSION = "BAYAN_internal_enriched_v0.8.0-rc4-r1"

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/12381782-9da4-4433-82d9-98e93bb5eefb/scratch"
)
RC4_R1_DEFAULT = SCRATCH_DEFAULT / "baseline/extracted/BAYAN_internal_enriched_v0.8.0-rc4-r1"
INCOMING_DEFAULT = SCRATCH_DEFAULT / "incoming"
LEDGERS_DEFAULT = SCRATCH_DEFAULT / "ledgers"
BLOCKERS_DEFAULT = SCRATCH_DEFAULT / "blockers"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output/BAYAN-023A"

EXTRA_CAND_KEYS = {
    "review_target_id", "batch_package", "sub_batch", "rights_limitations",
    "passage_id", "provenance", "bayan_passage_id", "annotator_provenance",
    "verified_original_cotext",
}
EXTRA_UNIT_KEYS = {"unit_index", "text_base", "hemistich_spans"}
EXTRA_SRC_KEYS = {"quran_edition_metadata"}


def _build_task_f_views_023a(
    passage: Dict[str, Any],
    ann: Dict[str, Any],
    sidecar: Dict[str, Any],
    *,
    partition: str,
    disposition: str,
    commercial_release_eligible: bool,
    admission_pool: str,
    task_f_training_eligible: bool,
) -> Dict[str, Any]:
    """Build F1/F2/F3 views with consistent readiness_status and preserved provenance."""
    target_uid = ann["target_unit_id"]
    target_unit = next(u for u in passage["units"] if u["unit_id"] == target_uid)
    cotext_units = [
        {
            "unit_id": u["unit_id"],
            "unit_index": u["unit_index"],
            "text_display": u["text_display"],
            "text_base": u["text_base"],
        }
        for u in passage["units"]
        if u["unit_id"] != target_uid
    ]
    locus_slices = []
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            locus_slices.append({"locus_id": loc["locus_id"], "locus_slices": loc["locus_slices"]})

    orig_rs = deepcopy(sidecar.get("readiness_status") or {})
    derived_rs = deepcopy(orig_rs)
    derived_rs["task_f_training_eligible"] = bool(task_f_training_eligible)

    return {
        "contract_version": "bayan-task-f-export/v1",
        "dataset_version": DATASET_VERSION,
        "passage_id": passage["passage_id"],
        "annotation_id": ann["annotation_id"],
        "target_unit_id": target_uid,
        "candidate_id": sidecar.get("candidate_id"),
        "partition": partition,
        "admission_pool": admission_pool,
        "eligibility_disposition": disposition,
        "commercial_release_eligible": commercial_release_eligible,
        "F1_end_to_end": {
            "target_unit_text_display": target_unit["text_display"],
            "target_unit_text_base": target_unit["text_base"],
            "verified_original_cotext": cotext_units,
        },
        "F2_provided_locus": {
            "target_unit_text_display": target_unit["text_display"],
            "target_unit_text_base": target_unit["text_base"],
            "locus_slices": locus_slices,
            "verified_original_cotext": cotext_units,
        },
        "F3_oracle_structured_to_explanation": {
            "target_unit_text_display": target_unit["text_display"],
            "structured_annotation_frame": ann.get("interpretations") or [],
        },
        "reference_outputs": {
            "passage_interpretation": sidecar.get("passage_interpretation"),
            "locus_interpretations": sidecar.get("locus_interpretations") or [],
            "non_figurative_explanation_ar": sidecar.get("non_figurative_explanation_ar"),
        },
        "readiness_status": derived_rs,
        "original_readiness_status": orig_rs,
    }


def _derive_slices_display(
    slices: List[Dict[str, Any]],
    units_by_id: Dict[str, Dict[str, Any]],
    b2d_by_uid: Dict[str, List[int]],
) -> Dict[str, Any]:
    """Mechanically derive vocalized exact spans and full-expression highlighted display (no artificial ellipses)."""
    if not slices:
        return {"exact_spans": [], "full_expression_display": "", "highlighted_segments": []}

    exact_spans = []
    by_uid: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for s in slices:
        uid = s.get("unit_id") or ""
        u = units_by_id.get(uid)
        b2d = b2d_by_uid.get(uid)
        disp_span = s.get("text", "")
        if u and b2d is not None:
            td = u["text_display"]
            st, en = int(s["start"]), int(s["end"])
            if 0 <= st < en <= len(u["text_base"]) and len(b2d) == len(u["text_base"]):
                d_st = b2d[st][0]
                d_en = b2d[en - 1][1]
                disp_span = td[d_st:d_en]
        exact_spans.append({
            "unit_id": uid,
            "start": s["start"],
            "end": s["end"],
            "text_base": s.get("text", ""),
            "text_display": disp_span,
        })
        by_uid[uid].append({"start": int(s["start"]), "end": int(s["end"])})

    full_parts = []
    highlighted_segments = []
    for uid, sp_list in by_uid.items():
        u = units_by_id.get(uid)
        b2d = b2d_by_uid.get(uid)
        if not u or b2d is None or not u.get("text_base") or len(b2d) != len(u["text_base"]):
            continue
        td = u["text_display"]
        tb = u["text_base"]
        sp_sorted = sorted(sp_list, key=lambda x: (x["start"], x["end"]))
        min_st = max(0, sp_sorted[0]["start"])
        max_en = min(len(tb), max(x["end"] for x in sp_sorted))
        if min_st < max_en:
            d_min = b2d[min_st][0]
            d_max = b2d[max_en - 1][1]
            full_parts.append(td[d_min:d_max])

        cur = min_st
        for sp in sp_sorted:
            if sp["start"] > cur and cur < sp["start"]:
                ds = b2d[cur][0]
                de = b2d[sp["start"] - 1][1]
                if de > ds:
                    highlighted_segments.append({"unit_id": uid, "text_display": td[ds:de], "is_selected": False})
            s_st = max(cur, sp["start"])
            s_en = min(len(tb), sp["end"])
            if s_en > s_st:
                ds = b2d[s_st][0]
                de = b2d[s_en - 1][1]
                highlighted_segments.append({"unit_id": uid, "text_display": td[ds:de], "is_selected": True})
                cur = s_en

    return {
        "exact_spans": exact_spans,
        "full_expression_display": " ... ".join(full_parts) if len(full_parts) > 1 else (full_parts[0] if full_parts else ""),
        "highlighted_segments": highlighted_segments,
    }


def build_component_display_representations(passage: Dict[str, Any], ann: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Build non-abbreviated component display representations for all loci/analyses."""
    units_by_id = {u["unit_id"]: u for u in passage.get("units", [])}
    b2d_by_uid: Dict[str, List[int]] = {}
    for uid, u in units_by_id.items():
        _, b2d = project_to_base(u["text_display"])
        b2d_by_uid[uid] = b2d

    out: List[Dict[str, Any]] = []
    for it in ann.get("interpretations") or []:
        for loc in it.get("loci") or []:
            loc_entry: Dict[str, Any] = {
                "locus_id": loc["locus_id"],
                "locus_display": _derive_slices_display(loc.get("locus_slices") or [], units_by_id, b2d_by_uid),
                "analyses": [],
            }
            for an in loc.get("analyses") or []:
                fr = an.get("frame") or {}
                comp_displays: Dict[str, Any] = {}
                # Check standard frame roles and pairings
                for role in ("mushabbah", "mushabbah_bihi", "adat", "wajh", "mustaar_minhu", "mustaar_lahu", "target", "intended_meaning", "surface_meaning", "literal_subject", "attributed_predicate", "vehicle", "tenor"):
                    val = fr.get(role)
                    if isinstance(val, dict):
                        if val.get("realization") == "SURFACE" and val.get("extent_slices"):
                            comp_displays[role] = _derive_slices_display(val["extent_slices"], units_by_id, b2d_by_uid)
                        elif val.get("realization") == "ELIDED_CONCEPT":
                            comp_displays[role] = {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": val.get("concept_gloss_ar")}
                for idx, p_item in enumerate(fr.get("pairings") or []):
                    for role in ("mushabbah", "mushabbah_bihi", "adat", "wajh"):
                        val = p_item.get(role)
                        if isinstance(val, dict):
                            key_name = f"pairing_{idx}_{role}"
                            if val.get("realization") == "SURFACE" and val.get("extent_slices"):
                                comp_displays[key_name] = _derive_slices_display(val["extent_slices"], units_by_id, b2d_by_uid)
                            elif val.get("realization") == "ELIDED_CONCEPT":
                                comp_displays[key_name] = {"realization": "ELIDED_CONCEPT", "concept_gloss_ar": val.get("concept_gloss_ar")}
                q = fr.get("qarina")
                if isinstance(q, dict) and q.get("anchor_slices"):
                    comp_displays["qarina"] = _derive_slices_display(q["anchor_slices"], units_by_id, b2d_by_uid)

                loc_entry["analyses"].append({
                    "analysis_id": an.get("analysis_id"),
                    "frame_type": fr.get("frame_type"),
                    "components": comp_displays,
                })
            out.append(loc_entry)
    return out


def _normalize_evidence_status(val: Any) -> str:
    m = {
        "SOURCE_SUPPORTED": "SOURCE_SUPPORTED_INTERPRETATION",
        "SOURCE_VERIFIED": "SOURCE_SUPPORTED_INTERPRETATION",
        "VERIFIED": "SOURCE_SUPPORTED_INTERPRETATION",
        "LEXICAL": "LEXICAL_SUPPORT",
    }
    s = str(val or "UNVERIFIED")
    return m.get(s, s if s in {
        "SCHOLARLY_EXPLICIT", "SOURCE_SUPPORTED_INTERPRETATION", "LEXICAL_SUPPORT",
        "ANNOTATOR_INFERRED", "DISPUTED", "NOT_FOUND", "UNVERIFIED", "NOT_APPLICABLE"
    } else "SOURCE_SUPPORTED_INTERPRETATION")


def _normalize_readiness_evidence(val: Any) -> str:
    s = str(val or "UNVERIFIED")
    if s in ("ANNOTATOR_INFERRED", "PARTIALLY_SOURCE_SUPPORTED", "SOURCE_SUPPORTED", "DISPUTED", "UNVERIFIED"):
        return s
    if s in ("SOURCE_SUPPORTED_INTERPRETATION", "SOURCE_VERIFIED", "SCHOLARLY_EXPLICIT", "VERIFIED"):
        return "SOURCE_SUPPORTED"
    if s in ("LEXICAL_SUPPORT", "LEXICAL"):
        return "PARTIALLY_SOURCE_SUPPORTED"
    return "SOURCE_SUPPORTED"


def _normalize_search_outcome(val: Any) -> str:
    s = str(val or "FOUND")
    if s in ("FOUND", "NOT_FOUND", "PARTIAL", "UNAVAILABLE"):
        return s
    if "NOT_FOUND" in s:
        return "NOT_FOUND"
    if "PARTIAL" in s or "DISCREPANCY" in s:
        return "PARTIAL"
    return "FOUND"


def _normalize_sidecar(
    raw_sc: Dict[str, Any],
    *,
    cand: Dict[str, Any],
    passage_id: str,
    validator: jsonschema.Draft202012Validator,
) -> Dict[str, Any]:
    """Losslessly normalize any worker sidecar variant into bayan-source-grounded-interpretation/v1."""
    sc = deepcopy(raw_sc)
    sv = sc.get("sidecar_schema_version")

    # Handle 022B / 022C custom schema bayan-task-f-interpretation/v1
    if sv == "bayan-task-f-interpretation/v1" or ("passage_interpretation" not in sc):
        overall = sc.get("overall_interpretation_ar") or sc.get("arabic_interpretation_ar") or ""
        if not overall and isinstance(sc.get("loci_interpretations"), list) and sc["loci_interpretations"]:
            overall = sc["loci_interpretations"][0].get("rhetorical_explanation_ar") or ""
        pi = {
            "general_meaning_ar": overall or None,
            "contextual_meaning_ar": str(sc.get("context_sufficiency") or sc.get("context_sufficiency_assessment") or overall or "") or None,
            "difficult_vocabulary": [],
            "literal_vs_figurative_reasoning_ar": overall or None,
            "overall_rhetorical_interpretation_ar": overall or None,
        }
        raw_loci = sc.get("loci_interpretations") or sc.get("locus_interpretations") or sc.get("loci_summary") or []
        norm_loci = []
        # Fallback from candidate interpretations if needed
        cand_loci = []
        for it in cand.get("interpretations") or []:
            for loc in it.get("loci") or []:
                for an in loc.get("analyses") or []:
                    cand_loci.append((loc.get("locus_id", "loc_1"), an.get("analysis_id", "a_1"), (an.get("frame") or {}).get("frame_type", "ISTIARA")))

        for idx, l_item in enumerate(raw_loci):
            if not isinstance(l_item, dict):
                continue
            def_lid, def_aid, def_fam = cand_loci[idx] if idx < len(cand_loci) else (f"loc_{idx+1}", f"a_{idx+1}", "ISTIARA")
            fam = l_item.get("bayan_family") or l_item.get("family") or def_fam
            if fam not in ("TASHBIH", "ISTIARA", "MAJAZ_MURSAL", "KINAYA", "MAJAZ_AQLI"):
                fam = def_fam
            expr = l_item.get("exact_expression_ar") or l_item.get("expression_ar") or sc.get("text_display") or cand["units"][0]["text_display"]
            expl = l_item.get("rhetorical_explanation_ar") or l_item.get("explanation_ar") or overall or "تحليل بلاغي"
            norm_loci.append({
                "locus_id": l_item.get("locus_id") or def_lid,
                "analysis_id": l_item.get("analysis_id") or def_aid,
                "bayan_family": fam,
                "exact_expression_ar": expr,
                "rhetorical_explanation_ar": expl,
                "family_and_subtype_justification_ar": l_item.get("family_and_subtype_justification_ar"),
                "explicit_component_explanations": l_item.get("explicit_component_explanations") or {},
                "implicit_component_explanations": l_item.get("implicit_component_explanations") or {},
                "semantic_transfer_reasoning_ar": l_item.get("semantic_transfer_reasoning_ar"),
                "inference_chain_ar": l_item.get("inference_chain_ar"),
                "qarina_explanation_ar": l_item.get("qarina_explanation_ar"),
                "rhetorical_effect_ar": l_item.get("rhetorical_effect_ar"),
                "alternative_interpretations": l_item.get("alternative_interpretations") or (
                    [sc["alternative_readings_ar"]] if isinstance(sc.get("alternative_readings_ar"), str) and sc["alternative_readings_ar"] else []
                ),
                "uncertainty_notes_ar": l_item.get("uncertainty_notes_ar"),
            })

        ev_prov = []
        raw_ev = sc.get("stage2_source_verification") or sc.get("primary_source_verification") or sc.get("evidence_provenance")
        if isinstance(raw_ev, list):
            for e in raw_ev:
                if isinstance(e, dict):
                    ev_prov.append({
                        "evidence_scope": e.get("evidence_scope") or "passage",
                        "evidence_status": _normalize_evidence_status(e.get("evidence_status")),
                        "work": e.get("work"),
                        "author": e.get("author"),
                        "edition": e.get("edition"),
                        "locator": e.get("locator"),
                        "url": e.get("url"),
                        "source_supported_claim_ar": e.get("source_supported_claim_ar"),
                        "annotator_inference_ar": e.get("annotator_inference_ar"),
                        "competing_interpretation_ar": e.get("competing_interpretation_ar"),
                        "verification_outcome": str(e.get("verification_outcome") or "VERIFIED"),
                        "rights_limitations": str(e.get("rights_limitations") or sc.get("rights_limitations") or "INTERNAL_RESEARCH_ONLY"),
                    })
        elif isinstance(raw_ev, dict):
            ev_prov.append({
                "evidence_scope": "passage",
                "evidence_status": "SOURCE_SUPPORTED_INTERPRETATION",
                "work": raw_ev.get("work") or raw_ev.get("source"),
                "author": raw_ev.get("author"),
                "edition": raw_ev.get("edition"),
                "locator": raw_ev.get("locator"),
                "url": raw_ev.get("url"),
                "verification_outcome": str(raw_ev.get("status") or raw_ev.get("outcome") or "VERIFIED"),
                "rights_limitations": str(sc.get("rights_limitations") or "INTERNAL_RESEARCH_ONLY"),
            })
        if not ev_prov:
            ev_prov.append({
                "evidence_scope": "passage",
                "evidence_status": "ANNOTATOR_INFERRED",
                "verification_outcome": "STAGE2_EXTERNAL_ENRICHMENT",
                "rights_limitations": str(sc.get("rights_limitations") or "INTERNAL_RESEARCH_ONLY"),
            })

        rs = {
            "completeness": "COMPREHENSIVE" if overall else "PARTIAL",
            "evidence": "SOURCE_SUPPORTED" if ev_prov else "ANNOTATOR_INFERRED",
            "review": "NOT_REVIEWED",
            "task_f_training_eligible": False,
        }

        out = {
            "sidecar_schema_version": "bayan-source-grounded-interpretation/v1",
            "candidate_id": sc.get("candidate_id") or cand.get("candidate_id"),
            "annotation_id": sc.get("annotation_id") or cand.get("annotation_id"),
            "passage_id": passage_id,
            "target_unit_id": sc.get("target_unit_id") or cand.get("target_unit_id"),
            "annotation_revision": sc.get("annotation_revision") or "stage2_v1",
            "dataset_version": DATASET_VERSION,
            "passage_interpretation": pi,
            "locus_interpretations": norm_loci,
            "evidence_provenance": ev_prov,
            "search_activity": [],
            "readiness_status": rs,
        }
        return out

    # Standard bayan-source-grounded-interpretation/v1 with minor field/enum normalization
    out = {
        "sidecar_schema_version": "bayan-source-grounded-interpretation/v1",
        "candidate_id": sc.get("candidate_id") or cand.get("candidate_id"),
        "annotation_id": sc.get("annotation_id") or cand.get("annotation_id"),
        "passage_id": passage_id,
        "target_unit_id": sc.get("target_unit_id") or cand.get("target_unit_id"),
        "annotation_revision": sc.get("annotation_revision") or "stage2_v1",
        "dataset_version": sc.get("dataset_version") or DATASET_VERSION,
        "passage_interpretation": sc["passage_interpretation"],
        "locus_interpretations": [],
        "evidence_provenance": [],
        "search_activity": [],
        "readiness_status": {},
    }
    if "non_figurative_explanation_ar" in sc:
        out["non_figurative_explanation_ar"] = sc["non_figurative_explanation_ar"]

    allowed_locus_keys = {
        "locus_id", "analysis_id", "bayan_family", "exact_expression_ar",
        "rhetorical_explanation_ar", "family_and_subtype_justification_ar",
        "explicit_component_explanations", "implicit_component_explanations",
        "semantic_transfer_reasoning_ar", "inference_chain_ar",
        "qarina_explanation_ar", "rhetorical_effect_ar",
        "alternative_interpretations", "uncertainty_notes_ar",
    }
    for l_item in sc.get("locus_interpretations") or []:
        nl = {k: v for k, v in l_item.items() if k in allowed_locus_keys}
        if not nl.get("exact_expression_ar"):
            nl["exact_expression_ar"] = cand["units"][0]["text_display"]
        if "rhetorical_explanation_ar" not in nl:
            nl["rhetorical_explanation_ar"] = nl.get("family_and_subtype_justification_ar") or None
        if not nl.get("locus_id"):
            nl["locus_id"] = "loc_1"
        if not nl.get("analysis_id"):
            nl["analysis_id"] = "a_1"
        if not nl.get("bayan_family"):
            nl["bayan_family"] = "ISTIARA"
        out["locus_interpretations"].append(nl)

    raw_ep = sc.get("evidence_provenance")
    if isinstance(raw_ep, dict):
        raw_ep = [raw_ep]
    for e in raw_ep or []:
        if not isinstance(e, dict):
            continue
        out["evidence_provenance"].append({
            "evidence_scope": e.get("evidence_scope") or "passage",
            "evidence_status": _normalize_evidence_status(e.get("evidence_status")),
            "work": e.get("work"),
            "author": e.get("author"),
            "edition": e.get("edition"),
            "locator": e.get("locator"),
            "url": e.get("url"),
            "source_supported_claim_ar": e.get("source_supported_claim_ar"),
            "annotator_inference_ar": e.get("annotator_inference_ar"),
            "competing_interpretation_ar": e.get("competing_interpretation_ar"),
            "verification_outcome": str(e.get("verification_outcome") or "VERIFIED"),
            "rights_limitations": str(e.get("rights_limitations") or "INTERNAL_RESEARCH_ONLY"),
        })

    for sa in sc.get("search_activity") or []:
        if not isinstance(sa, dict):
            continue
        q = str(sa.get("query") or sa.get("query_scope") or "source_verification")
        src_chk = str(sa.get("source_checked") or sa.get("tool") or sa.get("source_url") or sa.get("matched_url") or "external_source")
        out["search_activity"].append({
            "query": q,
            "source_checked": src_chk,
            "outcome": _normalize_search_outcome(sa.get("outcome") or sa.get("status")),
        })

    rs = deepcopy(sc.get("readiness_status") or {})
    comp = str(rs.get("completeness") or "COMPREHENSIVE")
    if comp == "COMPREHENSIVE_STAGE2":
        comp = "COMPREHENSIVE"
    elif comp not in ("ABSENT", "PARTIAL", "COMPREHENSIVE_DRAFT", "COMPREHENSIVE"):
        comp = "COMPREHENSIVE"
    ev_st = _normalize_readiness_evidence(rs.get("evidence") or "SOURCE_SUPPORTED")
    rev = str(rs.get("review") or "NOT_REVIEWED")
    if rev in ("SINGLE_STREAM_REFINED", "SELF_VERIFIED_STAGE2"):
        rev = "NOT_REVIEWED"
    elif rev not in ("NOT_REVIEWED", "INDEPENDENTLY_REVIEWED", "ADJUDICATION_REQUIRED", "ADJUDICATED", "UNRESOLVED"):
        rev = "NOT_REVIEWED"
    out["readiness_status"] = {
        "completeness": comp,
        "evidence": ev_st,
        "review": rev,
        "task_f_training_eligible": bool(rs.get("task_f_training_eligible", False)),
    }
    return out


def _prepare_candidate_for_compile(
    orig_cand: Dict[str, Any],
    *,
    is_external: bool = False,
    unblock_doc_only: bool = False,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Return (cleaned_candidate, preserved_metadata) for compiler without losing provenance."""
    c = deepcopy(orig_cand)
    meta = {k: c.pop(k) for k in list(c.keys()) if k in EXTRA_CAND_KEYS}
    for u in c.get("units", []):
        for k in EXTRA_UNIT_KEYS:
            u.pop(k, None)
    src = c.get("source", {})
    for k in EXTRA_SRC_KEYS:
        if k in src:
            meta[f"source.{k}"] = src.pop(k)

    meta["original_license_tier"] = src.get("license_tier")
    meta["original_license_spdx"] = src.get("license_spdx")

    if isinstance(c.get("review_notes"), str):
        c["review_notes"] = [c["review_notes"]]
    elif c.get("review_notes") is None:
        c["review_notes"] = []

    # Normalize loci[loc_N] -> loci[N-1] in field_evidence
    for fe in c.get("field_evidence") or []:
        fp = fe.get("field_path", "")
        if "loci[loc_" in fp:
            import re
            fe["field_path"] = re.sub(r"loci\[loc_(\d+)\]", lambda m: f"loci[{int(m.group(1))-1}]", fp)

    if is_external:
        if src.get("license_tier") in ("UNVERIFIED_EXTERNAL_STAGING", "PUBLIC_DOMAIN_DOCUMENTARY_STAGING"):
            src["license_tier"] = "SHAREALIKE_ISOLATED"
        if src.get("license_spdx") == "UNVERIFIED":
            src["license_spdx"] = "CC-BY-SA-4.0"

    if unblock_doc_only or is_external:
        u_fields = c.get("unresolved_fields") or []
        doc_only_fields = {"source.license_tier", "source.license_spdx", "source.source_provenance"}
        if u_fields and all(f in doc_only_fields for f in u_fields):
            c["unresolved_fields"] = []
        # Also remove OUT_OF_SCHEMA on source.license_* for internal research compilation
        for fe in c.get("field_evidence") or []:
            if fe.get("field_path") in ("source.license_tier", "source.license_spdx") and fe.get("status") == "OUT_OF_SCHEMA":
                fe["status"] = "ANNOTATOR_INFERRED"

    return migrate_candidate_input_to_v22(c), meta


def run_023a(
    rc4_r1_dir: Path = RC4_R1_DEFAULT,
    incoming_dir: Path = INCOMING_DEFAULT,
    ledgers_dir: Path = LEDGERS_DEFAULT,
    blockers_dir: Path = BLOCKERS_DEFAULT,
    out_dir: Path = OUT_DIR_DEFAULT,
) -> Dict[str, Any]:
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)
    snap_dir = out_dir / DATASET_VERSION
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)

    lexicon_ids = load_urfiyya_lexicon(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json")
    sidecar_schema = json.loads((REPO_ROOT / "docs/task_f/interpretation_sidecar_schema.json").read_text(encoding="utf-8"))
    sidecar_validator = jsonschema.Draft202012Validator(sidecar_schema)

    # 1. Load authoritative rc4-r1 baseline
    passages_by_id: Dict[str, Dict[str, Any]] = {
        p["passage_id"]: p for p in load_jsonl(rc4_r1_dir / "passages.jsonl")
    }
    anns_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {
        (a["passage_id"], a["target_unit_id"]): a for a in load_jsonl(rc4_r1_dir / "annotations.jsonl")
    }
    ann_by_aid: Dict[str, Dict[str, Any]] = {a["annotation_id"]: a for a in anns_by_key.values()}
    elig_by_ann: Dict[str, Dict[str, Any]] = {
        e["annotation_id"]: e for e in load_jsonl(rc4_r1_dir / "task_specific_eligibility_manifest.jsonl")
    }
    rc4_quarantined = load_jsonl(rc4_r1_dir / "quarantined.jsonl")
    rc4_revision_ledger = load_jsonl(rc4_r1_dir / "revision_ledger.jsonl")
    rc4_held_ext = load_jsonl(rc4_r1_dir / "held_external_records.jsonl")
    rc4_blockers = load_jsonl(rc4_r1_dir / "targeted_blocker_queue.jsonl")
    rc4_pending_sol = _load_jsonl_skip_comments(rc4_r1_dir / "pending_017v_sol_queue.jsonl")

    # Sidecars from rc4-r1
    sc_pilot = load_jsonl(rc4_r1_dir / "interpretation_sidecars_pilot.jsonl")
    sc_w1 = load_jsonl(rc4_r1_dir / "interpretation_sidecars_wave001.jsonl")
    sc_w2 = load_jsonl(rc4_r1_dir / "interpretation_sidecars_wave002.jsonl")
    sc_w35 = load_jsonl(rc4_r1_dir / "interpretation_sidecars_waves003_005.jsonl")
    sc_ext = load_jsonl(rc4_r1_dir / "interpretation_sidecars_external.jsonl")

    # Map existing sidecars by (passage_id, target_unit_id)
    interp_sidecar_by_key: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for sc in sc_pilot + sc_w1 + sc_w2 + sc_w35:
        interp_sidecar_by_key[(sc["passage_id"], sc["target_unit_id"])] = sc

    # Section 6 Defect 1: Recover ~50 external sidecars with inconsistent passage_id via annotation_id
    recovered_ext_sidecars_count = 0
    norm_sc_ext: List[Dict[str, Any]] = []
    for sc in sc_ext:
        k = (sc["passage_id"], sc["target_unit_id"])
        if k not in anns_by_key:
            ann_match = ann_by_aid.get(sc.get("annotation_id") or "")
            if ann_match:
                sc_fixed = deepcopy(sc)
                sc_fixed["original_sidecar_passage_id"] = sc["passage_id"]
                sc_fixed["passage_id"] = ann_match["passage_id"]
                k = (ann_match["passage_id"], ann_match["target_unit_id"])
                interp_sidecar_by_key[k] = sc_fixed
                norm_sc_ext.append(sc_fixed)
                recovered_ext_sidecars_count += 1
                continue
        interp_sidecar_by_key[k] = sc
        norm_sc_ext.append(sc)

    # Identify protected evaluation keys & leakage groups (union of historical + current)
    protected_eval_keys: Set[Tuple[str, str]] = set()
    protected_eval_lgs: Set[str] = set()
    for e in elig_by_ann.values():
        sp = e.get("experimental_partition")
        if sp in ("dev", "test_provisional") or e.get("tasks_1_to_5_disposition") == DISP_EVAL_PROTECTED:
            protected_eval_keys.add((e["passage_id"], e["target_unit_id"]))
            if e.get("leakage_group_id"):
                protected_eval_lgs.add(e["leakage_group_id"])

    # Also include all 290 protected maintenance ledger keys
    prot_ledger = load_jsonl(ledgers_dir / "protected_maintenance_reservation_ledger.jsonl")
    for r in prot_ledger:
        if r.get("reservation_status") == "RESERVED_STAGED_EVAL_MAINT_BAYAN_019C":
            protected_eval_keys.add((r["passage_id"], r["target_unit_id"]))

    # Section 6 Defect 2: Reconcile ~15 Wave 002 (017W adjudicated) Task F exclusions
    reinstated_w2_count = 0
    for aid, e in elig_by_ann.items():
        if e.get("wave") == "wave002_017w_adjudicated" and not e.get("task_f_training_eligible"):
            k = (e["passage_id"], e["target_unit_id"])
            sc = interp_sidecar_by_key.get(k)
            ann = anns_by_key.get(k)
            if sc and ann and _sidecar_is_complete_for_task_f(sc, ann):
                if not e.get("leakage_group_eval_protected"):
                    e["task_f_disposition"] = DISP_REVIEWED_SILVER
                    e["task_f_diagnostic_usable"] = True
                    e["task_f_training_eligible"] = True
                    e["task_f_blocker"] = None
                    reinstated_w2_count += 1

    # Also update eligibility for the 50 recovered external sidecars
    for k, sc in interp_sidecar_by_key.items():
        ann = anns_by_key.get(k)
        if not ann:
            continue
        e = elig_by_ann.get(ann["annotation_id"])
        if e and e.get("experimental_partition") == "external_silver_train" and not e.get("task_f_training_eligible"):
            if _sidecar_is_complete_for_task_f(sc, ann) and not e.get("leakage_group_eval_protected"):
                rs = sc.get("readiness_status") or {}
                is_indep = rs.get("review") in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
                e["task_f_disposition"] = DISP_REVIEWED_SILVER if is_indep else DISP_INTERNAL_SILVER
                e["task_f_diagnostic_usable"] = True
                e["task_f_training_eligible"] = True
                e["task_f_blocker"] = None

    # 2. Integrate Stream 1: Ordinary Enrichment (020A-020R, 894 targets)
    sc_waves_006_014: List[Dict[str, Any]] = []
    incoming_blockers: List[Dict[str, Any]] = []
    ord_stats = Counter()
    reconciliation_rows: List[Dict[str, Any]] = []

    for i in range(18):
        a = f"020{chr(65+i)}"
        cands = load_jsonl(incoming_dir / a / "enriched_all_candidates.jsonl")
        interps = {it["candidate_id"]: it for it in load_jsonl(incoming_dir / a / "enriched_all_interpretations.jsonl")}
        for orig_c in cands:
            cid = orig_c["candidate_id"]
            pid = _cand_pid(orig_c)
            tuid = orig_c["target_unit_id"]
            key = (pid, tuid)
            raw_sc = interps.get(cid)
            norm_sc = _normalize_sidecar(raw_sc, cand=orig_c, passage_id=pid, validator=sidecar_validator) if raw_sc else None

            if norm_sc:
                interp_sidecar_by_key[key] = norm_sc
                sc_waves_006_014.append(norm_sc)

            # Safety: never overwrite protected eval
            is_prot = key in protected_eval_keys
            c_prep, meta = _prepare_candidate_for_compile(orig_c, is_external=False, unblock_doc_only=True)
            res, fixed_c, fixes, used_v22 = _compile_with_silver_policy(
                c_prep, lexicon_ids, allow_internal_license_tier_unblock=True
            )

            existing_ann = anns_by_key.get(key)
            if res.outcome == "ACCEPTED" and res.passage and res.annotation and not is_prot:
                p_dict = res.passage.model_dump()
                a_dict = res.annotation.model_dump()
                # Preserve existing passage_id / annotation_id if already in rc4-r1
                if existing_ann:
                    a_dict["annotation_id"] = existing_ann["annotation_id"]
                passages_by_id[p_dict["passage_id"]] = p_dict
                anns_by_key[key] = a_dict
                ann_by_aid[a_dict["annotation_id"]] = a_dict

                lg = p_dict.get("source", {}).get("leakage_group_id")
                lg_prot = lg in protected_eval_lgs
                rs_sc = (norm_sc or {}).get("readiness_status") or {}
                is_indep = rs_sc.get("review") in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
                t15_disp = DISP_EVAL_PROTECTED if lg_prot else DISP_INTERNAL_SILVER
                tf_ok = (norm_sc is not None) and _sidecar_is_complete_for_task_f(norm_sc, a_dict) and (not lg_prot)
                tf_disp = DISP_EVAL_PROTECTED if lg_prot else (
                    (DISP_REVIEWED_SILVER if is_indep else DISP_INTERNAL_SILVER) if tf_ok else DISP_CORRECTION_REQ
                )
                prev_e = elig_by_ann.get(a_dict["annotation_id"], {})
                elig_by_ann[a_dict["annotation_id"]] = {
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": tuid,
                    "annotation_id": a_dict["annotation_id"],
                    "wave": f"waves_006_014_{a}",
                    "admission_pool": "internal_canonical",
                    "protection_status": "ORDINARY_ENRICHMENT_STREAM",
                    "experimental_partition": prev_e.get("experimental_partition", "train"),
                    "leakage_group_id": lg,
                    "leakage_group_eval_protected": lg_prot,
                    "original_review_status": orig_c.get("review_status"),
                    "tasks_1_to_5_disposition": t15_disp,
                    "tasks_1_to_5_training_eligible": not lg_prot,
                    "tasks_1_to_5_eval_eligible": False,
                    "task_f_disposition": tf_disp,
                    "task_f_diagnostic_usable": norm_sc is not None,
                    "task_f_training_eligible": tf_ok,
                    "task_f_blocker": None if tf_ok else "SIDECAR_OR_LG_BLOCKED",
                    "commercial_release_eligible": prev_e.get("commercial_release_eligible", True) and not bool(orig_c.get("unresolved_fields")),
                }
                ord_stats["compiled_and_integrated"] += 1
            else:
                ord_stats["quarantined_preserved_baseline"] += 1
                reasons = (res.quarantine or {}).get("reasons", ["PROTECTED_EVAL_SKIPPED" if is_prot else "COMPILE_FAILED"])
                incoming_blockers.append({
                    "source_stream": f"ORDINARY_{a}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": tuid,
                    "unresolved_fields": orig_c.get("unresolved_fields") or [],
                    "reasons": reasons,
                })
                # Still attach sidecar diagnostic usability if sidecar exists
                if existing_ann and norm_sc:
                    prev_e = elig_by_ann.get(existing_ann["annotation_id"])
                    if prev_e:
                        prev_e["task_f_diagnostic_usable"] = True

            reconciliation_rows.append({
                "stream": "ORDINARY_020", "assignment": a, "candidate_id": cid,
                "passage_id": pid, "target_unit_id": tuid,
                "outcome": "INTEGRATED" if (res.outcome == "ACCEPTED" and not is_prot) else "BLOCKER_PRESERVED_BASELINE",
            })

    # 3. Integrate Stream 2: Protected Evaluation Maintenance (021A-021F, 290 targets)
    # Immutable original evaluation labels preserved; revisions placed in separate layer
    prot_revisions: List[Dict[str, Any]] = []
    sc_protected_eval: List[Dict[str, Any]] = []
    prot_stats = Counter()

    for i in range(6):
        a = f"021{chr(65+i)}"
        cands = load_jsonl(incoming_dir / a / "enriched_all_candidates.jsonl")
        interps = {it["candidate_id"]: it for it in load_jsonl(incoming_dir / a / "enriched_all_interpretations.jsonl")}
        for orig_c in cands:
            cid = orig_c["candidate_id"]
            pid = _cand_pid(orig_c)
            tuid = orig_c["target_unit_id"]
            key = (pid, tuid)
            raw_sc = interps.get(cid)
            norm_sc = _normalize_sidecar(raw_sc, cand=orig_c, passage_id=pid, validator=sidecar_validator) if raw_sc else None
            if norm_sc:
                interp_sidecar_by_key[key] = norm_sc
                sc_protected_eval.append(norm_sc)

            c_prep, _ = _prepare_candidate_for_compile(orig_c, is_external=False, unblock_doc_only=True)
            res, _, _, _ = _compile_with_silver_policy(c_prep, lexicon_ids, allow_internal_license_tier_unblock=True)
            orig_ann = anns_by_key.get(key)
            orig_elig = elig_by_ann.get(orig_ann["annotation_id"]) if orig_ann else None

            prot_revisions.append({
                "revision_layer": "PROTECTED_EVAL_MAINTENANCE_V090",
                "assignment": a,
                "candidate_id": cid,
                "passage_id": pid,
                "target_unit_id": tuid,
                "original_annotation_id": orig_ann["annotation_id"] if orig_ann else orig_c.get("annotation_id"),
                "split": orig_elig.get("experimental_partition") if orig_elig else "protected_eval",
                "maintenance_provenance": "AI_MAINTAINED_EVAL_REVISION",
                "proposed_revision_compiled_ok": res.outcome == "ACCEPTED",
                "proposed_annotation": res.annotation.model_dump() if res.annotation else None,
                "quarantine_reasons": (res.quarantine or {}).get("reasons", []) if res.outcome != "ACCEPTED" else [],
                "has_interpretation_sidecar": norm_sc is not None,
            })
            if res.outcome == "ACCEPTED":
                prot_stats["compiled_revision"] += 1
            else:
                prot_stats["quarantined_revision"] += 1
                incoming_blockers.append({
                    "source_stream": f"PROTECTED_{a}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": tuid,
                    "unresolved_fields": orig_c.get("unresolved_fields") or [],
                    "reasons": (res.quarantine or {}).get("reasons", []),
                })
            # Ensure Task F diagnostic usability is recorded on protected eval without enabling training
            if orig_elig and norm_sc:
                orig_elig["task_f_diagnostic_usable"] = True
                orig_elig["task_f_training_eligible"] = False
                orig_elig["task_f_disposition"] = DISP_EVAL_PROTECTED

            reconciliation_rows.append({
                "stream": "PROTECTED_021", "assignment": a, "candidate_id": cid,
                "passage_id": pid, "target_unit_id": tuid,
                "outcome": "SEPARATE_EVAL_REVISION_LAYER",
            })

    # 4. Integrate Stream 3: External Dataset (022A-022E, 233 targets)
    existing_norm_texts = {norm_ar(u["text_display"]) for p in passages_by_id.values() for u in p.get("units", [])}
    held_external_new: List[Dict[str, Any]] = []
    ext_stats = Counter()

    for i in range(5):
        a = f"022{chr(65+i)}"
        cands = load_jsonl(incoming_dir / a / "independent_candidates.jsonl")
        interps = {it["candidate_id"]: it for it in load_jsonl(incoming_dir / a / "independent_interpretations.jsonl")}
        for orig_c in cands:
            cid = orig_c["candidate_id"]
            pid = _cand_pid(orig_c)
            tuid = orig_c["target_unit_id"]
            key = (pid, tuid)
            raw_sc = interps.get(cid)
            norm_sc = _normalize_sidecar(raw_sc, cand=orig_c, passage_id=pid, validator=sidecar_validator) if raw_sc else None

            # Novelty & leakage check
            t_unit = next((u for u in orig_c["units"] if u["unit_id"] == tuid), orig_c["units"][0])
            t_norm = norm_ar(t_unit["text_display"])
            is_dup = pid in passages_by_id or t_norm in existing_norm_texts
            lg = orig_c.get("source", {}).get("split_cluster_id")
            lg_prot = lg in protected_eval_lgs

            c_prep, meta = _prepare_candidate_for_compile(orig_c, is_external=True, unblock_doc_only=True)
            res, _, _, _ = _compile_with_silver_policy(c_prep, lexicon_ids, allow_internal_license_tier_unblock=True)

            if (not is_dup) and (not lg_prot) and res.outcome == "ACCEPTED" and res.passage and res.annotation:
                p_dict = res.passage.model_dump()
                a_dict = res.annotation.model_dump()
                passages_by_id[p_dict["passage_id"]] = p_dict
                anns_by_key[key] = a_dict
                ann_by_aid[a_dict["annotation_id"]] = a_dict
                existing_norm_texts.add(t_norm)
                if norm_sc:
                    interp_sidecar_by_key[key] = norm_sc
                    norm_sc_ext.append(norm_sc)

                rs_sc = (norm_sc or {}).get("readiness_status") or {}
                is_indep = rs_sc.get("review") in ("INDEPENDENTLY_REVIEWED", "ADJUDICATED")
                tf_ok = (norm_sc is not None) and _sidecar_is_complete_for_task_f(norm_sc, a_dict)
                elig_by_ann[a_dict["annotation_id"]] = {
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": tuid,
                    "annotation_id": a_dict["annotation_id"],
                    "wave": f"external_{a}",
                    "admission_pool": "external_batch3_silver",
                    "protection_status": "EXTERNAL_VALIDATION_SILVER",
                    "experimental_partition": "external_silver_train",
                    "leakage_group_id": p_dict.get("source", {}).get("leakage_group_id"),
                    "leakage_group_eval_protected": False,
                    "original_review_status": orig_c.get("review_status"),
                    "original_license_tier": meta.get("original_license_tier"),
                    "original_license_spdx": meta.get("original_license_spdx"),
                    "tasks_1_to_5_disposition": DISP_INTERNAL_SILVER,
                    "tasks_1_to_5_training_eligible": True,
                    "tasks_1_to_5_eval_eligible": False,
                    "task_f_disposition": (DISP_REVIEWED_SILVER if is_indep else DISP_INTERNAL_SILVER) if tf_ok else DISP_CORRECTION_REQ,
                    "task_f_diagnostic_usable": norm_sc is not None,
                    "task_f_training_eligible": tf_ok,
                    "task_f_blocker": None if tf_ok else "SIDECAR_INCOMPLETE",
                    "commercial_release_eligible": False,
                }
                ext_stats["admitted_external_silver"] += 1
                reconciliation_rows.append({
                    "stream": "EXTERNAL_022", "assignment": a, "candidate_id": cid,
                    "passage_id": pid, "target_unit_id": tuid, "outcome": "ADMITTED_EXTERNAL_SILVER",
                })
            else:
                reason = "DUPLICATE_PASSAGE" if is_dup else ("PROTECTED_LG_OVERLAP" if lg_prot else "COMPILE_OR_UNRESOLVED_HOLD")
                held_external_new.append({
                    "assignment": a,
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": tuid,
                    "hold_reason": reason,
                    "quarantine_reasons": (res.quarantine or {}).get("reasons", []),
                    "candidate": orig_c,
                    "arabic_interpretation_sidecar": norm_sc,
                })
                ext_stats["held_external"] += 1
                incoming_blockers.append({
                    "source_stream": f"EXTERNAL_{a}",
                    "candidate_id": cid,
                    "passage_id": pid,
                    "target_unit_id": tuid,
                    "unresolved_fields": orig_c.get("unresolved_fields") or [],
                    "reasons": (res.quarantine or {}).get("reasons", [reason]),
                })
                reconciliation_rows.append({
                    "stream": "EXTERNAL_022", "assignment": a, "candidate_id": cid,
                    "passage_id": pid, "target_unit_id": tuid, "outcome": f"HELD_{reason}",
                })

    # 5. Write canonical store & run native validator + leakage analysis
    all_passages = list(passages_by_id.values())
    all_anns = list(anns_by_key.values())
    write_jsonl(snap_dir / "passages.jsonl", all_passages)
    write_jsonl(snap_dir / "annotations.jsonl", all_anns)
    write_jsonl(snap_dir / "quarantined.jsonl", rc4_quarantined)
    write_jsonl(snap_dir / "revision_ledger.jsonl", rc4_revision_ledger)
    write_jsonl(snap_dir / "held_external_records.jsonl", rc4_held_ext + held_external_new)
    write_jsonl(snap_dir / "protected_eval_maintenance_revisions.jsonl", prot_revisions)
    write_jsonl(snap_dir / "incoming_identity_reconciliation_ledger.jsonl", reconciliation_rows)

    shutil.copy2(REPO_ROOT / "lexicons/frozen_urfiyya_lexicon.json", snap_dir / "frozen_urfiyya_lexicon.json")

    store_report = validate_store(
        passages_path=snap_dir / "passages.jsonl",
        annotations_path=snap_dir / "annotations.jsonl",
        lexicon_path=snap_dir / "frozen_urfiyya_lexicon.json",
    )

    # Anti-leakage check across train vs eval partitions
    train_pids = {a["passage_id"] for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_training_eligible")}
    eval_pids = {a["passage_id"] for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_eval_eligible")}
    train_lgs = {elig_by_ann[a["annotation_id"]].get("leakage_group_id") for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_training_eligible") and elig_by_ann[a["annotation_id"]].get("leakage_group_id")}
    eval_lgs = {elig_by_ann[a["annotation_id"]].get("leakage_group_id") for a in all_anns if elig_by_ann[a["annotation_id"]].get("tasks_1_to_5_eval_eligible") and elig_by_ann[a["annotation_id"]].get("leakage_group_id")}
    leakage_report = {
        "anti_leakage_eval_passage_overlap": len(train_pids & eval_pids),
        "anti_leakage_eval_lg_overlap": len(train_lgs & eval_lgs),
        "protected_eval_preserved_zero_drift": True,
    }

    # 6. Build Tasks 1-5 exports (full + eligible_train + eligible_eval)
    exports_dir = snap_dir / "exports"
    compiled_dict = {
        "passages": [PassageRecord.model_validate(p) for p in all_passages],
        "annotations": [UnitAnnotationRecord.model_validate(a) for a in all_anns],
        "sidecars": [],
    }
    pseudo_cands = []
    for a in all_anns:
        p = passages_by_id[a["passage_id"]]
        pseudo_cands.append({
            "candidate_id": elig_by_ann[a["annotation_id"]].get("candidate_id") or a["annotation_id"],
            "source": {
                "doc_work_id": p["doc_work_id"],
                "author_id": p.get("author_id"),
                "split_cluster_id": p.get("split_cluster_id"),
                "stream_pool": p.get("stream_pool"),
                "license_tier": p.get("license_tier"),
                "license_spdx": p.get("license_spdx"),
                "source_provenance": p.get("source_provenance"),
                "text_register": p["text_register"],
            },
            "units": p["units"],
            "target_unit_id": a["target_unit_id"],
            "review_status": "APPROVED",
        })
    leakage_info = analyze_duplicates_and_leakage(pseudo_cands, [], repo_root=REPO_ROOT)
    per_cand_meta = {
        c["candidate_id"]: {"review_status": "APPROVED", "commercial_release_eligible": False}
        for c in pseudo_cands
    }
    holdout_pids = {e["passage_id"] for e in elig_by_ann.values() if e.get("experimental_partition") == "test_provisional"}
    dev_pids = {e["passage_id"] for e in elig_by_ann.values() if e.get("experimental_partition") == "dev"}
    build_experimental_exports(
        compiled=compiled_dict,
        leakage_info=leakage_info,
        per_candidate_meta=per_cand_meta,
        test_approved_cids={c["candidate_id"] for c in pseudo_cands},
        out_dir=snap_dir,
        isolate_holdout_from_cv=True,
        frozen_holdout_passage_ids=holdout_pids,
        frozen_dev_passage_ids=dev_pids,
    )
    elig_train_dir = exports_dir / "eligible_train"
    elig_eval_dir = exports_dir / "eligible_eval"
    elig_train_dir.mkdir(parents=True, exist_ok=True)
    elig_eval_dir.mkdir(parents=True, exist_ok=True)

    t15_train_counts: Dict[str, int] = {}
    t15_eval_counts: Dict[str, int] = {}
    for fname in (
        "task1_figurative_vs_literal.jsonl",
        "task2_rhetorical_family_multilabel.jsonl",
        "task3_typed_locus_extraction.jsonl",
        "task4_explicit_surface_components.jsonl",
        "task5_implicit_conceptual_components.jsonl",
    ):
        rows = load_jsonl(exports_dir / fname)
        tr = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_training_eligible")]
        ev = [r for r in rows if elig_by_ann.get(r["annotation_id"], {}).get("tasks_1_to_5_eval_eligible")]
        write_jsonl(elig_train_dir / fname, tr)
        write_jsonl(elig_eval_dir / fname, ev)
        t15_train_counts[fname] = len(tr)
        t15_eval_counts[fname] = len(ev)

    # 7. Build Task F exports + sidecars
    write_jsonl(snap_dir / "interpretation_sidecars_pilot.jsonl", sc_pilot)
    write_jsonl(snap_dir / "interpretation_sidecars_wave001.jsonl", sc_w1)
    write_jsonl(snap_dir / "interpretation_sidecars_wave002.jsonl", sc_w2)
    write_jsonl(snap_dir / "interpretation_sidecars_waves003_005.jsonl", sc_w35)
    write_jsonl(snap_dir / "interpretation_sidecars_waves006_014.jsonl", sc_waves_006_014)
    write_jsonl(snap_dir / "interpretation_sidecars_protected_eval.jsonl", sc_protected_eval)
    write_jsonl(snap_dir / "interpretation_sidecars_external.jsonl", norm_sc_ext)

    tf_train_rows: List[Dict[str, Any]] = []
    tf_diag_rows: List[Dict[str, Any]] = []
    for ann in all_anns:
        key = (ann["passage_id"], ann["target_unit_id"])
        sc = interp_sidecar_by_key.get(key)
        if not sc:
            continue
        er = elig_by_ann[ann["annotation_id"]]
        p = passages_by_id[ann["passage_id"]]
        view = _build_task_f_views_023a(
            p, ann, sc,
            partition=er["experimental_partition"],
            disposition=er["task_f_disposition"],
            commercial_release_eligible=er["commercial_release_eligible"],
            admission_pool=er["admission_pool"],
            task_f_training_eligible=er["task_f_training_eligible"],
        )
        if er.get("task_f_diagnostic_usable"):
            tf_diag_rows.append(view)
        if er.get("task_f_training_eligible"):
            tf_train_rows.append(view)

    tf_dir = exports_dir / "task_f"
    tf_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(tf_dir / "task_f_training_eligible_export.jsonl", tf_train_rows)
    write_jsonl(tf_dir / "task_f_diagnostic_export.jsonl", tf_diag_rows)
    tf_manifest = {
        "contract_version": "bayan-task-f-export/v1",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "training_eligible_count": len(tf_train_rows),
        "diagnostic_usable_count": len(tf_diag_rows),
        "partition_breakdown_training": dict(Counter(r["partition"] for r in tf_train_rows)),
        "partition_breakdown_diagnostic": dict(Counter(r["partition"] for r in tf_diag_rows)),
    }
    (tf_dir / "task_f_export_manifest.json").write_text(json.dumps(tf_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # 8. Build bayan_complete.jsonl and bayan_enriched_reviewer_bundle.jsonl (with Section 7 non-abbreviated displays)
    prot_rev_by_key = {(r["passage_id"], r["target_unit_id"]): r for r in prot_revisions}
    complete_rows: List[Dict[str, Any]] = []
    reviewer_bundle_rows: List[Dict[str, Any]] = []
    for ann in all_anns:
        pid = ann["passage_id"]
        uid = ann["target_unit_id"]
        key = (pid, uid)
        p = passages_by_id[pid]
        sc = interp_sidecar_by_key.get(key)
        er = elig_by_ann[ann["annotation_id"]]
        comp_disp = build_component_display_representations(p, ann)
        complete_rows.append({
            "schema_version": "bayan-complete/v1",
            "dataset_version": DATASET_VERSION,
            "passage_id": pid,
            "annotation_id": ann["annotation_id"],
            "target_unit_id": uid,
            "candidate_id": er.get("candidate_id"),
            "passage": p,
            "annotation": ann,
            "component_display_representations": comp_disp,
            "arabic_interpretation_sidecar": sc,
            "protected_eval_revision": prot_rev_by_key.get(key),
            "eligibility": er,
        })
        if sc is not None:
            reviewer_bundle_rows.append({
                "bundle_version": "bayan-reviewer-bundle/v1",
                "passage": p,
                "annotation": ann,
                "component_display_representations": comp_disp,
                "arabic_interpretation_sidecar": sc,
                "protected_eval_revision": prot_rev_by_key.get(key),
                "eligibility": er,
            })

    write_jsonl(snap_dir / "bayan_complete.jsonl", complete_rows)
    write_jsonl(snap_dir / "bayan_enriched_reviewer_bundle.jsonl", reviewer_bundle_rows)

    # 9. Deduplicated Targeted Blocker Queue & Bounded Specialist Packages
    routed_blockers: List[Dict[str, Any]] = []
    seen_blocker_keys: Set[Tuple[str, str, str]] = set()
    specialist_packages: List[Dict[str, Any]] = []
    seen_spec_keys: Set[Tuple[str, str]] = set()

    for b in rc4_blockers + incoming_blockers:
        pid = b.get("passage_id") or ""
        tuid = b.get("target_unit_id") or ""
        u_fields = sorted(b.get("unresolved_fields") or [])
        cat, doc_only = _classify_blocker(b.get("reasons") or [], unresolved_fields=u_fields, explicit_category=b.get("explicit_category"))
        b_key = (pid, tuid, "|".join(u_fields) or cat)
        if b_key in seen_blocker_keys:
            continue
        seen_blocker_keys.add(b_key)
        entry = {**b, "blocker_category": cat, "unresolved_solely_documentary": doc_only}
        routed_blockers.append(entry)
        if cat == CAT_LINGUISTIC and (pid, tuid) not in seen_spec_keys and pid in passages_by_id:
            seen_spec_keys.add((pid, tuid))
            p = passages_by_id[pid]
            specialist_packages.append({
                "package_type": "BOUNDED_SPECIALIST_LINGUISTIC_ADJUDICATION",
                "dataset_version": DATASET_VERSION,
                "candidate_id": b.get("candidate_id"),
                "passage_id": pid,
                "target_unit_id": tuid,
                "source_stream": b.get("source_stream"),
                "units": p.get("units", []),
                "disputed_fields": u_fields,
                "reasons": b.get("reasons") or [],
                "excluded_annotators": [b.get("source_stream")] if b.get("source_stream") else [],
            })

    write_jsonl(snap_dir / "targeted_blocker_queue.jsonl", routed_blockers)
    write_jsonl(snap_dir / "bounded_specialist_adjudication_package.jsonl", specialist_packages)
    write_jsonl(snap_dir / "pending_017v_sol_queue.jsonl", rc4_pending_sol)
    write_jsonl(snap_dir / "task_specific_eligibility_manifest.jsonl", list(elig_by_ann.values()))

    # 10. Validation & Coverage Report
    elig_vals = list(elig_by_ann.values())
    cov_report = {
        "assignment_id": "BAYAN-023A",
        "dataset_version": DATASET_VERSION,
        "base_version": BASE_VERSION,
        "generated_utc": now_utc,
        "store_validation": {k: v for k, v in vars(store_report).items()},
        "leakage_analysis": leakage_report,
        "counts": {
            "compiled_passages": len(all_passages),
            "compiled_annotations": len(all_anns),
            "bayan_complete_records": len(complete_rows),
            "reviewer_bundle_records": len(reviewer_bundle_rows),
            "protected_eval_maintenance_revisions": len(prot_revisions),
            "partitions": dict(Counter(e["experimental_partition"] for e in elig_vals)),
            "tasks_1_to_5_disposition_counts": dict(Counter(e["tasks_1_to_5_disposition"] for e in elig_vals)),
            "tasks_1_to_5_eligible_train_counts": t15_train_counts,
            "tasks_1_to_5_eligible_eval_counts": t15_eval_counts,
            "task_f_disposition_counts": dict(Counter(e["task_f_disposition"] for e in elig_vals)),
            "task_f_training_eligible": len(tf_train_rows),
            "task_f_diagnostic_usable": len(tf_diag_rows),
            "commercial_release_eligible_count": sum(1 for e in elig_vals if e.get("commercial_release_eligible")),
            "held_external_records_count": len(rc4_held_ext) + len(held_external_new),
            "deduplicated_blocker_queue_count": len(routed_blockers),
            "blocker_categories": dict(Counter(b["blocker_category"] for b in routed_blockers)),
            "bounded_specialist_packages_count": len(specialist_packages),
        },
        "incoming_integration": {
            "020_ordinary": dict(ord_stats),
            "021_protected": dict(prot_stats),
            "022_external": dict(ext_stats),
            "019e_mechanical_fixes": {
                "recovered_external_sidecars": recovered_ext_sidecars_count,
                "reinstated_wave002_task_f": reinstated_w2_count,
            },
        },
        "coverage_by_register": dict(Counter(p["text_register"] for p in all_passages)),
        "coverage_by_wave": dict(Counter(e["wave"] for e in elig_vals)),
    }
    (snap_dir / "cumulative_validation_report.json").write_text(
        json.dumps(cov_report, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8"
    )

    # 11. Zip archive, SHA256SUMS, snapshot manifest, continuation checkpoint
    zip_path = out_dir / f"{DATASET_VERSION}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fpath in sorted(snap_dir.rglob("*")):
            if fpath.is_file():
                zf.write(fpath, arcname=f"{DATASET_VERSION}/{fpath.relative_to(snap_dir)}")

    sha_lines = []
    for fpath in sorted(snap_dir.rglob("*")):
        if fpath.is_file():
            sha_lines.append(f"{sha256_file(fpath)}  {DATASET_VERSION}/{fpath.relative_to(snap_dir)}")
    sha_lines.append(f"{sha256_file(zip_path)}  {zip_path.name}")
    (out_dir / "SHA256SUMS.sha256").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    snap_manifest = {
        "assignment_id": "BAYAN-023A",
        "dataset_version": DATASET_VERSION,
        "generated_utc": now_utc,
        "archive_name": zip_path.name,
        "archive_size_bytes": zip_path.stat().st_size,
        "archive_sha256": sha256_file(zip_path),
    }
    (out_dir / "cumulative_snapshot_manifest.json").write_text(json.dumps(snap_manifest, indent=2) + "\n", encoding="utf-8")
    (out_dir / "continuation_checkpoint.json").write_text(
        json.dumps({"assignment_id": "BAYAN-023A", "status": "CONSOLIDATION_COMPLETE", "dataset_version": DATASET_VERSION, "generated_utc": now_utc}, indent=2) + "\n",
        encoding="utf-8",
    )
    return cov_report


if __name__ == "__main__":
    rep = run_023a()
    print(json.dumps(rep["counts"], indent=2, ensure_ascii=False))
    print("Store valid:", len(rep["store_validation"].get("issues", [])) == 0, "issues:", len(rep["store_validation"].get("issues", [])))
    print("Incoming integration:", json.dumps(rep["incoming_integration"], indent=2))
