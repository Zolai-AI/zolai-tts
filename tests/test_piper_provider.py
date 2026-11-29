import json
import wave
from pathlib import Path

import pytest

from zolai_tts.inference.base import VoiceNotFoundError
from zolai_tts.providers.piper import PiperProvider


def _fake_voice(voices_dir: Path, name: str = "en_GB-alan-medium") -> Path:
    voices_dir.mkdir(parents=True, exist_ok=True)
    onnx = voices_dir / f"{name}.onnx"
    onnx.write_bytes(b"fake-onnx")
    (voices_dir / f"{name}.onnx.json").write_text("{}", encoding="utf-8")
    return onnx


def test_resolve_voice_accepts_existing_path(tmp_path: Path) -> None:
    voice = _fake_voice(tmp_path)
    assert PiperProvider._resolve_voice(str(voice)) == voice


def test_resolve_voice_finds_bare_filename_in_voices_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voices_dir = tmp_path / "voices"
    voice = _fake_voice(voices_dir)
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)

    assert PiperProvider._resolve_voice("en_GB-alan-medium.onnx") == voice


def test_resolve_voice_finds_name_without_extension(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voices_dir = tmp_path / "voices"
    voice = _fake_voice(voices_dir)
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)

    assert PiperProvider._resolve_voice("en_GB-alan-medium") == voice


def test_resolve_voice_missing_reports_searched_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voices_dir = tmp_path / "voices"
    voices_dir.mkdir()
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)

    with pytest.raises(VoiceNotFoundError, match="Piper voice model not found") as exc_info:
        PiperProvider._resolve_voice("missing.onnx")
    msg = str(exc_info.value)
    assert "missing.onnx" in msg
    assert str(voices_dir) in msg


def test_synthesize_resolves_bare_voice_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voices_dir = tmp_path / "voices"
    voice = _fake_voice(voices_dir)
    out = tmp_path / "out.wav"
    loaded: list[str] = []

    class _FakeModel:
        def synthesize_wav(self, text: str, wav_file: wave.Wave_write) -> None:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(22050)
            wav_file.writeframes(b"\x00\x00" * 10)

    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)
    provider = PiperProvider(load_voice=lambda v: loaded.append(v) or _FakeModel())
    result = provider.synthesize("hello", "en_GB-alan-medium.onnx", out)

    assert loaded == [str(voice)]
    assert result.voice == "en_GB-alan-medium.onnx"
    assert out.exists()


# --- English-voice IPA bridge -------------------------------------------------


class _RecordingModel:
    def __init__(self) -> None:
        self.texts: list[str] = []

    def synthesize_wav(self, text: str, wav_file: wave.Wave_write) -> None:
        self.texts.append(text)
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(22050)
        wav_file.writeframes(b"\x00\x00" * 10)


def _en_voice(voices_dir: Path, id_map: dict | None = None) -> Path:
    voices_dir.mkdir(parents=True, exist_ok=True)
    onnx = voices_dir / "en_US-lessac-medium.onnx"
    onnx.write_bytes(b"fake-onnx")
    meta = {"espeak": {"voice": "en-us"}}
    if id_map:
        meta["phoneme_id_map"] = id_map
    (voices_dir / "en_US-lessac-medium.onnx.json").write_text(json.dumps(meta))
    return onnx


def test_bridge_auto_applies_for_zolai_text_on_english_voice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voices_dir = tmp_path / "voices"
    _en_voice(voices_dir)
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)
    model = _RecordingModel()
    provider = PiperProvider(language="ted", load_voice=lambda v: model)
    result = provider.synthesize(
        "Amaute khempeuh in ne-in a kham uh hi.", "en_US-lessac-medium", tmp_path / "o.wav"
    )

    assert model.texts == [
        "[[amaʊte]] [[kʰempeuh]] [[ʔin]] [[ne in]] [[a]] [[kʰam]] [[ʔuh]] [[hi]]."
    ]
    assert result.metadata["bridge"] == "ipa"
    assert result.metadata["bridge_words"]["uh"] == "ʔuh"


def test_bridge_off_for_english_language(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    voices_dir = tmp_path / "voices"
    _en_voice(voices_dir)
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)
    model = _RecordingModel()
    provider = PiperProvider(language="en", load_voice=lambda v: model)
    provider.synthesize("Hello there.", "en_US-lessac-medium", tmp_path / "o.wav")
    assert model.texts == ["Hello there."]


def test_bridge_off_flag_skips_conversion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    voices_dir = tmp_path / "voices"
    _en_voice(voices_dir)
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)
    model = _RecordingModel()
    provider = PiperProvider(language="ted", bridge_mode="off", load_voice=lambda v: model)
    provider.synthesize("Kei hi.", "en_US-lessac-medium", tmp_path / "o.wav")
    assert model.texts == ["Kei hi."]


def test_bridge_uses_voice_id_map_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    voices_dir = tmp_path / "voices"
    _en_voice(voices_dir, id_map={c: [1] for c in "abdefhijklmnoprstuvwz "})  # no ʰ
    monkeypatch.setattr("zolai_tts.providers.piper.piper_voices_dir", lambda: voices_dir)
    model = _RecordingModel()
    provider = PiperProvider(language="ted", load_voice=lambda v: model)
    result = provider.synthesize("khua hi.", "en_US-lessac-medium", tmp_path / "o.wav")
    assert model.texts == ["[[khua]] [[hi]]."]
    assert result.metadata["bridge_unsupported"] == ["ʰ"]


def test_bridge_invalid_mode_rejected() -> None:
    with pytest.raises(ValueError, match="bridge_mode"):
        PiperProvider(bridge_mode="magic")
    with pytest.raises(ValueError, match="tone"):
        PiperProvider(tone="magic")
