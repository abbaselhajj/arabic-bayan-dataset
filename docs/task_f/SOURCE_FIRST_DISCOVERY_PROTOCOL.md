# SOURCE-FIRST DISCOVERY PROTOCOL (BAYAN-017G)

## 1. Lessons from Wave 001
Wave 001 (BAYAN-017B through 017F) demonstrated that retrofitting comprehensive Task F interpretations onto pre-existing minimal structural annotations causes avoidable rework, schema-tag leakage, and retrospective source-verification gaps. Future dataset construction MUST adopt a **source-first** methodology where comprehensive Arabic interpretation and provenance verification precede or accompany structural BGRG v2.1-Core encoding.

## 2. Three Segregated Discovery Streams
1. **Stream 1 — Scholarly Source-Supported Rhetorical Witnesses (`CANONICAL_SHAWAAHID_TRAIN_ONLY`)**:
   - Curated from verified classical rhetorical treatises (`جواهر البلاغة`، `الإيضاح`، `دلائل الإعجاز`، `أسرار البلاغة`), tafsirs, and literary commentaries.
   - Targeted specifically at rare subtype dimensions (e.g., `MAJAZ_AQLI`, `KINAYA/NISBA`, `TASHBIH/MAQLUB`, nested/extended figures).
   - Strictly isolated from natural-prevalence evaluation benchmarks.
2. **Stream 2 — Naturally Sampled Authentic Arabic Passages (`NATURAL_PREVALENCE_BENCHMARK`)**:
   - Sampled from verified public-domain or permissively licensed (`COMMERCIAL_CORE`) Arabic prose and poetry without artificial balancing.
   - Preserves natural prevalence of literal vs figurative language and figure families.
   - Never artificially balanced or upsampled for rare classes.
3. **Stream 3 — Hard Negatives, Conventional Expressions & Non-Bayan Phenomena (`HARD_NEGATIVE_AND_DIAGNOSTIC`)**:
   - Dead/conventionalized metaphors (`frozen_urfiyya_lexicon`), literal genitives (`إضافة`), literal comparisons (`المقارنة الحقيقية`), and `علم المعاني` / `علم البديع` phenomena outside `علم البيان`.

## 3. Pre-Annotation Gates (Mandatory Before Assignment)
1. **Cross-Corpus Novelty Screening**: Deduplicate against all frozen BAYAN versions (`v0.7.1`) using normalized base-grapheme hashing (`project_to_base`) and `split_cluster_id` clustering.
2. **Exact Source-Text Preservation**: Store NFC-normalized `text_display` without invisible formatting characters; never silently edit primary witness text.
3. **Context Sufficiency Check**: Capture preceding/following context units (`u_prev`, `u_next`) whenever a figure relies on external discourse context (`SIYAQIYYA_KHARIJIYYA` or `CONTEXT_DEPENDENT`).
4. **Source Verification, Provenance & Rights Tracking**:
   - Verify exact `license_spdx` and `license_tier` (`COMMERCIAL_CORE` vs `SHAREALIKE_ISOLATED`) *before* annotation.
   - Reject `CC-BY-NC-SA` / OpenITI and unverified copyright texts from `COMMERCIAL_CORE`.
5. **Split-Leakage Controls**: Enforce `split_cluster_id` grouping across authors, works, and classical shawahid variants so no shahid or work leaks across train/dev/test.

## 4. Blinded Package Design
- **Permitted context**: `text_display`, `text_base`, verified surrounding discourse context (`verified_original_context`), and lexical definitions of rare words.
- **Withheld classification evidence**: Historical BAYAN labels, scholarly rhetorical classifications (`جواهر البلاغة` chapter headings), and prior annotator notes MUST be withheld during Stage 1 independent analysis to prevent confirmation bias.
