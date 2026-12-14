"""Stage 1 unit tests for config, Silero VAD, and CTranslate2 STT engine."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from hydra_voice.audio.vad import SileroVAD
from hydra_voice.config import AppConfig, load_config, save_config
from hydra_voice.stt.engine import (
    CTranslate2WhisperEngine,
    ModelDownloadError,
    download_ct2_model,
    get_model_dir,
)
from hydra_voice.stt.features import log_mel_spectrogram


def test_config_roundtrip(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.json"
    cfg = AppConfig(
        hotkey="F8",
        model_size="small",
        language="en",
        personal_dictionary=["HydraVoice", "Siddharth"],
        snippets={"my email": "test@example.com"},
        save_history=False,
    )
    save_config(cfg, cfg_file)
    loaded = load_config(cfg_file)
    assert loaded.hotkey == "F8"
    assert loaded.model_size == "small"
    assert loaded.language == "en"
    assert loaded.personal_dictionary == ["HydraVoice", "Siddharth"]
    assert loaded.snippets == {"my email": "test@example.com"}
    assert loaded.save_history is False


def test_config_default_save_history_is_false(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "nonexistent.json")
    assert cfg.save_history is False


def test_vad_trims_pure_silence() -> None:
    vad = SileroVAD()
    silence = np.zeros(16000 * 2, dtype=np.float32)
    trimmed = vad.trim_silence(silence, sample_rate=16000)
    assert trimmed.size == 0


def test_vad_rejects_wrong_sample_rate() -> None:
    vad = SileroVAD()
    with pytest.raises(ValueError, match="16000"):
        vad.get_speech_segments(np.zeros(1600, dtype=np.float32), sample_rate=8000)


def test_log_mel_shape() -> None:
    audio = np.random.randn(16000 * 5).astype(np.float32) * 0.01
    mel = log_mel_spectrogram(audio, n_mels=80)
    assert mel.shape == (80, 3000)
    assert mel.dtype == np.float32


def test_model_dir_and_invalid_model() -> None:
    assert get_model_dir("small").name == "faster-whisper-small"
    with pytest.raises(ValueError, match="Unsupported model"):
        download_ct2_model("nonexistent-model")


def test_download_error_when_offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import hydra_voice.stt.engine as engine_mod

    def fail_download(*args: object, **kwargs: object) -> object:
        raise OSError("Simulated offline state")

    monkeypatch.setattr(engine_mod, "snapshot_download", fail_download)
    engine = CTranslate2WhisperEngine(model_size="small", models_dir=tmp_path)
    with pytest.raises(ModelDownloadError, match="Check your internet connection"):
        engine.load()
