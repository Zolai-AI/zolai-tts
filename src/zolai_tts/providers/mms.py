"""Meta MMS (VITS) local TTS adapter for Tedim/Zolai and other MMS languages.

Uses Hugging Face ``transformers`` + ``torch`` lazily. No model weights are
committed; models are downloaded by Hugging Face on first use (or loaded from a
local path). The default model is ``facebook/mms-tts-ctd`` (Tedim/Chin Tedim,
ISO 639-3: ctd), the Tedim voice in Meta's Massively Multilingual Speech project.

The torch/transformers stack is heavy and is not installed in the studio venv by
default. ``zolai-tts setup mms`` creates a dedicated ``.venv-mms312`` and the
provider synthesizes through that interpreter by subprocess when the runtime is
missing from the current one.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zolai_tts.inference.base import ProviderError, SynthesisResult, register_provider
from zolai_tts.providers._worker import (
    JsonWorker,
    ProbeCache,
    WorkerError,
    WorkerPool,
    env_flag,
    env_float,
)

DEFAULT_MMS_MODEL = "facebook/mms-tts-ctd"
# Common short aliases users may pass as --voice / --model.
MMS_ALIASES: dict[str, str] = {
    # Every accepted Zolai/Tedim language spelling resolves to the same
    # Tedim MMS model (facebook/mms-tts-ctd, ISO 639-3 ctd).
    "ctd": DEFAULT_MMS_MODEL,
    "tedim": DEFAULT_MMS_MODEL,
    "ted": DEFAULT_MMS_MODEL,
    "zolai": DEFAULT_MMS_MODEL,
    "zomi": DEFAULT_MMS_MODEL,
    "zo": DEFAULT_MMS_MODEL,
    "pau": DEFAULT_MMS_MODEL,
    "zom": DEFAULT_MMS_MODEL,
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


_INSTALL_HINT = (
    "MMS runtime (torch + transformers) is not installed in this Python. "
    "Run: `zolai-tts setup mms` (creates .venv-mms312 and installs the CPU "
    "torch + transformers stack), or install into the active env with: "
    "uv sync --extra mms"
)


def _mms_venv_python() -> str | None:
    configured = os.getenv("ZOLAI_TTS_MMS_PYTHON")
    if configured:
        path = Path(configured).expanduser()
        return str(path) if path.exists() else None
    try:
        from zolai_tts import runtime

        py = runtime.mms_python()
        return str(py) if py else None
    except Exception:  # noqa: BLE001 - helper lookup must never break synthesis
        return None


def _mms_available_in_current_python() -> bool:
    try:
        import torch  # type: ignore[import-not-found]  # noqa: F401
        from transformers import VitsModel  # type: ignore[import-not-found]  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return True


_SUBPROCESS_SCRIPT = r"""
import json, sys, wave
import numpy as np
import torch
from transformers import AutoTokenizer, VitsModel

payload = json.load(sys.stdin)
model_id = payload["model"]
device = payload.get("device") or (
    "cuda" if torch.cuda.is_available() else "cpu"
)
tokenizer = AutoTokenizer.from_pretrained(model_id)
model = VitsModel.from_pretrained(model_id).to(device)
model.eval()
sample_rate = int(getattr(model.config, "sampling_rate", 16000))

with torch.no_grad():
    inputs = tokenizer(payload["text"], return_tensors="pt").to(device)
    out = model(**inputs)

waveform = out.waveform.detach().cpu().numpy().reshape(-1).astype("float32")
if waveform.size == 0:
    print("empty waveform", file=sys.stderr)
    sys.exit(3)
pcm = (np.clip(waveform, -1.0, 1.0) * 32767.0).astype("<i2")
with wave.open(payload["out"], "wb") as wf:
    wf.setnchannels(1)
    wf.setsampwidth(2)
    wf.setframerate(sample_rate)
    wf.writeframes(pcm.tobytes())
print(
    json.dumps(
        {"sample_rate": sample_rate, "device": str(device), "samples": int(waveform.size)}
    )
)
"""


def _synthesize_via_subprocess(
    python: str, text: str, model_id: str, output_path: str, device: str | None = None
) -> dict[str, Any]:
    """Run MMS synthesis inside the dedicated MMS venv interpreter."""
    payload = json.dumps({"text": text, "model": model_id, "out": output_path, "device": device})
    try:
        proc = subprocess.run(
            [python, "-c", _SUBPROCESS_SCRIPT],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
            timeout=int(os.getenv("ZOLAI_TTS_MMS_TIMEOUT", "900")),
        )
    except subprocess.TimeoutExpired as exc:
        raise ProviderError(f"MMS subprocess synthesis timed out using {python}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 800:
            detail = detail[:800] + "..."
        raise ProviderError(
            f"MMS subprocess synthesis failed (exit {proc.returncode}) using {python}: {detail}"
        )
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):  # noqa: BLE001 - metadata is best-effort
        return {}


# ---------------------------------------------------------------------------
# Availability probe cache + persistent warm worker (shared _worker layer)
# ---------------------------------------------------------------------------

_PROBE_TTL_S = env_float("ZOLAI_TTS_MMS_PROBE_TTL", 600.0)
_probe_cache = ProbeCache()
_WORKER_SCRIPT = str(Path(__file__).with_name("mms_worker.py"))
_worker_pool = WorkerPool()


def _venv_runtime_ok(python: str) -> bool:
    """Cached ``import torch, transformers`` probe for the MMS venv.

    The probe alone costs ~16 s on a small CPU box, so it must not run on every
    synthesis call; results are cached for ``ZOLAI_TTS_MMS_PROBE_TTL`` seconds.
    """

    def probe() -> bool:
        try:
            proc = subprocess.run(
                [python, "-c", "import torch, transformers"],
                capture_output=True,
                text=True,
                check=False,
                timeout=180,
            )
        except Exception:  # noqa: BLE001
            return False
        return proc.returncode == 0

    return _probe_cache.check(python, _PROBE_TTL_S, probe)


def _mms_worker(python: str) -> JsonWorker:
    return _worker_pool.get(
        python,
        lambda: JsonWorker(
            [python, "-P", _WORKER_SCRIPT],
            label="MMS worker",
            env_extra={"TOKENIZERS_PARALLELISM": "false"},
        ),
    )


def _synthesize_via_worker(
    python: str, text: str, model_id: str, output_path: str, device: str | None = None
) -> dict[str, Any]:
    timeout = env_float("ZOLAI_TTS_MMS_TIMEOUT", 900.0)
    payload = {
        "text": text,
        "model": model_id,
        "out": output_path,
        "device": device,
        "threads": int(os.getenv("ZOLAI_TTS_MMS_THREADS", "0") or 0),
    }
    try:
        return _mms_worker(python).run(payload, timeout)
    except WorkerError as exc:
        raise ProviderError(str(exc)) from exc


def stop_mms_workers() -> None:
    """Terminate every warm MMS worker (shutdown hook + tests)."""
    _probe_cache.clear()
    _worker_pool.stop_all()


def _require_mms_runtime() -> tuple[Any, Any]:
    try:
        import torch  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(_INSTALL_HINT) from exc
    try:
        from transformers import AutoTokenizer, VitsModel  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(_INSTALL_HINT) from exc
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

    name = "mms"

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
        """True when the runtime is importable here or in the dedicated MMS venv."""
        if _mms_available_in_current_python():
            return True
        py = _mms_venv_python()
        if not py:
            return False
        return _venv_runtime_ok(py)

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
            raise ProviderError("MMS load_model must return (tokenizer, model, sample_rate)")
        self._cache[model_id] = loaded
        return loaded

    def _synthesize_in_venv(self, model_id: str, text: str, path: Path) -> SynthesisResult:
        py = _mms_venv_python()
        if not py:
            raise ProviderError(_INSTALL_HINT + " No MMS venv found. Run: `zolai-tts setup mms`.")
        if not _venv_runtime_ok(py):
            raise ProviderError(
                _INSTALL_HINT
                + f" Configured MMS Python: {py}, but torch/transformers are not installed there. "
                + "Run: `zolai-tts setup mms`."
            )
        warm = env_flag("ZOLAI_TTS_MMS_WORKER", True)
        info: dict[str, Any] = {}
        if warm:
            try:
                info = _synthesize_via_worker(py, text, model_id, str(path), self._device)
            except ProviderError:
                info = _synthesize_via_subprocess(py, text, model_id, str(path), self._device)
        else:
            info = _synthesize_via_subprocess(py, text, model_id, str(path), self._device)
        sample_rate = int(info.get("sample_rate") or 16000)
        samples = int(info.get("samples") or 0)
        return SynthesisResult(
            out_path=path,
            provider="mms",
            voice=model_id,
            duration_seconds=(samples / sample_rate) if samples else None,
            metadata={
                "format": "wav",
                "model": model_id,
                "sample_rate": sample_rate,
                "device": str(info.get("device") or self._device or "cpu"),
                "runtime": (
                    f"worker:{py}" if info.get("seconds") is not None else f"subprocess:{py}"
                ),
                "synthesis_seconds": info.get("seconds"),
                "language_hint": "ctd" if model_id.endswith("-ctd") else "",
            },
        )

    def synthesize(self, text: str, voice: str, out_path: str | Path) -> SynthesisResult:
        if not isinstance(text, str) or not text.strip():
            raise ProviderError("text must be a non-empty string")

        model_id = _normalize_model_id(voice or self.model)
        path = Path(out_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        # No in-process loader injected and the runtime is missing here: use the
        # dedicated MMS venv instead of failing on an unavailable backend.
        if self._load_model is None and not _mms_available_in_current_python():
            return self._synthesize_in_venv(model_id, text, path)

        tokenizer, model, sample_rate = self._get_model(model_id)
        torch_mod, _ = _require_mms_runtime()
        device = getattr(model, "device", "cpu")

        try:
            inputs = tokenizer(text, return_tensors="pt")
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"MMS tokenization failed for '{model_id}': {exc}") from exc

        with contextlib.suppress(Exception):  # best-effort device move
            inputs = {k: v.to(device) for k, v in inputs.items() if hasattr(v, "to")}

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
        with contextlib.suppress(Exception):  # duration is best-effort metadata
            duration = float(waveform.shape[0]) / float(sample_rate)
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
    note=(
        "Local MMS VITS model. Default: facebook/mms-tts-ctd (Tedim/Zolai). "
        "Install: zolai-tts setup mms (or uv sync --extra mms)"
    ),
)
