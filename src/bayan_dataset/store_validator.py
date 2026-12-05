"""Cross-layer JSONL store validator and JSON Schema exporter for BGRG v2.1-Core.

Validates:
1. `passages.jsonl` (NFC, hamza-safe `text_base`, licensing & provenance rules, unique IDs).
2. `annotations.jsonl` (frame invariants, Qazwinian disjointness, DAG acyclicity, context gates).
3. Cross-layer alignment (`passage_id`, `target_unit_id`, exact `[start:end]` slices on `text_base`,
   external-unit `SIYAQIYYA_KHARIJIYYA` boundaries, duplicate `(passage_id, target_unit_id)` checks).
4. Referential integrity against `lexicons/frozen_urfiyya_lexicon.json`.
"""

import argparse
from collections import Counter
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sys
from typing import Dict, List, Optional, Sequence, Set, Tuple, Union
from pydantic import BaseModel, ValidationError

from bayan_dataset.identity import (
    canonical_passage_preimage,
    compute_passage_id,
)
from bayan_dataset.schema import (
    BaseSlice,
    FrozenUrfiyyaLexicon,
    LicenseTier,
    PassageRecord,
    PassageUnit,
    QarinaSpec,
    RhetoricalLocus,
    UnitAnnotationRecord,
)


@dataclass
class ValidationIssue:
    layer: str
    line_no: Optional[int]
    record_id: str
    field_path: str
    message_en: str
    message_ar: str

    def format_human(self) -> str:
        loc = f"{self.layer}"
        if self.line_no is not None:
            loc += f":L{self.line_no}"
        if self.record_id:
            loc += f" [{self.record_id}]"
        if self.field_path:
            loc += f" -> {self.field_path}"
        return (
            f"  ✗ {loc}\n"
            f"    EN: {self.message_en}\n"
            f"    AR: {self.message_ar}"
        )


@dataclass
class StoreValidationReport:
    passages_path: Path
    annotations_path: Path
    lexicon_path: Optional[Path] = None
    issues: List[ValidationIssue] = field(default_factory=list)
    passage_count: int = 0
    unit_count: int = 0
    annotation_count: int = 0
    figurative_unit_count: int = 0
    literal_unit_count: int = 0
    locus_count: int = 0
    hard_negative_count: int = 0
    frame_counts: Dict[str, int] = field(default_factory=dict)
    license_tier_counts: Dict[str, int] = field(default_factory=dict)
    lexicon_entry_count: Optional[int] = None

    @property
    def is_valid(self) -> bool:
        return len(self.issues) == 0

    def format_summary(self) -> str:
        lines: List[str] = []
        status = (
            "PASS — متجر البيانات سليم ومطابق لمواصفة BGRG v2.1-Core"
            if self.is_valid
            else f"FAIL ({len(self.issues)} error(s)) — فشل التحقق بسبب أخطاء في البيانات"
        )
        lines.append(f"=== BGRG v2.1-Core Store Validation: {status} ===")
        lines.append(f"  Passages file    : {self.passages_path} ({self.passage_count} passages, {self.unit_count} units)")
        lines.append(
            f"  Annotations file : {self.annotations_path} "
            f"({self.annotation_count} records: {self.figurative_unit_count} figurative, "
            f"{self.literal_unit_count} literal/negative, {self.locus_count} loci, "
            f"{self.hard_negative_count} hard-negative cues)"
        )
        if self.lexicon_path is not None and self.lexicon_entry_count is not None:
            lines.append(
                f"  Urfiyya lexicon  : {self.lexicon_path} ({self.lexicon_entry_count} entries)"
            )
        if self.frame_counts:
            frames_str = ", ".join(f"{k}={v}" for k, v in sorted(self.frame_counts.items()))
            lines.append(f"  Frames (rank=1)  : {frames_str}")
        if self.license_tier_counts:
            lic_str = ", ".join(f"{k}={v}" for k, v in sorted(self.license_tier_counts.items()))
            lines.append(f"  License tiers    : {lic_str}")

        if self.issues:
            lines.append("\nErrors / تفاصيل الأخطاء:")
            for issue in self.issues:
                lines.append(issue.format_human())
        return "\n".join(lines)


def _translate_error_to_arabic(msg: str) -> str:
    """Provide concise, actionable Arabic guidance for common BGRG v2.1 validation errors."""
    if "text_base mismatch" in msg:
        return "عدم تطابق text_base مع إسقاط project_to_base(text_display)؛ تأكد من عدم حذف الهمزات أو المدات ومن مطابقة الحروف."
    if "invisible formatting characters" in msg:
        return "يحتوي text_display على محارف خفية (اتجاه أو عرض صفري)؛ استخدم sanitize_display_text لتنظيف النص."
    if "NFC-normalized" in msg:
        return "يجب تطبيع text_display بصيغة Unicode NFC قبل الحفظ."
    if "NC-restricted" in msg or "forbidden sources" in msg or "COMMERCIAL_CORE" in msg or "SHAREALIKE_ISOLATED" in msg:
        return "مخالفة لعزل الرخص القانونية: يمنع إدخال مصادر غير تجارية أو محظورة (openiti, aramip, bayan_, nc) أو خلط رخص SA مع النواة التجارية."
    if "Qazwini disjointness violation" in msg:
        return "مخالفة لقاعدة القزويني: لا يجوز تداخل مواضع الترشيح أو التجريد مع ألفاظ القرينة المانعة."
    if "blocks_literal_meaning == True" in msg:
        return "القرينة في الاستعارة والمجاز يجب أن تكون مانعة من إرادة المعنى الحقيقي (blocks_literal_meaning: true)."
    if "blocks_literal_meaning == False" in msg:
        return "القرينة في الكناية غير مانعة من إرادة المعنى الأصلي (blocks_literal_meaning: false)."
    if "concept_gloss_ar" in msg:
        return "الركن المقدر (ELIDED_CONCEPT) يتطلب شرحاً عربياً موجزاً في حقل concept_gloss_ar."
    if "Slice length" in msg or "Invalid slice bounds" in msg or "Overlapping or unsorted" in msg:
        return "حدود المقطع النصي غير صالحة أو أن المقاطع متداخلة/غير مرتبة تصاعدياً."
    if "Slice text mismatch" in msg:
        return "النص المحدد في المقطع لا يطابق الحروف المقابلة في text_base للوحدة المستهدفة."
    if "head_slice" in msg and "extent_slices" in msg:
        return "في حال تحديد head_slice اختيارياً، يجب أن يقع بالكامل داخل أحد مقاطع extent_slices."
    if "SURFACE argument requires non-empty extent_slices" in msg:
        return "الركن الظاهر على السطح (SURFACE) يتطلب مقطعاً واحداً على الأقل في extent_slices."
    if "baligh_syntax" in msg:
        return "التشبيه البليغ المفرد يشترط تحديد البنية النحوية في baligh_syntax، ويمتنع تحديدها في غير البليغ."
    if "MALFUF" in msg or "MAFRUQ" in msg or "pairing_topology" in msg:
        return "عدم تطابق بنية التعدد (pairing_topology) مع عدد الأزواج أو ترتيب المشبه والمشبه به على السطح."
    if "SIYAQIYYA_KHARIJIYYA" in msg or "SELF_CONTAINED" in msg or "CONTEXT_DEPENDENT" in msg:
        return "تعارض في بوابة السياق: الموضع المعتمد على السياق (CONTEXT_DEPENDENT) يشترط قرينة سياقية خارجية (SIYAQIYYA_KHARIJIYYA) مرتبطة بوحدة مجاورة."
    if "HardNegativeCue" in msg and "overlaps active RhetoricalLocus" in msg:
        return "تداخل متناقض بين مصيدة نفي حرفي (HardNegativeCue) وموضع بياني نشط (RhetoricalLocus) دون إحياء بالترشيح (REVIVED_BY_TARSHIH)."
    if "frozen_urfiyya_lexicon" in msg:
        return "مصيدة الحقيقة العرفية (TRAP_HAQIQA_URFIYYA_DEAD) تتطلب معرفاً صالحاً من معجم المجازات الميتة (frozen_urfiyya_lexicon.json)."
    if "nested_locus_id" in msg:
        return "خطأ في تضمين المواضع البيانية (nested_locus_id): تحقق من وجود الموضع المضمن وعدم وجود دورة اعتمادية."
    if "InterLocusRelation" in msg or "Duplicate locus_ids" in msg:
        return "خطأ في بنية الرسم البياني للمواضع (تكرار locus_id أو إشارة إلى موضع غير موجود)."
    if "qarina.explanation_ar is required" in msg:
        return "المواضع المعتمدة على السياق الخارجي أو متعددة التوجيهات تتطلب تعليلاً موجزاً في qarina.explanation_ar."
    return f"مخالفة لقواعد مخطط BGRG v2.1-Core ({msg})."


def load_urfiyya_lexicon(lexicon_path: Union[str, Path]) -> FrozenUrfiyyaLexicon:
    """Load and validate `frozen_urfiyya_lexicon.json`."""
    path = Path(lexicon_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    return FrozenUrfiyyaLexicon.model_validate(raw)


def validate_annotation_against_passage(
    ann: UnitAnnotationRecord,
    passage: PassageRecord,
    lexicon_ids: Optional[Set[str]] = None,
) -> None:
    """Verify cross-layer alignment between a `UnitAnnotationRecord`, its `PassageRecord`, and optional lexicon."""
    if ann.passage_id != passage.passage_id:
        raise ValueError(f"passage_id mismatch: {ann.passage_id} != {passage.passage_id}")
    unit_map: Dict[str, PassageUnit] = {u.unit_id: u for u in passage.units}
    if ann.target_unit_id not in unit_map:
        raise ValueError(
            f"target_unit_id '{ann.target_unit_id}' not found in passage '{passage.passage_id}'"
        )

    is_v22 = ann.schema_version in ("2.2.0", "2.2.0-exp")

    def verify_slices(obj, allow_external_units: bool = False):
        if isinstance(obj, QarinaSpec):
            ext_ok = obj.clue_nature == "SIYAQIYYA_KHARIJIYYA"
            for s in obj.anchor_slices:
                verify_single_slice(s, allow_external_units=ext_ok)
        elif isinstance(obj, RhetoricalLocus):
            loc_ext_ok = is_v22 and obj.context_sufficiency == "CONTEXT_DEPENDENT"
            for fname in obj.__class__.model_fields:
                verify_slices(getattr(obj, fname), allow_external_units=loc_ext_ok)
        elif isinstance(obj, BaseSlice):
            verify_single_slice(obj, allow_external_units=allow_external_units)
        elif isinstance(obj, BaseModel):
            for fname in obj.__class__.model_fields:
                verify_slices(getattr(obj, fname), allow_external_units=allow_external_units)
        elif isinstance(obj, list):
            for item in obj:
                verify_slices(item, allow_external_units=allow_external_units)

    def verify_single_slice(s: BaseSlice, allow_external_units: bool):
        if s.unit_id not in unit_map:
            raise ValueError(
                f"Slice references unknown unit_id '{s.unit_id}' in passage '{passage.passage_id}'"
            )
        if not allow_external_units and s.unit_id != ann.target_unit_id:
            raise ValueError(
                f"Non-qarina slice {s} must belong to target_unit_id '{ann.target_unit_id}'"
            )
        src_base = unit_map[s.unit_id].text_base
        if s.end > len(src_base):
            raise ValueError(
                f"Slice text mismatch in {passage.passage_id}/{s.unit_id}[{s.start}:{s.end}]: "
                f"end={s.end} exceeds text_base length={len(src_base)} ('{src_base}')"
            )
        actual = src_base[s.start:s.end]
        if actual != s.text:
            raise ValueError(
                f"Slice text mismatch in {passage.passage_id}/{s.unit_id}[{s.start}:{s.end}]: "
                f"expected '{s.text}', actual '{actual}'"
            )

    verify_slices(ann.interpretations)
    verify_slices(ann.hard_negative_cues)

    # Disallow overlap between HardNegativeCue slices and active RhetoricalLocus slices
    # in interpretations[0], unless the locus has novelty_tier == "REVIVED_BY_TARSHIH".
    if ann.interpretations and ann.hard_negative_cues:
        for loc in ann.interpretations[0].loci:
            is_revived = any(
                cand.novelty_tier == "REVIVED_BY_TARSHIH" for cand in loc.analyses
            )
            if is_revived:
                continue
            for ls in loc.locus_slices:
                for cue_idx, cue in enumerate(ann.hard_negative_cues):
                    for cs in cue.slices:
                        if (
                            cs.unit_id == ls.unit_id
                            and cs.start < ls.end
                            and ls.start < cs.end
                        ):
                            raise ValueError(
                                f"HardNegativeCue[{cue_idx}] ({cue.trap_type} at [{cs.start}:{cs.end}]) "
                                f"overlaps active RhetoricalLocus '{loc.locus_id}' ([{ls.start}:{ls.end}]) "
                                f"without novelty_tier=='REVIVED_BY_TARSHIH'"
                            )

    if lexicon_ids is not None:
        for idx, cue in enumerate(ann.hard_negative_cues):
            if cue.lexicon_entry_id is not None and cue.lexicon_entry_id not in lexicon_ids:
                raise ValueError(
                    f"hard_negative_cues[{idx}] references unknown frozen_urfiyya_lexicon "
                    f"entry_id '{cue.lexicon_entry_id}'"
                )


def _append_pydantic_issues(
    issues: List[ValidationIssue],
    layer: str,
    line_no: Optional[int],
    record_id: str,
    exc: ValidationError,
) -> None:
    for err in exc.errors():
        loc_str = ".".join(str(p) for p in err.get("loc", ()))
        msg_en = err.get("msg", str(exc))
        issues.append(
            ValidationIssue(
                layer=layer,
                line_no=line_no,
                record_id=record_id,
                field_path=loc_str,
                message_en=msg_en,
                message_ar=_translate_error_to_arabic(msg_en),
            )
        )


def validate_store(
    passages_path: Union[str, Path],
    annotations_path: Union[str, Path],
    lexicon_path: Optional[Union[str, Path]] = None,
    require_non_empty: bool = False,
    expected_license_tier: Optional[LicenseTier] = None,
) -> StoreValidationReport:
    """Validate a `passages.jsonl` + `annotations.jsonl` pair and return a structured report."""
    p_path = Path(passages_path)
    a_path = Path(annotations_path)
    l_path = Path(lexicon_path) if lexicon_path is not None else None

    report = StoreValidationReport(
        passages_path=p_path,
        annotations_path=a_path,
        lexicon_path=l_path,
    )

    if not p_path.is_file():
        report.issues.append(
            ValidationIssue(
                layer="passages",
                line_no=None,
                record_id="",
                field_path="",
                message_en=f"Passages file not found: {p_path}",
                message_ar=f"ملف الفقرات غير موجود: {p_path}",
            )
        )
        return report

    if not a_path.is_file():
        report.issues.append(
            ValidationIssue(
                layer="annotations",
                line_no=None,
                record_id="",
                field_path="",
                message_en=f"Annotations file not found: {a_path}",
                message_ar=f"ملف التحليلات البيانية غير موجود: {a_path}",
            )
        )
        return report

    lexicon_ids: Optional[Set[str]] = None
    if l_path is not None:
        if not l_path.is_file():
            report.issues.append(
                ValidationIssue(
                    layer="lexicon",
                    line_no=None,
                    record_id="",
                    field_path="",
                    message_en=f"Urfiyya lexicon file not found: {l_path}",
                    message_ar=f"ملف معجم المجازات العرفية غير موجود: {l_path}",
                )
            )
            return report
        try:
            lex = load_urfiyya_lexicon(l_path)
            lexicon_ids = {e.entry_id for e in lex.entries}
            report.lexicon_entry_count = len(lexicon_ids)
        except json.JSONDecodeError as exc:
            report.issues.append(
                ValidationIssue(
                    layer="lexicon",
                    line_no=exc.lineno,
                    record_id="",
                    field_path="",
                    message_en=f"Invalid JSON in lexicon: {exc.msg}",
                    message_ar=f"خطأ في صيغة JSON داخل ملف المعجم: {exc.msg}",
                )
            )
            return report
        except ValidationError as exc:
            _append_pydantic_issues(report.issues, "lexicon", None, str(l_path.name), exc)
            return report

    passage_map: Dict[str, PassageRecord] = {}
    tier_counter: Counter = Counter()

    for line_no, raw_line in enumerate(
        p_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            report.issues.append(
                ValidationIssue(
                    layer="passages.jsonl",
                    line_no=line_no,
                    record_id="",
                    field_path="",
                    message_en=f"Malformed JSON on line {line_no}: {exc.msg}",
                    message_ar=f"بنية JSON غير صالحة في السطر {line_no}: {exc.msg}",
                )
            )
            continue

        rec_id = str(payload.get("passage_id", f"line_{line_no}"))
        try:
            passage = PassageRecord.model_validate(payload)
        except ValidationError as exc:
            _append_pydantic_issues(
                report.issues, "passages.jsonl", line_no, rec_id, exc
            )
            continue

        if passage.passage_id in passage_map:
            report.issues.append(
                ValidationIssue(
                    layer="passages.jsonl",
                    line_no=line_no,
                    record_id=passage.passage_id,
                    field_path="passage_id",
                    message_en=f"Duplicate passage_id '{passage.passage_id}'",
                    message_ar=f"تكرار معرف الفقرة '{passage.passage_id}' في ملف الفقرات.",
                )
            )
            continue

        if (
            expected_license_tier is not None
            and passage.license_tier != expected_license_tier
        ):
            report.issues.append(
                ValidationIssue(
                    layer="passages.jsonl",
                    line_no=line_no,
                    record_id=passage.passage_id,
                    field_path="license_tier",
                    message_en=(
                        f"Expected license_tier '{expected_license_tier}', "
                        f"got '{passage.license_tier}'"
                    ),
                    message_ar=(
                        f"فئة الرخصة المتوقعة هي '{expected_license_tier}'، "
                        f"ولكن وجد '{passage.license_tier}'."
                    ),
                )
            )

        if expected_license_tier == "COMMERCIAL_CORE" and re.search(
            r"(?<![a-z0-9])(pending|rights[_-]pending|pending[_-]rights|clearance[_-]pending|pending[_-]clearance|release[_-]clearance[_-]pending|internal[_-]calibration[_-]only|unverified[_-]rights|rights[_-]unverified|unknown[_-]rights|rights[_-]unknown)(?![a-z0-9])",
            passage.source_provenance.lower(),
        ):
            report.issues.append(
                ValidationIssue(
                    layer="passages.jsonl",
                    line_no=line_no,
                    record_id=passage.passage_id,
                    field_path="source_provenance",
                    message_en=(
                        "Pending-rights or internal-calibration-only record cannot enter COMMERCIAL_CORE release store"
                    ),
                    message_ar=(
                        "لا يُسمح بدخول سجلات الحقوق المعلّقة أو المعايرة الداخلية إلى متجر الإصدار التجاري (COMMERCIAL_CORE)."
                    ),
                )
            )

        passage_map[passage.passage_id] = passage
        report.passage_count += 1
        report.unit_count += len(passage.units)
        tier_counter[passage.license_tier] += 1

    seen_ann_ids: Set[str] = set()
    seen_unit_targets: Set[Tuple[str, str]] = set()
    frame_counter: Counter = Counter()

    for line_no, raw_line in enumerate(
        a_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError as exc:
            report.issues.append(
                ValidationIssue(
                    layer="annotations.jsonl",
                    line_no=line_no,
                    record_id="",
                    field_path="",
                    message_en=f"Malformed JSON on line {line_no}: {exc.msg}",
                    message_ar=f"بنية JSON غير صالحة في السطر {line_no}: {exc.msg}",
                )
            )
            continue

        rec_id = str(payload.get("annotation_id", f"line_{line_no}"))
        try:
            ann = UnitAnnotationRecord.model_validate(payload)
        except ValidationError as exc:
            _append_pydantic_issues(
                report.issues, "annotations.jsonl", line_no, rec_id, exc
            )
            continue

        if ann.annotation_id in seen_ann_ids:
            report.issues.append(
                ValidationIssue(
                    layer="annotations.jsonl",
                    line_no=line_no,
                    record_id=ann.annotation_id,
                    field_path="annotation_id",
                    message_en=f"Duplicate annotation_id '{ann.annotation_id}'",
                    message_ar=f"تكرار معرف السجل '{ann.annotation_id}' في ملف التحليلات.",
                )
            )
            continue
        seen_ann_ids.add(ann.annotation_id)

        unit_key = (ann.passage_id, ann.target_unit_id)
        if unit_key in seen_unit_targets:
            report.issues.append(
                ValidationIssue(
                    layer="annotations.jsonl",
                    line_no=line_no,
                    record_id=ann.annotation_id,
                    field_path="target_unit_id",
                    message_en=(
                        f"Duplicate annotation for (passage_id='{ann.passage_id}', "
                        f"target_unit_id='{ann.target_unit_id}'); place competing readings "
                        f"inside interpretations[] or analyses[]"
                    ),
                    message_ar=(
                        f"تكرار التحليل للوحدة ({ann.passage_id} / {ann.target_unit_id})؛ "
                        f"توضع القراءات المتنافسة داخل interpretations[] أو analyses[]."
                    ),
                )
            )
            continue
        seen_unit_targets.add(unit_key)

        if ann.passage_id not in passage_map:
            report.issues.append(
                ValidationIssue(
                    layer="annotations.jsonl",
                    line_no=line_no,
                    record_id=ann.annotation_id,
                    field_path="passage_id",
                    message_en=(
                        f"Annotation references missing passage_id '{ann.passage_id}' "
                        f"not found in {p_path.name}"
                    ),
                    message_ar=(
                        f"يشير السجل إلى فقرة غير موجودة ('{ann.passage_id}') في ملف الفقرات."
                    ),
                )
            )
            continue

        try:
            validate_annotation_against_passage(
                ann, passage_map[ann.passage_id], lexicon_ids=lexicon_ids
            )
        except ValueError as exc:
            msg_en = str(exc)
            report.issues.append(
                ValidationIssue(
                    layer="cross-layer",
                    line_no=line_no,
                    record_id=ann.annotation_id,
                    field_path=f"{ann.passage_id}/{ann.target_unit_id}",
                    message_en=msg_en,
                    message_ar=_translate_error_to_arabic(msg_en),
                )
            )
            continue

        report.annotation_count += 1
        primary_loci = ann.interpretations[0].loci
        if any(it.loci for it in ann.interpretations):
            report.figurative_unit_count += 1
        else:
            report.literal_unit_count += 1
        report.locus_count += len(primary_loci)
        report.hard_negative_count += len(ann.hard_negative_cues)
        for loc in primary_loci:
            frame_counter[loc.analyses[0].frame.frame_type] += 1

    if require_non_empty and (report.passage_count == 0 or report.annotation_count == 0):
        report.issues.append(
            ValidationIssue(
                layer="store",
                line_no=None,
                record_id="",
                field_path="",
                message_en=(
                    f"Store is empty (passages={report.passage_count}, "
                    f"annotations={report.annotation_count}) while --require-non-empty was set"
                ),
                message_ar="المتجر فارغ بينما تم تفعيل خيار اشتراط وجود سجلات (--require-non-empty).",
            )
        )

    report.frame_counts = dict(frame_counter)
    report.license_tier_counts = dict(tier_counter)
    return report


@dataclass
class CombinedStoreValidationReport:
    store_reports: Dict[str, StoreValidationReport] = field(default_factory=dict)
    issues: List[ValidationIssue] = field(default_factory=list)
    total_passages: int = 0
    total_units: int = 0
    total_annotations: int = 0
    distinct_passage_ids: int = 0
    distinct_annotation_ids: int = 0
    distinct_target_keys: int = 0
    raw_pool_passages: int = 0
    raw_to_annotated_overlap_ids: List[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return len(self.issues) == 0 and all(r.is_valid for r in self.store_reports.values())


def validate_combined_stores(
    stores: Sequence[Union[Path, str, Tuple[Union[Path, str], Union[Path, str]]]],
    lexicon_path: Optional[Union[str, Path]] = None,
    raw_pool_path: Optional[Union[str, Path]] = None,
    require_non_empty: bool = True,
    expected_license_tier: Optional[LicenseTier] = None,
    verify_deterministic_passage_ids: bool = True,
) -> CombinedStoreValidationReport:
    """Reusable read-only integrity gate across multiple annotated stores."""
    report = CombinedStoreValidationReport()
    if not stores:
        report.issues.append(
            ValidationIssue(
                layer="combined",
                line_no=None,
                record_id="",
                field_path="",
                message_en="No stores provided to validate_combined_stores",
                message_ar="لم يتم تحديد أي متاجر للتحقق المجمّع.",
            )
        )
        return report

    global_passages: Dict[str, Tuple[str, bytes]] = {}
    global_ann_ids: Dict[str, str] = {}
    global_targets: Dict[Tuple[str, str], str] = {}

    for item in stores:
        if isinstance(item, tuple):
            p_path, a_path = Path(item[0]), Path(item[1])
            store_label = str(p_path.parent.name or p_path)
        else:
            s_dir = Path(item)
            p_path = s_dir / "passages.jsonl"
            a_path = s_dir / "annotations.jsonl"
            store_label = str(s_dir)

        s_rep = validate_store(
            passages_path=p_path,
            annotations_path=a_path,
            lexicon_path=lexicon_path,
            require_non_empty=require_non_empty,
            expected_license_tier=expected_license_tier,
        )
        report.store_reports[store_label] = s_rep
        report.issues.extend(s_rep.issues)

        if not p_path.is_file() or not a_path.is_file():
            continue

        local_units: Dict[str, Set[str]] = {}
        for line_no, raw_line in enumerate(p_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                p = PassageRecord.model_validate(json.loads(stripped))
            except Exception:
                continue

            report.total_passages += 1
            report.total_units += len(p.units)
            local_units[p.passage_id] = {u.unit_id for u in p.units}

            preimage = canonical_passage_preimage(p.doc_work_id, p.text_register, p.units)
            if verify_deterministic_passage_ids:
                expected_id = compute_passage_id(p.doc_work_id, p.text_register, p.units)
                if p.passage_id != expected_id:
                    report.issues.append(
                        ValidationIssue(
                            layer="combined.passages",
                            line_no=line_no,
                            record_id=p.passage_id,
                            field_path="passage_id",
                            message_en=(
                                f"Store '{store_label}': passage_id '{p.passage_id}' != deterministic '{expected_id}'"
                            ),
                            message_ar=f"معرف الفقرة '{p.passage_id}' لا يطابق المعرف الحتمي المحسوب.",
                        )
                    )

            if p.passage_id in global_passages:
                prev_store, _ = global_passages[p.passage_id]
                report.issues.append(
                    ValidationIssue(
                        layer="combined.passages",
                        line_no=line_no,
                        record_id=p.passage_id,
                        field_path="passage_id",
                        message_en=(
                            f"Cross-store duplicate passage_id '{p.passage_id}' in '{store_label}' "
                            f"(already seen in '{prev_store}')"
                        ),
                        message_ar=f"تكرار معرف الفقرة '{p.passage_id}' عبر المتاجر.",
                    )
                )
            else:
                global_passages[p.passage_id] = (store_label, preimage)

        for line_no, raw_line in enumerate(a_path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                ann = UnitAnnotationRecord.model_validate(json.loads(stripped))
            except Exception:
                continue

            report.total_annotations += 1
            if ann.passage_id not in local_units or ann.target_unit_id not in local_units[ann.passage_id]:
                report.issues.append(
                    ValidationIssue(
                        layer="combined.annotations",
                        line_no=line_no,
                        record_id=ann.annotation_id,
                        field_path="passage_id",
                        message_en=(
                            f"Store '{store_label}': annotation '{ann.annotation_id}' does not resolve locally "
                            f"to ({ann.passage_id}, {ann.target_unit_id})"
                        ),
                        message_ar="فشل ربط التحليل بالفقرة أو الوحدة داخل المتجر المحلي.",
                    )
                )

            if ann.annotation_id in global_ann_ids:
                report.issues.append(
                    ValidationIssue(
                        layer="combined.annotations",
                        line_no=line_no,
                        record_id=ann.annotation_id,
                        field_path="annotation_id",
                        message_en=(
                            f"Cross-store duplicate annotation_id '{ann.annotation_id}' in '{store_label}' "
                            f"(already seen in '{global_ann_ids[ann.annotation_id]}')"
                        ),
                        message_ar=f"تكرار معرف التحليل '{ann.annotation_id}' عبر المتاجر.",
                    )
                )
            else:
                global_ann_ids[ann.annotation_id] = store_label

            tkey = (ann.passage_id, ann.target_unit_id)
            if tkey in global_targets:
                report.issues.append(
                    ValidationIssue(
                        layer="combined.annotations",
                        line_no=line_no,
                        record_id=ann.annotation_id,
                        field_path="target_unit_id",
                        message_en=(
                            f"Cross-store duplicate target {tkey[0]}/{tkey[1]} in '{store_label}' "
                            f"(already seen in '{global_targets[tkey]}')"
                        ),
                        message_ar=f"تكرار استهداف الوحدة {tkey[0]}/{tkey[1]} عبر المتاجر.",
                    )
                )
            else:
                global_targets[tkey] = store_label

    report.distinct_passage_ids = len(global_passages)
    report.distinct_annotation_ids = len(global_ann_ids)
    report.distinct_target_keys = len(global_targets)

    # Separately report expected raw-to-annotated payload overlaps (not treated as corruption)
    if raw_pool_path is not None:
        rp_path = Path(raw_pool_path)
        if not rp_path.is_file():
            report.issues.append(
                ValidationIssue(
                    layer="combined.raw_pool",
                    line_no=None,
                    record_id="",
                    field_path="",
                    message_en=f"Raw pool file not found: {rp_path}",
                    message_ar=f"ملف الفقرات الخام غير موجود: {rp_path}",
                )
            )
        else:
            overlaps: List[str] = []
            for line_no, raw_line in enumerate(rp_path.read_text(encoding="utf-8").splitlines(), start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                p = PassageRecord.model_validate(json.loads(stripped))
                report.raw_pool_passages += 1
                preimage = canonical_passage_preimage(p.doc_work_id, p.text_register, p.units)
                if verify_deterministic_passage_ids:
                    expected_id = compute_passage_id(p.doc_work_id, p.text_register, p.units)
                    if p.passage_id != expected_id:
                        report.issues.append(
                            ValidationIssue(
                                layer="combined.raw_pool",
                                line_no=line_no,
                                record_id=p.passage_id,
                                field_path="passage_id",
                                message_en=f"Raw pool passage_id '{p.passage_id}' != deterministic '{expected_id}'",
                                message_ar="معرف الفقرة الخام لا يطابق المعرف الحتمي المحسوب.",
                            )
                        )
                if p.passage_id in global_passages:
                    _, ann_preimage = global_passages[p.passage_id]
                    if ann_preimage != preimage:
                        report.issues.append(
                            ValidationIssue(
                                layer="combined.raw_pool",
                                line_no=line_no,
                                record_id=p.passage_id,
                                field_path="passage_id",
                                message_en=f"Raw pool passage_id '{p.passage_id}' conflicts with annotated payload",
                                message_ar="تعارض محتوى الفقرة الخام مع فقرة موثقة بنفس المعرف.",
                            )
                        )
                    else:
                        overlaps.append(p.passage_id)
            report.raw_to_annotated_overlap_ids = overlaps

    return report


def generate_json_schemas() -> Dict[str, dict]:
    """Generate clean Draft 2020-12 JSON Schema dictionaries for BGRG v2.1-Core."""
    passage_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/abbaselhajj/arabic-bayan-dataset/docs/schema/passage_v21.schema.json",
        **PassageRecord.model_json_schema(),
    }
    annotation_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/abbaselhajj/arabic-bayan-dataset/docs/schema/annotation_v21.schema.json",
        **UnitAnnotationRecord.model_json_schema(),
    }
    lexicon_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://github.com/abbaselhajj/arabic-bayan-dataset/docs/schema/frozen_urfiyya_lexicon_v01.schema.json",
        **FrozenUrfiyyaLexicon.model_json_schema(),
    }
    return {
        "passage_v21.schema.json": passage_schema,
        "annotation_v21.schema.json": annotation_schema,
        "frozen_urfiyya_lexicon_v01.schema.json": lexicon_schema,
    }


def export_json_schemas(output_dir: Union[str, Path]) -> Dict[str, Path]:
    """Write JSON Schema files into `output_dir` (e.g. `docs/schema/`)."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: Dict[str, Path] = {}
    for filename, schema_obj in generate_json_schemas().items():
        target = out / filename
        target.write_text(
            json.dumps(schema_obj, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        written[filename] = target
    return written


def _resolve_store_paths(
    positional: List[str],
    store_dir: Optional[str],
    passages_arg: Optional[str],
    annotations_arg: Optional[str],
) -> Tuple[Path, Path]:
    if passages_arg and annotations_arg:
        return Path(passages_arg), Path(annotations_arg)
    if passages_arg or annotations_arg:
        raise ValueError("Specify both --passages and --annotations, or pass a store directory.")

    target_dir: Optional[Path] = None
    if store_dir:
        target_dir = Path(store_dir)
    elif len(positional) == 1:
        cand = Path(positional[0])
        if cand.is_dir() or not cand.suffix:
            target_dir = cand
        else:
            raise ValueError(
                f"Single file '{cand}' given; pass a directory or both passages.jsonl and annotations.jsonl."
            )
    elif len(positional) == 2:
        return Path(positional[0]), Path(positional[1])
    elif len(positional) == 0:
        target_dir = Path("data/samples")
    else:
        raise ValueError(f"Expected 0, 1 (directory), or 2 (files) positional paths, got {len(positional)}.")

    p_std = target_dir / "passages.jsonl"
    a_std = target_dir / "annotations.jsonl"
    if p_std.exists() or a_std.exists():
        return p_std, a_std
    p_v21 = target_dir / "passages_v21.jsonl"
    a_v21 = target_dir / "annotations_v21.jsonl"
    if p_v21.exists() and a_v21.exists():
        return p_v21, a_v21
    return p_std, a_std


def cli_main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Validate a BGRG v2.1-Core two-layer store (passages.jsonl + annotations.jsonl) "
            "and optionally export JSON Schemas."
        )
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="Store directory (e.g. data/samples/) OR two file paths: passages.jsonl annotations.jsonl",
    )
    parser.add_argument("-d", "--dir", dest="store_dir", help="Directory containing passages.jsonl and annotations.jsonl")
    parser.add_argument("-p", "--passages", help="Path to passages.jsonl")
    parser.add_argument("-a", "--annotations", help="Path to annotations.jsonl")
    parser.add_argument(
        "-l",
        "--lexicon",
        default=None,
        help="Path to frozen_urfiyya_lexicon.json (auto-detected at lexicons/frozen_urfiyya_lexicon.json if present)",
    )
    parser.add_argument(
        "--no-lexicon",
        action="store_true",
        help="Skip cross-checking lexicon_entry_id against frozen_urfiyya_lexicon.json",
    )
    parser.add_argument(
        "--require-non-empty",
        action="store_true",
        help="Fail if passages.jsonl or annotations.jsonl has 0 records",
    )
    parser.add_argument(
        "--expected-license-tier",
        choices=["COMMERCIAL_CORE", "SHAREALIKE_ISOLATED"],
        default=None,
        help="Enforce that all passages belong to a single license tier",
    )
    parser.add_argument(
        "--export-schemas",
        metavar="SCHEMA_DIR",
        default=None,
        help="Export Draft 2020-12 JSON Schemas to SCHEMA_DIR (e.g. docs/schema)",
    )

    args = parser.parse_args(argv)

    if args.export_schemas:
        written = export_json_schemas(args.export_schemas)
        for name, path in written.items():
            print(f"Exported schema: {path}")

    try:
        passages_path, annotations_path = _resolve_store_paths(
            args.paths, args.store_dir, args.passages, args.annotations
        )
    except ValueError as exc:
        print(f"Argument error: {exc}", file=sys.stderr)
        return 2

    lexicon_path: Optional[Path] = None
    if not args.no_lexicon:
        if args.lexicon is not None:
            lexicon_path = Path(args.lexicon)
        else:
            repo_default = Path(__file__).resolve().parents[2] / "lexicons" / "frozen_urfiyya_lexicon.json"
            cwd_default = Path("lexicons/frozen_urfiyya_lexicon.json")
            if cwd_default.is_file():
                lexicon_path = cwd_default
            elif repo_default.is_file():
                lexicon_path = repo_default

    report = validate_store(
        passages_path=passages_path,
        annotations_path=annotations_path,
        lexicon_path=lexicon_path,
        require_non_empty=args.require_non_empty,
        expected_license_tier=args.expected_license_tier,
    )
    print(report.format_summary())
    return 0 if report.is_valid else 1
