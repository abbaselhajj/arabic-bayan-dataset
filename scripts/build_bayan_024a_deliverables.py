#!/usr/bin/env python3
"""BAYAN-024A: Build Source & Acquisition Plan, Reservation Ledger, and Executable Parallel Prompts."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Dict, List

SCRATCH_DEFAULT = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/6e446139-1a7d-4e77-806a-eacc0640b45b/scratch"
)
OUT_DIR_DEFAULT = SCRATCH_DEFAULT / "output" / "BAYAN-024A"

AUTHORITATIVE_LINKS = {
    "repository": "https://github.com/abbaselhajj/arabic-bayan-dataset",
    "base_commit": "30b6556cd5b5bfc44e17390f9a8b684e8b6a13a4",
    "current_complete_dataset": "https://drive.google.com/file/d/1z93NkyLJukDRlK5Gf_96SYGELmmyYsIT/view",
    "current_complete_dataset_sha256": "e6404e4ed3668e639db8d46ee1403c03033f54670ec60df9a08240af7d2a60d8",
    "integration_and_eligibility_records": "https://drive.google.com/drive/folders/194R5cW1pFzF2WiOu6S4J4_gpcJBUqh_o",
    "integrated_production_architecture": "https://drive.google.com/drive/folders/1EcBYKNgVMi7ZG-k69YaCm5sZ8KkkuAQO",
    "shared_annotation_references": "https://drive.google.com/drive/folders/1RQzoVIBqpc6Wb90H_bGh2O2uun3LCBDQ",
    "parent_campaign_folder": "https://drive.google.com/drive/folders/1CZaIhZRZvoqVTlWafAEOgVZwzyFVT-kt",
    "bayan_024a_staging_folder": "https://drive.google.com/drive/folders/1DR6C0m2Lgvqs0Jl8sc5LfIfQqh4UjDPd",
}

ASSIGNMENTS: List[Dict[str, Any]] = [
    {
        "assignment_id": "BAYAN-024B-W01",
        "title": "Natural Prevalence — MSA Literary Prose (Pre-1920 Public Domain)",
        "mode": "PRE_ACQUIRED_CANDIDATES",
        "target_count": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "target_registers": ["MSA_LITERARY"],
        "priority_focus": "Natural prevalence in MSA_LITERARY (addressing 10-example severe register gap); do NOT force figurative labels.",
        "allowed_sources": ["Wikisource pre-1920 PD-old-100: النظرات، العبرات، حديث عيسى بن هشام"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Arabic Rhetorical Annotator (Pro / Model Family A)",
        "adjudicator_role": "Independent Cross-Adjudicator (Pro / Model Family B, disjoint from Stage 1)",
        "output_location": "BAYAN-024B/BAYAN-024B-W01/",
    },
    {
        "assignment_id": "BAYAN-024B-W02",
        "title": "Natural Prevalence — MSA Journalistic Prose",
        "mode": "PRE_ACQUIRED_CANDIDATES",
        "target_count": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "target_registers": ["MSA_JOURNALISTIC"],
        "priority_focus": "Natural prevalence in MSA_JOURNALISTIC (addressing 38-example severe register gap); preserve natural literal/figurative ratio.",
        "allowed_sources": ["Arabic Wikinews (CC-BY-2.5)", "Wikisource مجلة المقتبس (PD-old-100)"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Arabic Rhetorical Annotator (Pro / Model Family B)",
        "adjudicator_role": "Independent Cross-Adjudicator (Pro / Model Family A, disjoint from Stage 1)",
        "output_location": "BAYAN-024B/BAYAN-024B-W02/",
    },
    {
        "assignment_id": "BAYAN-024B-W03",
        "title": "Natural Prevalence — Classical Prose",
        "mode": "PRE_ACQUIRED_CANDIDATES",
        "target_count": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "target_registers": ["CLASSICAL_PROSE"],
        "priority_focus": "Natural prevalence in CLASSICAL_PROSE from unannotated pre-1920 works; full cotext & lexical verification.",
        "allowed_sources": ["Wikisource pre-1920 PD-old-100: البيان والتبيين، الأمالي (القالي)"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Arabic Rhetorical Annotator (Pro / Model Family A)",
        "adjudicator_role": "Independent Cross-Adjudicator (Pro / Model Family B, disjoint from Stage 1)",
        "output_location": "BAYAN-024B/BAYAN-024B-W03/",
    },
    {
        "assignment_id": "BAYAN-024B-W04",
        "title": "Natural Prevalence — Classical Poetry (Vocalized Editions)",
        "mode": "BOUNDED_SCHOLARLY_DISCOVERY",
        "target_count": 50,
        "stream_pool": "NATURAL_PREVALENCE_BENCHMARK",
        "target_registers": ["CLASSICAL_POETRY"],
        "priority_focus": "Natural prevalence in CLASSICAL_POETRY using authentic vocalized public-domain diwans with multi-bayt cotext (u_prev, u_next); do NOT force figurative labels or artificially balance subtypes.",
        "allowed_sources": ["Verified vocalized public-domain classical diwans (ديوان المتنبي، ديوان البحتري، ديوان أبي تمام، المعلقات، شرح ديوان الحماسة)"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Arabic Rhetorical Annotator (Pro / Model Family B)",
        "adjudicator_role": "Independent Cross-Adjudicator (Pro / Model Family A, disjoint from Stage 1)",
        "output_location": "BAYAN-024B/BAYAN-024B-W04/",
    },
    {
        "assignment_id": "BAYAN-024B-W05",
        "title": "Hard Negatives, Conventional Expressions & Non-Bayān Controls",
        "mode": "PRE_ACQUIRED_CANDIDATES",
        "target_count": 50,
        "stream_pool": "HARD_NEGATIVE_AND_DIAGNOSTIC",
        "target_registers": ["MSA_JOURNALISTIC", "MSA_LITERARY", "CLASSICAL_PROSE", "CLASSICAL_POETRY"],
        "priority_focus": "Literal/hard-negative stream (dead/frozen metaphors, literal idafa, literal comparison, Ilm al-Maani/al-Badi non-Bayan traps).",
        "allowed_sources": ["Arabic Wikinews (CC-BY-2.5)", "Wikisource pre-1920 PD-old-100"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Arabic Rhetorical Annotator (Pro / Model Family A)",
        "adjudicator_role": "Independent Cross-Adjudicator (Pro / Model Family B, disjoint from Stage 1)",
        "output_location": "BAYAN-024B/BAYAN-024B-W05/",
    },
    {
        "assignment_id": "BAYAN-024B-W06",
        "title": "Bounded Scholarly Discovery — Majāz Mursal Priority Subtypes",
        "mode": "BOUNDED_SCHOLARLY_DISCOVERY",
        "target_count": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "target_registers": ["CLASSICAL_PROSE", "CLASSICAL_POETRY", "QURAN_IMLAI_STANDARD", "HADITH"],
        "priority_focus": "MAJAZ_MURSAL underrepresented relations: KULLIYYA (5), ITIBAR_MA_KANA (7), HALLIYYA (9), ITIBAR_MA_YAKUNU (9), MUSABBABIYYA (16), MUJAWARA (16). Include >=10 literal/boundary controls.",
        "allowed_sources": ["Verified public-domain classical Balagha treatises (الإيضاح للقزويني، أسرار البلاغة، دلائل الإعجاز، الطراز) + primary diwans/Quran/Hadith editions"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Classical Balagha Specialist (Pro / Model Family B)",
        "adjudicator_role": "100% Cross-Adjudication (Pro / Model Family A, mandatory for MAJAZ_MURSAL)",
        "output_location": "BAYAN-024B/BAYAN-024B-W06/",
    },
    {
        "assignment_id": "BAYAN-024B-W07",
        "title": "Bounded Scholarly Discovery — Majāz ʿAqlī Priority Subtypes",
        "mode": "BOUNDED_SCHOLARLY_DISCOVERY",
        "target_count": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "target_registers": ["CLASSICAL_POETRY", "CLASSICAL_PROSE", "QURAN_IMLAI_STANDARD", "HADITH"],
        "priority_focus": "MAJAZ_AQLI underrepresented isnad_alaqa: FAILIYYA (3), MAFULIYYA (9), MASDARIYYA (15), ZAMANIYYA (26), MAKANIYYA (27). Include >=10 literal-isnad boundary controls.",
        "allowed_sources": ["Verified public-domain classical Balagha treatises & shuruh al-diwans (دلائل الإعجاز، الإيضاح، شروح المتنبي/أبي تمام)"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Classical Balagha Specialist (Pro / Model Family A)",
        "adjudicator_role": "100% Cross-Adjudication (Pro / Model Family B, mandatory for MAJAZ_AQLI)",
        "output_location": "BAYAN-024B/BAYAN-024B-W07/",
    },
    {
        "assignment_id": "BAYAN-024B-W08",
        "title": "Bounded Scholarly Discovery — Kināya (Nisba, Mawṣūf, Baʿīda/Talwīḥ)",
        "mode": "BOUNDED_SCHOLARLY_DISCOVERY",
        "target_count": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "target_registers": ["CLASSICAL_POETRY", "CLASSICAL_PROSE", "MSA_LITERARY"],
        "priority_focus": "KINAYA underrepresented configurations: NISBA (16, both AFFIRM_ATTRIBUTION & NEGATE_ATTRIBUTION + v2.2 relational_predicate), MAWSUF (63), BAIDA_TALWIH (61), and COVERT_PRONOUN anchors.",
        "allowed_sources": ["Verified public-domain classical diwans, al-Kamil (al-Mubarrad), al-Aghani, classical Balagha treatises"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Classical Balagha Specialist (Pro / Model Family B)",
        "adjudicator_role": "100% Cross-Adjudication (Pro / Model Family A for KINAYA.NISBA & BAIDA_TALWIH)",
        "output_location": "BAYAN-024B/BAYAN-024B-W08/",
    },
    {
        "assignment_id": "BAYAN-024B-W09",
        "title": "Bounded Scholarly Discovery — Rare Tashbīh, Rare Istiʿāra & Nested/v2.2 Loci",
        "mode": "BOUNDED_SCHOLARLY_DISCOVERY",
        "target_count": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "target_registers": ["CLASSICAL_POETRY", "CLASSICAL_PROSE", "MSA_LITERARY"],
        "priority_focus": "TASHBIH: MAQLUB (9), DIMNI (13), TASWIYA (3), MALFUF (5), MAFRUQ (12), MUAKKAD_MUFASSAL (11), adat_pos=FIL (8), baligh_syntax=HAL_WA_SAHIBUHA (11). ISTIARA: HARF_TABAIYYA (8), MUJARRADA (10), MUTLAQA_BI_TARSHIH_WA_TAJRID (6), TAMTHILIYYA with HALIYYA_MAQAMIYYA (3) / CROSS_UNIT_COTEXT (2), plus nested_locus_id (0).",
        "allowed_sources": ["Verified public-domain classical Balagha & adab treatises, vocalized diwans"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Senior BGRG v2.2 Specialist (Pro / Model Family A)",
        "adjudicator_role": "100% Cross-Adjudication (Pro / Model Family B, mandatory for rare subtypes & nested loci)",
        "output_location": "BAYAN-024B/BAYAN-024B-W09/",
    },
    {
        "assignment_id": "BAYAN-024B-W10",
        "title": "Bounded Scholarly Discovery — Ḥadīth & Qurʾānic Register + ʿUrfiyya/Sharʿiyya & Literal Boundary",
        "mode": "BOUNDED_SCHOLARLY_DISCOVERY",
        "target_count": 50,
        "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
        "target_registers": ["HADITH", "QURAN_IMLAI_STANDARD"],
        "priority_focus": "Address severe HADITH gap (3) with verified vocalized Sahih/Musnad texts + QURAN_IMLAI_STANDARD (125) rare Bayan & URFIYYA_SHARIYYA qarina (1), plus 15 literal/non-Bayan boundary controls.",
        "allowed_sources": ["Verified vocalized Tanzil/Uthmani-to-Imlai Quranic corpus; verified vocalized Hadith editions (Sahih al-Bukhari, Sahih Muslim, Sunan) with exact book/hadith locators"],
        "license_tier": "COMMERCIAL_CORE",
        "primary_worker_role": "Quran/Hadith & Balagha Specialist (Pro / Model Family B)",
        "adjudicator_role": "100% Cross-Adjudication (Pro / Model Family A)",
        "output_location": "BAYAN-024B/BAYAN-024B-W10/",
    },
]


def build_prompt_markdown(bayan_024a_folder_url: str) -> str:
    lines = [
        "# BAYAN-024A — Executable Parallel Worker Prompts (BAYAN-024B Growth Campaign)",
        "",
        "These 10 self-contained ~50-target parallel assignments operationalize the **500-target Track B Integrated Source-Grounded Production** campaign under **BGRG v2.2** (`bayan-review-candidate/v2.2` -> `schema_version=\"2.2.0\"`) and **Task F** (`bayan-source-grounded-interpretation/v1`).",
        "",
        "## Authoritative References & Governance",
        f"- **Repository (`staging/bayan-024a` from `consolidation/bayan-023a` @ `30b6556`)**: {AUTHORITATIVE_LINKS['repository']}",
        f"- **Current Complete Dataset (`v0.9.0-rc1-r1`)**: {AUTHORITATIVE_LINKS['current_complete_dataset']} (`SHA-256: {AUTHORITATIVE_LINKS['current_complete_dataset_sha256']}`)",
        f"- **Integration & Eligibility Records**: {AUTHORITATIVE_LINKS['integration_and_eligibility_records']}",
        f"- **Integrated Production Architecture & Protocols**: {AUTHORITATIVE_LINKS['integrated_production_architecture']}",
        f"- **Shared Annotation References**: {AUTHORITATIVE_LINKS['shared_annotation_references']}",
        f"- **BAYAN-024A Staging Folder (Exclusion Inventory, Novel Candidates, Reservation Ledger)**: {bayan_024a_folder_url}",
        "",
        "## Universal Mandatory Rules (All 10 Workers)",
        "1. **Strict Novelty & Exclusion Screening**: Screen every passage and unit against `exclusion_inventory_text_only.jsonl` (`passage_id`, `norm_ar_sha256`, `leakage_group_id`) AND `reservation_ledger.jsonl` before annotation. Never re-acquire any excluded or another worker's reserved item.",
        "2. **No Forced Subtype Labels / No Retrospective Enrichment**: Never force a rhetorical label onto a passage. Every accepted record MUST complete BGRG v2.2 structural encoding + Task F Arabic sidecar + example-level source research **in one pass**.",
        "3. **Blinded Phase 1 -> Phase 2 Source Research -> Phase 3 Integrated Encoding -> Phase 4 Deterministic Self-Check**:",
        "   - Phase 1: Analyze `units[].text_display` and verified cotext (`u_prev`, `u_next`) *before* viewing any rhetorical chapter headings or scholarly labels.",
        "   - Phase 2: Execute documented searches (`search_activity[]`, `evidence_provenance[]`) per `docs/task_f/example_level_source_research_contract.json`. Prefer authentic vocalized editions where available; missing diacritics alone must NOT block otherwise valid examples.",
        "   - Phase 3: Emit `bayan-review-candidate/v2.2` + `bayan-source-grounded-interpretation/v1` with all justified loci, complete explicit (`SURFACE`) and implicit (`ELIDED_CONCEPT`, `COVERT_PRONOUN`, `NOT_APPLICABLE`) components, exact normalized selectors, full conceptual glosses, defensible alternatives/uncertainty, task-specific eligibility recommendations, and **zero English schema tags** in Arabic prose (`docs/task_f/ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md`). Preserve full expressions without artificial ellipses/abbreviations.",
        "   - Phase 4: Validate with `scripts/compile_candidates.py` (internal silver policy), Draft 2020-12 schema for Task F sidecars, `analysis_id == f\"{locus_id}_a{rank}\"` alignment, and Arabic prose schema-tag scan.",
        "4. **No Direct Canonical Admission**: Upload outputs to your assigned `BAYAN-024B/<ASSIGNMENT_ID>/` subfolder with `SHA256SUMS.sha256`; never modify `v0.9.0-rc1-r1` or merge into `main`.",
        "",
        "---",
        "",
    ]

    for a in ASSIGNMENTS:
        lines.extend([
            f"## {a['assignment_id']} — {a['title']}",
            f"- **Mode**: `{a['mode']}` | **Target Count**: `{a['target_count']}` | **Stream Pool**: `{a['stream_pool']}`",
            f"- **Target Registers**: {', '.join(f'`{r}`' for r in a['target_registers'])}",
            f"- **License Tier**: `{a['license_tier']}`",
            f"- **Primary Worker Role**: {a['primary_worker_role']}",
            f"- **Adjudicator / QA Role**: {a['adjudicator_role']}",
            f"- **Output Location**: `{a['output_location']}` (under `{AUTHORITATIVE_LINKS['parent_campaign_folder']}`)",
            "",
            "### Executable Prompt",
            "```text",
            f"You are assigned {a['assignment_id']} ({a['title']}) under BAYAN-024B Track B Integrated Production.",
            f"Role: {a['primary_worker_role']}.",
            f"Scope: Annotate {a['target_count']} genuinely novel, source-verified Arabic targets in stream_pool={a['stream_pool']} (license_tier={a['license_tier']}).",
            f"Register(s): {', '.join(a['target_registers'])}.",
            f"Linguistic Priority: {a['priority_focus']}",
            f"Allowed Sources: {'; '.join(a['allowed_sources'])}.",
            (
                f"Input Source: Filter novel_source_verified_candidates.jsonl where reserved_assignment_id == '{a['assignment_id']}'."
                if a["mode"] == "PRE_ACQUIRED_CANDIDATES"
                else f"Discovery Mandate: Select {a['target_count']} authentic, vocalized-preferred passages matching your scope from verified public-domain/permissive editions, preserving exact wording, neighboring cotext (u_prev/u_next), author, work, edition, locators, and usage rights, and screen every item against exclusion_inventory_text_only.jsonl and reservation_ledger.jsonl."
            ),
            "Protocol: Follow docs/task_f/integrated_production_annotation_prompt.md and docs/bayan_017n/versioned_architecture_specification.md (BGRG v2.2, input_schema_version='bayan-review-candidate/v2.2').",
            "Deliverables to upload to " + a["output_location"] + ":",
            "  1. candidates_v22.jsonl (complete BGRG v2.2 records)",
            "  2. sidecars_task_f.jsonl (complete Task F bayan-source-grounded-interpretation/v1 sidecars)",
            "  3. source_research_ledger.jsonl (verified citations, locators, license_spdx, vocalization status)",
            "  4. eligibility_recommendations.jsonl (task-specific eligibility flags + internal silver self-audit)",
            "  5. validation_report.json & SHA256SUMS.sha256",
            "Do NOT admit records into the canonical dataset or modify main.",
            "```",
            "",
        ])

    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR_DEFAULT)
    ap.add_argument("--bayan-024a-folder-url", type=str, default=AUTHORITATIVE_LINKS["bayan_024a_staging_folder"])
    args = ap.parse_args()

    cands_path = args.out_dir / "novel_source_verified_candidates.jsonl"
    cands = [json.loads(ln) for ln in cands_path.read_text("utf-8").splitlines() if ln.strip()]

    # Build reservation ledger
    reservations: List[Dict[str, Any]] = []
    for c in cands:
        reservations.append({
            "reservation_version": "bayan-reservation-ledger/v1",
            "reservation_type": "EXACT_CANDIDATE_LOCK",
            "assignment_id": c["reserved_assignment_id"],
            "candidate_input_id": c["candidate_input_id"],
            "passage_id": c["passage_id"],
            "target_unit_id": c["target_unit_id"],
            "doc_work_id": c["doc_work_id"],
            "stream_pool": c["stream_pool"],
            "text_register": c["text_register"],
            "status": "RESERVED_FOR_TRACK_B_PRODUCTION",
        })
    for a in ASSIGNMENTS:
        if a["mode"] == "BOUNDED_SCHOLARLY_DISCOVERY":
            reservations.append({
                "reservation_version": "bayan-reservation-ledger/v1",
                "reservation_type": "BOUNDED_DISCOVERY_SCOPE_LOCK",
                "assignment_id": a["assignment_id"],
                "target_quota": a["target_count"],
                "stream_pool": a["stream_pool"],
                "target_registers": a["target_registers"],
                "priority_focus": a["priority_focus"],
                "status": "RESERVED_SCOPE_OPEN_FOR_DISCOVERY",
            })

    (args.out_dir / "reservation_ledger.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in reservations),
        encoding="utf-8",
    )
    res_summary = {
        "ledger_version": "bayan-reservation-ledger/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_reservation_entries": len(reservations),
        "exact_candidate_locks": sum(1 for r in reservations if r["reservation_type"] == "EXACT_CANDIDATE_LOCK"),
        "bounded_discovery_scope_locks": sum(1 for r in reservations if r["reservation_type"] == "BOUNDED_DISCOVERY_SCOPE_LOCK"),
        "total_targeted_examples": sum(a["target_count"] for a in ASSIGNMENTS),
        "assignments_count": len(ASSIGNMENTS),
    }
    (args.out_dir / "reservation_ledger_summary.json").write_text(
        json.dumps(res_summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Source and acquisition plan
    plan = {
        "plan_version": "bayan-source-acquisition-plan/v1",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target_campaign": "BAYAN-024B",
        "total_target_examples": 500,
        "target_corpus_milestone": "Expansion from 1,765 canonical annotations toward >=5,000 distinct high-quality annotated examples",
        "authoritative_links": AUTHORITATIVE_LINKS,
        "architecture": "BGRG v2.2 (bayan-review-candidate/v2.2) + Task F (bayan-source-grounded-interpretation/v1) + internal silver policy",
        "stream_allocation": {
            "NATURAL_PREVALENCE_BENCHMARK": 200,
            "HARD_NEGATIVE_AND_DIAGNOSTIC": 50,
            "CANONICAL_SHAWAAHID_TRAIN_ONLY": 250,
        },
        "assignments": ASSIGNMENTS,
    }
    (args.out_dir / "source_and_acquisition_plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    plan_md = [
        "# BAYAN-024A Source and Acquisition Plan (500-Target Growth Campaign)",
        "",
        f"**Generated UTC:** `{plan['generated_utc']}`  ",
        "**Target Campaign:** `BAYAN-024B` (10 parallel ~50-target assignments = **500** genuinely novel examples)  ",
        "**Architecture:** BGRG v2.2 (`bayan-review-candidate/v2.2`) + Task F (`bayan-source-grounded-interpretation/v1`) + Internal Silver Policy",
        "",
        "## 1. Strategic Allocation",
        "- **`NATURAL_PREVALENCE_BENCHMARK` (200 targets, W01–W04):** Pre-acquired, source-verified, zero-label candidates from `COMMERCIAL_CORE` public-domain & CC-BY-2.5 sources targeting underrepresented registers (`MSA_LITERARY`, `MSA_JOURNALISTIC`, `CLASSICAL_PROSE`, `CLASSICAL_POETRY`). Never artificially balanced.",
        "- **`HARD_NEGATIVE_AND_DIAGNOSTIC` (50 targets, W05):** Pre-acquired, source-verified candidates across modern & classical registers for literal/conventionalized/non-Bayān boundary controls.",
        "- **`CANONICAL_SHAWAAHID_TRAIN_ONLY` (250 targets, W06–W10):** Bounded scholarly discovery assignments where automatic scraping is inappropriate, targeting critical family/subtype/register gaps (`MAJAZ_MURSAL`, `MAJAZ_AQLI`, `KINAYA.NISBA`, rare `TASHBIH`/`ISTIARA`, `nested_locus_id`, `HADITH`, `QURAN_IMLAI_STANDARD`, `URFIYYA_SHARIYYA`).",
        "",
        "## 2. Assignment Table",
        "| ID | Stream Pool | Mode | Targets | Primary Focus |",
        "|---|---|---|---:|---|",
    ]
    for a in ASSIGNMENTS:
        plan_md.append(
            f"| `{a['assignment_id']}` | `{a['stream_pool']}` | `{a['mode']}` | {a['target_count']} | {a['priority_focus']} |"
        )
    (args.out_dir / "source_and_acquisition_plan.md").write_text("\n".join(plan_md) + "\n", encoding="utf-8")

    # Executable parallel prompts
    prompts_md = build_prompt_markdown(args.bayan_024a_folder_url)
    (args.out_dir / "executable_parallel_worker_prompts.md").write_text(prompts_md, encoding="utf-8")
    (args.out_dir / "worker_assignments_manifest.json").write_text(
        json.dumps({"assignments": ASSIGNMENTS, "authoritative_links": AUTHORITATIVE_LINKS}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print("Built reservation ledger, source & acquisition plan, and executable parallel prompts.")
    print(json.dumps(res_summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
