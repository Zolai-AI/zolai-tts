"""Long-lived MMS synthesis worker, run by the MMS venv interpreter.

One process loads ``torch``/``transformers`` and the VITS weights **once**, then
serves many synthesis requests, so a preview costs one inference instead of a
full cold start (~30 s of imports + model load on a small CPU box).

Protocol: newline-delimited JSON on stdin, one JSON object per line on stdout.

Request:  {"id": 1, "text": "...", "model": "facebook/mms-tts-eng",
           "out": "/abs/path.wav", "threads": 2}
Response: {"id": 1, "ok": true, "sample_rate": 16000, "samples": 54784}
          {"id": 1, "ok": false, "error": "..."}

The worker exits after ``ZOLAI_TTS_MMS_IDLE_S`` seconds without a request
(default 180) so an abandoned studio does not hold hundreds of MB of RAM.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
import wave
from queue import Queue


def _idle_seconds() -> float:
    try:
        return max(15.0, float(os.environ.get("ZOLAI_TTS_MMS_IDLE_S", "180")))
    except (TypeError, ValueError):
        return 180.0


def _default_threads() -> int:
    try:
        return max(1, int(os.environ.get("ZOLAI_TTS_MMS_THREADS", "0")))
    except (TypeError, ValueError):
        return 0


def _log(message: str) -> None:
    sys.stderr.write(message.rstrip("\n") + "\n")
    sys.stderr.flush()


class Worker:
    def __init__(self) -> None:
        self._models: dict[str, tuple[object, object, int]] = {}
        self._torch = None

    def load(self, model_id: str) -> tuple[object, object, int]:
        import torch  # noqa: PLC0415  (heavy import is the point of this process)
        from transformers import AutoTokenizer, VitsModel  # noqa: PLC0415

        self._torch = torch
        threads = _default_threads()
        if threads:
            torch.set_num_threads(threads)
        t0 = time.time()
        tokenizer = AutoTokenizer.from_pretrained(model_id)
        model = VitsModel.from_pretrained(model_id)
        model.eval()
        _log(f"mms-worker loaded {model_id} in {time.time() - t0:.1f}s")
        entry = (
            tokenizer,
            model,
            int(
                getattr(model.config, "sampling_rate", None)
                or getattr(model.config, "sample_rate", 0)
                or 16000
            ),
        )
        self._models[model_id] = entry
        return entry

    def synthesize(self, request: dict) -> dict:
        model_id = str(request["model"])
        text = str(request.get("text") or "")
        out_path = str(request["out"])
        threads = request.get("threads")
        tokenizer, model, sample_rate = self._models.get(model_id) or self.load(model_id)
        if threads:
            with contextlib.suppress(TypeError, ValueError):
                self._torch.set_num_threads(int(threads))
        t0 = time.time()
        with self._torch.inference_mode():
            outputs = model(**tokenizer(text, return_tensors="pt"))
        waveform = outputs.waveform[0].cpu().numpy()
        if waveform.ndim > 1:
            waveform = waveform.mean(axis=0)
        pcm = (waveform * 32767).clip(-32768, 32767).astype("int16").tobytes()
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        with wave.open(out_path, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(sample_rate)
            handle.writeframes(pcm)
        return {
            "ok": True,
            "sample_rate": sample_rate,
            "samples": int(waveform.shape[0]),
            "seconds": round(time.time() - t0, 3),
            "warm": model_id in self._models,
        }


def main() -> int:
    worker = Worker()
    responses: Queue = Queue()
    state = {"last": time.time()}
    idle = _idle_seconds()
    stop = threading.Event()

    def watchdog() -> None:
        while not stop.is_set():
            time.sleep(min(15.0, idle / 4))
            if time.time() - state["last"] > idle:
                _log("mms-worker idle timeout, exiting")
                os._exit(0)

    threading.Thread(target=watchdog, daemon=True).start()

    def writer() -> None:
        while True:
            line = responses.get()
            if line is None:
                return
            sys.stdout.write(line + "\n")
            sys.stdout.flush()

    threading.Thread(target=writer, daemon=True).start()
    _log(f"mms-worker ready (idle timeout {idle:.0f}s)")

    while not stop.is_set():
        line = sys.stdin.readline()
        if not line:  # parent closed the pipe
            return 0
        request = None
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            responses.put(json.dumps({"ok": False, "error": "invalid JSON request"}))
            continue
        if request.get("cmd") == "shutdown":
            responses.put(json.dumps({"id": request.get("id"), "ok": True, "bye": True}))
            stop.set()
            return 0
        state["last"] = time.time()
        try:
            result = worker.synthesize(request)
        except Exception as exc:  # noqa: BLE001 - report, keep serving
            _log(f"mms-worker error: {type(exc).__name__}: {exc}")
            result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        result["id"] = request.get("id")
        responses.put(json.dumps(result))


if __name__ == "__main__":
    sys.exit(main())
