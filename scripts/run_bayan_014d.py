#!/usr/bin/env python3
"""BAYAN-014D: Wave 002 incremental integration, quality screening, and Wave 003 staging."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional, Set, Tuple
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.consolidation import (  # noqa: E402
    classify_and_compile,
    extract_target_unit,
    load_incremental_base,
    load_jsonl,
    norm_ar,
    run_incremental_consolidation,
    sha256_file,
    tok_jaccard,
    write_jsonl,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.store_validator import load_urfiyya_lexicon  # noqa: E402

CONSOLIDATION_COMMIT = "49093f4972829e7359e361a0b0052571c3054328"
ACQUISITION_COMMIT = "27a32fb38ec33af02f94e489b7c529223d24e778"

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

CORRECTED_ANNOTATION_CONTRACT_MD = """# BAYAN-014D Shared Annotation Contract (`bayan-review-candidate/v1`)

This contract is derived directly from the pinned `bayan-review-candidate/v1` schema (`src/bayan_dataset/schema.py` and `src/bayan_dataset/compiler.py`, `ConfigDict(extra="forbid")`). Do **not** invent unsupported families, realization kinds, or selector granularities.

## 1. Operational Rhetorical Families (`frame_type`)

Exactly **five** operational families are supported:
1. `TASHBIH` — Simile (`scope`: `MUFRAD` | `TAMTHILI` | `DIMNI` | `MAQLUB`; `pairing_topology`: `SINGLE` | `PARALLEL` | `COMPOUND`; explicit/implicit grounds via `shared_wajh` and `pair_wajh`).
2. `ISTIARA` — Metaphor (`mention_mode`: `TASRIHIYYA` | `MAKNIYYA` | `TAMTHILIYYA`; `locus_morphology`: `ISM_JAMID_ASLIYYA` | `FIL_TABAIYYA` | `MUSHTAQ_TABAIYYA` | `HARF_TABAIYYA` | `TARKIB_TAMTHILIYYA`; roles: `lafz_mustaar`, `mustaar_lahu`, `mustaar_minhu`, `lazima_takhyiliyya`, `jami`, `qarina`, `extensions`).
3. `MAJAZ_MURSAL` — Metonymy / non-resemblance trope (`alaqa`, `lafz_majazi`, `mana_haqiqi_murad`, `qarina`).
4. `KINAYA` — Allusion / indirect implication (`makni_bihi_surface`, `target` with `makni_anhu` / `mawsuf_bearer` / `explicit_sifa` / `explicit_locus_container` / `mawsuf_anchor`; omit `null` fields).
5. `MAJAZ_AQLI` — Predicative/contextual figurative attribution (`alaqa`, `musnad`, `musnad_ilayhi_zahir`, `musnad_ilayhi_haqiqi`, `qarina`).

> **Important**: `TAMTHIL` is **not** a separate `frame_type`; represent compound/exemplum similes and metaphors via `TASHBIH` (`scope: "TAMTHILI"`) or `ISTIARA` (`mention_mode: "TAMTHILIYYA"`).

## 2. Valid Component Realizations (`RealizationKind`)

Every `RhetoricalArgument` must use one of the four valid `realization` values:
- `SURFACE` — requires non-empty `extent_selectors` (compiled to `extent_slices`).
- `COVERT_PRONOUN` — elided/covert pronominal referent (uses `concept_gloss_ar` and/or `governor_slice`).
- `ELIDED_CONCEPT` — implied conceptual argument; supply `concept_gloss_ar` in Arabic (do **not** use `"IMPLICIT"`).
- `NOT_APPLICABLE` — role does not apply to this figure.

## 3. Valid Surface Selector Granularities (`SurfaceSelector.granularity`)

Every `SurfaceSelector` (`{"unit_id": ..., "text": ..., "granularity": ..., "occurrence": ...}`) must use one of:
- `WORD`
- `SUBWORD_PROCLITIC`
- `SUBWORD_STEM`
- `SUBWORD_ENCLITIC`
- `PHRASE`
- `CLAUSE`

> **Important**: `"SENTENCE"` is **not** a valid selector granularity. Use `CLAUSE` or `PHRASE` for multi-word spans, and supply 1-based `occurrence` whenever `text` appears more than once in the unit's `text_base`.

## 4. Boundary, Evidence, and Status Rules

- **Independent & Nested Loci**: Annotate every justified figurative locus in `loci[]` and link nested/interacting loci via `inter_locus_relations[]`.
- **`lafz_mustaar` Precision**: In `ISTIARA` (`TASRIHIYYA`/`MAKNIYYA`), anchor `lafz_mustaar` strictly to the borrowed expression itself, not the entire clause.
- **Simile Grounds**: Use `shared_wajh` (for shared ground) and/or `pair_wajh` (for per-pairing ground), marking `field_evidence` as `SOURCE_EXPLICIT` or `ANNOTATOR_INFERRED`.
- **Evidence-Based `qarina` & Extensions**: Anchor `qarina` and `extensions` (`TARSHIH` / `TAJRID`) to exact text spans; never leave orphaned `field_evidence` paths referencing removed array elements.
- **Alternative Analyses**: Preserve genuinely defensible alternative readings in ranked `analyses[]` / `interpretations[]`.
- **Conventionalized Lexicon**: Consult `lexicons/frozen_urfiyya_lexicon.json`; distinguish active figurative use from frozen conventionalized expressions (`hard_negative_cues`).
- **Unresolved vs. Literal Negative**: Use `"confirmed_literal_negative": true` with `"loci": []` only for genuine literal passages. If uncertain or blocked by missing context, set `"review_status": "UNRESOLVED"` and list paths in `"unresolved_fields"`.
- **Immutability & Governance**: Preserve original Arabic `text_display` / `text_base` unchanged. All targets carry `commercial_release_eligible: false` (internal research only).
"""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git_show_bytes(commit: str, rel_path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{commit}:{rel_path}"], cwd=REPO_ROOT)


def ar_tokens(text: str) -> List[str]:
    return [t for t in re.split(r"\s+", text.strip()) if t]


def iter_frame_args_raw(fr: dict) -> List[Tuple[str, dict]]:
    out: List[Tuple[str, dict]] = []
    ft = fr.get("frame_type")
    if ft == "TASHBIH":
        for k in ("shared_adat", "shared_wajh"):
            if isinstance(fr.get(k), dict):
                out.append((k, fr[k]))
        for pi, pr in enumerate(fr.get("pairings", [])):
            for k in ("mushabbah", "mushabbah_bihi", "pair_adat", "pair_wajh"):
                if isinstance(pr.get(k), dict):
                    out.append((f"pairings[{pi}].{k}", pr[k]))
    elif ft == "ISTIARA":
        for k in ("lafz_mustaar", "mustaar_lahu", "mustaar_minhu", "lazima_takhyiliyya", "jami"):
            if isinstance(fr.get(k), dict):
                out.append((k, fr[k]))
    elif ft == "MAJAZ_MURSAL":
        for k in ("lafz_majazi", "mana_haqiqi_murad"):
            if isinstance(fr.get(k), dict):
                out.append((k, fr[k]))
    elif ft == "MAJAZ_AQLI":
        for k in ("musnad", "musnad_ilayhi_zahir", "musnad_ilayhi_haqiqi"):
            if isinstance(fr.get(k), dict):
                out.append((k, fr[k]))
    elif ft == "KINAYA":
        if isinstance(fr.get("makni_bihi_surface"), dict):
            out.append(("makni_bihi_surface", fr["makni_bihi_surface"]))
        tgt = fr.get("target") or {}
        for k in ("mawsuf_bearer", "explicit_sifa", "explicit_locus_container", "mawsuf_anchor"):
            if isinstance(tgt.get(k), dict):
                out.append((f"target.{k}", tgt[k]))
    return out


def resolve_field_path(root_obj: Any, path: str) -> bool:
    """Return True if field_path resolves inside root_obj."""
    cur = root_obj
    for seg in path.split("."):
        m = re.match(r"^([A-Za-z_]+)\[(\d+)\]$", seg)
        if m:
            key, idx = m.group(1), int(m.group(2))
            if not isinstance(cur, dict) or key not in cur or not isinstance(cur[key], list):
                return False
            if idx < 0 or idx >= len(cur[key]):
                return False
            cur = cur[key][idx]
        else:
            if not isinstance(cur, dict) or seg not in cur:
                return False
            cur = cur[seg]
    return True


def validate_wave_annotations_against_inputs(
    batches: List[Tuple[str, List[Dict[str, Any]]]],
    staged_zip_path: Path,
) -> Dict[str, Any]:
    w2_by_pid: Dict[str, Dict[str, Any]] = {}
    with zipfile.ZipFile(staged_zip_path, "r") as zf:
        for name in zf.namelist():
            if name.startswith("packages/") and name.endswith(".jsonl"):
                for ln in zf.read(name).decode("utf-8").splitlines():
                    if ln.strip():
                        rec = json.loads(ln)
                        w2_by_pid[rec["passage_id"]] = rec

    matched_pids: Set[str] = set()
    mismatches: List[Dict[str, Any]] = []
    for batch_label, recs in batches:
        for r in recs:
            src = r["source"]
            units_for_pid = []
            for u in r["units"]:
                tb, _ = project_to_base(u["text_display"])
                units_for_pid.append({"unit_kind": u["unit_kind"], "text_base": tb})
            pid = compute_passage_id(src["doc_work_id"], src["text_register"], units_for_pid)
            if pid not in w2_by_pid:
                mismatches.append({"batch": batch_label, "candidate_id": r["candidate_id"], "issue": "PID_NOT_IN_STAGED_W2"})
                continue
            matched_pids.add(pid)
            w2 = w2_by_pid[pid]
            if r["target_unit_id"] != w2["target_unit_id"]:
                mismatches.append({"batch": batch_label, "candidate_id": r["candidate_id"], "issue": "TARGET_UNIT_MISMATCH"})
            if [u["unit_id"] for u in r["units"]] != [u["unit_id"] for u in w2["units"]]:
                mismatches.append({"batch": batch_label, "candidate_id": r["candidate_id"], "issue": "UNIT_IDS_MISMATCH"})
            if [u["text_display"] for u in r["units"]] != [u["text_display"] for u in w2["units"]]:
                mismatches.append({"batch": batch_label, "candidate_id": r["candidate_id"], "issue": "TEXT_DISPLAY_MISMATCH"})
            for k in ("doc_work_id", "split_cluster_id", "text_register", "license_tier", "license_spdx"):
                if src.get(k) != w2["source"].get(k):
                    mismatches.append({"batch": batch_label, "candidate_id": r["candidate_id"], "issue": f"SOURCE_{k}_MISMATCH"})

    return {
        "staged_inputs_count": len(w2_by_pid),
        "matched_annotations_count": len(matched_pids),
        "mismatches_count": len(mismatches),
        "mismatches": mismatches,
    }


def screen_wave_002_annotations(
    batches: List[Tuple[str, List[Dict[str, Any]]]],
    compiled_by_cid: Dict[str, Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Bounded automated quality screening over the 200 Wave 002 annotations."""
    findings: List[Dict[str, Any]] = []

    def add_finding(
        cid: str,
        batch: str,
        severity: str,
        category: str,
        code: str,
        field_path: str,
        detail: str,
    ) -> None:
        findings.append({
            "candidate_id": cid,
            "batch": batch,
            "severity": severity,
            "category": category,
            "code": code,
            "field_path": field_path,
            "detail": detail,
        })

    for batch_label, recs in batches:
        for cand in recs:
            cid = cand["candidate_id"]
            tuid = cand["target_unit_id"]
            unit_bases: Dict[str, str] = {}
            for u in cand.get("units", []):
                tb, _ = project_to_base(u["text_display"])
                unit_bases[u["unit_id"]] = tb
            t_base = unit_bases.get(tuid, "")
            t_len = max(1, len(t_base))
            t_toks = ar_tokens(t_base)

            # 1. Orphaned field_evidence paths
            for fe_idx, fe in enumerate(cand.get("field_evidence", [])):
                fp = fe.get("field_path", "")
                if fp and not resolve_field_path(cand, fp):
                    add_finding(
                        cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                        "ORPHANED_FIELD_EVIDENCE_PATH", f"field_evidence[{fe_idx}].field_path",
                        f"Orphaned field_evidence path '{fp}' does not resolve in candidate.",
                    )

            # 2. Literal-negative status consistency
            interps = cand.get("interpretations", [])
            all_loci = [loc for it in interps for loc in it.get("loci", [])]
            is_lit_neg = bool(cand.get("confirmed_literal_negative"))
            if is_lit_neg and all_loci:
                add_finding(
                    cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                    "LITERAL_NEGATIVE_WITH_LOCI", "confirmed_literal_negative",
                    "confirmed_literal_negative=True but interpretations contain non-empty loci.",
                )
            elif not is_lit_neg and not all_loci and cand.get("review_status") == "APPROVED":
                add_finding(
                    cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                    "APPROVED_EMPTY_LOCI_NOT_LITERAL", "interpretations",
                    "APPROVED candidate has 0 loci but confirmed_literal_negative=False.",
                )

            # 3. Unresolved status tracking (informational, NOT a technical failure)
            if cand.get("review_status") == "UNRESOLVED":
                add_finding(
                    cid, batch_label, "INFORMATIONAL", "UNRESOLVED_LINGUISTIC_CASE",
                    "UNRESOLVED_STATUS_PRESERVED", "review_status",
                    f"Preserved UNRESOLVED linguistic case (unresolved_fields={cand.get('unresolved_fields', [])}).",
                )

            # 4. Per-interpretation / locus / analysis checks
            fe_paths = {fe.get("field_path") for fe in cand.get("field_evidence", [])}
            for it_idx, it in enumerate(interps):
                for loc_idx, loc in enumerate(it.get("loci", [])):
                    ctx_suf = loc.get("context_sufficiency")
                    if ctx_suf == "REQUIRES_EXTERNAL_CONTEXT" and len(cand.get("units", [])) <= 1 and not loc.get("single_sentence_fallback"):
                        add_finding(
                            cid, batch_label, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "SEMANTIC_HYPOTHESIS",
                            "EXTERNAL_CONTEXT_WITHOUT_UNITS_OR_FALLBACK",
                            f"interpretations[{it_idx}].loci[{loc_idx}].context_sufficiency",
                            "REQUIRES_EXTERNAL_CONTEXT on single-unit passage without single_sentence_fallback.",
                        )

                    analyses = loc.get("analyses", [])
                    if len(analyses) > 1:
                        ranks = [a.get("rank") for a in analyses]
                        if len(ranks) != len(set(ranks)):
                            add_finding(
                                cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                                "DUPLICATE_ANALYSIS_RANK",
                                f"interpretations[{it_idx}].loci[{loc_idx}].analyses",
                                f"Duplicate analysis ranks: {ranks}.",
                            )
                        frame_sigs = [json.dumps(a.get("frame"), sort_keys=True, ensure_ascii=False) for a in analyses]
                        if len(frame_sigs) != len(set(frame_sigs)):
                            add_finding(
                                cid, batch_label, "MEDIUM_PRIORITY_LINGUISTIC_REVIEW", "SEMANTIC_HYPOTHESIS",
                                "IDENTICAL_ALTERNATIVE_FRAMES",
                                f"interpretations[{it_idx}].loci[{loc_idx}].analyses",
                                "Alternative analyses contain identical frame payloads.",
                            )

                    for an_idx, an in enumerate(analyses):
                        fr = an.get("frame") or {}
                        ft = fr.get("frame_type")
                        args_list = iter_frame_args_raw(fr)
                        surf_spans: List[Tuple[str, str, str]] = []

                        for role_path, arg in args_list:
                            real = arg.get("realization")
                            if real == "ELIDED_CONCEPT" and not (arg.get("concept_gloss_ar") or "").strip():
                                add_finding(
                                    cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                                    "MISSING_CONCEPT_GLOSS",
                                    f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.{role_path}.concept_gloss_ar",
                                    "ELIDED_CONCEPT missing concept_gloss_ar.",
                                )
                            sels = list(arg.get("extent_selectors") or [])
                            if not sels and arg.get("head_selector"):
                                sels = [arg["head_selector"]]
                            if real == "SURFACE":
                                if not sels:
                                    add_finding(
                                        cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                                        "SURFACE_MISSING_SELECTORS",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.{role_path}",
                                        "SURFACE realization has no extent_selectors.",
                                    )
                                for s in sels:
                                    suid = s.get("unit_id") or tuid
                                    stxt = s.get("text") or ""
                                    ubase = unit_bases.get(suid, "")
                                    if stxt and ubase.count(stxt) > 1 and s.get("occurrence") is None:
                                        add_finding(
                                            cid, batch_label, "CONFIRMED_STRUCTURAL_ERROR", "STRUCTURAL",
                                            "AMBIGUOUS_SELECTOR_OCCURRENCE",
                                            f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.{role_path}",
                                            f"Selector '{stxt}' appears {ubase.count(stxt)} times without occurrence.",
                                        )
                                    surf_spans.append((role_path, suid, stxt))

                        # Broad lafz_mustaar or component span checks
                        for role_path, suid, stxt in surf_spans:
                            if suid != tuid or not stxt:
                                continue
                            toks = ar_tokens(stxt)
                            t_prop = len(stxt) / t_len
                            eq_target = stxt == t_base
                            if ft == "ISTIARA" and role_path == "lafz_mustaar" and fr.get("mention_mode") in ("TASRIHIYYA", "MAKNIYYA"):
                                if eq_target or t_prop >= 0.70 or len(toks) >= 5:
                                    add_finding(
                                        cid, batch_label, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "SEMANTIC_HYPOTHESIS",
                                        "BROAD_LAFZ_MUSTAAR_SPAN",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.lafz_mustaar",
                                        f"Broad lafz_mustaar in {fr.get('mention_mode')} ({len(toks)} tokens, {t_prop:.0%} of target).",
                                    )
                            elif eq_target and len(t_toks) >= 5 and ft not in ("TASHBIH",) and not (ft == "ISTIARA" and fr.get("mention_mode") == "TAMTHILIYYA"):
                                add_finding(
                                    cid, batch_label, "MEDIUM_PRIORITY_LINGUISTIC_REVIEW", "SEMANTIC_HYPOTHESIS",
                                    "BROAD_COMPONENT_SPAN_EQ_TARGET",
                                    f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.{role_path}",
                                    f"Component '{role_path}' spans entire target unit ({len(toks)} tokens).",
                                )

                        # Family-specific checks
                        if ft == "ISTIARA":
                            if fr.get("mention_mode") == "TASRIHIYYA" and (fr.get("lafz_mustaar") or {}).get("realization") == "NOT_APPLICABLE":
                                add_finding(
                                    cid, batch_label, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "SEMANTIC_HYPOTHESIS",
                                    "TASRIHIYYA_NA_LAFZ_MUSTAAR",
                                    f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.lafz_mustaar",
                                    "TASRIHIYYA has lafz_mustaar=NOT_APPLICABLE.",
                                )
                            if (fr.get("jami") or {}).get("realization") == "NOT_APPLICABLE":
                                add_finding(
                                    cid, batch_label, "MEDIUM_PRIORITY_LINGUISTIC_REVIEW", "SEMANTIC_HYPOTHESIS",
                                    "ISTIARA_NA_JAMI",
                                    f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.jami",
                                    "ISTIARA jami marked NOT_APPLICABLE; verify if implicit jami is recoverable.",
                                )
                            # Extensions: empty extensions is NOT a defect; check non-empty extensions for evidence
                            for ex_idx, _ex in enumerate(fr.get("extensions") or []):
                                ep = f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.extensions[{ex_idx}]"
                                if not any(p and p.startswith(ep) for p in fe_paths):
                                    add_finding(
                                        cid, batch_label, "LOW_PRIORITY_HEURISTIC_FLAG", "SEMANTIC_HYPOTHESIS",
                                        "EXTENSION_WITHOUT_FIELD_EVIDENCE", ep,
                                        "Metaphor extension lacks explicit field_evidence entry.",
                                    )
                        elif ft == "TASHBIH":
                            shared_w = (fr.get("shared_wajh") or {}).get("realization", "NOT_APPLICABLE")
                            pair_ws = [(pr.get("pair_wajh") or {}).get("realization", "NOT_APPLICABLE") for pr in fr.get("pairings", [])]
                            if shared_w == "NOT_APPLICABLE" and all(pw == "NOT_APPLICABLE" for pw in pair_ws):
                                add_finding(
                                    cid, batch_label, "LOW_PRIORITY_HEURISTIC_FLAG", "SEMANTIC_HYPOTHESIS",
                                    "TASHBIH_NO_WAJH_SPECIFIED",
                                    f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame",
                                    "Both shared_wajh and pair_wajh are NOT_APPLICABLE; verify if ground is recoverable.",
                                )

    summary = {
        "total_screened_candidates": sum(len(recs) for _, recs in batches),
        "total_findings": len(findings),
        "by_severity": dict(Counter(f["severity"] for f in findings)),
        "by_category": dict(Counter(f["category"] for f in findings)),
        "by_code": dict(Counter(f["code"] for f in findings)),
    }
    return findings, summary


def select_blind_review_sample(
    sol: List[Dict[str, Any]],
    neon: List[Dict[str, Any]],
    findings: List[Dict[str, Any]],
    stratum_by_pid: Dict[str, str],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Deterministically select 30 unique Wave 002 targets (15 Sol, 15 Neon) for blind review."""
    findings_by_cid: Dict[str, List[str]] = defaultdict(list)
    for f in findings:
        findings_by_cid[f["candidate_id"]].append(f["code"])

    def _cand_meta(r: Dict[str, Any], batch: str) -> Dict[str, Any]:
        src = r["source"]
        units_p = [{"unit_kind": u["unit_kind"], "text_base": project_to_base(u["text_display"])[0]} for u in r["units"]]
        pid = compute_passage_id(src["doc_work_id"], src["text_register"], units_p)
        fams = sorted({
            an["frame"]["frame_type"]
            for it in r.get("interpretations", [])
            for loc in it.get("loci", [])
            for an in loc.get("analyses", [])
            if isinstance(an.get("frame"), dict)
        })
        ctxs = {
            loc.get("context_sufficiency")
            for it in r.get("interpretations", [])
            for loc in it.get("loci", [])
        }
        return {
            "rec": r,
            "batch": batch,
            "candidate_id": r["candidate_id"],
            "passage_id": pid,
            "register": src["text_register"],
            "stratum": stratum_by_pid.get(pid, "UNKNOWN"),
            "families": fams,
            "is_literal_neg": bool(r.get("confirmed_literal_negative")),
            "is_unresolved": r.get("review_status") == "UNRESOLVED",
            "is_ctx_dep": "REQUIRES_EXTERNAL_CONTEXT" in ctxs or stratum_by_pid.get(pid) == "CONTEXT_DEPENDENT",
            "is_rare": any(f in ("KINAYA", "MAJAZ_MURSAL", "MAJAZ_AQLI") for f in fams),
            "audit_flags": sorted(set(findings_by_cid.get(r["candidate_id"], []))),
        }

    def pick_15(recs: List[Dict[str, Any]], batch: str) -> List[Tuple[Dict[str, Any], str]]:
        metas = [_cand_meta(r, batch) for r in recs]
        metas.sort(key=lambda m: m["candidate_id"])
        chosen: List[Tuple[Dict[str, Any], str]] = []
        used: Set[str] = set()

        def take(pred, cap: int, reason: str) -> None:
            if cap <= 0:
                return
            taken = 0
            for m in metas:
                if m["candidate_id"] in used:
                    continue
                if pred(m):
                    chosen.append((m, reason))
                    used.add(m["candidate_id"])
                    taken += 1
                    if taken >= cap:
                        break

        take(lambda m: m["is_rare"], 4, "rare_family_coverage")
        take(lambda m: m["is_literal_neg"], 3, "literal_negative_verification")
        take(lambda m: m["is_ctx_dep"], 3, "context_dependent_case")
        take(lambda m: bool(m["audit_flags"]) and not m["is_unresolved"], 3, "audit_flagged_review")
        take(lambda m: not m["audit_flags"] and bool(m["families"]), 2, "unflagged_figurative_control")
        take(lambda m: True, 15 - len(chosen), "stratified_fill")
        assert len(chosen) == 15
        return chosen

    picked = pick_15(sol, "BAYAN-014B") + pick_15(neon, "BAYAN-014C")
    blind_rows: List[Dict[str, Any]] = []
    private_rows: List[Dict[str, Any]] = []
    for idx, (m, reason) in enumerate(picked, start=1):
        r = m["rec"]
        units_out = []
        for u in r["units"]:
            tb, _ = project_to_base(u["text_display"])
            units_out.append({"unit_id": u["unit_id"], "unit_kind": u["unit_kind"], "text_display": u["text_display"], "text_base": tb})
        t_disp = next((u["text_display"] for u in units_out if u["unit_id"] == r["target_unit_id"]), units_out[0]["text_display"])
        t_base = next((u["text_base"] for u in units_out if u["unit_id"] == r["target_unit_id"]), units_out[0]["text_base"])
        blind_rows.append({
            "review_sample_id": f"bayan014d_rs_{idx:02d}",
            "passage_id": m["passage_id"],
            "target_unit_id": r["target_unit_id"],
            "target_text_display": t_disp,
            "target_text_base": t_base,
            "units": units_out,
            "source": r["source"],
        })
        private_rows.append({
            "review_sample_id": f"bayan014d_rs_{idx:02d}",
            "source_batch": m["batch"],
            "candidate_id": m["candidate_id"],
            "passage_id": m["passage_id"],
            "selection_reason": reason,
            "sampling_stratum_internal": m["stratum"],
            "observed_families": m["families"],
            "confirmed_literal_negative": m["is_literal_neg"],
            "review_status": r["review_status"],
            "audit_flags": m["audit_flags"],
        })
    return blind_rows, private_rows


def to_blind_wave3_input(r: Dict[str, Any], pkg_id: str) -> Dict[str, Any]:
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


def main() -> int:
    parser = argparse.ArgumentParser(description="BAYAN-014D execution pipeline.")
    parser.add_argument("--v01-zip", type=Path, required=True)
    parser.add_argument("--w2-zip", type=Path, required=True)
    parser.add_argument("--sol-jsonl", type=Path, required=True)
    parser.add_argument("--neon-jsonl", type=Path, required=True)
    parser.add_argument("--remaining-488", type=Path, required=True)
    parser.add_argument("--reserved-eval-100", type=Path, required=True)
    parser.add_argument("--identity-mapping", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Load inputs
    sol = load_jsonl(args.sol_jsonl)
    neon = load_jsonl(args.neon_jsonl)
    rem_488 = load_jsonl(args.remaining_488)
    res_100 = load_jsonl(args.reserved_eval_100)

    # Recover internal sampling_stratum from BAYAN-010A-R2
    raw_bytes = git_show_bytes(ACQUISITION_COMMIT, "_inbox_from_task/BAYAN-010A-R2/raw_candidates.jsonl")
    raw_by_pid = {r["passage_id"]: r for r in (json.loads(ln) for ln in raw_bytes.decode("utf-8").splitlines() if ln.strip())}
    id_map = load_jsonl(args.identity_mapping)
    new_to_old = {x["new_passage_id"]: x["old_passage_id"] for x in id_map}

    def get_stratum(pid: str) -> str:
        old_pid = new_to_old.get(pid, pid)
        raw = raw_by_pid.get(old_pid)
        return raw["sampling_stratum"] if raw else "UNKNOWN"

    # Step 1a: Validate 200 Wave 002 annotations against Wave 002 inputs
    w2_match_report = validate_wave_annotations_against_inputs(
        [("BAYAN-014B", sol), ("BAYAN-014C", neon)],
        args.w2_zip,
    )
    assert w2_match_report["mismatches_count"] == 0, f"Wave 002 input mismatches: {w2_match_report['mismatches']}"

    # Step 1b: Pre-repair regression measurement (619 + 200 = 819)
    base_prim, _, _ = load_incremental_base(args.v01_zip)
    lex = load_urfiyya_lexicon(REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json")
    lex_ids = {e.entry_id for e in lex.entries}
    pre_comp = classify_and_compile(base_prim + sol + neon, lex_ids)
    sol_cids = {r["candidate_id"] for r in sol}
    neon_cids = {r["candidate_id"] for r in neon}
    pre_regression = {
        "unique_primary_candidates": len(base_prim) + len(sol) + len(neon),
        "compiled_annotations": len(pre_comp["compiled"]["annotations"]),
        "compiled_passages": len(pre_comp["compiled"]["passages"]),
        "quarantined_candidates": len(pre_comp["compiled"]["quarantined"]),
        "bayan_014b_accepted": sum(1 for c in sol_cids if c in pre_comp["test_approved_cids"]),
        "bayan_014c_accepted": sum(1 for c in neon_cids if c in pre_comp["test_approved_cids"]),
    }

    # Step 1c: Repair BAYAN-010C-032 orphaned extensions[0].* field_evidence & run incremental consolidation
    c032_orig = next(r for r in base_prim if r["candidate_id"] == "BAYAN-010C-032")
    c032_rep = copy.deepcopy(c032_orig)
    c032_rep["field_evidence"] = [
        fe for fe in c032_rep.get("field_evidence", [])
        if not fe.get("field_path", "").startswith("interpretations[0].loci[1].analyses[0].frame.extensions[0].")
    ]
    inc_work_dir = out_dir / "_consolidation_v02_work"
    inc_res = run_incremental_consolidation(
        base_archive_path=args.v01_zip,
        new_candidate_batches=[("BAYAN-014B", args.sol_jsonl), ("BAYAN-014C", args.neon_jsonl)],
        out_dir=inc_work_dir,
        lexicon_path=REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json",
        reviewer_html_path=REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        dataset_version="BAYAN_internal_research_v0.2",
        task_label="BAYAN-014D",
        repo_root=REPO_ROOT,
        reference_files={"reserved_eval_014a": args.reserved_eval_100},
        mechanical_repairs=[{
            "candidate_id": "BAYAN-010C-032",
            "revision_kind": "ORPHANED_FIELD_EVIDENCE_REPAIR",
            "reason": "Removed 3 orphaned field_evidence paths referencing deleted interpretations[0].loci[1].analyses[0].frame.extensions[0].",
            "repaired_record": c032_rep,
        }],
        build_reviewer_snapshot=True,
    )
    shutil.copy2(inc_work_dir / "BAYAN_internal_research_v0.2.zip", out_dir / "BAYAN_internal_research_v0.2.zip")

    post_ce = inc_res["validation_report"]["compiler_eligibility"]
    inc_val_report = {
        "task": "BAYAN-014D",
        "wave_002_input_alignment": w2_match_report,
        "pre_repair_regression_check": pre_regression,
        "post_repair_v02_counts": {
            "unique_primary_candidates": inc_res["validation_report"]["inventory_counts"]["consolidated_primary_inventory"],
            "compiled_annotations": post_ce["compiled_annotations_count"],
            "compiled_passages": post_ce["compiled_passages_count"],
            "quarantined_candidates": post_ce["quarantined_count"],
            "bayan_010c_032_accepted_after_repair": "BAYAN-010C-032" in inc_res["comp_info"]["test_approved_cids"],
            "additional_recovery_count": post_ce["compiled_annotations_count"] - pre_regression["compiled_annotations"],
        },
        "deduplication_and_leakage": inc_res["validation_report"]["deduplication_and_leakage"],
        "export_fidelity": inc_res["fidelity_report"],
        "reviewer_snapshot_validation": inc_res["validation_report"].get("reviewer_snapshot_validation"),
        "proposed_split_counts": inc_res["split_manifest"]["split_counts"],
        "grouped_cv_feasible": inc_res["grouped_cv_manifest"]["feasible"],
    }
    (out_dir / "incremental_validation_report.json").write_text(
        json.dumps(inc_val_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Step 2: Bounded automated quality screening & 30-target blind review sample
    compiled_by_cid = {}
    for sc in inc_res["comp_info"]["compiled"]["sidecars"]:
        compiled_by_cid[sc["candidate_id"]] = sc
    findings, audit_summary = screen_wave_002_annotations(
        [("BAYAN-014B", sol), ("BAYAN-014C", neon)],
        compiled_by_cid,
    )
    write_jsonl(out_dir / "wave002_quality_audit.jsonl", findings)

    stratum_by_pid = {r["passage_id"]: get_stratum(r["passage_id"]) for r in rem_488}
    with zipfile.ZipFile(args.w2_zip, "r") as zf:
        for name in zf.namelist():
            if name.startswith("packages/") and name.endswith(".jsonl"):
                for ln in zf.read(name).decode("utf-8").splitlines():
                    if ln.strip():
                        obj = json.loads(ln)
                        stratum_by_pid[obj["passage_id"]] = get_stratum(obj["passage_id"])

    blind_sample, private_sample = select_blind_review_sample(sol, neon, findings, stratum_by_pid)
    write_jsonl(out_dir / "wave002_blind_review_sample.jsonl", blind_sample)
    write_jsonl(out_dir / "wave002_private_sample_manifest.jsonl", private_sample)

    # Step 4: Prepare Wave 003 from remaining 488 targets
    # Compare against expanded 819 inventory + 100 reserved eval targets
    expanded_819 = load_jsonl(inc_work_dir / "consolidated_primary_candidates.jsonl")
    seen_target_norms: Dict[str, List[str]] = defaultdict(list)
    for r in expanded_819:
        _, _, tb = extract_target_unit(r)
        nt = norm_ar(tb)
        if nt:
            seen_target_norms[nt].append(r["candidate_id"])

    res_works = {r["source"]["doc_work_id"] for r in res_100}
    res_clusters = {r["source"]["split_cluster_id"] for r in res_100}
    res_unit_norms = {norm_ar(u["text_base"]) for r in res_100 for u in r["units"] if u.get("text_base")}

    overlap_ledger: List[Dict[str, Any]] = []
    w3_eligible: List[Dict[str, Any]] = []
    for r in rem_488:
        pid = r["passage_id"]
        dw = r["source"]["doc_work_id"]
        sc = r["source"]["split_cluster_id"]
        nt = norm_ar(r["target_text_base"])
        un_list = [norm_ar(u["text_base"]) for u in r["units"] if u.get("text_base")]

        if nt in seen_target_norms:
            overlap_ledger.append({
                "passage_id": pid,
                "doc_work_id": dw,
                "overlap_kind": "EXACT_NORMALIZED_TARGET_IN_V02",
                "matched_references": seen_target_norms[nt][:5],
                "disposition": "EXCLUDED_FROM_WAVE_003",
            })
            continue
        if dw in res_works or sc in res_clusters or any(un in res_unit_norms for un in un_list):
            overlap_ledger.append({
                "passage_id": pid,
                "doc_work_id": dw,
                "overlap_kind": "RESERVED_EVAL_LEAKAGE",
                "disposition": "EXCLUDED_FROM_WAVE_003",
            })
            continue
        w3_eligible.append(r)

    # Check internal near-dups in w3_eligible
    w3_eligible.sort(key=lambda x: x["passage_id"])
    blocked_nd: Set[str] = set()
    for i in range(len(w3_eligible)):
        pa = w3_eligible[i]["passage_id"]
        if pa in blocked_nd:
            continue
        nta = norm_ar(w3_eligible[i]["target_text_base"])
        for j in range(i + 1, len(w3_eligible)):
            pb = w3_eligible[j]["passage_id"]
            ntb = norm_ar(w3_eligible[j]["target_text_base"])
            if tok_jaccard(nta, ntb) >= 0.75:
                blocked_nd.add(pb)
                overlap_ledger.append({
                    "passage_id": pb,
                    "related_passage_id": pa,
                    "overlap_kind": "INTERNAL_NEAR_DUPLICATE",
                    "disposition": "HELD_IN_REMAINING_FOR_LEAKAGE_PREVENTION",
                })

    w3_pool = [r for r in w3_eligible if r["passage_id"] not in blocked_nd]
    priority_order = [
        "RARE_FAMILY_CANDIDATE",
        "POTENTIAL_HARD_NEGATIVE",
        "CONTEXT_DEPENDENT",
        "MULTI_LOCUS_CANDIDATE",
        "FIGURATIVE_ENRICHED",
        "NATURAL",
    ]
    st_rank = {s: i for i, s in enumerate(priority_order)}

    def select_w3_reg(reg: str, quota: int, natural_min: int) -> List[Dict[str, Any]]:
        cands = [r for r in w3_pool if r["source"]["text_register"] == reg]
        by_st: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in cands:
            by_st[get_stratum(r["passage_id"])].append(r)
        for st in by_st:
            by_st[st].sort(key=lambda x: (x["source"]["doc_work_id"], x["passage_id"]))

        picked: List[Dict[str, Any]] = []
        picked_ids: Set[str] = set()
        nat_by_work: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in by_st["NATURAL"]:
            nat_by_work[r["source"]["doc_work_id"]].append(r)
        wk_keys = sorted(nat_by_work.keys())
        while len(picked) < natural_min:
            prog = False
            for wk in wk_keys:
                if nat_by_work[wk] and len(picked) < natural_min:
                    it = nat_by_work[wk].pop(0)
                    picked.append(it)
                    picked_ids.add(it["passage_id"])
                    prog = True
            if not prog:
                break
        enr_keys = [k for k in priority_order if k != "NATURAL" and by_st[k]]
        while len(picked) < quota:
            prog = False
            for k in enr_keys:
                if by_st[k] and len(picked) < quota:
                    it = by_st[k].pop(0)
                    if it["passage_id"] not in picked_ids:
                        picked.append(it)
                        picked_ids.add(it["passage_id"])
                        prog = True
            if not prog:
                break
        while len(picked) < quota:
            prog = False
            for wk in wk_keys:
                if nat_by_work[wk] and len(picked) < quota:
                    it = nat_by_work[wk].pop(0)
                    if it["passage_id"] not in picked_ids:
                        picked.append(it)
                        picked_ids.add(it["passage_id"])
                        prog = True
            if not prog:
                break
        assert len(picked) == quota, f"Wave 003 {reg}: expected {quota}, got {len(picked)}"
        return picked

    # 80 CLASSICAL_PROSE (prioritized), 64 CLASSICAL_POETRY, 56 MSA_EXPOSITORY = 200 (10+8+7 = 25 per pkg)
    w3_prose = select_w3_reg("CLASSICAL_PROSE", 80, natural_min=68)
    w3_poetry = select_w3_reg("CLASSICAL_POETRY", 64, natural_min=36)
    w3_msa = select_w3_reg("MSA_EXPOSITORY", 56, natural_min=16)

    for lst in (w3_prose, w3_poetry, w3_msa):
        lst.sort(key=lambda r: (st_rank.get(get_stratum(r["passage_id"]), 99), -len(r["units"]), r["passage_id"]))

    pkg_order = [0, 4, 1, 5, 2, 6, 3, 7]
    w3_packages: List[List[Dict[str, Any]]] = [[] for _ in range(8)]
    for idx, r in enumerate(w3_prose):
        w3_packages[pkg_order[idx % 8]].append(r)
    for idx, r in enumerate(w3_poetry):
        w3_packages[pkg_order[idx % 8]].append(r)
    for idx, r in enumerate(w3_msa):
        w3_packages[pkg_order[idx % 8]].append(r)

    pkg_dir = out_dir / "wave_003_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)
    w3_pkg_paths: List[Path] = []
    w3_sel_manifest: List[Dict[str, Any]] = []
    for i, pkg in enumerate(w3_packages, start=1):
        assert len(pkg) == 25
        pkg_id = f"wave_003_pkg_{i:02d}"
        batch_group = "Batch_A_01_04" if i <= 4 else "Batch_B_05_08"
        p_path = pkg_dir / f"{pkg_id}.jsonl"
        write_jsonl(p_path, [to_blind_wave3_input(r, pkg_id) for r in pkg])
        w3_pkg_paths.append(p_path)
        for r in pkg:
            w3_sel_manifest.append({
                "work_package_id": pkg_id,
                "assignment_group": batch_group,
                "passage_id": r["passage_id"],
                "target_unit_id": r["target_unit_id"],
                "doc_work_id": r["source"]["doc_work_id"],
                "split_cluster_id": r["source"]["split_cluster_id"],
                "text_register": r["source"]["text_register"],
                "sampling_stratum_internal": get_stratum(r["passage_id"]),
                "unit_count": len(r["units"]),
                "context_continuity": r["context_continuity"],
            })

    w3_selected_pids = {m["passage_id"] for m in w3_sel_manifest}
    w3_remaining = [
        to_blind_wave3_input(r, "continuation_queue_wave_004")
        for r in w3_eligible
        if r["passage_id"] not in w3_selected_pids
    ]
    write_jsonl(out_dir / "production_selection_manifest.jsonl", w3_sel_manifest)
    write_jsonl(out_dir / "remaining_targets.jsonl", w3_remaining)
    write_jsonl(out_dir / "overlap_disposition_ledger.jsonl", overlap_ledger)

    # Write corrected annotation_contract.md & build wave_003_inputs.zip
    (out_dir / "annotation_contract.md").write_text(CORRECTED_ANNOTATION_CONTRACT_MD, encoding="utf-8")
    w3_zip_path = out_dir / "wave_003_inputs.zip"
    chk_lines: List[str] = []
    with zipfile.ZipFile(w3_zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_path in w3_pkg_paths:
            arc = f"packages/{p_path.name}"
            data = p_path.read_bytes()
            zf.writestr(arc, data)
            chk_lines.append(f"{sha256_bytes(data)}  {arc}")
        for rel in PINNED_BUNDLE_FILES:
            data = git_show_bytes(CONSOLIDATION_COMMIT, rel)
            zf.writestr(rel, data)
            chk_lines.append(f"{sha256_bytes(data)}  {rel}")
        c_bytes = (out_dir / "annotation_contract.md").read_bytes()
        zf.writestr("annotation_contract.md", c_bytes)
        chk_lines.append(f"{sha256_bytes(c_bytes)}  annotation_contract.md")
        zf.writestr("SHA256SUMS.txt", "\n".join(chk_lines) + "\n")

    # Remove temporary consolidation work dir so out_dir has only clean deliverables
    shutil.rmtree(inc_work_dir)

    hashes = {p.name: sha256_file(p) for p in w3_pkg_paths}
    hashes["wave_003_inputs.zip"] = sha256_file(w3_zip_path)
    hashes["BAYAN_internal_research_v0.2.zip"] = sha256_file(out_dir / "BAYAN_internal_research_v0.2.zip")

    wave_summary = {
        "task": "BAYAN-014D",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "v02_incremental_consolidation": inc_val_report["post_repair_v02_counts"],
        "pre_repair_regression_check": pre_regression,
        "wave_002_quality_screening": audit_summary,
        "wave_002_blind_review_sample_count": len(blind_sample),
        "wave_003_staging": {
            "input_remaining_488": len(rem_488),
            "eligible_after_exclusions": len(w3_eligible),
            "selected_targets": len(w3_sel_manifest),
            "counts_by_register": dict(Counter(m["text_register"] for m in w3_sel_manifest)),
            "counts_by_stratum_internal": dict(Counter(m["sampling_stratum_internal"] for m in w3_sel_manifest)),
            "remaining_for_wave_004": len(w3_remaining),
            "remaining_by_register": dict(Counter(r["source"]["text_register"] for r in w3_remaining)),
        },
        "sha256_hashes": hashes,
    }
    (out_dir / "wave_summary.json").write_text(
        json.dumps(wave_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    readme = f"""# BAYAN-014D — Wave 002 Integration, Quality Screening & Wave 003 Staging

- **Incremental Dataset (`BAYAN_internal_research_v0.2.zip`)**:
  - Primary candidates: `{inc_val_report['post_repair_v02_counts']['unique_primary_candidates']}` (`619` v0.1 + `100` Sol + `100` Neon).
  - Pre-repair regression: `{pre_regression['compiled_annotations']}` compiled annotations, `{pre_regression['compiled_passages']}` passages, `{pre_regression['quarantined_candidates']}` quarantined (`91/100` BAYAN-014B, `99/100` BAYAN-014C).
  - Post-repair (`BAYAN-010C-032` orphaned `extensions[0].*` evidence repaired): `{post_ce['compiled_annotations_count']}` compiled annotations (`+1`), `{post_ce['compiled_passages_count']}` passages (`+1`), `{post_ce['quarantined_count']}` quarantined (`-1`).
- **Quality Screening & Blind Review Sample**:
  - Screened all `200` Wave 002 annotations (`wave002_quality_audit.jsonl`); findings: `{audit_summary['by_severity']}`.
  - Selected `30` unique targets (`15` BAYAN-014B, `15` BAYAN-014C) in `wave002_blind_review_sample.jsonl` (+ private manifest `wave002_private_sample_manifest.jsonl`).
- **Wave 003 Production Staging (`wave_003_inputs.zip`)**:
  - `200` targets in `8 x 25` disjoint blind packages (`80` `CLASSICAL_PROSE`, `64` `CLASSICAL_POETRY`, `56` `MSA_EXPOSITORY`), with corrected `annotation_contract.md` matching `bayan-review-candidate/v1`.
  - `288` eligible targets remain in `remaining_targets.jsonl` for Wave 004.
"""
    (out_dir / "README.md").write_text(readme, encoding="utf-8")

    print(json.dumps(wave_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
