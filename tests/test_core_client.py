"""zolai-core client tests: auth header, status, sync, failure handling.

Transport is faked at ``urllib.request.urlopen`` — no socket, no server. The
contract under test: keys ride the X-API-Key header, 401/403 raise
CoreAuthError, offline core degrades (never raises) in status/sync, and key
material never appears in reprs or messages.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from zolai_tts import secrets
from zolai_tts.core_client import CoreAuthError, CoreClient, CoreError, sync_provider_overrides


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._payload


@pytest.fixture(autouse=True)
def _clean_secrets():
    secrets.clear()
    yield
    secrets.clear()


@pytest.fixture()
def calls() -> list:
    return []


def _fake_urlopen(calls, payload, error=None):
    def opener(request, timeout=None):  # noqa: ANN001
        calls.append(request)
        if error is not None:
            raise error
        return FakeResponse(payload)

    return opener


class TestAuthHeader:
    def test_session_key_sent_as_header(self, calls, monkeypatch):
        secrets.set_secret("ZOLAI_API_KEY", "zk-member-secret")
        monkeypatch.setattr(
            urllib.request, "urlopen", _fake_urlopen(calls, {"count": 0, "voices": []})
        )
        client = CoreClient(base_url="http://core.test")
        client.list_voices()
        assert calls[0].get_header("X-api-key") == "zk-member-secret"
        assert calls[0].full_url == "http://core.test/api/v1/tts/voices"

    def test_env_key_used_when_session_missing(self, calls, monkeypatch):
        monkeypatch.setenv("ZOLAI_API_KEY", "zk-env-secret")
        monkeypatch.setattr(
            urllib.request, "urlopen", _fake_urlopen(calls, {"count": 0, "voices": []})
        )
        CoreClient(base_url="http://core.test").list_voices()
        assert calls[0].get_header("X-api-key") == "zk-env-secret"

    def test_health_never_sends_key(self, calls, monkeypatch):
        secrets.set_secret("ZOLAI_API_KEY", "zk-secret")
        monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(calls, {"status": "ok"}))
        CoreClient(base_url="http://core.test").health()
        assert calls[0].get_header("X-api-key") is None

    def test_401_raises_auth_error_without_leaking_key(self, calls, monkeypatch):
        secrets.set_secret("ZOLAI_API_KEY", "zk-secret-value")
        error = urllib.error.HTTPError(
            "http://core.test/api/v1/tts/voices", 401, "Unauthorized", {}, None
        )
        monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(calls, {}, error=error))
        with pytest.raises(CoreAuthError) as exc:
            CoreClient(base_url="http://core.test").list_voices()
        assert "ZOLAI_API_KEY" in str(exc.value)
        assert "zk-secret-value" not in str(exc.value)

    def test_repr_masks_key(self, monkeypatch):
        secrets.set_secret("ZOLAI_API_KEY", "zk-secret-value")
        assert "zk-secret-value" not in repr(CoreClient(base_url="http://core.test"))


class TestStatus:
    def test_offline_status_degrades(self, monkeypatch):
        def opener(request, timeout=None):  # noqa: ANN001
            raise urllib.error.URLError("connection refused")

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        status = CoreClient(base_url="http://core.test").status()
        assert status["reachable"] is False
        assert "connection refused" in status["health_error"]
        assert status["registry"]["ok"] is False

    def test_full_status_reports_counts(self, calls, monkeypatch):
        secrets.set_secret("ZOLAI_API_KEY", "zk")

        def opener(request, timeout=None):  # noqa: ANN001
            calls.append(request)
            path = request.full_url
            if path.endswith("/health"):
                return FakeResponse({"status": "healthy", "version": "1.2.3"})
            if path.endswith("/api/v1/tts/voices"):
                return FakeResponse({"count": 2, "voices": []})
            return FakeResponse({"items": [{"catalog_id": "openrouter"}], "count": 1})

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        status = CoreClient(base_url="http://core.test").status()
        assert status["reachable"] is True
        assert status["health"]["version"] == "1.2.3"
        assert status["registry"] == {"ok": True, "count": 2, "error": None}
        assert status["providers"]["ok"] is True

    def test_missing_key_skips_authorized_probes(self, calls, monkeypatch):
        def opener(request, timeout=None):  # noqa: ANN001
            calls.append(request)
            return FakeResponse({"status": "healthy"})

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        status = CoreClient(base_url="http://core.test").status()
        assert status["key_present"] is False
        assert status["registry"]["error"] == "ZOLAI_API_KEY not set"
        # only /health was requested
        assert len(calls) == 1


class TestProviderSync:
    def _rows(self):
        return {
            "items": [
                {
                    "catalog_id": "google-gemini",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta",
                    "selected_model": "gemini-2.5-flash-preview-tts",
                    "tier": "standard",
                    "enabled": True,
                },
                {
                    "catalog_id": "openrouter",
                    "base_url": "https://openrouter.ai/api/v1",
                    "selected_model": "fish-audio/s2.1-pro-free:free",
                    "tier": "free",
                    "enabled": True,
                },
                {"catalog_id": "pcore-brain", "base_url": "", "selected_model": "",
                 "enabled": True},
            ],
            "count": 3,
        }

    def test_sync_maps_core_rows_to_tts_providers(self, calls, monkeypatch):
        monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(calls, self._rows()))
        overrides = sync_provider_overrides(CoreClient(base_url="http://core.test"))
        assert overrides["gemini"]["model"] == "gemini-2.5-flash-preview-tts"
        assert overrides["openrouter"]["base_url"] == "https://openrouter.ai/api/v1"
        assert "piper" not in overrides and "mms" not in overrides  # local providers stay out

    def test_sync_empty_on_offline_core(self, monkeypatch):
        def opener(request, timeout=None):  # noqa: ANN001
            raise urllib.error.URLError("nope")

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        with pytest.raises(CoreError):
            sync_provider_overrides(CoreClient(base_url="http://core.test"))

    def test_provider_config_lookup(self, calls, monkeypatch):
        monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen(calls, self._rows()))
        client = CoreClient(base_url="http://core.test")
        cfg = client.provider_config("gemini")
        assert cfg["tier"] == "standard"
        assert cfg["enabled"] is True
        assert client.provider_config("piper") is None  # local providers never core-managed
