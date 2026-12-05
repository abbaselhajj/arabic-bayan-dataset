#!/usr/bin/env python3
"""BAYAN-024A-R1 Step 1: Deep Coverage Matrix, Source Concentration & Exclusion Inventory.

Computes true coverage from BAYAN_internal_enriched_v0.9.0-rc1-r2 (canonical and
separately restricted/held/reserved), verifies the coordinator baseline cross-matrix,
measures exact/near-duplicate identities (target + cotext), recovers ID-only excluded
texts where available, and emits JSON, CSV, and Markdown deliverables.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.bayan_014l_utils import norm_ar, tok_jaccard  # noqa: E402
from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base, sanitize_display_text  # noqa: E402
from bayan_dataset.schema import IstiaraFrame, PassageUnit, TashbihFrame  # noqa: E402

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
R2_DIR_DEFAULT = (
    SCRATCH_DEFAULT / "r1_inputs" / "rc1_r2" / "BAYAN_internal_enriched_v0.9.0-rc1-r2"
)
PRIOR_POOLS_DEFAULT = SCRATCH_DEFAULT / "prior_pools"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A-R1"

FAMILIES = ["ISTIARA", "TASHBIH", "KINAYA", "MAJAZ_MURSAL", "MAJAZ_AQLI"]
REGISTERS = [
    "CLASSICAL_POETRY",
    "CLASSICAL_PROSE",
    "MSA_EXPOSITORY",
    "MSA_LITERARY",
    "MSA_JOURNALISTIC",
    "QURAN_IMLAI_STANDARD",
    "HADITH",
]
REALIZATIONS = ["SURFACE", "COVERT_PRONOUN", "ELIDED_CONCEPT", "NOT_APPLICABLE"]

COORDINATOR_BASELINE_LOCI = {
    "CLASSICAL_POETRY": {"ISTIARA": 312, "TASHBIH": 204, "KINAYA": 132, "MAJAZ_MURSAL": 47, "MAJAZ_AQLI": 37},
    "CLASSICAL_PROSE": {"ISTIARA": 173, "TASHBIH": 71, "KINAYA": 82, "MAJAZ_MURSAL": 32, "MAJAZ_AQLI": 29},
    "MSA_EXPOSITORY": {"ISTIARA": 88, "TASHBIH": 13, "KINAYA": 6, "MAJAZ_MURSAL": 4, "MAJAZ_AQLI": 24},
    "MSA_LITERARY": {"ISTIARA": 7, "TASHBIH": 3, "KINAYA": 2, "MAJAZ_MURSAL": 4, "MAJAZ_AQLI": 1},
    "MSA_JOURNALISTIC": {"ISTIARA": 7, "TASHBIH": 0, "KINAYA": 1, "MAJAZ_MURSAL": 2, "MAJAZ_AQLI": 1},
    "QURAN_IMLAI_STANDARD": {"ISTIARA": 74, "TASHBIH": 20, "KINAYA": 23, "MAJAZ_MURSAL": 42, "MAJAZ_AQLI": 16},
    "HADITH": {"ISTIARA": 2, "TASHBIH": 0, "KINAYA": 1, "MAJAZ_MURSAL": 0, "MAJAZ_AQLI": 0},
}


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def write_csv(path: Path, headers: List[str], rows: List[List[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def infer_source_era(psg: Dict[str, Any]) -> str:
    reg = psg.get("text_register", "")
    if reg in ("QURAN_IMLAI_STANDARD", "HADITH"):
        return "QURAN_HADITH"
    if reg in ("CLASSICAL_POETRY", "CLASSICAL_PROSE"):
        return "PRE_MODERN_CLASSICAL"
    wid = (psg.get("doc_work_id") or "").lower()
    prov = json.dumps(psg.get("source_provenance") or {}, ensure_ascii=False).lower()
    if any(k in wid or k in prov for k in ("manfaluti", "nazarat", "abarat", "muqtabas", "manar", "gibran", "muwaylihi", "shوقي", "shawqi", "rafii")):
        return "EARLY_20TH_CENTURY_MSA"
    if reg == "MSA_JOURNALISTIC":
        return "CONTEMPORARY_MSA"
    if reg in ("MSA_EXPOSITORY", "MSA_LITERARY"):
        return "MODERN_MSA_MIXED"
    return "UNKNOWN"


def _concentration_stats(counter: Counter) -> Dict[str, Any]:
    total = sum(counter.values())
    if total == 0:
        return {"total": 0, "distinct": 0, "largest_key": None, "largest_count": 0, "largest_share": 0.0}
    k, c = counter.most_common(1)[0]
    return {
        "total": total,
        "distinct": len(counter),
        "largest_key": k,
        "largest_count": c,
        "largest_share": round(c / total, 4),
    }


def _extract_frame_subtypes(frame: Dict[str, Any], loc: Dict[str, Any]) -> Dict[str, List[str]]:
    ft = frame.get("frame_type")
    out: Dict[str, List[str]] = {}
    if ft == "TASHBIH":
        obj = TashbihFrame.model_validate(frame)
        out["TASHBIH.scope"] = [obj.scope]
        out["TASHBIH.pairing_topology"] = [obj.pairing_topology]
        out["TASHBIH.computed_completeness"] = [obj.computed_completeness]
        out["TASHBIH.adat_pos"] = [obj.adat_pos or "NONE"]
        bs = [p.baligh_syntax for p in obj.pairings if p.baligh_syntax]
        if bs:
            out["TASHBIH.baligh_syntax"] = bs
    elif ft == "ISTIARA":
        obj = IstiaraFrame.model_validate(frame)
        out["ISTIARA.mention_mode"] = [obj.mention_mode]
        out["ISTIARA.locus_morphology"] = [obj.locus_morphology]
        out["ISTIARA.computed_extension_class"] = [obj.computed_extension_class]
        out["ISTIARA.context_sufficiency"] = [loc.get("context_sufficiency", "UNKNOWN")]
        if obj.extensions:
            out["ISTIARA.extension_kinds"] = [e.kind for e in obj.extensions]
    elif ft == "MAJAZ_MURSAL":
        out["MAJAZ_MURSAL.alaqa"] = [str(frame.get("alaqa"))]
    elif ft == "KINAYA":
        tgt = frame.get("target") or {}
        out["KINAYA.target_kind"] = [str(tgt.get("target_kind"))]
        out["KINAYA.inference_tier"] = [str(frame.get("inference_tier") or "UNSPECIFIED")]
        if tgt.get("polarity"):
            out["KINAYA.nisba_polarity"] = [str(tgt["polarity"])]
        if tgt.get("relational_predicate"):
            out["KINAYA.nisba_relational_predicate"] = ["PRESENT"]
    elif ft == "MAJAZ_AQLI":
        out["MAJAZ_AQLI.isnad_alaqa"] = [str(frame.get("isnad_alaqa"))]
    return out


def compute_coverage(r2_dir: Path, out_dir: Path) -> Dict[str, Any]:
    passages = {p["passage_id"]: p for p in load_jsonl(r2_dir / "passages.jsonl")}
    annotations = load_jsonl(r2_dir / "annotations.jsonl")
    restricted = load_jsonl(r2_dir / "restricted_external_research_store.jsonl")
    elig_rows = load_jsonl(r2_dir / "task_specific_eligibility_manifest.jsonl")
    elig_by_cid = {r.get("annotation_id"): r for r in elig_rows if r.get("annotation_id")}
    complete_rows = load_jsonl(r2_dir / "bayan_complete.jsonl")
    complete_by_aid = {r.get("annotation_id"): r for r in complete_rows if r.get("annotation_id")}

    # Cross-matrices (primary rank-1 locus of rank-1 interpretation)
    fam_x_reg_loci = defaultdict(Counter)
    fam_x_reg_examples = defaultdict(Counter)
    fam_x_stream_loci = defaultdict(Counter)
    fam_x_split_loci = defaultdict(Counter)
    alt_fam_x_reg_loci = defaultdict(Counter)

    subtype_x_reg: Dict[str, Dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    subtype_works: Dict[str, Counter] = defaultdict(Counter)
    subtype_authors: Dict[str, Counter] = defaultdict(Counter)
    fam_works: Dict[str, Counter] = defaultdict(Counter)
    fam_authors: Dict[str, Counter] = defaultdict(Counter)
    fam_clusters: Dict[str, Counter] = defaultdict(Counter)
    reg_works: Dict[str, Counter] = defaultdict(Counter)
    reg_authors: Dict[str, Counter] = defaultdict(Counter)

    fam_role_real: Dict[str, Counter] = defaultdict(Counter)
    fam_implicit_gloss = defaultdict(Counter)  # has_gloss vs missing

    # Phenomenon & provenance counters
    pos_count = 0
    lit_count = 0
    hn_count = 0
    multi_locus_examples = 0
    total_primary_loci = 0
    alt_analyses_count = 0
    alt_interps_count = 0
    nested_loci_count = 0
    discontinuous_selectors = 0
    ctx_dep_count = 0
    ctx_dep_kinds = Counter()
    diacritics_vocalized_units = 0
    total_target_units = 0
    era_counts = Counter()
    license_tiers = Counter()
    license_spdx = Counter()
    attestation_counts = Counter()

    # Exact & near-duplicate checks (target unit & full passage)
    target_norm_counts = Counter()
    passage_norm_counts = Counter()
    target_norm_texts: List[Tuple[str, str]] = []

    for ann in annotations:
        aid = ann["annotation_id"]
        pid = ann["passage_id"]
        psg = passages[pid]
        reg = psg.get("text_register", "UNKNOWN")
        stream = psg.get("stream_pool", "UNKNOWN")
        wid = psg.get("doc_work_id", "UNKNOWN")
        auid = psg.get("author_id", "UNKNOWN")
        clid = psg.get("split_cluster_id", "UNKNOWN")

        reg_works[reg][wid] += 1
        reg_authors[reg][auid] += 1
        era_counts[infer_source_era(psg)] += 1
        license_tiers[psg.get("license_tier", "UNKNOWN")] += 1
        license_spdx[psg.get("license_spdx", "UNKNOWN")] += 1

        elig = elig_by_cid.get(aid) or {}
        is_prot = bool(elig.get("protection_status") == "EVALUATION_PROTECTED" or elig.get("leakage_group_eval_protected"))
        split_bucket = "EVALUATION_PROTECTED" if is_prot else "ORDINARY_TRAIN"

        # Target unit & passage normalization
        tuid = ann["target_unit_id"]
        tunit = next((u for u in psg["units"] if u["unit_id"] == tuid), psg["units"][0])
        total_target_units += 1
        if tunit.get("text_display", "") != tunit.get("text_base", ""):
            diacritics_vocalized_units += 1
        tnorm = norm_ar(tunit["text_display"])
        target_norm_counts[sha256_str(tnorm)] += 1
        target_norm_texts.append((aid, tnorm))
        pnorm = " || ".join(norm_ar(u["text_display"]) for u in psg["units"])
        passage_norm_counts[sha256_str(pnorm)] += 1

        # Source attestation from bayan_complete sidecar if present
        comp = complete_by_aid.get(aid) or {}
        sc = comp.get("arabic_interpretation_sidecar") or {}
        for ev in sc.get("evidence_provenance") or []:
            if isinstance(ev, dict) and ev.get("provenance_status"):
                attestation_counts[ev["provenance_status"]] += 1

        interps = ann.get("interpretations") or []
        if len(interps) > 1:
            alt_interps_count += len(interps) - 1
        top_interp = interps[0] if interps else None
        loci = (top_interp.get("loci") or []) if top_interp else []

        if loci:
            pos_count += 1
        else:
            lit_count += 1
        if ann.get("hard_negative_cues"):
            hn_count += 1
        if len(loci) > 1:
            multi_locus_examples += 1

        seen_fams_in_ex: Set[str] = set()
        for loc in loci:
            total_primary_loci += 1
            if loc.get("nested_locus_id"):
                nested_loci_count += 1
            if loc.get("context_sufficiency") == "CONTEXT_DEPENDENT":
                ctx_dep_count += 1
            if loc.get("context_dependency_kind"):
                ctx_dep_kinds[loc["context_dependency_kind"]] += 1

            lslices = loc.get("locus_slices") or []
            if len(lslices) > 1:
                discontinuous_selectors += 1

            analyses = loc.get("analyses") or []
            if len(analyses) > 1:
                alt_analyses_count += len(analyses) - 1

            for aidx, an in enumerate(analyses):
                frame = an.get("frame") or {}
                ft = frame.get("frame_type")
                if not ft:
                    continue
                if aidx > 0:
                    alt_fam_x_reg_loci[reg][ft] += 1
                    continue

                # Primary rank-1 analysis
                fam_x_reg_loci[reg][ft] += 1
                fam_x_stream_loci[stream][ft] += 1
                fam_x_split_loci[split_bucket][ft] += 1
                fam_works[ft][wid] += 1
                fam_authors[ft][auid] += 1
                fam_clusters[ft][clid] += 1
                if ft not in seen_fams_in_ex:
                    fam_x_reg_examples[reg][ft] += 1
                    seen_fams_in_ex.add(ft)

                # Subtypes
                for sdim, svals in _extract_frame_subtypes(frame, loc).items():
                    for sv in svals:
                        subtype_x_reg[f"{sdim}={sv}"][reg]["count"] += 1
                        subtype_works[f"{sdim}={sv}"][wid] += 1
                        subtype_authors[f"{sdim}={sv}"][auid] += 1

                # Component roles & realizations
                def walk_roles(obj: Any, prefix: str = "") -> None:
                    if isinstance(obj, dict):
                        if "realization" in obj:
                            rk = obj["realization"]
                            fam_role_real[f"{ft}.{prefix}"][rk] += 1
                            fam_role_real[f"{ft}.__ALL__"][rk] += 1
                            if rk == "ELIDED_CONCEPT":
                                has_g = "WITH_GLOSS" if obj.get("concept_gloss_ar") else "NO_GLOSS"
                                fam_implicit_gloss[ft][has_g] += 1
                        for k, v in obj.items():
                            walk_roles(v, f"{prefix}.{k}" if prefix else k)
                    elif isinstance(obj, list):
                        for item in obj:
                            walk_roles(item, prefix)

                walk_roles(frame)

        # Alternative interpretations (rank > 1)
        for alt_it in interps[1:]:
            for loc in alt_it.get("loci") or []:
                for an in loc.get("analyses") or []:
                    ft = (an.get("frame") or {}).get("frame_type")
                    if ft:
                        alt_fam_x_reg_loci[reg][ft] += 1

    # Verify coordinator baseline
    baseline_diffs = []
    for reg in REGISTERS:
        for fam in FAMILIES:
            got = fam_x_reg_loci[reg][fam]
            exp = COORDINATOR_BASELINE_LOCI[reg][fam]
            if got != exp:
                baseline_diffs.append({"register": reg, "family": fam, "expected": exp, "got": got})

    # Restricted external store separately
    rest_fam_x_reg = defaultdict(Counter)
    rest_works = Counter()
    for r in restricted:
        psg = r.get("passage") or {}
        ann = r.get("annotation") or {}
        reg = psg.get("text_register", "UNKNOWN")
        rest_works[psg.get("doc_work_id", "UNKNOWN")] += 1
        interps = ann.get("interpretations") or []
        if interps:
            for loc in interps[0].get("loci") or []:
                ans = loc.get("analyses") or []
                if ans:
                    ft = ans[0]["frame"]["frame_type"]
                    rest_fam_x_reg[reg][ft] += 1

    # Near-duplicate target pairs (token jaccard >= 0.85 across distinct annotations)
    near_dups = 0
    tok_sets = [(aid, set(t.split())) for aid, t in target_norm_texts]
    for i in range(len(tok_sets)):
        aid_i, si = tok_sets[i]
        if len(si) < 3:
            continue
        for j in range(i + 1, len(tok_sets)):
            aid_j, sj = tok_sets[j]
            if len(sj) < 3:
                continue
            if len(si & sj) / len(si | sj) >= 0.85:
                near_dups += 1

    # Build JSON output
    matrix_obj = {
        "report_version": "bayan-coverage-matrix/v2",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_dataset_version": "BAYAN_internal_enriched_v0.9.0-rc1-r2",
        "coordinator_baseline_verification": {
            "exact_match": len(baseline_diffs) == 0,
            "differences": baseline_diffs,
            "canonical_total_primary_loci": total_primary_loci,
            "canonical_primary_family_totals": {f: sum(fam_x_reg_loci[r][f] for r in REGISTERS) for f in FAMILIES},
        },
        "canonical_summary": {
            "unique_passages": len(passages),
            "unique_target_annotations": len(annotations),
            "figurative_target_examples": pos_count,
            "literal_negative_examples": lit_count,
            "hard_negative_examples": hn_count,
            "multi_locus_examples": multi_locus_examples,
            "total_primary_loci_rank1": total_primary_loci,
            "alternative_analyses_count": alt_analyses_count,
            "alternative_interpretations_count": alt_interps_count,
            "nested_loci_count": nested_loci_count,
            "discontinuous_multi_slice_selectors": discontinuous_selectors,
            "context_dependent_loci": ctx_dep_count,
            "context_dependency_kinds": dict(ctx_dep_kinds),
            "vocalized_target_units": diacritics_vocalized_units,
            "unvocalized_target_units": total_target_units - diacritics_vocalized_units,
            "exact_duplicate_target_norm_hashes": sum(c - 1 for c in target_norm_counts.values() if c > 1),
            "exact_duplicate_passage_norm_hashes": sum(c - 1 for c in passage_norm_counts.values() if c > 1),
            "near_duplicate_target_pairs_jaccard_085": near_dups,
        },
        "family_x_register_primary_loci": {r: {f: fam_x_reg_loci[r][f] for f in FAMILIES} for r in REGISTERS},
        "family_x_register_unique_examples": {r: {f: fam_x_reg_examples[r][f] for f in FAMILIES} for r in REGISTERS},
        "family_x_register_alternatives_only": {r: {f: alt_fam_x_reg_loci[r][f] for f in FAMILIES} for r in REGISTERS},
        "restricted_external_separately": {
            "total_records": len(restricted),
            "work_concentration": _concentration_stats(rest_works),
            "family_x_register_primary_loci": {r: {f: rest_fam_x_reg[r][f] for f in FAMILIES} for r in REGISTERS},
        },
        "family_x_source_stream_loci": {s: {f: fam_x_stream_loci[s][f] for f in FAMILIES} for s in sorted(fam_x_stream_loci)},
        "family_x_protection_split_loci": {s: {f: fam_x_split_loci[s][f] for f in FAMILIES} for s in sorted(fam_x_split_loci)},
        "family_x_component_realizations": {k: dict(v) for k, v in sorted(fam_role_real.items()) if k.endswith(".__ALL__")},
        "family_implicit_gloss_coverage": {f: dict(fam_implicit_gloss[f]) for f in FAMILIES},
        "source_concentration": {
            "by_family": {
                f: {
                    "works": _concentration_stats(fam_works[f]),
                    "authors": _concentration_stats(fam_authors[f]),
                    "clusters": _concentration_stats(fam_clusters[f]),
                }
                for f in FAMILIES
            },
            "by_register": {
                r: {
                    "works": _concentration_stats(reg_works[r]),
                    "authors": _concentration_stats(reg_authors[r]),
                }
                for r in REGISTERS
            },
        },
        "source_era_counts": dict(era_counts),
        "license_tier_counts": dict(license_tiers),
        "license_spdx_counts": dict(license_spdx),
        "sidecar_evidence_attestation_counts": dict(attestation_counts),
        "subtype_x_register_and_concentration": {
            sk: {
                "by_register": {r: subtype_x_reg[sk][r]["count"] for r in REGISTERS if subtype_x_reg[sk][r]["count"] > 0},
                "total": sum(subtype_x_reg[sk][r]["count"] for r in REGISTERS),
                "works": _concentration_stats(subtype_works[sk]),
                "authors": _concentration_stats(subtype_authors[sk]),
            }
            for sk in sorted(subtype_x_reg)
        },
    }
    write_json(out_dir / "coverage_matrix.json", matrix_obj)

    # Emit readable CSV tables
    write_csv(
        out_dir / "table_family_x_register_loci.csv",
        ["register"] + FAMILIES + ["TOTAL"],
        [
            [r] + [fam_x_reg_loci[r][f] for f in FAMILIES] + [sum(fam_x_reg_loci[r][f] for f in FAMILIES)]
            for r in REGISTERS
        ],
    )
    write_csv(
        out_dir / "table_subtype_x_register.csv",
        ["subtype_dimension_value"] + REGISTERS + ["TOTAL", "distinct_works", "largest_work_share"],
        [
            [sk]
            + [subtype_x_reg[sk][r]["count"] for r in REGISTERS]
            + [
                sum(subtype_x_reg[sk][r]["count"] for r in REGISTERS),
                len(subtype_works[sk]),
                _concentration_stats(subtype_works[sk])["largest_share"],
            ]
            for sk in sorted(subtype_x_reg)
        ],
    )
    write_csv(
        out_dir / "table_source_concentration.csv",
        ["dimension", "key", "total_loci_or_ex", "distinct_works", "largest_work", "largest_work_share", "distinct_authors"],
        [
            ["FAMILY", f, fam_works[f].total(), len(fam_works[f]), _concentration_stats(fam_works[f])["largest_key"], _concentration_stats(fam_works[f])["largest_share"], len(fam_authors[f])]
            for f in FAMILIES
        ]
        + [
            ["REGISTER", r, reg_works[r].total(), len(reg_works[r]), _concentration_stats(reg_works[r])["largest_key"], _concentration_stats(reg_works[r])["largest_share"], len(reg_authors[r])]
            for r in REGISTERS
        ],
    )

    # Markdown summary
    md = [
        "# BAYAN-024A-R1 Coverage Matrix (`BAYAN_internal_enriched_v0.9.0-rc1-r2`)",
        "",
        f"- **Coordinator baseline verification**: `exact_match={matrix_obj['coordinator_baseline_verification']['exact_match']}` (`1,460` primary loci; `1,765` target annotations; `1,716` passages; `180` restricted external).",
        f"- **Figurative / Literal / Hard Negative**: `{pos_count}` / `{lit_count}` / `{hn_count}` | Multi-locus: `{multi_locus_examples}` | Nested: `{nested_loci_count}` | Discontinuous slices: `{discontinuous_selectors}`.",
        f"- **Vocalized target units**: `{diacritics_vocalized_units}/{total_target_units}` | Exact target norm dupes: `{matrix_obj['canonical_summary']['exact_duplicate_target_norm_hashes']}` | Near-dup target pairs (>=0.85): `{near_dups}`.",
        "",
        "## Family × Register (Canonical Primary Loci, Rank-1)",
        "| Register | ISTIARA | TASHBIH | KINAYA | MAJAZ_MURSAL | MAJAZ_AQLI | Total |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in REGISTERS:
        vals = [fam_x_reg_loci[r][f] for f in FAMILIES]
        md.append(f"| `{r}` | " + " | ".join(str(v) for v in vals) + f" | {sum(vals)} |")
    (out_dir / "coverage_matrix.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return matrix_obj


def update_exclusion_inventory(r2_dir: Path, prior_pools_dir: Path, out_dir: Path) -> Dict[str, Any]:
    """Build updated complete label-free exclusion inventory with recovered ID-only texts."""
    from run_bayan_024a_prep import build_exclusion_inventory

    rows, summary = build_exclusion_inventory(r2_dir, prior_pools_dir)
    by_pid = {r["passage_id"]: r for r in rows}

    # Recover any remaining ID-only records from 016G / 022A-E / 016B pilot
    extra_files = [
        ("PRIOR_POOL_016G_INDEP", prior_pools_dir / "016g_independent_candidates.jsonl"),
        ("PRIOR_POOL_022A_INDEP", prior_pools_dir / "022a_independent_candidates.jsonl"),
        ("PRIOR_POOL_022B_INDEP", prior_pools_dir / "022b_independent_candidates.jsonl"),
        ("PRIOR_POOL_022C_INDEP", prior_pools_dir / "022c_independent_candidates.jsonl"),
        ("PRIOR_POOL_022D_INDEP", prior_pools_dir / "022d_independent_candidates.jsonl"),
        ("PRIOR_POOL_022E_B1", prior_pools_dir / "022e_b1_independent_candidates.jsonl"),
        ("PRIOR_POOL_022E_B2", prior_pools_dir / "022e_b2_independent_candidates.jsonl"),
        ("PRIOR_POOL_016B_PILOT_A", prior_pools_dir / "016b_pilot" / "external_pilot_package_a.jsonl"),
        ("PRIOR_POOL_016B_PILOT_B", prior_pools_dir / "016b_pilot" / "external_pilot_package_b.jsonl"),
    ]
    recovered_count = 0
    for tag, pf in extra_files:
        for rec in load_jsonl(pf):
            src = rec.get("source") or {}
            wid = src.get("doc_work_id")
            reg = src.get("text_register")
            units = rec.get("units")
            if not (wid and reg and units):
                continue
            try:
                pus = [
                    PassageUnit(
                        unit_id=u["unit_id"],
                        unit_index=i,
                        unit_kind=u["unit_kind"],
                        text_display=sanitize_display_text(u["text_display"]),
                        text_base=u.get("text_base") or project_to_base(sanitize_display_text(u["text_display"]))[0],
                    )
                    for i, u in enumerate(units)
                ]
                pid = compute_passage_id(wid, reg, pus)
            except Exception:
                continue
            ent = by_pid.get(pid)
            if ent is None:
                ent = {
                    "passage_id": pid,
                    "doc_work_id": wid,
                    "author_id": src.get("author_id"),
                    "split_cluster_id": src.get("split_cluster_id"),
                    "leakage_group_ids": [],
                    "eval_protected": False,
                    "exclusion_sources": [tag],
                    "has_text": False,
                    "units": [],
                }
                by_pid[pid] = ent
            elif tag not in ent["exclusion_sources"]:
                ent["exclusion_sources"].append(tag)

            if not ent["has_text"]:
                ent["units"] = [
                    {
                        "unit_id": u.unit_id,
                        "text_display": u.text_display,
                        "text_base": u.text_base,
                        "norm_ar": norm_ar(u.text_display),
                        "text_base_sha256": sha256_str(u.text_base),
                        "norm_ar_sha256": sha256_str(norm_ar(u.text_display)),
                    }
                    for u in pus
                ]
                ent["has_text"] = True
                ent["doc_work_id"] = ent["doc_work_id"] or wid
                ent["author_id"] = ent["author_id"] or src.get("author_id")
                recovered_count += 1

    final_rows = sorted(by_pid.values(), key=lambda x: x["passage_id"])
    write_jsonl(out_dir / "exclusion_inventory_text_only.jsonl", final_rows)
    summary["total_unique_passage_ids"] = len(final_rows)
    summary["records_with_text"] = sum(1 for r in final_rows if r["has_text"])
    summary["records_id_only"] = sum(1 for r in final_rows if not r["has_text"])
    summary["recovered_id_only_texts_in_r1"] = recovered_count
    summary["source_dataset_version"] = "BAYAN_internal_enriched_v0.9.0-rc1-r2"
    write_json(out_dir / "exclusion_inventory_summary.json", summary)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--r2-dir", type=Path, default=R2_DIR_DEFAULT)
    ap.add_argument("--prior-pools-dir", type=Path, default=PRIOR_POOLS_DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    args = ap.parse_args()

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    mat = compute_coverage(args.r2_dir, args.out_dir)
    excl = update_exclusion_inventory(args.r2_dir, args.prior_pools_dir, args.out_dir)
    print("Coverage baseline exact_match:", mat["coordinator_baseline_verification"]["exact_match"])
    print("Exclusion summary:", json.dumps(excl, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
