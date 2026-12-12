"""Playground backend: ephemeral preview + style presets (no dataset writes)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from zolai_tts.server import MAX_TEXT, create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("ZOLAI_TTS_STORE_DIR", str(tmp_path / "store"))
    return TestClient(create_app())


class FakeEngine:
    """Writes a tiny WAV so preview/playback paths have real bytes."""

    name = "piper"

    def __init__(self, calls: list[dict[str, Any]] | None = None) -> None:
        self.calls = calls if calls is not None else []

    def synthesize(self, text: str, voice: str, out_path: Path, **kwargs: Any) -> Any:
        import wave

        self.calls.append({"text": text, "voice": voice, "params": kwargs})
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 8000)

        return SimpleNamespace(
            provider="piper",
            voice=str(voice),
            duration_seconds=0.5,
            metadata={"runtime": "fake", "synthesis_seconds": 0.01},
        )


@pytest.fixture()
def fake_engine(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    import zolai_tts.server as server_module

    monkeypatch.setattr(
        server_module, "get_provider", lambda name, **options: FakeEngine(calls)
    )
    return calls


def _preview(client: TestClient, **overrides: Any) -> dict[str, Any]:
    payload = {
        "text": "Lungdam ka thawn khempe ahi hi.",
        "provider": "piper",
        "voice": "/voices/ted_medium.onnx",
        "language": "ted",
    }
    payload.update(overrides)
    response = client.post("/api/preview", json=payload)
    return {"status": response.status_code, **response.json()}


class TestStylesEndpoint:
    def test_per_provider_presets_and_capabilities(self, client: TestClient) -> None:
        data = client.get("/api/styles?provider=piper").json()
        assert data["ok"] is True
        assert {item["id"] for item in data["presets"]} >= {"neutral", "warm", "calm"}
        assert "length_scale" in data["capabilities"]["params"]

    def test_all_providers_when_omitted(self, client: TestClient) -> None:
        data = client.get("/api/styles").json()
        assert set(data["providers"]) >= {"piper", "gemini", "mms", "openrouter"}

    def test_unknown_provider_is_404(self, client: TestClient) -> None:
        assert client.get("/api/styles?provider=nope").status_code == 404

    def test_mms_has_no_runtime_knobs(self, client: TestClient) -> None:
        data = client.get("/api/styles?provider=mms").json()
        assert data["capabilities"]["params"] == {}
        assert data["capabilities"]["text_transform"] is True


class TestPreviewEndpoint:
    def test_wav_is_served_and_no_run_recorded(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        result = _preview(client)
        assert result["status"] == 200, result
        assert result["cached"] is False
        audio = client.get(result["audio_url"])
        assert audio.status_code == 200
        assert audio.headers["content-type"] == "audio/wav"
        assert len(audio.content) > 44
        # Ephemeral: the runs table and usage ledger stay empty.
        assert client.get("/api/runs").json()["runs"] == []
        usage = client.get("/api/usage?days=1").json()
        assert usage["totals"]["calls"] == 0

    def test_same_line_and_style_is_cached(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        first = _preview(client)
        second = _preview(client)
        assert second["cached"] is True
        assert second["preview_id"] == first["preview_id"]
        assert len(fake_engine) == 1  # only the first call synthesized

    def test_style_change_re_synthesizes(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        _preview(client)
        changed = _preview(client, style="warm")
        assert changed["cached"] is False
        assert len(fake_engine) == 2

    def test_piper_params_are_forwarded(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        result = _preview(client, style="warm", params={"length_scale": 0.9})
        assert result["status"] == 200
        # Explicit override wins over the preset value.
        assert fake_engine[-1]["voice"] == "/voices/ted_medium.onnx"
        assert result["params"]["length_scale"] == 0.9

    def test_unknown_param_is_dropped(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        result = _preview(client, params={"nonsense": 42})
        assert "nonsense" not in result["params"]

    def test_missing_voice_is_rejected(self, client: TestClient) -> None:
        result = _preview(client, voice="")
        assert result["status"] == 200
        assert result["ok"] is False

    def test_empty_text_rejected(self, client: TestClient) -> None:
        assert _preview(client, text="   ")["ok"] is False

    def test_long_text_rejected(self, client: TestClient) -> None:
        result = _preview(client, text="a" * (MAX_TEXT + 1))
        assert result["status"] == 422

    def test_provider_error_is_502_without_run(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import zolai_tts.server as server_module

        def boom(name: str, **options: Any) -> Any:
            raise RuntimeError("engine exploded")

        monkeypatch.setattr(server_module, "get_provider", boom)
        result = _preview(client)
        assert result["status"] == 502
        assert client.get("/api/runs").json()["runs"] == []

    def test_hosted_provider_without_key_is_rejected(self, client: TestClient) -> None:
        result = _preview(client, provider="gemini", voice="Kore", language="en")
        assert result["ok"] is False
        assert "API key" in result.get("error", "") or "key" in result.get("error", "").lower()


class TestPreviewServing:
    def test_bad_token_rejected(self, client: TestClient) -> None:
        assert client.get("/api/preview/not-a-token").status_code in (400, 404, 422)

    def test_traversal_blocked(self, client: TestClient) -> None:
        response = client.get("/api/preview/" + "0" * 32, params={"ext": "../../etc/passwd"})
        assert response.status_code in (400, 404, 422)

    def test_clear_cache_removes_files(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        result = _preview(client)
        assert result["status"] == 200
        cleared = client.delete("/api/preview?max_age_seconds=0")
        assert cleared.json()["deleted"] >= 1
        # After clearing, the same line synthesizes again.
        again = _preview(client)
        assert again["cached"] is False


class TestPreviewIsContentAddressed:
    def test_different_text_different_token(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        a = _preview(client, text="Aeng thu tam thlan.")
        b = _preview(client, text="Khop thiam.")
        assert a["preview_id"] != b["preview_id"]

    def test_bridge_respell_changes_token(
        self, client: TestClient, fake_engine: list[dict[str, Any]]
    ) -> None:
        a = _preview(client, provider="mms", voice="eng", bridge="off")
        b = _preview(client, provider="mms", voice="eng", bridge="respell")
        assert a["preview_id"] != b["preview_id"]
        # The respelled variant actually sent transformed text.
        assert json.dumps(fake_engine[-1]["text"]) != json.dumps(fake_engine[-2]["text"])
