# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir specification for Hydra Voice (CPU-only v1)."""

from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = [
    ("hydra_voice/assets/silero_vad.onnx", "hydra_voice/assets"),
]
binaries = []
hiddenimports = [
    "hydra_voice.audio.recorder",
    "hydra_voice.audio.vad",
    "hydra_voice.stt.engine",
    "hydra_voice.stt.features",
    "hydra_voice.text.rules",
    "hydra_voice.text.llm_cleanup",
    "hydra_voice.system.hotkeys",
    "hydra_voice.system.paste",
    "hydra_voice.system.single_instance",
    "hydra_voice.system.startup",
    "hydra_voice.ui.button",
    "hydra_voice.ui.tray",
    "hydra_voice.ui.settings",
]

for pkg in ("ctranslate2", "onnxruntime", "tokenizers", "sounddevice"):
    p_datas, p_bins, p_hidden = collect_all(pkg)
    datas += p_datas
    binaries += p_bins
    hiddenimports += p_hidden

datas += collect_data_files("_sounddevice_data")

_EXCLUDED_SUBSTRINGS = (
    "cudnn",
    "-asio.dll",
    "hf_xet",
)


def _is_excluded(name: str) -> bool:
    lower = name.lower()
    return any(tok in lower for tok in _EXCLUDED_SUBSTRINGS)


a = Analysis(
    ["hydra_voice/main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["hf_xet", "pytest", "torch", "torchaudio", "av"],
    noarchive=False,
)

a.binaries = [item for item in a.binaries if not _is_excluded(item[0]) and not _is_excluded(item[1])]
a.datas = [item for item in a.datas if not _is_excluded(item[0]) and not _is_excluded(item[1])]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HydraVoice",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="HydraVoice",
)
