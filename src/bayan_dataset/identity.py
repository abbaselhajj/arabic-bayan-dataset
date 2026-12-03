"""Deterministic passage payload identity helpers for BGRG v2.1+.

This module computes a stateless, content-addressed **passage payload identity**
from:
- A versioned identity-format identifier (`IDENTITY_FORMAT_VERSION`)
- Canonical work identifier (`doc_work_id`)
- Text register (`text_register`)
- Ordered unit kinds (`unit_kind`)
- Ordered exact base-projected unit texts (`text_base`)

Scope & Semantics
-----------------
- This identifier uniquely identifies a *passage payload* within a canonical work
  and register: `(identity_version, doc_work_id, text_register, [(unit_kind, text_base), ...])`.
- Display-only vocalization or presentational changes (`text_display`) that leave
  `text_base` unchanged preserve the same passage payload ID.
- Any change to `text_base`, `unit_kind`, unit boundaries/ordering, `doc_work_id`,
  or `text_register` produces a different ID.
- This is **not** a source-occurrence, edition, revision (`revid`), annotation
  revision, or cross-work deduplication identifier. Identical repeated text
  within the same `doc_work_id` (e.g., repeated refrains or identical lines in
  one work) yields the same passage payload ID and may require separate
  occurrence-level provenance later.
"""

import hashlib
import json
from typing import Mapping, Sequence, Tuple, Union

from bayan_dataset.schema import PassageUnit

IDENTITY_FORMAT_VERSION = "bgrg-passage-id/v1"

UnitPayloadInput = Union[PassageUnit, Tuple[str, str], Mapping[str, str]]


def _extract_unit_pair(unit: UnitPayloadInput, index: int) -> Tuple[str, str]:
    if isinstance(unit, PassageUnit):
        kind, text_base = unit.unit_kind, unit.text_base
    elif isinstance(unit, tuple):
        if len(unit) != 2:
            raise ValueError(
                f"Unit tuple at index {index} must have length 2 (unit_kind, text_base), got {len(unit)}"
            )
        kind, text_base = unit
    elif isinstance(unit, Mapping):
        if "unit_kind" not in unit or "text_base" not in unit:
            raise ValueError(
                f"Unit mapping at index {index} must contain 'unit_kind' and 'text_base'"
            )
        kind, text_base = unit["unit_kind"], unit["text_base"]
    else:
        raise TypeError(
            f"Unsupported unit input at index {index}: expected PassageUnit, (unit_kind, text_base) tuple, or mapping"
        )

    if not isinstance(kind, str) or not kind:
        raise ValueError(f"Unit at index {index} must have a non-empty string unit_kind")
    if not isinstance(text_base, str) or not text_base:
        raise ValueError(f"Unit at index {index} must have a non-empty string text_base")
    return kind, text_base


def canonical_passage_preimage(
    doc_work_id: str,
    text_register: str,
    units: Sequence[UnitPayloadInput],
    *,
    identity_version: str = IDENTITY_FORMAT_VERSION,
) -> bytes:
    """Build unambiguous canonical UTF-8 JSON bytes for passage payload hashing.

    Uses compact JSON array encoding (`ensure_ascii=False`, `separators=(",", ":")`)
    so embedded delimiters, quotes, newlines, or NUL bytes inside any field
    cannot collide with adjacent fields or unit boundaries.
    """
    if not isinstance(identity_version, str) or not identity_version:
        raise ValueError("identity_version must be a non-empty string")
    if not isinstance(doc_work_id, str) or not doc_work_id:
        raise ValueError("doc_work_id must be a non-empty string")
    if not isinstance(text_register, str) or not text_register:
        raise ValueError("text_register must be a non-empty string")
    if not units:
        raise ValueError("units must be non-empty")

    unit_pairs = [_extract_unit_pair(u, idx) for idx, u in enumerate(units)]
    payload = [
        identity_version,
        doc_work_id,
        text_register,
        [[kind, text_base] for kind, text_base in unit_pairs],
    ]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compute_passage_id(
    doc_work_id: str,
    text_register: str,
    units: Sequence[UnitPayloadInput],
    *,
    identity_version: str = IDENTITY_FORMAT_VERSION,
) -> str:
    """Compute a deterministic SHA-256 passage payload ID (`psg_v1_<64-hex>`).

    No silent normalization is applied to `doc_work_id`, `text_register`,
    `unit_kind`, or `text_base`.
    """
    preimage = canonical_passage_preimage(
        doc_work_id=doc_work_id,
        text_register=text_register,
        units=units,
        identity_version=identity_version,
    )
    digest = hashlib.sha256(preimage).hexdigest()
    return f"psg_v1_{digest}"
