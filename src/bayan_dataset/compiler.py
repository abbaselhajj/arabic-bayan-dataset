"""Deterministic, evidence-preserving annotation compiler for BGRG v2.1-Core.

Converts explicitly reviewed structured candidates (`bayan-review-candidate/v1`)
into validated `PassageRecord` + `UnitAnnotationRecord` pairs plus a versioned
evidence sidecar (`bayan-evidence-sidecar/v1`). Unresolved, incomplete,
ambiguous, or out-of-schema candidates are quarantined (`bayan-quarantine/v1`)
rather than repaired, guessed, or converted into empty-locus negatives.
"""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Annotated, Any, Dict, List, Literal, Optional, Sequence, Set, Tuple, Union
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bayan_dataset.identity import compute_passage_id
from bayan_dataset.projection import project_to_base
from bayan_dataset.schema import (
    BaseSlice,
    CandidateAnalysis,
    HardNegativeCue,
    HemistichSpans,
    InterLocusRelation,
    IstiaraExtension,
    IstiaraFrame,
    KinayaFrame,
    KinayaMawsufTarget,
    KinayaNisbaTarget,
    KinayaSifaTarget,
    LicenseSPDX,
    LicenseTier,
    MajazAqliFrame,
    MajazMursalFrame,
    OntologicalCategory,
    PassageRecord,
    PassageUnit,
    QarinaSpec,
    RealizationKind,
    RhetoricalArgument,
    RhetoricalLocus,
    SliceGranularity,
    StreamPool,
    TashbihFrame,
    TashbihPair,
    TextRegister,
    UnitAnnotationRecord,
    UnitInterpretation,
)
from bayan_dataset.store_validator import (
    load_urfiyya_lexicon,
    validate_annotation_against_passage,
)

COMPILER_VERSION = "bayan-compiler/1.0.0"
INPUT_CONTRACT_VERSION = "bayan-review-candidate/v1"
SIDECAR_VERSION = "bayan-evidence-sidecar/v1"
QUARANTINE_VERSION = "bayan-quarantine/v1"

EvidenceStatus = Literal[
    "SOURCE_EXPLICIT",
    "ANNOTATOR_INFERRED",
    "UNSPECIFIED",
    "DISPUTED",
    "OUT_OF_SCHEMA",
]

ReviewStatus = Literal[
    "APPROVED",
    "NEEDS_REVIEW",
    "UNRESOLVED",
    "QUARANTINED",
]


class CompilationError(ValueError):
    """Raised when a reviewed candidate cannot be deterministically compiled."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _StrictInputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SurfaceSelector(_StrictInputModel):
    unit_id: Optional[str] = None
    text: str = Field(..., min_length=1)
    granularity: SliceGranularity
    occurrence: Optional[int] = Field(default=None, ge=1)


class CandidateUnitInput(_StrictInputModel):
    unit_id: str = Field(..., min_length=1)
    unit_kind: Literal["PROSE_SENTENCE", "POETIC_BAYT", "QURANIC_AYA"]
    text_display: str = Field(..., min_length=1)
    hemistich_spans: Optional[HemistichSpans] = None


class SourceMetadataInput(_StrictInputModel):
    doc_work_id: str = Field(..., min_length=1)
    author_id: Optional[str] = None
    split_cluster_id: str = Field(..., min_length=1)
    stream_pool: StreamPool
    license_tier: LicenseTier
    license_spdx: LicenseSPDX
    source_provenance: str = Field(..., min_length=1)
    page_locators: List[str] = Field(default_factory=list)
    text_register: TextRegister
    maqam_note_ar: Optional[str] = None


class CandidateArgumentInput(_StrictInputModel):
    realization: RealizationKind
    head_selector: Optional[SurfaceSelector] = None
    extent_selectors: List[SurfaceSelector] = Field(default_factory=list)
    coref_clitic_selectors: List[SurfaceSelector] = Field(default_factory=list)
    governor_selector: Optional[SurfaceSelector] = None
    nested_locus_id: Optional[str] = None
    category: Optional[OntologicalCategory] = None
    concept_gloss_ar: Optional[str] = None


class CandidateQarinaInput(_StrictInputModel):
    clue_nature: Literal["LAFZIYYA", "TARKIBIYYA_DAKHILIYYA", "SIYAQIYYA_KHARIJIYYA"]
    blocks_literal_meaning: bool
    anchor_selectors: List[SurfaceSelector] = Field(default_factory=list)
    explanation_ar: Optional[str] = None


class CandidateTashbihPairInput(_StrictInputModel):
    pair_id: str = Field(..., min_length=1)
    mushabbah: CandidateArgumentInput
    mushabbah_bihi: CandidateArgumentInput
    pair_adat: Optional[CandidateArgumentInput] = None
    pair_wajh: Optional[CandidateArgumentInput] = None
    baligh_syntax: Optional[
        Literal[
            "MUBTADA_KHABAR",
            "IDAFAT_MUSHABBAH_BIHI_ILA_MUSHABBAH",
            "HAL_WA_SAHIBUHA",
            "MAFUL_MUTLAQ",
        ]
    ] = None


class CandidateTashbihInput(_StrictInputModel):
    frame_type: Literal["TASHBIH"] = "TASHBIH"
    scope: Literal["MUFRAD", "TAMTHILI", "DIMNI", "MAQLUB"]
    pairing_topology: Literal["SINGLE", "MALFUF", "MAFRUQ", "TASWIYA", "JAM"] = "SINGLE"
    shared_adat: Optional[CandidateArgumentInput] = None
    adat_pos: Optional[Literal["HARF", "ISM", "FIL"]] = None
    shared_wajh: Optional[CandidateArgumentInput] = None
    pairings: List[CandidateTashbihPairInput] = Field(..., min_length=1)


class CandidateIstiaraExtensionInput(_StrictInputModel):
    kind: Literal["TARSHIH", "TAJRID"]
    selectors: List[SurfaceSelector] = Field(..., min_length=1)
    gloss_ar: Optional[str] = None


class CandidateIstiaraInput(_StrictInputModel):
    frame_type: Literal["ISTIARA"] = "ISTIARA"
    mention_mode: Literal["TASRIHIYYA", "MAKNIYYA", "TAMTHILIYYA"]
    locus_morphology: Literal[
        "ISM_JAMID_ASLIYYA", "FIL_TABAIYYA", "MUSHTAQ_TABAIYYA", "HARF_TABAIYYA"
    ]
    lafz_mustaar: Optional[CandidateArgumentInput] = None
    mustaar_lahu: CandidateArgumentInput
    mustaar_minhu: CandidateArgumentInput
    lazima_takhyiliyya: Optional[CandidateArgumentInput] = None
    jami: CandidateArgumentInput
    qarina: CandidateQarinaInput
    extensions: List[CandidateIstiaraExtensionInput] = Field(default_factory=list)


class CandidateMajazMursalInput(_StrictInputModel):
    frame_type: Literal["MAJAZ_MURSAL"] = "MAJAZ_MURSAL"
    alaqa: Literal[
        "SABABIYYA",
        "MUSABBABIYYA",
        "JUZIYYA",
        "KULLIYYA",
        "MAHALLIYYA",
        "HALLIYYA",
        "ITIBAR_MA_KANA",
        "ITIBAR_MA_YAKUN",
        "ALIYYA",
        "MUJAWARA",
    ]
    lafz_majazi: CandidateArgumentInput
    mana_haqiqi_murad: CandidateArgumentInput
    qarina: CandidateQarinaInput


class CandidateMajazAqliInput(_StrictInputModel):
    frame_type: Literal["MAJAZ_AQLI"] = "MAJAZ_AQLI"
    alaqa: Literal[
        "SABABIYYA",
        "ZAMANIYYA",
        "MAKANIYYA",
        "MASDARIYYA",
        "FAILIYYA",
        "MAFULIYYA",
    ]
    musnad: CandidateArgumentInput
    musnad_ilayhi_zahir: CandidateArgumentInput
    musnad_ilayhi_haqiqi: CandidateArgumentInput
    qarina: CandidateQarinaInput


class CandidateKinayaSifaTargetInput(_StrictInputModel):
    target_kind: Literal["SIFA"] = "SIFA"
    implied_sifa_category: Optional[OntologicalCategory] = None
    implied_sifa_gloss_ar: str
    mawsuf_bearer: CandidateArgumentInput


class CandidateKinayaMawsufTargetInput(_StrictInputModel):
    target_kind: Literal["MAWSUF"] = "MAWSUF"
    implied_mawsuf_category: Optional[OntologicalCategory] = None
    implied_mawsuf_gloss_ar: str


class CandidateKinayaNisbaTargetInput(_StrictInputModel):
    target_kind: Literal["NISBA"] = "NISBA"
    explicit_sifa: CandidateArgumentInput
    explicit_locus_container: CandidateArgumentInput
    mawsuf_anchor: CandidateArgumentInput
    polarity: Literal["AFFIRM_ATTRIBUTION", "NEGATE_ATTRIBUTION"] = "AFFIRM_ATTRIBUTION"
    proposition_gloss_ar: str


class CandidateKinayaInput(_StrictInputModel):
    frame_type: Literal["KINAYA"] = "KINAYA"
    inference_tier: Optional[Literal["QARIBA", "BAIDA_TALWIH"]] = None
    makni_bihi_surface: CandidateArgumentInput
    target: Annotated[
        Union[
            CandidateKinayaSifaTargetInput,
            CandidateKinayaMawsufTargetInput,
            CandidateKinayaNisbaTargetInput,
        ],
        Field(discriminator="target_kind"),
    ]
    qarina: Optional[CandidateQarinaInput] = None


CandidateAnyFrame = Annotated[
    Union[
        CandidateTashbihInput,
        CandidateIstiaraInput,
        CandidateMajazMursalInput,
        CandidateMajazAqliInput,
        CandidateKinayaInput,
    ],
    Field(discriminator="frame_type"),
]


class CandidateAnalysisInput(_StrictInputModel):
    rank: int = Field(default=1, ge=1)
    school_basis: Optional[
        Literal[
            "JUMHUR_QAZWINI_CANON",
            "SAKKAKI_REDUCTION",
            "ZAMAKHSHARI_TAFSIR",
            "PRAGMATIC_MAJAZ_KINAYA_DUALITY",
        ]
    ] = None
    novelty_tier: Optional[
        Literal["CREATIVE_NOVEL", "CONVENTIONAL_ACTIVE", "REVIVED_BY_TARSHIH"]
    ] = None
    frame: CandidateAnyFrame


class CandidateLocusInput(_StrictInputModel):
    locus_id: str = Field(..., min_length=1)
    context_sufficiency: Literal["SELF_CONTAINED", "CONTEXT_DEPENDENT"]
    single_sentence_fallback: Optional[
        Literal["SAME_AS_PRIMARY", "LITERAL_DEFAULT_INSUFFICIENT_QARINA"]
    ] = None
    locus_selectors: List[SurfaceSelector] = Field(..., min_length=1)
    analyses: List[CandidateAnalysisInput] = Field(..., min_length=1)


class CandidateInterpretationInput(_StrictInputModel):
    interpretation_rank: int = Field(default=1, ge=1)
    interpretation_note_ar: Optional[str] = None
    loci: List[CandidateLocusInput] = Field(default_factory=list)
    inter_locus_relations: List[InterLocusRelation] = Field(default_factory=list)


class CandidateHardNegativeCueInput(_StrictInputModel):
    trap_type: Literal[
        "TRAP_TAXONOMIC_KAF",
        "TRAP_EPISTEMIC_KAANNA",
        "TRAP_LITERAL_MITHL_PARITY",
        "TRAP_HAQIQA_URFIYYA_DEAD",
        "TRAP_LITERAL_KINAYA_LOOKALIKE",
        "TRAP_LITERAL_IDAFAT_GENITIVE",
    ]
    selectors: List[SurfaceSelector] = Field(..., min_length=1)
    lexicon_entry_id: Optional[str] = None
    reason_ar: Optional[str] = None


class FieldEvidence(_StrictInputModel):
    field_path: str = Field(..., min_length=1)
    status: EvidenceStatus
    note: Optional[str] = None
    source_locator: Optional[str] = None


class ReviewedCandidateRecord(_StrictInputModel):
    input_schema_version: Literal["bayan-review-candidate/v1"] = INPUT_CONTRACT_VERSION
    candidate_id: str = Field(..., min_length=1)
    annotation_id: Optional[str] = None
    review_status: ReviewStatus
    confirmed_literal_negative: bool = False
    source: SourceMetadataInput
    units: List[CandidateUnitInput] = Field(..., min_length=1)
    target_unit_id: str = Field(..., min_length=1)
    interpretations: List[CandidateInterpretationInput] = Field(default_factory=list)
    hard_negative_cues: List[CandidateHardNegativeCueInput] = Field(default_factory=list)
    field_evidence: List[FieldEvidence] = Field(default_factory=list)
    unresolved_fields: List[str] = Field(default_factory=list)
    review_notes: List[str] = Field(default_factory=list)


def resolve_surface_selector(
    selector: SurfaceSelector,
    unit_base_map: Dict[str, str],
    default_unit_id: str,
) -> BaseSlice:
    """Resolve a `SurfaceSelector` to exact half-open offsets on `text_base`."""
    uid = selector.unit_id or default_unit_id
    if uid not in unit_base_map:
        raise CompilationError(
            "UNKNOWN_UNIT",
            f"Surface selector '{selector.text}' references unknown unit_id '{uid}'",
        )
    text_base = unit_base_map[uid]
    sub = selector.text

    matches: List[int] = []
    pos = 0
    while True:
        idx = text_base.find(sub, pos)
        if idx == -1:
            break
        matches.append(idx)
        pos = idx + 1

    if not matches:
        raise CompilationError(
            "SURFACE_NOT_FOUND",
            f"Substring '{sub}' not found in unit '{uid}' text_base '{text_base}'",
        )
    if len(matches) > 1 and selector.occurrence is None:
        raise CompilationError(
            "AMBIGUOUS_SURFACE_MATCH",
            f"Substring '{sub}' occurs {len(matches)} times in unit '{uid}'; explicit 'occurrence' is required",
        )
    occ = selector.occurrence if selector.occurrence is not None else 1
    if occ > len(matches):
        raise CompilationError(
            "OCCURRENCE_OUT_OF_RANGE",
            f"Requested occurrence={occ} for '{sub}' in unit '{uid}', but only {len(matches)} match(es) exist",
        )
    start = matches[occ - 1]
    return BaseSlice(
        unit_id=uid,
        start=start,
        end=start + len(sub),
        text=sub,
        granularity=selector.granularity,
    )


def _compile_argument(
    arg: Optional[CandidateArgumentInput],
    unit_base_map: Dict[str, str],
    default_unit_id: str,
) -> RhetoricalArgument:
    if arg is None:
        return RhetoricalArgument(realization="NOT_APPLICABLE")
    return RhetoricalArgument(
        realization=arg.realization,
        head_slice=(
            resolve_surface_selector(arg.head_selector, unit_base_map, default_unit_id)
            if arg.head_selector is not None
            else None
        ),
        extent_slices=[
            resolve_surface_selector(s, unit_base_map, default_unit_id)
            for s in arg.extent_selectors
        ],
        coref_clitic_slices=[
            resolve_surface_selector(s, unit_base_map, default_unit_id)
            for s in arg.coref_clitic_selectors
        ],
        governor_slice=(
            resolve_surface_selector(arg.governor_selector, unit_base_map, default_unit_id)
            if arg.governor_selector is not None
            else None
        ),
        nested_locus_id=arg.nested_locus_id,
        category=arg.category,
        concept_gloss_ar=arg.concept_gloss_ar,
    )


def _compile_qarina(
    q: CandidateQarinaInput,
    unit_base_map: Dict[str, str],
    default_unit_id: str,
) -> QarinaSpec:
    return QarinaSpec(
        clue_nature=q.clue_nature,
        blocks_literal_meaning=q.blocks_literal_meaning,
        anchor_slices=[
            resolve_surface_selector(s, unit_base_map, default_unit_id)
            for s in q.anchor_selectors
        ],
        explanation_ar=q.explanation_ar,
    )


def _compile_frame(
    frame: CandidateAnyFrame,
    unit_base_map: Dict[str, str],
    default_unit_id: str,
):
    if isinstance(frame, CandidateTashbihInput):
        return TashbihFrame(
            scope=frame.scope,
            pairing_topology=frame.pairing_topology,
            shared_adat=_compile_argument(frame.shared_adat, unit_base_map, default_unit_id),
            adat_pos=frame.adat_pos,
            shared_wajh=_compile_argument(frame.shared_wajh, unit_base_map, default_unit_id),
            pairings=[
                TashbihPair(
                    pair_id=p.pair_id,
                    mushabbah=_compile_argument(p.mushabbah, unit_base_map, default_unit_id),
                    mushabbah_bihi=_compile_argument(p.mushabbah_bihi, unit_base_map, default_unit_id),
                    pair_adat=(
                        _compile_argument(p.pair_adat, unit_base_map, default_unit_id)
                        if p.pair_adat is not None
                        else None
                    ),
                    pair_wajh=(
                        _compile_argument(p.pair_wajh, unit_base_map, default_unit_id)
                        if p.pair_wajh is not None
                        else None
                    ),
                    baligh_syntax=p.baligh_syntax,
                )
                for p in frame.pairings
            ],
        )

    if isinstance(frame, CandidateIstiaraInput):
        return IstiaraFrame(
            mention_mode=frame.mention_mode,
            locus_morphology=frame.locus_morphology,
            lafz_mustaar=_compile_argument(frame.lafz_mustaar, unit_base_map, default_unit_id),
            mustaar_lahu=_compile_argument(frame.mustaar_lahu, unit_base_map, default_unit_id),
            mustaar_minhu=_compile_argument(frame.mustaar_minhu, unit_base_map, default_unit_id),
            lazima_takhyiliyya=_compile_argument(
                frame.lazima_takhyiliyya, unit_base_map, default_unit_id
            ),
            jami=_compile_argument(frame.jami, unit_base_map, default_unit_id),
            qarina=_compile_qarina(frame.qarina, unit_base_map, default_unit_id),
            extensions=[
                IstiaraExtension(
                    kind=ext.kind,
                    slices=[
                        resolve_surface_selector(s, unit_base_map, default_unit_id)
                        for s in ext.selectors
                    ],
                    gloss_ar=ext.gloss_ar,
                )
                for ext in frame.extensions
            ],
        )

    if isinstance(frame, CandidateMajazMursalInput):
        return MajazMursalFrame(
            alaqa=frame.alaqa,
            lafz_majazi=_compile_argument(frame.lafz_majazi, unit_base_map, default_unit_id),
            mana_haqiqi_murad=_compile_argument(
                frame.mana_haqiqi_murad, unit_base_map, default_unit_id
            ),
            qarina=_compile_qarina(frame.qarina, unit_base_map, default_unit_id),
        )

    if isinstance(frame, CandidateMajazAqliInput):
        return MajazAqliFrame(
            alaqa=frame.alaqa,
            musnad=_compile_argument(frame.musnad, unit_base_map, default_unit_id),
            musnad_ilayhi_zahir=_compile_argument(
                frame.musnad_ilayhi_zahir, unit_base_map, default_unit_id
            ),
            musnad_ilayhi_haqiqi=_compile_argument(
                frame.musnad_ilayhi_haqiqi, unit_base_map, default_unit_id
            ),
            qarina=_compile_qarina(frame.qarina, unit_base_map, default_unit_id),
        )

    if isinstance(frame, CandidateKinayaInput):
        if isinstance(frame.target, CandidateKinayaSifaTargetInput):
            target = KinayaSifaTarget(
                implied_sifa_category=frame.target.implied_sifa_category,
                implied_sifa_gloss_ar=frame.target.implied_sifa_gloss_ar,
                mawsuf_bearer=_compile_argument(
                    frame.target.mawsuf_bearer, unit_base_map, default_unit_id
                ),
            )
        elif isinstance(frame.target, CandidateKinayaMawsufTargetInput):
            target = KinayaMawsufTarget(
                implied_mawsuf_category=frame.target.implied_mawsuf_category,
                implied_mawsuf_gloss_ar=frame.target.implied_mawsuf_gloss_ar,
            )
        else:
            target = KinayaNisbaTarget(
                explicit_sifa=_compile_argument(
                    frame.target.explicit_sifa, unit_base_map, default_unit_id
                ),
                explicit_locus_container=_compile_argument(
                    frame.target.explicit_locus_container, unit_base_map, default_unit_id
                ),
                mawsuf_anchor=_compile_argument(
                    frame.target.mawsuf_anchor, unit_base_map, default_unit_id
                ),
                polarity=frame.target.polarity,
                proposition_gloss_ar=frame.target.proposition_gloss_ar,
            )
        return KinayaFrame(
            inference_tier=frame.inference_tier,
            makni_bihi_surface=_compile_argument(
                frame.makni_bihi_surface, unit_base_map, default_unit_id
            ),
            target=target,
            qarina=(
                _compile_qarina(frame.qarina, unit_base_map, default_unit_id)
                if frame.qarina is not None
                else None
            ),
        )

    raise CompilationError("UNSUPPORTED_FRAME", f"Unsupported frame type: {type(frame)}")


@dataclass
class CompiledCandidateOutcome:
    candidate_id: str
    outcome: Literal["ACCEPTED", "QUARANTINED"]
    passage: Optional[PassageRecord]
    annotation: Optional[UnitAnnotationRecord]
    sidecar: dict
    quarantine: Optional[dict]


def _make_quarantine_outcome(
    candidate_id: str,
    raw_candidate: dict,
    reasons: List[str],
    unresolved_fields: List[str],
    field_evidence: List[dict],
    source_refs: dict,
    warnings: List[str],
) -> CompiledCandidateOutcome:
    sidecar = {
        "sidecar_version": SIDECAR_VERSION,
        "compiler_version": COMPILER_VERSION,
        "candidate_id": candidate_id,
        "outcome": "QUARANTINED",
        "compiled_passage_id": None,
        "compiled_annotation_id": None,
        "source_references": source_refs,
        "field_evidence": field_evidence,
        "mechanical_defaults": [],
        "warnings": warnings,
        "unresolved_fields": unresolved_fields,
        "original_candidate": raw_candidate,
    }
    quarantine = {
        "quarantine_version": QUARANTINE_VERSION,
        "compiler_version": COMPILER_VERSION,
        "candidate_id": candidate_id,
        "outcome": "QUARANTINED",
        "reasons": reasons,
        "unresolved_fields": unresolved_fields,
        "original_candidate": raw_candidate,
    }
    return CompiledCandidateOutcome(
        candidate_id=candidate_id,
        outcome="QUARANTINED",
        passage=None,
        annotation=None,
        sidecar=sidecar,
        quarantine=quarantine,
    )


def compile_candidate(
    raw_candidate: dict,
    lexicon_ids: Optional[Set[str]] = None,
) -> CompiledCandidateOutcome:
    """Deterministically compile or quarantine a single raw candidate dict."""
    cid = str(raw_candidate.get("candidate_id") or "<missing_candidate_id>")
    raw_source = raw_candidate.get("source") if isinstance(raw_candidate.get("source"), dict) else {}
    source_refs = {
        "doc_work_id": raw_source.get("doc_work_id"),
        "source_provenance": raw_source.get("source_provenance"),
        "page_locators": raw_source.get("page_locators", []),
    }

    try:
        cand = ReviewedCandidateRecord.model_validate(raw_candidate)
    except ValidationError as exc:
        reasons = [
            f"{'.'.join(str(p) for p in err.get('loc', ()))}: {err.get('msg')}"
            for err in exc.errors()
        ]
        return _make_quarantine_outcome(
            candidate_id=cid,
            raw_candidate=raw_candidate,
            reasons=reasons,
            unresolved_fields=list(raw_candidate.get("unresolved_fields") or []),
            field_evidence=list(raw_candidate.get("field_evidence") or []),
            source_refs=source_refs,
            warnings=[],
        )

    evidence_dicts = [fe.model_dump(exclude_none=True) for fe in cand.field_evidence]
    quarantine_reasons: List[str] = []
    warnings: List[str] = []

    if cand.review_status != "APPROVED":
        quarantine_reasons.append(
            f"review_status='{cand.review_status}' (only APPROVED candidates may be compiled)"
        )
    if cand.unresolved_fields:
        quarantine_reasons.append(
            f"Candidate has unresolved_fields: {cand.unresolved_fields}"
        )
    out_of_schema = [fe.field_path for fe in cand.field_evidence if fe.status == "OUT_OF_SCHEMA"]
    if out_of_schema:
        quarantine_reasons.append(
            f"Candidate has OUT_OF_SCHEMA evidence on fields: {out_of_schema}"
        )

    total_loci = sum(len(it.loci) for it in cand.interpretations)
    if total_loci == 0 and not cand.confirmed_literal_negative:
        quarantine_reasons.append(
            "Candidate has zero figurative loci without confirmed_literal_negative=True; "
            "refusing to convert unresolved/empty candidate into a literal negative"
        )

    if quarantine_reasons:
        return _make_quarantine_outcome(
            candidate_id=cand.candidate_id,
            raw_candidate=raw_candidate,
            reasons=quarantine_reasons,
            unresolved_fields=list(cand.unresolved_fields),
            field_evidence=evidence_dicts,
            source_refs=source_refs,
            warnings=warnings,
        )

    try:
        compiled_units: List[PassageUnit] = []
        unit_base_map: Dict[str, str] = {}
        for idx, u in enumerate(cand.units):
            text_base, _ = project_to_base(u.text_display)
            pu = PassageUnit(
                unit_id=u.unit_id,
                unit_index=idx,
                unit_kind=u.unit_kind,
                text_display=u.text_display,
                text_base=text_base,
                hemistich_spans=u.hemistich_spans,
            )
            compiled_units.append(pu)
            unit_base_map[u.unit_id] = text_base

        passage_id = compute_passage_id(
            doc_work_id=cand.source.doc_work_id,
            text_register=cand.source.text_register,
            units=compiled_units,
        )
        passage = PassageRecord(
            passage_id=passage_id,
            doc_work_id=cand.source.doc_work_id,
            author_id=cand.source.author_id,
            split_cluster_id=cand.source.split_cluster_id,
            stream_pool=cand.source.stream_pool,
            license_tier=cand.source.license_tier,
            license_spdx=cand.source.license_spdx,
            source_provenance=cand.source.source_provenance,
            text_register=cand.source.text_register,
            maqam_note_ar=cand.source.maqam_note_ar,
            units=compiled_units,
        )

        mechanical_defaults: List[dict] = []
        compiled_interps: List[UnitInterpretation] = []
        for it in cand.interpretations:
            compiled_loci: List[RhetoricalLocus] = []
            for loc in it.loci:
                compiled_analyses: List[CandidateAnalysis] = []
                for a in loc.analyses:
                    if a.school_basis is None:
                        school = "JUMHUR_QAZWINI_CANON"
                        mechanical_defaults.append(
                            {
                                "field": f"{loc.locus_id}.analysis[{a.rank}].school_basis",
                                "applied_default": school,
                                "note": "Schema operational default; not a source-supported scholarly claim.",
                            }
                        )
                    else:
                        school = a.school_basis

                    if a.novelty_tier is None:
                        novelty = "CONVENTIONAL_ACTIVE"
                        mechanical_defaults.append(
                            {
                                "field": f"{loc.locus_id}.analysis[{a.rank}].novelty_tier",
                                "applied_default": novelty,
                                "note": "Schema operational default; not a source-supported scholarly claim.",
                            }
                        )
                    else:
                        novelty = a.novelty_tier

                    compiled_frame = _compile_frame(
                        a.frame, unit_base_map, cand.target_unit_id
                    )
                    if isinstance(compiled_frame, IstiaraFrame) and not compiled_frame.extensions:
                        warnings.append(
                            f"{loc.locus_id}: empty extensions computes MUTLAQA; confirm absence was reviewed rather than unspecified."
                        )
                    compiled_analyses.append(
                        CandidateAnalysis(
                            rank=a.rank,
                            school_basis=school,
                            novelty_tier=novelty,
                            frame=compiled_frame,
                        )
                    )

                if loc.single_sentence_fallback is None:
                    fallback_val = (
                        "LITERAL_DEFAULT_INSUFFICIENT_QARINA"
                        if loc.context_sufficiency == "CONTEXT_DEPENDENT"
                        else "SAME_AS_PRIMARY"
                    )
                    mechanical_defaults.append(
                        {
                            "field": f"{loc.locus_id}.single_sentence_fallback",
                            "applied_default": fallback_val,
                            "note": "Legacy compatibility fallback; LITERAL_DEFAULT_INSUFFICIENT_QARINA is not a certified literal negative.",
                        }
                    )

                compiled_loci.append(
                    RhetoricalLocus(
                        locus_id=loc.locus_id,
                        context_sufficiency=loc.context_sufficiency,
                        single_sentence_fallback=loc.single_sentence_fallback,
                        locus_slices=[
                            resolve_surface_selector(s, unit_base_map, cand.target_unit_id)
                            for s in loc.locus_selectors
                        ],
                        analyses=compiled_analyses,
                    )
                )

            compiled_interps.append(
                UnitInterpretation(
                    interpretation_rank=it.interpretation_rank,
                    interpretation_note_ar=it.interpretation_note_ar,
                    loci=compiled_loci,
                    inter_locus_relations=it.inter_locus_relations,
                )
            )

        compiled_cues = [
            HardNegativeCue(
                trap_type=cue.trap_type,
                slices=[
                    resolve_surface_selector(s, unit_base_map, cand.target_unit_id)
                    for s in cue.selectors
                ],
                lexicon_entry_id=cue.lexicon_entry_id,
                reason_ar=cue.reason_ar,
            )
            for cue in cand.hard_negative_cues
        ]

        ann_id = cand.annotation_id or f"ann_{passage_id}_{cand.target_unit_id}"
        if compiled_interps:
            ann = UnitAnnotationRecord(
                annotation_id=ann_id,
                passage_id=passage_id,
                target_unit_id=cand.target_unit_id,
                interpretations=compiled_interps,
                hard_negative_cues=compiled_cues,
            )
        else:
            ann = UnitAnnotationRecord(
                annotation_id=ann_id,
                passage_id=passage_id,
                target_unit_id=cand.target_unit_id,
                hard_negative_cues=compiled_cues,
            )

        validate_annotation_against_passage(ann, passage, lexicon_ids=lexicon_ids)

    except (CompilationError, ValidationError, ValueError) as exc:
        return _make_quarantine_outcome(
            candidate_id=cand.candidate_id,
            raw_candidate=raw_candidate,
            reasons=[str(exc)],
            unresolved_fields=list(cand.unresolved_fields),
            field_evidence=evidence_dicts,
            source_refs=source_refs,
            warnings=warnings,
        )

    sidecar = {
        "sidecar_version": SIDECAR_VERSION,
        "compiler_version": COMPILER_VERSION,
        "candidate_id": cand.candidate_id,
        "outcome": "ACCEPTED",
        "compiled_passage_id": passage.passage_id,
        "compiled_annotation_id": ann.annotation_id,
        "target_unit_id": ann.target_unit_id,
        "source_references": source_refs,
        "field_evidence": evidence_dicts,
        "mechanical_defaults": mechanical_defaults,
        "warnings": warnings,
        "unresolved_fields": list(cand.unresolved_fields),
        "review_notes": list(cand.review_notes),
        "original_candidate": raw_candidate,
    }
    return CompiledCandidateOutcome(
        candidate_id=cand.candidate_id,
        outcome="ACCEPTED",
        passage=passage,
        annotation=ann,
        sidecar=sidecar,
        quarantine=None,
    )


def compile_candidates(
    raw_candidates: Sequence[dict],
    lexicon_ids: Optional[Set[str]] = None,
) -> dict:
    """Compile a sequence of raw candidate dicts deterministically."""
    passages_by_id: Dict[str, PassageRecord] = {}
    annotations: List[UnitAnnotationRecord] = []
    sidecars: List[dict] = []
    quarantined: List[dict] = []
    seen_targets: Set[Tuple[str, str]] = set()
    seen_ann_ids: Set[str] = set()

    for raw in raw_candidates:
        res = compile_candidate(raw, lexicon_ids=lexicon_ids)
        if res.outcome == "ACCEPTED":
            assert res.passage is not None and res.annotation is not None
            tkey = (res.annotation.passage_id, res.annotation.target_unit_id)
            if tkey in seen_targets or res.annotation.annotation_id in seen_ann_ids:
                q_out = _make_quarantine_outcome(
                    candidate_id=res.candidate_id,
                    raw_candidate=raw,
                    reasons=[
                        f"Duplicate compiled target {tkey[0]}/{tkey[1]} or annotation_id '{res.annotation.annotation_id}' in batch"
                    ],
                    unresolved_fields=list(res.sidecar.get("unresolved_fields", [])),
                    field_evidence=list(res.sidecar.get("field_evidence", [])),
                    source_refs=dict(res.sidecar.get("source_references", {})),
                    warnings=list(res.sidecar.get("warnings", [])),
                )
                sidecars.append(q_out.sidecar)
                assert q_out.quarantine is not None
                quarantined.append(q_out.quarantine)
                continue

            seen_targets.add(tkey)
            seen_ann_ids.add(res.annotation.annotation_id)
            passages_by_id.setdefault(res.passage.passage_id, res.passage)
            annotations.append(res.annotation)
            sidecars.append(res.sidecar)
        else:
            sidecars.append(res.sidecar)
            assert res.quarantine is not None
            quarantined.append(res.quarantine)

    return {
        "passages": list(passages_by_id.values()),
        "annotations": annotations,
        "sidecars": sidecars,
        "quarantined": quarantined,
    }


def compile_jsonl_file(
    input_path: Path,
    output_dir: Path,
    lexicon_path: Optional[Path] = None,
) -> dict:
    """Read reviewed candidates JSONL and write accepted, sidecar, and quarantine JSONL outputs."""
    lex_ids: Optional[Set[str]] = None
    if lexicon_path is not None:
        lex = load_urfiyya_lexicon(lexicon_path)
        lex_ids = {e.entry_id for e in lex.entries}

    raw_candidates = [
        json.loads(ln)
        for ln in input_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]
    compiled = compile_candidates(raw_candidates, lexicon_ids=lex_ids)

    output_dir.mkdir(parents=True, exist_ok=True)
    passages_out = output_dir / "passages.jsonl"
    annotations_out = output_dir / "annotations.jsonl"
    sidecars_out = output_dir / "evidence_sidecars.jsonl"
    quarantine_out = output_dir / "quarantined.jsonl"

    passages_out.write_text(
        "".join(
            json.dumps(p.model_dump(exclude_none=True), ensure_ascii=False) + "\n"
            for p in compiled["passages"]
        ),
        encoding="utf-8",
    )
    annotations_out.write_text(
        "".join(
            json.dumps(a.model_dump(exclude_none=True), ensure_ascii=False) + "\n"
            for a in compiled["annotations"]
        ),
        encoding="utf-8",
    )
    sidecars_out.write_text(
        "".join(json.dumps(s, ensure_ascii=False) + "\n" for s in compiled["sidecars"]),
        encoding="utf-8",
    )
    quarantine_out.write_text(
        "".join(json.dumps(q, ensure_ascii=False) + "\n" for q in compiled["quarantined"]),
        encoding="utf-8",
    )

    return {
        "compiler_version": COMPILER_VERSION,
        "input_candidates": len(raw_candidates),
        "accepted_passages": len(compiled["passages"]),
        "accepted_annotations": len(compiled["annotations"]),
        "quarantined": len(compiled["quarantined"]),
        "sidecars": len(compiled["sidecars"]),
        "outputs": {
            "passages": str(passages_out),
            "annotations": str(annotations_out),
            "evidence_sidecars": str(sidecars_out),
            "quarantined": str(quarantine_out),
        },
    }


def cli_main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic evidence-preserving BGRG v2.1-Core annotation compiler."
    )
    parser.add_argument("--input", required=True, help="Input reviewed candidates JSONL")
    parser.add_argument("--output-dir", required=True, help="Output directory for compiled JSONL & sidecars")
    parser.add_argument(
        "--lexicon",
        default=None,
        help="Path to frozen_urfiyya_lexicon.json (auto-detected if omitted)",
    )
    parser.add_argument(
        "--no-lexicon",
        action="store_true",
        help="Skip lexicon entry_id validation",
    )
    args = parser.parse_args(argv)

    lex_path: Optional[Path] = None
    if not args.no_lexicon:
        if args.lexicon is not None:
            lex_path = Path(args.lexicon)
        else:
            default_lex = Path(__file__).resolve().parents[2] / "lexicons" / "frozen_urfiyya_lexicon.json"
            if default_lex.is_file():
                lex_path = default_lex

    summary = compile_jsonl_file(
        input_path=Path(args.input),
        output_dir=Path(args.output_dir),
        lexicon_path=lex_path,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0
