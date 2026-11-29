"""Client for the zolai-core platform API.

zolai-core owns the shared platform store (Postgres/SQLite) and publishes:

* ``GET /health``                         — public reachability probe
* ``GET /api/v1/tts/voices``              — TTS voice registry (member-gated)
* ``GET /api/v1/tts/voices/{key}``        — one voice (member-gated)
* ``GET /api/v1/tts/generations``         — generation log (member-gated)
* ``GET /api/v1/admin/ai-providers``      — provider settings rows (masked,
  ``settings:read`` scope) — the single admin surface that controls base URLs,
  selected models, tiers and enabled flags for Gemini/OpenRouter/…

TTS reads provider *configuration* from that admin surface (one source of
truth for keys/base-urls/models across the platform) and writes the TTS
*registry* through :mod:`zolai_tts.registry` directly against the shared
database — core's HTTP surface is deliberately read-only.

Credentials resolution mirrors :mod:`zolai_tts.secrets`: session store first,
then the environment. ``ZOLAI_API_KEY`` values are never returned, logged, or
placed in exception messages; ``__repr__`` masks them.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

API_BASE_ENV = "ZOLAI_API_BASE"
API_KEY_ENV = "ZOLAI_API_KEY"
DEFAULT_API_BASE = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT = 5.0

#: Core catalog ids whose configuration applies to a TTS provider.
_CORE_PROVIDER_ALIASES: dict[str, tuple[str, ...]] = {
    "gemini": ("google-gemini", "gemini"),
    "openrouter": ("openrouter",),
}


class CoreError(RuntimeError):
    """A core API call failed (transport, auth, or unexpected payload)."""


class CoreAuthError(CoreError):
    """Core answered 401/403 — the key is missing, wrong, or under-scoped."""


@dataclass
class CoreClient:
    """Small, synchronous, stdlib-only client for the core API.

    Instances are cheap; construct one per request (server) or once (CLI).
    ``api_key=None`` resolves ``ZOLAI_API_KEY`` from the session store or env
    at call time, so a key entered in Settings is picked up without a restart.
    """

    base_url: str | None = None
    api_key: str | None = None
    timeout: float = DEFAULT_TIMEOUT
    _last_status: dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        base = (self.base_url or os.getenv(API_BASE_ENV) or DEFAULT_API_BASE).strip().rstrip("/")
        self.base_url = base

    def __repr__(self) -> str:  # never print a key
        state = "set" if self._resolve_key() else "unset"
        return f"CoreClient(base_url={self.base_url!r}, api_key={state})"

    # ------------------------------------------------------------------ plumbing

    def _resolve_key(self) -> str | None:
        if self.api_key:
            return self.api_key
        from .secrets import get_secret  # session store first, then env

        return get_secret(API_KEY_ENV)

    def _request(
        self, path: str, *, auth: bool = True, params: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self.base_url}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(
                {k: v for k, v in params.items() if v not in (None, "")}
            )
        headers = {"Accept": "application/json"}
        key = self._resolve_key() if auth else None
        if key:
            headers["X-API-Key"] = key
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise CoreAuthError(
                    f"core rejected the request ({exc.code}); check ZOLAI_API_KEY and its scopes"
                ) from exc
            raise CoreError(f"core returned {exc.code} for {path}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = exc.reason if hasattr(exc, "reason") else exc
            raise CoreError(f"core unreachable at {self.base_url}: {reason}") from exc
        except json.JSONDecodeError as exc:
            raise CoreError(f"core returned non-JSON for {path}") from exc

    # -------------------------------------------------------------------- health

    def health(self) -> dict[str, Any]:
        """Public ``/health`` probe. Never sends credentials."""
        return self._request("/health", auth=False)

    def status(self) -> dict[str, Any]:
        """Aggregate connection status for the studio UI / CLI.

        Shape (all JSON scalars, key material never included)::

            {
              "reachable": bool, "base_url": str, "key_present": bool,
              "health": {...} | None, "health_error": str | None,
              "registry": {"ok": bool, "count": int, "error": str|None},
              "providers": {"ok": bool, "count": int, "error": str|None},
            }
        """
        key_present = bool(self._resolve_key())
        out: dict[str, Any] = {
            "base_url": self.base_url,
            "key_present": key_present,
            "reachable": False,
            "health": None,
            "health_error": None,
            "registry": {"ok": False, "count": 0, "error": None},
            "providers": {"ok": False, "count": 0, "error": None},
        }
        try:
            payload = self.health()
            out["reachable"] = True
            out["health"] = {
                k: v
                for k, v in payload.items()
                if isinstance(v, (str, int, float, bool)) or v is None
            }
        except CoreError as exc:
            out["health_error"] = str(exc)
            return out

        if key_present:
            try:
                voices = self.list_voices()
                out["registry"] = {
                    "ok": True,
                    "count": int(voices.get("count") or 0),
                    "error": None,
                }
            except CoreError as exc:
                out["registry"] = {"ok": False, "count": 0, "error": str(exc)}
            try:
                providers = self.list_ai_providers()
                out["providers"] = {
                    "ok": True,
                    "count": len(providers.get("items") or []),
                    "error": None,
                }
            except CoreError as exc:
                out["providers"] = {"ok": False, "count": 0, "error": str(exc)}
        else:
            out["registry"]["error"] = "ZOLAI_API_KEY not set"
            out["providers"]["error"] = "ZOLAI_API_KEY not set"
        return out

    # ------------------------------------------------------------- TTS registry

    def list_voices(self) -> dict[str, Any]:
        """``GET /api/v1/tts/voices`` — active registry voices."""
        return self._request("/api/v1/tts/voices")

    def get_voice(self, voice_key: str) -> dict[str, Any]:
        """``GET /api/v1/tts/voices/{key}`` — raises CoreError on 404."""
        return self._request(f"/api/v1/tts/voices/{urllib.parse.quote(voice_key)}")

    def list_generations(self, *, batch_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        """``GET /api/v1/tts/generations`` — newest-first log slice."""
        return self._request(
            "/api/v1/tts/generations", params={"batch_id": batch_id, "limit": limit}
        )

    # -------------------------------------------------------- provider settings

    def list_ai_providers(self) -> dict[str, Any]:
        """``GET /api/v1/admin/ai-providers`` (needs ``settings:read``).

        Core's response is a pydantic list — ``{"items": [...], "count": n}`` —
        with masked secrets only. 401/403 raises :class:`CoreAuthError`.
        """
        return self._request("/api/v1/admin/ai-providers")

    def provider_config(self, tts_provider: str) -> dict[str, Any] | None:
        """Core row that configures ``tts_provider`` (gemini/openrouter).

        Matches on ``catalog_id`` via :data:`_CORE_PROVIDER_ALIASES`. Returns a
        plain dict ``{base_url, model, models, tier, enabled, adapter}`` or
        ``None`` when no row matches. Local providers (piper, mms) always
        return ``None`` — core does not manage them.
        """
        aliases = _CORE_PROVIDER_ALIASES.get(tts_provider)
        if not aliases:
            return None
        payload = self.list_ai_providers()
        for row in payload.get("items") or []:
            if not isinstance(row, dict):
                continue
            if str(row.get("catalog_id") or "").strip().lower() in aliases:
                return {
                    "base_url": str(row.get("base_url") or "") or None,
                    "model": str(row.get("selected_model") or "") or None,
                    "models": [str(m) for m in (row.get("models") or [])],
                    "tier": str(row.get("tier") or "") or None,
                    "enabled": bool(row.get("enabled", True)),
                    "adapter": str(row.get("adapter") or "") or None,
                }
        return None

    # --------------------------------------------------------- lexicon / data

    def lexicon_search(
        self,
        q: str,
        *,
        limit: int = 20,
        cursor: str | None = None,
        source_language: str | None = None,
        target_language: str | None = None,
    ) -> dict[str, Any]:
        """Search the core bilingual lexicon (cursor-paginated)."""
        params: dict[str, Any] = {"q": q, "limit": max(1, min(limit, 50))}
        if cursor:
            params["cursor"] = cursor
        if source_language:
            params["source_language"] = source_language
        if target_language:
            params["target_language"] = target_language
        return self._request("GET", "/api/v1/lexicon/search", params=params)

    def lexicon_word(self, word: str) -> dict[str, Any]:
        """Exact word lookup in the core bilingual lexicon."""
        encoded = urllib.parse.quote(word.strip(), safe="")
        return self._request("GET", f"/api/v1/lexicon/{encoded}")

    def lexicon_index(self) -> dict[str, Any]:
        """Discovery: what the core lexicon serves."""
        return self._request("GET", "/api/v1/lexicon")

    def list_sentences(
        self,
        *,
        q: str | None = None,
        limit: int = 20,
        offset: int = 0,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Fetch sentences from core for TTS practice.

        Tries the core TTS data endpoint first; falls back to a lexicon
        search that surfaces example-like entries. Best-effort so the
        playground still works when core has no sentence API.
        """
        params: dict[str, Any] = {"limit": max(1, min(limit, 50)), "offset": max(0, offset)}
        if q:
            params["q"] = q
        if language:
            params["language"] = language
        try:
            return self._request("GET", "/api/v1/tts/sentences", params=params)
        except CoreError:
            if q:
                try:
                    res = self.lexicon_search(q, limit=limit)
                    items = []
                    for row in res.get("items") or []:
                        headword = str(row.get("headword") or row.get("word") or "").strip()
                        definition = str(
                            row.get("definition") or row.get("gloss") or row.get("english") or ""
                        ).strip()
                        if headword:
                            items.append(
                                {
                                    "id": str(row.get("id") or headword),
                                    "text": headword,
                                    "translation": definition,
                                    "source": "lexicon",
                                    "language": row.get("source_language") or language or "zom",
                                }
                            )
                    return {"items": items, "count": len(items), "source": "lexicon_fallback"}
                except CoreError:
                    pass
            return {"items": [], "count": 0, "source": "unavailable"}


def overrides_from_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Map core ai-provider rows onto TTS provider override entries.

    Shared by the strict API endpoint (which must 502 when core is offline, not
    pretend "nothing to sync") and the best-effort startup sync.
    """
    by_id = {str(r.get("catalog_id") or "").strip().lower(): r for r in rows if isinstance(r, dict)}
    overrides: dict[str, dict[str, Any]] = {}
    for tts_provider, aliases in _CORE_PROVIDER_ALIASES.items():
        for alias in aliases:
            row = by_id.get(alias)
            if row is None:
                continue
            entry: dict[str, Any] = {}
            base_url = str(row.get("base_url") or "").strip().rstrip("/")
            if base_url:
                entry["base_url"] = base_url
            model = str(row.get("selected_model") or "").strip()
            if model:
                entry["model"] = model
            if "enabled" in row:
                entry["enabled"] = bool(row.get("enabled"))
            tier = str(row.get("tier") or "").strip()
            if tier:
                entry["tier"] = tier
            if entry:
                overrides[tts_provider] = entry
            break
    return overrides


def sync_provider_overrides(client: CoreClient | None = None) -> dict[str, dict[str, Any]]:
    """Fetch core's ai-provider rows once, map them onto the TTS providers.

    Best-effort: on any failure the caller keeps the env/defaults layer — core
    being down must never break synthesis. Returns ``{tts_provider: {base_url?,
    model?, enabled?, tier?}}`` containing only keys the admin surface sets.
    """
    client = client or CoreClient()
    try:
        payload = client.list_ai_providers()
    except (CoreError, OSError, ValueError):
        return {}
    return overrides_from_rows(payload.get("items") or [])
