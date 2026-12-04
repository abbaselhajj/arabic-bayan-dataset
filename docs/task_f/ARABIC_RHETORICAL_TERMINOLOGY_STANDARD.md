# ARABIC RHETORICAL TERMINOLOGY STANDARD (BAYAN-017G / BAYAN-017H)

## 1. Purpose and Scope
This standard governs all natural-language Arabic linguistic explanations (`passage_interpretation.*`, `locus_interpretations.*`, `evidence_provenance.*_ar`, `concept_gloss_ar`, `proposition_gloss_ar`, `qarina.explanation_ar`, `extensions[].gloss_ar`, `review_notes`) across the BAYAN dataset.

## 2. Prohibition of Unnecessary English Schema Identifiers in Arabic Prose
- **Rule**: Machine-readable schema identifiers (e.g., `ISM_JAMID_ASLIYYA`, `FIL_TABAIYYA`, `TASHBIH`, `ISTIARA`, `MAKNIYYA`, `PROSE_SENTENCE`, `CLASSICAL_PROSE`, `CONTEXT_DEPENDENT`, `UNRESOLVED`) MUST NOT appear inside natural-language Arabic explanations.
- **Correct placement**: Machine-readable identifiers belong strictly in their structured schema fields (`frame_type`, `mention_mode`, `locus_morphology`, `unit_kind`, `text_register`, `context_sufficiency`, `review_status`).
- **Examples**:
  - Incorrect: `استعارة مكنية أصلية (ISM_JAMID_ASLIYYA) في «مؤيد».`
  - Correct: `استعارة مكنية أصلية في «مؤيد».`
- **Legitimate exceptions**: Valid bibliographic/technical identifiers in provenance/metadata contexts (e.g., `DOAJ`, `PDF`, `URL`, `ISBN`, `SPDX`, `CC-BY-4.0`) and original source text (`text_display`, `text_base`) MUST be preserved untouched.

## 3. Mandatory Family-Specific Arabic Terminology

### 3.1 TASHBIH — التشبيه
- **Required vocabulary**: `شبّه`، `يشبّه`، `المشبّه`، `المشبّه به`، `وجه الشبه`، `أداة التشبيه`، `المماثلة`.
- **Mechanism**: Clearly articulate the comparison between المشبّه and المشبّه به, specify explicit vs omitted elements (`أداة التشبيه`، `وجه الشبه`), and explain why the comparison is figurative rather than literal parity.

### 3.2 ISTIARA — الاستعارة
- **Required vocabulary**: `استعار`، `استعير`، `المستعار`، `المستعار منه`، `المستعار له`، `الجامع`، `القرينة`، `الترشيح`، `التجريد`، `اللازم التخييلي`.
- **Natural formulations**:
  - `استعار المتكلم لفظ ... للدلالة على ...`
  - `أضفى المتكلم على ... صفة ...`
  - `حذف المستعار منه ودلّ عليه بلازمه ...`
- **Anti-pattern**: Do NOT default to describing every metaphor merely as `شبّه ... بـ ...` without articulating its actual `استعارة` mechanism (lexical borrowing or implicit attribution via لازم تخييلي and قرينة مانعة).

### 3.3 MAJAZ_MURSAL — المجاز المرسل
- **Required vocabulary**: `أطلق`، `أراد`، `استعمل اللفظ في غير ما وضع له`، `العلاقة`، `القرينة المانعة`.
- **Mechanism**: Clearly identify the non-resemblance relationship (السببية، المسببية، الجزئية، الكلية، المحلية، الحالية، اعتبار ما كان، اعتبار ما يكون، الآلية) and distinguish the expressed meaning (`المعنى الأصلي`) from the intended meaning (`المعنى المراد`).

### 3.4 MAJAZ_AQLI — المجاز العقلي
- **Required vocabulary**: `أسند`، `الإسناد المجازي`، `المسند`، `المسند إليه`، `العلاقة الإسنادية`.
- **Mechanism**: Clearly distinguish the grammatical/apparent attribution (`المسند إليه الظاهر`) from the intended/real attribution (`المسند إليه الحقيقي`). Do NOT confuse transferred attribution with lexical transfer (`المجاز المرسل`).

### 3.5 KINAYA — الكناية
- **Required vocabulary**: `كنّى`، `يكني`، `المكنّى به`، `المكنّى عنه`، `اللازم`، `اللزوم`، `الدلالة الكنائية`.
- **Mechanism**: Clearly articulate the step-by-step inference chain from `المكنّى به` to `المكنّى عنه`, specify the target kind (`صفة`، `موصوف`، `نسبة`), and state whether the literal meaning remains possible (`جواز إرادة المعنى الأصلي`).

### 3.6 Literal and Non-Bayan Analyses
- **Required vocabulary**: `الحقيقة اللغوية`، `الحقيقة العرفية`، `الإسناد الحقيقي`، `الدلالة الأصلية`، `المقارنة الحقيقية`، `علم المعاني`، `علم البديع`.

## 4. Scholarly Exception
References to another rhetorical family are permitted when required for legitimate theoretical discussion, comparison (e.g., explaining the theoretical relationship between `الاستعارة` and `التشبيه`), historical terminology, nested figures, or alternative readings. Automated validators must flag suspicious cases for contextual review rather than performing indiscriminate word replacement.
