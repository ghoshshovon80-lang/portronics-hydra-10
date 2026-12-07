"""Passive global hotkey watcher for disconnecting software RGB control.

Watches for `Fn + Esc` (Hydra 10 emits VK_OEM_3 on its 65% layer, plus OEM Fn+Esc
and Ctrl+Alt+Esc fallbacks) via a non-blocking WH_KEYBOARD_LL hook on Windows.
Never consumes, blocks, or alters any typing events—keyboard input to Windows
remains 100% uninterrupted.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
import time
from PySide6.QtCore import QObject, Signal

HOTKEY_MODES = (
    ("fn_esc", "Fn + Esc (or Ctrl + Alt + Esc) — single press"),
    ("double_fn_esc", "Fn + Esc double-tap (keeps single backtick safe)"),
    ("ctrl_alt_esc", "Ctrl + Alt + Esc only"),
    ("off", "Disabled"),
)


if sys.platform == "win32":
    WH_KEYBOARD_LL = 13
    HC_ACTION = 0
    LLKHF_INJECTED = 0x10
    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    WM_SYSKEYDOWN = 0x0104
    WM_SYSKEYUP = 0x0105
    WM_QUIT = 0x0012

    VK_ESCAPE = 0x1B
    VK_OEM_3 = 0xC0  # ` / ~ (sent by Hydra 10 Fn + Esc in both wired & 2.4G modes)
    CTRL_VKS = {0x11, 0xA2, 0xA3}
    ALT_VKS = {0x12, 0xA4, 0xA5}
    SHIFT_VKS = {0x10, 0xA0, 0xA1}
    OEM_FN_SCANS = {0x63, 0x163}

    ULONG_PTR = ctypes.c_void_p

    class _KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    _HOOKPROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _user32.SetWindowsHookExW.restype = wintypes.HHOOK
    _user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _user32.CallNextHookEx.restype = wintypes.LPARAM
    _user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE


class SoftwareDisconnectWatcher(QObject):
    """Emits `disconnectTriggered` when Fn + Esc (or Ctrl+Alt+Esc) is pressed."""

    disconnectTriggered = Signal(str)

    def __init__(self, parent=None, mode: str = "fn_esc"):
        super().__init__(parent)
        self.mode = mode
        self._active = False  # armed while streaming is active
        self._thread: threading.Thread | None = None
        self._tid: int = 0
        self._hook = None
        self._proc = None
        self._ctrl = False
        self._alt = False
        self._shift = False
        self._fn = False
        self._last_tap = 0.0
        self._last_fire = 0.0

    def set_mode(self, mode: str) -> None:
        valid = {m for m, _ in HOTKEY_MODES}
        self.mode = mode if mode in valid else "fn_esc"

    def set_armed(self, armed: bool) -> None:
        self._active = armed

    def start(self) -> None:
        if sys.platform != "win32" or (self._thread and self._thread.is_alive()):
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="hydra-hotkey")
        self._thread.start()

    def stop(self) -> None:
        if sys.platform != "win32":
            return
        tid = self._tid
        if tid:
            try:
                _user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(1.5)
        self._thread = None
        self._tid = 0

    def _matches_event(self, vk: int, scan: int) -> str | None:
        if self.mode == "off" or not self._active:
            return None

        # Always recognize universal non-conflicting Ctrl+Alt+Esc fallback
        if self._ctrl and self._alt and vk == VK_ESCAPE:
            return "Ctrl + Alt + Esc"

        # Hardware-reported Fn + Esc (e.g. laptops / vendor scancodes reporting Fn)
        if self._fn and vk == VK_ESCAPE and not self._ctrl and not self._alt:
            return "Fn + Esc"

        # Hydra 10 65% layer: Fn + Esc emits VK_OEM_3 (grave/backtick) when no Ctrl/Alt/Shift
        if vk == VK_OEM_3 and not self._ctrl and not self._alt and not self._shift:
            if self.mode == "fn_esc":
                return "Fn + Esc"
            if self.mode == "double_fn_esc":
                now = time.monotonic()
                if now - self._last_tap <= 0.65:
                    self._last_tap = 0.0
                    return "Fn + Esc (double-tap)"
                self._last_tap = now
        return None

    def _run(self) -> None:
        self._tid = int(_kernel32.GetCurrentThreadId())
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        def _cb(nCode: int, wParam: int, lParam: int):
            if nCode == HC_ACTION and lParam:
                st = ctypes.cast(lParam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if not (st.flags & LLKHF_INJECTED):
                    vk = int(st.vkCode)
                    scan = int(st.scanCode)
                    is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    is_up = wParam in (WM_KEYUP, WM_SYSKEYUP)
                    if vk in CTRL_VKS:
                        self._ctrl = is_down if (is_down or is_up) else self._ctrl
                    elif vk in ALT_VKS:
                        self._alt = is_down if (is_down or is_up) else self._alt
                    elif vk in SHIFT_VKS:
                        self._shift = is_down if (is_down or is_up) else self._shift
                    elif vk == 0xFF or scan in OEM_FN_SCANS:
                        self._fn = is_down if (is_down or is_up) else self._fn
                    elif is_down:
                        trigger = self._matches_event(vk, scan)
                        if trigger:
                            now = time.monotonic()
                            if now - self._last_fire >= 0.5:
                                self._last_fire = now
                                self.disconnectTriggered.emit(trigger)
            return _user32.CallNextHookEx(None, nCode, wParam, lParam)

        self._proc = _HOOKPROC(_cb)
        self._hook = _user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._proc, _kernel32.GetModuleHandleW(None), 0
        )
        if not self._hook:
            return
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hook:
                _user32.UnhookWindowsHookEx(self._hook)
                self._hook = None
            self._proc = None
