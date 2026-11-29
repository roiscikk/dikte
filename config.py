import copy
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List


def _resolve_app_dir() -> Path:
    """When running as a compiled .exe, ALWAYS store config.json & logs in %APPDATA%\\Dikte
    so updates, reinstalls, or moving the exe NEVER wipe the user's API keys or settings."""
    is_exe = (
        getattr(sys, "frozen", False)
        or ("__compiled__" in globals())
        or (Path(sys.executable).name.lower().startswith("dikte") and Path(sys.executable).suffix.lower() == ".exe")
    )
    if is_exe:
        appdata = Path(os.environ.get("APPDATA", str(Path.home()))) / "Dikte"
        appdata.mkdir(parents=True, exist_ok=True)
        # One-time migration if user had an older config.json sitting next to Dikte.exe
        target_cfg = appdata / "config.json"
        if not target_cfg.exists():
            legacy_cfg = Path(sys.executable).resolve().parent / "config.json"
            if legacy_cfg.exists():
                try:
                    target_cfg.write_bytes(legacy_cfg.read_bytes())
                except Exception:
                    pass
        return appdata
    return Path(__file__).resolve().parent


APP_DIR = _resolve_app_dir()
CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_PROVIDERS: Dict[str, Dict[str, Any]] = {
    "groq": {
        "name": "Groq",
        "api_keys": [],
        "model": "whisper-large-v3",
        "cleanup_model": "qwen/qwen3.8-27b",
        "base_url": "https://api.groq.com/openai/v1",
        "preset_models": [
            "whisper-large-v3",
            "whisper-large-v3-turbo",
        ],
    },
    "google": {
        "name": "Google Gemini",
        "api_keys": [],
        "model": "gemini-2.5-flash",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "preset_models": [
            "gemini-2.5-flash",
            "gemini-2.0-flash",
            "gemini-2.5-pro",
        ],
    },
    "openrouter": {
        "name": "OpenRouter",
        "api_keys": [],
        "model": "google/gemini-2.5-flash",
        "base_url": "https://openrouter.ai/api/v1",
        "preset_models": [
            "google/gemini-2.5-flash",
            "google/gemini-2.0-flash-001",
            "openai/gpt-4o-mini-audio-preview",
        ],
    },
    "custom": {
        "name": "Özel (Custom OpenAI Uyumlu)",
        "api_keys": [],
        "model": "whisper-1",
        "base_url": "https://api.openai.com/v1",
        "preset_models": [
            "whisper-1",
            "whisper-large-v3",
        ],
    },
    "local_whisper": {
        "name": "Yerel OpenAI Whisper (Çevrimdışı)",
        "api_keys": [],
        "model": "small",
        "base_url": "",
        "preset_models": [
            "tiny",
            "base",
            "small",
            "medium",
            "turbo",
            "large-v3",
        ],
    },
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "active_provider": "groq",
    "providers": DEFAULT_PROVIDERS,
    "language": "tr",
    "hotkey": "altgr",
    "mode": "toggle",  # "toggle" or "hold"
    "auto_stop_silence": 1.8,
    "noise_reduction": True,
    "smart_cleanup": True,
    "self_correction": True,
    "period_only_punctuation": False,
    "auto_paste": True,
    "add_trailing_space": True,
    "sound_effects": True,
    "auto_hide": True,
    "require_text_input": True,
    "start_with_windows": False,
    "auto_update": True,
    "custom_dictionary": [],
    "offline_fallback": True,
    "offline_whisper_model": "small",
    "input_device": None,
    "window_x": None,
    "window_y": None,
}


def _merge_providers(saved_providers: Any) -> Dict[str, Dict[str, Any]]:
    merged = copy.deepcopy(DEFAULT_PROVIDERS)
    if isinstance(saved_providers, dict):
        for pid, pdata in saved_providers.items():
            if not isinstance(pdata, dict):
                continue
            if pid in merged:
                merged[pid].update(pdata)
                # Keep preset_models intact
                if not merged[pid].get("preset_models"):
                    merged[pid]["preset_models"] = list(DEFAULT_PROVIDERS[pid]["preset_models"])
            else:
                merged[pid] = dict(pdata)
            # Normalize api_keys to clean list of non-empty strings
            keys = merged[pid].get("api_keys", [])
            if isinstance(keys, str):
                keys = [keys] if keys.strip() else []
            merged[pid]["api_keys"] = [k.strip() for k in keys if isinstance(k, str) and k.strip()]
    return merged


def load_config() -> Dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                legacy_key = (saved.get("api_key") or "").strip()
                legacy_model = saved.get("model")
                legacy_cleanup = saved.get("cleanup_model")

                for k, v in saved.items():
                    if k != "providers":
                        cfg[k] = v

                cfg["providers"] = _merge_providers(saved.get("providers"))

                # Migrate legacy single Groq api_key if present
                if legacy_key and legacy_key not in cfg["providers"]["groq"]["api_keys"]:
                    cfg["providers"]["groq"]["api_keys"].insert(0, legacy_key)
                if legacy_model and "providers" not in saved:
                    cfg["providers"]["groq"]["model"] = legacy_model
                if legacy_cleanup and "providers" not in saved:
                    cfg["providers"]["groq"]["cleanup_model"] = legacy_cleanup
        except Exception:
            pass

    # Optional environment variable fallback for Groq
    env_groq = os.environ.get("GROQ_API_KEY", "").strip()
    if env_groq and not cfg["providers"]["groq"]["api_keys"]:
        cfg["providers"]["groq"]["api_keys"].append(env_groq)

    if cfg.get("active_provider") not in cfg["providers"]:
        cfg["active_provider"] = "groq"

    return cfg


def get_active_provider_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    pid = cfg.get("active_provider", "groq")
    providers = cfg.get("providers", {})
    return providers.get(pid, providers.get("groq", copy.deepcopy(DEFAULT_PROVIDERS["groq"])))


def get_active_api_keys(cfg: Dict[str, Any]) -> List[str]:
    p = get_active_provider_config(cfg)
    return [k.strip() for k in p.get("api_keys", []) if isinstance(k, str) and k.strip()]


def save_config(cfg: Dict[str, Any]) -> None:
    merged = copy.deepcopy(DEFAULT_CONFIG)
    for k, v in cfg.items():
        if k not in ("providers", "api_key", "model", "cleanup_model"):
            merged[k] = v
    merged["providers"] = _merge_providers(cfg.get("providers"))
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = CONFIG_PATH.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, CONFIG_PATH)
