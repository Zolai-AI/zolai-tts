"""Deterministic, explainable normalization for Tedim/Zolai TTS input.

ZVS 2018 is the orthographic ground truth by reference to ``zolai-core``
(``zolai/foundation/observation/normalize.py``). No rule table is copied
across repos and no number-word expansion is invented here until it can
be backed by an authoritative source.

When ``zolai-core`` is installed, this module delegates to
``zolai.tts.frontend.normalize_text`` so the canonical implementation
stays in one place.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_WHITESPACE = re.compile(r"\s+")

# No number-word expansion table is asserted until backed by an authoritative source.
NUMBER_WORDS: dict[int, str] = {}


@dataclass(frozen=True)
class NormalizationResult:
    original: str
    text: str
    changed: bool
    provenance: list[str] = field(default_factory=list)


def _core_normalize(text: str, *, language: str = "ctd") -> str | None:
    try:
        from zolai.tts import normalize_text as _normalize_text

        return _normalize_text(text, language=language)
    except Exception:
        return None


def normalize_with_provenance(text: str, *, language: str = "ctd") -> NormalizationResult:
    """Return normalized text with an auditable provenance trail."""
    core = _core_normalize(text, language=language)
    if core is not None:
        provenance: list[str] = [
            "unicode_nfc", "remove_invisible", "trim_collapse_whitespace", "zolai_core"
        ]
        return NormalizationResult(
            original=text, text=core, changed=core != text, provenance=provenance
        )

    normalized = unicodedata.normalize("NFC", text)
    provenance = ["unicode_nfc"]
    removed = re.sub(r"[\u200b\u200c\u200d\u200e\u200f\ufeff]", "", normalized)
    if removed != normalized:
        provenance.append("remove_invisible")
    normalized = removed
    nfkc = unicodedata.normalize("NFKC", normalized)
    nfkc = unicodedata.normalize("NFC", nfkc)
    if nfkc != normalized:
        provenance.append("nfkc")
    normalized = nfkc
    # Digit/letter boundary spacing and punctuation spacing for TTS readability.
    spaced = re.sub(r"(?<=[^\W\d_])(?=\d)", " ", normalized)
    spaced = re.sub(r"(?<=\d)(?=[^\W\d_])", " ", spaced)
    spaced = re.sub(r"([.,!?;:])(?=[^\s\d.,!?;:])", r"\1 ", spaced)
    if spaced != normalized:
        provenance.append("boundary_spacing")
    normalized = spaced
    collapsed = _WHITESPACE.sub(" ", normalized).strip()
    if collapsed != normalized:
        provenance.append("trim_collapse_whitespace")
    normalized = collapsed
    return NormalizationResult(
        original=text,
        text=normalized,
        changed=normalized != text,
        provenance=provenance,
    )


def normalize(text: str, *, language: str = "ctd") -> str:
    """Return normalized text; see :func:`normalize_with_provenance`."""
    return normalize_with_provenance(text, language=language).text
