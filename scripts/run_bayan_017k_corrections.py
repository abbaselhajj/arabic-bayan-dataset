#!/usr/bin/env python3
"""BAYAN-017K — Bounded Pilot Staging Corrections (v2).

Preserves all original BAYAN-017K deliverables and applies only the 9 bounded
staging corrections requested after coordinator review:
1. Verify and fix the 6 recovered scholarly poetry examples (POETIC_BAYT, ***
   hemistich split, original authorship; hold plt_tb_015 for Wikisource text
   corruption 'بجنان' vs authoritative 'لجناة').
2. Hold incomplete/corrupted boundary targets (plt_tb_009, plt_tb_017, plt_tb_021,
   plt_tb_023) without silently reconstructing missing text.
3. Reconcile Wikinews license_spdx from CC-BY-4.0 to CC-BY-2.5.
4. Recompute passage_id via bgrg-passage-id/v1 only where identity-bearing
   fields changed; preserve old-to-new mappings and re-screen against v0.8.0-rc1.
5. Preserve scholarly examples as discovery hypotheses (no specialist adjudication).
6. Strengthen Stage 1 blinding by withholding scholarly treatise provenance,
   stream_pool, and classification cues from blind inputs.
7. Stage individually readable UTF-8 text files (no ZIP unpacking required) for
   both blind groups, including protocols, schemas, lexicon, and compiler code.
8. Keep evidence reveal files in a separate directory outside Stage 1 folders.
9. Record the 11 documented Hindawi rights resolutions for cumulative integration.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path("/home/antigravity/abbaselhajj/arabic-bayan-dataset")
sys.path.insert(0, str(REPO_ROOT / "src"))

from bayan_dataset.identity import compute_passage_id  # noqa: E402
from bayan_dataset.projection import project_to_base  # noqa: E402

ORIG_OUT_DIR = Path("/home/antigravity/bayan017k_work/output/BAYAN-017K")
V2_OUT_DIR = Path("/home/antigravity/bayan017k_work/output/BAYAN-017K_v2")
V080_ZIP = Path("/home/antigravity/bayan017h_output/BAYAN-017H/BAYAN_internal_enriched_v0.8.0-rc1.zip")

# Verified poetic corrections from Dalail al-I'jaz / Diwans
POETIC_CORRECTIONS = {
    "plt_tb_001": {
        "text_display": "ثانيه في كبد السماء ولم يكن *** لاثنين ثان إذ هما في الغار",
        "original_author": "أبو تمام",
        "meter": "الكامل",
        "verification_note": "Verified in Dalail al-I'jaz (Wikisource revid=122105, L95); hemistich boundary after 'ولم يكن'.",
    },
    "plt_tb_002": {
        "text_display": "نحن ركب ملجن في زي ناس *** فوق طير لها شخوص الجمال",
        "original_author": "المتنبي",
        "meter": "الخفيف",
        "verification_note": "Verified in Dalail al-I'jaz (Wikisource revid=20131, L13); hemistich boundary after 'في زي ناس'.",
    },
    "plt_tb_003": {
        "text_display": "ولا تشك إلى خلق فتشمته *** شكوى الجريح إلى الغربان والرخم",
        "original_author": "المتنبي",
        "meter": "البسيط",
        "verification_note": "Verified in Dalail al-I'jaz (Wikisource revid=20131, L194) and Diwan al-Mutanabbi; hemistich boundary after 'فتشمته'.",
    },
    "plt_tb_014": {
        "text_display": "أبي عبر الفوارس يوم داج *** وعمي مالك وضع السهاما",
        "original_author": "حاجز بن عوف",
        "meter": "الوافر",
        "verification_note": "Verified in Dalail al-I'jaz (Wikisource revid=20129, L53); hemistich boundary after 'يوم داج'.",
    },
    "plt_tb_016": {
        "text_display": "نفس عصام سودت عصاما *** وعلمته الكر والإقداما",
        "original_author": "النابغة الذبياني",
        "meter": "الرجز",
        "verification_note": "Verified in Dalail al-I'jaz (Wikisource revid=20131, L201); hemistich boundary after 'سودت عصاما'.",
    },
}

HELD_REASONS = {
    "plt_tb_009": {
        "reason_code": "TRUNCATED_MID_SENTENCE_AND_JOURNAL_LICENSE_UNVERIFIED",
        "detail": "DOAJ 02c7a5a5f3314c1db1006721a1718cc0 abstract truncated mid-sentence at comma after 'منها،' (full sentence continues with 'وتم جمع البيانات... للعلوم الاجتماعية SPSS v22 للحصول على النتائج.'); DOAJ bibjson.license=None.",
    },
    "plt_tb_015": {
        "reason_code": "SOURCE_TEXT_CORRUPTION_IN_WIKISOURCE_EDITION",
        "detail": "Wikisource Dalail al-I'jaz (revid=20131, L36) reads 'بجنان الحسن' instead of authoritative Ibn al-Mu'tazz / printed Dalail reading 'لجناة الحسن'; held without silent reconstruction.",
    },
    "plt_tb_017": {
        "reason_code": "SOURCE_TEXT_TYPO_CORRUPTION",
        "detail": "Wikinews revid=250843 literally contains 'محمد ة بد الوهاب' (corrupted 'محمد عبد الوهاب'); held without silent reconstruction.",
    },
    "plt_tb_021": {
        "reason_code": "TRUNCATED_MID_SENTENCE_AND_JOURNAL_LICENSE_UNVERIFIED",
        "detail": "DOAJ 025fdb0cfa28443fad97c3284e422a36 abstract truncated mid-sentence at comma after 'ومصرف اشور الدولي،' (full sentence continues with 'وتم توزيع 50 استبيان...'); DOAJ bibjson.license=None.",
    },
    "plt_tb_023": {
        "reason_code": "TRUNCATED_MID_SENTENCE",
        "detail": "Wikinews revid=160799 sentence truncated at comma after 'هذا يكشف نفاقها\"،', omitting closing clause 'على حد زعمه.'.",
    },
}

INFRA_FILES = [
    "docs/task_f/INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md",
    "docs/task_f/example_level_source_research_contract.json",
    "docs/task_f/future_production_quality_gates.json",
    "docs/task_f/integrated_production_annotation_prompt.md",
    "docs/task_f/ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md",
    "docs/task_f/ADJUDICATION_AND_CONVERSION_APPENDIX.md",
    "docs/task_f/interpretation_sidecar_schema.json",
    "docs/annotation_compiler.md",
    "docs/schema/annotation_v21.schema.json",
    "docs/schema/passage_v21.schema.json",
    "lexicons/frozen_urfiyya_lexicon.json",
    "pyproject.toml",
    "scripts/compile_candidates.py",
    "src/bayan_dataset/__init__.py",
    "src/bayan_dataset/compiler.py",
    "src/bayan_dataset/identity.py",
    "src/bayan_dataset/projection.py",
    "src/bayan_dataset/schema.py",
    "src/bayan_dataset/store_validator.py",
]


def load_jsonl(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def load_v080_exclusions() -> tuple[set[str], set[str]]:
    excl_pids: set[str] = set()
    excl_texts: set[str] = set()
    with zipfile.ZipFile(V080_ZIP, "r") as z:
        for member in (
            "BAYAN_internal_enriched_v0.8.0-rc1/consolidated_primary_candidates.jsonl",
            "BAYAN_internal_enriched_v0.8.0-rc1/corrected_combined_evaluation_reservation.jsonl",
        ):
            if member in z.namelist():
                for line in z.open(member):
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    for k in ("passage_id", "source_passage_id", "original_passage_id"):
                        if obj.get(k):
                            excl_pids.add(obj[k])
                    for u in obj.get("units", []):
                        txt = u.get("text_display") or u.get("text_base") or ""
                        if txt:
                            excl_texts.add(project_to_base(txt)[0])
    return excl_pids, excl_texts


def main() -> None:
    if V2_OUT_DIR.exists():
        shutil.rmtree(V2_OUT_DIR)
    V2_OUT_DIR.mkdir(parents=True, exist_ok=True)

    orig_inv = {r["passage_id"]: r for r in load_jsonl(ORIG_OUT_DIR / "integrated_pilot_eligible_inventory.jsonl")}
    orig_man = load_jsonl(ORIG_OUT_DIR / "integrated_pilot_private_assignment_manifest.jsonl")
    excl_pids, excl_texts = load_v080_exclusions()

    retained_inv: list[dict] = []
    retained_man: list[dict] = []
    held_rows: list[dict] = []
    id_mappings: list[dict] = []

    group_a_blind: list[dict] = []
    group_b_blind: list[dict] = []
    group_a_reveal: list[dict] = []
    group_b_reveal: list[dict] = []

    seen_new_pids: set[str] = set()
    seen_new_texts: set[str] = set()

    for m in orig_man:
        pt_id = m["pilot_target_id"]
        old_pid = m["passage_id"]
        rec = json.loads(json.dumps(orig_inv[old_pid]))

        if pt_id in HELD_REASONS:
            held_rows.append({
                "pilot_target_id": pt_id,
                "old_passage_id": old_pid,
                "assigned_group": m["assigned_group"],
                "pilot_stream": rec["pilot_stream"],
                "text_register": rec["source"]["text_register"],
                "reason_code": HELD_REASONS[pt_id]["reason_code"],
                "detail": HELD_REASONS[pt_id]["detail"],
                "units": rec["units"],
                "source": rec["source"],
            })
            continue

        id_recomputed = False
        recompute_reason = None

        # 1. Poetic unit_kind + hemistich + authorship correction
        if pt_id in POETIC_CORRECTIONS:
            pc = POETIC_CORRECTIONS[pt_id]
            rec["units"] = [{
                "unit_id": "u_target",
                "unit_kind": "POETIC_BAYT",
                "text_display": pc["text_display"],
            }]
            rec["source"]["author_id"] = pc["original_author"]
            rec["source"]["poetic_meter"] = pc["meter"]
            rec["source"]["verification_note"] = pc["verification_note"]
            id_recomputed = True
            recompute_reason = "unit_kind_and_hemistich_boundary_corrected_to_POETIC_BAYT"

        # 3. Reconcile Wikinews CC-BY-2.5 vs CC-BY-4.0 SPDX contradiction
        if "Wikinews-CC-BY-2.5" in rec["source"].get("source_provenance", ""):
            rec["source"]["license_spdx"] = "CC-BY-2.5"
            rec["source"]["attribution_required"] = True

        # 4. Recompute passage_id ONLY where identity-bearing fields changed
        if id_recomputed:
            unit_pairs = [
                (u["unit_kind"], project_to_base(u["text_display"])[0])
                for u in rec["units"]
            ]
            new_pid = compute_passage_id(
                rec["source"]["doc_work_id"],
                rec["source"]["text_register"],
                unit_pairs,
            )
        else:
            new_pid = old_pid

        # Re-screen against v0.8.0-rc1, protected eval, and intra-pilot duplicates
        joined_base = " ".join(project_to_base(u["text_display"])[0] for u in rec["units"])
        assert new_pid not in excl_pids, f"Collision with v0.8.0-rc1/eval PID: {new_pid}"
        assert joined_base not in excl_texts, f"Text collision with v0.8.0-rc1/eval: {pt_id}"
        assert new_pid not in seen_new_pids, f"Duplicate pilot PID: {new_pid}"
        assert joined_base not in seen_new_texts, f"Duplicate pilot text: {pt_id}"
        seen_new_pids.add(new_pid)
        seen_new_texts.add(joined_base)

        rec["passage_id"] = new_pid
        rec["pilot_target_id"] = pt_id

        id_mappings.append({
            "pilot_target_id": pt_id,
            "old_passage_id": old_pid,
            "new_passage_id": new_pid,
            "recomputed": id_recomputed,
            "recompute_reason": recompute_reason,
            "v080_rc1_and_eval_overlap": False,
        })

        # Preserve complete metadata in private manifest & inventory
        m_v2 = json.loads(json.dumps(m))
        m_v2["old_passage_id"] = old_pid
        m_v2["passage_id"] = new_pid
        m_v2["license_spdx"] = rec["source"]["license_spdx"]
        m_v2["unit_kinds"] = [u["unit_kind"] for u in rec["units"]]
        retained_inv.append(rec)
        retained_man.append(m_v2)

        # 6. Strengthen Stage 1 blinding: withhold scholarly treatise provenance,
        # stream_pool, acquisition hypotheses, and classification cues.
        is_rare = rec["pilot_stream"] == "SOURCE_SUPPORTED_RARE"
        blind_source = {
            "text_register": rec["source"]["text_register"],
            "license_tier": rec["source"]["license_tier"],
            "license_spdx": rec["source"]["license_spdx"],
            "rights_verification_status": rec["rights_verification_status"],
            "attribution_required": rec["source"].get("attribution_required", False),
            "author_attribution": (
                POETIC_CORRECTIONS[pt_id]["original_author"]
                if pt_id in POETIC_CORRECTIONS
                else rec["source"].get("author_id")
            ),
            # Do NOT expose dalail_alijaz / shawahid / stream_pool / acquisition cues in Stage 1
            "provenance_blinding_note": (
                "Classical poetic verse (treatise provenance withheld during Stage 1 blind analysis)"
                if is_rare
                else rec["source"]["source_provenance"]
            ),
        }
        blind_rec = {
            "pilot_target_id": pt_id,
            "passage_id": new_pid,
            "target_unit_id": rec["target_unit_id"],
            "units": rec["units"],
            "text_register": rec["source"]["text_register"],
            "blinding_stage": "STAGE_1_INDEPENDENT_BLIND",
            "source_context": blind_source,
            "mandatory_track_b_contracts": [
                "INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md",
                "example_level_source_research_contract.json",
                "future_production_quality_gates.json",
                "integrated_production_annotation_prompt.md",
                "ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md",
            ],
        }

        # 5 & 8. Preserve scholarly examples as discovery hypotheses in separate reveal
        reveal_rec = {
            "pilot_target_id": pt_id,
            "old_passage_id": old_pid,
            "passage_id": new_pid,
            "pilot_stream": rec["pilot_stream"],
            "discovery_hypothesis_status": (
                "UNADJUDICATED_DISCOVERY_HYPOTHESIS"
                if is_rare
                else "NONE"
            ),
            "original_source_metadata": rec["source"],
            "scholarly_reveal": rec.get("scholarly_reveal"),
        }

        if m["assigned_group"] == "Group_A_Neon":
            group_a_blind.append(blind_rec)
            group_a_reveal.append(reveal_rec)
        else:
            group_b_blind.append(blind_rec)
            group_b_reveal.append(reveal_rec)

    # Write top-level v2 ledgers
    write_jsonl(V2_OUT_DIR / "held_pilot_targets.jsonl", held_rows)
    write_jsonl(V2_OUT_DIR / "passage_id_migration_mapping_v2.jsonl", id_mappings)
    write_jsonl(V2_OUT_DIR / "integrated_pilot_eligible_inventory_v2.jsonl", retained_inv)
    write_jsonl(V2_OUT_DIR / "integrated_pilot_private_assignment_manifest_v2.jsonl", retained_man)

    # 7. Individually readable UTF-8 Stage 1 blind folders (NO reveal files inside!)
    for folder_name, blind_rows, jsonl_name, group_label in [
        ("group_a_neon_blind", group_a_blind, "pilot_group_a_blind_v2.jsonl", "Group A (Neon)"),
        ("group_b_sol_blind", group_b_blind, "pilot_group_b_blind_v2.jsonl", "Group B (Sol)"),
    ]:
        gdir = V2_OUT_DIR / folder_name
        gdir.mkdir(parents=True, exist_ok=True)
        write_jsonl(gdir / jsonl_name, blind_rows)
        for rel in INFRA_FILES:
            src_f = REPO_ROOT / rel
            dst_f = gdir / Path(rel).name
            dst_f.write_bytes(src_f.read_bytes())
        (gdir / "README_STAGE1_BLIND.md").write_text(
            f"# BAYAN-017K Track B Pilot — Stage 1 Blind Package ({group_label}, v2)\n\n"
            f"- **Targets**: {len(blind_rows)} verified UTF-8 targets in `{jsonl_name}`\n"
            "- **Format**: Individually readable UTF-8 files (no ZIP extraction required).\n"
            "- **Stage 1 Blinding**: Scholarly treatise provenance, `stream_pool`, and discovery hypotheses are withheld until Phase 1 independent analysis and Phase 2 source research are locked.\n"
            "- **Evidence Reveal**: Stored separately outside this Stage 1 folder.\n",
            encoding="utf-8",
        )

    # 8. Separate evidence reveal folder
    rev_dir = V2_OUT_DIR / "evidence_reveal_separate"
    rev_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(rev_dir / "pilot_group_a_evidence_reveal_v2.jsonl", group_a_reveal)
    write_jsonl(rev_dir / "pilot_group_b_evidence_reveal_v2.jsonl", group_b_reveal)

    # 9. Record the 11 documented Hindawi rights resolutions for cumulative integration
    sr_results = load_jsonl(ORIG_OUT_DIR / "wave001_source_rights_resolution_results.jsonl")
    ev_by_id = {
        e["enrichment_target_id"]: e
        for e in load_jsonl(ORIG_OUT_DIR / "documentary_evidence_ledger.jsonl")
        if e.get("enrichment_target_id")
    }
    hindawi_records = []
    for r in sr_results:
        if r["resolution_status"] == "COMMERCIAL_ELIGIBILITY_INDEPENDENTLY_ESTABLISHED":
            eid = r["enrichment_target_id"]
            ev = ev_by_id.get(eid, {})
            hindawi_records.append({
                "enrichment_target_id": eid,
                "candidate_id": r["candidate_id"],
                "source_work": "جواهر البلاغة في المعاني والبيان والبديع (أحمد الهاشمي)",
                "edition": "مؤسسة هنداوي (2019), 85925824.pdf",
                "edition_rights_statement_p4": "صدر هذا الكتاب عام ١٩٠٥. صدرت هذه النسخة عن مؤسسة هنداوي عام ٢٠١٩. جميع حقوق النشر الخاصة بتصميم هذا الكتاب وتصميم الغلاف مُرَخَّصة بموجب رخصة المشاع الإبداعي: نَسْبُ المُصنَّف، الإصدار ٤٫٠. جميع حقوق النشر الخاصة بنص العمل الأصلي خاضعة للملكية العامة.",
                "edition_license_spdx": "Public-Domain (text) / CC-BY-4.0 (Hindawi 2019 design)",
                "resolved_license_tier": "COMMERCIAL_CORE",
                "resolution_status": r["resolution_status"],
                "documentary_locator": ev.get("locator") or ev.get("pdf_pages") or r.get("summary"),
                "edition_evidence_reusable": True,
                "target_specific_verification_required": True,
                "integration_note": "Edition-level documentary evidence may be reused across Jawāhir al-Balāgha targets, but target-specific PDF page and exact wording verification remains mandatory before clearing any additional target.",
            })
    write_jsonl(V2_OUT_DIR / "hindawi_jawahir_rights_resolutions_record.jsonl", hindawi_records)

    stream_counts: dict[str, int] = {}
    register_counts: dict[str, int] = {}
    for r in retained_inv:
        stream_counts[r["pilot_stream"]] = stream_counts.get(r["pilot_stream"], 0) + 1
        reg = r["source"]["text_register"]
        register_counts[reg] = register_counts.get(reg, 0) + 1

    val_report = {
        "assignment_id": "BAYAN-017K",
        "version": "v2_bounded_corrections",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "retained_targets": len(retained_inv),
        "held_targets": len(held_rows),
        "held_target_ids": [h["pilot_target_id"] for h in held_rows],
        "group_a_neon_count": len(group_a_blind),
        "group_b_sol_count": len(group_b_blind),
        "stream_counts": stream_counts,
        "register_counts": register_counts,
        "recomputed_passage_ids": sum(1 for m in id_mappings if m["recomputed"]),
        "overlap_with_v080_rc1_or_eval": 0,
        "wikinews_spdx_reconciled_to_cc_by_2_5": sum(
            1 for r in retained_inv if r["source"]["license_spdx"] == "CC-BY-2.5"
        ),
        "hindawi_rights_resolutions_recorded": len(hindawi_records),
        "stage1_blinding_strengthened": True,
        "zip_free_utf8_folders_created": True,
        "evidence_reveal_separated": True,
    }
    (V2_OUT_DIR / "integrated_pilot_validation_report_v2.json").write_text(
        json.dumps(val_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    (V2_OUT_DIR / "integrated_pilot_cross_review_plan_v2.md").write_text(
        "# BAYAN-017K Track B Integrated Pilot (v2) — Cross-Review & Blinding Plan\n\n"
        f"- **Retained Targets**: {len(retained_inv)} (`Group A Neon`: {len(group_a_blind)}, `Group B Sol`: {len(group_b_blind)})\n"
        f"- **Held Targets**: {len(held_rows)} (`{', '.join(h['pilot_target_id'] for h in held_rows)}` — held for truncation/source-text corruption without silent reconstruction)\n"
        "- **Stage 1 Blinding**: `group_a_neon_blind/` and `group_b_sol_blind/` contain only individually readable UTF-8 files with treatise provenance, `stream_pool`, and discovery hypotheses withheld.\n"
        "- **Evidence Reveal Gate**: `evidence_reveal_separate/` is strictly excluded from Stage 1 folders and unlocked only after Phase 1 & Phase 2 completion.\n",
        encoding="utf-8",
    )

    print(json.dumps(val_report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
