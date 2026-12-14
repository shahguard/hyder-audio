"""Microphone audio capture at 16 kHz mono with live RMS level metering."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Callable, List, Optional

import numpy as np
import sounddevice as sd


SAMPLE_RATE = 16000
CHANNELS = 1
BLOCK_SIZE = 512  # 32 ms frames at 16 kHz, matches Silero VAD window


class AudioDeviceError(RuntimeError):
    """Raised when no usable microphone is found or audio capture fails."""


@dataclass(frozen=True)
class AudioDeviceInfo:
    """Metadata for an available audio input device."""

    index: int
    name: str
    max_input_channels: int
    default_samplerate: float


def list_input_devices() -> List[AudioDeviceInfo]:
    """Return all available audio input devices."""
    devices: List[AudioDeviceInfo] = []
    try:
        raw_devices = sd.query_devices()
    except Exception as exc:
        raise AudioDeviceError(f"Failed to query audio devices: {exc}") from exc

    for idx, dev in enumerate(raw_devices):
        if int(dev.get("max_input_channels", 0)) > 0:
            devices.append(
                AudioDeviceInfo(
                    index=idx,
                    name=str(dev.get("name", f"Device {idx}")),
                    max_input_channels=int(dev["max_input_channels"]),
                    default_samplerate=float(dev.get("default_samplerate", SAMPLE_RATE)),
                )
            )
    return devices


def get_default_input_device_index() -> Optional[int]:
    """Return the system default input device index, or None if unavailable."""
    try:
        default_in, _ = sd.default.device
        if default_in is not None and int(default_in) >= 0:
            return int(default_in)
    except Exception:
        pass
    devices = list_input_devices()
    return devices[0].index if devices else None


class AudioRecorder:
    """Records 16 kHz mono float32 audio from a microphone."""

    def __init__(
        self,
        device: Optional[int] = None,
        sample_rate: int = SAMPLE_RATE,
        level_callback: Optional[Callable[[float], None]] = None,
        error_callback: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._device = device
        self._sample_rate = sample_rate
        self._level_callback = level_callback
        self._error_callback = error_callback
        self._chunks: List[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream: Optional[sd.InputStream] = None
        self._recording = False

    @property
    def is_recording(self) -> bool:
        """Whether the recorder is currently capturing audio."""
        return self._recording

    def is_stream_active(self) -> bool:
        """Return True if the underlying PortAudio stream is still active."""
        stream = self._stream
        if not self._recording or stream is None:
            return False
        try:
            return bool(stream.active)
        except Exception:
            return False

    def set_device(self, device: Optional[int]) -> None:
        """Update the target input device index (None for system default)."""
        self._device = device

    def _on_audio(
        self,
        indata: np.ndarray,
        frames: int,
        time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        del frames, time_info
        if status and getattr(status, "input_overflow", False) is False and str(status):
            if self._error_callback is not None and not self.is_stream_active():
                try:
                    self._error_callback("Microphone disconnected or audio stream interrupted.")
                except Exception:
                    pass
        mono = indata[:, 0].copy()
        with self._lock:
            self._chunks.append(mono)

        if self._level_callback is not None:
            rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
            # Scale RMS into [0.0, 1.0] for UI meter responsiveness
            normalized = min(1.0, rms * 8.0)
            try:
                self._level_callback(normalized)
            except Exception:
                pass

    def start(self) -> None:
        """Start capturing audio from the configured microphone."""
        if self._recording:
            return

        target_device = self._device if self._device is not None else get_default_input_device_index()
        if target_device is None:
            raise AudioDeviceError(
                "No microphone detected. Connect a microphone and select it in Settings."
            )

        with self._lock:
            self._chunks.clear()

        try:
            self._stream = sd.InputStream(
                device=target_device,
                samplerate=self._sample_rate,
                channels=CHANNELS,
                dtype="float32",
                blocksize=BLOCK_SIZE,
                callback=self._on_audio,
            )
            self._stream.start()
            self._recording = True
        except Exception as exc:
            self._stream = None
            self._recording = False
            raise AudioDeviceError(
                f"Could not open microphone (device {target_device}): {exc}"
            ) from exc

    def stop(self) -> np.ndarray:
        """Stop capturing and return the recorded 16 kHz mono float32 audio."""
        if not self._recording:
            return np.zeros(0, dtype=np.float32)

        stream = self._stream
        self._stream = None
        self._recording = False
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if self._level_callback is not None:
            try:
                self._level_callback(0.0)
            except Exception:
                pass

        with self._lock:
            if not self._chunks:
                return np.zeros(0, dtype=np.float32)
            audio = np.concatenate(self._chunks).astype(np.float32, copy=False)
            self._chunks.clear()
            return audio
