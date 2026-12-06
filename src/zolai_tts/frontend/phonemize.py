"""Phonemizer wrapper that always degrades gracefully on a base install."""

from __future__ import annotations

import warnings
from collections.abc import Mapping

from zolai_tts.frontend.g2p import g2p

# No Tedim/Zolai eSpeak voice is asserted; English is only a last-resort grapheme bridge.
_ESPEAK_LANGUAGE = "en-us"


def _core_phonemize(
    text: str,
    *,
    language: str = "ctd",
    backend: str = "auto",
    lexicon: Mapping[str, str] | None = None,
) -> str | None:
    try:
        from zolai.tts import phonemize as _phonemize

        return _phonemize(
            text,
            language=language,
            backend=backend,
            lexicon=dict(lexicon) if lexicon else None,
        )
    except Exception:
        return None


def phonemize(
    text: str,
    *,
    language: str = "ctd",
    backend: str = "auto",
    lexicon: Mapping[str, str] | None = None,
) -> str:
    """Return phoneme/grapheme string; never raises for missing phonemizer."""
    core = _core_phonemize(text, language=language, backend=backend, lexicon=lexicon)
    if core is not None:
        return core

    if lexicon:
        # Simple lexicon override hook; no project lexicon is bundled yet.
        tokens = [lexicon.get(token, token) for token in text.split()]
        return " ".join(tokens)
    if backend not in {"auto", "espeak"}:
        raise ValueError(f"unsupported backend: {backend}")
    try:
        from phonemizer import phonemize as _phonemize  # type: ignore[import-not-found]

        return _phonemize(
            text,
            language=_ESPEAK_LANGUAGE,
            backend="espeak",
            strip=True,
            preserve_punctuation=True,
            with_stress=False,
        )
    except Exception as exc:  # phonemizer binary, import or runtime error
        warnings.warn(
            f"phonemizer backend unavailable ({exc}); using rule-based g2p fallback",
            RuntimeWarning,
            stacklevel=2,
        )
        return g2p(text, language=language)
