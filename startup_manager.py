import sys
import winreg
from pathlib import Path

from config import APP_DIR

_RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_VALUE_NAME = "Dikte"


def _startup_command() -> str:
    # When compiled with Nuitka into Dikte.exe, register the exe directly!
    if getattr(sys, "frozen", False) or ("__compiled__" in globals()) or Path(sys.executable).name.lower() == "dikte.exe":
        return f'"{Path(sys.executable).resolve()}"'

    pythonw = APP_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.exists():
            pythonw = Path(sys.executable)
    main_py = APP_DIR / "main.py"
    return f'"{pythonw}" "{main_py}"'


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _APP_VALUE_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception:
        return False


def set_startup_enabled(enabled: bool) -> bool:
    """Register or unregister Dikte in Windows HKCU Run key (no admin required)."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _APP_VALUE_NAME, 0, winreg.REG_SZ, _startup_command())
            else:
                try:
                    winreg.DeleteValue(key, _APP_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False
