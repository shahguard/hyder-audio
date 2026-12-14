"""Voice Activity Detection (VAD) interface and Silero VAD ONNX wrapper."""

from __future__ import annotations

import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import numpy as np
import onnxruntime as ort


SAMPLE_RATE = 16000
WINDOW_SIZE = 512   # 32 ms at 16 kHz
CONTEXT_SIZE = 64   # Silero VAD v5/v6 context window for 16 kHz


@dataclass(frozen=True)
class SpeechSegment:
    """Sample-index bounds [start, end) of detected speech."""

    start: int
    end: int


class VADInterface(ABC):
    """Abstract interface for Voice Activity Detection."""

    @abstractmethod
    def get_speech_segments(
        self, audio: np.ndarray, sample_rate: int = SAMPLE_RATE
    ) -> List[SpeechSegment]:
        """Return detected speech segments in sample indices."""

    @abstractmethod
    def trim_silence(
        self, audio: np.ndarray, sample_rate: int = SAMPLE_RATE
    ) -> np.ndarray:
        """Return audio with non-speech silence trimmed."""


def _default_vad_model_path() -> Path:
    """Resolve the bundled silero_vad.onnx path in source or PyInstaller builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "hydra_voice" / "assets" / "silero_vad.onnx"
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent.parent / "assets" / "silero_vad.onnx"


class SileroVAD(VADInterface):
    """Silero VAD (v6.3 ONNX) running via ONNX Runtime on CPU."""

    def __init__(
        self,
        model_path: Optional[Path] = None,
        threshold: float = 0.45,
        min_speech_ms: int = 150,
        min_silence_ms: int = 300,
        padding_ms: int = 120,
    ) -> None:
        self._model_path = model_path or _default_vad_model_path()
        if not self._model_path.exists():
            raise FileNotFoundError(
                f"Silero VAD model not found at {self._model_path}"
            )
        self._threshold = threshold
        self._min_speech_samples = int(min_speech_ms * SAMPLE_RATE / 1000)
        self._min_silence_samples = int(min_silence_ms * SAMPLE_RATE / 1000)
        self._padding_samples = int(padding_ms * SAMPLE_RATE / 1000)

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(self._model_path),
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )

    def _chunk_probabilities(self, audio: np.ndarray) -> List[float]:
        """Compute per-512-sample speech probability across 16 kHz audio."""
        if audio.ndim != 1:
            audio = audio.reshape(-1)
        audio = audio.astype(np.float32, copy=False)

        state = np.zeros((2, 1, 128), dtype=np.float32)
        context = np.zeros((1, CONTEXT_SIZE), dtype=np.float32)
        sr = np.array(SAMPLE_RATE, dtype=np.int64)

        probs: List[float] = []
        num_samples = len(audio)
        for start in range(0, num_samples, WINDOW_SIZE):
            chunk = audio[start : start + WINDOW_SIZE]
            if len(chunk) < WINDOW_SIZE:
                chunk = np.pad(chunk, (0, WINDOW_SIZE - len(chunk)))
            x = np.concatenate([context, chunk.reshape(1, WINDOW_SIZE)], axis=1)
            out, state = self._session.run(
                None,
                {"input": x, "state": state, "sr": sr},
            )
            probs.append(float(out[0, 0]))
            context = x[:, -CONTEXT_SIZE:]
        return probs

    def get_speech_segments(
        self, audio: np.ndarray, sample_rate: int = SAMPLE_RATE
    ) -> List[SpeechSegment]:
        """Detect speech segments [start, end) in 16 kHz mono audio."""
        if sample_rate != SAMPLE_RATE:
            raise ValueError(f"SileroVAD requires {SAMPLE_RATE} Hz audio, got {sample_rate}")
        if audio.size == 0:
            return []

        probs = self._chunk_probabilities(audio)
        neg_threshold = max(0.1, self._threshold - 0.15)
        triggered = False
        temp_end = 0
        raw_segments: List[SpeechSegment] = []
        current_start = 0

        for idx, prob in enumerate(probs):
            sample_pos = idx * WINDOW_SIZE
            if prob >= self._threshold and temp_end:
                temp_end = 0

            if prob >= self._threshold and not triggered:
                triggered = True
                current_start = sample_pos
                continue

            if triggered and prob < neg_threshold:
                if temp_end == 0:
                    temp_end = sample_pos
                if (sample_pos - temp_end) >= self._min_silence_samples:
                    if (temp_end - current_start) >= self._min_speech_samples:
                        raw_segments.append(SpeechSegment(current_start, temp_end))
                    triggered = False
                    temp_end = 0

        if triggered:
            end_pos = min(len(audio), len(probs) * WINDOW_SIZE)
            if (end_pos - current_start) >= self._min_speech_samples:
                raw_segments.append(SpeechSegment(current_start, end_pos))

        if not raw_segments:
            return []

        # Apply padding and merge overlapping segments
        padded: List[SpeechSegment] = []
        total = len(audio)
        for seg in raw_segments:
            s = max(0, seg.start - self._padding_samples)
            e = min(total, seg.end + self._padding_samples)
            if padded and s <= padded[-1].end:
                padded[-1] = SpeechSegment(padded[-1].start, max(padded[-1].end, e))
            else:
                padded.append(SpeechSegment(s, e))
        return padded

    def trim_silence(
        self, audio: np.ndarray, sample_rate: int = SAMPLE_RATE
    ) -> np.ndarray:
        """Concatenate detected speech segments, returning empty array if no speech."""
        segments = self.get_speech_segments(audio, sample_rate=sample_rate)
        if not segments:
            return np.zeros(0, dtype=np.float32)
        parts = [audio[seg.start : seg.end] for seg in segments]
        return np.concatenate(parts).astype(np.float32, copy=False)
