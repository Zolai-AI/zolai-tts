"""Long-lived Piper synthesis worker, run by the Piper venv interpreter.

Keeps ``piper`` imported and each ``.onnx`` voice loaded once, so repeated
previews cost one inference (~0.6 s) instead of probe + spawn + voice load
(~4.5-6 s). Voice parameters (speed, noise, volume, speaker) are passed per
request, which is what the Playground style presets drive.

Protocol: newline-delimited JSON on stdin, one JSON object per line on stdout.

Request:  {"id": 1, "text": "...", "voice": "/abs/voice.onnx",
           "out": "/abs/out.wav", "params": {"length_scale": 1.1, ...}}
Response: {"id": 1, "ok": true, "sample_rate": 22050, "samples": 30000,
           "seconds": 0.61, "loaded_voices": 2}
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import wave

PARAM_FIELDS = (
    "length_scale",
    "noise_scale",
    "noise_w_scale",
    "volume",
    "speaker_id",
    "normalize_audio",
)


def _log(message: str) -> None:
    sys.stderr.write(message.rstrip("\n") + "\n")
    sys.stderr.flush()


class Worker:
    def __init__(self) -> None:
        self._voices: dict[str, object] = {}

    def load(self, voice_path: str) -> object:
        from piper import PiperVoice  # noqa: PLC0415 - heavy import, once per process

        t0 = time.time()
        voice = PiperVoice.load(voice_path)
        _log(f"piper-worker loaded {os.path.basename(voice_path)} in {time.time() - t0:.2f}s")
        self._voices[voice_path] = voice
        return voice

    def synthesize(self, request: dict) -> dict:
        voice_path = str(request["voice"])
        text = str(request.get("text") or "")
        out_path = str(request["out"])
        params = request.get("params") or {}
        voice = self._voices.get(voice_path) or self.load(voice_path)

        config_kwargs = {
            key: params[key]
            for key in PARAM_FIELDS
            if key in params and params[key] is not None
        }
        config = None
        if config_kwargs:
            try:
                from piper import SynthesisConfig  # noqa: PLC0415

                config = SynthesisConfig(**config_kwargs)
            except Exception as exc:  # noqa: BLE001 - bad preset must not kill the worker
                _log(f"piper-worker ignoring invalid params {config_kwargs}: {exc}")
                config = None

        t0 = time.time()
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        if config is not None:
            with wave.open(out_path, "wb") as wav:
                voice.synthesize_wav(text, wav, syn_config=config)
        else:
            with wave.open(out_path, "wb") as wav:
                voice.synthesize_wav(text, wav)
        samples = 0
        rate = 0
        try:
            with wave.open(out_path, "rb") as check:
                samples = check.getnframes()
                rate = check.getframerate()
        except Exception:  # noqa: BLE001 - metadata only
            pass
        return {
            "ok": True,
            "sample_rate": rate,
            "samples": samples,
            "seconds": round(time.time() - t0, 3),
            "loaded_voices": len(self._voices),
            "params": config_kwargs,
        }


def _idle_seconds() -> float:
    try:
        return max(15.0, float(os.environ.get("ZOLAI_TTS_PIPER_IDLE_S", "180")))
    except (TypeError, ValueError):
        return 180.0

def main() -> int:
    worker = Worker()
    idle = _idle_seconds()
    state = {"last": time.time()}

    def watchdog() -> None:
        while True:
            time.sleep(min(15.0, idle / 4))
            if time.time() - state["last"] > idle:
                _log("piper-worker idle timeout, exiting")
                os._exit(0)

    threading.Thread(target=watchdog, daemon=True).start()
    _log(f"piper-worker ready (idle timeout {idle:.0f}s)")
    while True:
        line = sys.stdin.readline()
        if not line:
            return 0
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps({"ok": False, "error": "invalid JSON request"}) + "\n")
            sys.stdout.flush()
            state["last"] = time.time()
            continue
        if request.get("cmd") == "shutdown":
            sys.stdout.write(json.dumps({"id": request.get("id"), "ok": True, "bye": True}) + "\n")
            sys.stdout.flush()
            return 0
        try:
            result = worker.synthesize(request)
        except Exception as exc:  # noqa: BLE001 - report, keep serving
            _log(f"piper-worker error: {type(exc).__name__}: {exc}")
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        result["id"] = request.get("id")
        sys.stdout.write(json.dumps(result) + "\n")
        sys.stdout.flush()
        state["last"] = time.time()


if __name__ == "__main__":
    sys.exit(main())
