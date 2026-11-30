# Arabic Bayān Dataset (`BGRG v2.1-Core`)

Curated Standard Arabic (*Fuṣḥā*) dataset and validator for detecting and analyzing classical figurative language (*ʿIlm al-Bayān*: **التشبيه، الاستعارة، المجاز المرسل، الكناية**) using the **Base-Grapheme Rhetorical Graph (BGRG v2.1-Core)** two-layer contract.

---

## Phase 1 Lean Architecture (`bgrg-v2.1-core`)

This branch implements the **data-first Phase 1 core** focused on validating and authoring our initial **Pilot-50** passages before building UI tooling or IAA/bipartite scorers:

```text
arabic-bayan-dataset/
├── pyproject.toml                         # Lean Python >=3.11 package (Pydantic v2 + pytest)
├── docs/
│   ├── pilot_50_guide.md                  # 2-page authoring quick-reference & JSON templates
│   ├── bgrg_v21_blueprint.md              # Full BGRG v2.1 specification & torture tests
│   └── schema/                            # Auto-exported Draft 2020-12 JSON Schemas
│       ├── passage_v21.schema.json
│       ├── annotation_v21.schema.json
│       └── frozen_urfiyya_lexicon_v01.schema.json
├── lexicons/
│   └── frozen_urfiyya_lexicon.json        # v0.1 seed registry (45 common MSA dead metaphors)
├── data/
│   ├── samples/                           # Validated BGRG v2.1 reference passages & torture tests
│   │   ├── passages.jsonl
│   │   └── annotations.jsonl
│   └── pilot_50/                          # Starter store for the first 50 real passages
│       ├── passages.jsonl
│       └── annotations.jsonl
├── src/bayan_dataset/
│   ├── projection.py                      # NFC sanitization & hamza/madda-safe project_to_base
│   ├── schema.py                          # BGRG v2.1-Core Pydantic models & classical invariants
│   └── store_validator.py                 # Cross-layer JSONL + lexicon validator & schema exporter
├── scripts/
│   └── validate_store.py                  # Bilingual (EN/AR) CLI validator
└── tests/
    ├── test_projection_unicode.py
    ├── test_schema_positive.py
    └── test_schema_negative.py
```

---

## BGRG v2.1-Core Authoring Profile

**BGRG v2.1-Core** preserves 100% backward compatibility with the full BGRG v2.1 specification while removing mandatory friction for fast manual authoring:

- **Enforced Core Contract:**
  - Normalized two-layer standoff storage (`passages.jsonl` + `annotations.jsonl`).
  - Unicode `NFC` display sanitization and hamza/madda-safe `project_to_base` character slicing (`U+0653`–`U+0655` never stripped).
  - All 4 core *ʿIlm al-Bayān* frames (`TASHBIH`, `ISTIARA`, `MAJAZ_MURSAL`, `KINAYA`), `qarina.blocks_literal_meaning` polarity, Qazwīnian `qarina` vs `TARSHIH`/`TAJRID` disjointness, `context_sufficiency`, commercial license isolation (`COMMERCIAL_CORE` vs `SHAREALIKE_ISOLATED`), and `hard_negative_cues` anchored to `frozen_urfiyya_lexicon.json`.
- **Optional in v2.1-Core (defaulting to `None` / empty):**
  - `OntologicalCategory` (`category` and `implied_*_category` optional everywhere, including on `ELIDED_CONCEPT` when `concept_gloss_ar` is provided).
  - `head_slice` (optional; `extent_slices` is the primary required surface anchor).
  - `nested_locus_id`, `inter_locus_relations`, `MAJAZ_AQLI`, and secondary `interpretations[]` / `analyses[]`.

---

## Quickstart

### 1. Install
```bash
pip install -e ".[dev]"
```

### 2. Validate a Store (`passages.jsonl` + `annotations.jsonl`)
```bash
# Validate the reference v2.1 sample suite
python scripts/validate_store.py data/samples/

# Validate the Pilot-50 store as you author records
python scripts/validate_store.py data/pilot_50/

# Re-export JSON Schemas to docs/schema/
python scripts/validate_store.py data/samples/ --export-schemas docs/schema
```

### 3. Run Tests
```bash
pytest
```

See [`docs/pilot_50_guide.md`](docs/pilot_50_guide.md) for the 4 clitic boundary rules, Qazwīnī tie-breakers, and copy-paste JSON templates.
