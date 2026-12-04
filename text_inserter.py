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


# Explicit 64-bit-safe Win32 / COM ctypes signatures (prevents HWND truncation/sign-extension)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetForegroundWindow.argtypes = []
user32.GetClassNameW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]

ole32.CoInitializeEx.restype = ctypes.c_long
ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
ole32.CoUninitialize.restype = None
ole32.CoUninitialize.argtypes = []
ole32.CoCreateInstance.restype = ctypes.c_long
ole32.CoCreateInstance.argtypes = [
    ctypes.POINTER(_GUID),
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(_GUID),
    ctypes.POINTER(ctypes.c_void_p),
]
oleaut32.VariantClear.restype = ctypes.c_long
oleaut32.VariantClear.argtypes = [ctypes.POINTER(_VARIANT)]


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
    "riched",
    "scintilla",
    "consolewindowclass",
    "cascadia_hosting_window_class",
    "mintty",
    "_wwg",
    "excel7",
    "excel6",
    "wezterm",
    "alacritty",
    "kitty",
)

_EDITABLE_ARIA_ROLES = {
    "textbox",
    "searchbox",
    "combobox",
    "spinbutton",
}

# Frameworks whose top-level window does not expose inner Edit controls to UIA
# (e.g. WhatsApp Desktop `windowsclient` returns Window 50032 even when typing).
_OPAQUE_UIA_CLASSES = {
    "windowsclient",
}

# Generic container ControlTypes returned by Chromium/Electron/WebView2 while their
# lazy UIA accessibility tree is still initializing on the first query.
_CONTAINER_CTRL_TYPES = {0, 50025, 50026, 50030, 50032, 50033}

# Child ControlTypes that can sit inside a contenteditable / rich-text editor.
_RICH_TEXT_CHILD_TYPES = {50020, 50025, 50026, 50029, 50030, 50033}

_last_focus_debug: str = ""


def get_last_focus_debug() -> str:
    """Return diagnostic details from the most recent has_active_text_input() check."""
    return _last_focus_debug


def _get_window_class(hwnd) -> str:
    if not hwnd:
        return ""
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value.strip().lower()


def _vtable_fn(ptr, index, restype, *argtypes):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release_com(ptr_val) -> None:
    if ptr_val:
        try:
            _vtable_fn(ptr_val, 2, ctypes.c_ulong)(ptr_val)
        except Exception:
            pass


def _uia_inspect_element(elem_ptr: int, fg_class: str):
    """Inspect a single IUIAutomationElement.
    Returns (is_editable, ctrl_type, aria_role, is_readonly)."""
    get_prop = _vtable_fn(elem_ptr, 10, ctypes.c_long, ctypes.c_int, ctypes.POINTER(_VARIANT))

    def _prop_int(pid: int) -> int:
        v = _VARIANT()
        res = 0
        if get_prop(elem_ptr, pid, ctypes.byref(v)) == 0 and v.vt == 3:
            res = int(v.val & 0xFFFFFFFF)
        oleaut32.VariantClear(ctypes.byref(v))
        return res

    def _prop_bool(pid: int) -> Optional[bool]:
        v = _VARIANT()
        res = None
        if get_prop(elem_ptr, pid, ctypes.byref(v)) == 0 and v.vt == 11:
            res = ctypes.c_short(v.val & 0xFFFF).value != 0
        oleaut32.VariantClear(ctypes.byref(v))
        return res

    def _prop_str(pid: int) -> str:
        v = _VARIANT()
        res = ""
        if get_prop(elem_ptr, pid, ctypes.byref(v)) == 0 and v.vt == 8 and v.val:
            res = ctypes.wstring_at(v.val).strip().lower()
        oleaut32.VariantClear(ctypes.byref(v))
        return res

    ctrl_type = _prop_int(30003)       # UIA_ControlTypePropertyId
    is_text_edit = _prop_bool(30150)   # UIA_IsTextEditPatternAvailablePropertyId
    is_value = _prop_bool(30043)       # UIA_IsValuePatternAvailablePropertyId
    is_readonly = _prop_bool(30046)    # UIA_ValueIsReadOnlyPropertyId
    aria_role = _prop_str(30101)       # UIA_AriaRolePropertyId

    # 50004 = Edit (HTML <input>, <textarea>, contenteditable, Discord, WhatsApp, VS Code, Notepad)
    if ctrl_type == 50004 and is_readonly is not True:
        return True, ctrl_type, aria_role, is_readonly
    # WinUI3 / modern editable text controls
    if is_text_edit is True and is_readonly is not True:
        return True, ctrl_type, aria_role, is_readonly
    # Web / Electron ARIA editable roles (ProseMirror, Lexical, TipTap, Slate, ChatGPT, Antigravity)
    if aria_role in _EDITABLE_ARIA_ROLES and is_readonly is not True:
        return True, ctrl_type, aria_role, is_readonly
    # Editable ComboBox (50003)
    if ctrl_type == 50003 and is_value is True and is_readonly is not True:
        return True, ctrl_type, aria_role, is_readonly
    # Document (50030): Word (OpusApp) or editable document controls
    if ctrl_type == 50030:
        if fg_class == "opusapp" or (is_value is True and is_readonly is False):
            return True, ctrl_type, aria_role, is_readonly

    return False, ctrl_type, aria_role, is_readonly


def _uia_check_elem_or_ancestors(uia_ptr: int, elem_ptr: int, fg_class: str):
    """Check focused element and up to 3 ancestor nodes (for rich-text contenteditable children)."""
    editable, ctrl_type, aria_role, is_readonly = _uia_inspect_element(elem_ptr, fg_class)
    if editable:
        return True, ctrl_type, aria_role

    if ctrl_type not in _RICH_TEXT_CHILD_TYPES or is_readonly is True:
        return False, ctrl_type, aria_role

    walker = ctypes.c_void_p()
    try:
        get_walker = _vtable_fn(uia_ptr, 14, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        if get_walker(uia_ptr, ctypes.byref(walker)) != 0 or not walker.value:
            return False, ctrl_type, aria_role

        get_parent = _vtable_fn(
            walker.value, 3, ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
        )
        cur_ptr = elem_ptr
        owned_cur = False
        for _ in range(6):
            parent = ctypes.c_void_p()
            hr = get_parent(walker.value, cur_ptr, ctypes.byref(parent))
            if owned_cur:
                _release_com(cur_ptr)
                owned_cur = False
            if hr != 0 or not parent.value:
                break
            p_edit, p_type, p_role, _ = _uia_inspect_element(parent.value, fg_class)
            if p_edit:
                _release_com(parent.value)
                return True, p_type, p_role
            if p_type in (50030, 50032):  # Stop at Document / Window boundary
                _release_com(parent.value)
                break
            cur_ptr = parent.value
            owned_cur = True
        if owned_cur:
            _release_com(cur_ptr)
    finally:
        _release_com(walker.value)

    return False, ctrl_type, aria_role


def _uia_has_editable_focus(fg_hwnd: int, fg_class: str) -> Optional[bool]:
    """Query Windows UI Automation focused element via pure ctypes COM.
    Handles Chromium/Electron/WebView2 lazy accessibility tree wake-up with quick retries,
    and allows opaque UIA frameworks like WhatsApp Desktop (`windowsclient`).
    Returns True if focused element is editable, False if not, or None if UIA unavailable."""
    global _last_focus_debug
    uia = ctypes.c_void_p()
    should_uninit = False
    try:
        hr_init = ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
        should_uninit = hr_init in (0, 1)  # S_OK or S_FALSE

        hr = ole32.CoCreateInstance(
            ctypes.byref(_CLSID_CUIAutomation),
            None,
            1,
            ctypes.byref(_IID_IUIAutomation),
            ctypes.byref(uia),
        )
        if hr != 0 or not uia.value:
            _last_focus_debug = f"fg={fg_class} uia_create_failed=0x{hr & 0xFFFFFFFF:x}"
            return None

        get_focused = _vtable_fn(uia.value, 8, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        elem_from_hwnd = _vtable_fn(
            uia.value, 6, ctypes.c_long, wintypes.HWND, ctypes.POINTER(ctypes.c_void_p)
        )

        # Chromium / Electron / WebView2 initialize their UIA tree lazily on the FIRST query.
        # If attempt 0 returns a concrete non-text control (Button/Link/Tab), exit immediately.
        retry_delays = (0.0, 0.04, 0.08, 0.12)
        last_ctrl_type = 0
        last_role = ""

        for attempt, delay in enumerate(retry_delays):
            if delay > 0:
                time.sleep(delay)

            if attempt == 1 and fg_hwnd:
                fg_elem = ctypes.c_void_p()
                if elem_from_hwnd(uia.value, fg_hwnd, ctypes.byref(fg_elem)) == 0 and fg_elem.value:
                    _release_com(fg_elem.value)

            elem = ctypes.c_void_p()
            hr_f = get_focused(uia.value, ctypes.byref(elem))
            if hr_f != 0 or not elem.value:
                last_ctrl_type = 0
                last_role = ""
                continue

            try:
                editable, ctrl_type, aria_role = _uia_check_elem_or_ancestors(
                    uia.value, elem.value, fg_class
                )
            finally:
                _release_com(elem.value)

            last_ctrl_type = ctrl_type
            last_role = aria_role

            if editable:
                _last_focus_debug = (
                    f"ok fg={fg_class} ctrl={ctrl_type} role={aria_role!r} attempt={attempt}"
                )
                return True

            # Opaque UIA apps (e.g. WhatsApp Desktop `windowsclient`) return Window/Pane
            # even when the chat input is focused.
            if fg_class in _OPAQUE_UIA_CLASSES and ctrl_type in _CONTAINER_CTRL_TYPES:
                _last_focus_debug = (
                    f"ok_opaque fg={fg_class} ctrl={ctrl_type} role={aria_role!r}"
                )
                return True

            if ctrl_type not in _CONTAINER_CTRL_TYPES:
                _last_focus_debug = (
                    f"blocked fg={fg_class} ctrl={ctrl_type} role={aria_role!r} attempt={attempt}"
                )
                return False

        _last_focus_debug = (
            f"blocked fg={fg_class} ctrl={last_ctrl_type} role={last_role!r} retries={len(retry_delays) - 1}"
        )
        return False
    except Exception as exc:
        _last_focus_debug = f"uia_exc fg={fg_class} err={exc}"
        return None
    finally:
        _release_com(uia.value)
        if should_uninit:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def has_active_text_input() -> bool:
    """Return True if a text box, editor, or terminal currently has keyboard focus."""
    global _last_focus_debug
    try:
        fg = user32.GetForegroundWindow()
        if not fg:
            _last_focus_debug = "no_foreground_window"
            return False

        fg_class = _get_window_class(fg)
        if fg_class in _NON_TEXT_WINDOW_CLASSES:
            _last_focus_debug = f"non_text_window fg={fg_class}"
            return False

        if any(k in fg_class for k in _KNOWN_TEXT_CLASSES):
            _last_focus_debug = f"ok_fg_class fg={fg_class}"
            return True

        # Fast Win32 check: classic caret or known terminal/editor class
        tid = user32.GetWindowThreadProcessId(fg, None)
        gui = GUITHREADINFO()
        gui.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(tid, ctypes.byref(gui)):
            if gui.hwndCaret:
                _last_focus_debug = f"ok_caret fg={fg_class}"
                return True
            if (gui.rcCaret.right - gui.rcCaret.left) > 0 or (gui.rcCaret.bottom - gui.rcCaret.top) > 0:
                _last_focus_debug = f"ok_rc_caret fg={fg_class}"
                return True
            focus_class = _get_window_class(gui.hwndFocus)
            if any(k in focus_class for k in _KNOWN_TEXT_CLASSES):
                _last_focus_debug = f"ok_focus_class fg={fg_class} focus={focus_class}"
                return True

        # Modern Chromium / Electron / WinUI3 / Office check via Windows UI Automation
        uia_res = _uia_has_editable_focus(fg, fg_class)
        if uia_res is not None:
            return uia_res

        return True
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
