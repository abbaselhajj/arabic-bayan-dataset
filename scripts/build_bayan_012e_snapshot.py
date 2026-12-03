#!/usr/bin/env python3
"""BAYAN-012E: Build provisional unified dataset & offline reviewer inspection package."""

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

from bayan_dataset.compiler import compile_candidate, compile_candidates  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.store_validator import (  # noqa: E402
    load_urfiyya_lexicon,
    validate_combined_stores,
    validate_store,
)

IN_012C = Path("/tmp/bayan_012c_inputs")
IN_012E = Path("/tmp/bayan_012e_inputs")
OUT_ROOT = REPO_ROOT / "_inbox_from_task" / "BAYAN-012E"
SNAP_DIR = OUT_ROOT / "BAYAN_provisional_snapshot"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_target_base(rec: dict) -> str:
    tuid = rec.get("target_unit_id", "u0")
    for u in rec.get("units", []):
        if u.get("unit_id") == tuid:
            disp = u.get("text_display") or u.get("text") or ""
            try:
                base, _ = project_to_base(disp)
                return base
            except Exception:
                return disp
    return ""


def main() -> int:
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    if SNAP_DIR.exists():
        shutil.rmtree(SNAP_DIR)
    SNAP_DIR.mkdir(parents=True, exist_ok=True)

    lex_path = REPO_ROOT / "lexicons" / "frozen_urfiyya_lexicon.json"
    lex = load_urfiyya_lexicon(lex_path)
    lexicon_ids = {e.entry_id for e in lex.entries}

    # 1. Load 619 primary candidates from authoritative latest sources
    primary_sources = [
        ("BAYAN-010C", sorted((IN_012C / "BAYAN-010C").glob("reviewed_candidates_*.jsonl"))),
        ("BAYAN-010C", [IN_012C / "BAYAN-010C" / "new_target_candidates.jsonl"]),
        ("BAYAN-012D", [IN_012E / "bayan_012d.jsonl"]),
        ("BAYAN-012B", [IN_012E / "bayan_012b.jsonl"]),
        ("RECOVERED_BATCH_04", [IN_012E / "batch04_recovered.jsonl"]),
        ("BAYAN-011B", sorted((IN_012C / "BAYAN-011B").glob("candidates_*.jsonl"))),
        ("BAYAN-011C", sorted((IN_012C / "BAYAN-011C").glob("candidates_*.jsonl"))),
    ]

    orig_candidates: List[dict] = []
    orig_ws_by_cid: Dict[str, str] = {}
    counts_by_ws: Counter = Counter()

    for ws, flist in primary_sources:
        for fp in flist:
            for ln in fp.read_text(encoding="utf-8").splitlines():
                if not ln.strip():
                    continue
                obj = json.loads(ln)
                orig_candidates.append(obj)
                orig_ws_by_cid[obj["candidate_id"]] = ws
                counts_by_ws[ws] += 1

    # Load 50 independent evaluation records (BAYAN-011D)
    indep_eval: List[dict] = []
    for fp in sorted((IN_012C / "BAYAN-011D").glob("independent_candidates_*.jsonl")):
        for ln in fp.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                indep_eval.append(json.loads(ln))

    # 2. Check cross-workstream target overlaps among the 619 primary candidates
    by_target_base: Dict[str, List[Tuple[int, dict]]] = defaultdict(list)
    for idx, c in enumerate(orig_candidates):
        tb = extract_target_base(c)
        if tb:
            by_target_base[tb].append((idx, c))

    cross_ws_overlaps: List[dict] = []
    for tb, grp in by_target_base.items():
        if len(grp) > 1:
            cross_ws_overlaps.append({
                "target_text_base": tb,
                "records": [
                    {
                        "candidate_id": c["candidate_id"],
                        "workstream": orig_ws_by_cid[c["candidate_id"]],
                        "review_status": c.get("review_status"),
                    }
                    for _, c in grp
                ],
            })

    # 3. Prepare temporary test-approval copies for compiler without bypassing linguistic uncertainty
    test_copies: List[dict] = []
    orig_by_cid: Dict[str, dict] = {c["candidate_id"]: c for c in orig_candidates}
    test_approved_cids: Set[str] = set()
    licensing_only_cleared_cids: Set[str] = set()
    commercial_gate_counts: Counter = Counter()

    for orig in orig_candidates:
        cid = orig["candidate_id"]
        tc = json.loads(json.dumps(orig))
        uf = list(tc.get("unresolved_fields") or [])
        has_oos = any(fe.get("status") == "OUT_OF_SCHEMA" for fe in tc.get("field_evidence", []))
        lic_only_uf = bool(uf) and all(
            x.startswith("source.license") or x.startswith("source.rights") for x in uf
        )

        # Commercial-release gate check on original/test-approved copy
        if tc.get("review_status") == "NEEDS_REVIEW" and not has_oos and (not uf or lic_only_uf):
            tc["review_status"] = "APPROVED"
            test_approved_cids.add(cid)
            if lic_only_uf:
                tc["unresolved_fields"] = []
                licensing_only_cleared_cids.add(cid)

        res_comm = compile_candidate(tc, lexicon_ids=lexicon_ids, commercial_release=True)
        commercial_gate_counts[res_comm.outcome] += 1
        test_copies.append(tc)

    # Compile provisional snapshot in isolated internal mode
    compiled = compile_candidates(test_copies, lexicon_ids=lexicon_ids, commercial_release=False)

    # Restore true original_candidate & add provisional warning on sidecars
    for sc in compiled["sidecars"]:
        cid = sc.get("candidate_id")
        if cid in orig_by_cid:
            sc["original_candidate"] = orig_by_cid[cid]
        if cid in test_approved_cids:
            sc.setdefault("warnings", []).append(
                "PROVISIONAL_TEST_APPROVAL_ONLY: Original review_status was NEEDS_REVIEW; "
                "temporarily approved for internal reviewer inspection only (not human/scientific approval)."
            )
        if cid in licensing_only_cleared_cids:
            sc.setdefault("warnings", []).append(
                "LICENSING_ONLY_UNRESOLVED: Original candidate had licensing-related unresolved_fields; "
                "internal inspection only, NOT cleared for commercial release."
            )

    # Restore original_candidate on quarantined records too
    for q in compiled["quarantined"]:
        cid = q.get("candidate_id")
        if cid in orig_by_cid:
            q["original_candidate"] = orig_by_cid[cid]

    # Write JSONL outputs into BAYAN_provisional_snapshot/
    p_path = SNAP_DIR / "passages.jsonl"
    a_path = SNAP_DIR / "annotations.jsonl"
    s_path = SNAP_DIR / "evidence_sidecars.jsonl"
    q_path = SNAP_DIR / "quarantined.jsonl"

    p_path.write_text(
        "".join(json.dumps(p.model_dump(mode="json", exclude_none=True), ensure_ascii=False) + "\n" for p in compiled["passages"]),
        encoding="utf-8",
    )
    a_path.write_text(
        "".join(json.dumps(a.model_dump(mode="json", exclude_none=True), ensure_ascii=False) + "\n" for a in compiled["annotations"]),
        encoding="utf-8",
    )
    s_path.write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in compiled["sidecars"]),
        encoding="utf-8",
    )
    q_path.write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in compiled["quarantined"]),
        encoding="utf-8",
    )
    (SNAP_DIR / "original_candidates.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in orig_candidates),
        encoding="utf-8",
    )
    (SNAP_DIR / "independent_evaluation_candidates.jsonl").write_text(
        "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in indep_eval),
        encoding="utf-8",
    )

    # Copy existing reviewer HTML unchanged
    shutil.copy2(
        REPO_ROOT / "tools" / "reviewer" / "bayan_bgrg_reviewer.html",
        SNAP_DIR / "bayan_bgrg_reviewer.html",
    )

    # Run store_validator + combined-store validation
    store_rep = validate_store(p_path, a_path, lexicon_path=lex_path, require_non_empty=True)
    comb_rep = validate_combined_stores(
        stores=[SNAP_DIR],
        lexicon_path=lex_path,
        require_non_empty=True,
    )

    # Compute detailed annotation & component metrics from compiled annotations
    alt_analyses_count = 0
    multi_interp_count = 0
    realization_counts: Counter = Counter()
    ext_qarina_count = 0

    def count_arg_realization(arg: Any) -> None:
        if isinstance(arg, dict) and "realization" in arg:
            realization_counts[arg["realization"]] += 1

    for ann in compiled["annotations"]:
        ad = ann.model_dump(mode="json", exclude_none=True)
        interps = ad.get("interpretations", [])
        if len(interps) > 1:
            multi_interp_count += 1
        for it in interps:
            for loc in it.get("loci", []):
                analyses = loc.get("analyses", [])
                if len(analyses) > 1:
                    alt_analyses_count += 1
                for an in analyses:
                    fr = an.get("frame", {})
                    for k, v in fr.items():
                        if k == "pairings" and isinstance(v, list):
                            for pr in v:
                                for pk in ("mushabbah", "mushabbah_bihi", "pair_adat", "pair_wajh"):
                                    count_arg_realization(pr.get(pk))
                        elif k == "target" and isinstance(v, dict):
                            for tk in ("mawsuf_bearer", "explicit_sifa", "explicit_locus_container", "mawsuf_anchor"):
                                count_arg_realization(v.get(tk))
                        elif k == "qarina" and isinstance(v, dict):
                            if v.get("clue_nature") == "SIYAQIYYA_KHARIJIYYA":
                                ext_qarina_count += 1
                        else:
                            count_arg_realization(v)

    quarantine_reasons_summary: Counter = Counter()
    for q in compiled["quarantined"]:
        for r in q.get("reasons", ["<unspecified>"]):
            key = r.split(":")[0][:80]
            quarantine_reasons_summary[key] += 1

    val_report = {
        "task": "BAYAN-012E",
        "store_validation_valid": store_rep.is_valid,
        "combined_store_validation_valid": comb_rep.is_valid,
        "store_issues": [i.message_en for i in store_rep.issues],
        "combined_issues": [i.message_en for i in comb_rep.issues],
        "passages_count": store_rep.passage_count,
        "units_count": store_rep.unit_count,
        "annotations_count": store_rep.annotation_count,
        "figurative_unit_count": store_rep.figurative_unit_count,
        "literal_unit_count": store_rep.literal_unit_count,
        "locus_count": store_rep.locus_count,
        "hard_negative_cue_count": store_rep.hard_negative_count,
        "primary_loci_by_family": dict(store_rep.frame_counts),
        "license_tier_counts": dict(store_rep.license_tier_counts),
        "alternative_analyses_loci_count": alt_analyses_count,
        "multi_interpretation_annotations_count": multi_interp_count,
        "external_siyaqiyya_qarina_count": ext_qarina_count,
        "component_realization_counts": dict(realization_counts),
        "commercial_release_gate_counts": dict(commercial_gate_counts),
    }
    (SNAP_DIR / "validation_report.json").write_text(
        json.dumps(val_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    end_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = {
        "task": "BAYAN-012E",
        "status": "PROVISIONAL_INTERNAL_INSPECTION_ONLY",
        "start_utc": start_utc,
        "end_utc": end_utc,
        "primary_candidates_retrieved": len(orig_candidates),
        "counts_by_source_workstream": dict(counts_by_ws),
        "independent_evaluation_candidates": len(indep_eval),
        "cross_workstream_overlaps": cross_ws_overlaps,
        "compiled_passages": len(compiled["passages"]),
        "compiled_annotations": len(compiled["annotations"]),
        "quarantined_count": len(compiled["quarantined"]),
        "quarantine_reasons_summary": dict(quarantine_reasons_summary),
        "temporary_test_approved_count": len(test_approved_cids),
        "licensing_only_cleared_for_internal_test_count": len(licensing_only_cleared_cids),
        "notes": [
            "BAYAN-012A linguistic remediation is pending; Wave 001 (011B/011C) remains provisional.",
            "Temporary test approval is strictly for internal reviewer inspection and is NOT scientific/human approval or commercial clearance.",
        ],
    }
    (SNAP_DIR / "snapshot_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    readme_text = """# BAYAN Provisional Unified Dataset Snapshot (BAYAN-012E)

> **PROVISIONAL INTERNAL INSPECTION SNAPSHOT ONLY** — Not commercial-release cleared and not human-approved gold truth. `BAYAN-012A` linguistic remediation is pending.

## How to Inspect on Windows (No Python or Terminal Required)

1. Extract `BAYAN_provisional_snapshot.zip` to a local folder on your computer.
2. Double-click **`bayan_bgrg_reviewer.html`** to open it directly in Edge, Chrome, or Firefox.
3. Click the **Upload / Load Custom Files** button (or drag-and-drop all four files at once onto the dropzone):
   - `passages.jsonl`
   - `annotations.jsonl`
   - `evidence_sidecars.jsonl`
   - `quarantined.jsonl`
4. Use the sidebar filters to inspect:
   - All five rhetorical families (`التشبيه`, `الاستعارة`, `المجاز المرسل`, `الكناية`, `المجاز العقلي`)
   - Literal-negative units (`0 مواضع`) and Hard Negative Cues
   - Unlabeled contextual units (`UNLABELED`)
   - Quarantined candidates (`QUARANTINED`) with their original evidence and compiler reasons
   - Sidecar provenance, field-level evidence, and provisional test-approval warnings

## Included Files

- `bayan_bgrg_reviewer.html` — Unmodified existing BGRG v2.1-Core Reviewer
- `passages.jsonl` — Compiled passages
- `annotations.jsonl` — Compiled annotations
- `evidence_sidecars.jsonl` — Compiler evidence sidecars (preserving original `NEEDS_REVIEW` candidates)
- `quarantined.jsonl` — Unresolved / unrepresentable / conflicting candidates with original evidence
- `original_candidates.jsonl` — All 619 original primary candidates untouched
- `independent_evaluation_candidates.jsonl` — 50 overlapping `BAYAN-011D` independent evaluation records
- `snapshot_manifest.json` — Provisional snapshot counts & provenance summary
- `validation_report.json` — `store_validator` & `validate_combined_stores` results
"""
    (SNAP_DIR / "README.md").write_text(readme_text, encoding="utf-8")

    # Package into BAYAN_provisional_snapshot.zip
    zip_path = OUT_ROOT / "BAYAN_provisional_snapshot.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(SNAP_DIR.iterdir()):
            zf.write(fp, arcname=f"BAYAN_provisional_snapshot/{fp.name}")

    # Copy top-level manifest, validation_report, README for Drive upload
    shutil.copy2(SNAP_DIR / "snapshot_manifest.json", OUT_ROOT / "snapshot_manifest.json")
    shutil.copy2(SNAP_DIR / "validation_report.json", OUT_ROOT / "validation_report.json")
    shutil.copy2(SNAP_DIR / "README.md", OUT_ROOT / "README.md")

    print(json.dumps({
        "manifest": manifest,
        "validation": val_report,
        "zip_bytes": zip_path.stat().st_size,
        "zip_sha256": sha256_file(zip_path),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
