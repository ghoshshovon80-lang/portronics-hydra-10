"""Host-side screen and audio samplers used by the Qt GUI."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import sys
import threading
import time

from backend import rgb_controller as core

SCREEN_ZONES = (
    ("full", "Full Screen"),
    ("center", "Center Focus (60%)"),
    ("bottom", "Taskbar / Bottom Edge"),
    ("top", "Top Ambient Edge"),
)


def _boost_saturation(r: int, g: int, b: int, boost: float) -> tuple[int, int, int]:
    if boost <= 1.01:
        return r, g, b
    avg = (r + g + b) / 3.0
    nr = int(max(0, min(255, round(avg + (r - avg) * boost))))
    ng = int(max(0, min(255, round(avg + (g - avg) * boost))))
    nb = int(max(0, min(255, round(avg + (b - avg) * boost))))
    return nr, ng, nb


def _zone_bounds(w: int, h: int, zone: str) -> tuple[int, int, int, int]:
    if zone == "center":
        sw = max(1, int(w * 0.60))
        sh = max(1, int(h * 0.60))
        return (w - sw) // 2, (h - sh) // 2, sw, sh
    if zone == "bottom":
        sh = max(1, int(h * 0.35))
        return 0, h - sh, w, sh
    if zone == "top":
        sh = max(1, int(h * 0.35))
        return 0, 0, w, sh
    return 0, 0, w, h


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
        self._gdi32.SetStretchBltMode(self._hdc_mem, 4)  # HALFTONE
        self._raw = self._buf_type.from_address(self._bits_ptr.value)

    def grab_into(self, offsets: list[int], zone: str = "full") -> list[tuple[int, int, int]]:
        w = self._user32.GetSystemMetrics(0) or 1920
        h = self._user32.GetSystemMetrics(1) or 1080
        sx, sy, sw, sh = _zone_bounds(w, h, zone)
        ok = self._gdi32.StretchBlt(
            self._hdc_mem, 0, 0, self.W, self.H,
            self._hdc_screen, sx, sy, sw, sh,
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
    """Samples the primary display into 68 key colours with zone, FPS cap & saturation boost."""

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

        # Tunables
        self.zone: str = "full"
        self.fps_cap: int = 30
        self.saturation_boost: float = 1.25
        self.smoothing: float = 0.35  # 0.0 = instant, 0.85 = ultra-smooth

    @staticmethod
    def available() -> bool:
        if sys.platform == "win32":
            return True
        try:
            import PIL.ImageGrab  # noqa: F401
            return True
        except Exception:
            return False

    def configure(
        self,
        zone: str | None = None,
        fps_cap: int | None = None,
        saturation_boost: float | None = None,
        smoothing: float | None = None,
    ) -> None:
        with self._lock:
            if zone is not None:
                self.zone = zone
            if fps_cap is not None:
                self.fps_cap = max(5, min(60, int(fps_cap)))
            if saturation_boost is not None:
                self.saturation_boost = max(1.0, min(2.2, float(saturation_boost)))
            if smoothing is not None:
                self.smoothing = max(0.0, min(0.88, float(smoothing)))

    def close(self) -> None:
        with self._lock:
            if self._gdi is not None:
                self._gdi.close()
                self._gdi = None

    def reinitialize(self) -> None:
        """Re-initialize GDI grabber handle and clear cached frames."""
        with self._lock:
            if self._gdi is not None:
                self._gdi.close()
                self._gdi = None
            self._gdi_failed = sys.platform != "win32"
            self._cache = []
            self._t = 0.0

    def sample(self) -> list[tuple[int, int, int]]:
        with self._lock:
            now = time.perf_counter()
            ttl = 1.0 / max(5, min(60, self.fps_cap))
            if self._cache and now - self._t < ttl:
                return self._cache

            out: list[tuple[int, int, int]] | None = None
            if not self._gdi_failed:
                try:
                    if self._gdi is None:
                        self._gdi = _Win32ScreenGrabber()
                    out = self._gdi.grab_into(self._offsets, zone=self.zone)
                except Exception:
                    self._gdi_failed = True
                    if self._gdi is not None:
                        self._gdi.close()
                        self._gdi = None

            if out is None:
                from PIL import Image, ImageGrab

                img = ImageGrab.grab()
                sx, sy, sw, sh = _zone_bounds(img.width, img.height, self.zone)
                if (sx, sy, sw, sh) != (0, 0, img.width, img.height):
                    img = img.crop((sx, sy, sx + sw, sy + sh))
                resample = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
                img = img.resize((36, 10), resample).convert("RGB")
                px = img.load()
                out = [px[x, y] for x, y in self._coords]

            boost = self.saturation_boost
            if boost > 1.01:
                out = [_boost_saturation(r, g, b, boost) for r, g, b in out]

            sm = self.smoothing
            if sm > 0.02 and len(self._cache) == len(out):
                keep = sm
                take = 1.0 - sm
                out = [
                    (
                        int(round(prev[0] * keep + cur[0] * take)),
                        int(round(prev[1] * keep + cur[1] * take)),
                        int(round(prev[2] * keep + cur[2] * take)),
                    )
                    for prev, cur in zip(self._cache, out)
                ]

            self._cache = out
            self._t = now
            return out


class AudioReactive:
    """System-audio WASAPI loopback -> adaptive smoothed level/bass/mid/treble."""

    SAMPLE_RATE = 44100
    BLOCK_FRAMES = 512
    FFT_FRAMES = 2048

    def __init__(self, state: core.LightingState):
        self.state = state
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.device_name = ""
        self.sensitivity: float = 1.15
        self.smoothing: float = 0.30  # decay factor (higher = slower decay)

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

    def configure(self, sensitivity: float | None = None, smoothing: float | None = None) -> None:
        if sensitivity is not None:
            self.sensitivity = max(0.3, min(2.8, float(sensitivity)))
        if smoothing is not None:
            self.smoothing = max(0.08, min(0.88, float(smoothing)))

    def _smooth(self, prev: float, target: float) -> float:
        alpha = 0.84 if target > prev else max(0.09, 1.0 - self.smoothing)
        return prev + alpha * (target - prev)

    def restart(self) -> None:
        """Re-initialize the WASAPI loopback capture on the fly."""
        self.stop()
        self.start()

    def start(self):
        if self.running:
            return
        import numpy as np
        import soundcard as sc

        speaker = sc.default_speaker()
        self.device_name = str(speaker.name)
        sc.get_microphone(id=self.device_name, include_loopback=True)
        self._stop.clear()

        window = np.hanning(self.FFT_FRAMES).astype(np.float32)
        freqs = np.fft.rfftfreq(self.FFT_FRAMES, 1.0 / self.SAMPLE_RATE)
        # Logarithmic sub-band binning (12 perceptually spaced bands: 4 bass, 4 mid, 4 treble)
        bass_edges = np.geomspace(20.0, 210.0, 5)
        mid_edges = np.geomspace(210.0, 2200.0, 5)
        treb_edges = np.geomspace(2200.0, 12000.0, 5)

        def _make_subbands(edges: np.ndarray) -> list[np.ndarray]:
            bands: list[np.ndarray] = []
            for i in range(len(edges) - 1):
                idx = np.flatnonzero((freqs >= edges[i]) & (freqs < edges[i + 1]))
                if len(idx) > 0:
                    bands.append(idx)
            return bands

        bass_bands = _make_subbands(bass_edges)
        mid_bands = _make_subbands(mid_edges)
        treb_bands = _make_subbands(treb_edges)

        def _log_band_energy(spec: np.ndarray, bands: list[np.ndarray]) -> float:
            if not bands:
                return 0.0
            vals = [float(np.sqrt(np.mean(spec[idx] * spec[idx]))) for idx in bands]
            return 0.60 * (sum(vals) / len(vals)) + 0.40 * max(vals)

        def _safe_f(val: float) -> float:
            return float(val) if math.isfinite(val) else 0.0

        def run():
            com_init = False
            if sys.platform == "win32":
                try:
                    ctypes.windll.ole32.CoInitializeEx(None, 0)
                    com_init = True
                except Exception:
                    pass

            ring = np.zeros(self.FFT_FRAMES, dtype=np.float32)
            lvl = bass = mid = treble = 0.0
            # AGC running envelopes (low starting floors adapt smoothly to any track volume)
            rms_agc = 0.022
            bass_agc = 3.5
            mid_agc = 2.2
            treble_agc = 1.2
            bass_avg = 0.0

            try:
                while not self._stop.is_set():
                    try:
                        cur_spk = sc.default_speaker()
                        cur_name = str(cur_spk.name)
                        cur_mic = sc.get_microphone(id=cur_name, include_loopback=True)
                        self.device_name = cur_name
                        last_dev_check = time.monotonic()

                        with cur_mic.recorder(samplerate=self.SAMPLE_RATE, channels=2) as rec:
                            while not self._stop.is_set():
                                now_m = time.monotonic()
                                if now_m - last_dev_check >= 2.0:
                                    last_dev_check = now_m
                                    try:
                                        if str(sc.default_speaker().name) != cur_name:
                                            break  # Re-attach to new default playback device
                                    except Exception:
                                        pass

                                data = rec.record(numframes=self.BLOCK_FRAMES)
                                if data is None or len(data) == 0:
                                    lvl = self._smooth(lvl, 0.0)
                                    bass = self._smooth(bass, 0.0)
                                    mid = self._smooth(mid, 0.0)
                                    treble = self._smooth(treble, 0.0)
                                    self.state.level = lvl
                                    self.state.bass = bass
                                    self.state.mid = mid
                                    self.state.treble = treble
                                    self.state.music_last_ts = time.monotonic()
                                    self._stop.wait(0.015)
                                    continue

                                mono = data.mean(axis=1).astype(np.float32, copy=False)
                                if not np.isfinite(mono).all():
                                    mono = np.nan_to_num(mono, nan=0.0, posinf=0.0, neginf=0.0)
                                hop = len(mono)
                                if hop == 0:
                                    continue
                                if hop >= self.FFT_FRAMES:
                                    ring[:] = mono[-self.FFT_FRAMES:]
                                else:
                                    ring[:-hop] = ring[hop:]
                                    ring[-hop:] = mono

                                rms = _safe_f(float(np.sqrt(np.mean(mono * mono))))
                                if rms < 0.0010:
                                    lvl = self._smooth(lvl, 0.0)
                                    bass = self._smooth(bass, 0.0)
                                    mid = self._smooth(mid, 0.0)
                                    treble = self._smooth(treble, 0.0)
                                    self.state.level = lvl
                                    self.state.bass = bass
                                    self.state.mid = mid
                                    self.state.treble = treble
                                    self.state.music_last_ts = time.monotonic()
                                    continue

                                # Fast-attack / medium-decay AGC adapts to both quiet and loud songs
                                rms_agc = max(0.010, rms if rms > rms_agc else rms_agc * 0.990 + rms * 0.010)
                                spec = np.abs(np.fft.rfft(ring * window))

                                raw_b = _safe_f(_log_band_energy(spec, bass_bands))
                                raw_m = _safe_f(_log_band_energy(spec, mid_bands))
                                raw_t = _safe_f(_log_band_energy(spec, treb_bands))

                                bass_agc = max(1.8, raw_b if raw_b > bass_agc else bass_agc * 0.990 + raw_b * 0.010)
                                mid_agc = max(1.1, raw_m if raw_m > mid_agc else mid_agc * 0.990 + raw_m * 0.010)
                                treble_agc = max(0.65, raw_t if raw_t > treble_agc else treble_agc * 0.990 + raw_t * 0.010)

                                sens = self.sensitivity
                                nb = min(1.0, max(0.0, (raw_b / bass_agc) * sens)) ** 0.78
                                nm = min(1.0, max(0.0, (raw_m / mid_agc) * sens)) ** 0.78
                                nt = min(1.0, max(0.0, (raw_t / treble_agc) * sens)) ** 0.78

                                bass_avg = bass_avg * 0.86 + nb * 0.14
                                beat_boost = max(0.0, (nb - bass_avg) * 1.8)
                                nb = min(1.0, nb + beat_boost * 0.52)
                                nlvl = min(1.0, max(0.0, max(((rms / rms_agc) * sens) ** 0.80, nb * 0.88)))

                                lvl = self._smooth(lvl, nlvl)
                                bass = self._smooth(bass, nb)
                                mid = self._smooth(mid, nm)
                                treble = self._smooth(treble, nt)

                                self.state.level = _safe_f(lvl)
                                self.state.bass = _safe_f(bass)
                                self.state.mid = _safe_f(mid)
                                self.state.treble = _safe_f(treble)
                                self.state.music_last_ts = time.monotonic()
                    except Exception:
                        lvl = self._smooth(lvl, 0.0)
                        bass = self._smooth(bass, 0.0)
                        mid = self._smooth(mid, 0.0)
                        treble = self._smooth(treble, 0.0)
                        self.state.level = lvl
                        self.state.bass = bass
                        self.state.mid = mid
                        self.state.treble = treble
                        if not self._stop.is_set():
                            self._stop.wait(0.25)
            finally:
                if com_init and sys.platform == "win32":
                    try:
                        ctypes.windll.ole32.CoUninitialize()
                    except Exception:
                        pass

        self._thread = threading.Thread(target=run, daemon=True, name="hydra-audio")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(1.5)
