# Arabic Bayan BGRG Reviewer (`tools/reviewer/bayan_bgrg_reviewer.html`)

## Preserved Artifacts

- `tools/reviewer/bayan_bgrg_reviewer_original.html` — Immutable original snapshot recovered from Google Drive (`403687` bytes, SHA-256 `bd90fff9a31001631b11ee1d31118e53bd8abd62a893807e6a51debb780e1b63`).
- `tools/reviewer/bayan_bgrg_reviewer.html` — Upgraded, 100% offline-capable Arabic-first reviewer (zero runtime CDN dependencies, zero stale embedded presets).
- `scripts/launch_reviewer.py` — Read-only local HTTP server for browsing repository stores (`data/*`), `lexicons/frozen_urfiyya_lexicon.json`, and compiler outputs (`passages.jsonl`, `annotations.jsonl`, `evidence_sidecars.jsonl`, `quarantined.jsonl`).

## Reproducible Launch Instructions

### Option 1 — Local HTTP Server (Recommended for Repository Stores & Compiler Outputs)

Launch against the default repository store (`gold_batch_03`):

```bash
python3 scripts/launch_reviewer.py --store gold_batch_03 --port 8765
```

Available `--store` values: `gold_batch_03`, `pilot_50`, `wild_batch_01`, `wild_batch_02`, `samples`.

Launch with deterministic compiler outputs (`bayan-compiler/1.0.0`):

```bash
python3 scripts/launch_reviewer.py \
  --passages path/to/passages.jsonl \
  --annotations path/to/annotations.jsonl \
  --sidecars path/to/evidence_sidecars.jsonl \
  --quarantined path/to/quarantined.jsonl \
  --port 8765
```

Then open `http://127.0.0.1:8765/` in a browser.

### Option 2 — Direct Offline File (`file://`)

Open `tools/reviewer/bayan_bgrg_reviewer.html` directly in any browser without a server or internet connection, and load `passages.jsonl`, `annotations.jsonl`, `evidence_sidecars.jsonl`, and `quarantined.jsonl` via the header file buttons, drag-and-drop, or **لصق JSONL**.

## Structured Review Decisions & Non-Mutation

- Decisions (`ACCEPT`, `CORRECT`, `NEEDS_ADJUDICATION`, `INSUFFICIENT_CONTEXT`, `OUT_OF_SCHEMA`), general notes, and field-specific notes are stored in browser `localStorage` and exported as `bayan_review_decisions_YYYY-MM-DD.jsonl` via **تصدير قرارات المراجعة**.
- Neither `scripts/launch_reviewer.py` nor `tools/reviewer/bayan_bgrg_reviewer.html` modifies repository datasets or lexicons.
