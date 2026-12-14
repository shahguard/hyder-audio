"""CLI tool to benchmark Hydra Voice STT on a local WAV file.

Usage:
    python tools/bench_clip.py path/to/clip.wav --model base --language auto
"""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

import numpy as np

# Ensure repo root is on sys.path when invoked as a script
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hydra_voice.audio.vad import SAMPLE_RATE, SileroVAD
from hydra_voice.stt.engine import AVAILABLE_MODELS, CTranslate2WhisperEngine


def load_wav_16k_mono(path: Path) -> np.ndarray:
    """Load a PCM WAV file and return 16 kHz mono float32 audio."""
    with wave.open(str(path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        rate = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    if sampwidth == 2:
        audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 4:
        audio = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth * 8}-bit")

    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)

    if rate != SAMPLE_RATE and audio.size > 0:
        new_len = int(round(len(audio) * SAMPLE_RATE / rate))
        x_old = np.linspace(0.0, 1.0, len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)

    return audio.astype(np.float32, copy=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Hydra Voice STT on a WAV file.")
    parser.add_argument("wav_path", type=Path, help="Path to input WAV file")
    parser.add_argument("--model", default="base", choices=AVAILABLE_MODELS, help="Whisper model size")
    parser.add_argument("--language", default="auto", help="Language code (auto, en, hi, etc.)")
    parser.add_argument("--beam-size", type=int, default=1, help="Beam size (default: 1)")
    parser.add_argument("--no-vad", action="store_true", help="Disable Silero VAD silence trimming")
    args = parser.parse_args()

    audio = load_wav_16k_mono(args.wav_path)
    duration_s = len(audio) / SAMPLE_RATE

    vad_ms = 0.0
    if not args.no_vad:
        vad = SileroVAD()
        t_vad = time.perf_counter()
        audio = vad.trim_silence(audio)
        vad_ms = (time.perf_counter() - t_vad) * 1000.0

    engine = CTranslate2WhisperEngine(model_size=args.model, beam_size=args.beam_size)
    t_load = time.perf_counter()
    engine.load(warmup=True)
    load_s = time.perf_counter() - t_load

    result = engine.transcribe(audio, language=args.language)
    t = result.timings

    print(f"File:       {args.wav_path} ({duration_s:.2f}s -> {len(audio)/SAMPLE_RATE:.2f}s after VAD)")
    print(f"Model:      {args.model} ({engine.device}, {engine.compute_type}, beam={engine.beam_size}, threads={engine.cpu_threads})")
    print(f"Language:   {result.language}")
    print(f"Load+Warm:  {load_s:.2f}s")
    print(f"VAD:        {vad_ms:.1f} ms")
    if t is not None:
        print(f"Features:   {t.feature_ms:.1f} ms")
        print(f"Encoder:    {t.encoder_ms:.1f} ms")
        print(f"Decoder:    {t.decoder_ms:.1f} ms")
        print(f"Total STT:  {t.total_ms/1000.0:.2f}s")
    print(f"Transcript: {result.text}")


if __name__ == "__main__":
    main()
