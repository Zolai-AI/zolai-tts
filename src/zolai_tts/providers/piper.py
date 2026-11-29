"""Local Piper adapter — the real Tedim/Zolai voice path.

No voice model is committed. ``--voice`` must point at a real ONNX voice.
``piper-tts`` is imported lazily and is unavailable on Python >= 3.13.

To use Piper TTS, you need Python 3.12 with the dedicated piper-tts venv.
Run:  zolai-tts setup piper

English-voice bridge
--------------------
Until a trained Zolai voice exists, the official ``en_*`` voices speak Zolai
through :func:`zolai_tts.frontend.bridge.bridge`: ZVS text is converted to
Piper raw-phoneme blocks (``[[kʰat]]``) so the English G2P cannot mangle
aspirates, ``ŋ``, the ``oʊ`` rule or the pronouns (``kei``/``ʔin``/``naŋ``).
``language="en"`` never bridges; a future non-English voice model skips the
bridge too (its ``espeak.voice`` will not start with ``en``).
"""

from __future__ import annotations

import json
import os
import subprocess
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zolai_tts.frontend.bridge import ZOLAI_LANGUAGE_CODES, bridge
from zolai_tts.inference.base import (
    MissingBackendError,
    SynthesisResult,
    VoiceNotFoundError,
    register_provider,
)
from zolai_tts.voices import piper_voices_dir

_INSTALL_HINT = (
    "Piper backend is not installed in this Python environment. "
    "piper-tts requires Python 3.12. Run: `zolai-tts setup piper` "
    "(creates .venv-piper312 and installs piper-tts). "
    "No voice model is committed; supply a real --voice .onnx path at runtime."
)


def _piper_venv_python() -> str | None:
    configured = os.getenv("ZOLAI_TTS_PIPER_PYTHON")
    if configured:
        path = Path(configured).expanduser()
        return str(path) if path.exists() else None
    try:
        from zolai_tts import runtime

        py = runtime.piper_python()
        return str(py) if py else None
    except Exception:
        return None


def _piper_available_in_current_python() -> bool:
    try:
        import piper  # type: ignore[import-not-found]  # noqa: F401

        return True
    except Exception:
        return False


def _require_voice(load_voice: Callable[[str], Any] | None = None) -> Callable[[str], Any]:
    if load_voice is not None:
        return load_voice
    try:
        from piper import PiperVoice  # type: ignore[import-not-found]
    except Exception as exc:
        raise MissingBackendError(_INSTALL_HINT) from exc
    return PiperVoice.load


def _synthesize_via_subprocess(python: str, text: str, voice_path: str, output_path: str) -> None:
    """Run Piper synthesis in a separate Python (the 3.12 piper venv)."""
    script = r"""
import json, sys, wave
from piper import PiperVoice
payload = json.load(sys.stdin)
voice = PiperVoice.load(payload["voice"])
with wave.open(payload["out"], "wb") as wav:
    voice.synthesize_wav(payload["text"], wav)
"""
    payload = json.dumps({"text": text, "voice": voice_path, "out": output_path})
    proc = subprocess.run(
        [python, "-c", script],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        if len(detail) > 800:
            detail = detail[:800] + "..."
        raise RuntimeError(
            f"Piper subprocess synthesis failed (exit {proc.returncode}) using {python}: {detail}"
        )


class PiperProvider:
    """Synthesis through a locally installed Piper voice model."""

    name = "piper"

    def __init__(
        self,
        *,
        language: str = "ted",
        load_voice: Callable[[str], Any] | None = None,
        bridge_mode: str = "auto",
        tone: str = "off",
    ) -> None:
        if bridge_mode not in ("auto", "on", "off"):
            raise ValueError("bridge_mode must be 'auto', 'on' or 'off'")
        if tone not in ("off", "stress"):
            raise ValueError("tone must be 'off' or 'stress'")
        self.language = language
        self.bridge_mode = bridge_mode
        self.tone = tone
        self._load_voice = load_voice

    @staticmethod
    def _voice_meta(voice_path: Path) -> dict[str, Any]:
        """Sidecar ``{name}.onnx.json`` for the resolved voice (empty if absent)."""
        meta = Path(str(voice_path) + ".json")
        if not meta.is_file():
            return {}
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _should_bridge(self, voice_path: Path) -> bool:
        if self.bridge_mode == "off":
            return False
        if self.language not in ZOLAI_LANGUAGE_CODES:
            return False
        if self.bridge_mode == "on":
            return True
        # auto: only English (espeak ``en-*``) voices need the bridge; a voice
        # without a readable sidecar is treated as an English demo voice too,
        # matching the studio's official-voice inventory.
        espeak = str((self._voice_meta(voice_path).get("espeak") or {}).get("voice") or "en")
        return espeak.startswith("en")

    def _prepare(self, text: str, voice_path: Path) -> tuple[str, dict[str, Any]]:
        """Return ``(text_to_synthesize, metadata)`` applying the bridge when due."""
        if not self._should_bridge(voice_path):
            return text, {"bridge": "off" if self.bridge_mode == "off" else "none"}
        meta = self._voice_meta(voice_path)
        id_map = meta.get("phoneme_id_map")
        supported = frozenset(id_map) if isinstance(id_map, dict) and id_map else None
        result = bridge(text, supported=supported, tone=self.tone)
        return result.text, {
            "bridge": "ipa",
            "bridge_tone": self.tone,
            "bridged_text": result.text,
            "bridge_words": result.words,
            "bridge_unsupported": list(result.unsupported),
            "bridge_tone_marks": result.tone_marks,
        }

    @staticmethod
    def resolve_voice(voice: str | Path) -> Path:
        """Resolve a user-provided voice file to a real ``.onnx`` path."""
        raw = Path(voice).expanduser()
        candidates = [raw]
        if not raw.is_absolute():
            candidates.append((Path.cwd() / raw).resolve())
        voices_dir = piper_voices_dir()
        candidates.append(voices_dir / raw)
        if raw.suffix != ".onnx":
            candidates.append(voices_dir / f"{raw.name}.onnx")

        seen: set[Path] = set()
        for candidate in candidates:
            resolved = candidate.resolve() if not candidate.is_absolute() else candidate
            if resolved in seen:
                continue
            seen.add(resolved)
            if resolved.is_file():
                return resolved

        searched = " | ".join(str(c.resolve() if not c.is_absolute() else c) for c in candidates)
        raise VoiceNotFoundError(
            f"Piper voice model not found: {voice}. "
            f"Searched: {searched}. "
            "Pass a real .onnx voice file path (see voices/piper/README.md)."
        )

    # Backward-compatible alias used by older tests/callers.
    _resolve_voice = resolve_voice

    def synthesize(self, text: str, voice: str | Path, output_path: str | Path) -> SynthesisResult:
        voice_path = self.resolve_voice(voice)
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        synth_text, bridge_meta = self._prepare(text, voice_path)

        # Prefer in-process piper when available or when a custom loader is injected.
        if self._load_voice is not None or _piper_available_in_current_python():
            load_voice = _require_voice(self._load_voice)
            loaded = load_voice(str(voice_path))
            with wave.open(str(out), "wb") as wav_file:
                loaded.synthesize_wav(synth_text, wav_file)
        else:
            py = _piper_venv_python()
            if not py:
                raise MissingBackendError(_INSTALL_HINT)
            # Verify piper is installed in that venv; give a clear error if not.
            check = subprocess.run(
                [py, "-c", "import piper"],
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            if check.returncode != 0:
                raise MissingBackendError(
                    _INSTALL_HINT
                    + f" Configured Piper Python: {py}. "
                    + "But piper-tts is not installed there. Run: `zolai-tts setup piper`."
                )
            _synthesize_via_subprocess(py, synth_text, str(voice_path), str(out))

        return SynthesisResult(
            out_path=out,
            provider=self.name,
            voice=str(voice),
            duration_seconds=None,
            metadata=bridge_meta,
        )


register_provider(
    "piper",
    lambda **options: PiperProvider(**options),
    label="Piper (local ONNX voice)",
    voice_kind="path",
    hosted=False,
    note=(
        "Local Zolai voice path. --voice is a .onnx model path. English voices "
        "auto-bridge Zolai text through raw IPA phonemes (frontend.bridge)."
    ),
)
