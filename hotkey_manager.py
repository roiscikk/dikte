import ctypes
import logging
import time
from ctypes import wintypes
from typing import List, Optional, Tuple

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

log = logging.getLogger("dikte")

user32 = ctypes.windll.user32

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

HOTKEY_ID_MAIN = 0x444B  # "DK"

VK_MAP = {
    "space": 0x20,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "backspace": 0x08,
    "esc": 0x1B,
    "escape": 0x1B,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "page up": 0x21,
    "page down": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "caps lock": 0x14,
    "pause": 0x13,
    "print screen": 0x2C,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK_MAP[_c] = ord(_c.upper())
for _d in "0123456789":
    VK_MAP[_d] = ord(_d)

VK_CONTROL = 0x11
VK_MENU = 0x12
VK_RMENU = 0xA5  # AltGr / Right Alt
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_ESCAPE = 0x1B

# Keys that indicate user is typing a symbol with AltGr (like AltGr+Q = @, AltGr+E = €, AltGr+7 = {)
_ALTGR_COMBO_CHECK_VKS = list(range(0x30, 0x5B)) + list(range(0x60, 0x70)) + list(range(0xBA, 0xE0)) + [0x20]


def format_hotkey_display(hotkey: str) -> str:
    if not hotkey:
        return ""
    low_full = hotkey.strip().lower()
    if low_full in ("altgr", "alt gr", "right alt"):
        return "AltGr"
    parts = [p.strip() for p in hotkey.split("+") if p.strip()]
    pretty = []
    for p in parts:
        low = p.lower()
        if low in ("ctrl", "control"):
            pretty.append("Ctrl")
        elif low == "alt":
            pretty.append("Alt")
        elif low in ("altgr", "alt gr", "right alt"):
            pretty.append("AltGr")
        elif low == "shift":
            pretty.append("Shift")
        elif low in ("win", "windows"):
            pretty.append("Win")
        elif low == "space":
            pretty.append("Space")
        elif low.startswith("f") and low[1:].isdigit():
            pretty.append(low.upper())
        else:
            pretty.append(p.upper() if len(p) == 1 else p.title())
    return " + ".join(pretty)


def parse_hotkey(hotkey: str) -> Tuple[int, int, List[int]]:
    mods = 0
    main_vk = 0
    req_vks: List[int] = []
    tokens = [t.strip().lower() for t in (hotkey or "altgr").split("+") if t.strip()]

    for tok in tokens:
        if tok in ("ctrl", "control", "left ctrl", "right ctrl"):
            mods |= MOD_CONTROL
            req_vks.append(VK_CONTROL)
        elif tok in ("alt", "left alt"):
            mods |= MOD_ALT
            req_vks.append(VK_MENU)
        elif tok in ("altgr", "alt gr", "right alt"):
            req_vks.append(VK_RMENU)
        elif tok in ("shift", "left shift", "right shift"):
            mods |= MOD_SHIFT
            req_vks.append(VK_SHIFT)
        elif tok in ("win", "windows", "left windows", "right windows"):
            mods |= MOD_WIN
            req_vks.append(VK_LWIN)
        else:
            vk = VK_MAP.get(tok)
            if vk:
                main_vk = vk
                req_vks.append(vk)

    return mods, main_vk, req_vks


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class _Win32HotkeyEventFilter(QAbstractNativeEventFilter):
    def __init__(self, on_hotkey_id):
        super().__init__()
        self._on_hotkey_id = on_hotkey_id

    def nativeEventFilter(self, eventType, message):
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = _MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    self._on_hotkey_id(int(msg.wParam))
                    return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    """Windows global hotkey manager with smart AltGr tap detection (doesn't break @, €, \\, {)
    plus native Win32 RegisterHotKey & GetAsyncKeyState for all other shortcuts."""

    toggle_triggered = Signal()
    hold_started = Signal()
    hold_released = Signal()
    cancel_pressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hotkey_str: str = "altgr"
        self._mode: str = "toggle"
        self._is_altgr_solo: bool = True
        self._hwnd: Optional[int] = None
        self._mods: int = 0
        self._main_vk: int = 0
        self._req_vks: List[int] = [VK_RMENU]

        self._registered_win32: bool = False
        self._recording_active: bool = False
        self._paused: bool = False
        self._combo_down: bool = False
        self._esc_was_down: bool = False
        self._last_toggle_ts: float = 0.0

        # Smart AltGr tap tracking (so AltGr+Q for '@' never triggers dictation!)
        self._altgr_down: bool = False
        self._altgr_down_ts: float = 0.0
        self._altgr_had_other_key: bool = False

        self._event_filter = _Win32HotkeyEventFilter(self._on_wm_hotkey)
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._event_filter)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(25)
        self._poll_timer.timeout.connect(self._on_poll)

    def set_hwnd(self, hwnd: int) -> None:
        self._hwnd = int(hwnd) if hwnd else None

    def set_recording_active(self, active: bool) -> None:
        self._recording_active = active
        self._esc_was_down = False

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self._unregister_win32()
            self._combo_down = False
            self._altgr_down = False
        else:
            if self._mode == "toggle" and not self._is_altgr_solo:
                self._register_win32()

    def configure(self, hotkey: str, mode: str = "toggle") -> bool:
        self.stop()
        self._hotkey_str = (hotkey or "altgr").strip().lower()
        self._mode = mode if mode in ("toggle", "hold") else "toggle"
        self._is_altgr_solo = self._hotkey_str in ("altgr", "alt gr", "right alt")
        self._mods, self._main_vk, self._req_vks = parse_hotkey(self._hotkey_str)
        return self.start()

    def start(self) -> bool:
        ok = True
        if self._mode == "toggle" and not self._is_altgr_solo and self._main_vk:
            ok = self._register_win32()
        else:
            log.info("GlobalHotkeyManager active via GetAsyncKeyState: %s (mode=%s)", self._hotkey_str, self._mode)
        if not self._poll_timer.isActive():
            self._poll_timer.start()
        return ok

    def stop(self) -> None:
        self._unregister_win32()
        self._poll_timer.stop()
        self._combo_down = False
        self._altgr_down = False

    def _register_win32(self) -> bool:
        self._unregister_win32()
        hwnd_arg = self._hwnd if self._hwnd else None
        ok = bool(
            user32.RegisterHotKey(
                hwnd_arg,
                HOTKEY_ID_MAIN,
                self._mods | MOD_NOREPEAT,
                self._main_vk,
            )
        )
        if ok:
            self._registered_win32 = True
            log.info("Win32 RegisterHotKey OK: %s (hwnd=%s)", self._hotkey_str, hwnd_arg)
        else:
            self._registered_win32 = False
        return ok

    def _unregister_win32(self) -> None:
        if self._registered_win32:
            try:
                user32.UnregisterHotKey(self._hwnd if self._hwnd else None, HOTKEY_ID_MAIN)
            except Exception:
                pass
            self._registered_win32 = False

    def _emit_toggle_debounced(self, source: str) -> None:
        now = time.monotonic()
        if now - self._last_toggle_ts < 0.35:
            return
        self._last_toggle_ts = now
        log.info("Hotkey toggle triggered (%s): %s", source, self._hotkey_str)
        self.toggle_triggered.emit()

    def _on_wm_hotkey(self, hk_id: int) -> None:
        if self._paused:
            return
        if hk_id == HOTKEY_ID_MAIN and self._mode == "toggle":
            self._emit_toggle_debounced("WM_HOTKEY")

    def _all_vks_down(self) -> bool:
        if not self._req_vks:
            return False
        for vk in self._req_vks:
            if vk == VK_LWIN:
                if not ((user32.GetAsyncKeyState(VK_LWIN) & 0x8000) or (user32.GetAsyncKeyState(VK_RWIN) & 0x8000)):
                    return False
            else:
                if not (user32.GetAsyncKeyState(vk) & 0x8000):
                    return False
        return True

    def _any_char_key_down(self) -> bool:
        for vk in _ALTGR_COMBO_CHECK_VKS:
            if user32.GetAsyncKeyState(vk) & 0x8000:
                return True
        return False

    def _on_poll(self) -> None:
        if self._paused:
            return

        # Watch Esc key while recording to cancel cleanly
        if self._recording_active:
            esc_down = bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
            if esc_down and not self._esc_was_down:
                self._esc_was_down = True
                log.info("Esc pressed -> cancelling recording")
                self.cancel_pressed.emit()
                return
            elif not esc_down:
                self._esc_was_down = False

        # Special smart AltGr handling (tap AltGr = trigger; AltGr+Q = '@' untouched!)
        if self._is_altgr_solo:
            rmenu_down = bool(user32.GetAsyncKeyState(VK_RMENU) & 0x8000)
            if self._mode == "hold":
                if rmenu_down and not self._combo_down:
                    self._combo_down = True
                    self.hold_started.emit()
                elif not rmenu_down and self._combo_down:
                    self._combo_down = False
                    self.hold_released.emit()
                return

            # Toggle mode: trigger cleanly on solo AltGr tap release
            if rmenu_down:
                if not self._altgr_down:
                    self._altgr_down = True
                    self._altgr_down_ts = time.monotonic()
                    self._altgr_had_other_key = False
                elif not self._altgr_had_other_key and self._any_char_key_down():
                    self._altgr_had_other_key = True
            else:
                if self._altgr_down:
                    self._altgr_down = False
                    held_dur = time.monotonic() - self._altgr_down_ts
                    if not self._altgr_had_other_key and held_dur < 0.85:
                        self._emit_toggle_debounced("AltGr-Tap")
            return

        # Standard multi-key / F-key handling
        down_now = self._all_vks_down()
        if down_now and not self._combo_down:
            self._combo_down = True
            if self._mode == "hold":
                self.hold_started.emit()
            else:
                self._emit_toggle_debounced("GetAsyncKeyState")
        elif not down_now and self._combo_down:
            self._combo_down = False
            if self._mode == "hold":
                self.hold_released.emit()
