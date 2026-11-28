import ctypes
import threading
import time
from ctypes import wintypes

import pyperclip

# Win32 SendInput constants for reliable UTF-8 clipboard paste (Ctrl+V)
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

VK_CONTROL = 0x11
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_MENU = 0x12      # Alt
VK_LMENU = 0xA4
VK_RMENU = 0xA5
VK_SHIFT = 0x10
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_V = 0x56

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


user32 = ctypes.windll.user32


def _make_key_input(vk: int, keyup: bool = False) -> INPUT:
    flags = KEYEVENTF_KEYUP if keyup else 0
    return INPUT(
        type=INPUT_KEYBOARD,
        union=_INPUT_UNION(
            ki=KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
        ),
    )


def _send_inputs(inputs) -> None:
    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(INPUT))


def _release_stuck_modifiers() -> None:
    """Release any modifier keys that might still be down from the user's hotkey."""
    mods = [VK_LMENU, VK_RMENU, VK_MENU, VK_LSHIFT, VK_RSHIFT, VK_SHIFT, VK_LWIN, VK_RWIN, VK_LCONTROL, VK_RCONTROL, VK_CONTROL]
    ups = []
    for vk in mods:
        if user32.GetAsyncKeyState(vk) & 0x8000:
            ups.append(_make_key_input(vk, keyup=True))
    if ups:
        _send_inputs(ups)
        time.sleep(0.025)


def insert_text_at_cursor(text: str, add_trailing_space: bool = True, restore_clipboard: bool = False) -> None:
    """Paste full Unicode (Turkish ğ, ü, ş, ı, İ, ö, ç) text into the active Windows window.
    By default keeps the dictated text on clipboard too so user can Ctrl+V manually if no text box was focused."""
    if not text:
        return

    payload = text + (" " if add_trailing_space and not text.endswith((" ", "\n")) else "")

    prev_clip = None
    has_prev = False
    if restore_clipboard:
        try:
            prev_clip = pyperclip.paste()
            has_prev = True
        except Exception:
            pass

    try:
        pyperclip.copy(payload)
    except Exception:
        return

    # Small yield so clipboard settles and hotkey modifiers are released
    time.sleep(0.04)
    _release_stuck_modifiers()

    # Send Ctrl+V via Win32 SendInput
    _send_inputs([
        _make_key_input(VK_CONTROL, keyup=False),
        _make_key_input(VK_V, keyup=False),
        _make_key_input(VK_V, keyup=True),
        _make_key_input(VK_CONTROL, keyup=True),
    ])

    if restore_clipboard and has_prev and prev_clip is not None:
        def _restore():
            time.sleep(0.22)
            try:
                if pyperclip.paste() == payload:
                    pyperclip.copy(prev_clip)
            except Exception:
                pass

        threading.Thread(target=_restore, daemon=True).start()
