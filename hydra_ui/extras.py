"""Optional host-side screen and audio samplers used by the Qt GUI."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
import time

from backend import rgb_controller as core


class _Win32ScreenGrabber:
    """Fast low-overhead Win32 GDI StretchBlt sampler into a 36x10 DIBSection."""

    W = 36
    H = 10

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Win32 GDI grabber is Windows-only")

        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        self._configure_prototypes()

        self._hdc_screen = None
        self._hdc_mem = None
        self._hbmp = None
        self._old_bmp = None
        self._bits_ptr = ctypes.c_void_p()
        self._buf_type = ctypes.c_ubyte * (self.W * self.H * 4)
        self._screen_w = 0
        self._screen_h = 0
        self._init_gdi()

    def _configure_prototypes(self) -> None:
        u, g = self._user32, self._gdi32
        u.GetSystemMetrics.argtypes = [ctypes.c_int]
        u.GetSystemMetrics.restype = ctypes.c_int
        u.GetDC.argtypes = [wintypes.HWND]
        u.GetDC.restype = wintypes.HDC
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u.ReleaseDC.restype = ctypes.c_int

        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.DeleteDC.argtypes = [wintypes.HDC]
        g.DeleteDC.restype = wintypes.BOOL
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteObject.restype = wintypes.BOOL
        g.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
        g.SetStretchBltMode.restype = ctypes.c_int
        g.StretchBlt.argtypes = [
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.DWORD,
        ]
        g.StretchBlt.restype = wintypes.BOOL
        g.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        g.CreateDIBSection.restype = wintypes.HBITMAP

    def _init_gdi(self) -> None:
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = self.W
        bmi.biHeight = -self.H  # top-down DIB
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0  # BI_RGB

        self._hdc_screen = self._user32.GetDC(None)
        if not self._hdc_screen:
            raise RuntimeError("GetDC(None) failed")
        self._hdc_mem = self._gdi32.CreateCompatibleDC(self._hdc_screen)
        if not self._hdc_mem:
            self.close()
            raise RuntimeError("CreateCompatibleDC failed")
        self._hbmp = self._gdi32.CreateDIBSection(
            self._hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(self._bits_ptr), None, 0
        )
        if not self._hbmp or not self._bits_ptr.value:
            self.close()
            raise RuntimeError("CreateDIBSection failed")
        self._old_bmp = self._gdi32.SelectObject(self._hdc_mem, self._hbmp)
        # HALFTONE = 4 gives smooth area-averaged colour sampling instead of nearest-pixel aliasing
        self._gdi32.SetStretchBltMode(self._hdc_mem, 4)
        self._raw = self._buf_type.from_address(self._bits_ptr.value)

    def grab_into(self, offsets: list[int]) -> list[tuple[int, int, int]]:
        w = self._user32.GetSystemMetrics(0) or 1920
        h = self._user32.GetSystemMetrics(1) or 1080
        ok = self._gdi32.StretchBlt(
            self._hdc_mem, 0, 0, self.W, self.H,
            self._hdc_screen, 0, 0, w, h,
            0x00CC0020,  # SRCCOPY
        )
        if not ok:
            raise RuntimeError("StretchBlt failed")
        raw = self._raw
        return [(raw[off + 2], raw[off + 1], raw[off]) for off in offsets]

    def close(self) -> None:
        if self._hdc_mem:
            if self._old_bmp:
                try:
                    self._gdi32.SelectObject(self._hdc_mem, self._old_bmp)
                except Exception:
                    pass
                self._old_bmp = None
            try:
                self._gdi32.DeleteDC(self._hdc_mem)
            except Exception:
                pass
            self._hdc_mem = None
        if self._hbmp:
            try:
                self._gdi32.DeleteObject(self._hbmp)
            except Exception:
                pass
            self._hbmp = None
        if self._hdc_screen:
            try:
                self._user32.ReleaseDC(None, self._hdc_screen)
            except Exception:
                pass
            self._hdc_screen = None

    def __del__(self) -> None:
        self.close()


class ScreenSampler:
    """Samples the primary display into 68 key colours (local only)."""

    CACHE_TTL_S = 0.016  # ~60 Hz cap for wired USB, near-zero CPU via Win32 DIB StretchBlt

    def __init__(self):
        self._cache: list[tuple[int, int, int]] = []
        self._t = 0.0
        self._lock = threading.Lock()
        self._coords = [
            (min(35, int(key.col * 35)), min(9, key.row * 2)) for key in core.KEYS
        ]
        self._offsets = [(y * 36 + x) * 4 for x, y in self._coords]
        self._gdi: _Win32ScreenGrabber | None = None
        self._gdi_failed = sys.platform != "win32"

    @staticmethod
    def available() -> bool:
        if sys.platform == "win32":
            return True
        try:
            import PIL.ImageGrab  # noqa: F401
            return True
        except Exception:
            return False

    def close(self) -> None:
        with self._lock:
            if self._gdi is not None:
                self._gdi.close()
                self._gdi = None

    def sample(self) -> list[tuple[int, int, int]]:
        with self._lock:
            now = time.perf_counter()
            if self._cache and now - self._t < self.CACHE_TTL_S:
                return self._cache

            out: list[tuple[int, int, int]] | None = None
            if not self._gdi_failed:
                try:
                    if self._gdi is None:
                        self._gdi = _Win32ScreenGrabber()
                    out = self._gdi.grab_into(self._offsets)
                except Exception:
                    self._gdi_failed = True
                    if self._gdi is not None:
                        self._gdi.close()
                        self._gdi = None

            if out is None:
                from PIL import Image, ImageGrab
                resample = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
                img = ImageGrab.grab().resize((36, 10), resample).convert("RGB")
                px = img.load()
                out = [px[x, y] for x, y in self._coords]

            self._cache = out
            self._t = now
            return out


class AudioReactive:
    """System-audio loopback -> adaptive smoothed level/bass/mid/treble (local only)."""

    SAMPLE_RATE = 44100
    BLOCK_FRAMES = 512   # ~11.6 ms update hop at 44.1 kHz
    FFT_FRAMES = 1024    # 2x frequency resolution via sliding Hann window

    def __init__(self, state: core.LightingState):
        self.state = state
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.device_name = ""

    @staticmethod
    def available() -> bool:
        try:
            import numpy  # noqa: F401
            import soundcard  # noqa: F401

            return True
        except Exception:
            return False

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    @staticmethod
    def _smooth(prev: float, target: float) -> float:
        alpha = 0.72 if target > prev else 0.28  # snappy transient attack, smooth release
        return prev + alpha * (target - prev)

    def start(self):
        if self.running:
            return
        import numpy as np
        import soundcard as sc

        speaker = sc.default_speaker()
        self.device_name = str(speaker.name)
        mic = sc.get_microphone(id=self.device_name, include_loopback=True)
        self._stop.clear()

        window = np.hanning(self.FFT_FRAMES).astype(np.float32)
        freqs = np.fft.rfftfreq(self.FFT_FRAMES, 1.0 / self.SAMPLE_RATE)
        bass_idx = np.flatnonzero((freqs >= 20) & (freqs < 200))
        mid_idx = np.flatnonzero((freqs >= 200) & (freqs < 2000))
        treble_idx = np.flatnonzero((freqs >= 2000) & (freqs < 12000))

        def _band_rms(spec: np.ndarray, idx: np.ndarray) -> float:
            if len(idx) == 0:
                return 0.0
            vals = spec[idx]
            return float(np.sqrt(np.mean(vals * vals)))

        def run():
            ring = np.zeros(self.FFT_FRAMES, dtype=np.float32)
            lvl = bass = mid = treble = 0.0
            # Decaying adaptive peak tracking for consistent punch across volume levels
            rms_peak = 0.08
            bass_peak = 18.0
            mid_peak = 12.0
            treble_peak = 7.0
            bass_avg = 0.0

            while not self._stop.is_set():
                try:
                    cur_spk = sc.default_speaker()
                    cur_mic = sc.get_microphone(id=str(cur_spk.name), include_loopback=True)
                    self.device_name = str(cur_spk.name)
                    with cur_mic.recorder(samplerate=self.SAMPLE_RATE, channels=2) as rec:
                        while not self._stop.is_set():
                            data = rec.record(numframes=self.BLOCK_FRAMES)
                            mono = data.mean(axis=1).astype(np.float32, copy=False)
                            hop = len(mono)
                            if hop >= self.FFT_FRAMES:
                                ring[:] = mono[-self.FFT_FRAMES:]
                            else:
                                ring[:-hop] = ring[hop:]
                                ring[-hop:] = mono

                            rms = float(np.sqrt(np.mean(mono * mono)))
                            rms_peak = max(0.06, rms_peak * 0.994, rms)
                            spec = np.abs(np.fft.rfft(ring * window))

                            raw_b = _band_rms(spec, bass_idx)
                            raw_m = _band_rms(spec, mid_idx)
                            raw_t = _band_rms(spec, treble_idx)

                            bass_peak = max(14.0, bass_peak * 0.994, raw_b)
                            mid_peak = max(9.0, mid_peak * 0.994, raw_m)
                            treble_peak = max(5.5, treble_peak * 0.994, raw_t)

                            nb = min(1.0, raw_b / bass_peak)
                            nm = min(1.0, raw_m / mid_peak)
                            nt = min(1.0, raw_t / treble_peak)

                            # Beat transient emphasis on kick/bass spikes over trailing baseline
                            bass_avg = bass_avg * 0.90 + nb * 0.10
                            beat_boost = max(0.0, (nb - bass_avg) * 1.6)
                            nb = min(1.0, nb + beat_boost * 0.45)
                            nlvl = min(1.0, max(rms / rms_peak, nb * 0.85))

                            lvl = self._smooth(lvl, nlvl)
                            bass = self._smooth(bass, nb)
                            mid = self._smooth(mid, nm)
                            treble = self._smooth(treble, nt)

                            self.state.level = lvl
                            self.state.bass = bass
                            self.state.mid = mid
                            self.state.treble = treble
                except Exception:
                    if not self._stop.is_set():
                        self._stop.wait(0.25)

        self._thread = threading.Thread(target=run, daemon=True, name="hydra-audio")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(1.5)
