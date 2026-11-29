"""Meta MMS (VITS) local TTS adapter for Tedim/Zolai and other MMS languages.

Uses Hugging Face ``transformers`` + ``torch`` lazily. No model weights are
committed; models are downloaded by Hugging Face on first use (or loaded from a
local path). The default model is ``facebook/mms-tts-ctd`` (Tedim/Chin Tedim,
ISO 639-3: ctd), the Tedim voice in Meta's Massively Multilingual Speech project.
"""

from __future__ import annotations

import re
import wave
from pathlib import Path
from typing import Any, Callable

from zolai_tts.inference.base import ProviderError, SynthesisResult, register_provider

DEFAULT_MMS_MODEL = "facebook/mms-tts-ctd"
# Common short aliases users may pass as --voice / --model.
MMS_ALIASES: dict[str, str] = {
    "ctd": DEFAULT_MMS_MODEL,
    "tedim": DEFAULT_MMS_MODEL,
    "zolai": DEFAULT_MMS_MODEL,
    "tedim-zolai": DEFAULT_MMS_MODEL,
    "chin-tedim": DEFAULT_MMS_MODEL,
}

# A small curated set of MMS TTS models relevant to Zolai work. MMS has 1100+
# languages; we surface the Tedim default and a few related/common examples.
CURATED_MMS_MODELS: tuple[str, ...] = (
    "facebook/mms-tts-ctd",  # Tedim / Chin Tedim
    "facebook/mms-tts-eng",  # English (useful for bilingual checks)
    "facebook/mms-tts-mya",  # Myanmar / Burmese
)


def _normalize_model_id(voice: str | None) -> str:
    raw = (voice or "").strip()
    if not raw:
        return DEFAULT_MMS_MODEL
    alias = MMS_ALIASES.get(raw.lower())
    if alias:
        return alias
    # Allow passing just the ISO code, e.g. "ctd" handled above, or "pck".
    if re.fullmatch(r"[a-z]{3}", raw.lower()):
        return f"facebook/mms-tts-{raw.lower()}"
    return raw


def _require_mms_runtime() -> tuple[Any, Any]:
    try:
        import torch  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(
            "MMS provider requires torch. Install with: uv sync --extra mms"
        ) from exc
    try:
        from transformers import AutoTokenizer, VitsModel  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(
            "MMS provider requires transformers. Install with: uv sync --extra mms"
        ) from exc
    return torch, (AutoTokenizer, VitsModel)


def _write_wav(path: Path, waveform: Any, sample_rate: int) -> None:
    """Write a mono float waveform to 16-bit PCM WAV using stdlib only."""
    try:
        import numpy as np  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(
            "MMS provider requires numpy (normally installed with torch). "
            "Install with: uv sync --extra mms"
        ) from exc

    data = waveform
    # torch.Tensor -> numpy
    if hasattr(data, "detach"):
        data = data.detach().cpu().numpy()
    arr = np.asarray(data, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        raise ProviderError("MMS synthesis produced empty audio")
    # Normalize/clip to int16 range.
    arr = np.clip(arr, -1.0, 1.0)
    pcm = (arr * 32767.0).astype(np.int16)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())


class MMSProvider:
    """Local Meta MMS TTS via Hugging Face transformers VITS models."""

    def __init__(
        self,
        *,
        load_model: Callable[[str], tuple[Any, Any, int]] | None = None,
        device: str | None = None,
        language: str | None = None,
        model: str | None = None,
    ) -> None:
        self._load_model = load_model
        self._device = device
        self.language = language
        self.model = model
        self._cache: dict[str, tuple[Any, Any, int]] = {}

    @staticmethod
    def is_available() -> bool:
        try:
            import torch  # noqa: F401
            from transformers import AutoTokenizer, VitsModel  # noqa: F401
        except Exception:
            return False
        return True

    def _resolve_device(self, torch_mod: Any) -> str:
        if self._device:
            return self._device
        if hasattr(torch_mod.cuda, "is_available") and torch_mod.cuda.is_available():
            return "cuda"
        return "cpu"

    def _default_load_model(self, model_id: str) -> tuple[Any, Any, int]:
        torch_mod, (AutoTokenizer, VitsModel) = _require_mms_runtime()
        device = self._resolve_device(torch_mod)
        try:
            tokenizer = AutoTokenizer.from_pretrained(model_id)
            model = VitsModel.from_pretrained(model_id)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(
                f"Failed to load MMS model '{model_id}': {exc}. "
                "Check the model id and your network/HF cache."
            ) from exc
        try:
            model = model.to(device)
        except Exception:  # noqa: BLE001 - keep CPU fallback if device move fails
            device = "cpu"
            model = model.to("cpu")
        model.eval()
        sample_rate = int(getattr(model.config, "sampling_rate", 16000))
        return tokenizer, model, sample_rate

    def _get_model(self, model_id: str) -> tuple[Any, Any, int]:
        if model_id in self._cache:
            return self._cache[model_id]
        loader = self._load_model or self._default_load_model
        loaded = loader(model_id)
        if not (isinstance(loaded, tuple) and len(loaded) == 3):
            raise ProviderError(
                "MMS load_model must return (tokenizer, model, sample_rate)"
            )
        self._cache[model_id] = loaded
        return loaded

    def synthesize(self, text: str, voice: str, out_path: str | Path) -> SynthesisResult:
        if not isinstance(text, str) or not text.strip():
            raise ProviderError("text must be a non-empty string")

        model_id = _normalize_model_id(voice or self.model)
        tokenizer, model, sample_rate = self._get_model(model_id)
        torch_mod, _ = _require_mms_runtime()
        device = getattr(model, "device", "cpu")

        try:
            inputs = tokenizer(text, return_tensors="pt")
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"MMS tokenization failed for '{model_id}': {exc}") from exc

        try:
            inputs = {k: v.to(device) for k, v in inputs.items() if hasattr(v, "to")}
        except Exception:  # noqa: BLE001
            pass

        try:
            with torch_mod.no_grad():
                output = model(**inputs)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"MMS synthesis failed for '{model_id}': {exc}") from exc

        waveform = getattr(output, "waveform", None)
        if waveform is None:
            raise ProviderError(f"MMS model '{model_id}' returned no waveform")
        # waveform shape is typically (batch, samples) or (samples,)
        if hasattr(waveform, "dim") and waveform.dim() > 1:
            waveform = waveform[0]

        path = Path(out_path)
        _write_wav(path, waveform, sample_rate)
        duration = None
        try:
            duration = float(waveform.shape[0]) / float(sample_rate)
        except Exception:  # noqa: BLE001 - duration is best-effort metadata
            pass
        return SynthesisResult(
            out_path=path,
            provider="mms",
            voice=model_id,
            duration_seconds=duration,
            metadata={
                "format": "wav",
                "model": model_id,
                "sample_rate": sample_rate,
                "device": str(device),
                "language_hint": "ctd" if model_id.endswith("-ctd") else "",
            },
        )


register_provider(
    "mms",
    lambda **options: MMSProvider(**options),
    label="Meta MMS (local VITS, Tedim/ctd)",
    voice_kind="model",
    hosted=False,
    note="Local MMS VITS model. Default: facebook/mms-tts-ctd (Tedim/Zolai). Install: uv sync --extra mms",
)
