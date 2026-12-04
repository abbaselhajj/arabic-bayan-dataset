#!/usr/bin/env python3
"""BAYAN-014L: Deterministic coverage-gap measurement on frozen BAYAN v0.3."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.schema import (  # noqa: E402
    IstiaraFrame,
    KinayaFrame,
    MajazAqliFrame,
    MajazMursalFrame,
    TashbihFrame,
)

FAMILIES = ["TASHBIH", "ISTIARA", "MAJAZ_MURSAL", "KINAYA", "MAJAZ_AQLI"]
REALIZATIONS = ["SURFACE", "COVERT_PRONOUN", "ELIDED_CONCEPT", "NOT_APPLICABLE"]
REGISTERS = [
    "CLASSICAL_POETRY",
    "CLASSICAL_PROSE",
    "MSA_LITERARY",
    "MSA_JOURNALISTIC",
    "MSA_EXPOSITORY",
    "QURAN_IMLAI_STANDARD",
    "HADITH",
]
ONTOLOGICAL_CATEGORIES = [
    "INSAN",
    "MUASSASA_JAMA_A",
    "GHAYBI_ROUHANI",
    "HAYAWAN",
    "NABAT",
    "JAMAD_TABII",
    "MASNU_MADDI",
    "UDW_JASADI",
    "MAKAN",
    "ZAMAN",
    "HADATH_HISSI",
    "SIFA_HISSIYYA",
    "HALA_NAFSIYYA_WIJDANIYYA",
    "SIFA_KHULUQIYYA_IJTIMAIYYA",
    "MANA_DHUHNI_MUJARRAD",
    "MASHHAD_TARKIBI",
]

SUBTYPE_ENUMS = {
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


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    return [
        json.loads(ln)
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def computed_tashbih_completeness(frame: Dict[str, Any]) -> str:
    scope = frame.get("scope")
    if scope in ("TAMTHILI", "DIMNI"):
        return scope
    sa = frame.get("shared_adat") or {}
    sw = frame.get("shared_wajh") or {}
    pairings = frame.get("pairings") or []
    has_adat = (sa.get("realization") == "SURFACE") or any(
        (p.get("pair_adat") or {}).get("realization") == "SURFACE" for p in pairings
    )
    has_wajh = (sw.get("realization") == "SURFACE") or any(
        (p.get("pair_wajh") or {}).get("realization") == "SURFACE" for p in pairings
    )
    if has_adat and has_wajh:
        return "MURSAL_MUFASSAL"
    if has_adat and not has_wajh:
        return "MURSAL_MUJMAL"
    if not has_adat and has_wajh:
        return "MUAKKAD_MUFASSAL"
    return "BALIGH"


def computed_istiara_extension_class(frame: Dict[str, Any]) -> str:
    kinds = {e.get("kind") for e in (frame.get("extensions") or []) if e.get("kind")}
    if not kinds:
        return "MUTLAQA"
    if kinds == {"TARSHIH"}:
        return "MURASHSHAHA"
    if kinds == {"TAJRID"}:
        return "MUJARRADA"
    return "MUTLAQA_BI_TARSHIH_WA_TAJRID"


def run_audit(v03_dir: Path, out_dir: Path) -> Dict[str, Any]:
    passages = load_jsonl(v03_dir / "passages.jsonl")
    annotations = load_jsonl(v03_dir / "annotations.jsonl")
    quarantined = load_jsonl(v03_dir / "quarantined.jsonl")
    task2_exports = load_jsonl(v03_dir / "exports" / "task2_rhetorical_family_multilabel.jsonl")

    passage_by_id = {p["passage_id"]: p for p in passages}
    export_by_ann = {e["annotation_id"]: e for e in task2_exports}

    # Family counters
    primary_target_families: Dict[str, set] = {f: set() for f in FAMILIES}
    primary_locus_counts: Counter = Counter()
    alt_analysis_counts: Counter = Counter()
    quarantined_family_counts: Counter = Counter()
    test_provisional_target_families: Dict[str, set] = {f: set() for f in FAMILIES}
    test_provisional_locus_counts: Counter = Counter()

    # Subtype counters (with 0-initialized supported enums)
    subtype_counts: Dict[str, Dict[str, Counter]] = {
        fam: {dim: Counter({val: 0 for val in vals}) for dim, vals in dims.items()}
        for fam, dims in SUBTYPE_ENUMS.items()
    }
    istiara_source_cats: Counter = Counter({c: 0 for c in ONTOLOGICAL_CATEGORIES})
    istiara_source_cats["UNSPECIFIED"] = 0
    istiara_target_cats: Counter = Counter({c: 0 for c in ONTOLOGICAL_CATEGORIES})
    istiara_target_cats["UNSPECIFIED"] = 0
    tashbih_wajh_realization: Counter = Counter({r: 0 for r in REALIZATIONS})

    # Component realization counters: family -> subtype_tag -> role -> realization -> count
    comp_counts: Dict[str, Dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))
    comp_by_subtype: Dict[str, Dict[str, Dict[str, Counter]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(Counter))
    )
    ontological_all: Counter = Counter({c: 0 for c in ONTOLOGICAL_CATEGORIES})

    # Structural complexity counters
    literal_targets = 0
    figurative_targets = 0
    multi_locus_targets = 0
    nested_locus_count = 0
    inter_locus_rel_counts: Counter = Counter()
    context_dep_loci = 0
    self_contained_loci = 0
    hard_negative_cue_counts: Counter = Counter()

    # Source & register counters
    reg_targets: Counter = Counter({r: 0 for r in REGISTERS})
    origin_targets: Counter = Counter()
    work_targets: Counter = Counter()
    author_targets: Counter = Counter()
    reg_by_family: Dict[str, Counter] = {r: Counter({f: 0 for f in FAMILIES + ["LITERAL"]}) for r in REGISTERS}
    subtype_by_reg: Dict[str, Counter] = defaultdict(Counter)

    def record_arg(fam: str, sub_key: str, role: str, arg: Optional[Dict[str, Any]]) -> None:
        if not arg:
            real = "NOT_APPLICABLE"
        else:
            real = arg.get("realization", "NOT_APPLICABLE")
            cat = arg.get("category")
            if cat:
                ontological_all[cat] += 1
        comp_counts[fam][role][real] += 1
        comp_by_subtype[fam][sub_key][role][real] += 1

    for ann in annotations:
        aid = ann["annotation_id"]
        pid = ann["passage_id"]
        p = passage_by_id.get(pid, {})
        exp = export_by_ann.get(aid, {})
        reg = p.get("text_register", "UNKNOWN")
        work_id = p.get("doc_work_id", "UNKNOWN")
        author_id = p.get("author_id") or "UNKNOWN_AUTHOR"
        origin = exp.get("source_origin_class", "UNKNOWN")
        split = exp.get("proposed_split", "UNKNOWN")

        reg_targets[reg] += 1
        origin_targets[origin] += 1
        work_targets[work_id] += 1
        author_targets[author_id] += 1

        for cue in ann.get("hard_negative_cues") or []:
            hard_negative_cue_counts[cue.get("trap_type", "UNKNOWN")] += 1

        interps = ann.get("interpretations") or []
        if not interps:
            literal_targets += 1
            reg_by_family[reg]["LITERAL"] += 1
            continue

        # Primary interpretation: rank == 1
        prim_interp = next((it for it in interps if it.get("interpretation_rank") == 1), interps[0])
        for it in interps:
            if it is not prim_interp:
                for loc in it.get("loci") or []:
                    for cand in loc.get("analyses") or []:
                        ft = (cand.get("frame") or {}).get("frame_type")
                        if ft in FAMILIES:
                            alt_analysis_counts[ft] += 1

        loci = prim_interp.get("loci") or []
        if not loci:
            literal_targets += 1
            reg_by_family[reg]["LITERAL"] += 1
            continue

        figurative_targets += 1
        if len(loci) > 1:
            multi_locus_targets += 1
        for rel in prim_interp.get("inter_locus_relations") or []:
            inter_locus_rel_counts[rel.get("relation", "UNKNOWN")] += 1

        seen_fams_in_target = set()
        for loc in loci:
            csuf = loc.get("context_sufficiency", "SELF_CONTAINED")
            if csuf == "CONTEXT_DEPENDENT":
                context_dep_loci += 1
            else:
                self_contained_loci += 1

            analyses = loc.get("analyses") or []
            if not analyses:
                continue
            prim_cand = next((a for a in analyses if a.get("rank") == 1), analyses[0])
            for a in analyses:
                if a is not prim_cand:
                    ft = (a.get("frame") or {}).get("frame_type")
                    if ft in FAMILIES:
                        alt_analysis_counts[ft] += 1

            frame = prim_cand.get("frame") or {}
            ft = frame.get("frame_type")
            if ft not in FAMILIES:
                continue

            primary_target_families[ft].add(aid)
            primary_locus_counts[ft] += 1
            seen_fams_in_target.add(ft)
            if split == "test_provisional":
                test_provisional_target_families[ft].add(aid)
                test_provisional_locus_counts[ft] += 1

            # Check nested_locus_id anywhere in frame
            frame_str = json.dumps(frame, ensure_ascii=False)
            if '"nested_locus_id": "' in frame_str:
                nested_locus_count += 1

            if ft == "TASHBIH":
                sc = frame.get("scope")
                topo = frame.get("pairing_topology", "SINGLE")
                comp = computed_tashbih_completeness(frame)
                apos = frame.get("adat_pos") or "NONE"
                subtype_counts["TASHBIH"]["scope"][sc] += 1
                subtype_counts["TASHBIH"]["pairing_topology"][topo] += 1
                subtype_counts["TASHBIH"]["computed_completeness"][comp] += 1
                subtype_counts["TASHBIH"]["adat_pos"][apos] += 1
                subtype_by_reg[reg][f"TASHBIH:scope={sc}"] += 1
                subtype_by_reg[reg][f"TASHBIH:comp={comp}"] += 1

                sw = frame.get("shared_wajh") or {}
                sa = frame.get("shared_adat") or {}
                record_arg("TASHBIH", f"{sc}/{comp}", "shared_adat", sa)
                record_arg("TASHBIH", f"{sc}/{comp}", "shared_wajh", sw)
                if sw.get("realization") == "SURFACE":
                    tashbih_wajh_realization["SURFACE"] += 1
                else:
                    # Check pair_wajh
                    pair_wajh_reals = [
                        (p.get("pair_wajh") or {}).get("realization", "NOT_APPLICABLE")
                        for p in (frame.get("pairings") or [])
                    ]
                    if any(r == "SURFACE" for r in pair_wajh_reals):
                        tashbih_wajh_realization["SURFACE"] += 1
                    elif any(r == "ELIDED_CONCEPT" for r in pair_wajh_reals):
                        tashbih_wajh_realization["ELIDED_CONCEPT"] += 1
                    elif sw.get("realization") in REALIZATIONS:
                        tashbih_wajh_realization[sw["realization"]] += 1
                    else:
                        tashbih_wajh_realization["NOT_APPLICABLE"] += 1

                for pair in frame.get("pairings") or []:
                    bs = pair.get("baligh_syntax")
                    if comp == "BALIGH" and bs:
                        subtype_counts["TASHBIH"]["baligh_syntax"][bs] += 1
                    record_arg("TASHBIH", f"{sc}/{comp}", "pair.mushabbah", pair.get("mushabbah"))
                    record_arg("TASHBIH", f"{sc}/{comp}", "pair.mushabbah_bihi", pair.get("mushabbah_bihi"))
                    record_arg("TASHBIH", f"{sc}/{comp}", "pair.pair_adat", pair.get("pair_adat"))
                    record_arg("TASHBIH", f"{sc}/{comp}", "pair.pair_wajh", pair.get("pair_wajh"))

            elif ft == "ISTIARA":
                mm = frame.get("mention_mode")
                lm = frame.get("locus_morphology")
                ec = computed_istiara_extension_class(frame)
                subtype_counts["ISTIARA"]["mention_mode"][mm] += 1
                subtype_counts["ISTIARA"]["locus_morphology"][lm] += 1
                subtype_counts["ISTIARA"]["computed_extension_class"][ec] += 1
                subtype_counts["ISTIARA"]["context_sufficiency"][csuf] += 1
                subtype_by_reg[reg][f"ISTIARA:mention_mode={mm}"] += 1
                subtype_by_reg[reg][f"ISTIARA:locus_morphology={lm}"] += 1
                for ext in frame.get("extensions") or []:
                    k = ext.get("kind")
                    if k in ("TARSHIH", "TAJRID"):
                        subtype_counts["ISTIARA"]["extension_kinds"][k] += 1

                ml = frame.get("mustaar_lahu") or {}
                mm_arg = frame.get("mustaar_minhu") or {}
                istiara_target_cats[ml.get("category") or "UNSPECIFIED"] += 1
                istiara_source_cats[mm_arg.get("category") or "UNSPECIFIED"] += 1

                for role in ("lafz_mustaar", "mustaar_lahu", "mustaar_minhu", "lazima_takhyiliyya", "jami"):
                    record_arg("ISTIARA", f"{mm}/{lm}", role, frame.get(role))

            elif ft == "MAJAZ_MURSAL":
                al = frame.get("alaqa")
                subtype_counts["MAJAZ_MURSAL"]["alaqa"][al] += 1
                subtype_by_reg[reg][f"MAJAZ_MURSAL:alaqa={al}"] += 1
                record_arg("MAJAZ_MURSAL", al, "lafz_majazi", frame.get("lafz_majazi"))
                record_arg("MAJAZ_MURSAL", al, "mana_haqiqi_murad", frame.get("mana_haqiqi_murad"))

            elif ft == "KINAYA":
                tgt = frame.get("target") or {}
                tk = tgt.get("target_kind")
                itier = frame.get("inference_tier") or "UNSPECIFIED"
                subtype_counts["KINAYA"]["target_kind"][tk] += 1
                subtype_counts["KINAYA"]["inference_tier"][itier] += 1
                subtype_by_reg[reg][f"KINAYA:target_kind={tk}"] += 1
                record_arg("KINAYA", tk, "makni_bihi_surface", frame.get("makni_bihi_surface"))
                if tk == "SIFA":
                    record_arg("KINAYA", tk, "target.mawsuf_bearer", tgt.get("mawsuf_bearer"))
                    if tgt.get("implied_sifa_category"):
                        ontological_all[tgt["implied_sifa_category"]] += 1
                elif tk == "MAWSUF":
                    if tgt.get("implied_mawsuf_category"):
                        ontological_all[tgt["implied_mawsuf_category"]] += 1
                elif tk == "NISBA":
                    pol = tgt.get("polarity", "AFFIRM_ATTRIBUTION")
                    subtype_counts["KINAYA"]["nisba_polarity"][pol] += 1
                    record_arg("KINAYA", tk, "target.explicit_sifa", tgt.get("explicit_sifa"))
                    record_arg("KINAYA", tk, "target.explicit_locus_container", tgt.get("explicit_locus_container"))
                    record_arg("KINAYA", tk, "target.mawsuf_anchor", tgt.get("mawsuf_anchor"))

            elif ft == "MAJAZ_AQLI":
                ia = frame.get("isnad_alaqa")
                subtype_counts["MAJAZ_AQLI"]["isnad_alaqa"][ia] += 1
                subtype_by_reg[reg][f"MAJAZ_AQLI:isnad_alaqa={ia}"] += 1
                record_arg("MAJAZ_AQLI", ia, "musnad", frame.get("musnad"))
                record_arg("MAJAZ_AQLI", ia, "musnad_ilayhi_zahir", frame.get("musnad_ilayhi_zahir"))
                record_arg("MAJAZ_AQLI", ia, "musnad_ilayhi_haqiqi", frame.get("musnad_ilayhi_haqiqi"))

        for ft in seen_fams_in_target:
            reg_by_family[reg][ft] += 1

    # Quarantined drafts family count
    for q in quarantined:
        orig = q.get("original_candidate") or {}
        for it in orig.get("interpretations") or []:
            for loc in it.get("loci") or []:
                for a in loc.get("analyses") or []:
                    ft = (a.get("frame") or {}).get("frame_type")
                    if ft in FAMILIES:
                        quarantined_family_counts[ft] += 1

    # 1. current_family_subtype_inventory.json
    family_inventory = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_version": "BAYAN_internal_research_v0.3",
        "note": "Provisional annotation statistics on frozen v0.3 primary-view annotations; not population prevalence.",
        "summary": {
            "total_compiled_annotations": len(annotations),
            "figurative_targets": figurative_targets,
            "literal_targets": literal_targets,
            "total_primary_loci": sum(primary_locus_counts.values()),
            "multi_locus_targets": multi_locus_targets,
            "nested_locus_frames": nested_locus_count,
            "context_dependent_loci": context_dep_loci,
            "self_contained_loci": self_contained_loci,
            "inter_locus_relations": dict(inter_locus_rel_counts),
            "hard_negative_cues": dict(hard_negative_cue_counts),
            "quarantined_records": len(quarantined),
        },
        "families": {
            f: {
                "unique_primary_targets": len(primary_target_families[f]),
                "primary_loci": primary_locus_counts[f],
                "alternative_analyses_non_primary": alt_analysis_counts[f],
                "quarantined_draft_analyses": quarantined_family_counts[f],
                "test_provisional_unique_targets": len(test_provisional_target_families[f]),
                "test_provisional_loci": test_provisional_locus_counts[f],
            }
            for f in FAMILIES
        },
        "subtypes": {
            fam: {dim: dict(cnt) for dim, cnt in dims.items()}
            for fam, dims in subtype_counts.items()
        },
        "istiara_conceptual_categories": {
            "mustaar_minhu_source": dict(istiara_source_cats),
            "mustaar_lahu_target": dict(istiara_target_cats),
        },
        "tashbih_wajh_realization_summary": dict(tashbih_wajh_realization),
    }

    # 2. rhetorical_coverage_gap_report.json
    completely_absent = []
    extremely_under = []
    moderately_under = []
    well_represented = []
    insufficient_eval = []

    def classify_gap(name: str, count: int, eval_count: Optional[int] = None) -> None:
        entry = {"category": name, "primary_count": count}
        if eval_count is not None:
            entry["test_provisional_count"] = eval_count
            if eval_count < 10:
                insufficient_eval.append(entry)
        if count == 0:
            completely_absent.append(entry)
        elif count <= 4:
            extremely_under.append(entry)
        elif count <= 19:
            moderately_under.append(entry)
        else:
            well_represented.append(entry)

    for f in FAMILIES:
        classify_gap(f"FAMILY:{f}", primary_locus_counts[f], test_provisional_locus_counts[f])

    for fam, dims in subtype_counts.items():
        for dim, cnt in dims.items():
            for val, c in cnt.items():
                if val in ("NONE", "UNSPECIFIED"):
                    continue
                classify_gap(f"{fam}.{dim}={val}", c)

    gap_report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_version": "BAYAN_internal_research_v0.3",
        "thresholds": {
            "completely_absent": "0 primary loci",
            "extremely_underrepresented": "1-4 primary loci",
            "moderately_underrepresented": "5-19 primary loci",
            "well_represented": ">=20 primary loci",
            "insufficient_eval_support": "<10 test_provisional loci (and 0 classical poetry/prose in corrected_evaluation_reservation)",
        },
        "completely_absent": completely_absent,
        "extremely_underrepresented": extremely_under,
        "moderately_underrepresented": moderately_under,
        "well_represented": well_represented,
        "insufficient_independent_evaluation_support": insufficient_eval,
        "evaluation_register_gaps": {
            "CLASSICAL_POETRY": "0 targets in corrected_evaluation_reservation.jsonl",
            "CLASSICAL_PROSE": "0 targets in corrected_evaluation_reservation.jsonl",
            "MSA_LITERARY": "0 targets in corrected_evaluation_reservation.jsonl",
            "MSA_EXPOSITORY": "88 targets in corrected_evaluation_reservation.jsonl",
        },
    }

    # 3. component_coverage_inventory.json
    component_inventory = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_version": "BAYAN_internal_research_v0.3",
        "by_family_and_role": {
            fam: {role: dict(cnt) for role, cnt in roles.items()}
            for fam, roles in comp_counts.items()
        },
        "by_family_subtype_and_role": {
            fam: {
                sub: {role: dict(cnt) for role, cnt in roles.items()}
                for sub, roles in subs.items()
            }
            for fam, subs in comp_by_subtype.items()
        },
        "ontological_categories_all_roles": dict(ontological_all),
        "underrepresented_structural_phenomena": {
            "multi_locus_targets": multi_locus_targets,
            "nested_locus_frames": nested_locus_count,
            "context_dependent_loci": context_dep_loci,
            "inter_locus_relations": dict(inter_locus_rel_counts),
        },
    }

    # 4. source_register_distribution.json
    total_ann = max(1, len(annotations))
    top_works = [
        {"doc_work_id": w, "count": c, "share": round(c / total_ann, 4)}
        for w, c in work_targets.most_common(25)
    ]
    top_authors = [
        {"author_id": a, "count": c, "share": round(c / total_ann, 4)}
        for a, c in author_targets.most_common(25)
    ]
    source_dist = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_version": "BAYAN_internal_research_v0.3",
        "total_compiled_annotations": len(annotations),
        "total_passages": len(passages),
        "distinct_works": len(work_targets),
        "distinct_authors": len(author_targets),
        "by_register": dict(reg_targets),
        "by_origin_class": dict(origin_targets),
        "family_by_register": {r: dict(c) for r, c in reg_by_family.items()},
        "subtype_by_register": {r: dict(c) for r, c in subtype_by_reg.items()},
        "top_25_works_concentration": top_works,
        "top_25_authors_concentration": top_authors,
    }

    write_json(out_dir / "current_family_subtype_inventory.json", family_inventory)
    write_json(out_dir / "rhetorical_coverage_gap_report.json", gap_report)
    write_json(out_dir / "component_coverage_inventory.json", component_inventory)
    write_json(out_dir / "source_register_distribution.json", source_dist)
    return {
        "family_inventory": family_inventory,
        "gap_report": gap_report,
        "source_dist": source_dist,
    }


def main() -> None:
    v03_dir = Path("/home/antigravity/bayan_inputs/v03/BAYAN_internal_research_v0.3")
    out_dir = REPO_ROOT / "_inbox_from_task" / "BAYAN-014L"
    res = run_audit(v03_dir, out_dir)
    print("=== FAMILY COUNTS ===")
    print(json.dumps(res["family_inventory"]["families"], ensure_ascii=False, indent=2))
    print("=== REGISTER COUNTS ===")
    print(json.dumps(res["source_dist"]["by_register"], ensure_ascii=False, indent=2))
    print("=== COMPLETELY ABSENT SUBTYPES ===")
    print(len(res["gap_report"]["completely_absent"]), [x["category"] for x in res["gap_report"]["completely_absent"]])
    print("=== EXTREMELY UNDERREPRESENTED ===")
    print(len(res["gap_report"]["extremely_underrepresented"]), [x["category"] for x in res["gap_report"]["extremely_underrepresented"]])


if __name__ == "__main__":
    main()
