"""Unicode-safe base-grapheme projection for BGRG v2.1-Core.

Invariants:
1. `sanitize_display_text` strips invisible bidi/zero-width formatting characters
   and normalizes to Unicode NFC so decomposed hamzas/maddas compose cleanly.
2. `project_to_base` strips pure tashkil, tatweel, dagger alef, and Quranic pause/tajwid
   marks while NEVER stripping U+0653 (Madda Above), U+0654 (Hamza Above), or
   U+0655 (Hamza Below).
3. `project_span_to_display` maps `[start_base, end_base]` offsets on `text_base`
   monotonically back to exact character offsets and substrings on NFC `text_display`.
"""

import unicodedata
from typing import Dict, List, Set, Tuple

INVISIBLE_FORMAT_CHARS: Set[str] = {
    "\u200b",  # ZWSP
    "\u200c",  # ZWNJ
    "\u200d",  # ZWJ
    "\u200e",  # LRM
    "\u200f",  # RLM
    "\u061c",  # ALM (Arabic Letter Mark)
    "\ufeff",  # BOM / ZWNBSP
    "\u202a", "\u202b", "\u202c", "\u202d", "\u202e",  # Bidi embeddings/overrides
    "\u2066", "\u2067", "\u2068", "\u2069",              # Bidi isolates
}

ARABIC_TASHKIL_AND_MARKS: Set[str] = set(
    [chr(c) for c in range(0x064B, 0x0653)]   # 064B..0652: Tanwin, Fatha, Damma, Kasra, Shadda, Sukun (EXCLUDES 0653..0655!)
    + [chr(c) for c in range(0x0656, 0x0659)] # 0656..0658: Subscript Alef, Inverted Damma, Noon Ghunna
    + ["\u0670"]                              # Superscript / Dagger Alef
    + ["\u0640"]                              # Tatweel / Kashida
    + [chr(c) for c in range(0x06D6, 0x06E5)] # Quranic pause & annotation marks (excluding 06E5/06E6 small waw/yeh)
    + [chr(c) for c in range(0x06E7, 0x06EE)] # Remaining Quranic marks
)

STRIPPABLE_CHARS: Set[str] = INVISIBLE_FORMAT_CHARS | ARABIC_TASHKIL_AND_MARKS

PRESERVED_COMBINING_HAMZA_MADDA: Set[str] = {"\u0653", "\u0654", "\u0655"}

ONE_TO_ONE_CHAR_NORM: Dict[str, str] = {
    "\u0671": "\u0627",  # Alef Wasla (ٱ) -> Bare Alef (ا) (1-to-1 length preserving)
}

NON_ASCII_SPACE_CHARS: Set[str] = {
    "\u00a0",  # NBSP (No-Break Space)
    "\u202f",  # NNBSP (Narrow No-Break Space)
    "\u2009",  # Thin Space
}


def sanitize_display_text(raw_text: str) -> str:
    """Canonicalize raw input into clean stored `text_display`.

    1. Removes invisible zero-width / bidi formatting characters.
    2. Normalizes non-breaking / narrow spaces (`\\u00a0`, `\\u202f`, `\\u2009`) to `" "`.
    3. Applies Unicode NFC normalization so decomposed hamzas/maddas compose cleanly.
    """
    cleaned = "".join(
        " " if ch in NON_ASCII_SPACE_CHARS else ch
        for ch in raw_text
        if ch not in INVISIBLE_FORMAT_CHARS
    )
    return unicodedata.normalize("NFC", cleaned)


def project_to_base(text_display: str) -> Tuple[str, List[Tuple[int, int]]]:
    """Pure, deterministic, monotonic projection from `text_display` to `text_base`.

    - Normalizes `text_display` to NFC first (handling NFD inputs safely without
      destroying hamzas/maddas).
    - If `text_display` is already NFC (as enforced on stored `PassageUnit`s),
      returned `clusters` index directly into `text_display`: each base index `i`
      owns `text_display[start_i:end_i]`.
    """
    nfc_text = unicodedata.normalize("NFC", text_display)
    base_chars: List[str] = []
    clusters: List[Tuple[int, int]] = []
    n = len(nfc_text)
    i = 0
    while i < n:
        ch = nfc_text[i]
        if ch in STRIPPABLE_CHARS:
            if clusters:
                clusters[-1] = (clusters[-1][0], i + 1)
            i += 1
            continue

        # Handle rare case where a combining hamza/madda (0653-0655) was blocked
        # from NFC composition by an intervening CCC=230 Quranic mark stripped above:
        if ch in PRESERVED_COMBINING_HAMZA_MADDA and base_chars:
            composed = unicodedata.normalize("NFC", base_chars[-1] + ch)
            if len(composed) == 1:
                base_chars[-1] = composed
                end_disp = i + 1
                while end_disp < n and nfc_text[end_disp] in STRIPPABLE_CHARS:
                    end_disp += 1
                clusters[-1] = (clusters[-1][0], end_disp)
                i = end_disp
                continue

        norm_ch = ONE_TO_ONE_CHAR_NORM.get(ch, ch)
        start_disp = i
        i += 1
        while i < n and nfc_text[i] in STRIPPABLE_CHARS:
            i += 1
        end_disp = i
        base_chars.append(norm_ch)
        clusters.append((start_disp, end_disp))

    return "".join(base_chars), clusters


def project_span_to_display(
    start_base: int, end_base: int, text_display: str
) -> Tuple[int, int, str]:
    """Map `[start_base, end_base]` on `text_base` back to `(d_start, d_end, slice_display)`."""
    nfc_disp = unicodedata.normalize("NFC", text_display)
    text_base, clusters = project_to_base(nfc_disp)
    if not (0 <= start_base < end_base <= len(text_base)):
        raise ValueError(
            f"Span [{start_base}, {end_base}] out of bounds for len={len(text_base)}"
        )
    d_start = clusters[start_base][0]
    d_end = clusters[end_base - 1][1]
    return d_start, d_end, nfc_disp[d_start:d_end]
