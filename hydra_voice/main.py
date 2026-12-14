"""Hydra Voice entry point (minimal walking skeleton)."""

from __future__ import annotations

import argparse
import sys
import threading
import time
import tkinter as tk
from typing import Optional

from hydra_voice.audio.recorder import SAMPLE_RATE, AudioDeviceError, AudioRecorder
from hydra_voice.audio.vad import SileroVAD
from hydra_voice.config import AppConfig, load_config, save_config
from hydra_voice.stt.engine import (
    AVAILABLE_MODELS,
    CTranslate2WhisperEngine,
    ModelDownloadError,
    is_model_cached,
)
from hydra_voice.system.hotkeys import HotkeyConfigError, HotkeyListener
from hydra_voice.system.paste import ElevatedWindowError, PasteError, paste_text
from hydra_voice.system.single_instance import SingleInstanceGuard
from hydra_voice.text.llm_cleanup import OllamaCleaner
from hydra_voice.text.rules import clean_text_rules
from hydra_voice.ui.button import FloatingButton, enable_dpi_awareness
from hydra_voice.ui.settings import FirstRunWizard, SettingsWindow
from hydra_voice.ui.tray import TrayIcon


class HydraVoiceApp:
    """Coordinates audio capture, VAD, STT, rule cleanup, paste, and UI."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._model_ready = False
        self._busy = False
        self._record_started_at = 0.0
        self._shutting_down = False

        self._root = tk.Tk()
        self._root.withdraw()

        self._button = FloatingButton(
            self._root,
            x=config.button_x,
            y=config.button_y,
            on_click=self._on_toggle_triggered,
            on_position_change=self._on_position_changed,
            on_open_settings=self._open_settings,
            on_quit=self.shutdown,
        )
        self._button.post_state("loading")

        self._recorder = AudioRecorder(
            device=config.mic_device,
            level_callback=self._button.post_level,
            error_callback=self._on_stream_error,
        )
        self._vad: Optional[SileroVAD] = None
        self._engine = CTranslate2WhisperEngine(model_size=config.model_size)
        self._llm_cleaner = OllamaCleaner(
            model=config.ollama_model,
            base_url=config.ollama_url,
        )

        self._hotkey_listener: Optional[HotkeyListener] = None
        self._tray: Optional[TrayIcon] = None
        self._settings_win: Optional[SettingsWindow] = None
        self._first_run_win: Optional[FirstRunWizard] = None
        self._monitor_thread: Optional[threading.Thread] = None

    def start(self) -> None:
        """Load models in background, start hotkeys, and enter UI event loop."""
        try:
            self._hotkey_listener = HotkeyListener(
                hotkey=self.config.hotkey,
                push_to_talk=self.config.push_to_talk,
                swallow_hotkey=self.config.swallow_hotkey,
                on_toggle=self._on_toggle_triggered,
                on_ptt_start=self._on_ptt_start,
                on_ptt_stop=self._on_ptt_stop,
            )
            self._hotkey_listener.start()
        except (HotkeyConfigError, RuntimeError) as exc:
            self._set_error(str(exc))

        self._tray = TrayIcon(
            on_toggle_recording=lambda: self._button.post_call(self._on_toggle_triggered),
            on_open_settings=lambda: self._button.post_call(self._open_settings),
            on_toggle_pause=lambda: self._button.post_call(self._toggle_pause_hotkey),
            on_quit=lambda: self._button.post_call(self.shutdown),
        )
        self._tray.start()

        if not self.config.first_run_completed or not is_model_cached(self.config.model_size):
            self._first_run_win = FirstRunWizard(
                self._root,
                self.config,
                on_complete=lambda: threading.Thread(
                    target=self._load_models_bg, name="HydraModelLoader", daemon=True
                ).start(),
            )
        else:
            threading.Thread(
                target=self._load_models_bg, name="HydraModelLoader", daemon=True
            ).start()
        self._monitor_thread = threading.Thread(
            target=self._recording_watchdog, name="HydraRecWatchdog", daemon=True
        )
        self._monitor_thread.start()

        try:
            self._root.mainloop()
        except KeyboardInterrupt:
            self.shutdown()

    def _load_models_bg(self) -> None:
        def _progress(done: int, total: int) -> None:
            if done == 0:
                print(f"[Hydra Voice] Downloading Whisper model '{self.config.model_size}'...", flush=True)
            elif done >= total:
                print(f"[Hydra Voice] Model '{self.config.model_size}' ready.", flush=True)

        try:
            self._vad = SileroVAD()
            self._engine.load(progress_callback=_progress, warmup=True)
            with self._lock:
                self._model_ready = True
            self._button.post_state("idle")
            mode = "push-to-talk" if self.config.push_to_talk else "toggle"
            print(
                f"[Hydra Voice] Ready. Hotkey={self.config.hotkey} ({mode}), "
                f"model={self.config.model_size}, language={self.config.language}",
                flush=True,
            )
        except ModelDownloadError as exc:
            msg = f"Offline or download failed: {exc}"
            print(f"[Hydra Voice] ERROR: {msg}", file=sys.stderr, flush=True)
            self._set_error(msg)
        except Exception as exc:
            msg = f"Failed to initialize STT/VAD: {exc}"
            print(f"[Hydra Voice] ERROR: {msg}", file=sys.stderr, flush=True)
            self._set_error(msg)

    def _set_error(self, message: str) -> None:
        self._button.post_state("error", message)

    def _on_position_changed(self, x: int, y: int) -> None:
        self.config.button_x = x
        self.config.button_y = y
        try:
            save_config(self.config)
        except OSError:
            pass

    def _on_stream_error(self, message: str) -> None:
        if self._recorder.is_recording:
            self._recorder.stop()
        self._set_error(message)

    def _recording_watchdog(self) -> None:
        while not self._shutting_down:
            time.sleep(0.25)
            if not self._recorder.is_recording:
                continue
            elapsed = time.monotonic() - self._record_started_at
            if not self._recorder.is_stream_active():
                self._recorder.stop()
                self._set_error("Microphone disconnected during recording.")
                continue
            if elapsed >= self.config.max_recording_seconds:
                print(
                    f"[Hydra Voice] Max recording duration ({self.config.max_recording_seconds}s) reached; stopping.",
                    flush=True,
                )
                self._stop_and_process()

    def _on_toggle_triggered(self) -> None:
        if self._recorder.is_recording:
            self._stop_and_process()
        else:
            self._start_recording()

    def _on_ptt_start(self) -> None:
        if not self._recorder.is_recording:
            self._start_recording()

    def _on_ptt_stop(self) -> None:
        if self._recorder.is_recording:
            self._stop_and_process()

    def _open_settings(self) -> None:
        if self._settings_win is not None and self._settings_win.is_open:
            self._settings_win.focus()
            return
        self._settings_win = SettingsWindow(
            self._root,
            self.config,
            on_save=self._apply_config,
        )

    def _apply_config(self, new_config: AppConfig) -> None:
        old_model = self.config.model_size
        self.config = new_config
        self._recorder.set_device(new_config.mic_device)
        self._llm_cleaner = OllamaCleaner(
            model=new_config.ollama_model,
            base_url=new_config.ollama_url,
        )
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.update_config(
                    hotkey=new_config.hotkey,
                    push_to_talk=new_config.push_to_talk,
                    swallow_hotkey=new_config.swallow_hotkey,
                )
            except HotkeyConfigError as exc:
                self._set_error(str(exc))

        if new_config.model_size != old_model:
            with self._lock:
                self._model_ready = False
            self._engine = CTranslate2WhisperEngine(model_size=new_config.model_size)
            self._button.post_state("loading")
            threading.Thread(
                target=self._load_models_bg, name="HydraModelLoader", daemon=True
            ).start()

    def _toggle_pause_hotkey(self) -> None:
        if self._hotkey_listener is None:
            return
        if self._hotkey_listener.is_paused:
            self._hotkey_listener.resume()
            if self._tray is not None:
                self._tray.set_paused(False)
            print("[Hydra Voice] Hotkey resumed.", flush=True)
        else:
            self._hotkey_listener.pause()
            if self._tray is not None:
                self._tray.set_paused(True)
            print("[Hydra Voice] Hotkey paused.", flush=True)

    def _start_recording(self) -> None:
        with self._lock:
            if not self._model_ready or self._busy or self._recorder.is_recording:
                return
        try:
            self._recorder.start()
            self._record_started_at = time.monotonic()
            self._button.post_state("listening")
            if self._tray is not None:
                self._tray.set_listening(True)
        except AudioDeviceError as exc:
            self._set_error(str(exc))

    def _stop_and_process(self) -> None:
        if not self._recorder.is_recording:
            return
        stop_t0 = time.perf_counter()
        audio = self._recorder.stop()
        if self._tray is not None:
            self._tray.set_listening(False)
        duration_s = len(audio) / SAMPLE_RATE

        if duration_s < self.config.min_recording_seconds:
            self._button.post_state("idle")
            return

        with self._lock:
            if self._busy:
                return
            self._busy = True

        self._button.post_state("processing")
        threading.Thread(
            target=self._process_audio,
            args=(audio, duration_s, stop_t0),
            name="HydraPipeline",
            daemon=True,
        ).start()

    def _process_audio(self, audio, record_s: float, stop_t0: float) -> None:
        try:
            assert self._vad is not None
            t_vad = time.perf_counter()
            trimmed = self._vad.trim_silence(audio, sample_rate=SAMPLE_RATE)
            vad_ms = (time.perf_counter() - t_vad) * 1000.0

            if trimmed.size == 0:
                self._button.post_state("idle")
                return

            initial_prompt = ", ".join(
                w.strip() for w in self.config.personal_dictionary if w.strip()
            )
            t_stt = time.perf_counter()
            res = self._engine.transcribe(
                trimmed,
                language=self.config.language,
                initial_prompt=initial_prompt,
            )
            stt_s = time.perf_counter() - t_stt

            t_rules = time.perf_counter()
            cleaned = clean_text_rules(res.text, snippets=self.config.snippets)
            if cleaned and self.config.llm_cleanup_enabled:
                cleaned = self._llm_cleaner.clean(
                    cleaned, dictionary=self.config.personal_dictionary
                )
            rules_ms = (time.perf_counter() - t_rules) * 1000.0

            if not cleaned:
                self._button.post_state("idle")
                return

            if self.config.save_history:
                print(f"[History] ({res.language}) {cleaned}", flush=True)

            t_paste = time.perf_counter()
            paste_text(
                cleaned,
                paste_method=self.config.paste_method,
                use_shift_insert=self.config.use_shift_insert,
            )
            paste_ms = (time.perf_counter() - t_paste) * 1000.0
            stop_to_paste_s = time.perf_counter() - stop_t0

            if self.config.timing_log:
                t = res.timings
                detail = (
                    f" (feat={t.feature_ms:.1f}ms enc={t.encoder_ms:.1f}ms dec={t.decoder_ms:.1f}ms)"
                    if t is not None
                    else ""
                )
                print(
                    f"[Timing] record={record_s:.2f}s | vad={vad_ms:.1f}ms | "
                    f"stt={stt_s:.2f}s{detail} | rules={rules_ms:.1f}ms | "
                    f"paste={paste_ms:.1f}ms | stop_to_paste={stop_to_paste_s:.2f}s",
                    flush=True,
                )

            self._button.post_state("idle")
        except (ElevatedWindowError, PasteError, AudioDeviceError) as exc:
            print(f"[Hydra Voice] ERROR: {exc}", file=sys.stderr, flush=True)
            self._set_error(str(exc))
        except Exception as exc:
            msg = f"Transcription error: {exc}"
            print(f"[Hydra Voice] ERROR: {msg}", file=sys.stderr, flush=True)
            self._set_error(msg)
        finally:
            with self._lock:
                self._busy = False

    def shutdown(self) -> None:
        """Cleanly unhook hotkeys, remove tray icon, stop audio, and close UI."""
        if self._shutting_down:
            return
        self._shutting_down = True
        if self._hotkey_listener is not None:
            self._hotkey_listener.stop()
        if self._tray is not None:
            self._tray.stop()
        if self._recorder.is_recording:
            self._recorder.stop()
        self._button.destroy()
        try:
            self._root.quit()
        except tk.TclError:
            pass


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Hydra Voice — offline voice keyboard.")
    parser.add_argument("--hotkey", help="Override hotkey (e.g. 'Ctrl+Alt+Space', 'F9')")
    parser.add_argument("--ptt", action="store_true", help="Enable push-to-talk mode")
    parser.add_argument("--timing", action="store_true", help="Print per-dictation timing breakdown")
    parser.add_argument("--model", choices=AVAILABLE_MODELS, help="Override Whisper model size")
    parser.add_argument("--language", help="Override language ('auto', 'en', 'hi', etc.)")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    enable_dpi_awareness()

    guard = SingleInstanceGuard()
    if not guard.acquire():
        print("Hydra Voice is already running.", file=sys.stderr)
        sys.exit(1)

    try:
        cfg = load_config()
        if args.hotkey:
            cfg.hotkey = args.hotkey
        if args.ptt:
            cfg.push_to_talk = True
        if args.timing:
            cfg.timing_log = True
        if args.model:
            cfg.model_size = args.model
        if args.language:
            cfg.language = args.language

        app = HydraVoiceApp(cfg)
        app.start()
    finally:
        guard.release()


if __name__ == "__main__":
    main()
