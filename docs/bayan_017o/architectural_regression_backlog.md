# BAYAN-017O — Architectural Regression Backlog

## 1. Wave 002 Stage 1 Regression Case (`enr_w002_036`)

- **Target**: `enr_w002_036` (`BAYAN-017J`, Stage 1 Blind — **not integrated** into `v0.8.0-rc2`)
- **Text**: `ليل وبدر وغصن شعر ووجه وقد`
- **Reported construction**: Predicate-fronted *Tashbīh Balīgh Malfūf* (`تشبيه بليغ ملفوف` with *laff wa-nashr murattab*, `MUBTADA_KHABAR` where the three fronted *mushabbah bihi* predicates `ليل`, `بدر`, `غصن` precede the three postposed *mushabbah* subjects `شعر`, `وجه`, `قد`).
- **Inspection verdict**: **Confirmed genuine representational limitation** (not incorrect usage of existing schema capabilities).
  - [`TashbihFrame.validate_tashbih_invariants`](file:///home/antigravity/abbaselhajj/arabic-bayan-dataset/src/bayan_dataset/schema.py#L363-L408) hard-requires `max(m_ends) <= min(mb_starts)` when `pairing_topology == "MALFUF"` within a single unit, rejecting predicate-fronted `MALFUF`.
  - While `MAFRUQ`'s validator check (`pair_i.mushabbah_bihi.end <= pair_{i+1}.mushabbah.start`) passes vacuously because all vehicles (`0..13`) precede all tenors (`15..27`), using `MAFRUQ` would falsely classify grouped *تشبيه ملفوف* (`MALFUF`) as interleaved *تشبيه مفروق* (`MAFRUQ`). `SINGLE` requires `len(pairings) == 1`; `TASWIYA` and `JAM` represent asymmetric many-to-one or one-to-many pairings; swapping `mushabbah` and `mushabbah_bihi` or marking `scope="MAQLUB"` would falsify the semantic comparison direction.
- **Governance boundary**:
  - Preserved in `architectural_regression_backlog.jsonl` (`REG-017O-001`) with an automated negative/backlog regression test in `tests/test_bayan_017o_consolidation.py`.
  - Wave 001 consolidation (`v0.8.0-rc2`) is **not** delayed for this case, the disputed linguistic classification is **not** settled here, and **zero** unfinished Wave 002 records are integrated into `v0.8.0-rc2`.

## 2. Non-Blocking Wave 001 `BalighSyntax` Backlog (`BAYAN-017M`)

- `enr_w001_081` (`REG-017O-002`): `MISSING_BALIGH_SYNTAX_APPOSITIVE_ADJECTIVAL` (secondary reading only; primary `ISTIARA:TASRIHIYYA` cleanly integrated).
- `enr_w001_084` (`REG-017O-003`): `MISSING_BALIGH_SYNTAX_APPOSITIVE_BADAL` (minority secondary reading only; primary confirmed literal negative cleanly integrated).
