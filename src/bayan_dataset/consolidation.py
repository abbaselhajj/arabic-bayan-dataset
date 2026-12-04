"""Deterministic consolidation builder for BAYAN-012C-R1.

Reuses the pinned Pydantic v2 compiler, identity/projection utilities, store
validator, and existing reviewer packaging without mutating production stores.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple
import zipfile

from bayan_dataset.compiler import (
    ReviewedCandidateRecord,
    compile_candidate,
    compile_candidates,
)
from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base
from bayan_dataset.store_validator import (
    load_urfiyya_lexicon,
    validate_combined_stores,
    validate_store,
)


class ConsolidationValidationError(ValueError):
    """Raised when replacement records fail identity, text, or policy checks."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ConsolidationValidationError(
                    f"Invalid JSON in {path} line {idx}: {exc}"
                ) from exc
    return records


def write_jsonl(path: Path, records: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8",
    )


def norm_ar(text: str) -> str:
    try:
        base, _ = project_to_base(text)
    except Exception:
        base = text
    s = base.replace("\u0640", "")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
    s = s.replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\u0600-\u06FF0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def tok_jaccard(a: str, b: str) -> float:
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def extract_target_unit(rec: Dict[str, Any]) -> Tuple[str, str, str]:
    tuid = rec.get("target_unit_id", "u0")
    for u in rec.get("units", []):
        if u.get("unit_id") == tuid:
            disp = u.get("text_display") or u.get("text") or ""
            try:
                base, _ = project_to_base(disp)
            except Exception:
                base = disp
            return tuid, disp, base
    if rec.get("units"):
        u = rec["units"][0]
        disp = u.get("text_display") or u.get("text") or ""
        try:
            base, _ = project_to_base(disp)
        except Exception:
            base = disp
        return u.get("unit_id", tuid), disp, base
    return tuid, "", ""


def compute_safe_pid(rec: Dict[str, Any]) -> str:
    src = rec.get("source", {})
    units = []
    for u in rec.get("units", []):
        disp = u.get("text_display") or u.get("text") or ""
        try:
            base, _ = project_to_base(disp)
        except Exception:
            base = disp
        units.append({"unit_kind": u.get("unit_kind", "PROSE_SENTENCE"), "text_base": base})
    if not units or not src.get("doc_work_id") or not src.get("text_register"):
        return "<uncomputable>"
    return compute_passage_id(src["doc_work_id"], src["text_register"], units)


def load_snapshot(snapshot_path: Path) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Load (original_candidates, independent_evaluation_candidates) from zip or dir."""
    if snapshot_path.is_file() and snapshot_path.suffix == ".zip":
        with zipfile.ZipFile(snapshot_path, "r") as zf:
            names = zf.namelist()
            orig_name = next((n for n in names if n.endswith("original_candidates.jsonl")), None)
            indep_name = next(
                (n for n in names if n.endswith("independent_evaluation_candidates.jsonl")),
                None,
            )
            if not orig_name:
                raise ConsolidationValidationError(
                    f"original_candidates.jsonl not found inside {snapshot_path}"
                )
            orig = [
                json.loads(ln)
                for ln in zf.read(orig_name).decode("utf-8").splitlines()
                if ln.strip()
            ]
            indep = (
                [
                    json.loads(ln)
                    for ln in zf.read(indep_name).decode("utf-8").splitlines()
                    if ln.strip()
                ]
                if indep_name
                else []
            )
            return orig, indep

    if snapshot_path.is_dir():
        cand_dir = snapshot_path
        if not (cand_dir / "original_candidates.jsonl").is_file():
            sub = cand_dir / "BAYAN_provisional_snapshot"
            if (sub / "original_candidates.jsonl").is_file():
                cand_dir = sub
        orig_p = cand_dir / "original_candidates.jsonl"
        indep_p = cand_dir / "independent_evaluation_candidates.jsonl"
        if not orig_p.is_file():
            raise ConsolidationValidationError(
                f"original_candidates.jsonl not found in {snapshot_path}"
            )
        orig = load_jsonl(orig_p)
        indep = load_jsonl(indep_p) if indep_p.is_file() else []
        return orig, indep

    raise ConsolidationValidationError(f"Unsupported snapshot path: {snapshot_path}")


def _validate_replacement_record(
    orig: Dict[str, Any],
    rep: Dict[str, Any],
    source_label: str,
) -> None:
    cid = orig.get("candidate_id")
    if rep.get("candidate_id") != cid:
        raise ConsolidationValidationError(
            f"[{source_label}] candidate_id mismatch: {rep.get('candidate_id')} != {cid}"
        )
    if orig.get("annotation_id") != rep.get("annotation_id"):
        raise ConsolidationValidationError(
            f"[{source_label}] Ambiguous annotation_id mismatch for {cid}: "
            f"{rep.get('annotation_id')} != {orig.get('annotation_id')}"
        )
    if orig.get("target_unit_id") != rep.get("target_unit_id"):
        raise ConsolidationValidationError(
            f"[{source_label}] target_unit_id mismatch for {cid}: "
            f"{rep.get('target_unit_id')} != {orig.get('target_unit_id')}"
        )
    orig_units = orig.get("units", [])
    rep_units = rep.get("units", [])
    if len(orig_units) != len(rep_units):
        raise ConsolidationValidationError(
            f"[{source_label}] Context unit count changed for {cid}: "
            f"{len(rep_units)} != {len(orig_units)}"
        )
    for ou, ru in zip(orig_units, rep_units):
        if ou.get("unit_id") != ru.get("unit_id") or ou.get("unit_kind") != ru.get("unit_kind"):
            raise ConsolidationValidationError(
                f"[{source_label}] Unit identity/kind changed for {cid}: {ru} != {ou}"
            )
        if ou.get("text_display") != ru.get("text_display"):
            raise ConsolidationValidationError(
                f"[{source_label}] Exact Arabic text mutated for {cid} unit {ou.get('unit_id')}"
            )
        if ou.get("hemistich_spans") != ru.get("hemistich_spans"):
            raise ConsolidationValidationError(
                f"[{source_label}] hemistich_spans mutated for {cid} unit {ou.get('unit_id')}"
            )
    o_src = orig.get("source", {})
    r_src = rep.get("source", {})
    if o_src.get("doc_work_id") != r_src.get("doc_work_id") or o_src.get("text_register") != r_src.get("text_register"):
        raise ConsolidationValidationError(
            f"[{source_label}] Source doc_work_id/text_register mutated for {cid}"
        )
    if compute_safe_pid(orig) != compute_safe_pid(rep):
        raise ConsolidationValidationError(
            f"[{source_label}] Computed passage_id changed for {cid}"
        )


@dataclass
class ConsolidationMergeResult:
    consolidated_candidates: List[Dict[str, Any]]
    revision_ledger: List[Dict[str, Any]]
    replaced_012a_ids: Set[str]
    replaced_012g_ids: Set[str]


def apply_replacements(
    original_candidates: List[Dict[str, Any]],
    bayan_012a: List[Dict[str, Any]],
    bayan_012g: Optional[List[Dict[str, Any]]] = None,
    *,
    strict_012a_count: bool = True,
    max_012g_count: int = 100,
) -> ConsolidationMergeResult:
    """Validate and apply BAYAN-012A (mandatory) and BAYAN-012G (optional) replacements."""
    if strict_012a_count and len(bayan_012a) != 200:
        raise ConsolidationValidationError(
            f"BAYAN-012A must contain exactly 200 records, got {len(bayan_012a)}"
        )

    orig_by_cid: Dict[str, Dict[str, Any]] = {}
    for rec in original_candidates:
        cid = rec.get("candidate_id")
        if not cid:
            raise ConsolidationValidationError("Original candidate missing candidate_id")
        if cid in orig_by_cid:
            raise ConsolidationValidationError(f"Duplicate candidate_id in snapshot: {cid}")
        orig_by_cid[cid] = rec

    def _index_replacements(
        records: List[Dict[str, Any]], label: str
    ) -> Dict[str, Dict[str, Any]]:
        by_cid: Dict[str, Dict[str, Any]] = {}
        for idx, rep in enumerate(records, start=1):
            cid = rep.get("candidate_id")
            if not cid:
                raise ConsolidationValidationError(
                    f"[{label}] Replacement row {idx} missing candidate_id"
                )
            if cid in by_cid:
                raise ConsolidationValidationError(
                    f"[{label}] Duplicate replacement candidate_id: {cid}"
                )
            if cid not in orig_by_cid:
                raise ConsolidationValidationError(
                    f"[{label}] Unmatched replacement candidate_id not in primary inventory: {cid}"
                )
            _validate_replacement_record(orig_by_cid[cid], rep, label)
            by_cid[cid] = rep
        return by_cid

    rep_012a = _index_replacements(bayan_012a, "BAYAN-012A")
    rep_012g: Dict[str, Dict[str, Any]] = {}
    if bayan_012g is not None:
        if len(bayan_012g) > max_012g_count:
            raise ConsolidationValidationError(
                f"BAYAN-012G may contain at most {max_012g_count} records, got {len(bayan_012g)}"
            )
        rep_012g = _index_replacements(bayan_012g, "BAYAN-012G")
        overlap_012a = sorted(set(rep_012a) & set(rep_012g))
        if overlap_012a:
            raise ConsolidationValidationError(
                f"[BAYAN-012G] Ambiguous overlap with BAYAN-012A Wave 001 targets: {overlap_012a[:5]}"
            )
        wave001_prefix_hits = sorted(
            cid for cid in rep_012g if cid.startswith(("BAYAN-011B", "BAYAN-011C"))
        )
        if wave001_prefix_hits:
            raise ConsolidationValidationError(
                f"[BAYAN-012G] Cannot target Wave 001 candidates: {wave001_prefix_hits[:5]}"
            )

    consolidated: List[Dict[str, Any]] = []
    revision_ledger: List[Dict[str, Any]] = []
    for orig in original_candidates:
        cid = orig["candidate_id"]
        if cid in rep_012a:
            new_rec = rep_012a[cid]
            src_name = "BAYAN-012A"
        elif cid in rep_012g:
            new_rec = rep_012g[cid]
            src_name = "BAYAN-012G"
        else:
            consolidated.append(orig)
            continue

        consolidated.append(new_rec)
        revision_ledger.append(
            {
                "candidate_id": cid,
                "annotation_id": orig.get("annotation_id"),
                "computed_passage_id": compute_safe_pid(orig),
                "replacement_source": src_name,
                "previous_review_status": orig.get("review_status"),
                "new_review_status": new_rec.get("review_status"),
                "previous_unresolved_fields": orig.get("unresolved_fields", []),
                "new_unresolved_fields": new_rec.get("unresolved_fields", []),
                "identity_verified": True,
                "exact_text_preserved": True,
                "previous_version": orig,
                "new_version": new_rec,
            }
        )

    if len(consolidated) != len(original_candidates):
        raise ConsolidationValidationError(
            f"Primary inventory size changed: {len(consolidated)} != {len(original_candidates)}"
        )

    return ConsolidationMergeResult(
        consolidated_candidates=consolidated,
        revision_ledger=revision_ledger,
        replaced_012a_ids=set(rep_012a.keys()),
        replaced_012g_ids=set(rep_012g.keys()),
    )


def _is_licensing_only_unresolved(uf: Sequence[str]) -> bool:
    return bool(uf) and all(
        x.startswith("source.license") or x.startswith("source.rights") for x in uf
    )


def _has_rights_or_provenance_restriction(rec: Dict[str, Any], commercial_outcome: str) -> bool:
    src = rec.get("source", {})
    if commercial_outcome != "ACCEPTED":
        return True
    if src.get("license_tier") != "COMMERCIAL_CORE":
        return True
    uf = rec.get("unresolved_fields") or []
    if any(x.startswith("source.license") or x.startswith("source.rights") for x in uf):
        return True
    for fe in rec.get("field_evidence", []):
        fp = fe.get("field_path", "")
        if fp.startswith("source.license") and fe.get("status") in ("DISPUTED", "UNSPECIFIED"):
            return True
    return False


def classify_and_compile(
    candidates: List[Dict[str, Any]],
    lexicon_ids: Set[str],
) -> Dict[str, Any]:
    """Run pinned Pydantic v2 compiler and separate eligibility categories."""
    orig_by_cid: Dict[str, Dict[str, Any]] = {c["candidate_id"]: c for c in candidates}
    test_copies: List[Dict[str, Any]] = []
    test_approved_cids: Set[str] = set()
    licensing_only_cleared_cids: Set[str] = set()

    pydantic_valid = 0
    pydantic_invalid = 0
    strict_counts: Counter = Counter()
    commercial_gate_counts: Counter = Counter()

    per_candidate_meta: Dict[str, Dict[str, Any]] = {}

    for orig in candidates:
        cid = orig["candidate_id"]
        schema_err: Optional[str] = None
        try:
            ReviewedCandidateRecord.model_validate(orig)
            pydantic_valid += 1
        except Exception as exc:
            pydantic_invalid += 1
            schema_err = str(exc)

        res_strict = compile_candidate(orig, lexicon_ids=lexicon_ids, commercial_release=False)
        strict_counts[res_strict.outcome] += 1

        tc = json.loads(json.dumps(orig))
        uf = list(tc.get("unresolved_fields") or [])
        has_oos = any(fe.get("status") == "OUT_OF_SCHEMA" for fe in tc.get("field_evidence", []))
        lic_only_uf = _is_licensing_only_unresolved(uf)

        if tc.get("review_status") == "NEEDS_REVIEW" and not has_oos and (not uf or lic_only_uf):
            tc["review_status"] = "APPROVED"
            test_approved_cids.add(cid)
            if lic_only_uf:
                tc["unresolved_fields"] = []
                licensing_only_cleared_cids.add(cid)

        res_comm = compile_candidate(tc, lexicon_ids=lexicon_ids, commercial_release=True)
        commercial_gate_counts[res_comm.outcome] += 1
        test_copies.append(tc)

        per_candidate_meta[cid] = {
            "schema_error": schema_err,
            "strict_outcome": res_strict.outcome,
            "commercial_outcome": res_comm.outcome,
            "has_oos": has_oos,
            "lic_only_uf": lic_only_uf,
            "rights_restricted": _has_rights_or_provenance_restriction(orig, res_comm.outcome),
        }

    compiled = compile_candidates(test_copies, lexicon_ids=lexicon_ids, commercial_release=False)

    # Restore original_candidate & attach isolation warnings
    for sc in compiled["sidecars"]:
        cid = sc.get("candidate_id")
        if cid in orig_by_cid:
            sc["original_candidate"] = orig_by_cid[cid]
        if cid in test_approved_cids:
            sc.setdefault("warnings", []).append(
                "PROVISIONAL_TEST_APPROVAL_ONLY: Original review_status was NEEDS_REVIEW; "
                "temporarily approved for internal technical testing only (not human/scientific approval)."
            )
        if cid in licensing_only_cleared_cids:
            sc.setdefault("warnings", []).append(
                "LICENSING_ONLY_UNRESOLVED: Original candidate had licensing-related unresolved_fields; "
                "internal research only, NOT cleared for commercial release."
            )

    for q in compiled["quarantined"]:
        cid = q.get("candidate_id")
        if cid in orig_by_cid:
            q["original_candidate"] = orig_by_cid[cid]

    # Classify into mutually exclusive primary technical buckets + rights restriction overlay
    buckets: Dict[str, List[Dict[str, Any]]] = {
        "technically_representable_research_candidates": [],
        "unresolved_linguistic_cases": [],
        "unsupported_schema_cases": [],
        "unexpected_technical_failures": [],
    }
    provenance_and_rights_restricted: List[Dict[str, Any]] = []

    quar_by_cid = {q["candidate_id"]: q for q in compiled["quarantined"]}
    for orig in candidates:
        cid = orig["candidate_id"]
        meta = per_candidate_meta[cid]
        if meta["rights_restricted"]:
            provenance_and_rights_restricted.append(
                {
                    "candidate_id": cid,
                    "license_tier": orig.get("source", {}).get("license_tier"),
                    "commercial_gate_outcome": meta["commercial_outcome"],
                    "unresolved_fields": orig.get("unresolved_fields", []),
                }
            )
        if cid not in quar_by_cid:
            buckets["technically_representable_research_candidates"].append(
                {
                    "candidate_id": cid,
                    "original_review_status": orig.get("review_status"),
                    "temporary_test_approved": cid in test_approved_cids,
                    "rights_restricted": meta["rights_restricted"],
                }
            )
        else:
            q = quar_by_cid[cid]
            reasons = q.get("reasons", [])
            reasons_joined = " | ".join(reasons)
            is_unsupported = (
                meta["has_oos"]
                or meta["schema_error"] is not None
                or "OUT_OF_SCHEMA" in reasons_joined
                or "CONTEXT_DEPENDENT" in reasons_joined
            )
            is_unresolved = orig.get("review_status") == "UNRESOLVED" or bool(
                orig.get("unresolved_fields")
            )
            entry = {
                "candidate_id": cid,
                "original_review_status": orig.get("review_status"),
                "unresolved_fields": orig.get("unresolved_fields", []),
                "quarantine_reasons": reasons,
            }
            if is_unsupported:
                buckets["unsupported_schema_cases"].append(entry)
            elif is_unresolved:
                buckets["unresolved_linguistic_cases"].append(entry)
            else:
                buckets["unexpected_technical_failures"].append(entry)

    return {
        "compiled": compiled,
        "test_approved_cids": test_approved_cids,
        "licensing_only_cleared_cids": licensing_only_cleared_cids,
        "pydantic_valid": pydantic_valid,
        "pydantic_invalid": pydantic_invalid,
        "strict_counts": dict(strict_counts),
        "commercial_gate_counts": dict(commercial_gate_counts),
        "buckets": buckets,
        "provenance_and_rights_restricted": provenance_and_rights_restricted,
        "per_candidate_meta": per_candidate_meta,
    }


def _classify_source_origin(rec: Dict[str, Any]) -> str:
    sp = rec.get("source", {}).get("stream_pool", "")
    if sp == "CANONICAL_SHAWAAHID_TRAIN_ONLY":
        return "SCHOLARLY_TEXTBOOK_REFERENCE"
    return "NATURALLY_OCCURRING_TEXT"


class _UnionFind:
    def __init__(self, items: Iterable[str]) -> None:
        self.parent: Dict[str, str] = {x: x for x in items}

    def find(self, x: str) -> str:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def _extract_arabic_lines_from_md(path: Path) -> List[str]:
    lines: List[str] = []
    for ln in path.read_text(encoding="utf-8").splitlines():
        s = re.sub(r"^[\-\*\d\.\>\s#`\|]+", "", ln.strip()).strip()
        if len(re.findall(r"[\u0600-\u06FF]", s)) >= 12:
            lines.append(s)
    return lines


def analyze_duplicates_and_leakage(
    primary_candidates: List[Dict[str, Any]],
    independent_eval_candidates: List[Dict[str, Any]],
    *,
    repo_root: Optional[Path] = None,
    reference_files: Optional[Dict[str, Path]] = None,
) -> Dict[str, Any]:
    """Deterministic duplicate, overlap, and leakage-group analysis."""
    uf = _UnionFind([c["candidate_id"] for c in primary_candidates])

    # Precompute normalized target and unit texts
    meta: Dict[str, Dict[str, Any]] = {}
    by_norm_target: Dict[str, List[str]] = defaultdict(list)
    by_norm_unit: Dict[str, List[str]] = defaultdict(list)
    by_doc_work: Dict[str, List[str]] = defaultdict(list)
    by_split_cluster: Dict[str, List[str]] = defaultdict(list)

    for rec in primary_candidates:
        cid = rec["candidate_id"]
        _, _, t_base = extract_target_unit(rec)
        nt = norm_ar(t_base)
        unit_norms = [norm_ar(u.get("text_display") or "") for u in rec.get("units", [])]
        unit_norms = [un for un in unit_norms if un]
        src = rec.get("source", {})
        dw = src.get("doc_work_id") or ""
        sc = src.get("split_cluster_id") or ""

        meta[cid] = {
            "candidate_id": cid,
            "norm_target": nt,
            "norm_units": unit_norms,
            "full_norm": " ".join(unit_norms),
            "doc_work_id": dw,
            "split_cluster_id": sc,
            "source_origin_class": _classify_source_origin(rec),
            "text_register": src.get("text_register"),
            "stream_pool": src.get("stream_pool"),
        }
        if nt:
            by_norm_target[nt].append(cid)
        for un in set(unit_norms):
            by_norm_unit[un].append(cid)
        if dw:
            by_doc_work[dw].append(cid)
        if sc:
            by_split_cluster[sc].append(cid)

    # Index external / independent eval / historical calibration references
    indep_by_norm_target: Dict[str, List[str]] = defaultdict(list)
    indep_by_norm_unit: Dict[str, List[str]] = defaultdict(list)
    for rec in independent_eval_candidates:
        cid = rec["candidate_id"]
        _, _, tb = extract_target_unit(rec)
        nt = norm_ar(tb)
        if nt:
            indep_by_norm_target[nt].append(cid)
        for u in rec.get("units", []):
            un = norm_ar(u.get("text_display") or "")
            if un:
                indep_by_norm_unit[un].append(cid)

    hist_by_norm: Dict[str, List[str]] = defaultdict(list)
    checked_reference_sources: List[str] = []
    inaccessible_reference_sources: List[str] = []
    if repo_root is not None:
        store_dirs = [
            repo_root / "data" / "samples",
            repo_root / "data" / "pilot_50",
            repo_root / "data" / "wild_batch_01",
            repo_root / "data" / "wild_batch_02",
            repo_root / "data" / "gold_batch_03",
        ]
        for sd in store_dirs:
            pp = sd / "passages.jsonl"
            if pp.is_file():
                checked_reference_sources.append(f"repo:{sd.name}")
                for obj in load_jsonl(pp):
                    for u in obj.get("units", []):
                        tb = u.get("text_base") or ""
                        if tb:
                            hist_by_norm[norm_ar(tb)].append(f"{sd.name}:{obj['passage_id']}")
        raw_p = repo_root / "data" / "raw_pool" / "passages_raw.jsonl"
        raw_pool_by_norm: Dict[str, List[str]] = defaultdict(list)
        if raw_p.is_file():
            checked_reference_sources.append("repo:raw_pool")
            for obj in load_jsonl(raw_p):
                for u in obj.get("units", []):
                    tb = u.get("text_base") or u.get("text_display") or ""
                    if tb:
                        raw_pool_by_norm[norm_ar(tb)].append(
                            f"raw_pool:{obj.get('passage_id') or obj.get('candidate_id')}"
                        )
    else:
        raw_pool_by_norm = defaultdict(list)

    for label, ref_path in sorted((reference_files or {}).items()):
        if not ref_path or not ref_path.is_file():
            inaccessible_reference_sources.append(label)
            continue
        checked_reference_sources.append(label)
        if ref_path.suffix == ".jsonl":
            for obj in load_jsonl(ref_path):
                rid = obj.get("passage_id") or obj.get("candidate_id") or label
                for u in obj.get("units", []):
                    tb = u.get("text_base") or u.get("text_display") or ""
                    if tb:
                        hist_by_norm[norm_ar(tb)].append(f"{label}:{rid}")
        else:
            for idx, line in enumerate(_extract_arabic_lines_from_md(ref_path), start=1):
                hist_by_norm[norm_ar(line)].append(f"{label}:line_{idx}")

    dup_groups: List[Dict[str, Any]] = []
    disposition_ledger: List[Dict[str, Any]] = []
    seen_pairs: Set[Tuple[str, str, str]] = set()

    def _add_group(kind: str, cids: List[str], detail: Dict[str, Any], disposition: str) -> None:
        sorted_cids = sorted(set(cids))
        for other in sorted_cids[1:]:
            uf.union(sorted_cids[0], other)
        dup_groups.append(
            {
                "overlap_kind": kind,
                "candidate_ids": sorted_cids,
                "disposition": disposition,
                "detail": detail,
            }
        )
        disposition_ledger.append(
            {
                "overlap_kind": kind,
                "candidate_ids": sorted_cids,
                "disposition": disposition,
                "action": "RETAIN_AND_GROUP_FOR_LEAKAGE_PREVENTION",
            }
        )

    # 1. Exact normalized-text duplicates
    for nt, cids in sorted(by_norm_target.items()):
        if len(cids) > 1:
            _add_group(
                "EXACT_NORMALIZED_TARGET",
                cids,
                {"normalized_text": nt},
                "RETAIN_AMBIGUOUS_DUPLICATE_IN_SAME_LEAKAGE_GROUP",
            )

    # 2. Shared contextual units (different candidates sharing any normalized unit)
    for un, cids in sorted(by_norm_unit.items()):
        if len(cids) > 1:
            _add_group(
                "SHARED_CONTEXTUAL_UNIT",
                cids,
                {"normalized_unit": un},
                "GROUP_IN_SAME_LEAKAGE_CLUSTER",
            )

    # 3. Shared source works (doc_work_id)
    for dw, cids in sorted(by_doc_work.items()):
        if len(cids) > 1:
            for other in cids[1:]:
                uf.union(cids[0], other)
            disposition_ledger.append(
                {
                    "overlap_kind": "SHARED_SOURCE_WORK",
                    "doc_work_id": dw,
                    "candidate_ids": sorted(cids),
                    "disposition": "GROUP_BY_DOC_WORK_ID",
                    "action": "KEEP_ALL_IN_SAME_SPLIT",
                }
            )

    # Historical split_cluster_id unioning
    for sc, cids in sorted(by_split_cluster.items()):
        if len(cids) > 1:
            for other in cids[1:]:
                uf.union(cids[0], other)

    # 4 & 5. Containment / prefix & near-duplicate textual variants (pairwise over primary)
    cids_sorted = sorted(meta.keys())
    for i in range(len(cids_sorted)):
        ca = cids_sorted[i]
        nta = meta[ca]["norm_target"]
        if not nta:
            continue
        for j in range(i + 1, len(cids_sorted)):
            cb = cids_sorted[j]
            ntb = meta[cb]["norm_target"]
            if not ntb or nta == ntb:
                continue
            shorter, longer = (nta, ntb) if len(nta) <= len(ntb) else (ntb, nta)
            if len(shorter) >= 15 and len(shorter.split()) >= 3 and shorter in longer:
                key = ("CONTAINMENT_OR_PREFIX", ca, cb)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    kind = (
                        "PREFIX_DUPLICATE"
                        if longer.startswith(shorter)
                        else "CONTAINMENT_DUPLICATE"
                    )
                    _add_group(
                        kind,
                        [ca, cb],
                        {"shorter": shorter, "longer": longer},
                        "RETAIN_AND_GROUP_FOR_LEAKAGE_PREVENTION",
                    )
                continue
            jac = tok_jaccard(nta, ntb)
            if jac >= 0.75:
                key = ("NEAR_DUPLICATE", ca, cb)
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    _add_group(
                        "NEAR_DUPLICATE_TEXT",
                        [ca, cb],
                        {"token_jaccard": round(jac, 4)},
                        "RETAIN_AND_GROUP_FOR_LEAKAGE_PREVENTION",
                    )

    # 6. Overlapping target spans within same passage / identical target unit
    by_pid: Dict[str, List[str]] = defaultdict(list)
    for rec in primary_candidates:
        by_pid[compute_safe_pid(rec)].append(rec["candidate_id"])
    for pid, cids in sorted(by_pid.items()):
        if len(cids) > 1 and pid != "<uncomputable>":
            _add_group(
                "OVERLAPPING_TARGET_SPAN_OR_SAME_PASSAGE",
                cids,
                {"computed_passage_id": pid},
                "RETAIN_AND_GROUP_FOR_LEAKAGE_PREVENTION",
            )

    # 7. Independent evaluation & calibration/historical overlaps
    reserved_cids: Set[str] = set()
    for cid in cids_sorted:
        nt = meta[cid]["norm_target"]
        indep_hits = set(indep_by_norm_target.get(nt, []))
        for un in meta[cid]["norm_units"]:
            indep_hits.update(indep_by_norm_unit.get(un, []))
        hist_hits = set(hist_by_norm.get(nt, []))
        if indep_hits:
            reserved_cids.add(cid)
            dup_groups.append(
                {
                    "overlap_kind": "INDEPENDENT_EVAL_OVERLAP",
                    "candidate_ids": [cid],
                    "independent_eval_ids": sorted(indep_hits),
                    "disposition": "RESERVE_FROM_INDEPENDENT_EVAL_VIEW",
                }
            )
            disposition_ledger.append(
                {
                    "overlap_kind": "INDEPENDENT_EVAL_OVERLAP",
                    "candidate_ids": [cid],
                    "independent_eval_ids": sorted(indep_hits),
                    "disposition": "RESERVE_FROM_INDEPENDENT_EVAL_VIEW",
                    "action": "MARK_RESERVED_FROM_INDEPENDENT_EVAL",
                }
            )
        if hist_hits:
            reserved_cids.add(cid)
            dup_groups.append(
                {
                    "overlap_kind": "HISTORICAL_OR_CALIBRATION_OVERLAP",
                    "candidate_ids": [cid],
                    "external_references": sorted(hist_hits)[:10],
                    "disposition": "RESERVE_FROM_INDEPENDENT_EVAL_VIEW",
                }
            )

    # Connected-component leakage groups
    groups_by_root: Dict[str, List[str]] = defaultdict(list)
    for cid in cids_sorted:
        groups_by_root[uf.find(cid)].append(cid)

    cid_to_leakage_group: Dict[str, str] = {}
    leakage_groups: List[Dict[str, Any]] = []
    for idx, (root, members) in enumerate(sorted(groups_by_root.items()), start=1):
        lg_id = f"LG-{idx:04d}"
        members_sorted = sorted(members)
        for m in members_sorted:
            cid_to_leakage_group[m] = lg_id
        origins = sorted({meta[m]["source_origin_class"] for m in members_sorted})
        works = sorted({meta[m]["doc_work_id"] for m in members_sorted if meta[m]["doc_work_id"]})
        is_reserved = any(m in reserved_cids for m in members_sorted)
        leakage_groups.append(
            {
                "leakage_group_id": lg_id,
                "member_count": len(members_sorted),
                "candidate_ids": members_sorted,
                "doc_work_ids": works,
                "source_origin_classes": origins,
                "reserved_from_independent_eval": is_reserved,
            }
        )

    exact_dup_group_sizes = {
        cid: len(by_norm_target.get(meta[cid]["norm_target"], [cid]))
        for cid in cids_sorted
    }

    return {
        "duplicate_groups": dup_groups,
        "disposition_ledger": disposition_ledger,
        "leakage_groups": leakage_groups,
        "cid_to_leakage_group": cid_to_leakage_group,
        "reserved_cids": reserved_cids,
        "exact_dup_group_sizes": exact_dup_group_sizes,
        "checked_reference_sources": sorted(set(checked_reference_sources)),
        "inaccessible_reference_sources": sorted(set(inaccessible_reference_sources)),
        "meta": meta,
    }


def _assign_leakage_aware_splits(
    leakage_groups: List[Dict[str, Any]],
    frozen_holdout_lg_ids: Optional[Set[str]] = None,
    frozen_dev_lg_ids: Optional[Set[str]] = None,
) -> Dict[str, str]:
    """Deterministically assign each leakage_group_id to train / dev / test_provisional.

    Any leakage group in `frozen_holdout_lg_ids` is unconditionally pinned to
    `test_provisional`, and any in `frozen_dev_lg_ids` (not in holdout) is
    unconditionally pinned to `dev`, preventing silent split drift.
    """
    assignments: Dict[str, str] = {}
    natural_unreserved: List[Dict[str, Any]] = []
    pinned_holdouts = frozen_holdout_lg_ids or set()
    pinned_devs = (frozen_dev_lg_ids or set()) - pinned_holdouts
    test_acc = 0
    dev_acc = 0

    for lg in leakage_groups:
        lg_id = lg["leakage_group_id"]
        origins = set(lg["source_origin_classes"])
        if lg_id in pinned_holdouts:
            assignments[lg_id] = "test_provisional"
            test_acc += lg["member_count"]
        elif lg_id in pinned_devs:
            assignments[lg_id] = "dev"
            dev_acc += lg["member_count"]
        elif lg["reserved_from_independent_eval"] or origins == {"SCHOLARLY_TEXTBOOK_REFERENCE"} or (
            "SCHOLARLY_TEXTBOOK_REFERENCE" in origins
        ):
            assignments[lg_id] = "train"
        else:
            natural_unreserved.append(lg)

    # Deterministic hash-ordered assignment (~70% train, ~15% dev, ~15% test_provisional)
    natural_sorted = sorted(
        natural_unreserved,
        key=lambda g: hashlib.sha256(g["leakage_group_id"].encode("utf-8")).hexdigest(),
    )
    total_members = sum(g["member_count"] for g in natural_sorted) + test_acc + dev_acc
    dev_target = round(total_members * 0.15)
    test_target = round(total_members * 0.15)

    for g in natural_sorted:
        lg_id = g["leakage_group_id"]
        cnt = g["member_count"]
        if test_acc < test_target:
            assignments[lg_id] = "test_provisional"
            test_acc += cnt
        elif dev_acc < dev_target:
            assignments[lg_id] = "dev"
            dev_acc += cnt
        else:
            assignments[lg_id] = "train"

    return assignments


def _compute_tashbih_completeness(frame: Dict[str, Any]) -> str:
    scope = frame.get("scope")
    if scope in ("TAMTHILI", "DIMNI"):
        return str(scope)
    pairings = frame.get("pairings", [])
    has_adat = ((frame.get("shared_adat") or {}).get("realization") == "SURFACE") or any(
        (p.get("pair_adat") or {}).get("realization") == "SURFACE" for p in pairings
    )
    has_wajh = ((frame.get("shared_wajh") or {}).get("realization") == "SURFACE") or any(
        (p.get("pair_wajh") or {}).get("realization") == "SURFACE" for p in pairings
    )
    if has_adat and has_wajh:
        return "MURSAL_MUFASSAL"
    if has_adat and not has_wajh:
        return "MURSAL_MUJMAL"
    if not has_adat and has_wajh:
        return "MUAKKAD_MUFASSAL"
    return "BALIGH"


def _compute_istiara_extension_class(frame: Dict[str, Any]) -> str:
    kinds = {e.get("kind") for e in frame.get("extensions", []) if e.get("kind")}
    if not kinds:
        return "MUTLAQA"
    if kinds == {"TARSHIH"}:
        return "MURASHSHAHA"
    if kinds == {"TAJRID"}:
        return "MUJARRADA"
    return "MUTLAQA_BI_TARSHIH_WA_TAJRID"


def _extract_subtype_dimensions(frame: Dict[str, Any]) -> Dict[str, Any]:
    ft = frame.get("frame_type")
    if ft == "TASHBIH":
        return {
            "scope": frame.get("scope"),
            "pairing_topology": frame.get("pairing_topology"),
            "adat_pos": frame.get("adat_pos"),
            "computed_completeness": _compute_tashbih_completeness(frame),
            "baligh_syntaxes": [
                {"pair_id": p.get("pair_id"), "baligh_syntax": p.get("baligh_syntax")}
                for p in frame.get("pairings", [])
                if p.get("baligh_syntax") is not None
            ],
        }
    if ft == "ISTIARA":
        return {
            "mention_mode": frame.get("mention_mode"),
            "locus_morphology": frame.get("locus_morphology"),
            "computed_extension_class": _compute_istiara_extension_class(frame),
        }
    if ft == "MAJAZ_MURSAL":
        mhm = frame.get("mana_haqiqi_murad") or {}
        return {
            "alaqa": frame.get("alaqa"),
            "mana_haqiqi_murad_gloss_ar": mhm.get("concept_gloss_ar"),
            "mana_haqiqi_murad_category": mhm.get("category"),
        }
    if ft == "MAJAZ_AQLI":
        return {"isnad_alaqa": frame.get("isnad_alaqa")}
    if ft == "KINAYA":
        tgt = frame.get("target") or {}
        tk = tgt.get("target_kind")
        gloss = (
            tgt.get("implied_sifa_gloss_ar")
            or tgt.get("implied_mawsuf_gloss_ar")
            or tgt.get("proposition_gloss_ar")
        )
        cat = tgt.get("implied_sifa_category") or tgt.get("implied_mawsuf_category")
        return {
            "target_kind": tk,
            "inference_tier": frame.get("inference_tier"),
            "implied_gloss_ar": gloss,
            "implied_category": cat,
            "polarity": tgt.get("polarity"),
        }
    return {}


def _iter_frame_arguments(
    frame: Dict[str, Any]
) -> Iterable[Tuple[str, Optional[str], Dict[str, Any]]]:
    """Yield (role_name, pair_id_or_none, argument_dict) from a compiled frame."""
    ft = frame.get("frame_type")
    if ft == "TASHBIH":
        for k in ("shared_adat", "shared_wajh"):
            if isinstance(frame.get(k), dict):
                yield k, None, frame[k]
        for pr in frame.get("pairings", []):
            pid = pr.get("pair_id")
            for pk in ("mushabbah", "mushabbah_bihi", "pair_adat", "pair_wajh"):
                if isinstance(pr.get(pk), dict):
                    yield pk, pid, pr[pk]
    elif ft == "ISTIARA":
        for k in ("lafz_mustaar", "mustaar_lahu", "mustaar_minhu", "lazima_takhyiliyya", "jami"):
            if isinstance(frame.get(k), dict):
                yield k, None, frame[k]
    elif ft == "MAJAZ_MURSAL":
        for k in ("lafz_majazi", "mana_haqiqi_murad"):
            if isinstance(frame.get(k), dict):
                yield k, None, frame[k]
    elif ft == "MAJAZ_AQLI":
        for k in ("musnad", "musnad_ilayhi_zahir", "musnad_ilayhi_haqiqi"):
            if isinstance(frame.get(k), dict):
                yield k, None, frame[k]
    elif ft == "KINAYA":
        if isinstance(frame.get("makni_bihi_surface"), dict):
            yield "makni_bihi_surface", None, frame["makni_bihi_surface"]
        tgt = frame.get("target") or {}
        for k in (
            "mawsuf_bearer",
            "explicit_sifa",
            "explicit_locus_container",
            "mawsuf_anchor",
            "relational_predicate",
        ):
            if isinstance(tgt.get(k), dict):
                yield f"target.{k}", None, tgt[k]


def _extract_locus_unit_ids(loc: Dict[str, Any]) -> List[str]:
    return sorted({sl["unit_id"] for sl in loc.get("locus_slices", []) if sl.get("unit_id")})


def build_experimental_exports(
    compiled: Dict[str, Any],
    leakage_info: Dict[str, Any],
    per_candidate_meta: Dict[str, Dict[str, Any]],
    test_approved_cids: Set[str],
    out_dir: Path,
    *,
    isolate_holdout_from_cv: bool = False,
    frozen_holdout_passage_ids: Optional[Set[str]] = None,
    frozen_dev_passage_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Generate 5 schema-exact internal research exports + split, CV & distribution reports."""
    exports_dir = out_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)

    passages_by_pid = {
        p.passage_id: p.model_dump(mode="json", exclude_none=True)
        for p in compiled["passages"]
    }
    sidecar_by_aid = {
        (s.get("compiled_annotation_id") or s.get("annotation_id")): s
        for s in compiled["sidecars"]
        if (s.get("compiled_annotation_id") or s.get("annotation_id"))
    }

    cid_to_lg = leakage_info["cid_to_leakage_group"]
    frozen_holdout_lg_ids: Set[str] = set()
    frozen_dev_lg_ids: Set[str] = set()
    if frozen_holdout_passage_ids or frozen_dev_passage_ids:
        for ann in compiled["annotations"]:
            ad = ann.model_dump(mode="json", exclude_none=True)
            sc = sidecar_by_aid.get(ad["annotation_id"]) or {}
            cid = sc.get("candidate_id") or ad["annotation_id"]
            if cid not in cid_to_lg:
                continue
            if frozen_holdout_passage_ids and ad["passage_id"] in frozen_holdout_passage_ids:
                frozen_holdout_lg_ids.add(cid_to_lg[cid])
            if frozen_dev_passage_ids and ad["passage_id"] in frozen_dev_passage_ids:
                frozen_dev_lg_ids.add(cid_to_lg[cid])

    split_assignments = _assign_leakage_aware_splits(
        leakage_info["leakage_groups"],
        frozen_holdout_lg_ids=frozen_holdout_lg_ids,
        frozen_dev_lg_ids=frozen_dev_lg_ids,
    )
    reserved_cids = leakage_info["reserved_cids"]
    exact_dup_sizes = leakage_info.get("exact_dup_group_sizes", {})
    cand_meta = leakage_info["meta"]

    task1_rows: List[Dict[str, Any]] = []
    task2_rows: List[Dict[str, Any]] = []
    task3_rows: List[Dict[str, Any]] = []
    task4_rows: List[Dict[str, Any]] = []
    task5_rows: List[Dict[str, Any]] = []

    family_counts: Counter = Counter()
    register_counts: Counter = Counter()
    origin_counts: Counter = Counter()
    split_counts: Counter = Counter()
    label_counts: Counter = Counter()

    per_split_dist: Dict[str, Dict[str, Counter]] = defaultdict(
        lambda: {
            "labels": Counter(),
            "families": Counter(),
            "text_registers": Counter(),
            "source_origin_classes": Counter(),
        }
    )

    for ann in compiled["annotations"]:
        ad = ann.model_dump(mode="json", exclude_none=True)
        pid = ad["passage_id"]
        aid = ad["annotation_id"]
        sc = sidecar_by_aid.get(aid) or {}
        cid = sc.get("candidate_id") or aid
        orig_cand = sc.get("original_candidate") or {}
        orig_review = orig_cand.get("review_status", "UNKNOWN")
        lg_id = cid_to_lg.get(cid, "LG-UNGROUPED")
        split_name = split_assignments.get(lg_id, "train")
        origin_cls = cand_meta.get(cid, {}).get("source_origin_class", "NATURALLY_OCCURRING_TEXT")
        passage = passages_by_pid.get(pid, {})
        target_uid = ad["target_unit_id"]
        units_list = passage.get("units", [])
        target_unit = next(
            (u for u in units_list if u.get("unit_id") == target_uid),
            {},
        )
        reg = passage.get("text_register", "UNKNOWN")
        dup_sz = max(1, int(exact_dup_sizes.get(cid, 1)))
        rep_weight = round(1.0 / dup_sz, 6)

        uncertain_evidence = [
            {"field_path": fe.get("field_path"), "status": fe.get("status")}
            for fe in orig_cand.get("field_evidence", [])
            if fe.get("status") in ("DISPUTED", "UNSPECIFIED", "ANNOTATOR_INFERRED")
        ]
        uncertainty_meta = {
            "original_review_status": orig_review,
            "temporary_test_approval": cid in test_approved_cids,
            "rights_restricted": per_candidate_meta.get(cid, {}).get("rights_restricted", False),
            "reserved_from_independent_eval": cid in reserved_cids,
            "interpretation_count": len(ad.get("interpretations", [])),
            "non_explicit_evidence": uncertain_evidence,
        }

        is_lit = sum(len(it.get("loci", [])) for it in ad.get("interpretations", [])) == 0
        label = "LITERAL_NEGATIVE" if is_lit else "FIGURATIVE"
        label_counts[label] += 1
        register_counts[reg] += 1
        origin_counts[origin_cls] += 1
        split_counts[split_name] += 1

        per_split_dist[split_name]["labels"][label] += 1
        per_split_dist[split_name]["text_registers"][reg] += 1
        per_split_dist[split_name]["source_origin_classes"][origin_cls] += 1

        base_header = {
            "candidate_id": cid,
            "annotation_id": aid,
            "passage_id": pid,
            "target_unit_id": target_uid,
            "text_display": target_unit.get("text_display", ""),
            "text_base": target_unit.get("text_base", ""),
            "units": units_list,
            "text_register": reg,
            "source_origin_class": origin_cls,
            "leakage_group_id": lg_id,
            "proposed_split": split_name,
            "representative_weight": rep_weight,
            "uncertainty_metadata": uncertainty_meta,
        }

        # Task 1: Figurative vs Literal
        task1_rows.append(
            {
                **base_header,
                "label": label,
                "hard_negative_cues": ad.get("hard_negative_cues", []),
            }
        )

        # Build deterministic primary-analysis training view (interpretation_rank==1, analysis.rank==1)
        # AND preserve all alternatives separately.
        interps = ad.get("interpretations", [])
        primary_families: Set[str] = set()
        all_families: Set[str] = set()
        primary_subtype_dims: List[Dict[str, Any]] = []
        primary_loci: List[Dict[str, Any]] = []
        primary_explicit: List[Dict[str, Any]] = []
        primary_implicit: List[Dict[str, Any]] = []
        all_loci: List[Dict[str, Any]] = []
        all_explicit: List[Dict[str, Any]] = []
        all_implicit: List[Dict[str, Any]] = []

        for interp in interps:
            irank = interp.get("interpretation_rank", 1)
            stable_interp_id = f"{aid}:i{irank}"
            is_primary_interp = irank == 1
            for loc in interp.get("loci", []):
                lid = loc.get("locus_id")
                loc_unit_ids = _extract_locus_unit_ids(loc)
                analyses_out: List[Dict[str, Any]] = []
                for an in loc.get("analyses", []):
                    arank = an.get("rank", 1)
                    stable_an_id = f"{stable_interp_id}:{lid}:a{arank}"
                    is_primary_an = is_primary_interp and arank == 1
                    fr = an.get("frame", {})
                    ft = fr.get("frame_type")
                    if ft:
                        all_families.add(ft)
                        family_counts[ft] += 1
                        if is_primary_an:
                            primary_families.add(ft)
                            per_split_dist[split_name]["families"][ft] += 1
                    sdims = _extract_subtype_dimensions(fr)
                    if sdims and is_primary_an:
                        primary_subtype_dims.append(
                            {
                                "interpretation_rank": irank,
                                "analysis_rank": arank,
                                "locus_id": lid,
                                "frame_type": ft,
                                **sdims,
                            }
                        )
                    analyses_out.append(
                        {
                            "analysis_id": stable_an_id,
                            "rank": arank,
                            "school_basis": an.get("school_basis"),
                            "novelty_tier": an.get("novelty_tier"),
                            "frame_type": ft,
                            "subtype_dimensions": sdims,
                        }
                    )

                    for role_name, pair_id, arg in _iter_frame_arguments(fr):
                        real = arg.get("realization")
                        if real == "NOT_APPLICABLE":
                            continue
                        if real == "SURFACE":
                            item = {
                                "interpretation_rank": irank,
                                "interpretation_id": stable_interp_id,
                                "locus_id": lid,
                                "analysis_rank": arank,
                                "analysis_id": stable_an_id,
                                "frame_type": ft,
                                "role": role_name,
                                "pair_id": pair_id,
                                "realization": real,
                                "head_slice": arg.get("head_slice"),
                                "extent_slices": arg.get("extent_slices", []),
                                "coref_clitic_slices": arg.get("coref_clitic_slices", []),
                            }
                            all_explicit.append(item)
                            if is_primary_an:
                                primary_explicit.append(item)
                        elif real == "COVERT_PRONOUN":
                            item = {
                                "interpretation_rank": irank,
                                "interpretation_id": stable_interp_id,
                                "locus_id": lid,
                                "analysis_rank": arank,
                                "analysis_id": stable_an_id,
                                "frame_type": ft,
                                "role": role_name,
                                "pair_id": pair_id,
                                "realization": real,
                                "governor_slice": arg.get("governor_slice"),
                                "coref_clitic_slices": arg.get("coref_clitic_slices", []),
                                "category": arg.get("category"),
                                "concept_gloss_ar": arg.get("concept_gloss_ar"),
                            }
                            all_explicit.append(item)
                            if is_primary_an:
                                primary_explicit.append(item)
                        elif real == "ELIDED_CONCEPT":
                            item = {
                                "interpretation_rank": irank,
                                "interpretation_id": stable_interp_id,
                                "locus_id": lid,
                                "analysis_rank": arank,
                                "analysis_id": stable_an_id,
                                "frame_type": ft,
                                "role": role_name,
                                "pair_id": pair_id,
                                "realization": real,
                                "category": arg.get("category"),
                                "concept_gloss_ar": arg.get("concept_gloss_ar"),
                                "nested_locus_id": arg.get("nested_locus_id"),
                            }
                            all_implicit.append(item)
                            if is_primary_an:
                                primary_implicit.append(item)

                    # Qarina anchors as explicit surface evidence when present
                    qar = fr.get("qarina")
                    if isinstance(qar, dict) and qar.get("anchor_slices"):
                        q_item = {
                            "interpretation_rank": irank,
                            "interpretation_id": stable_interp_id,
                            "locus_id": lid,
                            "analysis_rank": arank,
                            "analysis_id": stable_an_id,
                            "frame_type": ft,
                            "role": "qarina_anchor",
                            "pair_id": None,
                            "realization": "SURFACE",
                            "extent_slices": qar.get("anchor_slices", []),
                            "clue_nature": qar.get("clue_nature"),
                            "blocks_literal_meaning": qar.get("blocks_literal_meaning"),
                            "explanation_ar": qar.get("explanation_ar"),
                        }
                        all_explicit.append(q_item)
                        if is_primary_an:
                            primary_explicit.append(q_item)

                    # Istiara extensions (TARSHIH / TAJRID) as explicit surface components
                    for ext in fr.get("extensions", []):
                        if ext.get("slices"):
                            ext_item = {
                                "interpretation_rank": irank,
                                "interpretation_id": stable_interp_id,
                                "locus_id": lid,
                                "analysis_rank": arank,
                                "analysis_id": stable_an_id,
                                "frame_type": ft,
                                "role": f"extension_{str(ext.get('kind', '')).lower()}",
                                "pair_id": None,
                                "realization": "SURFACE",
                                "extension_kind": ext.get("kind"),
                                "extent_slices": ext.get("slices", []),
                                "gloss_ar": ext.get("gloss_ar"),
                            }
                            all_explicit.append(ext_item)
                            if is_primary_an:
                                primary_explicit.append(ext_item)

                loc_entry = {
                    "interpretation_rank": irank,
                    "interpretation_id": stable_interp_id,
                    "locus_id": lid,
                    "unit_ids": loc_unit_ids,
                    "locus_slices": loc.get("locus_slices", []),
                    "context_sufficiency": loc.get("context_sufficiency"),
                    "single_sentence_fallback": loc.get("single_sentence_fallback"),
                    "analyses": analyses_out,
                }
                all_loci.append(loc_entry)
                if is_primary_interp:
                    primary_loci.append(
                        {
                            **loc_entry,
                            "analyses": [a for a in analyses_out if a["rank"] == 1],
                        }
                    )

        alt_interps = [it for it in interps if it.get("interpretation_rank", 1) > 1]
        alt_analyses_in_primary = [
            {
                "locus_id": loc.get("locus_id"),
                "alternative_analyses": [
                    a for a in loc.get("analyses", []) if a.get("rank", 1) > 1
                ],
            }
            for it in interps
            if it.get("interpretation_rank", 1) == 1
            for loc in it.get("loci", [])
            if any(a.get("rank", 1) > 1 for a in loc.get("analyses", []))
        ]

        # Task 2: Multi-label rhetorical family classification
        task2_rows.append(
            {
                **base_header,
                "primary_view": {
                    "families": sorted(primary_families),
                    "subtype_dimensions": primary_subtype_dims,
                },
                "all_families": sorted(all_families),
                "alternative_interpretations": alt_interps,
                "alternative_analyses": alt_analyses_in_primary,
                "full_interpretations": interps,
            }
        )

        # Task 3: Typed figurative locus extraction (nested/overlapping spans preserved)
        task3_rows.append(
            {
                **base_header,
                "primary_view": {"loci": primary_loci},
                "all_loci": all_loci,
                "alternative_interpretations": alt_interps,
                "alternative_analyses": alt_analyses_in_primary,
                "full_interpretations": interps,
            }
        )

        # Task 4: Explicit surface component extraction
        task4_rows.append(
            {
                **base_header,
                "primary_view": {"explicit_components": primary_explicit},
                "all_explicit_components": all_explicit,
                "alternative_interpretations": alt_interps,
                "alternative_analyses": alt_analyses_in_primary,
                "full_interpretations": interps,
            }
        )

        # Task 5: Implicit conceptual component prediction (never fabricated surface spans)
        task5_rows.append(
            {
                **base_header,
                "primary_view": {"implicit_components": primary_implicit},
                "all_implicit_components": all_implicit,
                "alternative_interpretations": alt_interps,
                "alternative_analyses": alt_analyses_in_primary,
                "full_interpretations": interps,
            }
        )

    write_jsonl(exports_dir / "task1_figurative_vs_literal.jsonl", task1_rows)
    write_jsonl(exports_dir / "task2_rhetorical_family_multilabel.jsonl", task2_rows)
    write_jsonl(exports_dir / "task3_typed_locus_extraction.jsonl", task3_rows)
    write_jsonl(exports_dir / "task4_explicit_surface_components.jsonl", task4_rows)
    write_jsonl(exports_dir / "task5_implicit_conceptual_components.jsonl", task5_rows)

    fidelity_report = validate_export_fidelity(
        compiled=compiled,
        task1_rows=task1_rows,
        task3_rows=task3_rows,
        task4_rows=task4_rows,
        task5_rows=task5_rows,
    )
    (out_dir / "export_fidelity_validation_report.json").write_text(
        json.dumps(fidelity_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    split_manifest = {
        "policy": {
            "grouping": "Connected components over doc_work_id, split_cluster_id, exact/prefix/containment/near-duplicate text, shared contextual units, and overlapping passage spans.",
            "scholarly_vs_natural": "SCHOLARLY_TEXTBOOK_REFERENCE (CANONICAL_SHAWAAHID_TRAIN_ONLY) isolated to train; NATURALLY_OCCURRING_TEXT eligible for train/dev/test_provisional unless reserved.",
            "benchmark_and_eval_reservation": "Records overlapping BAYAN-011D independent evaluation or historical/calibration stores are reserved from test_provisional and any future independent evaluation view.",
            "duplicate_weighting": "Archival inventory preserves all duplicates and conflicting interpretations; training rows include representative_weight = 1 / exact_normalized_target_group_size to prevent duplicate overweighting.",
            "gold_standard_disclaimer": "Existing AI-reviewed annotations are provisional research candidates and do NOT constitute an untouched human gold-standard test set.",
        },
        "total_compiled_records": len(task1_rows),
        "split_counts": dict(split_counts),
        "leakage_groups_total": len(leakage_info["leakage_groups"]),
        "checked_reference_sources": leakage_info.get("checked_reference_sources", []),
        "inaccessible_reference_sources": leakage_info.get("inaccessible_reference_sources", []),
        "leakage_group_assignments": [
            {
                **lg,
                "assigned_split": split_assignments.get(lg["leakage_group_id"], "train"),
            }
            for lg in leakage_info["leakage_groups"]
        ],
    }
    (out_dir / "proposed_split_manifest.json").write_text(
        json.dumps(split_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    per_split_report = {
        "total_compiled_records": len(task1_rows),
        "provisional_disclaimer": "All existing AI-reviewed evaluation splits are provisional internal research views, NOT an untouched human gold-standard test set.",
        "splits": {
            sp: {
                "total": sum(d["labels"].values()),
                "labels": dict(d["labels"]),
                "primary_families": dict(d["families"]),
                "text_registers": dict(d["text_registers"]),
                "source_origin_classes": dict(d["source_origin_classes"]),
            }
            for sp, d in sorted(per_split_dist.items())
        },
    }
    (out_dir / "per_split_distribution_report.json").write_text(
        json.dumps(per_split_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # Grouped 5-fold CV manifest over eligible unreserved natural-text leakage groups
    compiled_cids = {r["candidate_id"] for r in task1_rows}
    eligible_natural_groups = [
        lg
        for lg in leakage_info["leakage_groups"]
        if not lg["reserved_from_independent_eval"]
        and "SCHOLARLY_TEXTBOOK_REFERENCE" not in lg["source_origin_classes"]
        and (not isolate_holdout_from_cv or split_assignments.get(lg["leakage_group_id"]) != "test_provisional")
        and any(c in compiled_cids for c in lg["candidate_ids"])
    ]
    n_folds = 5 if len(eligible_natural_groups) >= 5 else 0
    cv_folds: List[Dict[str, Any]] = []
    if n_folds == 5:
        sorted_el = sorted(
            eligible_natural_groups,
            key=lambda g: (-g["member_count"], g["leakage_group_id"]),
        )
        fold_buckets: List[List[Dict[str, Any]]] = [[] for _ in range(5)]
        fold_sizes = [0] * 5
        for g in sorted_el:
            min_f = min(range(5), key=lambda i: (fold_sizes[i], i))
            fold_buckets[min_f].append(g)
            fold_sizes[min_f] += sum(1 for c in g["candidate_ids"] if c in compiled_cids)
        for fi, grp_list in enumerate(fold_buckets):
            cids_in_fold = [
                c for g in grp_list for c in g["candidate_ids"] if c in compiled_cids
            ]
            cv_folds.append(
                {
                    "fold": fi,
                    "leakage_group_ids": [g["leakage_group_id"] for g in grp_list],
                    "record_count": len(cids_in_fold),
                    "candidate_ids": cids_in_fold,
                }
            )
    holdout_lgs = {lg_id for lg_id, sp in split_assignments.items() if sp == "test_provisional"}
    reserved_lgs = {lg["leakage_group_id"] for lg in leakage_info["leakage_groups"] if lg["reserved_from_independent_eval"]}
    train_lgs = {lg_id for lg_id, sp in split_assignments.items() if sp == "train"}
    dev_lgs = {lg_id for lg_id, sp in split_assignments.items() if sp == "dev"}
    cv_all_lgs = {lg_id for f in cv_folds for lg_id in f["leakage_group_ids"]}
    grouped_cv_manifest = {
        "feasible": n_folds == 5,
        "num_folds": n_folds,
        "eligible_leakage_groups": len(eligible_natural_groups),
        "eligible_records": sum(f["record_count"] for f in cv_folds),
        "frozen_holdout_isolated": isolate_holdout_from_cv,
        "frozen_holdout_policy": (
            "No test_provisional holdout record or reserved independent evaluation leakage group may enter training, tuning, feature fitting, lexicon construction, or CV training."
            if isolate_holdout_from_cv
            else "Legacy v0.1 CV view."
        ),
        "leakage_group_intersections": {
            "train_vs_dev": len(train_lgs & dev_lgs),
            "train_vs_test_provisional": len(train_lgs & holdout_lgs),
            "dev_vs_test_provisional": len(dev_lgs & holdout_lgs),
            "cv_vs_test_provisional": len(cv_all_lgs & holdout_lgs),
            "cv_vs_reserved_independent_eval": len(cv_all_lgs & reserved_lgs),
            "pairwise_cv_fold_intersections": sum(
                len(set(cv_folds[i]["leakage_group_ids"]) & set(cv_folds[j]["leakage_group_ids"]))
                for i in range(len(cv_folds))
                for j in range(i + 1, len(cv_folds))
            ),
        },
        "exclusion_policy": "Excludes SCHOLARLY_TEXTBOOK_REFERENCE, test_provisional holdout (when isolated), and any leakage group overlapping independent evaluation or calibration/historical stores.",
        "provisional_disclaimer": "Provisional internal research CV folds over AI-reviewed candidates; not an untouched human gold-standard test set.",
        "folds": cv_folds,
    }
    (out_dir / "grouped_cv_manifest.json").write_text(
        json.dumps(grouped_cv_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    dist_report = {
        "total_compiled_records": len(task1_rows),
        "figurative_vs_literal_counts": dict(label_counts),
        "rhetorical_family_analysis_counts": dict(family_counts),
        "text_register_counts": dict(register_counts),
        "source_origin_class_counts": dict(origin_counts),
        "proposed_split_counts": dict(split_counts),
        "task_export_counts": {
            "task1_figurative_vs_literal": len(task1_rows),
            "task2_rhetorical_family_multilabel": len(task2_rows),
            "task3_typed_locus_extraction": len(task3_rows),
            "task4_explicit_surface_components": len(task4_rows),
            "task5_implicit_conceptual_components": len(task5_rows),
        },
    }
    (out_dir / "class_register_distribution_report.json").write_text(
        json.dumps(dist_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        "split_manifest": split_manifest,
        "distribution_report": dist_report,
        "per_split_report": per_split_report,
        "grouped_cv_manifest": grouped_cv_manifest,
        "fidelity_report": fidelity_report,
    }


def validate_export_fidelity(
    *,
    compiled: Dict[str, Any],
    task1_rows: List[Dict[str, Any]],
    task3_rows: List[Dict[str, Any]],
    task4_rows: List[Dict[str, Any]],
    task5_rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Verify 100% span, offset, substring, role, and component-count fidelity."""
    passages_by_pid = {
        p.passage_id: p.model_dump(mode="json", exclude_none=True)
        for p in compiled["passages"]
    }
    source_counts: Counter = Counter()
    source_loci_total = 0
    for ann in compiled["annotations"]:
        ad = ann.model_dump(mode="json", exclude_none=True)
        for it in ad.get("interpretations", []):
            for loc in it.get("loci", []):
                source_loci_total += 1
                for an in loc.get("analyses", []):
                    fr = an.get("frame", {})
                    ft = fr.get("frame_type")
                    for role_name, _pair_id, arg in _iter_frame_arguments(fr):
                        real = arg.get("realization")
                        if real != "NOT_APPLICABLE":
                            source_counts[(ft, role_name, real)] += 1
                    qar = fr.get("qarina")
                    if isinstance(qar, dict) and qar.get("anchor_slices"):
                        source_counts[(ft, "qarina_anchor", "SURFACE")] += 1
                    for ext in fr.get("extensions", []):
                        if ext.get("slices"):
                            source_counts[(ft, f"extension_{str(ext.get('kind', '')).lower()}", "SURFACE")] += 1

    exported_counts: Counter = Counter()
    exported_loci_total = 0
    total_slices_checked = 0
    slice_errors: List[str] = []
    empty_positive_loci = 0
    empty_surface_anchors = 0
    fabricated_implicit_spans = 0

    def _check_slice(sl: Any, units_by_id: Dict[str, Dict[str, Any]], ctx: str) -> None:
        nonlocal total_slices_checked
        if not isinstance(sl, dict):
            slice_errors.append(f"{ctx}: slice is not dict")
            return
        total_slices_checked += 1
        uid = sl.get("unit_id")
        if uid not in units_by_id:
            slice_errors.append(f"{ctx}: unknown unit_id '{uid}'")
            return
        tb = units_by_id[uid].get("text_base", "")
        st, en = sl.get("start", -1), sl.get("end", -1)
        if not (0 <= st < en <= len(tb)):
            slice_errors.append(f"{ctx}: invalid bounds [{st}, {en}] for len={len(tb)}")
            return
        if tb[st:en] != sl.get("text"):
            slice_errors.append(f"{ctx}: text mismatch '{sl.get('text')}' != '{tb[st:en]}'")

    t1_by_aid = {r["annotation_id"]: r for r in task1_rows}
    for r3 in task3_rows:
        aid = r3["annotation_id"]
        units_by_id = {u["unit_id"]: u for u in passages_by_pid[r3["passage_id"]]["units"]}
        if t1_by_aid[aid]["label"] == "FIGURATIVE" and not r3["all_loci"]:
            empty_positive_loci += 1
        for loc in r3["all_loci"]:
            exported_loci_total += 1
            for sl in loc.get("locus_slices", []):
                _check_slice(sl, units_by_id, f"task3:{aid}:{loc['locus_id']}")

    for r4 in task4_rows:
        aid = r4["annotation_id"]
        units_by_id = {u["unit_id"]: u for u in passages_by_pid[r4["passage_id"]]["units"]}
        for comp in r4["all_explicit_components"]:
            exported_counts[(comp["frame_type"], comp["role"], comp["realization"])] += 1
            if comp["realization"] == "SURFACE":
                if not comp.get("extent_slices"):
                    empty_surface_anchors += 1
                if comp.get("head_slice"):
                    _check_slice(comp["head_slice"], units_by_id, f"task4:{aid}:{comp['role']}:head")
                for sl in comp.get("extent_slices", []):
                    _check_slice(sl, units_by_id, f"task4:{aid}:{comp['role']}:extent")
            elif comp["realization"] == "COVERT_PRONOUN":
                if comp.get("governor_slice"):
                    _check_slice(comp["governor_slice"], units_by_id, f"task4:{aid}:{comp['role']}:gov")
            for sl in comp.get("coref_clitic_slices", []):
                _check_slice(sl, units_by_id, f"task4:{aid}:{comp['role']}:clitic")

    for r5 in task5_rows:
        for comp in r5["all_implicit_components"]:
            exported_counts[(comp["frame_type"], comp["role"], comp["realization"])] += 1
            if any(k in comp for k in ("head_slice", "extent_slices", "coref_clitic_slices", "governor_slice")):
                fabricated_implicit_spans += 1

    count_mismatches = [
        {
            "key": list(k),
            "source_count": source_counts[k],
            "exported_count": exported_counts[k],
        }
        for k in sorted(set(source_counts) | set(exported_counts))
        if source_counts[k] != exported_counts[k]
    ]

    is_valid = (
        not slice_errors
        and not count_mismatches
        and source_loci_total == exported_loci_total
        and empty_positive_loci == 0
        and empty_surface_anchors == 0
        and fabricated_implicit_spans == 0
    )
    return {
        "is_valid": is_valid,
        "total_slices_checked": total_slices_checked,
        "slice_errors_count": len(slice_errors),
        "slice_errors_sample": slice_errors[:10],
        "source_loci_total": source_loci_total,
        "exported_loci_total": exported_loci_total,
        "source_components_total": sum(source_counts.values()),
        "exported_components_total": sum(exported_counts.values()),
        "component_count_mismatches": count_mismatches,
        "empty_positive_loci_count": empty_positive_loci,
        "empty_surface_anchors_count": empty_surface_anchors,
        "fabricated_implicit_spans_count": fabricated_implicit_spans,
        "by_family_role_realization": {
            f"{k[0]}|{k[1]}|{k[2]}": v for k, v in sorted(exported_counts.items())
        },
    }


def package_reviewer_snapshot(
    consolidated_candidates: List[Dict[str, Any]],
    independent_eval_candidates: List[Dict[str, Any]],
    comp_info: Dict[str, Any],
    reviewer_html_path: Path,
    lexicon_path: Path,
    snap_dir: Path,
    zip_path: Path,
    *,
    extra_files_to_include: Optional[List[Tuple[str, Path]]] = None,
    dataset_version: str = "BAYAN_internal_research_v0.1",
    task_label: str = "BAYAN-012C-FINAL",
) -> Dict[str, Any]:
    """Package final internal research dataset + refreshed reviewer bundle."""
    if snap_dir.exists():
        shutil.rmtree(snap_dir)
    snap_dir.mkdir(parents=True, exist_ok=True)

    compiled = comp_info["compiled"]
    p_path = snap_dir / "passages.jsonl"
    a_path = snap_dir / "annotations.jsonl"
    s_path = snap_dir / "evidence_sidecars.jsonl"
    q_path = snap_dir / "quarantined.jsonl"

    write_jsonl(
        p_path,
        (p.model_dump(mode="json", exclude_none=True) for p in compiled["passages"]),
    )
    write_jsonl(
        a_path,
        (a.model_dump(mode="json", exclude_none=True) for a in compiled["annotations"]),
    )
    write_jsonl(s_path, compiled["sidecars"])
    write_jsonl(q_path, compiled["quarantined"])
    write_jsonl(snap_dir / "consolidated_primary_candidates.jsonl", consolidated_candidates)
    write_jsonl(
        snap_dir / "independent_evaluation_candidates.jsonl",
        independent_eval_candidates,
    )

    shutil.copy2(reviewer_html_path, snap_dir / "bayan_bgrg_reviewer.html")

    store_rep = validate_store(
        p_path, a_path, lexicon_path=lexicon_path, require_non_empty=True
    )
    comb_rep = validate_combined_stores(
        stores=[snap_dir], lexicon_path=lexicon_path, require_non_empty=True
    )

    val_report = {
        "store_validation_valid": store_rep.is_valid,
        "combined_store_validation_valid": comb_rep.is_valid,
        "store_issues": [i.message_en for i in store_rep.issues],
        "combined_issues": [i.message_en for i in comb_rep.issues],
        "passages_count": store_rep.passage_count,
        "units_count": store_rep.unit_count,
        "annotations_count": store_rep.annotation_count,
        "figurative_unit_count": store_rep.figurative_unit_count,
        "literal_unit_count": store_rep.literal_unit_count,
        "locus_count": store_rep.locus_count,
        "hard_negative_cue_count": store_rep.hard_negative_count,
        "primary_loci_by_family": dict(store_rep.frame_counts),
        "license_tier_counts": dict(store_rep.license_tier_counts),
    }
    (snap_dir / "validation_report.json").write_text(
        json.dumps(val_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    for rel_name, src_path in extra_files_to_include or []:
        dest = snap_dir / rel_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dest)

    ver_short = dataset_version.replace("BAYAN_internal_research_", "")
    (snap_dir / "DATASET_CARD.md").write_text(
        f"# BAYAN Internal Research Dataset {ver_short} ({task_label})\n\n"
        "> **RESTRICTED INTERNAL RESEARCH ARTIFACT ONLY** — Not cleared for commercial release "
        "and not an untouched human gold-standard test set.\n\n"
        f"- Primary candidates: {len(consolidated_candidates)}\n"
        f"- Compiled passages: {len(compiled['passages'])}\n"
        f"- Compiled annotations: {len(compiled['annotations'])}\n"
        f"- Quarantined records: {len(compiled['quarantined'])}\n"
        f"- Separate independent evaluation candidates: {len(independent_eval_candidates)}\n",
        encoding="utf-8",
    )

    (snap_dir / "README.md").write_text(
        f"# BAYAN Internal Research Dataset {ver_short}\n\n"
        "## Offline Windows Inspection Instructions\n\n"
        f"1. Extract `{dataset_version}.zip` to a local folder on Windows.\n"
        "2. Double-click `bayan_bgrg_reviewer.html` to open it in Edge, Chrome, or Firefox.\n"
        "3. Click **Upload / Load Custom Files** (or drag-and-drop) and select:\n"
        "   - `passages.jsonl`\n"
        "   - `annotations.jsonl`\n"
        "   - `evidence_sidecars.jsonl`\n"
        "   - `quarantined.jsonl`\n"
        "4. Inspect figurative families, explicit/implicit components, alternative interpretations, "
        "literal negatives, and quarantined records with original review statuses preserved.\n",
        encoding="utf-8",
    )

    file_hashes: Dict[str, Dict[str, Any]] = {}
    for fp in sorted(snap_dir.rglob("*")):
        if fp.is_file():
            rel = str(fp.relative_to(snap_dir))
            file_hashes[rel] = {
                "bytes": fp.stat().st_size,
                "sha256": sha256_file(fp),
            }
    manifest = {
        "dataset_version": dataset_version,
        "status": "INTERNAL_RESEARCH_ONLY_NOT_COMMERCIALLY_CLEARED",
        "primary_candidates_count": len(consolidated_candidates),
        "independent_evaluation_candidates": len(independent_eval_candidates),
        "compiled_passages": len(compiled["passages"]),
        "compiled_annotations": len(compiled["annotations"]),
        "quarantined_count": len(compiled["quarantined"]),
        "temporary_test_approved_count": len(comp_info["test_approved_cids"]),
        "licensing_only_cleared_for_internal_test_count": len(
            comp_info["licensing_only_cleared_cids"]
        ),
        "files": file_hashes,
    }
    (snap_dir / "dataset_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fp in sorted(snap_dir.rglob("*")):
            if fp.is_file():
                zf.write(fp, arcname=f"{snap_dir.name}/{fp.relative_to(snap_dir)}")

    return val_report


def run_consolidation(
    *,
    snapshot_path: Path,
    bayan_012a_path: Path,
    out_dir: Path,
    lexicon_path: Path,
    reviewer_html_path: Path,
    bayan_012g_path: Optional[Path] = None,
    repo_root: Optional[Path] = None,
    reference_files: Optional[Dict[str, Path]] = None,
    strict_012a_count: bool = True,
    max_012g_count: int = 100,
    build_reviewer_snapshot: bool = True,
) -> Dict[str, Any]:
    """End-to-end deterministic consolidation pipeline."""
    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)

    orig_candidates, indep_eval = load_snapshot(snapshot_path)
    rep_012a = load_jsonl(bayan_012a_path)
    rep_012g = load_jsonl(bayan_012g_path) if bayan_012g_path is not None else None

    merge_res = apply_replacements(
        orig_candidates,
        rep_012a,
        rep_012g,
        strict_012a_count=strict_012a_count,
        max_012g_count=max_012g_count,
    )

    lex = load_urfiyya_lexicon(lexicon_path)
    lexicon_ids = {e.entry_id for e in lex.entries}

    comp_info = classify_and_compile(merge_res.consolidated_candidates, lexicon_ids)
    leakage_info = analyze_duplicates_and_leakage(
        merge_res.consolidated_candidates,
        indep_eval,
        repo_root=repo_root,
        reference_files=reference_files,
    )

    # Write ledgers & reports
    write_jsonl(out_dir / "revision_ledger.jsonl", merge_res.revision_ledger)
    write_jsonl(
        out_dir / "consolidated_primary_candidates.jsonl",
        merge_res.consolidated_candidates,
    )
    write_jsonl(
        out_dir / "independent_evaluation_candidates.jsonl",
        indep_eval,
    )
    write_jsonl(out_dir / "duplicate_groups.jsonl", leakage_info["duplicate_groups"])
    write_jsonl(
        out_dir / "duplicate_disposition_ledger.jsonl",
        leakage_info["disposition_ledger"],
    )

    export_res = build_experimental_exports(
        comp_info["compiled"],
        leakage_info,
        comp_info["per_candidate_meta"],
        comp_info["test_approved_cids"],
        out_dir,
    )

    end_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    buckets = comp_info["buckets"]
    validation_report: Dict[str, Any] = {
        "task": "BAYAN-012C-FINAL",
        "start_utc": start_utc,
        "end_utc": end_utc,
        "inputs": {
            "snapshot_path": str(snapshot_path),
            "snapshot_sha256": sha256_file(snapshot_path) if snapshot_path.is_file() else None,
            "bayan_012a_path": str(bayan_012a_path),
            "bayan_012a_sha256": sha256_file(bayan_012a_path),
            "bayan_012g_path": str(bayan_012g_path) if bayan_012g_path else None,
            "bayan_012g_sha256": sha256_file(bayan_012g_path) if bayan_012g_path else None,
        },
        "inventory_counts": {
            "original_primary_inventory": len(orig_candidates),
            "consolidated_primary_inventory": len(merge_res.consolidated_candidates),
            "replaced_by_012a": len(merge_res.replaced_012a_ids),
            "replaced_by_012g": len(merge_res.replaced_012g_ids),
            "unchanged_primary": len(orig_candidates)
            - len(merge_res.replaced_012a_ids)
            - len(merge_res.replaced_012g_ids),
            "revision_ledger_entries": len(merge_res.revision_ledger),
            "independent_evaluation_preserved": len(indep_eval),
        },
        "compiler_eligibility": {
            "pydantic_v2_valid": comp_info["pydantic_valid"],
            "pydantic_v2_invalid": comp_info["pydantic_invalid"],
            "strict_original_compilation": comp_info["strict_counts"],
            "commercial_release_gate_on_test_copies": comp_info["commercial_gate_counts"],
            "technically_representable_research_candidates": len(
                buckets["technically_representable_research_candidates"]
            ),
            "unresolved_linguistic_cases": len(buckets["unresolved_linguistic_cases"]),
            "unsupported_schema_cases": len(buckets["unsupported_schema_cases"]),
            "unexpected_technical_failures": len(buckets["unexpected_technical_failures"]),
            "provenance_and_rights_restricted": len(
                comp_info["provenance_and_rights_restricted"]
            ),
            "temporary_test_approved_isolated_count": len(comp_info["test_approved_cids"]),
        },
        "eligibility_details": {
            "unresolved_linguistic_cases": buckets["unresolved_linguistic_cases"],
            "unsupported_schema_cases": buckets["unsupported_schema_cases"],
            "unexpected_technical_failures": buckets["unexpected_technical_failures"],
        },
        "deduplication_and_leakage": {
            "duplicate_groups_count": len(leakage_info["duplicate_groups"]),
            "overlap_kind_counts": dict(
                Counter(g["overlap_kind"] for g in leakage_info["duplicate_groups"])
            ),
            "leakage_groups_count": len(leakage_info["leakage_groups"]),
            "reserved_from_independent_eval_count": len(leakage_info["reserved_cids"]),
            "checked_reference_sources": leakage_info.get("checked_reference_sources", []),
            "inaccessible_reference_sources": leakage_info.get("inaccessible_reference_sources", []),
        },
        "export_fidelity": export_res["fidelity_report"],
        "policy_notes": [
            "Temporary test approval is isolated from original review_status values.",
            "Commercial-release compiler acceptance does not constitute affirmative legal clearance.",
            "Unresolved linguistic cases are never classified as literal negatives.",
            "Existing AI-reviewed annotations do not constitute an untouched gold-standard test set.",
        ],
    }
    val_rep_path = out_dir / "consolidation_validation_report.json"
    val_rep_path.write_text(
        json.dumps(validation_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    reviewer_val: Optional[Dict[str, Any]] = None
    if build_reviewer_snapshot:
        extra_files: List[Tuple[str, Path]] = [
            ("revision_ledger.jsonl", out_dir / "revision_ledger.jsonl"),
            ("duplicate_groups.jsonl", out_dir / "duplicate_groups.jsonl"),
            ("duplicate_disposition_ledger.jsonl", out_dir / "duplicate_disposition_ledger.jsonl"),
            ("proposed_split_manifest.json", out_dir / "proposed_split_manifest.json"),
            ("grouped_cv_manifest.json", out_dir / "grouped_cv_manifest.json"),
            ("per_split_distribution_report.json", out_dir / "per_split_distribution_report.json"),
            ("class_register_distribution_report.json", out_dir / "class_register_distribution_report.json"),
            ("export_fidelity_validation_report.json", out_dir / "export_fidelity_validation_report.json"),
            ("consolidation_validation_report.json", val_rep_path),
            ("exports/task1_figurative_vs_literal.jsonl", out_dir / "exports" / "task1_figurative_vs_literal.jsonl"),
            ("exports/task2_rhetorical_family_multilabel.jsonl", out_dir / "exports" / "task2_rhetorical_family_multilabel.jsonl"),
            ("exports/task3_typed_locus_extraction.jsonl", out_dir / "exports" / "task3_typed_locus_extraction.jsonl"),
            ("exports/task4_explicit_surface_components.jsonl", out_dir / "exports" / "task4_explicit_surface_components.jsonl"),
            ("exports/task5_implicit_conceptual_components.jsonl", out_dir / "exports" / "task5_implicit_conceptual_components.jsonl"),
        ]
        reviewer_val = package_reviewer_snapshot(
            merge_res.consolidated_candidates,
            indep_eval,
            comp_info,
            reviewer_html_path,
            lexicon_path,
            out_dir / "BAYAN_internal_research_v0.1",
            out_dir / "BAYAN_internal_research_v0.1.zip",
            extra_files_to_include=extra_files,
        )
        validation_report["reviewer_snapshot_validation"] = reviewer_val
        val_rep_path.write_text(
            json.dumps(validation_report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return {
        "validation_report": validation_report,
        "split_manifest": export_res["split_manifest"],
        "distribution_report": export_res["distribution_report"],
        "per_split_report": export_res["per_split_report"],
        "grouped_cv_manifest": export_res["grouped_cv_manifest"],
        "fidelity_report": export_res["fidelity_report"],
    }


def load_incremental_base(
    base_path: Path,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Load (consolidated_primary_candidates, independent_evaluation_candidates, revision_ledger) from a frozen archive zip or dir."""
    if base_path.is_file() and base_path.suffix == ".zip":
        with zipfile.ZipFile(base_path, "r") as zf:
            names = zf.namelist()
            prim_name = next((n for n in names if n.endswith("consolidated_primary_candidates.jsonl")), None)
            indep_name = next((n for n in names if n.endswith("independent_evaluation_candidates.jsonl")), None)
            rev_name = next((n for n in names if n.endswith("revision_ledger.jsonl")), None)
            if not prim_name:
                raise ConsolidationValidationError(
                    f"consolidated_primary_candidates.jsonl not found inside {base_path}"
                )
            prim = [
                json.loads(ln)
                for ln in zf.read(prim_name).decode("utf-8").splitlines()
                if ln.strip()
            ]
            indep = (
                [
                    json.loads(ln)
                    for ln in zf.read(indep_name).decode("utf-8").splitlines()
                    if ln.strip()
                ]
                if indep_name
                else []
            )
            rev = (
                [
                    json.loads(ln)
                    for ln in zf.read(rev_name).decode("utf-8").splitlines()
                    if ln.strip()
                ]
                if rev_name
                else []
            )
            return prim, indep, rev

    if base_path.is_dir():
        prim_p = base_path / "consolidated_primary_candidates.jsonl"
        if not prim_p.is_file():
            subs = [p for p in base_path.iterdir() if p.is_dir() and (p / "consolidated_primary_candidates.jsonl").is_file()]
            if subs:
                base_path = subs[0]
                prim_p = base_path / "consolidated_primary_candidates.jsonl"
        if not prim_p.is_file():
            raise ConsolidationValidationError(
                f"consolidated_primary_candidates.jsonl not found under {base_path}"
            )
        indep_p = base_path / "independent_evaluation_candidates.jsonl"
        rev_p = base_path / "revision_ledger.jsonl"
        return (
            load_jsonl(prim_p),
            load_jsonl(indep_p) if indep_p.is_file() else [],
            load_jsonl(rev_p) if rev_p.is_file() else [],
        )

    raise ConsolidationValidationError(f"Unsupported base archive path: {base_path}")


def run_incremental_consolidation(
    *,
    base_archive_path: Path,
    new_candidate_batches: List[Tuple[str, Path]],
    out_dir: Path,
    lexicon_path: Path,
    reviewer_html_path: Path,
    dataset_version: str = "BAYAN_internal_research_v0.2",
    task_label: str = "BAYAN-014D",
    repo_root: Optional[Path] = None,
    reference_files: Optional[Dict[str, Path]] = None,
    mechanical_repairs: Optional[List[Dict[str, Any]]] = None,
    replacements: Optional[List[Dict[str, Any]]] = None,
    new_candidate_records: Optional[List[Tuple[str, List[Dict[str, Any]]]]] = None,
    isolate_holdout_from_cv: bool = True,
    extra_snapshot_files: Optional[List[Tuple[str, Path]]] = None,
    build_reviewer_snapshot: bool = True,
    frozen_holdout_passage_ids: Optional[Set[str]] = None,
    frozen_dev_passage_ids: Optional[Set[str]] = None,
    carry_forward_archival_files: bool = True,
) -> Dict[str, Any]:
    """Incremental deterministic consolidation over a prior consolidated archive."""
    import copy

    start_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Extract prior test_provisional passage_ids & archival files from base_archive_path
    effective_holdout_pids: Set[str] = set(frozen_holdout_passage_ids or set())
    effective_dev_pids: Set[str] = set(frozen_dev_passage_ids or set())
    carried_archival: List[Tuple[str, Path]] = []
    archival_prefixes = (
        "adjudication_",
        "component_precision_corrections_",
        "independent_quality_",
        "duplicate_comparisons.jsonl",
        "language_validity_",
        "evaluation_leakage_audit.jsonl",
        "corrected_evaluation_manifest.json",
        "bayan_014n_source_verification_ledger.jsonl",
        "frozen_holdout_registry.jsonl",
        "corrected_combined_evaluation_reservation.jsonl",
        "canonical_source_work_mapping.jsonl",
        "context_",
        "calibration_",
        "scholarly_annotation_",
        "repaired_duplicate_",
        "private_scholarly_",
    )
    if base_archive_path.is_file() and base_archive_path.suffix == ".zip":
        arch_dir = out_dir / "_carried_archival"
        arch_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(base_archive_path, "r") as zf:
            t1_name = next((n for n in zf.namelist() if n.endswith("task1_figurative_vs_literal.jsonl")), None)
            if t1_name and isolate_holdout_from_cv:
                for ln in zf.read(t1_name).decode("utf-8").splitlines():
                    if ln.strip():
                        row = json.loads(ln)
                        if row.get("proposed_split") == "test_provisional" and row.get("passage_id"):
                            effective_holdout_pids.add(row["passage_id"])
            if carry_forward_archival_files:
                for info in zf.infolist():
                    if "/" not in info.filename or info.is_dir():
                        continue
                    rel = info.filename.split("/", 1)[1]
                    if any(rel.startswith(p) for p in archival_prefixes):
                        dst = arch_dir / rel
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        dst.write_bytes(zf.read(info.filename))
                        carried_archival.append((rel, dst))

    base_prim, indep_eval, base_rev = load_incremental_base(base_archive_path)
    consolidated = copy.deepcopy(base_prim)
    revision_ledger = copy.deepcopy(base_rev)

    # Apply adjudicated/replacement records first while preserving old records in revision_ledger
    if replacements:
        idx_by_cid = {r["candidate_id"]: i for i, r in enumerate(consolidated)}
        for rep in replacements:
            cid = rep["candidate_id"]
            if cid not in idx_by_cid:
                raise ConsolidationValidationError(f"Replacement target '{cid}' not found")
            i = idx_by_cid[cid]
            old_rec = copy.deepcopy(consolidated[i])
            new_rec = copy.deepcopy(rep["repaired_record"])
            consolidated[i] = new_rec
            revision_ledger.append({
                "candidate_id": cid,
                "revision_kind": rep.get("revision_kind", "ADJUDICATED_REPLACEMENT"),
                "reason": rep.get("reason", "Adjudicated replacement"),
                "old_record": old_rec,
                "new_record": new_rec,
            })

    seen_cids: Dict[str, Dict[str, Any]] = {r["candidate_id"]: r for r in consolidated}
    batch_counts: Dict[str, int] = {}
    batches_to_add: List[Tuple[str, List[Dict[str, Any]]]] = [
        (lbl, load_jsonl(pth)) for lbl, pth in new_candidate_batches
    ]
    if new_candidate_records:
        batches_to_add.extend(new_candidate_records)

    for batch_label, recs in batches_to_add:
        batch_counts[batch_label] = len(recs)
        for rec in recs:
            cid = rec["candidate_id"]
            if cid in seen_cids:
                raise ConsolidationValidationError(
                    f"Duplicate candidate_id '{cid}' in incremental batch '{batch_label}'"
                )
            seen_cids[cid] = rec
            consolidated.append(rec)

    # Apply explicit mechanical repairs while preserving old record in revision_ledger
    applied_repairs: List[Dict[str, Any]] = []
    if mechanical_repairs:
        idx_by_cid = {r["candidate_id"]: i for i, r in enumerate(consolidated)}
        for rep in mechanical_repairs:
            cid = rep["candidate_id"]
            if cid not in idx_by_cid:
                raise ConsolidationValidationError(f"Repair target '{cid}' not found")
            i = idx_by_cid[cid]
            old_rec = copy.deepcopy(consolidated[i])
            new_rec = copy.deepcopy(rep["repaired_record"])
            consolidated[i] = new_rec
            revision_ledger.append({
                "candidate_id": cid,
                "revision_kind": rep.get("revision_kind", "MECHANICAL_REPAIR"),
                "reason": rep["reason"],
                "old_record": old_rec,
                "new_record": new_rec,
            })
            applied_repairs.append({"candidate_id": cid, "reason": rep["reason"]})

    lex = load_urfiyya_lexicon(lexicon_path)
    lexicon_ids = {e.entry_id for e in lex.entries}

    comp_info = classify_and_compile(consolidated, lexicon_ids)
    leakage_info = analyze_duplicates_and_leakage(
        consolidated,
        indep_eval,
        repo_root=repo_root,
        reference_files=reference_files,
    )

    write_jsonl(out_dir / "revision_ledger.jsonl", revision_ledger)
    write_jsonl(out_dir / "consolidated_primary_candidates.jsonl", consolidated)
    write_jsonl(out_dir / "independent_evaluation_candidates.jsonl", indep_eval)
    write_jsonl(out_dir / "duplicate_groups.jsonl", leakage_info["duplicate_groups"])
    write_jsonl(out_dir / "duplicate_disposition_ledger.jsonl", leakage_info["disposition_ledger"])

    export_res = build_experimental_exports(
        comp_info["compiled"],
        leakage_info,
        comp_info["per_candidate_meta"],
        comp_info["test_approved_cids"],
        out_dir,
        isolate_holdout_from_cv=isolate_holdout_from_cv,
        frozen_holdout_passage_ids=effective_holdout_pids if isolate_holdout_from_cv else None,
        frozen_dev_passage_ids=effective_dev_pids if effective_dev_pids else None,
    )

    end_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    buckets = comp_info["buckets"]
    validation_report: Dict[str, Any] = {
        "task": task_label,
        "dataset_version": dataset_version,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "inputs": {
            "base_archive_path": str(base_archive_path),
            "base_archive_sha256": sha256_file(base_archive_path) if base_archive_path.is_file() else None,
            "new_batches": {k: str(p) for k, p in new_candidate_batches},
        },
        "inventory_counts": {
            "base_primary_inventory": len(base_prim),
            "new_batch_counts": batch_counts,
            "consolidated_primary_inventory": len(consolidated),
            "mechanical_repairs_applied": len(applied_repairs),
            "revision_ledger_entries": len(revision_ledger),
            "independent_evaluation_preserved": len(indep_eval),
        },
        "compiler_eligibility": {
            "pydantic_v2_valid": comp_info["pydantic_valid"],
            "pydantic_v2_invalid": comp_info["pydantic_invalid"],
            "strict_original_compilation": comp_info["strict_counts"],
            "commercial_release_gate_on_test_copies": comp_info["commercial_gate_counts"],
            "technically_representable_research_candidates": len(buckets["technically_representable_research_candidates"]),
            "unresolved_linguistic_cases": len(buckets["unresolved_linguistic_cases"]),
            "unsupported_schema_cases": len(buckets["unsupported_schema_cases"]),
            "unexpected_technical_failures": len(buckets["unexpected_technical_failures"]),
            "provenance_and_rights_restricted": len(comp_info["provenance_and_rights_restricted"]),
            "temporary_test_approved_isolated_count": len(comp_info["test_approved_cids"]),
            "compiled_passages_count": len(comp_info["compiled"]["passages"]),
            "compiled_annotations_count": len(comp_info["compiled"]["annotations"]),
            "quarantined_count": len(comp_info["compiled"]["quarantined"]),
        },
        "deduplication_and_leakage": {
            "duplicate_groups_count": len(leakage_info["duplicate_groups"]),
            "overlap_kind_counts": dict(Counter(g["overlap_kind"] for g in leakage_info["duplicate_groups"])),
            "leakage_groups_count": len(leakage_info["leakage_groups"]),
            "reserved_from_independent_eval_count": len(leakage_info["reserved_cids"]),
            "checked_reference_sources": leakage_info.get("checked_reference_sources", []),
        },
        "export_fidelity": export_res["fidelity_report"],
        "applied_repairs": applied_repairs,
    }
    val_rep_path = out_dir / "consolidation_validation_report.json"
    val_rep_path.write_text(
        json.dumps(validation_report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    if build_reviewer_snapshot:
        extra_files: List[Tuple[str, Path]] = [
            ("revision_ledger.jsonl", out_dir / "revision_ledger.jsonl"),
            ("duplicate_groups.jsonl", out_dir / "duplicate_groups.jsonl"),
            ("duplicate_disposition_ledger.jsonl", out_dir / "duplicate_disposition_ledger.jsonl"),
            ("proposed_split_manifest.json", out_dir / "proposed_split_manifest.json"),
            ("grouped_cv_manifest.json", out_dir / "grouped_cv_manifest.json"),
            ("per_split_distribution_report.json", out_dir / "per_split_distribution_report.json"),
            ("class_register_distribution_report.json", out_dir / "class_register_distribution_report.json"),
            ("export_fidelity_validation_report.json", out_dir / "export_fidelity_validation_report.json"),
            ("consolidation_validation_report.json", val_rep_path),
            ("exports/task1_figurative_vs_literal.jsonl", out_dir / "exports" / "task1_figurative_vs_literal.jsonl"),
            ("exports/task2_rhetorical_family_multilabel.jsonl", out_dir / "exports" / "task2_rhetorical_family_multilabel.jsonl"),
            ("exports/task3_typed_locus_extraction.jsonl", out_dir / "exports" / "task3_typed_locus_extraction.jsonl"),
            ("exports/task4_explicit_surface_components.jsonl", out_dir / "exports" / "task4_explicit_surface_components.jsonl"),
            ("exports/task5_implicit_conceptual_components.jsonl", out_dir / "exports" / "task5_implicit_conceptual_components.jsonl"),
        ]
        explicit_rels = {rel for rel, _ in (extra_snapshot_files or [])} | {rel for rel, _ in extra_files}
        for rel, pth in carried_archival:
            if rel not in explicit_rels:
                extra_files.append((rel, pth))
        if extra_snapshot_files:
            extra_files.extend(extra_snapshot_files)
        reviewer_val = package_reviewer_snapshot(
            consolidated,
            indep_eval,
            comp_info,
            reviewer_html_path,
            lexicon_path,
            out_dir / dataset_version,
            out_dir / f"{dataset_version}.zip",
            extra_files_to_include=extra_files,
            dataset_version=dataset_version,
            task_label=task_label,
        )
        validation_report["reviewer_snapshot_validation"] = reviewer_val
        val_rep_path.write_text(
            json.dumps(validation_report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    return {
        "validation_report": validation_report,
        "comp_info": comp_info,
        "leakage_info": leakage_info,
        "split_manifest": export_res["split_manifest"],
        "distribution_report": export_res["distribution_report"],
        "per_split_report": export_res["per_split_report"],
        "grouped_cv_manifest": export_res["grouped_cv_manifest"],
        "fidelity_report": export_res["fidelity_report"],
    }

