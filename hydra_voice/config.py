"""Configuration management for Hydra Voice.

Stores user settings as JSON in %APPDATA%/HydraVoice/config.json.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


APP_DIR_NAME = "HydraVoice"
CONFIG_FILENAME = "config.json"


def get_app_data_dir() -> Path:
    """Return the per-user application data directory (%APPDATA%/HydraVoice)."""
    appdata = os.environ.get("APPDATA")
    base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return base / APP_DIR_NAME


def get_config_path() -> Path:
    """Return the path to config.json."""
    return get_app_data_dir() / CONFIG_FILENAME


def get_models_dir() -> Path:
    """Return the directory where downloaded STT models are stored."""
    return get_app_data_dir() / "models"


@dataclass
class AppConfig:
    """Application configuration persisted to config.json."""

    hotkey: str = "Ctrl+Alt+Space"
    push_to_talk: bool = False
    swallow_hotkey: bool = True
    model_size: str = "base"
    language: str = "auto"  # "auto", "en", "hi", etc.
    mic_device: Optional[int] = None  # None = system default input device
    llm_cleanup_enabled: bool = False
    ollama_model: str = "qwen2.5:1.5b"
    ollama_url: str = "http://127.0.0.1:11434"
    personal_dictionary: List[str] = field(default_factory=list)
    snippets: Dict[str, str] = field(default_factory=dict)
    start_with_windows: bool = False
    save_history: bool = False  # Off by default per privacy constraint
    timing_log: bool = False  # Optional per-dictation latency breakdown
    paste_method: str = "auto"  # "auto", "clipboard", or "typing"
    use_shift_insert: bool = False
    max_recording_seconds: int = 300  # 5 minutes max recording safety limit
    min_recording_seconds: float = 0.3  # Ignore accidental taps shorter than 0.3s
    first_run_completed: bool = False
    button_x: Optional[int] = None
    button_y: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize configuration to a plain dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        """Create an AppConfig from a dictionary, ignoring unknown keys."""
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in data.items() if k in valid_fields}
        return cls(**filtered)


def load_config(path: Optional[Path] = None) -> AppConfig:
    """Load configuration from disk, returning defaults if missing or invalid."""
    cfg_path = path or get_config_path()
    if not cfg_path.exists():
        return AppConfig()
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return AppConfig.from_dict(raw)
    except (OSError, json.JSONDecodeError):
        pass
    return AppConfig()


def save_config(config: AppConfig, path: Optional[Path] = None) -> Path:
    """Save configuration to disk as formatted JSON and return the file path."""
    cfg_path = path or get_config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(
        json.dumps(config.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return cfg_path
