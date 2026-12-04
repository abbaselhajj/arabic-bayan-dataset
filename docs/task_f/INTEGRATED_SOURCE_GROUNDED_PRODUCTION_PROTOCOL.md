# INTEGRATED SOURCE-GROUNDED PRODUCTION PROTOCOL (BAYAN-017H)

## 1. Permanent Two-Track Governance Clarification
Retrospective enrichment is a **temporary recovery and quality-improvement process** exclusively for the existing frozen corpus (**1,684** primary candidates in `BAYAN_internal_research_v0.7.1`). It MUST NOT become a redundant second production phase for newly acquired examples.

BAYAN maintains **two distinct, reconciled operational workflows**:

### Track A — Existing Corpus: Retrospective Enrichment (`Waves 001–014`)
- Applies **only** to the existing **1,684** primary candidates (`1,394` ordinary targets + `290` isolated evaluation maintenance targets).
- Preserves completed work (`Wave 001`), blinded independent analysis, historical `v0.7.1` comparisons, source-grounded Task F sidecars, targeted adjudication (`017E`/`017F`/follow-ups), full revision lineage, and cumulative enriched snapshots (`BAYAN_internal_enriched_v0.8.0-rc1+`).
- Maintains strict separation of the **290** `EVALUATION_MAINTENANCE_STREAM` targets under independent evaluation-maintenance rules.

### Track B — Future Examples: Integrated Source-Grounded Production
- Applies to **every newly acquired example** beyond the existing 1,684 corpus.
- Comprehensive source research, BGRG v2.1-Core structural encoding, and Task F Arabic interpretation sidecars are executed **together during initial production annotation**—never deferred to a retrospective enrichment wave.

---

## 2. Mandatory 13-Step Future Production Workflow (Track B)
Every newly acquired example MUST complete all 13 steps before entering the canonical enriched dataset:

1. **Authentic Example Discovery**: Acquire from segregated discovery streams (`SOURCE_FIRST_DISCOVERY_PROTOCOL.md`): Stream 1 (`CANONICAL_SHAWAAHID_TRAIN_ONLY`), Stream 2 (`NATURAL_PREVALENCE_BENCHMARK`, un-balanced natural prevalence), or Stream 3 (`HARD_NEGATIVE_AND_DIAGNOSTIC`).
2. **Original Source, Wording, Authorship, Provenance & Context Verification**: Verify `license_spdx`, `license_tier` (`COMMERCIAL_CORE` vs `SHAREALIKE_ISOLATED`), `doc_work_id`, `author_id`, NFC-clean `text_display` (zero invisible chars), and surrounding discourse cotext (`u_prev_*` / `u_next_*`).
3. **Exact Identity & Leakage Screening**: Compute `compute_passage_id`, normalize via `project_to_base`, screen against all prior frozen/enriched snapshots (`v0.7.1`, `v0.8.0-rc1+`), assign `split_cluster_id`, and enforce train/dev/test isolation.
4. **Blinded Independent Linguistic Analysis**: Prior to viewing any scholarly rhetorical classifications or chapter headings, perform independent grammatical, semantic, and rhetorical analysis of the text (`Stage 1` blinding; rhetorical hints in provenance strings masked).
5. **Mandatory Example-Level Supplementary Source Research**: Execute documented supplementary searches for *every* target (not only disputed/difficult cases) per `example_level_source_research_contract.json`, reusing verified local source caches where available while recording target-specific findings, locators, and unsuccessful searches honestly.
6. **Lexical, Grammatical & Contextual Verification**: Verify rare/archaic vocabulary (`لسان العرب`, `تاج العروس`, `أساس البلاغة`), syntactic attribution, literal-vs-figurative reasoning, and textual variants.
7. **Complete BGRG v2.1-Core Structural Annotation**: Encode `bayan-review-candidate/v1` preserving all 5 families (`TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `KINAYA`, `MAJAZ_AQLI`), all subtype dimensions, explicit/implicit realizations (`SURFACE`, `ELIDED_CONCEPT`, `COVERT_PRONOUN`, `NOT_APPLICABLE`), `SurfaceSelector`s, ranked `analyses[]`/`interpretations[]`, nested loci (`nested_locus_id`), and `inter_locus_relations[]`. Never flatten BGRG frames into free-text prose.
8. **Comprehensive Arabic Passage & Locus Interpretation Sidecar (Task F)**: Produce `bayan-source-grounded-interpretation/v1` compliant with `ARABIC_RHETORICAL_TERMINOLOGY_STANDARD.md` (zero English schema tags in Arabic prose; family-specific mechanisms; 1:1 alignment with BGRG explicit/implicit components via `analysis_id = <locus_id>_a<rank>`; explicit literal/non-Bayan justification for `confirmed_literal_negative=true`).
9. **Field-Level Scholarly Evidence & Provenance**: Populate both `candidate.field_evidence[]` (`SOURCE_EXPLICIT`, `ANNOTATOR_INFERRED`, `UNSPECIFIED`, `DISPUTED`, `OUT_OF_SCHEMA`) and `sidecar.evidence_provenance[]` (`SCHOLARLY_EXPLICIT`, `SOURCE_SUPPORTED_INTERPRETATION`, `LEXICAL_SUPPORT`, `ANNOTATOR_INFERRED`, `DISPUTED`, `NOT_FOUND`, `UNVERIFIED`, `NOT_APPLICABLE`). Do not automatically accept an example as figurative merely because a source labels it so; do not require every authentic example to have a preexisting scholarly classification.
10. **Deterministic Validation Gates**: Run all automated gates specified in `future_production_quality_gates.json` (`bayan_dataset.compiler`, `interpretation_sidecar_schema.json`, selector resolution, `analysis_id` alignment, Arabic prose schema-tag leakage scan, family terminology audit, source/rights gate).
11. **Independent Quality Review & Risk-Based Adjudication**: Route high-risk cases (reversals, rare subtypes, `OUT_OF_SCHEMA`, `QUARANTINED`, terminology flags, disputed readings) to 100% independent cross-adjudication (`Neon` <-> `Sol`); apply stratified acceptance audits (20–25%) to unambiguous controls that pass all deterministic gates, avoiding redundant re-analysis.
12. **Task-Specific Eligibility Determination**: Assign explicit per-task flags (`tasks_1_to_5_training_eligible`, `tasks_1_to_5_eval_eligible`, `task_f_diagnostic_usable`, `task_f_training_eligible`, `commercial_release_eligible`) without promoting unresolved, held, or diagnostic-only records.
13. **Cumulative Dataset Snapshot Integration**: Integrate eligible records via `bayan_dataset.enrichment_consolidation` / `consolidation.py` to emit a new cumulative snapshot, incremental delta, full-corpus progress registry, revision registry, eligibility manifest, exports, and verified checksum manifests without modifying prior frozen snapshots.
