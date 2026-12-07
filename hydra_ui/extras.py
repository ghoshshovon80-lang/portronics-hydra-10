"""Optional host-side screen and audio samplers used by the Qt GUI."""

from __future__ import annotations

import threading
import time

from backend import rgb_controller as core


class ScreenSampler:
    """Samples the primary display into 68 key colours (local only)."""

    def __init__(self):
        self._cache: list[tuple[int, int, int]] = []
        self._t = 0.0

    @staticmethod
    def available() -> bool:
        try:
            import PIL.ImageGrab  # noqa: F401

            return True
        except Exception:
            return False

    def sample(self) -> list[tuple[int, int, int]]:
        now = time.perf_counter()
        if self._cache and now - self._t < 0.15:
            return self._cache
        from PIL import ImageGrab

        img = ImageGrab.grab().convert("RGB").resize((36, 10))
        px = img.load()
        out = []
        for key in core.KEYS:
            x = min(35, int(key.col * 35))
            y = min(9, key.row * 2)
            out.append(px[x, y])
        self._cache = out
        self._t = now
        return out


class AudioReactive:
    """System-audio loopback -> level/bass/mid/treble (local only)."""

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

    def start(self):
        if self.running:
            return
        import numpy as np
        import soundcard as sc

        speaker = sc.default_speaker()
        self.device_name = str(speaker.name)
        mic = sc.get_microphone(id=self.device_name, include_loopback=True)
        self._stop.clear()

        def run():
            with mic.recorder(samplerate=44100, channels=2) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=2048)
                    mono = data.mean(axis=1)
                    rms = float(np.sqrt(np.mean(mono**2)))
                    spec = np.abs(np.fft.rfft(mono))
                    freqs = np.fft.rfftfreq(len(mono), 1 / 44100)

                    def band(lo, hi):
                        mask = (freqs >= lo) & (freqs < hi)
                        return float(spec[mask].max()) if mask.any() else 0.0

                    self.state.level = min(1.0, rms * 6.0)
                    self.state.bass = min(1.0, band(20, 200) / 300.0)
                    self.state.mid = min(1.0, band(200, 2000) / 300.0)
                    self.state.treble = min(1.0, band(2000, 12000) / 300.0)
                    time.sleep(0.02)

        self._thread = threading.Thread(target=run, daemon=True, name="hydra-audio")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(0.5)
        self._thread = None
