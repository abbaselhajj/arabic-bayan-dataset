# Task F Export Specification (`bayan-task-f-export/v1`)

## Settings
- **F1 (End-to-End Interpretation)**:
  - Input: `target_unit_text_display`, `target_unit_text_base`, optional `verified_original_cotext`.
  - Forbidden in input: family/subtype labels, locus slices, component slices, answer-bearing source locators, reference explanations.
  - Output: Passage-level interpretation, locus interpretations, explicit/implicit component explanations, justified alternatives.
- **F2 (Provided-Figure Interpretation)**:
  - Input: `target_unit_text_display`, `target_unit_text_base`, supplied `locus_slices`, optional `verified_original_cotext`.
  - Forbidden in input: expected family/subtype labels, component slices, answer-bearing source locators, reference explanations.
  - Output: Locus interpretation, family/subtype justification, explicit/implicit component explanations, semantic reasoning, alternatives.
- **F3 (Structured-Analysis-to-Interpretation, Oracle Setting)**:
  - Input: `target_unit_text_display`, structured rhetorical analysis frame.
  - Output: Coherent Arabic explanation consistent with the supplied analysis.
  - Distinct from F1/F2; never report F3 scores as end-to-end rhetorical understanding.

## Governance & Eligibility
- Preserve group-disjoint partitions (`train` / `dev` / `test_provisional`) and exclude protected evaluation material from training.
- Separate natural-language examples from enriched scholarly challenge examples.
- Only `COMPREHENSIVE` + (`INDEPENDENTLY_REVIEWED` or `ADJUDICATED`) records may enter supervised Task F training exports.
