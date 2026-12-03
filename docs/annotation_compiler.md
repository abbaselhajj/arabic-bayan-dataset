# Deterministic Evidence-Preserving Annotation Compiler (`bayan-compiler/1.0.0`)

## 1. Boundaries: Annotation vs. Review vs. Compilation

- **Linguistic Annotation (Human / Draft)**: Identifies figurative loci, rhetorical families, subtypes, explicit/implicit components, context requirements, and field-level evidence status.
- **Human Review & Adjudication**: Resolves disagreements, audits source vs. inferred fields, and marks candidates `APPROVED` or `NEEDS_REVIEW` / `UNRESOLVED` / `QUARANTINED`.
- **Deterministic Compilation (`scripts/compile_candidates.py`)**: A purely mechanical translator. It **never** guesses missing spans, substitutes unsupported relations, upgrades insufficient context to `SELF_CONTAINED`, or turns unresolved/empty candidates into literal negatives (`loci: []`).

---

## 2. Structured Input Contract (`bayan-review-candidate/v1`)

Inputs are JSONL records matching `ReviewedCandidateRecord` (`ConfigDict(extra="forbid")` — unknown fields and unsupported enum values are rejected and quarantined):

- `input_schema_version`: `"bayan-review-candidate/v1"`
- `candidate_id`: Unique candidate identifier
- `annotation_id`: Optional explicit ID (defaults to `ann_<passage_id>_<target_unit_id>`)
- `review_status`: `"APPROVED" | "NEEDS_REVIEW" | "UNRESOLVED" | "QUARANTINED"`
- `confirmed_literal_negative`: `bool` (must be `true` to compile a 0-locus literal record; otherwise 0-locus candidates are quarantined)
- `source`: `{doc_work_id, author_id?, split_cluster_id, stream_pool, license_tier, license_spdx, source_provenance, page_locators[], text_register, maqam_note_ar?}`
- `units`: Ordered list of `{unit_id, unit_kind, text_display, hemistich_spans?}` (`text_base` is derived deterministically via `project_to_base`)
- `target_unit_id`: Target unit ID within `units`
- `interpretations`: Ranked interpretations containing `loci[]` (`locus_id`, `context_sufficiency`, `single_sentence_fallback?`, `locus_selectors[]`, `analyses[]`) and `inter_locus_relations[]`
  - Every surface anchor is a `SurfaceSelector`: `{unit_id?, text, granularity, occurrence?}`. If `text` appears multiple times in `text_base`, `occurrence` (1-based) is mandatory.
- `hard_negative_cues`: Optional cues with `selectors[]`
- `field_evidence`: List of `{field_path, status, note?, source_locator?}` where `status` is one of `SOURCE_EXPLICIT`, `ANNOTATOR_INFERRED`, `UNSPECIFIED`, `DISPUTED`, `OUT_OF_SCHEMA`
- `unresolved_fields`: List of unresolved field paths (non-empty list triggers quarantine)

---

## 3. Compiler Invocation

```bash
python3 scripts/compile_candidates.py \
  --input path/to/reviewed_candidates.jsonl \
  --output-dir path/to/compiled_out/
```

Optional flags: `--lexicon <path>` (auto-detects `lexicons/frozen_urfiyya_lexicon.json`), `--no-lexicon`, `--overwrite` (required to overwrite existing output files in `--output-dir`).

---

## 4. Accepted and Quarantined Outputs

`compile_jsonl_file` writes four deterministic JSONL files in `--output-dir`:

1. `passages.jsonl`: Validated `PassageRecord`s with `passage_id = compute_passage_id(...)` and `text_base` from `project_to_base`.
2. `annotations.jsonl`: Validated `UnitAnnotationRecord`s with resolved `BaseSlice` offsets, preserved nullable `KinayaFrame` fields (`null` omitted in JSONL), and preserved alternative interpretations/analyses.
3. `evidence_sidecars.jsonl` (`bayan-evidence-sidecar/v1`): One sidecar per candidate preserving `original_candidate`, `field_evidence`, `source_references`, `compiler_version`, `mechanical_defaults` (distinguishing schema defaults such as `school_basis` / `novelty_tier` from source claims), `warnings`, `unresolved_fields`, and `outcome` (`"ACCEPTED"` or `"QUARANTINED"`).
4. `quarantined.jsonl` (`bayan-quarantine/v1`): Candidates rejected due to non-`APPROVED` status, `unresolved_fields`, `OUT_OF_SCHEMA` evidence, unknown fields/enums, invalid/contradictory `field_evidence` paths, missing/ambiguous surface selectors, unsupported external non-qarina context, or validation errors.

---

## 5. Complete Working Example

Input candidate (`reviewed_candidates.jsonl`, single-line JSON):

```json
{
  "input_schema_version": "bayan-review-candidate/v1",
  "candidate_id": "cand_c01_thob",
  "annotation_id": "ann_cal_c01_u0",
  "review_status": "APPROVED",
  "source": {
    "doc_work_id": "jawahir_albalagha_hindawi_2019",
    "author_id": "auth_ahmad_alhashimi",
    "split_cluster_id": "cl_cal_c01",
    "stream_pool": "CANONICAL_SHAWAAHID_TRAIN_ONLY",
    "license_tier": "COMMERCIAL_CORE",
    "license_spdx": "Public-Domain",
    "source_provenance": "Hindawi-2019-PD | https://downloads.hindawi.org/books/85925824.pdf#page=274",
    "page_locators": ["p.274 / pdf:274 / idx:273"],
    "text_register": "CLASSICAL_PROSE"
  },
  "units": [
    {"unit_id": "u0", "unit_kind": "PROSE_SENTENCE", "text_display": "اشتريت ثوبًا أحمر كالورد"}
  ],
  "target_unit_id": "u0",
  "interpretations": [
    {
      "interpretation_rank": 1,
      "loci": [
        {
          "locus_id": "loc_1",
          "context_sufficiency": "SELF_CONTAINED",
          "locus_selectors": [{"text": "ثوبا أحمر كالورد", "granularity": "PHRASE"}],
          "analyses": [
            {
              "rank": 1,
              "frame": {
                "frame_type": "TASHBIH",
                "scope": "MUFRAD",
                "pairing_topology": "SINGLE",
                "adat_pos": "HARF",
                "pairings": [
                  {
                    "pair_id": "p1",
                    "mushabbah": {"realization": "SURFACE", "extent_selectors": [{"text": "ثوبا", "granularity": "WORD"}]},
                    "mushabbah_bihi": {"realization": "SURFACE", "extent_selectors": [{"text": "الورد", "granularity": "SUBWORD_STEM"}]},
                    "pair_adat": {"realization": "SURFACE", "extent_selectors": [{"text": "ك", "granularity": "SUBWORD_PROCLITIC", "occurrence": 1}]},
                    "pair_wajh": {"realization": "SURFACE", "extent_selectors": [{"text": "أحمر", "granularity": "WORD"}], "concept_gloss_ar": "الحمرة"}
                  }
                ]
              }
            }
          ]
        }
      ]
    }
  ],
  "field_evidence": [
    {"field_path": "interpretations[0].loci[0].analyses[0].frame.pairings[0].mushabbah", "status": "SOURCE_EXPLICIT", "source_locator": "p.274"},
    {"field_path": "interpretations[0].loci[0].analyses[0].frame.pairings[0].pair_adat", "status": "ANNOTATOR_INFERRED", "note": "Split ك from كالورد"}
  ]
}
```

This compiles deterministically to `PassageRecord` (`text_base`: `"اشتريت ثوبا أحمر كالورد"`), `UnitAnnotationRecord` (`pair_adat` at `[17, 18]`, `mushabbah_bihi` at `[18, 23]`), and a linked `evidence_sidecars.jsonl` entry recording that `school_basis` and `novelty_tier` were mechanical schema defaults rather than source claims.
