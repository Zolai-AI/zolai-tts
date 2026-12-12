"""Playground style/emotion presets and per-provider synthesis capabilities.

The Playground lets you hear a line with a delivery style (warm, news anchor,
whisper, excited...) without writing anything to the dataset. Each engine only
supports some of these knobs, so ``capabilities()`` tells the UI exactly what is
honored per provider — anything the provider cannot do is grayed out instead of
silently ignored.

Presets map onto:

* **piper** — ``SynthesisConfig`` fields: ``length_scale`` (speed, >1 slower),
  ``noise_scale`` / ``noise_w_scale`` (expressiveness), ``volume``,
  ``speaker_id``.
* **mms** — VITS export models take no runtime prosody knobs, so only text
  level control exists; presets carry ``text_transform`` hints instead.
* **gemini** — ``speech_metadata.style`` free-form style string plus point-in-
  time ``tags`` (both Gemini-only, see providers/gemini.py).
* **openrouter** — model-dependent extras forwarded through the request body.
"""

from __future__ import annotations

from typing import Any

# Piper speed is length_scale: 1.0 = model default, lower = faster speech.
PIPER_PRESETS: tuple[dict[str, Any], ...] = (
    {"id": "neutral", "label": "Neutral", "description": "Model default delivery.", "params": {}},
    {
        "id": "warm",
        "label": "Warm",
        "description": "Slightly slower, softer, a little more variation.",
        "params": {"length_scale": 1.08, "noise_scale": 0.72, "noise_w_scale": 0.72},
    },
    {
        "id": "calm",
        "label": "Calm / slow",
        "description": "Measured pace, low variation — good for dictation.",
        "params": {"length_scale": 1.22, "noise_scale": 0.5, "noise_w_scale": 0.5},
    },
    {
        "id": "brisk",
        "label": "Brisk",
        "description": "Faster read, tight variation.",
        "params": {"length_scale": 0.85, "noise_scale": 0.55, "noise_w_scale": 0.55},
    },
    {
        "id": "expressive",
        "label": "Expressive",
        "description": "High variation — emphatic, storybook-like.",
        "params": {"length_scale": 1.0, "noise_scale": 0.9, "noise_w_scale": 0.9},
    },
    {
        "id": "loud",
        "label": "Projected",
        "description": "Louder output level for noisy rooms.",
        "params": {"volume": 1.6},
    },
    {
        "id": "quiet",
        "label": "Soft",
        "description": "Reduced level, close-mic feel.",
        "params": {"volume": 0.65, "length_scale": 1.05},
    },
)

# Gemini carries style as a free-form string understood by the hosted model.
# These mirror Gemini AI Studio's style/tone controls with expressive presets.
GEMINI_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "neutral",
        "label": "Neutral",
        "description": "Natural, default delivery.",
        "params": {},
    },
    {"id": "warm", "label": "Warm", "description": "Friendly, conversational warmth.",
     "params": {"style": "warm and friendly"}},
    {"id": "cheerful", "label": "Cheerful", "description": "Bright, upbeat, positive.",
     "params": {"style": "cheerful and upbeat"}},
    {"id": "excited", "label": "Excited", "description": "Energetic, enthusiastic.",
     "params": {"style": "excited and enthusiastic"}},
    {"id": "calm", "label": "Calm", "description": "Slow, steady, reassuring.",
     "params": {"style": "calm and reassuring"}},
    {"id": "serious", "label": "Serious", "description": "Formal, grounded tone.",
     "params": {"style": "serious and formal"}},
    {
        "id": "professional",
        "label": "Professional",
        "description": "Clear, confident, businesslike.",
        "params": {"style": "professional and confident"},
    },
    {"id": "empathetic", "label": "Empathetic", "description": "Caring, gentle, understanding.",
     "params": {"style": "empathetic and gentle"}},
    {"id": "storytelling", "label": "Storytelling", "description": "Narrative, engaging, paced.",
     "params": {"style": "storytelling, engaging narrative"}},
    {"id": "news", "label": "News anchor", "description": "Crisp, authoritative delivery.",
     "params": {"style": "news anchor, clear and authoritative"}},
    {"id": "whisper", "label": "Whisper", "description": "Quiet, breathy, intimate.",
     "params": {"style": "whispering softly"}},
    {"id": "sad", "label": "Sad", "description": "Downcast, slower, melancholic.",
     "params": {"style": "sad and melancholic"}},
    {"id": "angry", "label": "Angry", "description": "Sharp, firm, intense.",
     "params": {"style": "angry and firm"}},
    {"id": "fearful", "label": "Fearful", "description": "Tense, cautious, uneasy.",
     "params": {"style": "fearful and tense"}},
    {"id": "hopeful", "label": "Hopeful", "description": "Optimistic, uplifting.",
     "params": {"style": "hopeful and optimistic"}},
)

# MMS VITS has no runtime prosody knobs; presets are text-level only.
MMS_PRESETS: tuple[dict[str, Any], ...] = (
    {"id": "neutral", "label": "Neutral", "description": "Model default (no knobs exposed).",
     "params": {}},
    {"id": "pause", "label": "More pauses", "description": "Punctuation-driven phrasing "
     "(commas/periods are inserted into the text).", "params": {"text_transform": "pause"}},
    {"id": "short", "label": "Short clauses", "description": "Long sentences split so the "
     "model does not run on.", "params": {"text_transform": "short_clauses"}},
)

# OpenRouter depends entirely on the selected model; extras pass through as style hints.
OPENROUTER_PRESETS: tuple[dict[str, Any], ...] = (
    {"id": "neutral", "label": "Neutral", "description": "No extra parameters.", "params": {}},
    {"id": "warm", "label": "Warm", "description": "Forwarded to the model as style hint.",
     "params": {"style": "warm"}},
    {"id": "cheerful", "label": "Cheerful", "description": "Forwarded to the model as style hint.",
     "params": {"style": "cheerful"}},
    {"id": "excited", "label": "Excited", "description": "Forwarded to the model as style hint.",
     "params": {"style": "excited"}},
    {"id": "calm", "label": "Calm", "description": "Forwarded to the model as style hint.",
     "params": {"style": "calm"}},
    {"id": "serious", "label": "Serious", "description": "Forwarded to the model as style hint.",
     "params": {"style": "serious"}},
    {
        "id": "professional",
        "label": "Professional",
        "description": "Forwarded to the model as style hint.",
        "params": {"style": "professional"},
    },
    {
        "id": "empathetic",
        "label": "Empathetic",
        "description": "Forwarded to the model as style hint.",
        "params": {"style": "empathetic"},
    },
    {
        "id": "storytelling",
        "label": "Storytelling",
        "description": "Forwarded to the model as style hint.",
        "params": {"style": "storytelling"},
    },
    {"id": "news", "label": "News anchor", "description": "Forwarded to the model as style hint.",
     "params": {"style": "news anchor"}},
    {"id": "whisper", "label": "Whisper", "description": "Forwarded to the model as style hint.",
     "params": {"style": "whispering"}},
    {"id": "sad", "label": "Sad", "description": "Forwarded to the model as style hint.",
     "params": {"style": "sad"}},
    {"id": "angry", "label": "Angry", "description": "Forwarded to the model as style hint.",
     "params": {"style": "angry"}},
)

_PRESETS: dict[str, tuple[dict[str, Any], ...]] = {
    "piper": PIPER_PRESETS,
    "gemini": GEMINI_PRESETS,
    "mms": MMS_PRESETS,
    "openrouter": OPENROUTER_PRESETS,
}

# Slider bounds the UI can offer per provider (None = not supported).
# Gemini style/tags are free-form strings, so ranges are None but the UI shows
# preset buttons instead of sliders.
_RANGES: dict[str, dict[str, dict[str, float] | None]] = {
    "piper": {
        "length_scale": {"min": 0.5, "max": 2.0, "step": 0.01, "default": 1.0},
        "noise_scale": {"min": 0.0, "max": 1.5, "step": 0.01, "default": 0.667},
        "noise_w_scale": {"min": 0.0, "max": 1.5, "step": 0.01, "default": 0.8},
        "volume": {"min": 0.2, "max": 2.5, "step": 0.05, "default": 1.0},
        "speaker_id": None,
    },
    "gemini": {"style": None, "tags": None},
    "mms": {},
    "openrouter": {"style": None},
}


def capabilities(provider: str) -> dict[str, Any]:
    """What this provider honors at playground time (drives UI enable/disable)."""
    name = (provider or "").strip().lower()
    ranges = _RANGES.get(name, {})
    return {
        "provider": name,
        "params": {k: v for k, v in ranges.items() if v},
        "passthrough": bool(ranges.get("style")) or name == "openrouter",
        "text_transform": name == "mms",
        "writable": name in {"piper", "mms"},
    }


def presets(provider: str) -> list[dict[str, Any]]:
    """Style presets available for a provider (empty list = none known)."""
    name = (provider or "").strip().lower()
    return [dict(item) for item in _PRESETS.get(name, ())]


def resolve_params(provider: str, style_id: str | None = None,
                  overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge a preset with explicit per-line overrides; unknown keys are dropped."""
    name = (provider or "").strip().lower()
    merged: dict[str, Any] = {}
    if style_id:
        for item in _PRESETS.get(name, ()):
            if item.get("id") == style_id:
                merged.update(item.get("params") or {})
                break
    for key, value in (overrides or {}).items():
        if value is None:
            continue
        if _param_allowed(name, key):
            merged[key] = value
    return merged


def _param_allowed(provider: str, key: str) -> bool:
    if provider == "piper":
        return key in {"length_scale", "noise_scale", "noise_w_scale", "volume", "speaker_id"}
    if provider in {"gemini", "openrouter"}:
        return key in {"style", "tags", "speed"}
    return False


def apply_text_transform(provider: str, text: str, params: dict[str, Any]) -> str:
    """Text-level styling for engines without runtime prosody knobs (MMS)."""
    transform = params.get("text_transform")
    if provider != "mms" or not transform:
        return text
    if transform == "pause":
        # Give the VITS model breathing points without changing wording.
        return text.replace(", ", ",  , ").replace(". ", ".  ")
    if transform == "short_clauses":
        parts = [p.strip() for p in text.split(",") if p.strip()]
        return ", ".join(parts) if len(parts) > 1 else text
    return text
