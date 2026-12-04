# BAYAN Corpus-Wide Enrichment Roadmap (BAYAN-017H)

## 1. Corpus Accounting Baseline (Verified)
- **Frozen v0.7.1 Total Primary Inventory**: **1,684** primary candidates (`consolidated_primary_candidates.jsonl`), plus **50** separate `independent_evaluation_candidates.jsonl`.
- **Protection Partition**:
  - `ORDINARY_ENRICHMENT_STREAM`: **1,394** targets.
  - `EVALUATION_MAINTENANCE_STREAM`: **290** protected evaluation targets (`dev` + `test_provisional` + `frozen_holdout_registry` + `dev_expansion_reservation`), strictly isolated from enrichment training packages.
- **Wave Progress**:
  - **Wave 001 (BAYAN-017B–017G)**: **100** ordinary targets processed (**68** cleanly integrated into `v0.8.0-rc1`, **32** held/diagnostic-only/unresolved/schema-limited with **14** specialist follow-up packages + **13** terminology-only polishes + **13** rights/provenance holds across **45** unique union targets).
  - **Wave 002 (Staged in BAYAN-017H)**: **100** distinct ordinary targets staged (Neon: 50 in two 25-target batches; Sol: 50 in two 25-target batches), excluding all Wave 001 targets and all 290 protected evaluation targets.
  - **Remaining Ordinary Queue (Post-Wave 002)**: **1,194** ordinary targets.

## 2. Multi-Wave Execution Schedule (Waves 002–014)
- **Wave Size**: ~100 targets per wave (two 25-target batches each for Neon and Sol), yielding ~12 subsequent waves (`Wave 002` through `Wave 013` of 100 targets + `Wave 014` tail of 94 targets = 1,294 remaining ordinary targets).
- **Wave 001 Closure (Parallel Track)**:
  - Resolve `wave001_followup_sol.jsonl` and `wave001_followup_neon.jsonl` (including `enr_w001_015` human observation and `017F` recovered-format conversions).
  - Clear `source_rights_resolution_queue.jsonl` (11 Hindawi editorial clearance verifications + `enr_w001_043` publisher verification + `enr_w001_097` source witness truncation).
  - Address the 6 genuine schema limitations (`enr_w001_005, 052, 071, 077, 087, 095`) under a separate controlled schema RFC (`v2.2`).

## 3. Permanent Two-Track Governance (Track A vs Track B)
- **Track A — Existing Corpus Retrospective Enrichment (`Waves 001–014`)**: Temporary recovery and quality-improvement workflow restricted strictly to the existing **1,684** `v0.7.1` primary candidates (`1,394` ordinary + `290` isolated evaluation maintenance).
- **Track B — Future Examples Integrated Source-Grounded Production**: Governed by `docs/task_f/INTEGRATED_SOURCE_GROUNDED_PRODUCTION_PROTOCOL.md`, `docs/task_f/example_level_source_research_contract.json`, `docs/task_f/future_production_quality_gates.json`, and `docs/task_f/integrated_production_annotation_prompt.md`. Newly acquired examples MUST complete source research, BGRG v2.1-Core encoding, Task F interpretation, and deterministic validation during initial production—never deferred to a retrospective enrichment wave.

All enrichment and future production waves enforce:
1. **Strict Stage 1 Blinding**: No historical labels, scholarly chapter headings, or prior adjudications in Stage 1 inputs; rhetorical keywords in provenance strings are redacted until Stage 2.
2. **Mandatory Example-Level Source Research**: Every target has documented searches (`search_activity[]`) and separated evidence tiers (`evidence_provenance[]`) per `example_level_source_research_contract.json`.
3. **Integrated BGRG + Task F Output**: Every record delivers both `bayan-review-candidate/v1` and `bayan-source-grounded-interpretation/v1` with `analysis_id = <locus_id>_a<rank>`.
4. **Mandatory Arabic Terminology Standard**: Zero English schema identifiers inside Arabic prose; family-specific rhetorical mechanisms (`استعار` vs `شبّه`, `أسند` vs `أطلق`, `كنّى` + اللزوم, literal-negative terminology).
5. **Deterministic Quality Gates**: Automated validation via `bayan_dataset.compiler`, `interpretation_sidecar_schema.json`, terminology & alignment auditors, and cumulative snapshot regression tests (`future_production_quality_gates.json`).
6. **Risk-Based Cross-Adjudication**:
   - 100% cross-adjudication on figurative/literal reversals, family/locus/subtype changes, `OUT_OF_SCHEMA`, `QUARANTINED`, and `rhetorical_terminology_audit` failures.
   - Stratified 20% blind audit sampling on unambiguous `STANDARD_CONTROL` agreements to measure confirmation bias without wasteful full-corpus dual reannotation.

## 4. Evaluation Independence & Paired Experimental Readiness
- The **290** `EVALUATION_MAINTENANCE_STREAM` targets remain frozen in their `v0.7.1` split assignments (`dev` / `test_provisional` / `quarantined`).
- Original (`v0.7.1`) and enriched (`v0.8.0-rc1+`) views remain aligned by `candidate_id`, `passage_id`, and `target_unit_id`, enabling paired before-vs-after experiments on identical eligible target sets once Wave 001 closure and subsequent waves complete.
- Protected evaluation targets may undergo separate, leakage-isolated maintenance audits only after ordinary waves establish final quality standards, and never through training packages.
