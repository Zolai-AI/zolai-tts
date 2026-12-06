"""Rule-based, provisional grapheme segmentation for Tedim/Zolai.

Ground truth: ``zolai-core/docs/ZOLAI_SYLLABLE_DESIGN.md`` sections 2.1, 4.3
and 4.4 (lines 45-55, 104). The attested digraph inventory is used verbatim.
Output is segmented graphemes (e.g. ``"ng a i h"``), not IPA, because the
ZVS orthography maps 1:1 to canonical phonemes and a full Tedim/Zolai IPA
table is not asserted here.

When ``zolai-core`` is installed, delegates to ``zolai.tts.g2p``.
"""

from __future__ import annotations

import unicodedata

# Canonical consonant digraphs (ZVS 2018 / core). "aw" is a provisional grapheme unit
# kept for TTS compatibility in segmentation, but not part of the consonant DIGRAPHS constant.
DIGRAPHS = ("th", "kh", "gh", "ng", "ch", "ph", "bh")
_GRAPHEME_UNITS = set(DIGRAPHS) | {"aw"}
_TONE_DIACRITICS = {"\u0301", "\u0300", "\u0302", "\u0304", "\u030b"}


def _core_g2p(text: str, *, language: str = "ctd") -> str | None:
    try:
        from zolai.tts import g2p as _g2p

        return _g2p(text, language=language)
    except Exception:
        return None


def _segment(token: str) -> list[str]:
    normalized = unicodedata.normalize("NFD", token)
    out: list[str] = []
    i = 0
    while i < len(normalized):
        ch = normalized[i]
        if unicodedata.combining(ch) and ch in _TONE_DIACRITICS:
            if out:
                out[-1] += ch
            i += 1
            continue
        pair = normalized[i : i + 2].lower()
        if pair in _GRAPHEME_UNITS:
            out.append(normalized[i : i + 2])
            i += 2
            continue
        out.append(ch)
        i += 1
    return [unicodedata.normalize("NFC", grapheme) for grapheme in out]


def g2p(text: str, *, language: str = "ctd") -> str:
    """Return space-joined graphemes."""
    core = _core_g2p(text, language=language)
    if core is not None:
        return core
    pieces: list[str] = []
    for token in text.split():
        if not any(character.isalnum() for character in token):
            pieces.append(token)
        else:
            pieces.extend(_segment(token))
    return " ".join(pieces)
