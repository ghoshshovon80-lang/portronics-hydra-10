"""Optional host-side screen and audio samplers used by the Qt GUI."""

from __future__ import annotations

import threading
import time

from backend import rgb_controller as core


class ScreenSampler:
    """Samples the primary display into 68 key colours (local only)."""

    CACHE_TTL_S = 0.06  # ~16 Hz ceiling: fast enough for 10 FPS radio without redundant grabs

    def __init__(self):
        self._cache: list[tuple[int, int, int]] = []
        self._t = 0.0
        self._coords = [
            (min(35, int(key.col * 35)), min(9, key.row * 2)) for key in core.KEYS
        ]

    @staticmethod
    def available() -> bool:
        try:
            import PIL.ImageGrab  # noqa: F401

            return True
        except Exception:
            return False

    def sample(self) -> list[tuple[int, int, int]]:
        now = time.perf_counter()
        if self._cache and now - self._t < self.CACHE_TTL_S:
            return self._cache
        from PIL import Image, ImageGrab

        # Resize before RGB conversion so only 360 pixels are colour-converted.
        resample = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
        img = ImageGrab.grab().resize((36, 10), resample).convert("RGB")
        px = img.load()
        out = [px[x, y] for x, y in self._coords]
        self._cache = out
        self._t = now
        return out


class AudioReactive:
    """System-audio loopback -> smoothed level/bass/mid/treble (local only)."""

    SAMPLE_RATE = 44100
    BLOCK_FRAMES = 1024  # ~23 ms window at 44.1 kHz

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
        alpha = 0.65 if target > prev else 0.25  # snappy attack, fluid decay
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

        window = np.hanning(self.BLOCK_FRAMES).astype(np.float32)
        freqs = np.fft.rfftfreq(self.BLOCK_FRAMES, 1.0 / self.SAMPLE_RATE)
        bass_mask = (freqs >= 20) & (freqs < 200)
        mid_mask = (freqs >= 200) & (freqs < 2000)
        treble_mask = (freqs >= 2000) & (freqs < 12000)

        def _band_rms(spec: np.ndarray, mask: np.ndarray, scale: float) -> float:
            if not mask.any():
                return 0.0
            energy = float(np.sqrt(np.mean(spec[mask] ** 2)))
            return min(1.0, energy / scale)

        def run():
            lvl = bass = mid = treble = 0.0
            with mic.recorder(samplerate=self.SAMPLE_RATE, channels=2) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=self.BLOCK_FRAMES)
                    mono = data.mean(axis=1)
                    rms = float(np.sqrt(np.mean(mono * mono)))
                    spec = np.abs(np.fft.rfft(mono * window))

                    lvl = self._smooth(lvl, min(1.0, rms * 6.5))
                    bass = self._smooth(bass, _band_rms(spec, bass_mask, 55.0))
                    mid = self._smooth(mid, _band_rms(spec, mid_mask, 35.0))
                    treble = self._smooth(treble, _band_rms(spec, treble_mask, 20.0))

                    self.state.level = lvl
                    self.state.bass = bass
                    self.state.mid = mid
                    self.state.treble = treble

        self._thread = threading.Thread(target=run, daemon=True, name="hydra-audio")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(0.5)
        self._thread = None
