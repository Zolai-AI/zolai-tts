"""Cached HTTP clients for hosted providers.

Building an SDK client per synthesis means a fresh TLS handshake and connection
pool every time (~0.3-0.8 s of dead latency on a preview). Clients are cached
keyed by (backend, base_url, api-key fingerprint), so rotating a key still
produces a new client and the API key itself never becomes a dict key.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Callable
from typing import Any

_lock = threading.Lock()
_clients: dict[tuple[str, str, str], Any] = {}


def key_fingerprint(api_key: str) -> str:
    """Stable short hash of a secret, safe to use as a cache key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def get_client(
    backend: str,
    base_url: str,
    api_key: str,
    factory: Callable[[], Any],
    validate: Callable[[Any], bool] | None = None,
) -> Any:
    """Return a cached client, building it once per (backend, url, key).

    ``validate`` lets a caller reject a cached client (for example when the SDK
    class it was built from is no longer the current one), which rebuilds it.
    """
    cache_key = (backend, (base_url or "").rstrip("/"), key_fingerprint(api_key or ""))
    with _lock:
        client = _clients.get(cache_key)
        if client is not None and validate is not None and not validate(client):
            _clients.pop(cache_key, None)
            client = None
        if client is None:
            client = factory()
            _clients[cache_key] = client
        return client


def clear_clients() -> None:
    """Drop cached clients (tests, key rotation, shutdown hooks)."""
    with _lock:
        _clients.clear()
