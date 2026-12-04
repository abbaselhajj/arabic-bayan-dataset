# BAYAN Source-Grounded Interpretation Sidecar Guidelines (`bayan-source-grounded-interpretation/v1`)

1. **Purpose**: Capture comprehensive, source-grounded Arabic rhetorical interpretations (`Task F`) without modifying the core BGRG v2.1-Core annotation schema (`schema.py`).
2. **Passage-Level Requirements**:
   - `general_meaning_ar`: Concise Arabic statement of what the author communicates.
   - `contextual_meaning_ar`: Meaning within verified original discourse context.
   - `difficult_vocabulary`: Lexical explanations for rare/archaic terms (`لسان العرب`, `تاج العروس`, `أساس البلاغة`).
   - `literal_vs_figurative_reasoning_ar`: Why the passage is figurative or literal/conventional (no fabricated figurative explanations for literal negatives).
   - `overall_rhetorical_interpretation_ar`: Integrated Arabic explanation of how figurative constructions contribute to the intended meaning.
3. **Locus-Level & Family-Specific Requirements**:
   - **Tashbih**: Explain `المشبّه`, `المشبّه به`, `أداة التشبيه`, `وجه الشبه`, explicit vs omitted elements, shared comparison structures, scope/topology, and why the comparison is figurative rather than literal parity.
   - **Istiara**: Explain `اللفظ المستعار`, `المستعار منه`, `المستعار له`, `الجامع`, `القرينة`, `لازم المشبّه به`, `الترشيح`, `التجريد`, mention mode, morphological dimension, and why literal reading is blocked.
   - **Majaz Mursal**: Explain `اللفظ المجازي`, `المعنى الأصلي`, `المعنى المراد`, `العلاقة`, transfer direction, `القرينة`, why the relation is non-resemblance, and why it is not ordinary literal polysemy.
   - **Majaz Aqli**: Explain `المسند`, `المسند إليه الظاهر`, `المسند إليه الحقيقي`, `علاقة الإسناد`, `القرينة`, and apparent vs intended attribution.
   - **Kinaya**: Explain `المكنّى به`, `المكنّى عنه`, bearer, intended attribution, polarity, inference tier, step-by-step inference chain, and whether literal meaning remains possible.
4. **Evidence Provenance**:
   - Separate text verification from interpretation support.
   - Record URL, work, author, edition, locator, verification outcome, and rights limitations.
   - Never fabricate scholarly support; mark failed searches honestly as `NOT_FOUND`.
5. **External Pilot Compatibility**:
   - External pilot reviewers (`BAYAN-016E`) may use this exact sidecar contract alongside their BGRG v2.1-Core output without merging into production.
