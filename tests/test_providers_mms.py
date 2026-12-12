"""MMS provider: registration, model-id normalization, and the SynthesisResult contract.

The runtime (torch/transformers) is optional; these tests stub it so the
contract is verified without the heavy backend installed.
"""

from __future__ import annotations

import math
from contextlib import contextmanager
from pathlib import Path

import pytest

from zolai_tts.inference.base import ProviderError, SynthesisResult, provider_meta
from zolai_tts.providers import mms as mms_mod
from zolai_tts.providers.mms import MMSProvider, _normalize_model_id


def test_mms_is_registered_as_local_model_provider() -> None:
    meta = provider_meta("mms")
    assert meta["voice_kind"] == "model"
    assert meta["hosted"] is False


def test_normalize_model_id_accepts_aliases_and_raw_ids() -> None:
    # Every accepted Zolai/Tedim language spelling resolves to the Tedim MMS model.
    for alias in ("ctd", "tedim", "ted", "zolai", "zomi", "zo", "pau", "zom"):
        assert _normalize_model_id(alias) == "facebook/mms-tts-ctd", alias
    # Raw model IDs pass through unchanged.
    assert _normalize_model_id("facebook/mms-tts-ctd") == "facebook/mms-tts-ctd"


class _FakeWave:
    """Minimal tensor stand-in: 2-dim batch of one sine wave."""

    def __init__(self, samples: int = 8000) -> None:
        self._samples = samples

    def dim(self) -> int:
        return 2

    def __getitem__(self, idx: int) -> _FakeTensor:
        return _FakeTensor(self._samples)

    @property
    def shape(self):
        return (1, self._samples)


class _FakeTensor:
    def __init__(self, samples: int) -> None:
        self._samples = samples
        self.shape = (samples,)

    def detach(self) -> _FakeTensor:
        return self

    def cpu(self) -> _FakeTensor:
        return self

    def numpy(self):
        import numpy as np

        return np.array([0.5 * math.sin(i / 50.0) for i in range(self._samples)], dtype=np.float32)


class _FakeOutputs:
    def __init__(self, samples: int) -> None:
        self.waveform = _FakeWave(samples)


class _FakeTorch:
    @staticmethod
    def no_grad():
        @contextmanager
        def _ctx():
            yield

        return _ctx()

    @staticmethod
    def tensor(*a, **k):  # pragma: no cover - not used by the provider path
        raise AssertionError("unused")


def _install_fake_runtime(monkeypatch: pytest.MonkeyPatch, samples: int = 8000) -> None:
    class _Tok:
        def __call__(self, text, return_tensors=None):
            return {"input_ids": object()}

    class _Model:
        device = "cpu"

        def __call__(self, **inputs):
            return _FakeOutputs(samples)

    monkeypatch.setattr(
        mms_mod,
        "_require_mms_runtime",
        lambda: (_FakeTorch, (lambda *a, **k: None, lambda *a, **k: None)),
    )
    # The fake torch counts as an available in-process runtime, so synthesize()
    # must not divert to the dedicated-venv subprocess path.
    monkeypatch.setattr(mms_mod, "_mms_available_in_current_python", lambda: True)
    provider_state = {}

    def _fake_get_model(self, model_id):
        provider_state["model_id"] = model_id
        return _Tok(), _Model(), 16000

    monkeypatch.setattr(MMSProvider, "_get_model", _fake_get_model)


def test_synthesize_returns_contract_shaped_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("numpy")  # the fake runtime's _write_wav needs numpy
    _install_fake_runtime(monkeypatch)
    provider = MMSProvider()
    out = tmp_path / "mms.wav"

    result = provider.synthesize("Ka ram hi.", "ctd", out)

    assert isinstance(result, SynthesisResult)
    assert result.provider == "mms"
    assert result.out_path == out
    assert result.voice == "facebook/mms-tts-ctd"
    assert result.duration_seconds == pytest.approx(0.5, abs=0.01)  # 8000 samples @ 16kHz
    assert result.metadata["format"] == "wav"
    assert result.metadata["model"] == "facebook/mms-tts-ctd"
    assert result.metadata["sample_rate"] == 16000
    assert out.exists() and out.stat().st_size > 44


def test_synthesize_rejects_empty_text(tmp_path: Path) -> None:
    provider = MMSProvider()
    with pytest.raises(ProviderError):
        provider.synthesize("   ", "ctd", tmp_path / "x.wav")
