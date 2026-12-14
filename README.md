# Hydra Voice

Offline voice keyboard for Windows 10/11. Press a global hotkey (default `Ctrl+Alt+Space`) or click the floating no-focus mic button, speak in English, Hindi, or mixed Hindi-English, and Hydra Voice transcribes, cleans up, and pastes the text directly at your cursor.

## Features
- **100% Offline After First Model Download:** Uses `ctranslate2` (`int8` on CPU, auto CUDA) with Whisper models (`tiny`, `base`, `small`, `medium`) and Silero VAD v6.3 ONNX (`onnxruntime`).
- **Floating No-Focus Button:** Always-on-top, draggable, Per-Monitor v2 DPI-aware `tkinter` button (`WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW`) with live RMS level meter and `idle` / `loading` / `listening` / `processing` / `error` states.
- **Global Hotkeys:** Native Win32 `WH_KEYBOARD_LL` hook supporting toggle mode (default `Ctrl+Alt+Space`, hotkey swallowing enabled) and push-to-talk (`--ptt`).
- **Two-Tier Text Cleanup:**
  - **Tier 1 (always on):** Filler removal (English + conservative Hindi/Devanagari), spacing/capitalization (including Devanagari danda `।`), spoken commands (`new line`, `new paragraph`, `full stop`, `comma`, `question mark`), and snippet expansion.
  - **Tier 2 (optional, offline):** Local Ollama (`qwen2.5:1.5b`, Apache-2.0) for grammar, punctuation, and self-corrections, with silent fallback to Tier 1 if Ollama is not running.
- **Clipboard-Safe Paste:** Snapshots and restores all readable Windows clipboard formats around `Ctrl+V` (or `Shift+Insert`), falls back to `SendInput` Unicode typing if clipboard cannot be saved, and detects elevated (Administrator) target windows.
- **System Tray & Settings:** Native Win32 tray icon (`Start/Stop`, `Settings...`, `Pause Hotkey`, `Quit`), Settings window (`%APPDATA%/HydraVoice/config.json`), and First-Run onboarding wizard.
- **Privacy First:** Never logs or stores audio or transcripts unless `save_history` is explicitly enabled (off by default).

## Setup (Development)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

### Run

```powershell
# Standard launch (First-Run wizard appears if model not cached yet)
.venv\Scripts\python.exe -m hydra_voice.main

# With per-dictation latency breakdown
.venv\Scripts\python.exe -m hydra_voice.main --timing

# Push-to-talk mode
.venv\Scripts\python.exe -m hydra_voice.main --ptt
```

### Run Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```

### Benchmark a WAV Clip

```powershell
.venv\Scripts\python.exe tools\bench_clip.py path\to\clip.wav --model base --language auto
```

## Packaging (Windows `onedir`)

Build a standalone `dist\HydraVoice\HydraVoice.exe` folder (CPU-only v1, excluding `cudnn*.dll`, `*-asio.dll`, and `hf_xet`):

```powershell
.venv\Scripts\pyinstaller.exe build.spec --noconfirm
```

Run the packaged app:
```powershell
dist\HydraVoice\HydraVoice.exe
```

## Manual Test Checklist (v1)

- [ ] **First-run flow:** Delete or rename `%APPDATA%\HydraVoice\config.json`, launch app -> verify model download progress bar, offline Retry error handling, 2s mic test meter, and how-to screen.
- [ ] **Notepad (English):** Click floating green button (or press `Ctrl+Alt+Space`), confirm Notepad keeps focus, speak `"Um hello comma new line world full stop"`, stop -> confirm `Hello,\nWorld.` pastes and previous clipboard is restored.
- [ ] **Chrome text box:** Focus a web input, press `Ctrl+Alt+Space`, speak, press again -> confirm hotkey is swallowed (no stray space) and text pastes.
- [ ] **Microsoft Word:** Dictate a multi-sentence paragraph and verify formatting/paste.
- [ ] **VS Code:** Dictate into an editor tab and terminal (test `Use Shift+Insert` in Settings if using a legacy console).
- [ ] **Slack:** Dictate into a Slack message box (including `new line` without prematurely submitting).
- [ ] **Admin-level app (e.g. elevated PowerShell / Task Manager):** Focus an elevated window and dictate -> confirm Hydra Voice shows the clear Administrator/UIPI error tooltip instead of crashing or silently failing.
- [ ] **Hindi & mixed Hindi-English:** Dictate Hindi and Hinglish sentences with `base` and `small` (`auto` and `hi`).
- [ ] **Quick tap & drag:** Tap `< 0.3s` (ignored, returns to `idle`); drag button across monitors (does not trigger recording, remembers position).
- [ ] **Tray & Settings:** Test **Start/Stop**, **Pause Hotkey**, **Settings...** (change hotkey, model, mic, dictionary, snippets, Ollama toggle), and **Quit**.
- [ ] **Ollama fallback:** Enable LLM cleanup with Ollama stopped -> confirm silent fallback to rule-based cleanup; start Ollama with `qwen2.5:1.5b` -> confirm self-corrections (`"Tuesday, no, Wednesday"` -> `"Wednesday"`).

## Troubleshooting
- **No microphone detected:** Connect a mic, check Windows Sound privacy settings, and select the device in **Settings -> Microphone**.
- **Model download failed (offline):** Connect to the internet for the first run and click **Retry** in the First-Run wizard. Models are cached in `%APPDATA%\HydraVoice\models`.
- **Cannot paste into an Admin app:** Windows UIPI blocks non-elevated apps from sending input to elevated windows. Run Hydra Voice as Administrator if you need to dictate into elevated apps.
- **Hotkey conflicts:** If `Ctrl+Alt+Space` conflicts with another app or keyboard layout, change it in **Settings -> Global Hotkey** (e.g. `F9` or `Alt+Space`).
- **Ollama cleanup not running:** Start Ollama locally and pull `qwen2.5:1.5b` (`ollama pull qwen2.5:1.5b`). If Ollama is stopped, Hydra Voice silently falls back to rule-based cleanup.

## Licenses
See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
