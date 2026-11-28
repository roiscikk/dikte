import json
import os
from pathlib import Path
from typing import Any, Dict

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "api_key": "",
    "model": "whisper-large-v3",
    "cleanup_model": "qwen/qwen3.8-27b",
    "language": "tr",
    "hotkey": "altgr",
    "mode": "toggle",  # "toggle" or "hold"
    "auto_stop_silence": 1.8,  # seconds of silence after speaking to auto-stop (0 = off)
    "noise_reduction": True,
    "smart_cleanup": True,
    "auto_paste": True,
    "add_trailing_space": True,
    "sound_effects": True,
    "auto_hide": True,
    "input_device": None,
    "window_x": None,
    "window_y": None,
}


def load_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    # Also allow env override if api_key is empty
    if not cfg.get("api_key"):
        cfg["api_key"] = os.environ.get("GROQ_API_KEY", "")
    return cfg


def save_config(cfg: Dict[str, Any]) -> None:
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
