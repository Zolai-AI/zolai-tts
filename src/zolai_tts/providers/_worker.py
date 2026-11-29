"""Shared long-lived subprocess worker for local (non-hosted) TTS providers.

Local engines (Piper, MMS) live in dedicated venvs because their ML stacks are
heavy, so the studio cannot import them in-process. Spawning a fresh interpreter
per synthesis is what made previews take 30-50 s: every call re-imported
torch/transformers and re-read the model weights.

A :class:`JsonWorker` keeps one interpreter alive and speaks newline-delimited
JSON over stdin/stdout. The child loads its model(s) once and answers many
requests. :class:`WorkerPool` keeps one worker per cache key and restarts a dead
worker on the next request.

Protocol (parent -> child, one JSON object per line)::

    {"id": 7, ...request fields...}
    {"cmd": "shutdown"}

Child -> parent::

    {"id": 7, "ok": true, ...result fields...}
    {"id": 7, "ok": false, "error": "..."}
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any


class WorkerError(RuntimeError):
    """Raised when a worker cannot answer a request (crash, stall, bad output)."""


class _Stalled(RuntimeError):
    pass


def _read_line(stream: Any, timeout: float) -> str:
    box: list[str] = []
    failure: list[BaseException] = []

    def reader() -> None:
        try:
            got = stream.readline()
            if not got:
                failure.append(_Stalled("worker closed its output stream"))
                return
            box.append(got)
        except Exception as exc:  # noqa: BLE001
            failure.append(exc)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise _Stalled(f"worker timed out after {timeout:.0f}s")
    if failure:
        raise _Stalled(str(failure[0]))
    if not box:
        raise _Stalled("worker produced no response")
    return box[0]


class JsonWorker:
    """One persistent child interpreter serving JSON requests sequentially."""

    def __init__(
        self,
        argv: list[str],
        *,
        label: str = "worker",
        env_extra: dict[str, str] | None = None,
        stderr: int = subprocess.DEVNULL,
    ) -> None:
        self.argv = list(argv)
        self.label = label
        self.env_extra = dict(env_extra or {})
        self.stderr = stderr
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._seq = 0

    # -- lifecycle ---------------------------------------------------------
    def _spawn(self) -> subprocess.Popen:
        env = os.environ.copy()
        env.update(self.env_extra)
        env.setdefault("PYTHONUNBUFFERED", "1")
        try:
            return subprocess.Popen(  # noqa: S603
                self.argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=self.stderr,
                text=True,
                encoding="utf-8",
                env=env,
            )
        except OSError as exc:
            raise WorkerError(f"{self.label}: could not start {self.argv[0]}: {exc}") from exc

    def alive(self) -> bool:
        proc = self._proc
        return proc is not None and proc.poll() is None

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc is None or proc.poll() is not None:
            return
        try:
            if proc.stdin:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            with contextlib.suppress(Exception):
                proc.kill()

    # -- request -----------------------------------------------------------
    def run(self, payload: dict[str, Any], timeout: float = 900.0) -> dict[str, Any]:
        """Send one request, restarting a dead worker once before giving up."""
        last_error: str = ""
        for attempt in (0, 1):
            with self._lock:
                if self._proc is None or self._proc.poll() is not None:
                    self._proc = self._spawn()
                proc = self._proc
                self._seq += 1
                request = dict(payload)
                request["id"] = self._seq
                line: str | None = None
                try:
                    assert proc.stdin is not None and proc.stdout is not None
                    proc.stdin.write(json.dumps(request) + "\n")
                    proc.stdin.flush()
                    line = _read_line(proc.stdout, timeout)
                except (_Stalled, OSError, ValueError) as exc:
                    last_error = str(exc)
                    self._proc = None
                    with contextlib.suppress(Exception):
                        proc.kill()
                    if attempt == 0:
                        continue
                    raise WorkerError(f"{self.label}: {last_error}") from exc
                break
        assert line is not None
        try:
            result = json.loads(line)
        except json.JSONDecodeError as exc:
            raise WorkerError(f"{self.label}: unreadable response {line[:200]!r}") from exc
        if not result.get("ok"):
            raise WorkerError(f"{self.label}: {result.get('error') or 'unknown error'}")
        return result


class WorkerPool:
    """Cache of workers keyed by anything hashable (venv path, voice path...)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._workers: dict[Any, JsonWorker] = {}

    def get(self, key: Any, factory: Callable[[], JsonWorker]) -> JsonWorker:
        with self._lock:
            worker = self._workers.get(key)
            if worker is None:
                worker = factory()
                self._workers[key] = worker
            return worker

    def drop(self, key: Any) -> None:
        with self._lock:
            worker = self._workers.pop(key, None)
        if worker is not None:
            worker.stop()

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for worker in workers:
            worker.stop()

    def keys(self) -> list[Any]:
        with self._lock:
            return list(self._workers)


def env_flag(name: str, default: bool = True) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "off", "no"}


def env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


class ProbeCache:
    """Cache expensive runtime probes (``import torch`` costs ~16 s here)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[Any, tuple[float, bool]] = {}

    def check(self, key: Any, ttl: float, probe: Callable[[], bool]) -> bool:
        now = time.time()
        with self._lock:
            entry = self._hits.get(key)
            if entry and now - entry[0] < ttl:
                return entry[1]
        value = bool(probe())
        with self._lock:
            self._hits[key] = (now, value)
        return value

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
