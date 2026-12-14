"""Swappable Speech-to-Text engine interface and CTranslate2 Whisper implementation."""

from __future__ import annotations

import os
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional

import ctranslate2
import huggingface_hub.constants
import numpy as np
from huggingface_hub import snapshot_download
from tokenizers import Tokenizer

# Disable Xet CAS client so downloads use standard HTTPS reliably on Windows
huggingface_hub.constants.HF_HUB_DISABLE_XET = True

from hydra_voice.config import get_models_dir
from hydra_voice.stt.features import N_FRAMES, N_SAMPLES, log_mel_spectrogram


MODEL_REPOS: Dict[str, str] = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
}

AVAILABLE_MODELS: List[str] = list(MODEL_REPOS.keys())


class ModelDownloadError(RuntimeError):
    """Raised when a model cannot be downloaded (e.g., offline or network error)."""


@dataclass(frozen=True)
class TranscriptionTimings:
    """Detailed timing breakdown (in milliseconds) for a transcription call."""

    feature_ms: float = 0.0
    encoder_ms: float = 0.0
    decoder_ms: float = 0.0
    total_ms: float = 0.0


@dataclass(frozen=True)
class TranscriptionResult:
    """Structured output returned by an STTEngine."""

    text: str
    language: Optional[str] = None
    timings: Optional[TranscriptionTimings] = None


class STTEngine(ABC):
    """Abstract interface for speech-to-text backends."""

    @abstractmethod
    def load(self) -> None:
        """Load the model into memory."""

    @abstractmethod
    def transcribe(
        self,
        audio: np.ndarray,
        language: str = "auto",
        initial_prompt: str = "",
    ) -> TranscriptionResult:
        """Transcribe 16 kHz mono float32 audio into text."""

    @abstractmethod
    def is_loaded(self) -> bool:
        """Return True if the model is loaded and ready."""


def get_physical_core_count() -> int:
    """Return physical CPU core count on Windows, falling back to os.cpu_count()."""
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["wmic", "cpu", "get", "NumberOfCores", "/value"],
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in out.splitlines():
                if line.startswith("NumberOfCores="):
                    val = int(line.split("=", 1)[1].strip())
                    if val > 0:
                        return val
        except Exception:
            pass
    return max(1, os.cpu_count() or 4)


def get_model_dir(model_size: str, models_dir: Optional[Path] = None) -> Path:
    """Return the local directory for a CTranslate2 Whisper model."""
    base = models_dir or get_models_dir()
    return base / f"faster-whisper-{model_size}"


def is_model_cached(model_size: str, models_dir: Optional[Path] = None) -> bool:
    """Return True if the CTranslate2 model directory contains model.bin and tokenizer.json."""
    target = get_model_dir(model_size, models_dir=models_dir)
    return (target / "model.bin").is_file() and (target / "tokenizer.json").is_file()


def download_ct2_model(
    model_size: str,
    models_dir: Optional[Path] = None,
    progress_callback: Optional[Callable[[int, int], None]] = None,
) -> Path:
    """Download a Systran CTranslate2 Whisper model from Hugging Face."""
    if model_size not in MODEL_REPOS:
        raise ValueError(
            f"Unsupported model '{model_size}'. Choose from: {', '.join(AVAILABLE_MODELS)}"
        )

    target = get_model_dir(model_size, models_dir=models_dir)
    if is_model_cached(model_size, models_dir=models_dir):
        if progress_callback is not None:
            progress_callback(1, 1)
        return target

    target.mkdir(parents=True, exist_ok=True)
    repo_id = MODEL_REPOS[model_size]
    if progress_callback is not None:
        progress_callback(0, 1)
    try:
        snapshot_download(
            repo_id=repo_id,
            local_dir=str(target),
            allow_patterns=[
                "config.json",
                "model.bin",
                "tokenizer.json",
                "vocabulary.*",
                "preprocessor_config.json",
            ],
        )
        if progress_callback is not None:
            progress_callback(1, 1)
        return target
    except Exception as exc:
        raise ModelDownloadError(
            f"Failed to download model '{model_size}'. Check your internet connection and retry.\nDetails: {exc}"
        ) from exc


def _select_device_and_compute() -> tuple[str, str]:
    """Use CUDA float16 if available, otherwise CPU int8."""
    try:
        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
    except Exception:
        pass
    return "cpu", "int8"


class CTranslate2WhisperEngine(STTEngine):
    """Offline STT engine backed by CTranslate2 (MIT) with int8 CPU / auto CUDA."""

    def __init__(
        self,
        model_size: str = "base",
        models_dir: Optional[Path] = None,
        cpu_threads: Optional[int] = None,
        inter_threads: int = 1,
        beam_size: int = 1,
    ) -> None:
        self.model_size = model_size
        self.models_dir = models_dir or get_models_dir()
        self.cpu_threads = cpu_threads or get_physical_core_count()
        self.inter_threads = inter_threads
        self.beam_size = beam_size
        self._model: Optional[ctranslate2.models.Whisper] = None
        self._tokenizer: Optional[Tokenizer] = None
        self.device, self.compute_type = _select_device_and_compute()

    def is_loaded(self) -> bool:
        """Return True if the CTranslate2 model and tokenizer are loaded."""
        return self._model is not None and self._tokenizer is not None

    def _warmup(self) -> None:
        """Run one dummy encode+generate pass so thread pools and caches are warm."""
        assert self._model is not None and self._tokenizer is not None
        dummy_mel = np.zeros((1, 80, N_FRAMES), dtype=np.float32)
        features = ctranslate2.StorageView.from_array(dummy_mel)
        enc = self._model.encode(features)
        prompt = self._build_prompt("en", "")
        self._model.generate(enc, [prompt], beam_size=1, max_length=4)

    def load(
        self,
        progress_callback: Optional[Callable[[int, int], None]] = None,
        warmup: bool = True,
    ) -> None:
        """Ensure the model is downloaded, load it into memory, and warm up."""
        model_dir = download_ct2_model(
            self.model_size,
            models_dir=self.models_dir,
            progress_callback=progress_callback,
        )
        self._model = ctranslate2.models.Whisper(
            str(model_dir),
            device=self.device,
            compute_type=self.compute_type,
            intra_threads=self.cpu_threads,
            inter_threads=self.inter_threads,
        )
        self._tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        if warmup:
            self._warmup()

    def _token_id(self, token: str) -> int:
        assert self._tokenizer is not None
        tid = self._tokenizer.token_to_id(token)
        if tid is None:
            raise ValueError(f"Token '{token}' not found in tokenizer")
        return tid

    def _build_prompt(self, language_code: str, initial_prompt: str) -> List[int]:
        assert self._tokenizer is not None
        prompt: List[int] = []
        if initial_prompt.strip():
            prompt.append(self._token_id("<|startofprev|>"))
            prompt.extend(self._tokenizer.encode(initial_prompt.strip(), add_special_tokens=False).ids)

        prompt.append(self._token_id("<|startoftranscript|>"))
        prompt.append(self._token_id(f"<|{language_code}|>"))
        prompt.append(self._token_id("<|transcribe|>"))
        prompt.append(self._token_id("<|notimestamps|>"))
        return prompt

    def _transcribe_chunk(
        self,
        chunk_audio: np.ndarray,
        language: str,
        initial_prompt: str,
    ) -> tuple[str, str, float, float, float]:
        assert self._model is not None and self._tokenizer is not None

        t0 = time.perf_counter()
        mel = log_mel_spectrogram(chunk_audio, n_mels=80)
        features = ctranslate2.StorageView.from_array(mel[np.newaxis, :, :])
        feature_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        encoder_output = self._model.encode(features)
        encoder_ms = (time.perf_counter() - t1) * 1000.0

        t2 = time.perf_counter()
        lang = language.lower().strip()
        if not lang or lang == "auto":
            detected = self._model.detect_language(encoder_output)
            lang_token = detected[0][0][0]  # e.g. "<|en|>"
            lang = lang_token.strip("<|>")

        prompt = self._build_prompt(lang, initial_prompt)
        results = self._model.generate(
            encoder_output,
            [prompt],
            beam_size=self.beam_size,
            max_length=448,
        )
        token_ids = results[0].sequences_ids[0]
        text = self._tokenizer.decode(token_ids, skip_special_tokens=True).strip()
        decoder_ms = (time.perf_counter() - t2) * 1000.0
        return text, lang, feature_ms, encoder_ms, decoder_ms

    def transcribe(
        self,
        audio: np.ndarray,
        language: str = "auto",
        initial_prompt: str = "",
    ) -> TranscriptionResult:
        """Transcribe 16 kHz mono float32 audio using CTranslate2 Whisper."""
        if not self.is_loaded():
            self.load()

        if audio.size == 0:
            return TranscriptionResult(text="", language=None, timings=TranscriptionTimings())

        if audio.ndim != 1:
            audio = audio.reshape(-1)
        audio = audio.astype(np.float32, copy=False)

        total_t0 = time.perf_counter()
        feat_ms = 0.0
        enc_ms = 0.0
        dec_ms = 0.0
        texts: List[str] = []
        detected_lang: Optional[str] = None

        for start in range(0, len(audio), N_SAMPLES):
            chunk = audio[start : start + N_SAMPLES]
            if chunk.size == 0:
                continue
            chunk_text, chunk_lang, f_ms, e_ms, d_ms = self._transcribe_chunk(
                chunk,
                language=detected_lang or language,
                initial_prompt=initial_prompt,
            )
            feat_ms += f_ms
            enc_ms += e_ms
            dec_ms += d_ms
            if detected_lang is None:
                detected_lang = chunk_lang
            if chunk_text:
                texts.append(chunk_text)

        total_ms = (time.perf_counter() - total_t0) * 1000.0
        return TranscriptionResult(
            text=" ".join(texts).strip(),
            language=detected_lang,
            timings=TranscriptionTimings(
                feature_ms=feat_ms,
                encoder_ms=enc_ms,
                decoder_ms=dec_ms,
                total_ms=total_ms,
            ),
        )
