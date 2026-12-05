#!/usr/bin/env python3
"""BAYAN-024A: Targeted Dataset Growth and Integrated Production Staging.

Generates:
1. Updated coverage-gap report (JSON + Markdown) directly from BAYAN_internal_enriched_v0.9.0-rc1-r1.
2. Complete text-only exclusion inventory (JSONL + summary JSON) across canonical,
   restricted external, held, quarantined, protected eval + leakage groups,
   previously acquired/unadmitted pools, and repo data.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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

from bayan_dataset.bayan_014l_utils import norm_ar  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402
from bayan_dataset.schema import IstiaraFrame, TashbihFrame  # noqa: E402

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
DATASET_DIR_DEFAULT = (
    SCRATCH_DEFAULT / "current_dataset" / "BAYAN_internal_enriched_v0.9.0-rc1-r1"
)
PRIOR_POOLS_DEFAULT = SCRATCH_DEFAULT / "prior_pools"
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A"

EXPECTED_SUBTYPES = {
    "TASHBIH": {
        "scope": ["MUFRAD", "TAMTHILI", "DIMNI", "MAQLUB"],
        "pairing_topology": ["SINGLE", "MALFUF", "MAFRUQ", "TASWIYA", "JAM"],
        "computed_completeness": [
            "MURSAL_MUFASSAL",
            "MURSAL_MUJMAL",
            "MUAKKAD_MUFASSAL",
            "BALIGH",
            "TAMTHILI",
            "DIMNI",
        ],
        "baligh_syntax": [
            "MUBTADA_KHABAR",
            "IDAFAT_MUSHABBAH_BIHI_ILA_MUSHABBAH",
            "HAL_WA_SAHIBUHA",
            "MAFUL_MUTLAQ",
        ],
        "adat_pos": ["HARF", "ISM", "FIL", "NONE"],
    },
    "ISTIARA": {
        "mention_mode": ["TASRIHIYYA", "MAKNIYYA", "TAMTHILIYYA"],
        "locus_morphology": [
            "ISM_JAMID_ASLIYYA",
            "FIL_TABAIYYA",
            "MUSHTAQ_TABAIYYA",
            "HARF_TABAIYYA",
            "TARKIB_TAMTHILIYYA",
        ],
        "computed_extension_class": [
            "MUTLAQA",
            "MURASHSHAHA",
            "MUJARRADA",
            "MUTLAQA_BI_TARSHIH_WA_TAJRID",
        ],
        "extension_kinds": ["TARSHIH", "TAJRID"],
        "context_sufficiency": ["SELF_CONTAINED", "CONTEXT_DEPENDENT"],
    },
    "MAJAZ_MURSAL": {
        "alaqa": [
            "SABABIYYA",
            "MUSABBABIYYA",
            "JUZIYYA",
            "KULLIYYA",
            "MAHALLIYYA",
            "HALLIYYA",
            "ITIBAR_MA_KANA",
            "ITIBAR_MA_YAKUNU",
            "ALIYYA",
            "MUJAWARA",
        ]
    },
    "KINAYA": {
        "target_kind": ["SIFA", "MAWSUF", "NISBA"],
        "inference_tier": ["QARIBA", "BAIDA_TALWIH", "UNSPECIFIED"],
        "nisba_polarity": ["AFFIRM_ATTRIBUTION", "NEGATE_ATTRIBUTION"],
    },
    "MAJAZ_AQLI": {
        "isnad_alaqa": [
            "SABABIYYA",
            "ZAMANIYYA",
            "MAKANIYYA",
            "MASDARIYYA",
            "FAILIYYA",
            "MAFULIYYA",
        ]
    },
}

ALL_REGISTERS = [
    "CLASSICAL_POETRY",
    "CLASSICAL_PROSE",
    "MSA_LITERARY",
    "MSA_JOURNALISTIC",
    "MSA_EXPOSITORY",
    "QURAN_IMLAI_STANDARD",
    "HADITH",
]

ALL_REALIZATIONS = ["SURFACE", "COVERT_PRONOUN", "ELIDED_CONCEPT", "NOT_APPLICABLE"]


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(ln) for ln in path.read_text("utf-8").splitlines() if ln.strip()]


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def sha256_str(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _fill_expected(counts: Dict[str, int], expected: List[str]) -> Dict[str, int]:
    out = {k: counts.get(k, 0) for k in expected}
    for k, v in counts.items():
        if k not in out:
            out[k] = v
    return out


def compute_coverage_gap_report(dataset_dir: Path) -> Tuple[Dict[str, Any], str]:
    passages_list = load_jsonl(dataset_dir / "passages.jsonl")
    passages = {p["passage_id"]: p for p in passages_list}
    annotations = load_jsonl(dataset_dir / "annotations.jsonl")
    restricted = load_jsonl(dataset_dir / "restricted_external_research_store.jsonl")
    elig_rows = load_jsonl(dataset_dir / "task_specific_eligibility_manifest.jsonl")

    figurative_count = 0
    literal_count = 0
    hard_negative_count = 0
    hard_negative_cues = Counter()
    multi_locus_count = 0
    total_loci = 0
    nested_loci = 0
    inter_locus_relations = Counter()
    context_dep_kinds = Counter()
    qarina_natures = Counter()

    register_counts = Counter()
    stream_pool_counts = Counter()
    license_tier_counts = Counter()
    schema_version_counts = Counter()

    primary_families = Counter()
    all_families = Counter()
    realization_counts = Counter()
    role_realization_counts: Dict[str, Counter] = defaultdict(Counter)
    ontological_categories = Counter()

    tashbih_scope = Counter()
    tashbih_pairing = Counter()
    tashbih_comp = Counter()
    tashbih_baligh = Counter()
    tashbih_adat = Counter()

    istiara_mention = Counter()
    istiara_morph = Counter()
    istiara_ext = Counter()
    istiara_ext_kinds = Counter()
    istiara_ctx = Counter()

    mursal_alaqa = Counter()
    kinaya_kind = Counter()
    kinaya_tier = Counter()
    kinaya_pol = Counter()
    kinaya_rel_pred = 0
    aqli_alaqa = Counter()

    for ann in annotations:
        psg = passages[ann["passage_id"]]
        register_counts[psg.get("text_register", "UNKNOWN")] += 1
        stream_pool_counts[psg.get("stream_pool", "UNKNOWN")] += 1
        license_tier_counts[psg.get("license_tier", "UNKNOWN")] += 1
        schema_version_counts[ann.get("schema_version", "UNKNOWN")] += 1

        interps = ann.get("interpretations") or []
        top_interp = interps[0] if interps else None
        loci = (top_interp.get("loci") or []) if top_interp else []

        if loci:
            figurative_count += 1
        else:
            literal_count += 1

        hnc = ann.get("hard_negative_cues") or []
        if hnc:
            hard_negative_count += 1
            for c in hnc:
                if isinstance(c, dict) and c.get("trap_type"):
                    hard_negative_cues[c["trap_type"]] += 1

        if len(loci) > 1:
            multi_locus_count += 1
        for rel in (top_interp.get("inter_locus_relations") or []) if top_interp else []:
            if isinstance(rel, dict) and rel.get("relation"):
                inter_locus_relations[rel["relation"]] += 1

        for loc in loci:
            total_loci += 1
            if loc.get("nested_locus_id"):
                nested_loci += 1
            if loc.get("context_dependency_kind"):
                context_dep_kinds[loc["context_dependency_kind"]] += 1

            analyses = loc.get("analyses") or []
            for idx, an in enumerate(analyses):
                frame = an.get("frame") or {}
                ft = frame.get("frame_type")
                if not ft:
                    continue
                all_families[ft] += 1
                if idx == 0:
                    primary_families[ft] += 1

                def walk_frame(obj: Any, prefix: str = "") -> None:
                    if isinstance(obj, dict):
                        if "realization" in obj:
                            rk = obj["realization"]
                            realization_counts[rk] += 1
                            role_realization_counts[f"{ft}.{prefix}"][rk] += 1
                        if "category" in obj and obj["category"]:
                            ontological_categories[obj["category"]] += 1
                        for k, v in obj.items():
                            walk_frame(v, f"{prefix}.{k}" if prefix else k)
                    elif isinstance(obj, list):
                        for item in obj:
                            walk_frame(item, prefix)

                walk_frame(frame)

                q = frame.get("qarina")
                if isinstance(q, dict) and q.get("clue_nature"):
                    qarina_natures[q["clue_nature"]] += 1

                if ft == "TASHBIH":
                    obj = TashbihFrame.model_validate(frame)
                    tashbih_scope[obj.scope] += 1
                    tashbih_pairing[obj.pairing_topology] += 1
                    tashbih_comp[obj.computed_completeness] += 1
                    tashbih_adat[obj.adat_pos or "NONE"] += 1
                    for p in obj.pairings:
                        if p.baligh_syntax:
                            tashbih_baligh[p.baligh_syntax] += 1
                elif ft == "ISTIARA":
                    obj = IstiaraFrame.model_validate(frame)
                    istiara_mention[obj.mention_mode] += 1
                    istiara_morph[obj.locus_morphology] += 1
                    istiara_ext[obj.computed_extension_class] += 1
                    istiara_ctx[loc.get("context_sufficiency", "UNKNOWN")] += 1
                    for ext in obj.extensions:
                        istiara_ext_kinds[ext.kind] += 1
                elif ft == "MAJAZ_MURSAL":
                    mursal_alaqa[frame.get("alaqa")] += 1
                elif ft == "KINAYA":
                    tgt = frame.get("target") or {}
                    kinaya_kind[tgt.get("target_kind")] += 1
                    kinaya_tier[frame.get("inference_tier") or "UNSPECIFIED"] += 1
                    if tgt.get("polarity"):
                        kinaya_pol[tgt["polarity"]] += 1
                    if tgt.get("relational_predicate"):
                        kinaya_rel_pred += 1
                elif ft == "MAJAZ_AQLI":
                    aqli_alaqa[frame.get("isnad_alaqa")] += 1

    # Eligibility summary
    elig_disp = Counter(r.get("eligibility_disposition") for r in elig_rows)
    task_f_elig = sum(1 for r in elig_rows if r.get("task_f_training_eligible"))
    t15_train = sum(1 for r in elig_rows if r.get("tasks_1_to_5_training_eligible"))
    t15_eval = sum(1 for r in elig_rows if r.get("tasks_1_to_5_eval_eligible"))

    report = {
        "report_version": "bayan-coverage-gap/v2",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_dataset_version": "BAYAN_internal_enriched_v0.9.0-rc1-r1",
        "summary_counts": {
            "canonical_passages": len(passages),
            "canonical_annotations": len(annotations),
            "figurative_annotations": figurative_count,
            "literal_negative_annotations": literal_count,
            "hard_negative_annotations": hard_negative_count,
            "total_loci_top_interp": total_loci,
            "multi_locus_annotations": multi_locus_count,
            "nested_loci": nested_loci,
            "restricted_external_noncanonical": len(restricted),
            "tasks_1_to_5_training_eligible": t15_train,
            "tasks_1_to_5_eval_eligible": t15_eval,
            "task_f_training_eligible": task_f_elig,
            "eligibility_dispositions": dict(elig_disp),
        },
        "registers": _fill_expected(dict(register_counts), ALL_REGISTERS),
        "stream_pools": dict(stream_pool_counts),
        "license_tiers": dict(license_tier_counts),
        "schema_versions": dict(schema_version_counts),
        "families": {
            "primary_rank1": dict(primary_families),
            "all_analyses": dict(all_families),
        },
        "subtypes": {
            "TASHBIH": {
                "scope": _fill_expected(dict(tashbih_scope), EXPECTED_SUBTYPES["TASHBIH"]["scope"]),
                "pairing_topology": _fill_expected(dict(tashbih_pairing), EXPECTED_SUBTYPES["TASHBIH"]["pairing_topology"]),
                "computed_completeness": _fill_expected(dict(tashbih_comp), EXPECTED_SUBTYPES["TASHBIH"]["computed_completeness"]),
                "baligh_syntax": _fill_expected(dict(tashbih_baligh), EXPECTED_SUBTYPES["TASHBIH"]["baligh_syntax"]),
                "adat_pos": _fill_expected(dict(tashbih_adat), EXPECTED_SUBTYPES["TASHBIH"]["adat_pos"]),
            },
            "ISTIARA": {
                "mention_mode": _fill_expected(dict(istiara_mention), EXPECTED_SUBTYPES["ISTIARA"]["mention_mode"]),
                "locus_morphology": _fill_expected(dict(istiara_morph), EXPECTED_SUBTYPES["ISTIARA"]["locus_morphology"]),
                "computed_extension_class": _fill_expected(dict(istiara_ext), EXPECTED_SUBTYPES["ISTIARA"]["computed_extension_class"]),
                "extension_kinds": _fill_expected(dict(istiara_ext_kinds), EXPECTED_SUBTYPES["ISTIARA"]["extension_kinds"]),
                "context_sufficiency": _fill_expected(dict(istiara_ctx), EXPECTED_SUBTYPES["ISTIARA"]["context_sufficiency"]),
            },
            "MAJAZ_MURSAL": {
                "alaqa": _fill_expected(dict(mursal_alaqa), EXPECTED_SUBTYPES["MAJAZ_MURSAL"]["alaqa"]),
            },
            "KINAYA": {
                "target_kind": _fill_expected(dict(kinaya_kind), EXPECTED_SUBTYPES["KINAYA"]["target_kind"]),
                "inference_tier": _fill_expected(dict(kinaya_tier), EXPECTED_SUBTYPES["KINAYA"]["inference_tier"]),
                "nisba_polarity": _fill_expected(dict(kinaya_pol), EXPECTED_SUBTYPES["KINAYA"]["nisba_polarity"]),
                "nisba_relational_predicate_present": kinaya_rel_pred,
            },
            "MAJAZ_AQLI": {
                "isnad_alaqa": _fill_expected(dict(aqli_alaqa), EXPECTED_SUBTYPES["MAJAZ_AQLI"]["isnad_alaqa"]),
            },
        },
        "components_and_relations": {
            "realization_kinds": _fill_expected(dict(realization_counts), ALL_REALIZATIONS),
            "context_dependency_kinds": dict(context_dep_kinds),
            "qarina_clue_natures": dict(qarina_natures),
            "inter_locus_relations": dict(inter_locus_relations),
            "hard_negative_trap_types": dict(hard_negative_cues),
            "ontological_categories": dict(ontological_categories),
        },
        "priority_gaps_identified": {
            "severe_family_gaps": ["MAJAZ_AQLI (108 primary)", "MAJAZ_MURSAL (131 primary)", "KINAYA (247 primary)"],
            "severe_register_gaps": ["HADITH (3)", "MSA_LITERARY (10)", "MSA_JOURNALISTIC (38)", "QURAN_IMLAI_STANDARD (125)"],
            "severe_subtype_gaps": [
                "MAJAZ_AQLI.FAILIYYA (3)",
                "MAJAZ_AQLI.MAFULIYYA (9)",
                "MAJAZ_AQLI.MASDARIYYA (15)",
                "MAJAZ_MURSAL.KULLIYYA (5)",
                "MAJAZ_MURSAL.ITIBAR_MA_KANA (7)",
                "MAJAZ_MURSAL.HALLIYYA (9)",
                "MAJAZ_MURSAL.ITIBAR_MA_YAKUNU (9)",
                "KINAYA.NISBA (16, esp. NEGATE_ATTRIBUTION & relational_predicate)",
                "KINAYA.BAIDA_TALWIH (61)",
                "TASHBIH.TASWIYA (3), MALFUF (5), MAQLUB (9), MAFRUQ (12), DIMNI (13), MUAKKAD_MUFASSAL (11), adat_pos=FIL (8), baligh_syntax=HAL_WA_SAHIBUHA (11)",
                "ISTIARA.MUTLAQA_BI_TARSHIH_WA_TAJRID (6), HARF_TABAIYYA (8), MUJARRADA (10), TARKIB_TAMTHILIYYA (43), CONTEXT_DEPENDENT (50)",
            ],
            "structural_and_v22_gaps": [
                "nested_loci (0)",
                "COVERT_PRONOUN realizations (88)",
                "HALIYYA_MAQAMIYYA (3) / URFIYYA_SHARIYYA (1) / CROSS_UNIT_COTEXT (2)",
                "Meaningful hard-negative / literal stream across underrepresented registers (MSA_LITERARY, MSA_JOURNALISTIC, HADITH)",
            ],
        },
    }

    # Build concise Markdown summary
    md_lines = [
        "# BAYAN-024A Coverage-Gap Report",
        "",
        f"**Baseline Dataset:** `BAYAN_internal_enriched_v0.9.0-rc1-r1`  ",
        f"**Generated UTC:** `{report['generated_utc']}`",
        "",
        "## 1. Corpus Totals & Eligibility",
        f"- Canonical passages: **{len(passages)}** | Canonical annotations: **{len(annotations)}**",
        f"- Figurative: **{figurative_count}** | Literal negatives: **{literal_count}** (Hard negatives: **{hard_negative_count}**)",
        f"- Total loci (top interp): **{total_loci}** | Multi-locus annotations: **{multi_locus_count}** | Nested loci: **{nested_loci}**",
        f"- Tasks 1–5 eligible: train **{t15_train}**, eval **{t15_eval}** | Task F training eligible: **{task_f_elig}**",
        f"- Restricted external research store (non-canonical): **{len(restricted)}**",
        "",
        "## 2. Family Coverage (Primary Rank-1 / All Analyses)",
        "| Family | Primary | All Analyses | Priority |",
        "|---|---:|---:|---|",
        f"| `ISTIARA` | {primary_families['ISTIARA']} | {all_families['ISTIARA']} | Targeted rare subtypes only |",
        f"| `TASHBIH` | {primary_families['TASHBIH']} | {all_families['TASHBIH']} | Targeted rare subtypes only |",
        f"| `KINAYA` | {primary_families['KINAYA']} | {all_families['KINAYA']} | High priority (`NISBA`, `MAWSUF`, `BAIDA_TALWIH`) |",
        f"| `MAJAZ_MURSAL` | {primary_families['MAJAZ_MURSAL']} | {all_families['MAJAZ_MURSAL']} | **Critical priority** |",
        f"| `MAJAZ_AQLI` | {primary_families['MAJAZ_AQLI']} | {all_families['MAJAZ_AQLI']} | **Critical priority** |",
        "",
        "## 3. Register Coverage",
        "| Register | Annotations | Share | Priority |",
        "|---|---:|---:|---|",
    ]
    for reg in ALL_REGISTERS:
        c = register_counts.get(reg, 0)
        pct = 100.0 * c / max(1, len(annotations))
        prio = "CRITICAL GAP" if c < 50 else ("Expand" if c < 200 else "Maintain")
        md_lines.append(f"| `{reg}` | {c} | {pct:.1f}% | {prio} |")

    md_lines.extend([
        "",
        "## 4. Key Subtype & Component Gaps",
        "### `MAJAZ_MURSAL.alaqa`",
        ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["MAJAZ_MURSAL"]["alaqa"].items()),
        "",
        "### `MAJAZ_AQLI.isnad_alaqa`",
        ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["MAJAZ_AQLI"]["isnad_alaqa"].items()),
        "",
        "### `KINAYA`",
        "- `target_kind`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["KINAYA"]["target_kind"].items()),
        "- `inference_tier`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["KINAYA"]["inference_tier"].items()),
        "- `nisba_polarity`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["KINAYA"]["nisba_polarity"].items()),
        "",
        "### `TASHBIH`",
        "- `scope`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["TASHBIH"]["scope"].items()),
        "- `pairing_topology`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["TASHBIH"]["pairing_topology"].items()),
        "- `computed_completeness`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["TASHBIH"]["computed_completeness"].items()),
        "- `adat_pos`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["TASHBIH"]["adat_pos"].items()),
        "",
        "### `ISTIARA`",
        "- `mention_mode`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["ISTIARA"]["mention_mode"].items()),
        "- `locus_morphology`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["ISTIARA"]["locus_morphology"].items()),
        "- `computed_extension_class`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["ISTIARA"]["computed_extension_class"].items()),
        "- `context_sufficiency`: " + ", ".join(f"`{k}`={v}" for k, v in report["subtypes"]["ISTIARA"]["context_sufficiency"].items()),
        "",
        "### Components & v2.2 Features",
        "- `realization`: " + ", ".join(f"`{k}`={v}" for k, v in report["components_and_relations"]["realization_kinds"].items()),
        f"- `nested_loci`: {nested_loci} | `qarina_clue_natures`: {dict(qarina_natures)}",
    ])

    return report, "\n".join(md_lines) + "\n"


def build_exclusion_inventory(
    dataset_dir: Path, prior_pools_dir: Path
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Build a strictly text-only, zero-label exclusion inventory across all known pools."""
    records_by_pid: Dict[str, Dict[str, Any]] = {}

    def ensure_entry(
        pid: str,
        source_tag: str,
        *,
        units: Optional[List[Dict[str, Any]]] = None,
        doc_work_id: Optional[str] = None,
        author_id: Optional[str] = None,
        split_cluster_id: Optional[str] = None,
        leakage_group_id: Optional[str] = None,
        eval_protected: bool = False,
    ) -> None:
        if not pid:
            return
        ent = records_by_pid.get(pid)
        if ent is None:
            ent = {
                "passage_id": pid,
                "doc_work_id": doc_work_id,
                "author_id": author_id,
                "split_cluster_id": split_cluster_id,
                "leakage_group_ids": [],
                "eval_protected": eval_protected,
                "exclusion_sources": [],
                "has_text": False,
                "units": [],
            }
            records_by_pid[pid] = ent

        if source_tag not in ent["exclusion_sources"]:
            ent["exclusion_sources"].append(source_tag)
        if doc_work_id and not ent["doc_work_id"]:
            ent["doc_work_id"] = doc_work_id
        if author_id and not ent["author_id"]:
            ent["author_id"] = author_id
        if split_cluster_id and not ent["split_cluster_id"]:
            ent["split_cluster_id"] = split_cluster_id
        if leakage_group_id and leakage_group_id not in ent["leakage_group_ids"]:
            ent["leakage_group_ids"].append(leakage_group_id)
        if eval_protected:
            ent["eval_protected"] = True

        if units and not ent["has_text"]:
            clean_units = []
            for u in units:
                td = u.get("text_display") or ""
                if not td:
                    continue
                tb = u.get("text_base")
                if not tb:
                    try:
                        tb, _ = project_to_base(td)
                    except Exception:
                        tb = td
                na = norm_ar(td)
                clean_units.append({
                    "unit_id": u.get("unit_id", "u0"),
                    "text_display": td,
                    "text_base": tb,
                    "norm_ar": na,
                    "text_base_sha256": sha256_str(tb),
                    "norm_ar_sha256": sha256_str(na),
                })
            if clean_units:
                ent["units"] = clean_units
                ent["has_text"] = True

    # 1. Canonical passages
    for p in load_jsonl(dataset_dir / "passages.jsonl"):
        ensure_entry(
            p["passage_id"],
            "CANONICAL_V090_RC1_R1",
            units=p.get("units"),
            doc_work_id=p.get("doc_work_id"),
            author_id=p.get("author_id"),
            split_cluster_id=p.get("split_cluster_id"),
        )

    # 2. Restricted external research store
    for r in load_jsonl(dataset_dir / "restricted_external_research_store.jsonl"):
        p = r.get("passage") or {}
        ensure_entry(
            r.get("passage_id") or p.get("passage_id", ""),
            "RESTRICTED_EXTERNAL_STORE",
            units=p.get("units"),
            doc_work_id=p.get("doc_work_id"),
            author_id=p.get("author_id"),
            split_cluster_id=p.get("split_cluster_id"),
        )

    # 3. Quarantined
    for q in load_jsonl(dataset_dir / "quarantined.jsonl"):
        oc = q.get("original_candidate") or {}
        src = oc.get("source") or {}
        ensure_entry(
            oc.get("passage_id") or oc.get("bayan_passage_id") or "",
            "QUARANTINED",
            units=oc.get("units"),
            doc_work_id=src.get("doc_work_id"),
            author_id=src.get("author_id"),
            split_cluster_id=src.get("split_cluster_id"),
        )

    # 4. Protected eval & eligibility manifest (leakage groups)
    for r in load_jsonl(dataset_dir / "protected_eval_maintenance_revisions.jsonl"):
        ensure_entry(
            r.get("passage_id", ""),
            "PROTECTED_EVAL_MAINTENANCE",
            eval_protected=True,
        )
    for r in load_jsonl(dataset_dir / "task_specific_eligibility_manifest.jsonl"):
        is_prot = bool(
            r.get("protection_status") == "EVALUATION_PROTECTED"
            or r.get("leakage_group_eval_protected")
            or r.get("experimental_partition") in ("dev_provisional", "test_provisional", "eval")
        )
        ensure_entry(
            r.get("passage_id", ""),
            "ELIGIBILITY_MANIFEST",
            leakage_group_id=r.get("leakage_group_id"),
            eval_protected=is_prot,
        )

    # 5. Held external, blockers, pending 017V, incoming reconciliation
    for h in load_jsonl(dataset_dir / "held_external_records.jsonl"):
        ensure_entry(h.get("passage_id", ""), "HELD_EXTERNAL_RECORDS")
    for b in load_jsonl(dataset_dir / "targeted_blocker_queue.jsonl"):
        ensure_entry(b.get("passage_id", ""), "TARGETED_BLOCKER_QUEUE")
    for p in load_jsonl(dataset_dir / "pending_017v_sol_queue.jsonl"):
        sc = p.get("stage2_proposed_candidate") or {}
        ensure_entry(
            p.get("passage_id", ""),
            "PENDING_017V_SOL_QUEUE",
            units=p.get("target_units") or sc.get("units"),
        )
    for inc in load_jsonl(dataset_dir / "incoming_identity_reconciliation_ledger.jsonl"):
        ensure_entry(inc.get("passage_id", ""), "INCOMING_IDENTITY_LEDGER")

    # 6. Prior pools (014X, 016B, 016F)
    pool_files = [
        ("PRIOR_POOL_014X_ELIGIBLE", prior_pools_dir / "014x_eligible_natural_targets.jsonl"),
        ("PRIOR_POOL_014X_HELD", prior_pools_dir / "014x_rejected_or_held_candidates.jsonl"),
        ("PRIOR_POOL_016B_EXTERNAL", prior_pools_dir / "016b_adapted_external_drafts.jsonl"),
        ("PRIOR_POOL_016F_INDEP", prior_pools_dir / "016f_independent_candidates.jsonl"),
    ]
    for tag, pf in pool_files:
        for r in load_jsonl(pf):
            pid = r.get("passage_id") or r.get("bayan_passage_id") or ""
            src = r.get("source") or {}
            units = r.get("units")
            if not units and r.get("text_display"):
                units = [{"unit_id": "u0", "text_display": r["text_display"], "text_base": r.get("text_base")}]
            ensure_entry(
                pid,
                tag,
                units=units,
                doc_work_id=src.get("doc_work_id") or r.get("doc_work_id"),
                author_id=src.get("author_id") or r.get("author_id"),
                split_cluster_id=src.get("split_cluster_id") or r.get("split_cluster_id"),
            )

    # 7. Repo data/*
    for pfile in sorted((REPO_ROOT / "data").glob("*/passages*.jsonl")):
        tag = f"REPO_DATA:{pfile.parent.name}"
        for r in load_jsonl(pfile):
            ensure_entry(
                r.get("passage_id", ""),
                tag,
                units=r.get("units"),
                doc_work_id=r.get("doc_work_id"),
                author_id=r.get("author_id"),
                split_cluster_id=r.get("split_cluster_id"),
            )

    rows = sorted(records_by_pid.values(), key=lambda x: x["passage_id"])
    source_counts = Counter()
    all_norm_hashes: Set[str] = set()
    all_works: Set[str] = set()
    all_authors: Set[str] = set()
    all_lgs: Set[str] = set()
    for r in rows:
        for s in r["exclusion_sources"]:
            source_counts[s] += 1
        for u in r["units"]:
            all_norm_hashes.add(u["norm_ar_sha256"])
        if r["doc_work_id"]:
            all_works.add(r["doc_work_id"])
        if r["author_id"]:
            all_authors.add(r["author_id"])
        for lg in r["leakage_group_ids"]:
            all_lgs.add(lg)

    summary = {
        "inventory_version": "bayan-exclusion-text-only/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_unique_passage_ids": len(rows),
        "records_with_text": sum(1 for r in rows if r["has_text"]),
        "records_id_only": sum(1 for r in rows if not r["has_text"]),
        "eval_protected_passages": sum(1 for r in rows if r["eval_protected"]),
        "unique_norm_ar_sha256_units": len(all_norm_hashes),
        "unique_doc_work_ids": len(all_works),
        "unique_author_ids": len(all_authors),
        "unique_leakage_group_ids": len(all_lgs),
        "source_tag_counts": dict(source_counts),
        "strictly_text_only_zero_labels": True,
    }
    return rows, summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-dir", type=Path, default=DATASET_DIR_DEFAULT)
    ap.add_argument("--prior-pools-dir", type=Path, default=PRIOR_POOLS_DEFAULT)
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    args = ap.parse_args()

    cov_json, cov_md = compute_coverage_gap_report(args.dataset_dir)
    write_json(args.out_dir / "coverage_gap_report.json", cov_json)
    (args.out_dir / "coverage_gap_report.md").write_text(cov_md, encoding="utf-8")

    excl_rows, excl_summary = build_exclusion_inventory(args.dataset_dir, args.prior_pools_dir)
    write_jsonl(args.out_dir / "exclusion_inventory_text_only.jsonl", excl_rows)
    write_json(args.out_dir / "exclusion_inventory_summary.json", excl_summary)

    print("Coverage-gap report & exclusion inventory written to:", args.out_dir)
    print(json.dumps(excl_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
