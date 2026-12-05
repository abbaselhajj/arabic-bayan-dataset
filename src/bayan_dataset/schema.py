"""BGRG v2.1-Core Pydantic data contract for Arabic 'Ilm al-Bayan.

Preserves full BGRG v2.1 two-layer expressiveness (`passages.jsonl` + `annotations.jsonl`)
and strict classical invariants while enabling fast Core-profile authoring:
- `OntologicalCategory` (`category`, `implied_sifa_category`, `implied_mawsuf_category`)
  is optional everywhere, including on `ELIDED_CONCEPT` when `concept_gloss_ar` is supplied.
- `head_slice` is optional (`extent_slices` is the primary required surface anchor).
- `nested_locus_id`, `inter_locus_relations`, `MAJAZ_AQLI`, and secondary
  `interpretations[]` / `analyses[]` are optional, while remaining fully validated when used.
"""

import re
import unicodedata
from typing import Annotated, Dict, List, Literal, Optional, Set, Tuple, Union
from pydantic import BaseModel, Field, model_validator

from bayan_dataset.projection import (
    INVISIBLE_FORMAT_CHARS,
    PRESERVED_COMBINING_HAMZA_MADDA,
    project_to_base,
)

# ============================================================================
# 1. Layer 1: Normalized Passage & Poetic Unit Storage (`passages.jsonl`)
# ============================================================================

COMMERCIAL_SAFE_LICENSES = {"Public-Domain", "CC0-1.0", "CC-BY-4.0", "CC-BY-2.5"}
SHAREALIKE_LICENSES = {"CC-BY-SA-4.0", "CC-BY-SA-3.0-IGO"}

LicenseTier = Literal["COMMERCIAL_CORE", "SHAREALIKE_ISOLATED"]
LicenseSPDX = Literal[
    "Public-Domain", "CC0-1.0", "CC-BY-4.0", "CC-BY-2.5", "CC-BY-SA-4.0", "CC-BY-SA-3.0-IGO"
]

TextRegister = Literal[
    "QURAN_IMLAI_STANDARD",
    "HADITH",
    "CLASSICAL_POETRY",
    "CLASSICAL_PROSE",
    "MSA_LITERARY",
    "MSA_JOURNALISTIC",
    "MSA_EXPOSITORY",
]

StreamPool = Literal[
    "ENRICHED_TRAIN_DIAGNOSTIC",
    "NATURAL_PREVALENCE_BENCHMARK",
    "CANONICAL_SHAWAAHID_TRAIN_ONLY",
]


class HemistichSpans(BaseModel):
    """Character [start, end] offsets on `PassageUnit.text_base` for two-hemistich poetry."""

    sadr: Tuple[int, int]
    ajuz: Tuple[int, int]

    @model_validator(mode="after")
    def check_hemistich_order(self):
        s0, e0 = self.sadr
        s1, e1 = self.ajuz
        if not (0 <= s0 < e0 <= s1 < e1):
            raise ValueError(f"Invalid hemistich spans sadr={self.sadr}, ajuz={self.ajuz}")
        return self


class PassageUnit(BaseModel):
    unit_id: str
    unit_index: int = Field(..., ge=0)
    unit_kind: Literal["PROSE_SENTENCE", "POETIC_BAYT", "QURANIC_AYA"]
    text_display: str
    text_base: str
    hemistich_spans: Optional[HemistichSpans] = None

    @model_validator(mode="after")
    def check_unit_text_integrity(self):
        if any(ch in INVISIBLE_FORMAT_CHARS for ch in self.text_display):
            raise ValueError(
                f"Unit {self.unit_id} text_display contains invisible formatting characters!"
            )
        if self.text_display != unicodedata.normalize("NFC", self.text_display):
            raise ValueError(f"Unit {self.unit_id} text_display must be NFC-normalized!")
        if any(ch in PRESERVED_COMBINING_HAMZA_MADDA for ch in self.text_base):
            raise ValueError(
                f"Unit {self.unit_id} text_base contains uncomposed combining hamza/madda!"
            )

        expected_base, _ = project_to_base(self.text_display)
        if self.text_base != expected_base:
            raise ValueError(
                f"Unit {self.unit_id} text_base mismatch: expected '{expected_base}', got '{self.text_base}'"
            )

        if self.hemistich_spans is not None:
            if self.unit_kind != "POETIC_BAYT":
                raise ValueError("hemistich_spans is only valid for POETIC_BAYT units")
            if self.hemistich_spans.ajuz[1] > len(self.text_base):
                raise ValueError("hemistich_spans ajuz exceeds text_base length")
        return self


SchemaVersion = Literal["2.1.0", "2.2.0", "2.2.0-exp"]


class PassageRecord(BaseModel):
    """Layer 1 normalized text passage (`passages.jsonl`)."""

    schema_version: SchemaVersion = "2.1.0"
    passage_id: str
    doc_work_id: str
    author_id: Optional[str] = None
    split_cluster_id: str
    stream_pool: StreamPool
    license_tier: LicenseTier
    license_spdx: LicenseSPDX
    source_provenance: str
    text_register: TextRegister
    maqam_note_ar: Optional[str] = None
    units: List[PassageUnit] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_passage_invariants(self):
        if self.schema_version == "2.1.0" and self.license_spdx == "CC-BY-2.5":
            raise ValueError("CC-BY-2.5 requires schema_version in ('2.2.0', '2.2.0-exp')")
        lic_lower = self.license_spdx.lower()
        prov_lower = self.source_provenance.lower()
        combined_lower = f"{lic_lower} {prov_lower}"
        forbidden_substrings = ("openiti", "aramip", "bayan_")
        has_nc_token = (
            "nc" in lic_lower
            or re.search(r"(?<![a-z0-9])nc(?![a-z0-9])", prov_lower) is not None
        )
        if has_nc_token or any(sub in combined_lower for sub in forbidden_substrings):
            raise ValueError(
                "NC-restricted or forbidden sources (openiti, aramip, bayan_, nc) are forbidden in commercial-clean pools!"
            )
        if (
            self.license_tier == "COMMERCIAL_CORE"
            and self.license_spdx not in COMMERCIAL_SAFE_LICENSES
        ):
            raise ValueError(
                f"License {self.license_spdx} cannot enter COMMERCIAL_CORE; isolate in SHAREALIKE_ISOLATED!"
            )
        if (
            self.license_tier == "SHAREALIKE_ISOLATED"
            and self.license_spdx not in SHAREALIKE_LICENSES
        ):
            raise ValueError(
                f"SHAREALIKE_ISOLATED expects copyleft SA license, got {self.license_spdx}"
            )

        seen_ids: Set[str] = set()
        for idx, u in enumerate(self.units):
            if u.unit_index != idx:
                raise ValueError(
                    f"Passage {self.passage_id}: unit_index {u.unit_index} != expected {idx}"
                )
            if u.unit_id in seen_ids:
                raise ValueError(
                    f"Passage {self.passage_id}: duplicate unit_id '{u.unit_id}'"
                )
            seen_ids.add(u.unit_id)
        return self


# ============================================================================
# 2. Layer 2: Standoff Rhetorical Frame Graph (`annotations.jsonl`)
# ============================================================================

OntologicalCategory = Literal[
    "INSAN",                       # 1. إنسان / عاقل فرد
    "MUASSASA_JAMA_A",             # 2. مؤسسة أو دولة أو جماعة أو كيان اعتباري
    "GHAYBI_ROUHANI",              # 3. غيبي أو روحاني
    "HAYAWAN",                     # 4. حيوان
    "NABAT",                       # 5. نبات
    "JAMAD_TABII",                 # 6. جماد أو عنصر طبيعي
    "MASNU_MADDI",                 # 7. مصنوع مادي
    "UDW_JASADI",                  # 8. عضو أو جزء جسدي
    "MAKAN",                       # 9. حيز مكاني
    "ZAMAN",                       # 10. زمان / دهر
    "HADATH_HISSI",                # 11. حدث أو فعل حسي
    "SIFA_HISSIYYA",               # 12. صفة حسية
    "HALA_NAFSIYYA_WIJDANIYYA",    # 13. حالة نفسية أو انفعالية
    "SIFA_KHULUQIYYA_IJTIMAIYYA",  # 14. قيمة خلقية أو اجتماعية
    "MANA_DHUHNI_MUJARRAD",        # 15. معنى ذهني أو كلي مجرد
    "MASHHAD_TARKIBI",             # 16. هيئة أو مشهد مركب منتزع من متعدد
]

SliceGranularity = Literal[
    "WORD",
    "SUBWORD_PROCLITIC",
    "SUBWORD_STEM",
    "SUBWORD_ENCLITIC",
    "PHRASE",
    "CLAUSE",
]


class BaseSlice(BaseModel):
    unit_id: str  # References PassageUnit.unit_id inside the parent PassageRecord
    start: int = Field(..., ge=0)
    end: int = Field(..., gt=0)
    text: str
    granularity: SliceGranularity

    @model_validator(mode="after")
    def check_slice_bounds(self):
        if self.end <= self.start:
            raise ValueError(f"Invalid slice bounds [{self.start}, {self.end}]")
        if len(self.text) != (self.end - self.start):
            raise ValueError(
                f"Slice length {self.end - self.start} != len('{self.text}')={len(self.text)}"
            )
        return self


RealizationKind = Literal[
    "SURFACE",
    "COVERT_PRONOUN",
    "ELIDED_CONCEPT",
    "NOT_APPLICABLE",
]


class RhetoricalArgument(BaseModel):
    realization: RealizationKind
    head_slice: Optional[BaseSlice] = None
    extent_slices: List[BaseSlice] = Field(default_factory=list)
    coref_clitic_slices: List[BaseSlice] = Field(default_factory=list)
    governor_slice: Optional[BaseSlice] = None
    nested_locus_id: Optional[str] = None
    category: Optional[OntologicalCategory] = None
    concept_gloss_ar: Optional[str] = None

    @model_validator(mode="after")
    def validate_argument_invariants(self):
        if self.realization == "SURFACE":
            if not self.extent_slices:
                raise ValueError("SURFACE argument requires non-empty extent_slices")
            for a, b in zip(self.extent_slices, self.extent_slices[1:]):
                if a.unit_id == b.unit_id and a.end > b.start:
                    raise ValueError(f"Overlapping or unsorted extent_slices: {a} vs {b}")
            if self.head_slice is not None:
                contained = any(
                    ext.unit_id == self.head_slice.unit_id
                    and ext.start <= self.head_slice.start
                    and self.head_slice.end <= ext.end
                    for ext in self.extent_slices
                )
                if not contained:
                    raise ValueError(
                        f"head_slice {self.head_slice} must lie inside extent_slices {self.extent_slices}"
                    )
        else:
            if self.extent_slices or self.head_slice:
                raise ValueError(
                    f"{self.realization} argument cannot carry surface head_slice or extent_slices"
                )

        if self.realization == "COVERT_PRONOUN" and self.governor_slice is None:
            raise ValueError("COVERT_PRONOUN requires governor_slice")
        if self.realization != "COVERT_PRONOUN" and self.governor_slice is not None:
            raise ValueError("governor_slice is only valid for COVERT_PRONOUN")

        # BGRG v2.1-Core: `category` is optional on ELIDED_CONCEPT when `concept_gloss_ar` is provided!
        if self.realization == "ELIDED_CONCEPT":
            if not self.concept_gloss_ar or not self.concept_gloss_ar.strip():
                raise ValueError("ELIDED_CONCEPT requires concise 'concept_gloss_ar'")

        if self.nested_locus_id is not None and self.realization != "SURFACE":
            raise ValueError(
                "nested_locus_id requires a SURFACE argument spanning the nested figure"
            )
        return self


def _not_applicable_arg() -> RhetoricalArgument:
    return RhetoricalArgument(realization="NOT_APPLICABLE")


QarinaClueNature = Literal[
    "LAFZIYYA",
    "TARKIBIYYA_DAKHILIYYA",
    "SIYAQIYYA_KHARIJIYYA",
    "HALIYYA_MAQAMIYYA",
    "URFIYYA_SHARIYYA",
]


class QarinaSpec(BaseModel):
    clue_nature: QarinaClueNature
    blocks_literal_meaning: bool
    anchor_slices: List[BaseSlice] = Field(default_factory=list)
    explanation_ar: Optional[str] = None

    @model_validator(mode="after")
    def check_qarina_slices(self):
        if (
            self.clue_nature in ("LAFZIYYA", "SIYAQIYYA_KHARIJIYYA")
            and not self.anchor_slices
        ):
            raise ValueError(f"{self.clue_nature} requires non-empty anchor_slices")
        if self.clue_nature in ("HALIYYA_MAQAMIYYA", "URFIYYA_SHARIYYA"):
            if not self.explanation_ar or not self.explanation_ar.strip():
                raise ValueError(
                    f"{self.clue_nature} requires non-empty explanation_ar"
                )
        for a, b in zip(self.anchor_slices, self.anchor_slices[1:]):
            if a.unit_id == b.unit_id and a.end > b.start:
                raise ValueError(
                    f"Overlapping or unsorted qarina anchor_slices: {a} vs {b}"
                )
        return self


# --- Family-Specific Frames (4 Core 'Ilm al-Bayan + Optional Majaz 'Aqli) ---


class TashbihPair(BaseModel):
    pair_id: str
    mushabbah: RhetoricalArgument
    mushabbah_bihi: RhetoricalArgument
    pair_adat: Optional[RhetoricalArgument] = None
    pair_wajh: Optional[RhetoricalArgument] = None
    baligh_syntax: Optional[
        Literal[
            "MUBTADA_KHABAR",
            "IDAFAT_MUSHABBAH_BIHI_ILA_MUSHABBAH",
            "HAL_WA_SAHIBUHA",
            "MAFUL_MUTLAQ",
        ]
    ] = None


class TashbihFrame(BaseModel):
    frame_type: Literal["TASHBIH"] = "TASHBIH"
    rhetorical_science: Literal["ILM_AL_BAYAN"] = "ILM_AL_BAYAN"
    scope: Literal["MUFRAD", "TAMTHILI", "DIMNI", "MAQLUB"]
    pairing_topology: Literal["SINGLE", "MALFUF", "MAFRUQ", "TASWIYA", "JAM"] = "SINGLE"
    shared_adat: RhetoricalArgument = Field(default_factory=_not_applicable_arg)
    adat_pos: Optional[Literal["HARF", "ISM", "FIL"]] = None
    shared_wajh: RhetoricalArgument = Field(default_factory=_not_applicable_arg)
    pairings: List[TashbihPair] = Field(..., min_length=1)

    @property
    def computed_completeness(self) -> str:
        if self.scope in ("TAMTHILI", "DIMNI"):
            return self.scope
        has_adat = (self.shared_adat.realization == "SURFACE") or any(
            p.pair_adat is not None and p.pair_adat.realization == "SURFACE"
            for p in self.pairings
        )
        has_wajh = (self.shared_wajh.realization == "SURFACE") or any(
            p.pair_wajh is not None and p.pair_wajh.realization == "SURFACE"
            for p in self.pairings
        )
        if has_adat and has_wajh:
            return "MURSAL_MUFASSAL"
        if has_adat and not has_wajh:
            return "MURSAL_MUJMAL"
        if not has_adat and has_wajh:
            return "MUAKKAD_MUFASSAL"
        return "BALIGH"

    @model_validator(mode="after")
    def validate_tashbih_invariants(self):
        k = len(self.pairings)
        if self.pairing_topology == "SINGLE" and k != 1:
            raise ValueError(
                f"SINGLE pairing_topology requires len(pairings)==1, got {k}"
            )
        if self.pairing_topology != "SINGLE" and k < 2:
            raise ValueError(
                f"{self.pairing_topology} requires len(pairings)>=2, got {k}"
            )

        pair_ids = [p.pair_id for p in self.pairings]
        if len(pair_ids) != len(set(pair_ids)):
            raise ValueError(f"Duplicate pair_ids in TashbihFrame: {pair_ids}")

        if self.pairing_topology == "MALFUF":
            m_starts = [s.start for p in self.pairings for s in p.mushabbah.extent_slices]
            m_ends = [s.end for p in self.pairings for s in p.mushabbah.extent_slices]
            mb_starts = [
                s.start for p in self.pairings for s in p.mushabbah_bihi.extent_slices
            ]
            mb_ends = [
                s.end for p in self.pairings for s in p.mushabbah_bihi.extent_slices
            ]
            units = {
                s.unit_id
                for p in self.pairings
                for s in (p.mushabbah.extent_slices + p.mushabbah_bihi.extent_slices)
            }
            if len(units) == 1 and m_ends and mb_starts:
                tenor_first = max(m_ends) <= min(mb_starts)
                vehicle_first = max(mb_ends) <= min(m_starts)
                if not (tenor_first or vehicle_first):
                    raise ValueError(
                        "MALFUF requires grouped Mushabbah and Mushabbah_bihi blocks (use MAFRUQ for interleaved pairs)!"
                    )
        elif self.pairing_topology == "MAFRUQ":
            m_starts = [s.start for p in self.pairings for s in p.mushabbah.extent_slices]
            m_ends = [s.end for p in self.pairings for s in p.mushabbah.extent_slices]
            mb_starts = [
                s.start for p in self.pairings for s in p.mushabbah_bihi.extent_slices
            ]
            mb_ends = [
                s.end for p in self.pairings for s in p.mushabbah_bihi.extent_slices
            ]
            units = {
                s.unit_id
                for p in self.pairings
                for s in (p.mushabbah.extent_slices + p.mushabbah_bihi.extent_slices)
            }
            if len(units) == 1 and m_ends and mb_starts:
                if max(m_ends) <= min(mb_starts) or max(mb_ends) <= min(m_starts):
                    raise ValueError(
                        "MAFRUQ requires interleaved pairs, not non-interleaved grouped blocks (use MALFUF)!"
                    )
                for p1, p2 in zip(self.pairings, self.pairings[1:]):
                    if p1.mushabbah_bihi.extent_slices and p2.mushabbah.extent_slices:
                        if (
                            p1.mushabbah_bihi.extent_slices[-1].end
                            > p2.mushabbah.extent_slices[0].start
                        ):
                            raise ValueError(
                                "MAFRUQ requires pair_i's vehicle to precede pair_{i+1}'s tenor!"
                            )

        has_surface_adat = (self.shared_adat.realization == "SURFACE") or any(
            p.pair_adat is not None and p.pair_adat.realization == "SURFACE"
            for p in self.pairings
        )
        if has_surface_adat and self.adat_pos is None:
            raise ValueError("adat_pos is required when surface adat is present")
        if not has_surface_adat and self.adat_pos is not None:
            raise ValueError("adat_pos must be None when adat is omitted")
        if self.scope == "DIMNI" and has_surface_adat:
            raise ValueError("DIMNI simile cannot contain an explicit surface adat")

        comp = self.computed_completeness
        for p in self.pairings:
            pair_has_adat = (self.shared_adat.realization == "SURFACE") or (
                p.pair_adat is not None and p.pair_adat.realization == "SURFACE"
            )
            pair_has_wajh = (self.shared_wajh.realization == "SURFACE") or (
                p.pair_wajh is not None and p.pair_wajh.realization == "SURFACE"
            )
            pair_is_baligh = (
                self.scope in ("MUFRAD", "MAQLUB")
                and (not pair_has_adat)
                and (not pair_has_wajh)
            )
            if p.baligh_syntax is not None and (not pair_is_baligh or comp != "BALIGH"):
                raise ValueError(
                    f"baligh_syntax='{p.baligh_syntax}' is invalid when completeness is '{comp}'"
                )
            if pair_is_baligh and comp == "BALIGH" and p.baligh_syntax is None:
                raise ValueError(
                    f"Pair '{p.pair_id}' is BALIGH and must specify baligh_syntax"
                )
        return self


class IstiaraExtension(BaseModel):
    kind: Literal["TARSHIH", "TAJRID"]
    slices: List[BaseSlice] = Field(..., min_length=1)
    gloss_ar: Optional[str] = None


class IstiaraFrame(BaseModel):
    frame_type: Literal["ISTIARA"] = "ISTIARA"
    rhetorical_science: Literal["ILM_AL_BAYAN"] = "ILM_AL_BAYAN"
    mention_mode: Literal["TASRIHIYYA", "MAKNIYYA", "TAMTHILIYYA"]
    locus_morphology: Literal[
        "ISM_JAMID_ASLIYYA",
        "FIL_TABAIYYA",
        "MUSHTAQ_TABAIYYA",
        "HARF_TABAIYYA",
        "TARKIB_TAMTHILIYYA",
    ]
    lafz_mustaar: RhetoricalArgument = Field(default_factory=_not_applicable_arg)
    mustaar_lahu: RhetoricalArgument
    mustaar_minhu: RhetoricalArgument
    lazima_takhyiliyya: RhetoricalArgument = Field(default_factory=_not_applicable_arg)
    jami: RhetoricalArgument = Field(default_factory=_not_applicable_arg)
    qarina: QarinaSpec
    extensions: List[IstiaraExtension] = Field(default_factory=list)

    @property
    def computed_extension_class(self) -> str:
        kinds = {e.kind for e in self.extensions}
        if not kinds:
            return "MUTLAQA"
        if kinds == {"TARSHIH"}:
            return "MURASHSHAHA"
        if kinds == {"TAJRID"}:
            return "MUJARRADA"
        return "MUTLAQA_BI_TARSHIH_WA_TAJRID"

    @model_validator(mode="after")
    def validate_istiara_invariants(self):
        if not self.qarina.blocks_literal_meaning:
            raise ValueError("IstiaraFrame requires qarina.blocks_literal_meaning == True")
        if self.mention_mode in ("TASRIHIYYA", "TAMTHILIYYA"):
            if self.lafz_mustaar.realization != "SURFACE":
                raise ValueError(f"{self.mention_mode} requires SURFACE lafz_mustaar")
            if self.lazima_takhyiliyya.realization != "NOT_APPLICABLE":
                raise ValueError(
                    f"{self.mention_mode} requires lazima_takhyiliyya.realization == 'NOT_APPLICABLE'"
                )
            if self.mustaar_lahu.realization != "ELIDED_CONCEPT":
                raise ValueError(
                    f"{self.mention_mode} requires mustaar_lahu.realization == 'ELIDED_CONCEPT'"
                )
        if self.mention_mode == "MAKNIYYA":
            if self.lafz_mustaar.realization != "NOT_APPLICABLE":
                raise ValueError(
                    "MAKNIYYA requires lafz_mustaar.realization == 'NOT_APPLICABLE'"
                )
            if self.mustaar_minhu.realization != "ELIDED_CONCEPT":
                raise ValueError(
                    "MAKNIYYA requires mustaar_minhu.realization == 'ELIDED_CONCEPT'"
                )
            if self.lazima_takhyiliyya.realization != "SURFACE":
                raise ValueError(
                    "MAKNIYYA requires lazima_takhyiliyya.realization == 'SURFACE'"
                )
            if self.mustaar_lahu.realization not in ("SURFACE", "COVERT_PRONOUN"):
                raise ValueError(
                    "MAKNIYYA requires mustaar_lahu.realization in ('SURFACE', 'COVERT_PRONOUN')"
                )

        # Strict Qazwinian non-overlap across ALL qarina.anchor_slices
        for ext in self.extensions:
            for es in ext.slices:
                for qs in self.qarina.anchor_slices:
                    if (
                        es.unit_id == qs.unit_id
                        and es.start < qs.end
                        and qs.start < es.end
                    ):
                        raise ValueError(
                            f"Qazwini disjointness violation: {ext.kind} slice {es} overlaps qarina slice {qs}!"
                        )
        return self


class MajazMursalFrame(BaseModel):
    frame_type: Literal["MAJAZ_MURSAL"] = "MAJAZ_MURSAL"
    rhetorical_science: Literal["ILM_AL_BAYAN"] = "ILM_AL_BAYAN"
    alaqa: Literal[
        "SABABIYYA",
        "MUSABBABIYYA",
        "JUZIYYA",
        "KULLIYYA",
        "MAHALLIYYA",
        "HALLIYYA",
        "ITIBAR_MA_KANA",
        "ITIBAR_MA_YAKUNU",
        "ALIYYA",
        "MUJAWARA",
    ]
    lafz_majazi: RhetoricalArgument
    mana_haqiqi_murad: RhetoricalArgument
    qarina: QarinaSpec

    @model_validator(mode="after")
    def validate_majaz_mursal_invariants(self):
        if not self.qarina.blocks_literal_meaning:
            raise ValueError(
                "MajazMursalFrame requires qarina.blocks_literal_meaning == True"
            )
        if self.lafz_majazi.realization != "SURFACE":
            raise ValueError("MajazMursalFrame requires SURFACE lafz_majazi")
        if self.mana_haqiqi_murad.realization != "ELIDED_CONCEPT":
            raise ValueError(
                "MajazMursalFrame requires ELIDED_CONCEPT mana_haqiqi_murad"
            )
        return self


class MajazAqliFrame(BaseModel):
    """Optional 'Ilm al-Ma'ani isnad extension frame (not mandatory in Core Bayan authoring)."""

    frame_type: Literal["MAJAZ_AQLI"] = "MAJAZ_AQLI"
    rhetorical_science: Literal["ILM_AL_MAANI_ISNAD"] = "ILM_AL_MAANI_ISNAD"
    isnad_alaqa: Literal[
        "SABABIYYA",
        "ZAMANIYYA",
        "MAKANIYYA",
        "MASDARIYYA",
        "FAILIYYA",
        "MAFULIYYA",
    ]
    musnad: RhetoricalArgument
    musnad_ilayhi_zahir: RhetoricalArgument
    musnad_ilayhi_haqiqi: RhetoricalArgument
    qarina: QarinaSpec

    @model_validator(mode="after")
    def validate_majaz_aqli_invariants(self):
        if not self.qarina.blocks_literal_meaning:
            raise ValueError(
                "MajazAqliFrame requires qarina.blocks_literal_meaning == True"
            )
        if self.musnad.realization != "SURFACE":
            raise ValueError("MajazAqliFrame requires SURFACE musnad")
        return self


class KinayaSifaTarget(BaseModel):
    target_kind: Literal["SIFA"] = "SIFA"
    implied_sifa_category: Optional[OntologicalCategory] = None
    implied_sifa_gloss_ar: str
    mawsuf_bearer: RhetoricalArgument

    @model_validator(mode="after")
    def check_sifa_gloss(self):
        if not self.implied_sifa_gloss_ar or not self.implied_sifa_gloss_ar.strip():
            raise ValueError("KinayaSifaTarget requires non-empty implied_sifa_gloss_ar")
        return self


class KinayaMawsufTarget(BaseModel):
    target_kind: Literal["MAWSUF"] = "MAWSUF"
    implied_mawsuf_category: Optional[OntologicalCategory] = None
    implied_mawsuf_gloss_ar: str

    @model_validator(mode="after")
    def check_mawsuf_gloss(self):
        if not self.implied_mawsuf_gloss_ar or not self.implied_mawsuf_gloss_ar.strip():
            raise ValueError(
                "KinayaMawsufTarget requires non-empty implied_mawsuf_gloss_ar"
            )
        return self


class KinayaNisbaTarget(BaseModel):
    target_kind: Literal["NISBA"] = "NISBA"
    explicit_sifa: RhetoricalArgument
    explicit_locus_container: RhetoricalArgument
    mawsuf_anchor: RhetoricalArgument
    relational_predicate: Optional[RhetoricalArgument] = None
    polarity: Literal["AFFIRM_ATTRIBUTION", "NEGATE_ATTRIBUTION"] = "AFFIRM_ATTRIBUTION"
    proposition_gloss_ar: str

    @model_validator(mode="after")
    def check_nisba_gloss(self):
        if not self.proposition_gloss_ar or not self.proposition_gloss_ar.strip():
            raise ValueError("KinayaNisbaTarget requires non-empty proposition_gloss_ar")
        return self


class KinayaFrame(BaseModel):
    frame_type: Literal["KINAYA"] = "KINAYA"
    rhetorical_science: Literal["ILM_AL_BAYAN"] = "ILM_AL_BAYAN"
    inference_tier: Optional[Literal["QARIBA", "BAIDA_TALWIH"]] = None
    makni_bihi_surface: RhetoricalArgument
    target: Annotated[
        Union[KinayaSifaTarget, KinayaMawsufTarget, KinayaNisbaTarget],
        Field(discriminator="target_kind"),
    ]
    qarina: Optional[QarinaSpec] = None

    @model_validator(mode="after")
    def validate_kinaya_invariants(self):
        if self.qarina is not None and self.qarina.blocks_literal_meaning:
            raise ValueError("KinayaFrame requires qarina.blocks_literal_meaning == False")
        if self.makni_bihi_surface.realization != "SURFACE":
            raise ValueError("KinayaFrame requires SURFACE makni_bihi_surface")
        return self


CoreBayanFrame = Annotated[
    Union[TashbihFrame, IstiaraFrame, MajazMursalFrame, KinayaFrame],
    Field(discriminator="frame_type"),
]

AnyFrame = Annotated[
    Union[TashbihFrame, IstiaraFrame, MajazMursalFrame, MajazAqliFrame, KinayaFrame],
    Field(discriminator="frame_type"),
]


class CandidateAnalysis(BaseModel):
    rank: int = Field(default=1, ge=1)
    school_basis: Literal[
        "JUMHUR_QAZWINI_CANON",
        "SAKKAKI_REDUCTION",
        "ZAMAKHSHARI_TAFSIR",
        "PRAGMATIC_MAJAZ_KINAYA_DUALITY",
    ] = "JUMHUR_QAZWINI_CANON"
    novelty_tier: Literal[
        "CREATIVE_NOVEL", "CONVENTIONAL_ACTIVE", "REVIVED_BY_TARSHIH"
    ] = "CONVENTIONAL_ACTIVE"
    frame: AnyFrame


ContextDependencyKind = Literal[
    "CROSS_UNIT_COTEXT",
    "EXTERNAL_OMITTED_COTEXT",
    "MAQAMI_SITUATIONAL",
    "SHARI_URFI_EXTRA_TEXTUAL",
]


class RhetoricalLocus(BaseModel):
    locus_id: str
    context_sufficiency: Literal["SELF_CONTAINED", "CONTEXT_DEPENDENT"]
    context_dependency_kind: Optional[ContextDependencyKind] = None
    single_sentence_fallback: Optional[
        Literal["SAME_AS_PRIMARY", "LITERAL_DEFAULT_INSUFFICIENT_QARINA"]
    ] = None
    locus_slices: List[BaseSlice] = Field(..., min_length=1)
    analyses: List[CandidateAnalysis] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_locus_invariants(self):
        expected_fallback = (
            "LITERAL_DEFAULT_INSUFFICIENT_QARINA"
            if self.context_sufficiency == "CONTEXT_DEPENDENT"
            else "SAME_AS_PRIMARY"
        )
        if self.single_sentence_fallback is None:
            self.single_sentence_fallback = expected_fallback
        elif self.single_sentence_fallback != expected_fallback:
            raise ValueError(
                f"{self.context_sufficiency} locus must use {expected_fallback}"
            )

        for a, b in zip(self.locus_slices, self.locus_slices[1:]):
            if a.unit_id == b.unit_id and a.end > b.start:
                raise ValueError(
                    f"Overlapping or unsorted locus_slices in '{self.locus_id}': {a} vs {b}"
                )

        ranks = [a.rank for a in self.analyses]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError(f"Analysis ranks must be sequential 1..k, got {ranks}")

        if len(self.analyses) > 1 or self.context_sufficiency == "CONTEXT_DEPENDENT":
            for a in self.analyses:
                q = getattr(a.frame, "qarina", None)
                if q is not None and (
                    not q.explanation_ar or not q.explanation_ar.strip()
                ):
                    raise ValueError(
                        f"Locus '{self.locus_id}' is ambiguous or context-dependent; qarina.explanation_ar is required!"
                    )
        return self


class InterLocusRelation(BaseModel):
    source_locus_id: str
    target_locus_id: str
    relation: Literal[
        "COORDINATED_PARALLEL",
        "EXTENDS_MUMTADDA",
        "SHARED_PIVOT_MURAKKABA",
        "CONTRASTIVE_MUQABALA",
    ]


class UnitInterpretation(BaseModel):
    """Whole-unit interpretation segmentation (rank 1 = canonical; rank 2..m = optional alternatives)."""

    interpretation_rank: int = Field(default=1, ge=1)
    interpretation_note_ar: Optional[str] = None
    loci: List[RhetoricalLocus] = Field(default_factory=list)
    inter_locus_relations: List[InterLocusRelation] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_graph_topology(self):
        locus_ids = [loc.locus_id for loc in self.loci]
        if len(locus_ids) != len(set(locus_ids)):
            raise ValueError(f"Duplicate locus_ids in UnitInterpretation: {locus_ids}")
        id_set = set(locus_ids)

        for rel in self.inter_locus_relations:
            if rel.source_locus_id not in id_set or rel.target_locus_id not in id_set:
                raise ValueError(
                    f"InterLocusRelation references unknown locus_id: {rel}"
                )
            if rel.source_locus_id == rel.target_locus_id:
                raise ValueError(f"Self-loop in InterLocusRelation: {rel}")

        adj: Dict[str, Set[str]] = {lid: set() for lid in id_set}

        def collect_nested_refs(parent_lid: str, obj):
            if isinstance(obj, RhetoricalArgument):
                if obj.nested_locus_id is not None:
                    if obj.nested_locus_id not in id_set:
                        raise ValueError(
                            f"Locus '{parent_lid}' references nonexistent nested_locus_id '{obj.nested_locus_id}'"
                        )
                    if obj.nested_locus_id == parent_lid:
                        raise ValueError(f"Locus '{parent_lid}' cannot nest itself")
                    adj[parent_lid].add(obj.nested_locus_id)
            elif isinstance(obj, BaseModel):
                for fname in obj.__class__.model_fields:
                    collect_nested_refs(parent_lid, getattr(obj, fname))
            elif isinstance(obj, list):
                for item in obj:
                    collect_nested_refs(parent_lid, item)

        for loc in self.loci:
            collect_nested_refs(loc.locus_id, loc.analyses)

        state: Dict[str, int] = {lid: 0 for lid in id_set}

        def dfs(u: str):
            state[u] = 1
            for v in adj[u]:
                if state[v] == 1:
                    raise ValueError(
                        f"Cyclic nested_locus_id dependency detected involving '{u}' -> '{v}'"
                    )
                if state[v] == 0:
                    dfs(v)
            state[u] = 2

        for lid in id_set:
            if state[lid] == 0:
                dfs(lid)
        return self


class HardNegativeCue(BaseModel):
    trap_type: Literal[
        "TRAP_TAXONOMIC_KAF",
        "TRAP_EPISTEMIC_KAANNA",
        "TRAP_LITERAL_MITHL_PARITY",
        "TRAP_HAQIQA_URFIYYA_DEAD",
        "TRAP_LITERAL_KINAYA_LOOKALIKE",
        "TRAP_LITERAL_IDAFAT_GENITIVE",
    ]
    slices: List[BaseSlice] = Field(..., min_length=1)
    lexicon_entry_id: Optional[str] = None
    reason_ar: Optional[str] = None

    @model_validator(mode="after")
    def check_urfiyya_lexicon_anchor(self):
        for a, b in zip(self.slices, self.slices[1:]):
            if a.unit_id == b.unit_id and a.end > b.start:
                raise ValueError(
                    f"Overlapping or unsorted HardNegativeCue slices: {a} vs {b}"
                )
        if self.trap_type == "TRAP_HAQIQA_URFIYYA_DEAD" and not self.lexicon_entry_id:
            raise ValueError(
                "TRAP_HAQIQA_URFIYYA_DEAD must reference a frozen_urfiyya_lexicon entry_id!"
            )
        return self


class UnitAnnotationRecord(BaseModel):
    """Layer 2 standoff rhetorical annotation (`annotations.jsonl`)."""

    schema_version: SchemaVersion = "2.1.0"
    annotation_id: str
    passage_id: str
    target_unit_id: str
    interpretations: List[UnitInterpretation] = Field(
        default_factory=lambda: [UnitInterpretation(interpretation_rank=1, loci=[])],
        min_length=1,
    )
    hard_negative_cues: List[HardNegativeCue] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_annotation_record(self):
        ranks = [it.interpretation_rank for it in self.interpretations]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError(
                f"interpretation_rank must be sequential 1..m, got {ranks}"
            )
        if len(self.interpretations) > 1:
            for it in self.interpretations:
                if not it.interpretation_note_ar or not it.interpretation_note_ar.strip():
                    raise ValueError(
                        "Multi-interpretation records require interpretation_note_ar on each reading"
                    )

        def _collect_non_qarina_slices(obj) -> List[BaseSlice]:
            if isinstance(obj, QarinaSpec):
                return []
            if isinstance(obj, BaseSlice):
                return [obj]
            if isinstance(obj, BaseModel):
                out: List[BaseSlice] = []
                for fname in obj.__class__.model_fields:
                    out.extend(_collect_non_qarina_slices(getattr(obj, fname)))
                return out
            if isinstance(obj, list):
                out = []
                for item in obj:
                    out.extend(_collect_non_qarina_slices(item))
                return out
            return []

        is_v22 = self.schema_version in ("2.2.0", "2.2.0-exp")

        for it in self.interpretations:
            for loc in it.loci:
                if not is_v22 and loc.context_dependency_kind is not None:
                    raise ValueError(
                        "context_dependency_kind requires schema_version in ('2.2.0', '2.2.0-exp')"
                    )
                if not any(s.unit_id == self.target_unit_id for s in loc.locus_slices):
                    raise ValueError(
                        f"Locus '{loc.locus_id}' must include at least one locus_slice in target_unit_id '{self.target_unit_id}'"
                    )
                non_q_slices = _collect_non_qarina_slices(loc)
                has_external_non_q = any(
                    s.unit_id != self.target_unit_id for s in non_q_slices
                )
                if loc.context_sufficiency == "SELF_CONTAINED" and has_external_non_q:
                    raise ValueError(
                        f"SELF_CONTAINED locus '{loc.locus_id}' cannot reference slices outside target_unit_id '{self.target_unit_id}'!"
                    )
                if not is_v22 and has_external_non_q:
                    raise ValueError(
                        f"BGRG v2.1-Core locus '{loc.locus_id}' cannot reference non-qarina slices outside target_unit_id '{self.target_unit_id}'"
                    )

                for cand in loc.analyses:
                    if (
                        not is_v22
                        and isinstance(cand.frame, TashbihFrame)
                        and cand.frame.pairing_topology == "MALFUF"
                    ):
                        m_ends = [s.end for p in cand.frame.pairings for s in p.mushabbah.extent_slices]
                        mb_starts = [s.start for p in cand.frame.pairings for s in p.mushabbah_bihi.extent_slices]
                        if m_ends and mb_starts and max(m_ends) > min(mb_starts):
                            raise ValueError(
                                "MALFUF requires all Mushabbah spans to precede all Mushabbah_bihi spans in BGRG v2.1.0 (predicate-fronted MALFUF requires 2.2.0)!"
                            )
                    q = getattr(cand.frame, "qarina", None)
                    if (
                        not is_v22
                        and isinstance(cand.frame, KinayaFrame)
                        and isinstance(cand.frame.target, KinayaNisbaTarget)
                        and cand.frame.target.relational_predicate is not None
                    ):
                        raise ValueError(
                            "KinayaNisbaTarget.relational_predicate requires schema_version in ('2.2.0', '2.2.0-exp')"
                        )
                    if not is_v22 and q is not None and q.clue_nature in (
                        "HALIYYA_MAQAMIYYA",
                        "URFIYYA_SHARIYYA",
                    ):
                        raise ValueError(
                            f"qarina.clue_nature='{q.clue_nature}' requires schema_version in ('2.2.0', '2.2.0-exp')"
                        )

                    if loc.context_sufficiency == "CONTEXT_DEPENDENT":
                        if isinstance(cand.frame, KinayaFrame) and q is None:
                            if not (is_v22 and (loc.context_dependency_kind is not None or has_external_non_q)):
                                raise ValueError(
                                    f"CONTEXT_DEPENDENT locus '{loc.locus_id}' with KinayaFrame requires qarina.clue_nature == 'SIYAQIYYA_KHARIJIYYA'"
                                )
                        if q is not None:
                            allowed_ext = (
                                ("SIYAQIYYA_KHARIJIYYA", "HALIYYA_MAQAMIYYA", "URFIYYA_SHARIYYA")
                                if is_v22
                                else ("SIYAQIYYA_KHARIJIYYA",)
                            )
                            if q.clue_nature not in allowed_ext:
                                raise ValueError(
                                    f"CONTEXT_DEPENDENT locus '{loc.locus_id}' requires qarina.clue_nature == 'SIYAQIYYA_KHARIJIYYA', got '{q.clue_nature}'"
                                )
                        if isinstance(cand.frame, TashbihFrame) and is_v22:
                            if not (has_external_non_q or loc.context_dependency_kind is not None):
                                raise ValueError(
                                    f"CONTEXT_DEPENDENT TashbihFrame in '{loc.locus_id}' requires external-unit slices or context_dependency_kind"
                                )

                    if q is not None and q.clue_nature == "SIYAQIYYA_KHARIJIYYA":
                        if loc.context_sufficiency != "CONTEXT_DEPENDENT":
                            raise ValueError(
                                "SIYAQIYYA_KHARIJIYYA requires context_sufficiency == 'CONTEXT_DEPENDENT'"
                            )
                        if not any(
                            s.unit_id != self.target_unit_id for s in q.anchor_slices
                        ):
                            raise ValueError(
                                f"SIYAQIYYA_KHARIJIYYA on target_unit '{self.target_unit_id}' must anchor at least one slice in a neighboring passage unit!"
                            )
                    if q is not None and q.clue_nature in ("HALIYYA_MAQAMIYYA", "URFIYYA_SHARIYYA"):
                        if loc.context_sufficiency != "CONTEXT_DEPENDENT":
                            raise ValueError(
                                f"{q.clue_nature} requires context_sufficiency == 'CONTEXT_DEPENDENT'"
                            )
                    if loc.context_sufficiency == "SELF_CONTAINED" and q is not None:
                        if any(
                            s.unit_id != self.target_unit_id for s in q.anchor_slices
                        ):
                            raise ValueError(
                                f"SELF_CONTAINED locus '{loc.locus_id}' cannot depend on slices outside target_unit_id '{self.target_unit_id}'!"
                            )
        return self


# ============================================================================
# 3. Seed Lexicon Registry (`lexicons/frozen_urfiyya_lexicon.json`)
# ============================================================================


class UrfiyyaLexiconEntry(BaseModel):
    entry_id: str = Field(..., min_length=1)
    lemma_ar: str = Field(..., min_length=1)
    surface_forms_base: List[str] = Field(..., min_length=1)
    domain: str = Field(..., min_length=1)
    literal_origin_ar: str = Field(..., min_length=1)
    conventional_sense_ar: str = Field(..., min_length=1)
    example_base: Optional[str] = None

    @model_validator(mode="after")
    def check_base_forms_clean(self):
        for form in self.surface_forms_base:
            projected, _ = project_to_base(form)
            if form != projected or any(ch in INVISIBLE_FORMAT_CHARS for ch in form):
                raise ValueError(
                    f"Lexicon entry '{self.entry_id}' surface_forms_base '{form}' must be base-projected NFC without tashkil"
                )
        if self.example_base is not None:
            proj_ex, _ = project_to_base(self.example_base)
            if self.example_base != proj_ex:
                raise ValueError(
                    f"Lexicon entry '{self.entry_id}' example_base must be base-projected NFC without tashkil"
                )
        return self


class FrozenUrfiyyaLexicon(BaseModel):
    """Registry of conventionalized MSA dead metaphors (`حقيقة عرفية`)."""

    lexicon_version: str = "0.1.0"
    schema_version: Literal["2.1.0"] = "2.1.0"
    reference_dictionary: str
    description: Optional[str] = None
    entries: List[UrfiyyaLexiconEntry] = Field(..., min_length=1)

    @model_validator(mode="after")
    def check_unique_entry_ids(self):
        seen: Set[str] = set()
        for entry in self.entries:
            if entry.entry_id in seen:
                raise ValueError(
                    f"Duplicate lexicon entry_id '{entry.entry_id}' in FrozenUrfiyyaLexicon"
                )
            seen.add(entry.entry_id)
        return self
