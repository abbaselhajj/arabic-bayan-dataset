#!/usr/bin/env python3
"""BAYAN-014A: Wave 002 production staging and independent evaluation reservation.

Validates the 860 remaining targets from BAYAN-011A against BAYAN v0.1
(consolidated_primary_candidates, quarantined, independent_evaluation_candidates),
Wave 001, historical/calibration stores, and internal near-duplicates;
reserves up to 100 source-disjoint targets from previously unseen works for
independent evaluation; selects 200 eligible targets for Wave 002 (8 x 25
disjoint blind packages: 01-04 Sol, 05-08 Neon); builds wave_002_inputs.zip
from pinned consolidation commit 49093f4972829e7359e361a0b0052571c3054328;
and writes all BAYAN-014A deliverables.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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

from bayan_dataset.consolidation import (  # noqa: E402
    _UnionFind,
    extract_target_unit,
    norm_ar,
    tok_jaccard,
)
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402

PINNED_COMPILER_COMMIT = "49093f4972829e7359e361a0b0052571c3054328"
ACQUISITION_COMMIT = "27a32fb38ec33af02f94e489b7c529223d24e778"
STAGING_COMMIT = "f33bec3a2ab4905e1a40b3d16aa34551ac182d7e"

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

ANNOTATION_CONTRACT_MD = """# BAYAN-014A Shared Annotation Contract (`bayan-review-candidate/v1`)

This contract governs Wave 002 linguistic annotation and review. All outputs **must** conform to the pinned `bayan-review-candidate/v1` schema (`ReviewedCandidateRecord` in `src/bayan_dataset/compiler.py`, `ConfigDict(extra="forbid")`) without creating a new schema or annotation framework.

## 1. Rhetorical Scope & Required Coverage

1. **All Five Rhetorical Families & Supported Subtypes**:
   - `TASHBIH` (including `MUFRAD` / `TAMTHILI` / `DIMNI`, `BALIGH`, etc.)
   - `ISTIARA` (`TASRIHIYYA`, `MAKNIYYA`, `TAMTHILIYYA`, `ASLIYYA`, `TABA_IYYA`)
   - `MAJAZ_MURSAL` (with explicit `alaqa` relation)
   - `KINAYA` (with `makni_anhu` and nullable fields omitted when inapplicable)
   - `TAMTHIL`
2. **Every Justified Independent and Nested Locus**:
   - Annotate every distinct figurative locus in `loci[]` with its `locus_id`, `context_sufficiency`, `locus_selectors[]`, and `analyses[]`.
   - Capture nested or overlapping figures as separate justified loci and link them via `inter_locus_relations[]` when warranted.
3. **Precise Component Boundaries**:
   - Every surface anchor must be a `SurfaceSelector`: `{"unit_id": ..., "text": ..., "granularity": ..., "occurrence": ...}`.
   - Use exact `text_base` substrings; supply 1-based `occurrence` whenever `text` occurs multiple times in the unit.
   - Select the minimal, exact `granularity` (`SUBWORD_PROCLITIC`, `SUBWORD_STEM`, `WORD`, `PHRASE`, `CLAUSE`, `SENTENCE`).
4. **Correct Implicit Concept Representation**:
   - Represent implied or elided components with `"realization": "IMPLICIT"` and an Arabic conceptual gloss (`implicit_concept_ar`), never by forcing a surface span.
5. **Exact Distinction Between `lafz_mustaar` and Broader Figurative Loci**:
   - For `ISTIARA`, anchor `lafz_mustaar` strictly to the borrowed lexical expression itself, distinct from the broader `locus_selectors[]` span.
6. **Applicable Comparison Grounds**:
   - Record `wajh_alshabah` whenever explicitly stated or clearly recoverable for `TASHBIH` / `TAMTHIL`, marking `field_evidence` as `SOURCE_EXPLICIT` vs `ANNOTATOR_INFERRED`.
7. **Evidence-Based `qarina`, `tarshih`, and `tajrid`**:
   - Anchor `qarina` (contextual/lexical clue preventing literal reading) and any `tarshih` (reinforcement of borrowed sense) or `tajrid` (reinforcement of target sense) to exact surface selectors supported by the text.
8. **Legitimate Alternative Analyses**:
   - When multiple classical or rhetorical readings are genuinely defensible, preserve them in ranked `analyses[]` (`rank: 1, 2, ...`) or `interpretations[]` (`interpretation_rank: 1, 2, ...`).
9. **Active Figurative Use vs. Conventionalized Lexical Usage**:
   - Consult `lexicons/frozen_urfiyya_lexicon.json`. Do not label dead/conventionalized lexicalized expressions (`urfiyya` / frozen idioms) as active rhetorical figures unless revitalized in context; record `hard_negative_cues` where appropriate.
10. **Unresolved vs. Literal-Negative Status**:
    - If a passage is genuinely literal (0 figurative loci), set `"confirmed_literal_negative": true` and `"loci": []`.
    - If a passage or field cannot be resolved due to missing/ambiguous context or uncertainty, set `"review_status": "UNRESOLVED"` and list the paths in `"unresolved_fields"`—never fabricate a literal-negative or guess missing context.
11. **Preservation of Original Arabic Text**:
    - Never edit, normalize, or alter `units[].text_display`, `units[].text_base`, `target_text_display`, or `target_text_base`.
12. **Rights-Pending Governance**:
    - All Wave 002 targets carry `commercial_release_eligible: false` and `rights_verification_status` pending edition/article clearance. Use strictly for internal research annotation; do not redistribute or commit corpus text to public repositories.

## 2. Reference Files Included in `wave_002_inputs.zip`

- `docs/annotation_compiler.md`: Complete `bayan-review-candidate/v1` specification, working examples, and compiler CLI usage.
- `lexicons/frozen_urfiyya_lexicon.json`: Frozen conventionalized-expression lexicon.
- `src/bayan_dataset/compiler.py` & `schema.py`: Pinned Pydantic v2 validation & compilation rules.
- `scripts/compile_candidates.py`: Deterministic compiler entrypoint for verifying candidate JSONL outputs.
"""


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def write_jsonl(path: Path, records: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def git_show_bytes(commit: str, rel_path: str) -> bytes:
    return subprocess.check_output(["git", "show", f"{commit}:{rel_path}"], cwd=REPO_ROOT)


def to_blind_input(r: Dict[str, Any], pkg_id: str) -> Dict[str, Any]:
    """Strip heuristic sampling signals, expected families, and prior annotations."""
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
    parser = argparse.ArgumentParser(description="Stage BAYAN-014A deliverables.")
    parser.add_argument("--inputs-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    inp_dir: Path = args.inputs_dir
    out_dir: Path = args.out_dir
    v01_dir = inp_dir / "bayan_v01" / "BAYAN_internal_research_v0.1"
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    out_dir.mkdir(parents=True, exist_ok=True)
    pkg_dir = out_dir / "wave_002_packages"
    pkg_dir.mkdir(parents=True, exist_ok=True)

    # 1. Load remaining 860 targets & recover internal sampling_stratum from BAYAN-010A-R2
    rem_records = load_jsonl(inp_dir / "remaining_targets.jsonl")
    assert len(rem_records) == 860, f"Expected 860 remaining targets, got {len(rem_records)}"

    raw_bytes = git_show_bytes(ACQUISITION_COMMIT, "_inbox_from_task/BAYAN-010A-R2/raw_candidates.jsonl")
    raw_by_pid = {
        r["passage_id"]: r
        for r in (json.loads(ln) for ln in raw_bytes.decode("utf-8").splitlines() if ln.strip())
    }
    id_map = load_jsonl(inp_dir / "identity_mapping.jsonl")
    new_to_old = {x["new_passage_id"]: x["old_passage_id"] for x in id_map}

    # Validate exact identity and base projection without mutating text/context
    for r in rem_records:
        src = r["source"]
        calc_pid = compute_passage_id(src["doc_work_id"], src["text_register"], r["units"])
        if calc_pid != r["passage_id"]:
            raise ValueError(f"passage_id mismatch for {r['passage_id']}: {calc_pid}")
        for u in r["units"]:
            tb, _ = project_to_base(u["text_display"])
            if tb != u["text_base"]:
                raise ValueError(f"text_base mismatch in {r['passage_id']} unit {u['unit_id']}")

    def get_stratum(r: Dict[str, Any]) -> str:
        old_pid = new_to_old.get(r["passage_id"], r["passage_id"])
        raw = raw_by_pid.get(old_pid)
        return raw["sampling_stratum"] if raw else "UNKNOWN"

    # 2. Load all reference datasets for overlap & source-work checks
    primary = load_jsonl(v01_dir / "consolidated_primary_candidates.jsonl")
    quar = load_jsonl(v01_dir / "quarantined.jsonl")
    indep = load_jsonl(v01_dir / "independent_evaluation_candidates.jsonl")

    wave1: List[Dict[str, Any]] = []
    with zipfile.ZipFile(inp_dir / "wave_001_inputs.zip", "r") as zf:
        for name in sorted(zf.namelist()):
            if name.startswith("packages/") and name.endswith(".jsonl"):
                for ln in zf.read(name).decode("utf-8").splitlines():
                    if ln.strip():
                        wave1.append(json.loads(ln))

    cal_009b = load_jsonl(inp_dir / "bayan_009b_calibration.jsonl") if (inp_dir / "bayan_009b_calibration.jsonl").is_file() else []
    cand_009a = load_jsonl(inp_dir / "bayan_009a_candidates.jsonl") if (inp_dir / "bayan_009a_candidates.jsonl").is_file() else []

    seen_works: Set[str] = set()
    prim_target_norms: Dict[str, List[str]] = defaultdict(list)
    prim_unit_norms: Dict[str, List[str]] = defaultdict(list)
    indep_unit_norms: Dict[str, List[str]] = defaultdict(list)
    wave1_unit_norms: Dict[str, List[str]] = defaultdict(list)
    ref_target_list: List[Tuple[str, str, str]] = []  # (label, cid, norm_target)

    def _index_records(label: str, recs: List[Dict[str, Any]], is_quar: bool = False) -> None:
        for rec in recs:
            obj = rec.get("original_candidate", rec) if is_quar else rec
            cid = rec.get("candidate_id") or rec.get("passage_id") or label
            dw = obj.get("source", {}).get("doc_work_id")
            if dw:
                seen_works.add(dw)
            _, _, tb = extract_target_unit(obj)
            nt = norm_ar(tb)
            if nt:
                ref_target_list.append((label, cid, nt))
                if label in ("v01_primary", "v01_quarantined", "cal_009a", "cal_009b"):
                    prim_target_norms[nt].append(f"{label}:{cid}")
            for u in obj.get("units", []):
                un = norm_ar(u.get("text_display") or u.get("text_base") or "")
                if un:
                    if label == "v01_indep_eval":
                        indep_unit_norms[un].append(f"{label}:{cid}")
                    elif label == "wave_001":
                        wave1_unit_norms[un].append(f"{label}:{cid}")
                    else:
                        prim_unit_norms[un].append(f"{label}:{cid}")

    _index_records("v01_primary", primary)
    _index_records("v01_quarantined", quar, is_quar=True)
    _index_records("v01_indep_eval", indep)
    _index_records("wave_001", wave1)
    _index_records("cal_009b", cal_009b)
    _index_records("cal_009a", cand_009a)

    for sd_name in ["samples", "pilot_50", "wild_batch_01", "wild_batch_02", "gold_batch_03"]:
        pp = REPO_ROOT / "data" / sd_name / "passages.jsonl"
        if pp.is_file():
            for obj in load_jsonl(pp):
                pid = obj["passage_id"]
                if obj.get("doc_work_id"):
                    seen_works.add(obj["doc_work_id"])
                for u in obj.get("units", []):
                    un = norm_ar(u.get("text_base") or u.get("text_display") or "")
                    if un:
                        prim_target_norms[un].append(f"repo_{sd_name}:{pid}")
                        prim_unit_norms[un].append(f"repo_{sd_name}:{pid}")
                        ref_target_list.append((f"repo_{sd_name}", pid, un))

    # 3. Classify exclusions & overlaps
    disposition_ledger: List[Dict[str, Any]] = []
    eligible_records: List[Dict[str, Any]] = []
    excluded_pids: Set[str] = set()

    for r in rem_records:
        pid = r["passage_id"]
        nt = norm_ar(r["target_text_base"])
        unit_norms = [norm_ar(u["text_base"]) for u in r["units"] if u.get("text_base")]

        if nt in prim_target_norms:
            excluded_pids.add(pid)
            disposition_ledger.append({
                "passage_id": pid,
                "doc_work_id": r["source"]["doc_work_id"],
                "text_register": r["source"]["text_register"],
                "overlap_kind": "EXACT_NORMALIZED_TARGET_PREVIOUSLY_ANNOTATED",
                "matched_references": sorted(set(prim_target_norms[nt])),
                "disposition": "EXCLUDED_FROM_NEW_TARGETS",
                "reason": "Target already annotated/quarantined in BAYAN v0.1 or historical stores.",
            })
            continue

        indep_hits = sorted({hit for un in unit_norms for hit in indep_unit_norms.get(un, [])})
        if indep_hits:
            excluded_pids.add(pid)
            disposition_ledger.append({
                "passage_id": pid,
                "doc_work_id": r["source"]["doc_work_id"],
                "text_register": r["source"]["text_register"],
                "overlap_kind": "INDEPENDENT_EVAL_UNIT_OVERLAP",
                "matched_references": indep_hits[:10],
                "disposition": "EXCLUDED_FROM_PRODUCTION_TRAINING",
                "reason": "Shares target or contextual unit with v0.1 independent_evaluation_candidates.jsonl.",
            })
            continue

        eligible_records.append(r)

    # 4. Build leakage groups over eligible records (doc_work_id, split_cluster_id, shared units, near-dups)
    uf = _UnionFind([r["passage_id"] for r in eligible_records])
    by_work: Dict[str, List[str]] = defaultdict(list)
    by_cluster: Dict[str, List[str]] = defaultdict(list)
    by_unit: Dict[str, List[str]] = defaultdict(list)
    norm_targets: Dict[str, str] = {}

    for r in eligible_records:
        pid = r["passage_id"]
        src = r["source"]
        by_work[src["doc_work_id"]].append(pid)
        by_cluster[src["split_cluster_id"]].append(pid)
        norm_targets[pid] = norm_ar(r["target_text_base"])
        for u in r["units"]:
            un = norm_ar(u["text_base"])
            if un:
                by_unit[un].append(pid)

    for grp in list(by_work.values()) + list(by_cluster.values()) + list(by_unit.values()):
        for other in grp[1:]:
            uf.union(grp[0], other)

    # Pairwise containment / near-dup within eligible_records
    elig_pids = sorted(norm_targets.keys())
    near_dup_pairs: List[Tuple[str, str, float]] = []
    for i in range(len(elig_pids)):
        pa = elig_pids[i]
        nta = norm_targets[pa]
        for j in range(i + 1, len(elig_pids)):
            pb = elig_pids[j]
            ntb = norm_targets[pb]
            if not nta or not ntb or nta == ntb:
                continue
            shorter, longer = (nta, ntb) if len(nta) <= len(ntb) else (ntb, nta)
            if len(shorter) >= 15 and len(shorter.split()) >= 3 and shorter in longer:
                uf.union(pa, pb)
                disposition_ledger.append({
                    "passage_id": pa,
                    "related_passage_id": pb,
                    "overlap_kind": "CONTAINMENT_DUPLICATE",
                    "disposition": "RETAIN_AND_GROUP_FOR_LEAKAGE_PREVENTION",
                })
            else:
                jac = tok_jaccard(nta, ntb)
                if jac >= 0.75:
                    uf.union(pa, pb)
                    near_dup_pairs.append((pa, pb, round(jac, 4)))
                    disposition_ledger.append({
                        "passage_id": pa,
                        "related_passage_id": pb,
                        "overlap_kind": "NEAR_DUPLICATE_TEXT",
                        "token_jaccard": round(jac, 4),
                        "disposition": "RETAIN_AND_GROUP_FOR_LEAKAGE_PREVENTION",
                    })

    # Also record v0.1 primary / wave_001 unit overlaps as informational (not excluded)
    for r in eligible_records:
        pid = r["passage_id"]
        un_list = [norm_ar(u["text_base"]) for u in r["units"]]
        p_hits = sorted({h for un in un_list for h in prim_unit_norms.get(un, [])})
        w_hits = sorted({h for un in un_list for h in wave1_unit_norms.get(un, [])})
        if p_hits or w_hits:
            disposition_ledger.append({
                "passage_id": pid,
                "doc_work_id": r["source"]["doc_work_id"],
                "overlap_kind": "SHARED_CONTEXTUAL_UNIT_WITH_TRAIN_OR_WAVE1",
                "matched_references": (p_hits + w_hits)[:6],
                "disposition": "RETAIN_IN_TRAINING_POOL_WITH_WORK_GROUPING",
            })

    # Assign leakage_group_id
    groups_by_root: Dict[str, List[str]] = defaultdict(list)
    for pid in elig_pids:
        groups_by_root[uf.find(pid)].append(pid)

    pid_to_lg: Dict[str, str] = {}
    elig_by_pid = {r["passage_id"]: r for r in eligible_records}
    leakage_groups_raw: List[Dict[str, Any]] = []
    for idx, (_, members) in enumerate(sorted(groups_by_root.items()), start=1):
        lg_id = f"LG014A-{idx:04d}"
        members_sorted = sorted(members)
        for m in members_sorted:
            pid_to_lg[m] = lg_id
        works = sorted({elig_by_pid[m]["source"]["doc_work_id"] for m in members_sorted})
        regs = sorted({elig_by_pid[m]["source"]["text_register"] for m in members_sorted})
        unseen_all = all(w not in seen_works for w in works)
        leakage_groups_raw.append({
            "leakage_group_id": lg_id,
            "member_count": len(members_sorted),
            "passage_ids": members_sorted,
            "doc_work_ids": works,
            "text_registers": regs,
            "unseen_source_disjoint_from_prior_waves": unseen_all,
        })

    # 5. Reserve up to 100 targets from previously unseen, source-disjoint works
    unseen_lgs = [lg for lg in leakage_groups_raw if lg["unseen_source_disjoint_from_prior_waves"]]
    # Score unseen LGs: select ~8-9 rare-family-containing LGs (giving ~11-12 RARE_FAMILY_CANDIDATE)
    # and then predominantly NATURAL LGs to reach 100 targets cleanly by whole leakage groups.
    rare_lgs = []
    nat_lgs = []
    for lg in unseen_lgs:
        strata = Counter(get_stratum(elig_by_pid[p]) for p in lg["passage_ids"])
        lg["_strata"] = strata
        if strata["RARE_FAMILY_CANDIDATE"] > 0:
            rare_lgs.append(lg)
        else:
            nat_lgs.append(lg)

    # Sort deterministically: rare_lgs by (-rare_count, member_count, lg_id)
    rare_lgs.sort(key=lambda g: (-g["_strata"]["RARE_FAMILY_CANDIDATE"], g["member_count"], g["leakage_group_id"]))
    # Sort nat_lgs by (-natural_ratio, -natural_count, lg_id)
    nat_lgs.sort(key=lambda g: (-(g["_strata"]["NATURAL"] / g["member_count"]), -g["_strata"]["NATURAL"], g["leakage_group_id"]))

    reserved_lgs: List[Dict[str, Any]] = []
    reserved_count = 0
    rare_target_cap = 12  # Keep ~5 unseen rare-family targets for Wave 002 training too
    rare_picked = 0
    for lg in rare_lgs:
        rc = lg["_strata"]["RARE_FAMILY_CANDIDATE"]
        if rare_picked + rc <= rare_target_cap and reserved_count + lg["member_count"] <= 50:
            reserved_lgs.append(lg)
            reserved_count += lg["member_count"]
            rare_picked += rc

    # Fill up to 100 using whole unseen natural-rich leakage groups (exact fit)
    for lg in nat_lgs:
        if reserved_count + lg["member_count"] <= 100:
            reserved_lgs.append(lg)
            reserved_count += lg["member_count"]
        if reserved_count == 100:
            break

    reserved_lg_ids = {lg["leakage_group_id"] for lg in reserved_lgs}
    reserved_pids: Set[str] = {p for lg in reserved_lgs for p in lg["passage_ids"]}

    eval_records_out: List[Dict[str, Any]] = []
    for lg in sorted(reserved_lgs, key=lambda g: g["leakage_group_id"]):
        for pid in lg["passage_ids"]:
            r = elig_by_pid[pid]
            st = get_stratum(r)
            if st == "NATURAL":
                subset = "natural_sample"
            elif st == "RARE_FAMILY_CANDIDATE":
                subset = "challenge_rare_family"
            else:
                subset = "challenge_auxiliary"
            rec_out = to_blind_input(r, "independent_evaluation_reservation")
            rec_out["evaluation_subset"] = subset
            rec_out["leakage_group_id"] = lg["leakage_group_id"]
            rec_out["sampling_stratum_internal"] = st
            eval_records_out.append(rec_out)

    write_jsonl(out_dir / "evaluation_reservation.jsonl", eval_records_out)

    # 6. Select 200 distinct eligible training candidates outside all reserved evaluation leakage groups
    train_pool = [r for r in eligible_records if pid_to_lg[r["passage_id"]] not in reserved_lg_ids]

    # Avoid picking both sides of any near-duplicate pair
    blocked_near_dup_pids: Set[str] = set()
    for pa, pb, _ in near_dup_pairs:
        if pb not in reserved_pids:
            blocked_near_dup_pids.add(pb)
    train_pool_dedup = [r for r in train_pool if r["passage_id"] not in blocked_near_dup_pids]

    # Register targets: 72 CLASSICAL_PROSE, 64 CLASSICAL_POETRY, 64 MSA_EXPOSITORY = 200
    # Prioritizing rare-family, hard-negative, context-dependent, multi-locus, figurative-enriched
    # while keeping a substantial NATURAL subset (~105-115 targets).
    priority_order = [
        "RARE_FAMILY_CANDIDATE",
        "POTENTIAL_HARD_NEGATIVE",
        "CONTEXT_DEPENDENT",
        "MULTI_LOCUS_CANDIDATE",
        "FIGURATIVE_ENRICHED",
        "NATURAL",
    ]

    def select_for_register(reg: str, quota: int, natural_min: int) -> List[Dict[str, Any]]:
        cands = [r for r in train_pool_dedup if r["source"]["text_register"] == reg]
        by_st: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in cands:
            by_st[get_stratum(r)].append(r)
        for st in by_st:
            # Deterministic sort by (doc_work_id, passage_id)
            by_st[st].sort(key=lambda x: (x["source"]["doc_work_id"], x["passage_id"]))

        picked: List[Dict[str, Any]] = []
        picked_ids: Set[str] = set()

        # First reserve natural_min from NATURAL (diversified across works via round-robin by work)
        nat_by_work: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for r in by_st["NATURAL"]:
            nat_by_work[r["source"]["doc_work_id"]].append(r)
        work_keys = sorted(nat_by_work.keys())
        while len(picked) < natural_min:
            progressed = False
            for wk in work_keys:
                if nat_by_work[wk] and len(picked) < natural_min:
                    item = nat_by_work[wk].pop(0)
                    picked.append(item)
                    picked_ids.add(item["passage_id"])
                    progressed = True
            if not progressed:
                break

        # Next fill up to quota from prioritized enrichment strata (round-robin across strata)
        enr_keys = [k for k in priority_order if k != "NATURAL" and by_st[k]]
        while len(picked) < quota:
            progressed = False
            for k in enr_keys:
                if by_st[k] and len(picked) < quota:
                    item = by_st[k].pop(0)
                    if item["passage_id"] not in picked_ids:
                        picked.append(item)
                        picked_ids.add(item["passage_id"])
                        progressed = True
            if not progressed:
                break

        # If still under quota, fill from remaining NATURAL
        while len(picked) < quota:
            progressed = False
            for wk in work_keys:
                if nat_by_work[wk] and len(picked) < quota:
                    item = nat_by_work[wk].pop(0)
                    if item["passage_id"] not in picked_ids:
                        picked.append(item)
                        picked_ids.add(item["passage_id"])
                        progressed = True
            if not progressed:
                break

        assert len(picked) == quota, f"Register {reg}: expected {quota}, got {len(picked)}"
        return picked

    sel_prose = select_for_register("CLASSICAL_PROSE", 72, natural_min=60)
    sel_poetry = select_for_register("CLASSICAL_POETRY", 64, natural_min=28)
    sel_msa = select_for_register("MSA_EXPOSITORY", 64, natural_min=24)

    # Sort each register list by (stratum_priority, len(units), passage_id) so round-robin across 8 packages balances complexity
    st_rank = {s: i for i, s in enumerate(priority_order)}
    for lst in (sel_prose, sel_poetry, sel_msa):
        lst.sort(key=lambda r: (st_rank.get(get_stratum(r), 99), -len(r["units"]), r["passage_id"]))

    # Distribute into 8 disjoint packages of 25: 9 prose + 8 poetry + 8 MSA each
    # Interleave Sol (0..3) and Neon (4..7) so both annotators get balanced strata
    pkg_order = [0, 4, 1, 5, 2, 6, 3, 7]
    packages: List[List[Dict[str, Any]]] = [[] for _ in range(8)]
    for idx, r in enumerate(sel_prose):
        packages[pkg_order[idx % 8]].append(r)
    for idx, r in enumerate(sel_poetry):
        packages[pkg_order[idx % 8]].append(r)
    for idx, r in enumerate(sel_msa):
        packages[pkg_order[idx % 8]].append(r)

    for p_idx, pkg in enumerate(packages):
        assert len(pkg) == 25, f"Package {p_idx + 1} has {len(pkg)} targets"

    selected_pids = {r["passage_id"] for pkg in packages for r in pkg}
    assert len(selected_pids) == 200
    assert not (selected_pids & reserved_pids)

    # Write 8 blind packages (01-04 Sol, 05-08 Neon)
    pkg_paths: List[Path] = []
    selection_manifest: List[Dict[str, Any]] = []
    for i, pkg in enumerate(packages, start=1):
        pkg_id = f"wave_002_pkg_{i:02d}"
        annotator = "Sol" if i <= 4 else "Neon"
        p_path = pkg_dir / f"{pkg_id}.jsonl"
        write_jsonl(p_path, [to_blind_input(r, pkg_id) for r in pkg])
        pkg_paths.append(p_path)
        for r in pkg:
            selection_manifest.append({
                "work_package_id": pkg_id,
                "assigned_annotator": annotator,
                "passage_id": r["passage_id"],
                "target_unit_id": r["target_unit_id"],
                "doc_work_id": r["source"]["doc_work_id"],
                "split_cluster_id": r["source"]["split_cluster_id"],
                "leakage_group_id": pid_to_lg[r["passage_id"]],
                "text_register": r["source"]["text_register"],
                "sampling_stratum_internal": get_stratum(r),
                "unit_count": len(r["units"]),
                "context_continuity": r["context_continuity"],
            })

    write_jsonl(out_dir / "production_selection_manifest.jsonl", selection_manifest)

    # Write remaining_targets.jsonl (unselected eligible targets outside reserved eval & Wave 002)
    remaining_out = [
        to_blind_input(r, "continuation_queue_wave_003")
        for r in train_pool
        if r["passage_id"] not in selected_pids
    ]
    write_jsonl(out_dir / "remaining_targets.jsonl", remaining_out)

    # Write overlap_disposition_ledger.jsonl
    write_jsonl(out_dir / "overlap_disposition_ledger.jsonl", disposition_ledger)

    # Write leakage_group_manifest.json
    for lg in leakage_groups_raw:
        lg.pop("_strata", None)
        lg["assignment"] = (
            "RESERVED_INDEPENDENT_EVAL"
            if lg["leakage_group_id"] in reserved_lg_ids
            else ("WAVE_002_PARTICIPATING" if any(p in selected_pids for p in lg["passage_ids"]) else "CONTINUATION_QUEUE")
        )
    leakage_manifest = {
        "task": "BAYAN-014A",
        "total_eligible_targets": len(eligible_records),
        "total_leakage_groups": len(leakage_groups_raw),
        "reserved_evaluation_leakage_groups": len(reserved_lg_ids),
        "reserved_evaluation_targets": len(reserved_pids),
        "leakage_groups": leakage_groups_raw,
    }
    (out_dir / "leakage_group_manifest.json").write_text(
        json.dumps(leakage_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Write evaluation_reservation_manifest.json
    eval_manifest = {
        "task": "BAYAN-014A",
        "status": "PRE_ANNOTATION_RESERVED_NOT_GOLD_STANDARD",
        "total_reserved_targets": len(eval_records_out),
        "reserved_leakage_groups": len(reserved_lg_ids),
        "reserved_works_count": len({r["source"]["doc_work_id"] for r in eval_records_out}),
        "counts_by_register": dict(Counter(r["source"]["text_register"] for r in eval_records_out)),
        "counts_by_evaluation_subset": dict(Counter(r["evaluation_subset"] for r in eval_records_out)),
        "counts_by_internal_sampling_stratum": dict(Counter(r["sampling_stratum_internal"] for r in eval_records_out)),
        "register_shortfall_report": {
            "CLASSICAL_POETRY": "0 previously unseen source-disjoint works available in the 860 remaining pool (all 7 poetry works appeared in BAYAN v0.1). No new sources acquired per task constraints.",
            "CLASSICAL_PROSE": "0 previously unseen source-disjoint works available in the 860 remaining pool (maqamat_alhariri appeared in BAYAN v0.1). No new sources acquired per task constraints.",
            "MSA_EXPOSITORY": f"{len(eval_records_out)} targets reserved from {len({r['source']['doc_work_id'] for r in eval_records_out})} previously unseen source-disjoint articles.",
        },
        "ground_truth_disclaimer": "sampling_stratum_internal is a heuristic sampling tag only and does not establish rhetorical family membership. Reserved material awaits independent annotation and adjudication.",
    }
    (out_dir / "evaluation_reservation_manifest.json").write_text(
        json.dumps(eval_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Write annotation_contract.md
    (out_dir / "annotation_contract.md").write_text(ANNOTATION_CONTRACT_MD, encoding="utf-8")

    # Build wave_002_inputs.zip
    zip_path = out_dir / "wave_002_inputs.zip"
    checksum_lines: List[str] = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p_path in pkg_paths:
            arc = f"packages/{p_path.name}"
            data = p_path.read_bytes()
            zf.writestr(arc, data)
            checksum_lines.append(f"{sha256_bytes(data)}  {arc}")
        for rel in PINNED_BUNDLE_FILES:
            data = git_show_bytes(PINNED_COMPILER_COMMIT, rel)
            zf.writestr(rel, data)
            checksum_lines.append(f"{sha256_bytes(data)}  {rel}")
        contract_bytes = (out_dir / "annotation_contract.md").read_bytes()
        zf.writestr("annotation_contract.md", contract_bytes)
        checksum_lines.append(f"{sha256_bytes(contract_bytes)}  annotation_contract.md")
        zf.writestr("SHA256SUMS.txt", "\n".join(checksum_lines) + "\n")

    # Package hashes & annotator breakdown
    pkg_hashes = {p.name: sha256_file(p) for p in pkg_paths}
    pkg_hashes["wave_002_inputs.zip"] = sha256_file(zip_path)

    sol_recs = [m for m in selection_manifest if m["assigned_annotator"] == "Sol"]
    neon_recs = [m for m in selection_manifest if m["assigned_annotator"] == "Neon"]

    wave_summary = {
        "task": "BAYAN-014A",
        "start_utc": start_utc,
        "end_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checkpoints": {
            "consolidation": PINNED_COMPILER_COMMIT,
            "acquisition": ACQUISITION_COMMIT,
            "staging": STAGING_COMMIT,
        },
        "input_inventory": {
            "remaining_targets_input": len(rem_records),
            "excluded_previously_annotated_targets": sum(
                1 for d in disposition_ledger if d["overlap_kind"] == "EXACT_NORMALIZED_TARGET_PREVIOUSLY_ANNOTATED"
            ),
            "excluded_v01_independent_eval_unit_overlaps": sum(
                1 for d in disposition_ledger if d["overlap_kind"] == "INDEPENDENT_EVAL_UNIT_OVERLAP"
            ),
            "eligible_pool_after_exclusions": len(eligible_records),
        },
        "reserved_independent_evaluation": {
            "total_reserved": len(eval_records_out),
            "reserved_leakage_groups": len(reserved_lg_ids),
            "reserved_works_count": eval_manifest["reserved_works_count"],
            "counts_by_register": eval_manifest["counts_by_register"],
            "counts_by_evaluation_subset": eval_manifest["counts_by_evaluation_subset"],
            "register_shortfall_noted": True,
        },
        "wave_002_production": {
            "total_targets": len(selection_manifest),
            "packages_count": len(pkg_paths),
            "assignments": {
                "Sol": {
                    "packages": [f"wave_002_pkg_{i:02d}.jsonl" for i in range(1, 5)],
                    "total_targets": len(sol_recs),
                    "by_register": dict(Counter(m["text_register"] for m in sol_recs)),
                    "by_sampling_stratum_internal": dict(Counter(m["sampling_stratum_internal"] for m in sol_recs)),
                },
                "Neon": {
                    "packages": [f"wave_002_pkg_{i:02d}.jsonl" for i in range(5, 9)],
                    "total_targets": len(neon_recs),
                    "by_register": dict(Counter(m["text_register"] for m in neon_recs)),
                    "by_sampling_stratum_internal": dict(Counter(m["sampling_stratum_internal"] for m in neon_recs)),
                },
            },
            "counts_by_register": dict(Counter(m["text_register"] for m in selection_manifest)),
            "natural_vs_heuristic_enriched": {
                "NATURAL": sum(1 for m in selection_manifest if m["sampling_stratum_internal"] == "NATURAL"),
                "HEURISTIC_ENRICHED_TOTAL": sum(1 for m in selection_manifest if m["sampling_stratum_internal"] != "NATURAL"),
                "by_stratum": dict(Counter(m["sampling_stratum_internal"] for m in selection_manifest)),
            },
        },
        "remaining_eligible_targets_after_wave_002": len(remaining_out),
        "remaining_by_register": dict(Counter(r["source"]["text_register"] for r in remaining_out)),
        "context_and_provenance_limitations": [
            f"UNVERIFIED_POST_FILTER_ADJACENCY retained on {sum(1 for r in rem_records if r.get('context_continuity') == 'UNVERIFIED_POST_FILTER_ADJACENCY')} multi-unit records.",
            "All targets carry commercial_release_eligible=False pending independent edition/article clearance.",
            "0 previously unseen CLASSICAL_POETRY or CLASSICAL_PROSE works were available in the 860 pool; all 100 independent evaluation reservation targets are MSA_EXPOSITORY.",
            "NATURAL stratum is partly the complement of heuristic categories and is not an unbiased prevalence benchmark.",
        ],
        "sha256_hashes": pkg_hashes,
    }
    (out_dir / "wave_summary.json").write_text(
        json.dumps(wave_summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    readme_text = f"""# BAYAN-014A — Wave 002 Production & Independent Evaluation Reservation

- **Input inventory**: {len(rem_records)} remaining targets from BAYAN-011A.
- **Exclusions**: {len(excluded_pids)} excluded ({wave_summary['input_inventory']['excluded_previously_annotated_targets']} previously annotated targets; {wave_summary['input_inventory']['excluded_v01_independent_eval_unit_overlaps']} sharing units with v0.1 independent evaluation).
- **Eligible pool**: {len(eligible_records)} targets across {len(leakage_groups_raw)} leakage groups.
- **Independent evaluation reservation**: {len(eval_records_out)} targets across {len(reserved_lg_ids)} source-disjoint unseen `MSA_EXPOSITORY` leakage groups (`natural_sample`: {eval_manifest['counts_by_evaluation_subset'].get('natural_sample', 0)}, `challenge_rare_family`: {eval_manifest['counts_by_evaluation_subset'].get('challenge_rare_family', 0)}, `challenge_auxiliary`: {eval_manifest['counts_by_evaluation_subset'].get('challenge_auxiliary', 0)}). Not a gold-standard set yet; awaits independent annotation.
- **Wave 002 production**: 200 targets in 8 disjoint 25-target blind packages (`wave_002_pkg_01`–`04` -> **Sol**, `wave_002_pkg_05`–`08` -> **Neon**), balanced at 9 `CLASSICAL_PROSE`, 8 `CLASSICAL_POETRY`, 8 `MSA_EXPOSITORY` per package.
- **Remaining continuation queue**: {len(remaining_out)} eligible targets in `remaining_targets.jsonl`.
"""
    (out_dir / "README.md").write_text(readme_text, encoding="utf-8")

    print(json.dumps(wave_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
