"""Pure-NumPy Whisper log-Mel spectrogram feature extractor.

Derived from OpenAI Whisper (https://github.com/openai/whisper)
and faster-whisper (https://github.com/guillaumekln/faster-whisper),
both MIT licensed. Reimplemented in pure NumPy so no PyTorch,
torchaudio, or PyAV/FFmpeg is required. See THIRD_PARTY_LICENSES.md.

MIT License

Copyright (c) 2023 OpenAI

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np


SAMPLE_RATE = 16000
N_FFT = 400
HOP_LENGTH = 160
CHUNK_LENGTH = 30
N_SAMPLES = CHUNK_LENGTH * SAMPLE_RATE  # 480,000 samples
N_FRAMES = N_SAMPLES // HOP_LENGTH     # 3,000 frames


@lru_cache(maxsize=4)
def _mel_filterbank(n_mels: int = 80) -> np.ndarray:
    """Build a Slaney-normalized Mel filterbank matrix of shape (n_mels, N_FFT // 2 + 1)."""
    f_min = 0.0
    f_max = SAMPLE_RATE / 2.0
    n_freqs = N_FFT // 2 + 1

    # Slaney mel scale
    def hz_to_mel(freq: np.ndarray | float) -> np.ndarray | float:
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        min_log_mel = (min_log_hz - f_min) / f_sp
        logstep = np.log(6.4) / 27.0
        freq_arr = np.asarray(freq, dtype=np.float64)
        mels = (freq_arr - f_min) / f_sp
        mask = freq_arr >= min_log_hz
        mels = np.where(mask, min_log_mel + np.log(np.maximum(freq_arr, 1e-12) / min_log_hz) / logstep, mels)
        return mels

    def mel_to_hz(mels: np.ndarray) -> np.ndarray:
        f_sp = 200.0 / 3.0
        min_log_hz = 1000.0
        min_log_mel = (min_log_hz - f_min) / f_sp
        logstep = np.log(6.4) / 27.0
        freqs = f_min + f_sp * mels
        mask = mels >= min_log_mel
        freqs = np.where(mask, min_log_hz * np.exp(logstep * (mels - min_log_mel)), freqs)
        return freqs

    all_freqs = np.linspace(0.0, f_max, n_freqs, dtype=np.float64)
    m_min = float(hz_to_mel(f_min))
    m_max = float(hz_to_mel(f_max))
    m_pts = np.linspace(m_min, m_max, n_mels + 2, dtype=np.float64)
    f_pts = mel_to_hz(m_pts)

    f_diff = np.diff(f_pts)
    slopes = f_pts[np.newaxis, :] - all_freqs[:, np.newaxis]

    down_slopes = (-slopes[:, :-2]) / f_diff[:-1]
    up_slopes = slopes[:, 2:] / f_diff[1:]
    fb = np.maximum(0.0, np.minimum(down_slopes, up_slopes))

    # Slaney area normalization
    enorm = 2.0 / (f_pts[2 : n_mels + 2] - f_pts[:n_mels])
    fb *= enorm[np.newaxis, :]
    return fb.T.astype(np.float32)


@lru_cache(maxsize=2)
def _hann_window(n_fft: int = N_FFT) -> np.ndarray:
    """Periodic Hann window matching torch.hann_window(n_fft)."""
    return np.hanning(n_fft + 1)[:-1].astype(np.float32)


def log_mel_spectrogram(audio: np.ndarray, n_mels: int = 80) -> np.ndarray:
    """Compute Whisper log-Mel spectrogram of shape (n_mels, n_frames) from 16 kHz float32 audio."""
    if audio.ndim != 1:
        audio = audio.reshape(-1)
    audio = audio.astype(np.float32, copy=False)

    # Pad or trim to 30s (480,000 samples) for Whisper encoder
    if audio.shape[0] < N_SAMPLES:
        audio = np.pad(audio, (0, N_SAMPLES - audio.shape[0]))
    elif audio.shape[0] > N_SAMPLES:
        audio = audio[:N_SAMPLES]

    padded = np.pad(audio, (N_FFT // 2, N_FFT // 2), mode="reflect")
    # Frame the signal using strided view: (num_frames, N_FFT)
    num_frames = 1 + (padded.shape[0] - N_FFT) // HOP_LENGTH
    shape = (num_frames, N_FFT)
    strides = (padded.strides[0] * HOP_LENGTH, padded.strides[0])
    frames = np.lib.stride_tricks.as_strided(padded, shape=shape, strides=strides)

    windowed = frames * _hann_window(N_FFT)
    stft = np.fft.rfft(windowed, axis=1)  # (num_frames, 201)
    # Drop last frame to match Whisper's 3000 frames
    magnitudes = (np.abs(stft[:-1]) ** 2).T.astype(np.float32)  # (201, 3000)

    mel_spec = _mel_filterbank(n_mels) @ magnitudes
    log_spec = np.log10(np.maximum(mel_spec, 1e-10))
    log_spec = np.maximum(log_spec, log_spec.max() - 8.0)
    log_spec = (log_spec + 4.0) / 4.0
    return log_spec.astype(np.float32, copy=False)
