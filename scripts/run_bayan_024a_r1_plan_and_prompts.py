#!/usr/bin/env python3
"""BAYAN-024A-R1 Step 3: Build Planning Policy, Gaps/Priorities, Revised Reservation Ledger,
Independent Review & Post-Wave Control Protocol, and Staged Executable Prompts.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A-R1"
PRIOR_RES_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A" / "reservation_ledger.jsonl"

AUTHORITATIVE_LINKS = {
    "repository": "https://github.com/abbaselhajj/arabic-bayan-dataset",
    "branch": "staging/bayan-024a-r1",
    "base_commit_024a": "309c661",
    "latest_baseline_rc1_r2": "https://drive.google.com/file/d/17P8nqZcWH7DbfnIsNVL60sVqNQTANRPS/view",
    "latest_baseline_sha256": "e07aacebfcdbb32e28012e3815aa37262bd76d88e2fe7c945f646f86de395dfa",
    "bayan_023c_folder": "https://drive.google.com/drive/folders/1ihS_JbpR03oqV0yIVP5NQ3cNVsJMAI3P",
    "bayan_024a_prior_folder_immutable": "https://drive.google.com/drive/folders/1DR6C0m2Lgvqs0Jl8sc5LfIfQqh4UjDPd",
    "bayan_024a_r1_folder": "https://drive.google.com/drive/folders/1kGiMc3jFHQiXPRrL3RUzYHUH7_KfAbuP",
    "production_protocol": "https://drive.google.com/file/d/136UTakrDJEE0OooahX5j1w76myuGvj4Y/view",
    "example_research_contract": "https://drive.google.com/file/d/1rUx40j3ljdtAPdq7nCmut1oAU8TvVLfj/view",
    "quality_gates": "https://drive.google.com/file/d/1xVmcm0KgxKeeV5FXKFLt18163OGwSEwO/view",
    "task_f_schema": "https://drive.google.com/file/d/1alG_S0HCsRuR1M5Z21uOxNGcz90eHzP-/view",
    "comprehensive_interpretation": "https://drive.google.com/file/d/19XWfG91Flen5lQvcjKsoonL-Jp6mmMw-/view",
    "arabic_terminology_standard": "https://drive.google.com/file/d/1FcQaT9ypWdqOXz2JFQZj63aHe1uCwJLi/view",
    "source_first_discovery": "https://drive.google.com/file/d/15_JOC2gNGh3U7PELTzgnT_mBWX0xr6Vv/view",
    "bgrg_v22_folder": "https://drive.google.com/drive/folders/1zZRlfHRth4502YiuLt2Ahs2xn87wfRDo",
    "acceptance_policy": "https://drive.google.com/file/d/1GNyTtWE-C6VCfrgKcADVLurvPA4VRoZh/view",
    "shared_refs_folder": "https://drive.google.com/drive/folders/1RQzoVIBqpc6Wb90H_bGh2O2uun3LCBDQ",
}

SLOTS_R1: List[Dict[str, Any]] = [
    {
        "slot_id": "BAYAN-024B-W01",
        "title": "Label-Independent Modern Literary Prose (Natural Stream)",
        "mode": "PRE_ACQUIRED_FIXED_IDS",
        "ceiling_quota": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "registers": ["MSA_LITERARY"],
        "cross_cell_priority": "Expand MSA_LITERARY (baseline: 17 loci across all families) with diverse authors/works and contemporary DOAJ CC-BY literary discourse; preserve natural figurative/literal ratio.",
        "disjoint_source_scope": "Fixed input IDs in staged_candidates_r1.jsonl where reserved_assignment_id == 'BAYAN-024B-W01' (al-Nazarat <=15, al-Ajniha al-Mutakassira <=15, Dama wa-Ibtisama <=10, DOAJ Majallat al-Khitab CC-BY <=15).",
        "source_caps": "Max 15/work, max 25/author; source_era explicitly separated (EARLY_20TH_CENTURY_MSA vs CONTEMPORARY_MSA).",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W01/",
    },
    {
        "slot_id": "BAYAN-024B-W02",
        "title": "Label-Independent Journalism (Natural Stream)",
        "mode": "PRE_ACQUIRED_FIXED_IDS",
        "ceiling_quota": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "registers": ["MSA_JOURNALISTIC"],
        "cross_cell_priority": "Expand MSA_JOURNALISTIC (baseline: 11 loci) across diverse articles, periods, topics, and publishers; never force figurative labels.",
        "disjoint_source_scope": "Fixed input IDs in staged_candidates_r1.jsonl where reserved_assignment_id == 'BAYAN-024B-W02' (Arabic Wikinews CC-BY-2.5 max 2/article + Majallat al-Muqtabas PD-old-100 max 2/issue).",
        "source_caps": "Max 2/article (strictly below 5/article cap), max 15/journal-collection; source_era separated.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W02/",
    },
    {
        "slot_id": "BAYAN-024B-W03",
        "title": "Label-Independent Modern Expository (25) + Classical Prose (25) (Natural Stream)",
        "mode": "PRE_ACQUIRED_FIXED_IDS",
        "ceiling_quota": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "registers": ["MSA_EXPOSITORY", "CLASSICAL_PROSE"],
        "cross_cell_priority": "25 contemporary MSA_EXPOSITORY (DOAJ CC-BY) + 25 CLASSICAL_PROSE (capped al-Iqd al-Farid <=15 + Muqaddimat Ibn Khaldun + Nahj al-Balagha + Alf Layla).",
        "disjoint_source_scope": "Fixed input IDs in staged_candidates_r1.jsonl where reserved_assignment_id == 'BAYAN-024B-W03'.",
        "source_caps": "Max 15/work, max 25/author, max 5/DOAJ-journal.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W03/",
    },
    {
        "slot_id": "BAYAN-024B-W04",
        "title": "Targeted Modern Prose/Journalism Majāz Mursal (25) + Majāz ʿAqlī (25)",
        "mode": "BOUNDED_DISCOVERY_DISJOINT",
        "ceiling_quota": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "registers": ["MSA_JOURNALISTIC", "MSA_LITERARY", "MSA_EXPOSITORY"],
        "cross_cell_priority": "Fill empty/low modern cells: MAJAZ_MURSAL x {MSA_JOURNALISTIC(2), MSA_LITERARY(4), MSA_EXPOSITORY(4)} and MAJAZ_AQLI x {MSA_JOURNALISTIC(1), MSA_LITERARY(1), MSA_EXPOSITORY(24)}. No arbitrary fallback to easy classical metaphors if modern evidence is unavailable.",
        "disjoint_source_scope": "Contemporary CC-BY/PD modern Arabic press, essays, and DOAJ humanities articles NOT in W01-W03 or exclusion_inventory_text_only.jsonl; exclude classical poetry/prose diwans.",
        "source_caps": "Max 15/work, max 25/author, max 5/journalism-article.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W04/",
    },
    {
        "slot_id": "BAYAN-024B-W05",
        "title": "Stratified Hard-Negative & Boundary Diagnostic Stream",
        "mode": "HYBRID_PRE_ACQUIRED_PLUS_POETRY_BOUNDED",
        "ceiling_quota": 50,
        "stream_pool": "HARD_NEGATIVE_AND_DIAGNOSTIC",
        "registers": ["MSA_LITERARY", "MSA_JOURNALISTIC", "MSA_EXPOSITORY", "CLASSICAL_PROSE", "CLASSICAL_POETRY"],
        "cross_cell_priority": "40 pre-acquired stratified prose targets (10 each MSA_LITERARY, MSA_JOURNALISTIC, MSA_EXPOSITORY, CLASSICAL_PROSE) + up to 10 bounded vocalized CLASSICAL_POETRY diagnostic targets. Include literal comparisons, idioms, dead/active metaphor boundaries, literal isnad, part/whole relations, true kinaya boundaries, and Ilm al-Maani/al-Badi traps. Preserve actual annotation decision (not assumed negative).",
        "disjoint_source_scope": "Pre-acquired IDs in staged_candidates_r1.jsonl (reserved_assignment_id=='BAYAN-024B-W05') + vocalized classical poetry diwans (excluding W09 works).",
        "source_caps": "Max 15/work, max 25/author, max 2/article.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W05/",
    },
    {
        "slot_id": "BAYAN-024B-W06",
        "title": "Targeted Rare Majāz Mursal Subtypes",
        "mode": "BOUNDED_DISCOVERY_DISJOINT",
        "ceiling_quota": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "registers": ["CLASSICAL_PROSE", "MSA_LITERARY", "MSA_EXPOSITORY", "CLASSICAL_POETRY"],
        "cross_cell_priority": "Target rare MAJAZ_MURSAL.alaqa: KULLIYYA(5), ITIBAR_MA_KANA(7), HALLIYYA(9), ITIBAR_MA_YAKUNU(9), MUSABBABIYYA(16), MUJAWARA(16). Diversify registers including modern material; no ordinary metaphor padding.",
        "disjoint_source_scope": "Classical Balagha treatises (al-Idah li-l-Qazwini, Asrar al-Balagha, al-Tiraz) + verified modern literary/expository prose; exclude Quran/Hadith (reserved for W10) and W07/W08/W09 assigned works.",
        "source_caps": "Max 15/work, max 25/author.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W06/",
    },
    {
        "slot_id": "BAYAN-024B-W07",
        "title": "Targeted Rare Majāz ʿAqlī Subtypes",
        "mode": "BOUNDED_DISCOVERY_DISJOINT",
        "ceiling_quota": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "registers": ["CLASSICAL_PROSE", "CLASSICAL_POETRY", "MSA_LITERARY", "MSA_JOURNALISTIC"],
        "cross_cell_priority": "Target rare MAJAZ_AQLI.isnad_alaqa: FAILIYYA(3), MAFULIYYA(9), MASDARIYYA(15), ZAMANIYYA(26), MAKANIYYA(27). Ensure genuine isnad + qarina; diversify registers.",
        "disjoint_source_scope": "Dala'il al-I'jaz, Shuruh al-Mutanabbi/Abi Tammam, and modern prose/press; exclude Quran/Hadith (W10) and W06/W08/W09 primary treatises.",
        "source_caps": "Max 15/work, max 25/author.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W07/",
    },
    {
        "slot_id": "BAYAN-024B-W08",
        "title": "Targeted Kināya (Nisba, Mawṣūf, Baʿīda/Talwīḥ & Covert Anchors)",
        "mode": "BOUNDED_DISCOVERY_DISJOINT",
        "ceiling_quota": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "registers": ["MSA_LITERARY", "MSA_JOURNALISTIC", "CLASSICAL_PROSE", "CLASSICAL_POETRY"],
        "cross_cell_priority": "Target KINAYA.NISBA (baseline 16, both AFFIRM_ATTRIBUTION & NEGATE_ATTRIBUTION + v2.2 relational_predicate), MAWSUF(63), BAIDA_TALWIH(61), and COVERT_PRONOUN anchors. Prioritize modern cells (KINAYA x MSA_LITERARY=2, MSA_JOURNALISTIC=1, MSA_EXPOSITORY=6).",
        "disjoint_source_scope": "al-Kamil (al-Mubarrad), al-Aghani, Nihayat al-Arab, and verified modern literary/journalistic prose; exclude W06/W07/W09/W10 scopes.",
        "source_caps": "Max 15/work, max 25/author.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W08/",
    },
    {
        "slot_id": "BAYAN-024B-W09",
        "title": "Targeted Rare Tashbīh (<=40) + Rare Istiʿāra (<=10) & Nested Loci",
        "mode": "BOUNDED_DISCOVERY_DISJOINT",
        "ceiling_quota": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "registers": ["CLASSICAL_POETRY", "CLASSICAL_PROSE", "MSA_LITERARY"],
        "cross_cell_priority": "Up to 40 rare TASHBIH (TASWIYA=3, MALFUF=5, MAQLUB=9, MAFRUQ=12, DIMNI=13, MUAKKAD_MUFASSAL=11, adat_pos=FIL=8, HAL_WA_SAHIBUHA=11) + up to 10 rare ISTIARA (HARF_TABAIYYA=8, MUJARRADA=10, MUTLAQA_BI_TARSHIH_WA_TAJRID=6, context-dependent TAMTHILIYYA). Genuine nested_locus_id only; NO ordinary Istiara padding.",
        "disjoint_source_scope": "Vocalized classical diwans (al-Buhturi, Ibn al-Rumi, al-Sharif al-Radi, al-Mu'allaqat) and al-Mithal al-Sa'ir / al-Khasa'is; exclude W06-W08 & W10.",
        "source_caps": "Max 15/work, max 25/author.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W09/",
    },
    {
        "slot_id": "BAYAN-024B-W10",
        "title": "Targeted Ḥadīth (<=35) & Qurʾān (<=15) + ʿUrfiyya/Sharʿiyya Boundaries",
        "mode": "BOUNDED_DISCOVERY_DISJOINT",
        "ceiling_quota": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "registers": ["HADITH", "QURAN_IMLAI_STANDARD"],
        "cross_cell_priority": "Address severe HADITH gap (3 total!) with up to 35 authentic vocalized Hadith witnesses + up to 15 QURAN_IMLAI_STANDARD witnesses, prioritizing MAJAZ_MURSAL, MAJAZ_AQLI, TASHBIH, KINAYA, and URFIYYA_SHARIYYA qarina boundaries. Record all-family results honestly; no forced labels.",
        "disjoint_source_scope": "Verified Tanzil Uthmani-to-Imlai Quranic edition + verified vocalized Sahih al-Bukhari / Sahih Muslim / Muwatta editions with exact surah:ayah or book:hadith locators; group by surah/hadith-narration leakage cluster.",
        "source_caps": "Group by surah/hadith-cluster; max 5 hadiths per single bab/chapter; no fictional author IDs.",
        "output_path": "BAYAN-024B-R1/BAYAN-024B-W10/",
    },
]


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    ap.add_argument("--prior-res", type=Path, default=PRIOR_RES_DEFAULT)
    args = ap.parse_args()

    cov = json.loads((args.out_dir / "coverage_matrix.json").read_text("utf-8"))
    staged = load_jsonl(args.out_dir / "staged_candidates_r1.jsonl")
    disp = load_jsonl(args.out_dir / "pre_acquired_disposition_and_repaired_ledger.jsonl")

    # 1. Planning policy & gaps/priorities
    gaps = {
        "policy_version": "bayan-growth-policy-r1/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "long_term_target": "5,000+ distinct defensible annotated target examples (not 5,000 loci, contexts, duplicates, or restricted-only rows)",
        "subset_accounting_rule": "Count canonical, supplementary (restricted external), and final usable subsets separately.",
        "curated_combined_inventory_working_goals": {
            "family_balance_primary_loci": {"ISTIARA": 0.30, "TASHBIH": 0.22, "KINAYA": 0.18, "MAJAZ_MURSAL": 0.15, "MAJAZ_AQLI": 0.15},
            "figurative_vs_literal_mix_curated_only": {"FIGURATIVE": 0.60, "LITERAL_NEGATIVE": 0.40},
            "natural_stream_rule": "Never apply family or figurative/literal quotas to NATURAL_PREVALENCE_BENCHMARK.",
            "modern_low_count_cell_floor": 25,
            "rare_supported_subtype_floor": 15,
        },
        "baseline_rc1_r2_snapshot": {
            "canonical_passages": cov["canonical_summary"]["unique_passages"],
            "canonical_target_examples": cov["canonical_summary"]["unique_target_annotations"],
            "canonical_primary_loci": cov["canonical_summary"]["total_primary_loci_rank1"],
            "restricted_external_separately": cov["restricted_external_separately"]["total_records"],
            "primary_family_shares": {
                k: round(v / cov["canonical_summary"]["total_primary_loci_rank1"], 4)
                for k, v in cov["coordinator_baseline_verification"]["canonical_primary_family_totals"].items()
            },
        },
        "absence_vs_inapplicable_or_rare_distinction": [
            {"cell_or_dim": "MAJAZ_MURSAL/MAJAZ_AQLI/TASHBIH/KINAYA x HADITH", "baseline": "0/0/0/1", "status": "SEVERE_DOCUMENTARY_GAP_FEASIBLE", "action": "W10 targets up to 35 authentic Hadith witnesses."},
            {"cell_or_dim": "TASHBIH/KINAYA/MAJAZ_MURSAL/MAJAZ_AQLI x MSA_JOURNALISTIC", "baseline": "0/1/2/1", "status": "SEVERE_MODERN_CELL_GAP_FEASIBLE", "action": "W02 natural journalism + W04/W08 targeted modern prose/press."},
            {"cell_or_dim": "MAJAZ_AQLI/KINAYA/MAJAZ_MURSAL x MSA_LITERARY", "baseline": "1/2/4", "status": "SEVERE_MODERN_CELL_GAP_FEASIBLE", "action": "W01 natural modern literary + W04/W08 targeted modern literary."},
            {"cell_or_dim": "TASHBIH.baligh_syntax on TAMTHILI/DIMNI", "baseline": "0", "status": "GENUINELY_INAPPLICABLE_BY_SCHEMA", "action": "No target floor; baligh_syntax applies only to MUFRAD BALIGH."},
            {"cell_or_dim": "nested_locus_id", "baseline": "0", "status": "GENUINELY_RARE_BUT_SUPPORTED", "action": "W09 targets genuine nested loci where structurally attested; no forced nesting."},
        ],
        "slot_ceilings_total": sum(s["ceiling_quota"] for s in SLOTS_R1),
        "slots": SLOTS_R1,
    }
    write_json(args.out_dir / "coverage_gaps_and_priorities.json", gaps)

    gaps_md = [
        "# BAYAN-024A-R1 Coverage Gaps, Planning Policy & Priorities",
        "",
        f"- **Long-Term Goal**: `5,000+` distinct defensible annotated target examples (canonical, supplementary, and final usable subsets counted separately).",
        "- **Working Curated Combined Inventory Targets (not natural-stream quotas)**: `30% ISTIARA`, `22% TASHBIH`, `18% KINAYA`, `15% MAJAZ_MURSAL`, `15% MAJAZ_AQLI`; `60/40` figurative/literal overall curated mix; `>=25` distinct primary loci for low-count modern `family × register` cells; `>=15` distinct examples for supported rare subtypes/roles.",
        "- **Short-Term Priority**: Grow **non-ISTIARA** cells (`MAJAZ_MURSAL`, `MAJAZ_AQLI`, `KINAYA`, rare `TASHBIH`) and severely underrepresented registers (`HADITH=3`, `MSA_JOURNALISTIC=11 loci`, `MSA_LITERARY=17 loci`, `QURAN_IMLAI_STANDARD`, contemporary `MSA_EXPOSITORY`).",
        "- **No-Padding Rule**: Every `50` per slot is a **ceiling**, not a mandatory yield. If authentic modern/rare witnesses cannot be found, return fewer and document unsupported cells.",
    ]
    (args.out_dir / "coverage_gaps_and_priorities.md").write_text("\n".join(gaps_md) + "\n", encoding="utf-8")

    # 2. Source diversity policy & rights plan
    policy = {
        "policy_version": "bayan-source-diversity-rights/v1",
        "caps_non_religious_targeted_and_diagnostic": {
            "max_per_work_or_collection": 15,
            "max_per_author": 25,
            "max_per_journalism_article": 5,
            "practiced_wikinews_cap_per_article": 2,
        },
        "religious_register_grouping": "Group Quran by surah/ayah and Hadith by collection/narration cluster; no fictional author IDs.",
        "era_metadata_separation": ["PRE_MODERN_CLASSICAL", "EARLY_20TH_CENTURY_MSA", "CONTEMPORARY_MSA", "QURAN_HADITH"],
        "natural_sampling_rules": "Predefine multi-source strata and caps before label exposure; sample with reproducible seed (20261205); log all selected/held instances; never discard because of label.",
        "rights_rules": "Document exact source URL, revision/DOI, edition, and SPDX license (CC-BY-2.5, CC-BY-4.0, PD-old-100); no blanket author-age PD claims without edition verification.",
    }
    write_json(args.out_dir / "source_diversity_policy_and_rights_plan.json", policy)
    (args.out_dir / "source_diversity_policy_and_rights_plan.md").write_text(
        "# BAYAN-024A-R1 Source Diversity Policy & Rights Plan\n\n"
        "- **Caps (non-religious targeted & diagnostic)**: `<=15` accepted targets per work/collection, `<=25` per author, `<=5` per journalism article (`<=2` practiced in `W02`).\n"
        "- **Era Separation**: `source_era` (`EARLY_20TH_CENTURY_MSA` vs `CONTEMPORARY_MSA` vs `PRE_MODERN_CLASSICAL`) tracked separately from `text_register`.\n"
        "- **Natural Stream**: Reproducible seed (`20261205`), predefined strata, zero label-based filtering.\n"
        "- **Rights**: Exact URL/DOI, revision ID, edition, and SPDX (`CC-BY-2.5`, `CC-BY-4.0`, `PD-old-100`) verified per item.\n",
        encoding="utf-8",
    )

    # 3. Revised reservation ledger (superseding prior 024A locks + adding exact R1 locks)
    rev_res: List[Dict[str, Any]] = []
    disp_by_old_id = {d["old_candidate_input_id"]: d for d in disp}
    for r in load_jsonl(args.prior_res):
        if r["reservation_type"] == "EXACT_CANDIDATE_LOCK":
            d = disp_by_old_id.get(r["candidate_input_id"], {})
            rev_res.append({
                "ledger_version": "bayan-reservation-ledger-r1/v1",
                "record_origin": "PRIOR_024A_AUDITED",
                "assignment_id": r["assignment_id"],
                "candidate_input_id": r["candidate_input_id"],
                "passage_id": r["passage_id"],
                "status": d.get("disposition", "SUPERSEDED_WITH_EVIDENCE"),
                "reason": d.get("reason", "AUDITED_IN_024A_R1"),
            })
        else:
            rev_res.append({
                "ledger_version": "bayan-reservation-ledger-r1/v1",
                "record_origin": "PRIOR_024A_SCOPE_SUPERSEDED",
                "assignment_id": r["assignment_id"],
                "status": "SUPERSEDED_WITH_EVIDENCE",
                "reason": "SUPERSEDED_BY_BAYAN_024A_R1_REPLANNING",
            })

    # New R1 exact locks & disjoint bounded discovery locks
    for c in staged:
        rev_res.append({
            "ledger_version": "bayan-reservation-ledger-r1/v1",
            "record_origin": "BAYAN_024A_R1_EXACT_LOCK",
            "assignment_id": c["reserved_assignment_id"],
            "candidate_input_id": c["candidate_input_id"],
            "passage_id": c["passage_id"],
            "target_unit_id": c["target_unit_id"],
            "doc_work_id": c["doc_work_id"],
            "stream_pool": c["stream_pool"],
            "text_register": c["text_register"],
            "source_era": c.get("source_era"),
            "status": "RESERVED_FOR_R1_PRODUCTION",
        })
    for s in SLOTS_R1:
        if s["mode"] != "PRE_ACQUIRED_FIXED_IDS":
            rev_res.append({
                "ledger_version": "bayan-reservation-ledger-r1/v1",
                "record_origin": "BAYAN_024A_R1_DISJOINT_SCOPE_LOCK",
                "assignment_id": s["slot_id"],
                "ceiling_quota": s["ceiling_quota"],
                "stream_pool": s["stream_pool"],
                "registers": s["registers"],
                "disjoint_source_scope": s["disjoint_source_scope"],
                "status": "RESERVED_DISJOINT_SCOPE_OPEN",
            })

    write_jsonl(args.out_dir / "revised_reservation_ledger.jsonl", rev_res)
    write_json(
        args.out_dir / "revised_reservation_ledger_summary.json",
        {
            "ledger_version": "bayan-reservation-ledger-r1/v1",
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_entries": len(rev_res),
            "status_counts": dict(Counter(r["status"] for r in rev_res)),
            "origin_counts": dict(Counter(r["record_origin"] for r in rev_res)),
        },
    )

    # 4. Independent review & post-wave control protocol
    control = {
        "protocol_version": "bayan-review-and-postwave-control/v1",
        "independent_review_rules": {
            "high_risk_rare_disputed_review_rate": 1.0,
            "routine_controls_stratified_audit_rate": 0.25,
            "model_family_independence": "Coordinator assigns primary and independent reviewer model families based on actual worker availability and prior exposure; no blind independence claim for source-exposed discovery.",
            "review_scope": "Check full relevant explicit/implicit components, exact selectors, and Task F Arabic meaning/terminology, not only rhetorical family.",
            "defect_escalation": "Escalate only identified defect types; keep protected evaluation strictly isolated.",
        },
        "post_wave_control_rule": {
            "metrics_to_compare_after_024b": [
                "Realized admitted distinct targets and primary loci by family x register cross-cell",
                "Subtypes gained per rare dimension (MAJAZ_MURSAL.alaqa, MAJAZ_AQLI.isnad_alaqa, KINAYA.NISBA, rare TASHBIH/ISTIARA)",
                "Source concentration (distinct works, distinct authors, largest-source share per cell)",
                "Whether overall curated ISTIARA share decreased toward 30% working goal",
            ],
            "next_batch_sizing_rule": "Next 100-200-target batch is determined strictly by residual cross-cell and subtype gaps measured after 024B admission, never by fixed repeated batches.",
        },
    }
    write_json(args.out_dir / "independent_review_and_post_wave_control_protocol.json", control)
    (args.out_dir / "independent_review_and_post_wave_control_protocol.md").write_text(
        "# BAYAN-024A-R1 Independent Review & Post-Wave Control Protocol\n\n"
        "## Independent Review\n"
        "- **100% independent review** for all rare (`MAJAZ_MURSAL`, `MAJAZ_AQLI`, `KINAYA.NISBA`, rare `TASHBIH`/`ISTIARA`, `nested_locus_id`), disputed, and high-risk new cases.\n"
        "- **25% stratified random audit** for routine new cases.\n"
        "- Reviewers verify **full explicit/implicit components, exact selectors, and Task F Arabic meaning/terminology**, not only rhetorical family.\n"
        "- Coordinator assigns primary and independent reviewer model families; protected evaluation remains strictly isolated.\n\n"
        "## Measurable Post-Wave Control Rule\n"
        "- After `BAYAN-024B` admission, compare realized admitted distinct targets and primary loci by `family × register`, rare subtype, and source concentration (`distinct_works`, `largest_share`), and check whether overall curated `ISTIARA` share decreased.\n"
        "- Size the next **100–200-target** batch strictly from residual gaps—never by fixed repeated batches.\n",
        encoding="utf-8",
    )

    # 5. Staged executable prompts (10 self-contained slots)
    p_lines = [
        "# BAYAN-024A-R1 — Staged Executable Parallel Worker Prompts (Superseding 024A)",
        "",
        "> **IMPORTANT**: These 10 prompts supersede the earlier `BAYAN-024A` prompts. Do **not** launch workers until the coordinator approves the source scopes, quotas, rights, and reservations.",
        "",
        "## Authoritative Links",
        f"- **Repository (`{AUTHORITATIVE_LINKS['branch']}`)**: {AUTHORITATIVE_LINKS['repository']}",
        f"- **Baseline (`v0.9.0-rc1-r2`)**: {AUTHORITATIVE_LINKS['latest_baseline_rc1_r2']} (`SHA-256: {AUTHORITATIVE_LINKS['latest_baseline_sha256']}`)",
        f"- **BAYAN-024A-R1 Staging Folder**: {AUTHORITATIVE_LINKS['bayan_024a_r1_folder']}",
        f"- **BGRG v2.2**: {AUTHORITATIVE_LINKS['bgrg_v22_folder']} | **Task F Schema**: {AUTHORITATIVE_LINKS['task_f_schema']}",
        f"- **Production Protocol**: {AUTHORITATIVE_LINKS['production_protocol']} | **Quality Gates**: {AUTHORITATIVE_LINKS['quality_gates']}",
        f"- **Example Research**: {AUTHORITATIVE_LINKS['example_research_contract']} | **Arabic Terminology**: {AUTHORITATIVE_LINKS['arabic_terminology_standard']}",
        f"- **Comprehensive Interpretation**: {AUTHORITATIVE_LINKS['comprehensive_interpretation']} | **Acceptance Policy**: {AUTHORITATIVE_LINKS['acceptance_policy']}",
        "",
    ]
    for s in SLOTS_R1:
        p_lines.extend([
            f"## {s['slot_id']} — {s['title']}",
            f"- **Mode**: `{s['mode']}` | **Ceiling Quota**: `<= {s['ceiling_quota']}` (ceiling, not mandatory yield) | **Stream**: `{s['stream_pool']}`",
            f"- **Registers**: {', '.join(f'`{r}`' for r in s['registers'])}",
            f"- **Source Caps**: {s['source_caps']}",
            f"- **Output Path**: `{s['output_path']}`",
            "",
            "```text",
            f"Assignment: {s['slot_id']} — {s['title']}",
            f"Ceiling Quota: Up to {s['ceiling_quota']} distinct targets (ceiling, not mandatory yield; return fewer if authentic evidence is unavailable).",
            f"Stream Pool: {s['stream_pool']} | Registers: {', '.join(s['registers'])}",
            f"Input Scope: {s['disjoint_source_scope']}",
            f"Cross-Cell Priority: {s['cross_cell_priority']}",
            f"Source & Rights Caps: {s['source_caps']}",
            "Exclusion Screening: Screen every passage/unit against BAYAN-024A-R1 exclusion_inventory_text_only.jsonl and revised_reservation_ledger.jsonl before annotation.",
            "Workflow (BGRG v2.2 + Complete Task F):",
            "  1. Preserve preliminary linguistic judgment before consulting reference labels; record actual source exposure.",
            "  2. Never force labels or fabricate diacritics, source evidence, licenses, or components.",
            "  3. Emit bayan-review-candidate/v2.2 (all loci, family/subtypes, full explicit/implicit components, exact selectors, concept glosses, context, uncertainty) + bayan-source-grounded-interpretation/v1 (zero English schema tags in Arabic prose).",
            "  4. Self-validate (scripts/compile_candidates.py, Draft 2020-12 schema, analysis_id alignment, Arabic prose scan) and save a checkpoint every <=25 targets.",
            f"Authorized Output Path: {s['output_path']}",
            "Required Files: candidates_v22.jsonl, sidecars_task_f.jsonl, source_research_ledger.jsonl, eligibility_recommendations.jsonl, checkpoint_25.json, validation_report.json, SHA256SUMS.sha256 (raw UTF-8).",
            "```",
            "",
        ])
    (args.out_dir / "executable_parallel_worker_prompts_r1.md").write_text("\n".join(p_lines), encoding="utf-8")

    launch_manifest = {
        "manifest_version": "bayan-launch-manifest-r1/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "STAGED_AWAITING_COORDINATOR_APPROVAL",
        "supersedes": "BAYAN-024A_original_10_prompts",
        "total_ceiling_targets": sum(s["ceiling_quota"] for s in SLOTS_R1),
        "authoritative_links": AUTHORITATIVE_LINKS,
        "slots": SLOTS_R1,
    }
    write_json(args.out_dir / "launch_manifest_r1.json", launch_manifest)

    # 6. README & continuation_checkpoint
    (args.out_dir / "README.md").write_text(
        "# BAYAN-024A-R1 — Coverage Matrix, Source Diversification and Controlled Growth Replanning\n\n"
        "- **Branch**: `staging/bayan-024a-r1` (from `staging/bayan-024a @ 309c661`)\n"
        "- **Baseline**: `BAYAN_internal_enriched_v0.9.0-rc1-r2` (`1,716` passages, `1,765` annotations, `1,460` primary loci)\n"
        "- **Status**: `STAGED_AWAITING_COORDINATOR_APPROVAL` (workers NOT launched; `024A` prior artifacts immutable; `023C` untouched)\n",
        encoding="utf-8",
    )
    write_json(
        args.out_dir / "continuation_checkpoint.json",
        {
            "assignment_id": "BAYAN-024A-R1",
            "status": "REPLANNING_STAGED_AWAITING_COORDINATOR_APPROVAL",
            "baseline_dataset_version": "BAYAN_internal_enriched_v0.9.0-rc1-r2",
            "total_ceiling_targets": sum(s["ceiling_quota"] for s in SLOTS_R1),
            "staged_pre_acquired_candidates": len(staged),
            "prior_200_audited": len(disp),
        },
    )
    print("Built all BAYAN-024A-R1 planning, ledger, protocol, and prompt deliverables.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
