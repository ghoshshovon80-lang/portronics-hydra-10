"""Background Windows automation helpers:
- Per-App foreground window detection
- Software idle sleep / auto-dim via GetLastInputInfo
- System load & temperature monitor
- Passive non-blocking reactive typing heatmap watcher
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal

from backend import rgb_controller as core
from hydra_ui import remap

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    WH_KEYBOARD_LL = 13
    HC_ACTION = 0
    LLKHF_INJECTED = 0x10
    WM_KEYDOWN = 0x0100
    WM_SYSKEYDOWN = 0x0104
    WM_QUIT = 0x0012

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    class _KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [
            ("vkCode", wintypes.DWORD),
            ("scanCode", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_void_p),
        ]

    _HOOKPROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LASTINPUTINFO)]
    _user32.GetLastInputInfo.restype = wintypes.BOOL
    _kernel32.GetTickCount.restype = wintypes.DWORD
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    _user32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _user32.SetWindowsHookExW.restype = wintypes.HHOOK
    _user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _user32.CallNextHookEx.restype = wintypes.LPARAM
    _user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT
    ]
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def get_foreground_app() -> tuple[str, str]:
    """Return (exe_basename, window_title) for the active foreground window."""
    if sys.platform != "win32":
        return "", ""
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return "", ""

    title = ""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value

    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe_name = ""
    if pid.value:
        handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if handle:
            try:
                size = wintypes.DWORD(512)
                path_buf = ctypes.create_unicode_buffer(512)
                if _kernel32.QueryFullProcessImageNameW(handle, 0, path_buf, ctypes.byref(size)):
                    exe_name = os.path.basename(path_buf.value)
            finally:
                _kernel32.CloseHandle(handle)
        if not exe_name:
            try:
                import psutil

                exe_name = psutil.Process(int(pid.value)).name()
            except Exception:
                pass
    return exe_name, title


def list_running_apps() -> list[str]:
    """Return sorted unique executable names of running processes."""
    names: set[str] = set()
    try:
        import psutil

        for proc in psutil.process_iter(["name"]):
            name = (proc.info.get("name") or "").strip()
            if name and name.lower().endswith(".exe"):
                names.add(name)
    except Exception:
        pass
    return sorted(names, key=str.lower)


def get_idle_seconds() -> float:
    """Return seconds since last keyboard or mouse input on Windows."""
    if sys.platform != "win32":
        return 0.0
    lii = _LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if not _user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    now_ms = _kernel32.GetTickCount()
    # Handle 49.7-day 32-bit tick wrap cleanly
    elapsed_ms = (now_ms - lii.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


class ForegroundAppMonitor(QObject):
    """Polls active foreground app and emits when the executable changes."""

    foregroundChanged = Signal(str, str)  # exe_name, window_title

    def __init__(self, parent=None, interval_ms: int = 750):
        super().__init__(parent)
        self._last_exe = ""
        self._last_title = ""
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._poll)

    def start(self):
        self._poll()
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _poll(self):
        exe, title = get_foreground_app()
        if exe != self._last_exe or title != self._last_title:
            self._last_exe = exe
            self._last_title = title
            self.foregroundChanged.emit(exe, title)


class IdleMonitor(QObject):
    """Software-side idle dim/sleep controller using Windows GetLastInputInfo."""

    idleStateChanged = Signal(bool, float)  # is_idle, brightness_multiplier

    def __init__(self, parent=None):
        super().__init__(parent)
        self.timeout_min: int = 0
        self.action: str = "dim"
        self._is_idle = False
        self._suppressed = False
        self._unsuppressed_at = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    @property
    def suppressed(self) -> bool:
        return self._suppressed

    def set_suppressed(self, suppressed: bool) -> None:
        suppressed = bool(suppressed)
        if suppressed == self._suppressed:
            return
        self._suppressed = suppressed
        if suppressed:
            if self._is_idle:
                self._is_idle = False
            self.idleStateChanged.emit(False, 1.0)
        else:
            self._unsuppressed_at = time.monotonic()

    def configure(self, timeout_min: int, action: str) -> None:
        self.timeout_min = max(0, int(timeout_min))
        self.action = action if action in ("dim", "off") else "dim"
        if self._suppressed:
            return
        if self.timeout_min == 0 and self._is_idle:
            self._is_idle = False
            self.idleStateChanged.emit(False, 1.0)
        elif self._is_idle:
            mult = 0.0 if self.action == "off" else 0.15
            self.idleStateChanged.emit(True, mult)

    def current_idle_seconds(self) -> float:
        if self._suppressed:
            return 0.0
        since_resume = max(0.0, time.monotonic() - self._unsuppressed_at)
        return min(get_idle_seconds(), since_resume)

    def _poll(self):
        if self._suppressed or self.timeout_min <= 0:
            return
        idle_s = self.current_idle_seconds()
        threshold_s = self.timeout_min * 60.0
        now_idle = idle_s >= threshold_s
        if now_idle != self._is_idle:
            self._is_idle = now_idle
            mult = (0.0 if self.action == "off" else 0.15) if now_idle else 1.0
            self.idleStateChanged.emit(now_idle, mult)


class SystemMonitorWorker:
    """Polls CPU load and thermal sensors (if exposed) on a background thread."""

    def __init__(self, state: core.LightingState):
        self.state = state
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.cpu_pct: float = 0.0
        self.ram_pct: float = 0.0
        self.temp_c: float | None = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="hydra-sysmon")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(1.5)

    def _read_temp(self) -> float | None:
        # Try WMI MSAcpi_ThermalZoneTemperature (standard Windows ACPI) or LibreHardwareMonitor
        try:
            import wmi  # type: ignore

            try:
                c = wmi.WMI(namespace=r"root\LibreHardwareMonitor")
                temps = [s.Value for s in c.Sensor() if s.SensorType == "Temperature" and "CPU" in s.Name]
                if temps:
                    return float(max(temps))
            except Exception:
                pass
            try:
                c = wmi.WMI(namespace=r"root\wmi")
                zones = c.MSAcpi_ThermalZoneTemperature()
                if zones:
                    kelvin_tenths = max(float(z.CurrentTemperature) for z in zones)
                    celsius = (kelvin_tenths / 10.0) - 273.15
                    if 15.0 < celsius < 120.0:
                        return celsius
            except Exception:
                pass
        except Exception:
            pass
        return None

    def _run(self):
        smoothed = 0.0
        try:
            import psutil

            psutil.cpu_percent(interval=None)
        except Exception:
            psutil = None

        while not self._stop.is_set():
            cpu = 0.0
            ram = 0.0
            if psutil is not None:
                try:
                    cpu = float(psutil.cpu_percent(interval=None))
                    ram = float(psutil.virtual_memory().percent)
                except Exception:
                    pass
            temp = self._read_temp()
            self.cpu_pct = cpu
            self.ram_pct = ram
            self.temp_c = temp
            self.state.sysmon_temp = temp

            metric = self.state.sysmon_metric
            if metric == "cpu_temp" and temp is not None:
                target = max(0.0, min(1.0, (temp - 35.0) / 55.0))
            elif metric == "auto" and temp is not None:
                temp_norm = max(0.0, min(1.0, (temp - 35.0) / 55.0))
                target = max(cpu / 100.0, temp_norm)
            else:
                target = max(0.0, min(1.0, (cpu * 0.8 + ram * 0.2) / 100.0))

            smoothed = smoothed * 0.6 + target * 0.4
            self.state.sysmon_load = smoothed
            self._stop.wait(0.8)


class ReactiveTypingWatcher(QObject):
    """Passive, non-blocking keystroke listener for Reactive / Typing Heatmap RGB."""

    def __init__(self, state: core.LightingState, parent=None):
        super().__init__(parent)
        self.state = state
        self._vk_to_leds: dict[int, list[int]] = {}
        for led, vk in remap.KEY_VK.items():
            if vk is not None:
                self._vk_to_leds.setdefault(vk, []).append(led)
        # Merge generic Shift/Ctrl/Alt aliases so typing feels responsive
        for generic, specific in ((0x10, 0xA0), (0x11, 0xA2), (0x12, 0xA4)):
            if specific in self._vk_to_leds:
                self._vk_to_leds[generic] = self._vk_to_leds[specific]

        self._thread: threading.Thread | None = None
        self._tid: int = 0
        self._hook = None
        self._proc = None
        self._active = False

        self._decay_timer = QTimer(self)
        self._decay_timer.setInterval(120)
        self._decay_timer.timeout.connect(self._decay_heat)

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def set_enabled(self, enabled: bool) -> None:
        self._active = enabled
        if enabled:
            self.start()
            self._decay_timer.start()
        else:
            self._decay_timer.stop()
            self.stop()

    def start(self) -> None:
        if sys.platform != "win32" or self.running:
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="hydra-reactive")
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

    def _decay_heat(self) -> None:
        if not self.state.reactive_heat:
            return
        now = time.perf_counter()
        to_del = [k for k, ts in self.state.reactive_hits.items() if now - ts > 3.0]
        for k in to_del:
            self.state.reactive_hits.pop(k, None)
        for led in list(self.state.reactive_heat):
            val = self.state.reactive_heat[led] * 0.94
            if val < 0.02:
                self.state.reactive_heat.pop(led, None)
            else:
                self.state.reactive_heat[led] = val

    def _run(self) -> None:
        self._tid = int(_kernel32.GetCurrentThreadId())
        msg = wintypes.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

        def _cb(nCode: int, wParam: int, lParam: int):
            if nCode == HC_ACTION and lParam and self._active:
                st = ctypes.cast(lParam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if not (st.flags & LLKHF_INJECTED) and wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    leds = self._vk_to_leds.get(int(st.vkCode))
                    if leds:
                        now = time.perf_counter()
                        for led in leds:
                            self.state.reactive_hits[led] = now
                            cur = self.state.reactive_heat.get(led, 0.0)
                            self.state.reactive_heat[led] = min(1.0, cur + 0.28)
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
