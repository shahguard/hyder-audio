"""Settings window and first-run onboarding wizard (tkinter / ttk)."""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable, Dict, List, Optional

from hydra_voice.audio.recorder import AudioDeviceError, AudioDeviceInfo, AudioRecorder, list_input_devices
from hydra_voice.config import AppConfig, save_config
from hydra_voice.stt.engine import AVAILABLE_MODELS, ModelDownloadError, download_ct2_model, is_model_cached
from hydra_voice.system.hotkeys import HotkeyConfigError, parse_hotkey
from hydra_voice.system.startup import set_start_with_windows
from hydra_voice.text.llm_cleanup import is_ollama_available


def parse_dictionary_text(raw: str) -> List[str]:
    """Parse newline/comma-separated personal dictionary entries."""
    items: List[str] = []
    for line in raw.splitlines():
        for part in line.split(","):
            term = part.strip()
            if term and term not in items:
                items.append(term)
    return items


def format_dictionary_text(items: List[str]) -> str:
    """Format personal dictionary entries one per line."""
    return "\n".join(items)


def parse_snippets_text(raw: str) -> Dict[str, str]:
    """Parse 'trigger => expansion' lines into a snippets dictionary."""
    snippets: Dict[str, str] = {}
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or "=>" not in stripped:
            continue
        trigger, expansion = stripped.split("=>", 1)
        trig = trigger.strip()
        exp = expansion.strip().replace("\\n", "\n")
        if trig:
            snippets[trig] = exp
    return snippets


def format_snippets_text(snippets: Dict[str, str]) -> str:
    """Format snippets dictionary as 'trigger => expansion' lines."""
    lines = []
    for trig, exp in snippets.items():
        escaped = exp.replace("\n", "\\n")
        lines.append(f"{trig} => {escaped}")
    return "\n".join(lines)


class SettingsWindow:
    """Configuration editor window for Hydra Voice."""

    def __init__(
        self,
        root: tk.Tk,
        config: AppConfig,
        on_save: Callable[[AppConfig], None],
    ) -> None:
        self._root = root
        self._config = config
        self._on_save = on_save
        self._devices: List[AudioDeviceInfo] = []

        self._win = tk.Toplevel(root)
        self._win.title("Hydra Voice — Settings")
        self._win.geometry("540x640")
        self._win.minsize(480, 560)
        self._win.protocol("WM_DELETE_WINDOW", self.close)

        self._build_ui()
        self._win.lift()
        self._win.focus_force()

    def focus(self) -> None:
        """Bring an already-open settings window to the foreground."""
        self._win.deiconify()
        self._win.lift()
        self._win.focus_force()

    def close(self) -> None:
        """Destroy the settings window."""
        try:
            self._win.destroy()
        except tk.TclError:
            pass

    @property
    def is_open(self) -> bool:
        try:
            return bool(self._win.winfo_exists())
        except tk.TclError:
            return False

    def _build_ui(self) -> None:
        container = ttk.Frame(self._win, padding=14)
        container.pack(fill="both", expand=True)

        notebook = ttk.Notebook(container)
        notebook.pack(fill="both", expand=True)

        general_tab = ttk.Frame(notebook, padding=10)
        dict_tab = ttk.Frame(notebook, padding=10)
        notebook.add(general_tab, text="General & Audio")
        notebook.add(dict_tab, text="Dictionary & Snippets")

        # --- General & Audio tab ---
        row = 0
        ttk.Label(general_tab, text="Global Hotkey:").grid(row=row, column=0, sticky="w", pady=4)
        self._hotkey_var = tk.StringVar(value=self._config.hotkey)
        ttk.Entry(general_tab, textvariable=self._hotkey_var, width=24).grid(
            row=row, column=1, sticky="ew", pady=4
        )

        row += 1
        self._ptt_var = tk.BooleanVar(value=self._config.push_to_talk)
        ttk.Checkbutton(
            general_tab, text="Push-to-talk (hold to record, release to transcribe)", variable=self._ptt_var
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)

        row += 1
        self._swallow_var = tk.BooleanVar(value=self._config.swallow_hotkey)
        ttk.Checkbutton(
            general_tab, text="Swallow hotkey (don't pass to active app)", variable=self._swallow_var
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)

        row += 1
        ttk.Label(general_tab, text="Whisper Model:").grid(row=row, column=0, sticky="w", pady=4)
        self._model_var = tk.StringVar(value=self._config.model_size)
        ttk.Combobox(
            general_tab,
            textvariable=self._model_var,
            values=AVAILABLE_MODELS,
            state="readonly",
            width=22,
        ).grid(row=row, column=1, sticky="ew", pady=4)

        row += 1
        ttk.Label(general_tab, text="Language:").grid(row=row, column=0, sticky="w", pady=4)
        self._lang_var = tk.StringVar(value=self._config.language)
        ttk.Combobox(
            general_tab,
            textvariable=self._lang_var,
            values=["auto", "en", "hi"],
            width=22,
        ).grid(row=row, column=1, sticky="ew", pady=4)

        row += 1
        ttk.Label(general_tab, text="Microphone:").grid(row=row, column=0, sticky="w", pady=4)
        mic_labels = ["System Default"]
        selected_mic_label = "System Default"
        try:
            self._devices = list_input_devices()
            for dev in self._devices:
                lbl = f"[{dev.index}] {dev.name}"
                mic_labels.append(lbl)
                if self._config.mic_device == dev.index:
                    selected_mic_label = lbl
        except AudioDeviceError:
            self._devices = []
        self._mic_var = tk.StringVar(value=selected_mic_label)
        ttk.Combobox(
            general_tab,
            textvariable=self._mic_var,
            values=mic_labels,
            state="readonly",
            width=32,
        ).grid(row=row, column=1, sticky="ew", pady=4)

        row += 1
        ttk.Label(general_tab, text="Paste Method:").grid(row=row, column=0, sticky="w", pady=4)
        self._paste_var = tk.StringVar(value=self._config.paste_method)
        ttk.Combobox(
            general_tab,
            textvariable=self._paste_var,
            values=["auto", "clipboard", "typing"],
            state="readonly",
            width=22,
        ).grid(row=row, column=1, sticky="ew", pady=4)

        row += 1
        self._shift_insert_var = tk.BooleanVar(value=self._config.use_shift_insert)
        ttk.Checkbutton(
            general_tab, text="Use Shift+Insert (for legacy console windows)", variable=self._shift_insert_var
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)

        row += 1
        ttk.Separator(general_tab, orient="horizontal").grid(
            row=row, column=0, columnspan=2, sticky="ew", pady=8
        )

        row += 1
        self._llm_var = tk.BooleanVar(value=self._config.llm_cleanup_enabled)
        llm_frame = ttk.Frame(general_tab)
        llm_frame.grid(row=row, column=0, columnspan=2, sticky="ew", pady=2)
        ttk.Checkbutton(
            llm_frame,
            text=f"Enable local LLM cleanup (Ollama {self._config.ollama_model})",
            variable=self._llm_var,
        ).pack(side="left")
        ttk.Button(llm_frame, text="Check Ollama", command=self._check_ollama).pack(side="right")

        row += 1
        self._startup_var = tk.BooleanVar(value=self._config.start_with_windows)
        ttk.Checkbutton(
            general_tab, text="Start Hydra Voice with Windows", variable=self._startup_var
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)

        row += 1
        self._history_var = tk.BooleanVar(value=self._config.save_history)
        ttk.Checkbutton(
            general_tab, text="Save transcript history to console log (off by default)", variable=self._history_var
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)

        general_tab.columnconfigure(1, weight=1)

        # --- Dictionary & Snippets tab ---
        ttk.Label(dict_tab, text="Personal Dictionary (names/jargon, one per line):").pack(anchor="w")
        self._dict_text = tk.Text(dict_tab, height=7, wrap="word")
        self._dict_text.pack(fill="both", expand=True, pady=(2, 10))
        self._dict_text.insert("1.0", format_dictionary_text(self._config.personal_dictionary))

        ttk.Label(dict_tab, text="Snippets (format: trigger => expansion text):").pack(anchor="w")
        self._snippets_text = tk.Text(dict_tab, height=9, wrap="word")
        self._snippets_text.pack(fill="both", expand=True, pady=(2, 4))
        self._snippets_text.insert("1.0", format_snippets_text(self._config.snippets))

        # --- Buttons ---
        btn_row = ttk.Frame(container)
        btn_row.pack(fill="x", pady=(10, 0))
        ttk.Button(btn_row, text="Cancel", command=self.close).pack(side="right", padx=(6, 0))
        ttk.Button(btn_row, text="Save", command=self._save_clicked).pack(side="right")

    def _check_ollama(self) -> None:
        ok = is_ollama_available(base_url=self._config.ollama_url)
        if ok:
            messagebox.showinfo(
                "Ollama Status",
                f"Ollama is running at {self._config.ollama_url}.\n"
                f"Ensure '{self._config.ollama_model}' is pulled (ollama pull {self._config.ollama_model}).",
                parent=self._win,
            )
        else:
            messagebox.showwarning(
                "Ollama Not Running",
                f"Could not reach Ollama at {self._config.ollama_url}.\n"
                "Hydra Voice will silently fall back to rule-based cleanup until Ollama is started.",
                parent=self._win,
            )

    def _selected_mic_index(self) -> Optional[int]:
        label = self._mic_var.get()
        if label == "System Default":
            return None
        for dev in self._devices:
            if label == f"[{dev.index}] {dev.name}":
                return dev.index
        return None

    def _save_clicked(self) -> None:
        hotkey = self._hotkey_var.get().strip()
        try:
            parse_hotkey(hotkey)
        except HotkeyConfigError as exc:
            messagebox.showerror("Invalid Hotkey", str(exc), parent=self._win)
            return

        new_cfg = AppConfig.from_dict(self._config.to_dict())
        new_cfg.hotkey = hotkey
        new_cfg.push_to_talk = bool(self._ptt_var.get())
        new_cfg.swallow_hotkey = bool(self._swallow_var.get())
        new_cfg.model_size = self._model_var.get()
        new_cfg.language = self._lang_var.get().strip() or "auto"
        new_cfg.mic_device = self._selected_mic_index()
        new_cfg.paste_method = self._paste_var.get()
        new_cfg.use_shift_insert = bool(self._shift_insert_var.get())
        new_cfg.llm_cleanup_enabled = bool(self._llm_var.get())
        new_cfg.start_with_windows = bool(self._startup_var.get())
        new_cfg.save_history = bool(self._history_var.get())
        new_cfg.personal_dictionary = parse_dictionary_text(self._dict_text.get("1.0", "end"))
        new_cfg.snippets = parse_snippets_text(self._snippets_text.get("1.0", "end"))

        try:
            save_config(new_cfg)
            set_start_with_windows(new_cfg.start_with_windows)
        except OSError as exc:
            messagebox.showerror("Save Failed", f"Could not save settings:\n{exc}", parent=self._win)
            return

        self._on_save(new_cfg)
        self.close()


class FirstRunWizard:
    """First-run onboarding: model download, mic test, and quick how-to."""

    def __init__(
        self,
        root: tk.Tk,
        config: AppConfig,
        on_complete: Callable[[], None],
    ) -> None:
        self._root = root
        self._config = config
        self._on_complete = on_complete
        self._completed = False

        self._win = tk.Toplevel(root)
        self._win.title("Welcome to Hydra Voice")
        self._win.geometry("480x340")
        self._win.resizable(False, False)
        self._win.protocol("WM_DELETE_WINDOW", self._finish)

        self._frame = ttk.Frame(self._win, padding=18)
        self._frame.pack(fill="both", expand=True)

        self._show_step_download()
        self._win.lift()
        self._win.focus_force()

    def _clear_frame(self) -> None:
        for child in self._frame.winfo_children():
            child.destroy()

    def _show_step_download(self) -> None:
        self._clear_frame()
        ttk.Label(
            self._frame,
            text="Step 1 of 3 — Speech Model Setup",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        self._dl_status = ttk.Label(
            self._frame,
            text=f"Checking local Whisper '{self._config.model_size}' model...",
            wraplength=430,
        )
        self._dl_status.pack(anchor="w", pady=(0, 12))

        self._dl_bar = ttk.Progressbar(self._frame, mode="indeterminate", length=430)
        self._dl_bar.pack(fill="x", pady=(0, 16))

        btn_bar = ttk.Frame(self._frame)
        btn_bar.pack(side="bottom", fill="x")
        self._retry_btn = ttk.Button(btn_bar, text="Retry", command=self._start_download)
        self._next_btn = ttk.Button(btn_bar, text="Next", command=self._show_step_mic, state="disabled")
        self._next_btn.pack(side="right")

        if is_model_cached(self._config.model_size):
            self._dl_bar.configure(mode="determinate", value=100, maximum=100)
            self._dl_status.configure(
                text=f"Whisper '{self._config.model_size}' model is already cached offline."
            )
            self._next_btn.configure(state="normal")
        else:
            self._start_download()

    def _start_download(self) -> None:
        self._retry_btn.pack_forget()
        self._next_btn.configure(state="disabled")
        self._dl_status.configure(
            text=f"Downloading '{self._config.model_size}' model (internet required on first run)..."
        )
        self._dl_bar.configure(mode="indeterminate")
        self._dl_bar.start(15)

        def _worker() -> None:
            try:
                download_ct2_model(self._config.model_size)
                self._root.after(0, self._on_download_ok)
            except ModelDownloadError as exc:
                self._root.after(0, lambda: self._on_download_err(str(exc)))
            except Exception as exc:
                self._root.after(0, lambda: self._on_download_err(str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_download_ok(self) -> None:
        if not self._win.winfo_exists():
            return
        self._dl_bar.stop()
        self._dl_bar.configure(mode="determinate", maximum=100, value=100)
        self._dl_status.configure(text=f"Model '{self._config.model_size}' downloaded and ready.")
        self._next_btn.configure(state="normal")

    def _on_download_err(self, message: str) -> None:
        if not self._win.winfo_exists():
            return
        self._dl_bar.stop()
        self._dl_status.configure(
            text=f"Offline or download failed:\n{message}\n\nConnect to the internet and click Retry."
        )
        self._retry_btn.pack(side="left")

    def _show_step_mic(self) -> None:
        self._clear_frame()
        ttk.Label(
            self._frame,
            text="Step 2 of 3 — Microphone Test",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        ttk.Label(
            self._frame,
            text="Click 'Test Mic' and speak for 2 seconds to verify audio input.",
            wraplength=430,
        ).pack(anchor="w", pady=(0, 10))

        self._mic_meter = ttk.Progressbar(self._frame, mode="determinate", maximum=100, length=430)
        self._mic_meter.pack(fill="x", pady=(0, 8))

        self._mic_status = ttk.Label(self._frame, text="Ready to test.", wraplength=430)
        self._mic_status.pack(anchor="w", pady=(0, 12))

        self._test_mic_btn = ttk.Button(self._frame, text="Test Mic (2s)", command=self._run_mic_test)
        self._test_mic_btn.pack(anchor="w")

        btn_bar = ttk.Frame(self._frame)
        btn_bar.pack(side="bottom", fill="x")
        ttk.Button(btn_bar, text="Next", command=self._show_step_howto).pack(side="right")

    def _run_mic_test(self) -> None:
        self._test_mic_btn.configure(state="disabled")
        self._mic_status.configure(text="Listening... speak now.")
        peak = [0.0]

        def _on_level(lvl: float) -> None:
            peak[0] = max(peak[0], lvl)
            self._root.after(0, lambda v=int(lvl * 100): self._update_mic_meter(v))

        def _worker() -> None:
            rec = AudioRecorder(device=self._config.mic_device, level_callback=_on_level)
            try:
                rec.start()
                time.sleep(2.0)
                rec.stop()
                msg = (
                    "Microphone working! Audio signal detected."
                    if peak[0] > 0.02
                    else "Mic opened, but signal was very quiet. Check mic volume/mute."
                )
            except AudioDeviceError as exc:
                msg = f"Mic error: {exc}"
            self._root.after(0, lambda: self._finish_mic_test(msg))

        threading.Thread(target=_worker, daemon=True).start()

    def _update_mic_meter(self, value: int) -> None:
        if self._win.winfo_exists():
            self._mic_meter.configure(value=min(100, max(0, value)))

    def _finish_mic_test(self, message: str) -> None:
        if not self._win.winfo_exists():
            return
        self._mic_meter.configure(value=0)
        self._mic_status.configure(text=message)
        self._test_mic_btn.configure(state="normal")

    def _show_step_howto(self) -> None:
        self._clear_frame()
        ttk.Label(
            self._frame,
            text="Step 3 of 3 — How to Use Hydra Voice",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w", pady=(0, 8))

        guide = (
            f"1. Press {self._config.hotkey} (or click the floating green button) to start.\n"
            "2. Speak naturally in English, Hindi, or mixed Hindi-English.\n"
            "3. Spoken commands: 'new line', 'new paragraph', 'full stop', 'comma', 'question mark'.\n"
            "4. Press the hotkey again (or click the red button) to stop and paste.\n"
            "5. Right-click the tray icon or floating button for Settings and Quit."
        )
        ttk.Label(self._frame, text=guide, wraplength=430, justify="left").pack(anchor="w", pady=6)

        btn_bar = ttk.Frame(self._frame)
        btn_bar.pack(side="bottom", fill="x")
        ttk.Button(btn_bar, text="Finish", command=self._finish).pack(side="right")

    def _finish(self) -> None:
        if self._completed:
            return
        self._completed = True
        self._config.first_run_completed = True
        try:
            save_config(self._config)
        except OSError:
            pass
        try:
            self._win.destroy()
        except tk.TclError:
            pass
        self._on_complete()
