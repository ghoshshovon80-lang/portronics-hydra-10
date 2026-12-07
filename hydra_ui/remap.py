"""Host-side key remapping for Windows.

The Hydra 10 does not store remaps or macros in firmware, and its verified
receiver protocol is lighting-only. This module therefore implements a
*host-side* remapper: a low-level Windows keyboard hook that runs only while
Hydra 10 RGB is open. Nothing is written to the keyboard.

Only Windows is supported. The hook is disabled by default and is stopped when
the app closes.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import threading
from ctypes import wintypes
from pathlib import Path

from backend import rgb_controller as core
from hydra_ui.profiles import app_dir

# --------------------------------------------------------------------------
# Windows constants
# --------------------------------------------------------------------------
WH_KEYBOARD_LL = 13
HC_ACTION = 0
LLKHF_INJECTED = 0x10
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_QUIT = 0x0012

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

ULONG_PTR = ctypes.c_void_p


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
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


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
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


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HOOKPROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = wintypes.LPARAM
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT
]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = wintypes.LPARAM
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


# --------------------------------------------------------------------------
# Physical keys -> Windows virtual-key codes
# --------------------------------------------------------------------------
_PUNCT = {
    "'": 0xDE,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "=": 0xBB,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
}

_SPECIAL = {
    "Esc": 0x1B,
    "Tab": 0x09,
    "Caps": 0x14,
    "Space": 0x20,
    "Backspace": 0x08,
    "Enter": 0x0D,
    "Up": 0x26,
    "Down": 0x28,
    "Left": 0x25,
    "Right": 0x27,
    "Home": 0x24,
    "Del": 0x2E,
    "PgUp": 0x21,
    "PgDn": 0x22,
    "Win": 0x5B,
}

_EXTENDED = {
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E,  # nav/edit
    0x5B, 0x5C, 0x5D,  # Windows/menu
    0xAD, 0xAE, 0xAF, 0xB0, 0xB1, 0xB2, 0xB3,  # media/volume
}

MEDIA_VK = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
    "mute": 0xAD,
    "volume_up": 0xAF,
    "volume_down": 0xAE,
}

MEDIA_LABELS = {
    "play_pause": "Play / Pause",
    "next": "Next track",
    "previous": "Previous track",
    "stop": "Stop",
    "mute": "Mute",
    "volume_up": "Volume up",
    "volume_down": "Volume down",
}

_SHORTCUT_MODIFIERS = {
    "ctrl": 0xA2,
    "control": 0xA2,
    "shift": 0xA0,
    "alt": 0xA4,
    "win": 0x5B,
    "windows": 0x5B,
}


def parse_shortcut(text: str) -> list[int] | None:
    """Parse "Ctrl+Shift+Esc" into virtual-key codes, or None if invalid."""
    parts = [p.strip() for p in str(text).split("+") if p.strip()]
    if not parts:
        return None
    codes: list[int] = []
    for part in parts:
        low = part.lower()
        if low in _SHORTCUT_MODIFIERS:
            codes.append(_SHORTCUT_MODIFIERS[low])
            continue
        name = part.upper() if len(part) == 1 else part
        vk = TARGET_VK.get(name)
        if vk is None:
            return None
        codes.append(vk)
    if all(code in _SHORTCUT_MODIFIERS.values() for code in codes):
        return None
    return codes


def key_display(key: core.Key) -> str:
    if key.label in ("Shift", "Ctrl", "Alt"):
        side = "Left" if key.x < 6 else "Right"
        return f"{side} {key.label}"
    return key.label


def _vk_for_key(key: core.Key) -> int | None:
    label = key.label
    if len(label) == 1 and label.isalpha():
        return ord(label.upper())
    if len(label) == 1 and label.isdigit():
        return ord(label)
    if label in _PUNCT:
        return _PUNCT[label]
    if label in _SPECIAL:
        return _SPECIAL[label]
    if label == "Shift":
        return 0xA0 if key.x < 6 else 0xA1
    if label == "Ctrl":
        return 0xA2 if key.x < 6 else 0xA3
    if label == "Alt":
        return 0xA4 if key.x < 6 else 0xA5
    return None  # Fn is handled by the keyboard firmware


# LED -> virtual key (None for Fn)
KEY_VK: dict[int, int | None] = {key.led: _vk_for_key(key) for key in core.KEYS}
KEY_BY_LED: dict[int, core.Key] = {key.led: key for key in core.KEYS}

# Friendly target names for "remap to key" actions.
TARGET_VK: dict[str, int] = {}
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    TARGET_VK[_c] = ord(_c)
for _c, _vk in _PUNCT.items():
    TARGET_VK[_c] = _vk
for _name, _vk in _SPECIAL.items():
    TARGET_VK[_name] = _vk
TARGET_VK.update(
    {
        "Left Shift": 0xA0,
        "Right Shift": 0xA1,
        "Left Ctrl": 0xA2,
        "Right Ctrl": 0xA3,
        "Left Alt": 0xA4,
        "Right Alt": 0xA5,
        "F1": 0x70,
        "F2": 0x71,
        "F3": 0x72,
        "F4": 0x73,
        "F5": 0x74,
        "F6": 0x75,
        "F7": 0x76,
        "F8": 0x77,
        "F9": 0x78,
        "F10": 0x79,
        "F11": 0x7A,
        "F12": 0x7B,
    }
)

TARGET_NAMES = sorted(TARGET_VK, key=lambda n: (len(n) > 1, n))


# --------------------------------------------------------------------------
# Binding storage
# --------------------------------------------------------------------------
BINDINGS_PATH = app_dir() / "bindings.json"


def load_bindings() -> dict[str, dict]:
    try:
        data = json.loads(BINDINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    raw = data.get("bindings", data) if isinstance(data, dict) else {}
    out: dict[str, dict] = {}
    if isinstance(raw, dict):
        for led, action in raw.items():
            try:
                int(str(led), 0)
            except ValueError:
                continue
            if isinstance(action, dict) and action.get("type"):
                out[str(led).lower()] = action
    return out


def save_bindings(bindings: dict[str, dict]):
    BINDINGS_PATH.write_text(
        json.dumps({"bindings": bindings}, indent=2), encoding="utf-8"
    )


def describe_action(action: dict) -> str:
    kind = action.get("type", "")
    value = str(action.get("value", ""))
    if kind == "key":
        return f"Key → {value}"
    if kind == "text":
        short = value if len(value) <= 24 else value[:21] + "…"
        return f"Text → {short}"
    if kind == "shortcut":
        return f"Shortcut → {value}"
    if kind == "launch":
        return f"Open → {Path(value).name or value}"
    if kind == "media":
        return f"Media → {MEDIA_LABELS.get(value, value)}"
    if kind == "disable":
        return "Disabled"
    return kind or "—"


# --------------------------------------------------------------------------
# Hook engine
# --------------------------------------------------------------------------
class RemapEngine:
    """Global low-level keyboard hook. Off by default."""

    def __init__(self):
        self._enabled = False
        self._actions: dict[int, dict] = {}
        self._pressed: dict[int, bool] = {}
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._hook = None
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._callback_ref = HOOKPROC(self._callback)
        self.error: str | None = None

    # -- public -----------------------------------------------------------
    @property
    def active(self) -> bool:
        return bool(self._enabled and self._thread and self._thread.is_alive())

    def set_bindings(self, bindings: dict[str, dict]):
        actions: dict[int, dict] = {}
        for led_hex, action in bindings.items():
            try:
                led = int(str(led_hex), 0)
            except ValueError:
                continue
            vk = KEY_VK.get(led)
            if vk:
                actions[vk] = action
        self._actions = actions

    def start(self) -> bool:
        if self.active:
            return True
        self.error = None
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="hydra-remap")
        self._thread.start()
        self._ready.wait(2.0)
        if self.error or not self._hook:
            self._enabled = False
            return False
        self._enabled = True
        return True

    def stop(self):
        self._enabled = False
        self._pressed.clear()
        self._stop.set()
        if self._thread and self._thread.is_alive():
            if self._thread_id:
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2.0)
            if self._thread.is_alive() and self._thread_id:
                user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
                self._thread.join(1.0)
        self._thread = None
        self._thread_id = None
        self._hook = None

    # -- hook thread ------------------------------------------------------
    def _run(self):
        try:
            self._thread_id = int(kernel32.GetCurrentThreadId())
            msg = wintypes.MSG()
            # Create this thread's message queue before stop() can post to it.
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self._hook = user32.SetWindowsHookExW(
                WH_KEYBOARD_LL, self._callback_ref, kernel32.GetModuleHandleW(None), 0
            )
            if not self._hook:
                self.error = f"SetWindowsHookEx failed (error {ctypes.get_last_error()})"
                return
            self._ready.set()
            while not self._stop.is_set():
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook:
                user32.UnhookWindowsHookEx(self._hook)
                self._hook = None
            self._ready.set()

    def _callback(self, n_code, w_param, l_param):
        if n_code == HC_ACTION and self._enabled:
            info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if not (info.flags & LLKHF_INJECTED):
                action = self._actions.get(info.vkCode)
                if action is not None:
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        if not self._pressed.get(info.vkCode):
                            self._pressed[info.vkCode] = True
                            self._perform(action)
                    elif w_param in (WM_KEYUP, WM_SYSKEYUP):
                        self._pressed[info.vkCode] = False
                    return 1
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    # -- injection --------------------------------------------------------
    @staticmethod
    def _send(vk: int = 0, scan: int = 0, flags: int = 0):
        inp = INPUT(
            type=INPUT_KEYBOARD,
            u=_INPUTUNION(ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags)),
        )
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _tap(self, vk: int):
        flags = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED else 0
        self._send(vk=vk, flags=flags)
        self._send(vk=vk, flags=flags | KEYEVENTF_KEYUP)

    def _type_text(self, text: str):
        units = text.encode("utf-16-le")
        for i in range(0, len(units) - 1, 2):
            code = units[i] | (units[i + 1] << 8)
            self._send(scan=code, flags=KEYEVENTF_UNICODE)
            self._send(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)

    def _perform(self, action: dict):
        try:
            kind = action.get("type")
            value = str(action.get("value", ""))
            if kind == "key":
                vk = TARGET_VK.get(value)
                if vk:
                    self._tap(vk)
            elif kind == "text":
                if value:
                    self._type_text(value)
            elif kind == "shortcut":
                codes = parse_shortcut(value)
                if codes:
                    mods, main = codes[:-1], codes[-1]
                    for mod in mods:
                        self._send(
                            vk=mod,
                            flags=KEYEVENTF_EXTENDEDKEY if mod in _EXTENDED else 0,
                        )
                    self._tap(main)
                    for mod in reversed(mods):
                        self._send(
                            vk=mod,
                            flags=(KEYEVENTF_EXTENDEDKEY if mod in _EXTENDED else 0)
                            | KEYEVENTF_KEYUP,
                        )
            elif kind == "media":
                vk = MEDIA_VK.get(value)
                if vk:
                    self._tap(vk)
            elif kind == "launch":
                if value:
                    if os.path.exists(value):
                        os.startfile(value)  # noqa: S606 - user-selected path
                    else:
                        subprocess.Popen(value, shell=True)
        except Exception as exc:  # never let the hook crash the app
            self.error = str(exc)
