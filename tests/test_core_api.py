"""Server tests for the zolai-core integration surface.

/api/core/* proxies the core client; /api/registry/* writes the shared store.
Core is faked at urllib level; the registry is exercised against a real throw-
away SQLite file. The contract under test: offline core → 502, missing store →
503, unregistered voice → 422, and no key material ever leaves the process.
"""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.error
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from zolai_tts import registry
from zolai_tts.server import create_app


class FakeResponse:
    def __init__(self, payload: dict):
        self._payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._payload


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "shared.db"
    sqlite3.connect(db).close()
    registry.ensure_tables(db)
    monkeypatch.setenv("ZOLAI_DB_PATH", str(db))
    app = create_app()
    return TestClient(app)


@pytest.fixture()
def offline(monkeypatch: pytest.MonkeyPatch):
    def opener(request, timeout=None):  # noqa: ANN001
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", opener)


class TestCoreStatus:
    def test_status_reports_offline_and_local_registry(self, client, offline):
        body = client.get("/api/core/status").json()
        assert body["ok"] is True
        assert body["core"]["reachable"] is False
        assert "connection refused" in body["core"]["health_error"]
        assert body["registry"]["ok"] is True
        assert body["registry"]["voices"]["total"] == 0
        assert "ZOLAI_API_KEY" not in json.dumps(body)
        assert "hunter2" not in json.dumps(body)

    def test_status_lists_local_path(self, client, offline):
        body = client.get("/api/core/status").json()
        assert body["registry"]["path"].endswith("shared.db")

    def test_status_reports_overrides(self, client, offline, monkeypatch):
        from zolai_tts.ai_sdk.config import apply_core_overrides

        apply_core_overrides({"openrouter": {"model": "x:free"}})
        body = client.get("/api/core/status").json()
        assert body["overrides"] == {"openrouter": {"model": "x:free"}}
        apply_core_overrides({})


class TestCoreProxies:
    def test_voices_offline_is_502(self, client, offline):
        res = client.get("/api/core/voices")
        assert res.status_code == 502
        assert "unreachable" in res.json()["error"]

    def test_generations_offline_is_502(self, client, offline):
        assert client.get("/api/core/generations").status_code == 502

    def test_providers_offline_is_502(self, client, offline):
        assert client.get("/api/core/providers").status_code == 502

    def test_voices_online_passthrough(self, client, monkeypatch):
        payload = {"count": 1, "voices": [{"voice_key": "v1", "publishable": False}]}

        def opener(request, timeout=None):  # noqa: ANN001
            return FakeResponse(payload)

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        body = client.get("/api/core/voices").json()
        assert body["ok"] is True
        assert body["voices"][0]["voice_key"] == "v1"

    def test_voice_detail_404_passes_through(self, client, monkeypatch):
        def opener(request, timeout=None):  # noqa: ANN001
            raise urllib.error.HTTPError(request.full_url, 404, "missing", {}, None)

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        res = client.get("/api/core/voices/ghost")
        assert res.status_code == 404

    def test_providers_joins_tts_list(self, client, monkeypatch):
        rows = {
            "items": [
                {
                    "catalog_id": "openrouter",
                    "base_url": "https://openrouter.ai/api/v1",
                    "selected_model": "fish-audio/s2.1-pro-free:free",
                    "tier": "free",
                    "enabled": True,
                },
            ],
            "count": 1,
        }

        def opener(request, timeout=None):  # noqa: ANN001
            return FakeResponse(rows)

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        body = client.get("/api/core/providers").json()
        assert body["ok"] is True
        assert body["count"] == 4  # all TTS providers listed
        orow = next(p for p in body["providers"] if p["provider"] == "openrouter")
        assert orow["core_managed"] is True
        assert orow["selected_model"] == "fish-audio/s2.1-pro-free:free"
        piper = next(p for p in body["providers"] if p["provider"] == "piper")
        assert piper["core_managed"] is False

    def test_sync_installs_overrides(self, client, monkeypatch):
        rows = {
            "items": [
                {
                    "catalog_id": "openrouter",
                    "base_url": "https://openrouter.ai/api/v1",
                    "selected_model": "fish-audio/s2.1-pro-free:free",
                    "tier": "free",
                    "enabled": True,
                },
            ],
            "count": 1,
        }

        def opener(request, timeout=None):  # noqa: ANN001
            return FakeResponse(rows)

        monkeypatch.setattr(urllib.request, "urlopen", opener)
        body = client.post("/api/core/sync").json()
        assert body["ok"] is True
        assert body["overrides"]["openrouter"]["model"] == "fish-audio/s2.1-pro-free:free"

        from zolai_tts.ai_sdk.config import resolve_audio_config

        cfg = resolve_audio_config(provider="openrouter")
        assert cfg.model == "fish-audio/s2.1-pro-free:free"

        # cleanup module cache
        from zolai_tts.ai_sdk.config import apply_core_overrides

        apply_core_overrides({})

    def test_sync_offline_is_502(self, client, offline):
        assert client.post("/api/core/sync").status_code == 502


class TestCoreSettings:
    def test_base_url_persisted_and_used(self, client):
        res = client.post("/api/core/settings", json={"base_url": "http://core.local:9/"})
        assert res.status_code == 200
        assert res.json()["changed"] == ["base_url"]

        seen: list[str] = []

        class Boom(OSError):
            pass

        def opener(request, timeout=None):  # noqa: ANN001
            seen.append(request.full_url)
            raise urllib.error.URLError("refused")

        import urllib.request as ur

        original = ur.urlopen
        ur.urlopen = opener
        try:
            client.get("/api/core/status")
        finally:
            ur.urlopen = original
        assert seen and seen[0].startswith("http://core.local:9/health")
        # trailing slash was stripped
        assert "9//health" not in seen[0]

    def test_bad_base_url_rejected(self, client):
        res = client.post("/api/core/settings", json={"base_url": "core.local"})
        assert res.status_code == 400
        assert "http" in res.json()["error"]

    def test_api_key_goes_to_session_only(self, client):

        from zolai_tts import secrets

        res = client.post("/api/core/settings", json={"api_key": "zk-session-secret"})
        assert res.status_code == 200
        assert secrets.get_secret("ZOLAI_API_KEY") == "zk-session-secret"
        body = client.get("/api/core/status").json()
        assert "zk-session-secret" not in json.dumps(body)
        # never written to the studio DB
        repo = client.app.state.studio.repo
        stored = repo.get_setting("core", {}) or {}
        assert "api_key" not in stored and "zk-session-secret" not in json.dumps(stored)
        secrets.clear()


class TestRegistryEndpoints:
    def test_register_voice(self, client):
        res = client.post(
            "/api/registry/voices",
            json={
                "voice_key": "tedim-1",
                "provider": "openrouter",
                "provider_voice_id": "heygen-1",
                "style_default": "narration",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["ok"] is True
        assert body["voice"]["legal_status"] == "unverified"

        import os

        env_db = Path(os.environ["ZOLAI_DB_PATH"])
        conn = sqlite3.connect(env_db)
        rows = conn.execute("SELECT voice_key FROM tts_voices").fetchall()
        conn.close()
        assert rows == [("tedim-1",)]

    def test_generations_require_registered_voice(self, client):
        res = client.post(
            "/api/registry/generations",
            json={
                "voice_key": "ghost",
                "batch_id": "b1",
                "model": "m",
                "items": [{"sha256": "aa"}],
            },
        )
        assert res.status_code == 422
        assert "not registered" in res.json()["error"]

    def test_generations_happy_path(self, client):
        client.post(
            "/api/registry/voices",
            json={"voice_key": "v", "provider": "piper", "provider_voice_id": "p"},
        )
        res = client.post(
            "/api/registry/generations",
            json={
                "voice_key": "v",
                "batch_id": "b9",
                "model": "heygen/heygen-voice-1-turbo:free",
                "items": [{"id": "i1", "sha256": "aa"}, {"id": "i2", "sha256": "bb"}],
                "manifest_path": "manifests/b9.json",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["inserted"] == 2

        env_db = Path(os.environ["ZOLAI_DB_PATH"])
        conn = sqlite3.connect(env_db)
        count = conn.execute("SELECT count(*) FROM tts_generations").fetchone()[0]
        audit = conn.execute(
            "SELECT count(*) FROM data_audit_log WHERE table_name = 'tts_generations'"
        ).fetchone()[0]
        conn.close()
        assert count == 2
        assert audit == 2

    def test_items_required(self, client):
        res = client.post(
            "/api/registry/generations",
            json={"voice_key": "v", "batch_id": "b", "model": "m", "items": []},
        )
        assert res.status_code == 400

    def test_no_store_is_503(self, tmp_path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.delenv("ZOLAI_DB_PATH", raising=False)
        monkeypatch.setenv("ZOLAI_TTS_DB_URL", f"sqlite:///{tmp_path}/nowhere-x.db")
        app = create_app()
        probe = TestClient(app)
        res = probe.post(
            "/api/registry/voices",
            json={"voice_key": "v", "provider": "piper", "provider_voice_id": "p"},
        )
        assert res.status_code == 503


class TestMetaCoreSection:
    def test_meta_reports_core_block(self, client, offline):
        body = client.get("/api/meta").json()
        core = body["core"]
        assert core["base_url"] is None or core["base_url"].startswith(("http://", "https://"))
        assert core["synced"] in (True, False)
        assert core["overrides"] == {}
