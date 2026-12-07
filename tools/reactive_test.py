"""
Deterministic hardware checks for the two reactive modes.

  python tools/reactive_test.py screen
      Shows a fullscreen 5-band pattern (red/green/blue/yellow/magenta) for
      10 s and streams colour sampled from the display. Keyboard rows should
      mirror the bands top to bottom.

  python tools/reactive_test.py music
      Plays a 12 s tone sequence through the default speaker (110 Hz, 700 Hz,
      5 kHz, silence; 3 s each) and streams the loopback analysis. Expect
      red -> green -> blue -> dark, in 3-second steps.

Only command 0x88 is sent. Screen/audio data stays in memory.
"""
from __future__ import annotations

import math
import os
import struct
import sys
import tempfile
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend import rgb_controller as core  # noqa: E402


def run_screen(seconds: float = 10.0):
    import tkinter as tk
    from gui import ScreenSampler

    root = tk.Tk()
    root.attributes("-fullscreen", True)
    root.configure(bg="black")
    canvas = tk.Canvas(root, highlightthickness=0, bd=0)
    canvas.pack(fill="both", expand=True)

    bands = ["#ff0000", "#00ff00", "#0000ff", "#ffff00", "#ff00ff"]

    def draw(_=None):
        canvas.delete("all")
        w = canvas.winfo_width()
        h = canvas.winfo_height()
        for i, colour in enumerate(bands):
            canvas.create_rectangle(0, i * h / 5, w, (i + 1) * h / 5,
                                    fill=colour, outline=colour)

    canvas.bind("<Configure>", draw)
    root.after(300, draw)
    root.after(int(seconds * 1000), root.destroy)

    sampler = ScreenSampler()
    ctrl = core.HydraController()
    state = core.LightingState(effect="screen", brightness=100)
    ctrl.start(state, core.EffectEngine(sampler.sample))
    print(f"screen test for {seconds:.0f}s: rows should be red/green/blue/yellow/magenta", flush=True)
    try:
        root.mainloop()
    finally:
        ctrl.stop()
        ctrl.close()
    print(f"frames={ctrl.frames_sent} chunks={ctrl.chunks_sent} error={ctrl.last_error}")
    return 0 if not ctrl.last_error else 4


def _make_tone(path: str, sr: int = 44100, seconds: float = 16.0, seg_len: float = 4.0) -> None:
    freqs = [110.0, 700.0, 5000.0, 0.0]
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        frames = bytearray()
        for i in range(int(sr * seconds)):
            seg = min(len(freqs) - 1, int((i / sr) // seg_len))
            f = freqs[seg]
            amp = 0.0 if f == 0 else 0.3
            v = int(amp * 32767 * math.sin(2 * math.pi * f * (i / sr)))
            frames += struct.pack("<h", v)
        wav.writeframes(bytes(frames))


def run_music(seconds: float = 16.0):
    import winsound
    from gui import AudioReactive

    wav_path = os.path.join(tempfile.gettempdir(), "hydra_tone_test.wav")
    _make_tone(wav_path, seconds=seconds)

    state = core.LightingState(effect="music", brightness=100)
    audio = AudioReactive(state)
    audio.start()
    time.sleep(0.4)

    ctrl = core.HydraController()
    ctrl.start(state, core.EffectEngine())
    winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
    labels = ["RED (bass)", "GREEN (mid)", "BLUE (treble)", "DARK (silence)"]
    print("music test: 110 Hz -> 700 Hz -> 5 kHz -> silence (4 s each)", flush=True)
    try:
        for i in range(int(seconds)):
            time.sleep(1.0)
            label = labels[min(3, int(i // 4))]
            print(f"  t={i + 1:2d}s  expect {label:<16} level={state.level:.2f} "
                  f"bass={state.bass:.2f} mid={state.mid:.2f} treble={state.treble:.2f}",
                  flush=True)
    finally:
        winsound.PlaySound(None, winsound.SND_PURGE)
        ctrl.stop()
        ctrl.close()
        audio.stop()
        try:
            os.remove(wav_path)
        except OSError:
            pass
    print(f"frames={ctrl.frames_sent} chunks={ctrl.chunks_sent} error={ctrl.last_error}")
    return 0 if not ctrl.last_error else 4


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "screen":
        sys.exit(run_screen())
    if mode == "music":
        sys.exit(run_music())
    print(__doc__)
    sys.exit(2)
