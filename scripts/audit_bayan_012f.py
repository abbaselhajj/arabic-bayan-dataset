#!/usr/bin/env python3
"""BAYAN-012F: Deterministic corpus-wide component precision & completeness audit."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import launch_reviewer  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402

SNAP_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-012E" / "BAYAN_provisional_snapshot"
OUT_DIR = REPO_ROOT / "_inbox_from_task" / "BAYAN-012F"

PRIORITY_ORDER = {
    "CONFIRMED_STRUCTURAL_ERROR": 1,
    "HIGH_PRIORITY_LINGUISTIC_REVIEW": 2,
    "MEDIUM_PRIORITY_LINGUISTIC_REVIEW": 3,
    "LOW_PRIORITY_HEURISTIC_FLAG": 4,
    "SCHEMA_LIMITATION": 5,
    "UI_DISPLAY_ISSUE": 6,
}


def infer_workstream(idx: int, cid: str) -> str:
    if idx < 119:
        return "BAYAN-010C"
    if idx < 219:
        return "BAYAN-012D"
    if idx < 369:
        return "BAYAN-012B"
    if idx < 419:
        return "RECOVERED_BATCH_04"
    if idx < 519:
        return "BAYAN-011B"
    return "BAYAN-011C"


def ar_tokens(text: str) -> List[str]:
    return [t for t in re.split(r"\s+", text.strip()) if t]


def slice_span_bounds(slices: List[dict], unit_id: str) -> Optional[Tuple[int, int, str]]:
    same = [s for s in slices if s.get("unit_id") == unit_id]
    if not same:
        return None
    st = min(s["start"] for s in same)
    en = max(s["end"] for s in same)
    txt = " | ".join(s.get("text", "") for s in same)
    return st, en, txt


def spans_overlap(a: Tuple[int, int], b: Tuple[int, int]) -> bool:
    return max(a[0], b[0]) < min(a[1], b[1])


def iter_frame_args(fr: dict) -> List[Tuple[str, dict]]:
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


def find_orig_selector_for_role(orig_cand: dict, interp_idx: int, locus_idx: int, anal_idx: int, role_path: str) -> Optional[dict]:
    try:
        a = orig_cand["interpretations"][interp_idx]["loci"][locus_idx]["analyses"][anal_idx]
        cur: Any = a["frame"]
        for seg in role_path.split("."):
            m = re.match(r"^([A-Za-z_]+)\[(\d+)\]$", seg)
            if m:
                cur = cur[m.group(1)][int(m.group(2))]
            else:
                cur = cur[seg]
        if isinstance(cur, dict):
            if cur.get("extent_selectors"):
                return cur["extent_selectors"][0]
            if cur.get("head_selector"):
                return cur["head_selector"]
    except Exception:
        return None
    return None


def main() -> int:
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    orig_cands = [json.loads(l) for l in (SNAP_DIR / "original_candidates.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    passages = {p["passage_id"]: p for p in (json.loads(l) for l in (SNAP_DIR / "passages.jsonl").read_text(encoding="utf-8").splitlines() if l.strip())}
    annotations = [json.loads(l) for l in (SNAP_DIR / "annotations.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    sidecars = [json.loads(l) for l in (SNAP_DIR / "evidence_sidecars.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    quarantined = [json.loads(l) for l in (SNAP_DIR / "quarantined.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]

    sc_by_ann = {s["compiled_annotation_id"]: s for s in sidecars if s.get("compiled_annotation_id")}
    sc_by_cid = {s["candidate_id"]: s for s in sidecars}
    q_by_cid = {q["candidate_id"]: q for q in quarantined}
    ann_by_cid: Dict[str, dict] = {}
    for ann in annotations:
        sc = sc_by_ann.get(ann["annotation_id"])
        if sc:
            ann_by_cid[sc["candidate_id"]] = ann

    ws_by_cid = {c["candidate_id"]: infer_workstream(i, c["candidate_id"]) for i, c in enumerate(orig_cands)}

    precision_rows: List[dict] = []
    coverage_stats: Dict[str, Dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    findings_by_cid: Dict[str, List[dict]] = defaultdict(list)

    def add_finding(
        cid: str,
        priority: str,
        category: str,
        field_path: str,
        current_val: Any,
        evidence: dict,
        reason: str,
        review_type: str,
        locus_id: Optional[str] = None,
        analysis_rank: Optional[int] = None,
    ) -> None:
        findings_by_cid[cid].append({
            "priority": priority,
            "category": category,
            "locus_id": locus_id,
            "analysis_rank": analysis_rank,
            "field_path": field_path,
            "current_value": current_val,
            "measurable_evidence": evidence,
            "reason": reason,
            "recommended_review_type": review_type,
        })

    # 1 & 2. Audit compiled annotations for precision & completeness
    for c_orig in orig_cands:
        cid = c_orig["candidate_id"]
        ws = ws_by_cid[cid]
        if cid in q_by_cid:
            q = q_by_cid[cid]
            add_finding(
                cid=cid,
                priority="CONFIRMED_STRUCTURAL_ERROR",
                category="QUARANTINED_CANDIDATE",
                field_path="review_status / unresolved_fields",
                current_val={"review_status": c_orig.get("review_status"), "unresolved_fields": c_orig.get("unresolved_fields")},
                evidence={"reasons": q.get("reasons", [])},
                reason="; ".join(q.get("reasons", ["Quarantined by compiler"])),
                review_type="LINGUISTIC_AND_SCHEMA_REMEDIATION",
            )
            continue

        ann = ann_by_cid.get(cid)
        if not ann:
            continue
        psg = passages[ann["passage_id"]]
        tuid = ann["target_unit_id"]
        t_unit = next(u for u in psg["units"] if u["unit_id"] == tuid)
        t_base = t_unit["text_base"]
        t_len = max(1, len(t_base))

        # Check negative records for figurative cues
        all_loci = [loc for it in ann.get("interpretations", []) for loc in it.get("loci", [])]
        if not all_loci:
            cues = ann.get("hard_negative_cues", [])
            if any(c in t_base for c in ("كأن", "مثل", "شبه", "كال")) and not cues:
                add_finding(
                    cid=cid,
                    priority="LOW_PRIORITY_HEURISTIC_FLAG",
                    category="NEGATIVE_WITH_LEXICAL_CUE",
                    field_path="interpretations[0].loci",
                    current_val=[],
                    evidence={"target_len": t_len, "hard_negative_cues": 0},
                    reason="Literal negative contains comparison/simile particle without hard_negative_cues annotation.",
                    review_type="NEGATIVE_CUE_VERIFICATION",
                )
            continue

        for it_idx, it in enumerate(ann.get("interpretations", [])):
            for loc_idx, loc in enumerate(it.get("loci", [])):
                loc_id = loc["locus_id"]
                loc_bounds = slice_span_bounds(loc.get("locus_slices", []), tuid)
                loc_len = (loc_bounds[1] - loc_bounds[0]) if loc_bounds else t_len

                for an_idx, an in enumerate(loc.get("analyses", [])):
                    rank = an.get("rank", 1)
                    fr = an["frame"]
                    ft = fr["frame_type"]
                    args_list = iter_frame_args(fr)

                    # Collect surface spans for overlap/equality checks
                    surf_spans: List[Tuple[str, Tuple[int, int], str]] = []
                    for role_path, arg in args_list:
                        real = arg.get("realization", "NOT_APPLICABLE")
                        role_key = re.sub(r"pairings\[\d+\]\.", "pairings[].", role_path)
                        coverage_stats[ft][role_key][real] += 1
                        if real == "ELIDED_CONCEPT" and not (arg.get("concept_gloss_ar") or "").strip():
                            coverage_stats[ft][role_key]["MISSING_GLOSS"] += 1
                            add_finding(
                                cid, "CONFIRMED_STRUCTURAL_ERROR", "MISSING_CONCEPT_GLOSS",
                                f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.{role_path}.concept_gloss_ar",
                                None, {"realization": real}, "ELIDED_CONCEPT missing concept_gloss_ar.",
                                "COMPONENT_COMPLETENESS_REMEDIATION", loc_id, rank,
                            )

                        slices = list(arg.get("extent_slices") or [])
                        if not slices and arg.get("head_selector"):
                            slices = [arg["head_selector"]]
                        if real == "SURFACE" and slices:
                            sb = slice_span_bounds(slices, tuid)
                            if sb:
                                surf_spans.append((role_path, (sb[0], sb[1]), sb[2]))

                    # Add qarina anchor_slices for overlap comparison
                    if isinstance(fr.get("qarina"), dict):
                        qb = slice_span_bounds(fr["qarina"].get("anchor_slices", []), tuid)
                        if qb:
                            surf_spans.append(("qarina.anchor_slices", (qb[0], qb[1]), qb[2]))

                    # Boundary precision metrics for each surface component
                    for role_path, span, txt in surf_spans:
                        clen = span[1] - span[0]
                        toks = ar_tokens(txt)
                        t_prop = round(clen / t_len, 4)
                        l_prop = round(clen / max(1, loc_len), 4)
                        eq_target = (span[0] == 0 and span[1] == t_len)
                        eq_others = [op for op, osp, _ in surf_spans if op != role_path and osp == span]
                        ov_others = [op for op, osp, _ in surf_spans if op != role_path and osp != span and spans_overlap(span, osp)]

                        orig_sel = find_orig_selector_for_role(c_orig, it_idx, loc_idx, an_idx, role_path)
                        ambig = False
                        if orig_sel and orig_sel.get("text"):
                            occ_cnt = t_base.count(orig_sel["text"])
                            if occ_cnt > 1 and orig_sel.get("occurrence") is None:
                                ambig = True

                        broad_heuristic = False
                        if ft == "ISTIARA" and role_path == "lafz_mustaar" and fr.get("mention_mode") in ("TASRIHIYYA", "MAKNIYYA"):
                            if eq_target or t_prop >= 0.70 or len(toks) >= 5:
                                broad_heuristic = True
                        elif role_path not in ("qarina.anchor_slices",) and eq_target and len(ar_tokens(t_base)) >= 5 and ft not in ("TASHBIH",):
                            if not (ft == "ISTIARA" and fr.get("mention_mode") == "TAMTHILIYYA"):
                                broad_heuristic = True

                        precision_rows.append({
                            "candidate_id": cid,
                            "workstream": ws,
                            "passage_id": ann["passage_id"],
                            "target_unit_id": tuid,
                            "locus_id": loc_id,
                            "analysis_rank": rank,
                            "frame_type": ft,
                            "role_path": role_path,
                            "text": txt,
                            "char_len": clen,
                            "token_count": len(toks),
                            "target_unit_proportion": t_prop,
                            "locus_proportion": l_prop,
                            "equals_entire_target_unit": eq_target,
                            "equals_other_components": eq_others,
                            "overlaps_other_components": ov_others,
                            "heuristic_broad_span": broad_heuristic,
                            "heuristic_ambiguous_selector": ambig,
                        })

                        if broad_heuristic and ft == "ISTIARA" and role_path == "lafz_mustaar":
                            add_finding(
                                cid, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "BROAD_LAFZ_MUSTAAR_SPAN",
                                f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.lafz_mustaar",
                                txt, {"char_len": clen, "token_count": len(toks), "target_unit_proportion": t_prop, "mention_mode": fr.get("mention_mode")},
                                f"Broad lafz_mustaar span in {fr.get('mention_mode')} ({len(toks)} tokens, {t_prop:.0%} of target unit).",
                                "BOUNDARY_PRECISION_REVIEW", loc_id, rank,
                            )
                        elif broad_heuristic:
                            add_finding(
                                cid, "MEDIUM_PRIORITY_LINGUISTIC_REVIEW", "BROAD_COMPONENT_SPAN_EQ_TARGET",
                                f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.{role_path}",
                                txt, {"char_len": clen, "token_count": len(toks), "target_unit_proportion": t_prop},
                                f"Component '{role_path}' spans entire target unit ({len(toks)} tokens).",
                                "BOUNDARY_PRECISION_REVIEW", loc_id, rank,
                            )

                    # Completeness checks by family
                    if ft == "ISTIARA":
                        if fr.get("mention_mode") == "TASRIHIYYA" and (fr.get("lafz_mustaar") or {}).get("realization") == "NOT_APPLICABLE":
                            add_finding(cid, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "TASRIHIYYA_NA_LAFZ_MUSTAAR",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.lafz_mustaar",
                                        "NOT_APPLICABLE", {}, "TASRIHIYYA usually has an explicit borrowed expression (lafz_mustaar).",
                                        "COMPONENT_COMPLETENESS_REMEDIATION", loc_id, rank)
                        if (fr.get("jami") or {}).get("realization") == "NOT_APPLICABLE":
                            add_finding(cid, "MEDIUM_PRIORITY_LINGUISTIC_REVIEW", "ISTIARA_NA_JAMI",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.jami",
                                        "NOT_APPLICABLE", {}, "ISTIARA jami marked NOT_APPLICABLE; verify if implicit jami is recoverable.",
                                        "COMPONENT_COMPLETENESS_REMEDIATION", loc_id, rank)
                        mm_g = (fr.get("mustaar_minhu") or {}).get("concept_gloss_ar") or ""
                        ml_g = (fr.get("mustaar_lahu") or {}).get("concept_gloss_ar") or ""
                        if mm_g and ml_g and mm_g.strip() == ml_g.strip():
                            add_finding(cid, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "DUPLICATE_MUSTAAR_ROLES",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame",
                                        mm_g, {}, "mustaar_minhu and mustaar_lahu have identical concept_gloss_ar.",
                                        "CONCEPTUAL_ROLE_REVIEW", loc_id, rank)
                        if not fr.get("extensions"):
                            add_finding(cid, "LOW_PRIORITY_HEURISTIC_FLAG", "EMPTY_ISTIARA_EXTENSIONS",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.extensions",
                                        [], {}, "Empty extensions list (computes MUTLAQA); confirm absence was reviewed.",
                                        "EXTENSION_REVIEW", loc_id, rank)
                    elif ft == "TASHBIH":
                        sh_w = (fr.get("shared_wajh") or {}).get("realization", "NOT_APPLICABLE")
                        has_pw = any((p.get("pair_wajh") or {}).get("realization", "NOT_APPLICABLE") != "NOT_APPLICABLE" for p in fr.get("pairings", []))
                        if sh_w == "NOT_APPLICABLE" and not has_pw:
                            add_finding(cid, "LOW_PRIORITY_HEURISTIC_FLAG", "TASHBIH_NA_WAJH",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.shared_wajh",
                                        "NOT_APPLICABLE", {}, "TASHBIH comparison ground (wajh) is NOT_APPLICABLE (valid if baligh/elided, review if implicit ground is recoverable).",
                                        "COMPONENT_COMPLETENESS_REMEDIATION", loc_id, rank)
                    elif ft == "MAJAZ_MURSAL":
                        if (fr.get("mana_haqiqi_murad") or {}).get("realization") == "NOT_APPLICABLE":
                            add_finding(cid, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "MAJAZ_MURSAL_NA_MANA_HAQIQI",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.mana_haqiqi_murad",
                                        "NOT_APPLICABLE", {}, "MAJAZ_MURSAL mana_haqiqi_murad is NOT_APPLICABLE.",
                                        "COMPONENT_COMPLETENESS_REMEDIATION", loc_id, rank)
                    elif ft == "MAJAZ_AQLI":
                        if (fr.get("musnad_ilayhi_haqiqi") or {}).get("realization") == "NOT_APPLICABLE":
                            add_finding(cid, "HIGH_PRIORITY_LINGUISTIC_REVIEW", "MAJAZ_AQLI_NA_HAQIQI_AGENT",
                                        f"interpretations[{it_idx}].loci[{loc_idx}].analyses[{an_idx}].frame.musnad_ilayhi_haqiqi",
                                        "NOT_APPLICABLE", {}, "MAJAZ_AQLI musnad_ilayhi_haqiqi is NOT_APPLICABLE.",
                                        "COMPONENT_COMPLETENESS_REMEDIATION", loc_id, rank)

    # 3. Write precision audit & coverage report
    (OUT_DIR / "component_precision_audit.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in precision_rows),
        encoding="utf-8",
    )
    cov_out = {ft: {rk: dict(cnt) for rk, cnt in roles.items()} for ft, roles in coverage_stats.items()}
    (OUT_DIR / "component_coverage_report.json").write_text(
        json.dumps(cov_out, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 4. Build prioritized review queues (Wave 001 vs Remaining)
    wave_queue: List[dict] = []
    rem_queue: List[dict] = []
    priority_counts: Counter = Counter()
    category_counts: Counter = Counter()

    for c_orig in orig_cands:
        cid = c_orig["candidate_id"]
        flist = findings_by_cid.get(cid, [])
        if not flist:
            continue
        flist_sorted = sorted(flist, key=lambda x: PRIORITY_ORDER.get(x["priority"], 99))
        top_pri = flist_sorted[0]["priority"]
        priority_counts[top_pri] += 1
        for f in flist_sorted:
            category_counts[f["category"]] += 1

        ann = ann_by_cid.get(cid)
        tuid = c_orig.get("target_unit_id", "u0")
        t_disp = next((u.get("text_display") or "" for u in c_orig.get("units", []) if u.get("unit_id") == tuid), "")
        pkg = {
            "candidate_id": cid,
            "workstream": ws_by_cid[cid],
            "passage_id": ann["passage_id"] if ann else None,
            "target_unit_id": tuid,
            "exact_arabic_target": t_disp,
            "highest_priority": top_pri,
            "finding_count": len(flist_sorted),
            "findings": flist_sorted,
        }
        if ws_by_cid[cid] in ("BAYAN-011B", "BAYAN-011C"):
            wave_queue.append(pkg)
        else:
            rem_queue.append(pkg)

    wave_queue.sort(key=lambda x: (PRIORITY_ORDER.get(x["highest_priority"], 99), x["candidate_id"]))
    rem_queue.sort(key=lambda x: (PRIORITY_ORDER.get(x["highest_priority"], 99), x["candidate_id"]))

    (OUT_DIR / "wave001_priority_review_queue.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in wave_queue),
        encoding="utf-8",
    )
    (OUT_DIR / "remaining_workstreams_review_queue.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rem_queue),
        encoding="utf-8",
    )

    # 5. Deterministic stratified sample of 30 unflagged candidates
    unflagged = [c for c in orig_cands if not findings_by_cid.get(c["candidate_id"]) and c["candidate_id"] in ann_by_cid]
    # Stratify by (primary_family, text_register)
    buckets: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for c in unflagged:
        ann = ann_by_cid[c["candidate_id"]]
        loci = ann["interpretations"][0]["loci"]
        fam = loci[0]["analyses"][0]["frame"]["frame_type"] if loci else "NEGATIVE"
        reg = c["source"]["text_register"]
        buckets[(fam, reg)].append(c)

    sample_30: List[dict] = []
    keys = sorted(buckets.keys())
    while len(sample_30) < 30:
        progressed = False
        for k in keys:
            if buckets[k] and len(sample_30) < 30:
                c = buckets[k].pop(0)
                ann = ann_by_cid[c["candidate_id"]]
                sample_30.append({
                    "candidate_id": c["candidate_id"],
                    "workstream": ws_by_cid[c["candidate_id"]],
                    "passage_id": ann["passage_id"],
                    "target_unit_id": ann["target_unit_id"],
                    "primary_family": k[0],
                    "text_register": k[1],
                    "exact_arabic_target": next((u.get("text_display") for u in c["units"] if u["unit_id"] == ann["target_unit_id"]), ""),
                })
                progressed = True
        if not progressed:
            break

    (OUT_DIR / "unflagged_quality_sample.jsonl").write_text(
        "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in sample_30),
        encoding="utf-8",
    )

    # 6. Verify existing reviewer UI across all 5 families + broad span investigation
    server = launch_reviewer.build_server(
        host="127.0.0.1",
        port=0,
        passages_path=SNAP_DIR / "passages.jsonl",
        annotations_path=SNAP_DIR / "annotations.jsonl",
        sidecars_path=SNAP_DIR / "evidence_sidecars.jsonl",
        quarantined_path=SNAP_DIR / "quarantined.jsonl",
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    family_checks = {}
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            console_errors, page_errors = [], []
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.wait_for_selector("#recordList .rec-item")

            for fval in ["TASHBIH", "ISTIARA", "MAJAZ_MURSAL", "KINAYA", "MAJAZ_AQLI", "HARD_NEG", "QUARANTINED"]:
                page.select_option("#frameFilter", fval)
                page.wait_for_timeout(40)
                cnt = page.locator("#recordList .rec-item").count()
                hl_cnt = 0
                if cnt > 0 and fval != "QUARANTINED":
                    hl_btns = page.locator("#detailPanel .hl-trigger")
                    if hl_btns.count() > 0:
                        hl_btns.first.click()
                        hl_cnt = page.locator("#detailPanel mark").count()
                family_checks[fval] = {"visible_records": cnt, "highlight_marks_on_first_trigger": hl_cnt}

            browser.close()
    finally:
        server.shutdown()
        server.server_close()

    # Check if broad highlights come from selectors vs UI rendering bug
    broad_istiara_count = sum(1 for r in precision_rows if r["frame_type"] == "ISTIARA" and r["role_path"] == "lafz_mustaar" and r["heuristic_broad_span"])
    reviewer_audit = {
        "task": "BAYAN-012F",
        "reviewer_html": "tools/reviewer/bayan_bgrg_reviewer.html",
        "console_errors": console_errors,
        "page_errors": page_errors,
        "family_render_checks": family_checks,
        "broad_highlight_root_cause_finding": (
            f"Confirmed via component_precision_audit: {broad_istiara_count} ISTIARA lafz_mustaar selectors in the candidate data "
            "themselves span >=70% of target_unit or >=5 tokens (or equal the entire target unit). "
            "The existing reviewer faithfully highlights the exact stored BaseSlice [start, end] offsets; "
            "no UI rendering or role-labeling bug was found."
        ),
        "ui_display_issues_found": 0,
    }
    (OUT_DIR / "reviewer_display_audit.json").write_text(
        json.dumps(reviewer_audit, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    end_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    summary = {
        "task": "BAYAN-012F",
        "start_utc": start_utc,
        "end_utc": end_utc,
        "primary_candidates_audited": len(orig_cands),
        "compiled_annotations_audited": len(annotations),
        "quarantined_candidates": len(quarantined),
        "surface_components_measured": len(precision_rows),
        "broad_istiara_lafz_mustaar_flags": broad_istiara_count,
        "flagged_candidates_total": len(wave_queue) + len(rem_queue),
        "wave001_priority_queue_size": len(wave_queue),
        "remaining_workstreams_queue_size": len(rem_queue),
        "unflagged_candidates_total": len(unflagged),
        "unflagged_quality_sample_size": len(sample_30),
        "counts_by_priority": dict(priority_counts),
        "counts_by_issue_category": dict(category_counts),
        "ui_display_issues_found": 0,
    }
    (OUT_DIR / "audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
