import ctypes
import threading
import time
from ctypes import wintypes
from typing import Optional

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
ole32 = ctypes.windll.ole32
oleaut32 = ctypes.windll.oleaut32


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", wintypes.USHORT),
        ("wReserved1", wintypes.WORD),
        ("wReserved2", wintypes.WORD),
        ("wReserved3", wintypes.WORD),
        ("val", ctypes.c_int64),
        ("pad", ctypes.c_int64),
    ]


_CLSID_CUIAutomation = _GUID(
    0xFF48DBA4, 0x60EF, 0x4201,
    (ctypes.c_ubyte * 8)(0xAA, 0x87, 0x54, 0x10, 0x3E, 0xEF, 0x59, 0x4E),
)
_IID_IUIAutomation = _GUID(
    0x30CBE57D, 0xD9D0, 0x452A,
    (ctypes.c_ubyte * 8)(0xAB, 0x13, 0x7A, 0xC5, 0xAC, 0x48, 0x25, 0xEE),
)

_NON_TEXT_WINDOW_CLASSES = {
    "progman",
    "workerw",
    "shell_traywnd",
    "shell_secondarytraywnd",
    "notifyiconoverflowwindow",
}

_KNOWN_TEXT_CLASSES = (
    "edit",
    "richedit",
    "scintilla",
    "consolewindowclass",
    "cascadia_hosting_window_class",
    "mintty",
)


def _get_window_class(hwnd) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value.strip().lower()


def _vtable_fn(ptr, index, restype, *argtypes):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _uia_has_editable_focus(fg_class: str) -> Optional[bool]:
    """Query Windows UI Automation focused element via pure ctypes COM.
    Returns True if focused element is editable, False if not, or None if UIA unavailable."""
    uia = ctypes.c_void_p()
    elem = ctypes.c_void_p()
    try:
        ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        hr = ole32.CoCreateInstance(
            ctypes.byref(_CLSID_CUIAutomation),
            None,
            1,
            ctypes.byref(_IID_IUIAutomation),
            ctypes.byref(uia),
        )
        if hr != 0 or not uia.value:
            return None

        get_focused = _vtable_fn(uia.value, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if get_focused(uia.value, ctypes.byref(elem)) != 0 or not elem.value:
            return False

        get_prop = _vtable_fn(elem.value, 10, ctypes.c_long, ctypes.c_int, ctypes.POINTER(_VARIANT))

        def _prop_int(pid: int) -> int:
            v = _VARIANT()
            res = 0
            if get_prop(elem.value, pid, ctypes.byref(v)) == 0 and v.vt == 3:
                res = int(v.val & 0xFFFFFFFF)
            oleaut32.VariantClear(ctypes.byref(v))
            return res

        def _prop_bool(pid: int) -> Optional[bool]:
            v = _VARIANT()
            res = None
            if get_prop(elem.value, pid, ctypes.byref(v)) == 0 and v.vt == 11:
                res = ctypes.c_short(v.val & 0xFFFF).value != 0
            oleaut32.VariantClear(ctypes.byref(v))
            return res

        ctrl_type = _prop_int(30003)       # UIA_ControlTypePropertyId
        is_text_edit = _prop_bool(30150)   # UIA_IsTextEditPatternAvailablePropertyId
        is_value = _prop_bool(30043)       # UIA_IsValuePatternAvailablePropertyId
        is_readonly = _prop_bool(30046)    # UIA_ValueIsReadOnlyPropertyId

        # 50004 = Edit (HTML <input>, <textarea>, contenteditable, Discord, WhatsApp, VS Code, Notepad)
        if ctrl_type == 50004 and is_readonly is not True:
            return True
        # WinUI3 / modern editable text controls
        if is_text_edit is True and is_readonly is not True:
            return True
        # Editable ComboBox (50003)
        if ctrl_type == 50003 and is_value is True and is_readonly is not True:
            return True
        # Document (50030): Word (OpusApp) or editable document controls
        if ctrl_type == 50030:
            if fg_class == "opusapp" or (is_value is True and is_readonly is False):
                return True
        return False
    except Exception:
        return None
    finally:
        try:
            if elem.value:
                _vtable_fn(elem.value, 2, ctypes.c_ulong)(elem.value)
        except Exception:
            pass
        try:
            if uia.value:
                _vtable_fn(uia.value, 2, ctypes.c_ulong)(uia.value)
        except Exception:
            pass


def has_active_text_input() -> bool:
    """Return True if a text box, editor, or terminal currently has keyboard focus."""
    try:
        fg = user32.GetForegroundWindow()
        if not fg:
            return False

        fg_class = _get_window_class(fg)
        if fg_class in _NON_TEXT_WINDOW_CLASSES:
            return False

        # Fast Win32 check: classic caret or known terminal/editor class
        tid = user32.GetWindowThreadProcessId(fg, None)
        gui = GUITHREADINFO()
        gui.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(tid, ctypes.byref(gui)):
            if gui.hwndCaret:
                return True
            if (gui.rcCaret.right - gui.rcCaret.left) > 0 or (gui.rcCaret.bottom - gui.rcCaret.top) > 0:
                return True
            focus_class = _get_window_class(gui.hwndFocus)
            if any(k in focus_class for k in _KNOWN_TEXT_CLASSES):
                return True
            if any(k in fg_class for k in _KNOWN_TEXT_CLASSES):
                return True

        # Modern Chromium / Electron / WinUI3 / Office check via Windows UI Automation
        uia_res = _uia_has_editable_focus(fg_class)
        if uia_res is not None:
            return uia_res

        return False
    except Exception:
        return True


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
