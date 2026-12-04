# BAYAN Comprehensive Source-Grounded Enrichment Protocol

Every assigned candidate must follow this 6-stage workflow:

1. **Stage 1 — Understand the Text Independently**: Analyze the exact Arabic text (general meaning, contextual meaning, difficult vocabulary, grammar, discourse context, potential figures) *before* viewing existing BAYAN annotations.
2. **Stage 2 — Search for Existing Interpretations**: Investigate classical/modern rhetorical references (`جواهر البلاغة`, `الإيضاح`, `دلائل الإعجاز`, `أسرار البلاغة`, `البلاغة الواضحة`), dictionaries (`لسان العرب`, `تاج العروس`, `أساس البلاغة`), Qur'anic tafsirs (`الكشاف`, `التحرير والتنوير`, `إعراب القرآن وبيانه`), and literary commentaries. Inspect actual source content; record unsuccessful searches honestly.
3. **Stage 3 — Comprehensive Rhetorical Analysis**: Identify all justified figures under BAYAN's 5-family post-Qazwini framework (`TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `KINAYA`, `MAJAZ_AQLI`), recovering justified explicit/implicit components and preserving defensible school differences.
4. **Stage 4 — Compare with Previous Annotation (Stage 2 Inputs)**: Only after preserving the independent interpretation, inspect the existing annotation and audit findings. Record agreements, missing/spurious loci, component precision fixes, and disagreements without silently overwriting the independent analysis.
5. **Stage 5 — Comprehensive Interpretation Generation**: Produce an integrated Arabic explanation (`bayan-source-grounded-interpretation/v1`) grounded in the text and final structured annotation.
6. **Stage 6 — Validation & Adjudication Routing**: Validate structured annotations with `compile_candidates.py`, check consistency with the interpretation, and route unresolved substantive disagreements to independent adjudication.

## Dispositions
Supported outcomes: `VERIFIED_UNCHANGED`, `EXPLANATION_ENRICHED`, `COMPONENT_PRECISION_CORRECTED`, `MISSING_COMPONENT_RECOVERED`, `INCORRECT_COMPONENT_CORRECTED`, `MISSING_LOCUS_RECOVERED`, `SPURIOUS_LOCUS_REMOVED`, `FAMILY_CORRECTED`, `SUBTYPE_CORRECTED`, `ALTERNATIVE_READING_PRESERVED`, `FALSE_NEGATIVE_CORRECTED`, `FALSE_POSITIVE_CORRECTED`, `SOURCE_OR_CONTEXT_CORRECTION_REQUIRED`, `OUT_OF_SCHEMA`, `UNRESOLVED`, `ADJUDICATION_REQUIRED`.
