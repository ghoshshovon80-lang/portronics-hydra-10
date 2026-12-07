"""
Portronics Hydra 10 - desktop RGB control (Tkinter).

Lightweight, dependency-free UI (Tkinter ships with Python). Streaming is
opt-in: the app opens the receiver read-only at startup and only starts sending
after the confirmation dialog.

Only command 0x88 (live lighting) on output report 0x13 is ever sent.
"""

from __future__ import annotations

import json
import math
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend import rgb_controller as core  # noqa: E402

BG = "#0f1116"
PANEL = "#171a21"
PANEL2 = "#1e222b"
FG = "#e7eaf0"
MUTED = "#8b93a7"
ACCENT = "#22d3ee"
DANGER = "#f87171"
OK = "#4ade80"
KEY_OFF = "#0b0d12"
KEY_EDGE = "#2b3140"

def _app_dir() -> Path:
    """Folder next to the script, or next to the .exe when frozen."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


PROFILE_DIR = _app_dir() / "profiles"


# --------------------------------------------------------------------------
# Optional extras
# --------------------------------------------------------------------------
class ScreenSampler:
    """Samples the screen into 68 key colours. Only used when the user picks
    the 'screen' effect."""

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
    """System-audio loopback -> level/bass/mid/treble for the 'music' effect."""

    def __init__(self, state: core.LightingState):
        self.state = state
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def available() -> bool:
        try:
            import numpy  # noqa: F401
            import soundcard  # noqa: F401
            return True
        except Exception:
            return False

    def start(self):
        import numpy as np
        import soundcard as sc

        speaker = sc.default_speaker()
        mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)

        def run():
            with mic.recorder(samplerate=44100, channels=2) as rec:
                while not self._stop.is_set():
                    data = rec.record(numframes=2048)
                    mono = data.mean(axis=1)
                    rms = float(np.sqrt(np.mean(mono ** 2)))
                    spec = np.abs(np.fft.rfft(mono))
                    freqs = np.fft.rfftfreq(len(mono), 1 / 44100)

                    def band(lo, hi):
                        mask = (freqs >= lo) & (freqs < hi)
                        return float(spec[mask].max()) if mask.any() else 0.0

                    # Peak magnitude of a full-scale sine at amplitude 0.3 is
                    # ~300 with 2048 frames; normalise against that.
                    self.state.level = min(1.0, rms * 6.0)
                    self.state.bass = min(1.0, band(20, 200) / 300.0)
                    self.state.mid = min(1.0, band(200, 2000) / 300.0)
                    self.state.treble = min(1.0, band(2000, 12000) / 300.0)
                    time.sleep(0.02)

        self._thread = threading.Thread(target=run, daemon=True, name="hydra-audio")
        self._thread.start()

    def stop(self):
        self._stop.set()


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("Hydra 10 RGB Control")
        root.configure(bg=BG)
        root.geometry("1260x780")
        root.minsize(1100, 700)

        self.state = core.LightingState()
        self.screen = ScreenSampler()
        self.engine = core.EffectEngine(self.screen.sample)
        self.controller: core.HydraController | None = None
        self.audio: AudioReactive | None = None
        self.last_colors = [(0, 0, 0)] * 96
        self._t0 = time.perf_counter()
        self._rects: dict[int, int] = {}
        self._labels: list[int] = []
        self._device_ok = False

        self._build_style()
        self._build_ui()
        self._sync_controls()

        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.after(60, self._tick_preview)
        self._refresh_device_async()

    # -- style -------------------------------------------------------------
    def _build_style(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 9))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 8))
        style.configure("Panel.TLabel", background=PANEL, foreground=FG, font=("Segoe UI", 9))
        style.configure("Head.TLabel", background=BG, foreground=FG, font=("Segoe UI Semibold", 13))
        style.configure("TButton", font=("Segoe UI", 9), padding=5)
        style.configure("Accent.TButton", font=("Segoe UI Semibold", 9), padding=6)
        style.configure("TCombobox", padding=3)
        style.configure("Horizontal.TScale", background=BG)

    # -- layout ------------------------------------------------------------
    def _build_ui(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(header, text="Portronics Hydra 10", bg=BG, fg=FG,
                 font=("Segoe UI Semibold", 16)).pack(side="left")
        tk.Label(header, text="  2.4 GHz receiver RGB control  ·  command 0x88 only",
                 bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", pady=(6, 0))
        self.device_dot = tk.Label(header, text="●", bg=BG, fg=MUTED, font=("Segoe UI", 13))
        self.device_dot.pack(side="right", padx=(6, 0))
        self.device_var = tk.StringVar(value="finding receiver...")
        tk.Label(header, textvariable=self.device_var, bg=BG, fg=MUTED,
                 font=("Segoe UI", 9)).pack(side="right", pady=(4, 0))

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=4)

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)
        self.canvas = tk.Canvas(left, bg=PANEL, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._draw_keyboard())
        self.canvas.bind("<Button-1>", self._on_canvas_click)

        right = tk.Frame(body, bg=BG, width=290)
        right.pack(side="right", fill="y", padx=(14, 0))
        right.pack_propagate(False)
        self._build_controls(right)

        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(fill="x", padx=18, pady=(4, 12))
        self.log_box = ScrolledText(bottom, height=6, bg="#0a0c10", fg="#a9b1c3",
                                    insertbackground=FG, font=("Consolas", 8),
                                    relief="flat", bd=0)
        self.log_box.pack(fill="x")
        self.log_box.configure(state="disabled")

    def _build_controls(self, parent):
        def section(text):
            tk.Label(parent, text=text, bg=BG, fg=MUTED,
                     font=("Segoe UI Semibold", 8)).pack(anchor="w", pady=(12, 3))

        section("LIGHTING")
        self.effect_var = tk.StringVar(value=self.state.effect)
        self.effect_box = ttk.Combobox(parent, textvariable=self.effect_var,
                                       values=list(core.EFFECTS), state="readonly")
        self.effect_box.pack(fill="x")
        self.effect_box.bind("<<ComboboxSelected>>", self._on_effect)

        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=(8, 0))
        tk.Label(row, text="Colour", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self.swatch = tk.Button(row, text="", bg=self.state.color, activebackground=self.state.color,
                                width=6, relief="flat", bd=0, command=self._pick_color,
                                cursor="hand2")
        self.swatch.pack(side="right")

        self.bright_label = tk.Label(parent, text="Brightness  100%", bg=BG, fg=FG,
                                     font=("Segoe UI", 9))
        self.bright_label.pack(anchor="w", pady=(10, 0))
        self.bright = ttk.Scale(parent, from_=0, to=100, orient="horizontal",
                                command=self._on_brightness)
        self.bright.set(self.state.brightness)
        self.bright.pack(fill="x")

        self.speed_label = tk.Label(parent, text="Speed  50%", bg=BG, fg=FG,
                                    font=("Segoe UI", 9))
        self.speed_label.pack(anchor="w", pady=(8, 0))
        self.speed = ttk.Scale(parent, from_=0, to=100, orient="horizontal",
                               command=self._on_speed)
        self.speed.set(self.state.speed)
        self.speed.pack(fill="x")

        section("CONTROL")
        self.start_btn = tk.Button(parent, text="Start software control", bg=ACCENT, fg="#04222a",
                                   activebackground="#67e8f9", relief="flat", bd=0, pady=8,
                                   font=("Segoe UI Semibold", 9), cursor="hand2",
                                   command=self._start)
        self.start_btn.pack(fill="x", pady=(2, 5))
        self.stop_btn = tk.Button(parent, text="Stop", bg=PANEL2, fg=FG, activebackground="#2a3040",
                                  activeforeground=FG, relief="flat", bd=0, pady=7,
                                  font=("Segoe UI", 9), cursor="hand2", command=self._stop)
        self.stop_btn.pack(fill="x", pady=3)
        self.stock_btn = tk.Button(parent, text="Return to stock lighting", bg=PANEL2, fg=FG,
                                   activebackground="#2a3040", activeforeground=FG,
                                   relief="flat", bd=0, pady=7, font=("Segoe UI", 9),
                                   cursor="hand2", command=self._return_to_stock)
        self.stock_btn.pack(fill="x", pady=3)

        section("PER-KEY PAINT")
        tk.Button(parent, text="Paint all keys with current colour", bg=PANEL2, fg=FG,
                  activebackground="#2a3040", activeforeground=FG, relief="flat", bd=0,
                  pady=6, font=("Segoe UI", 9), cursor="hand2",
                  command=self._paint_all).pack(fill="x")
        tk.Label(parent, text="Click any key on the board to set its colour.",
                 bg=BG, fg=MUTED, font=("Segoe UI", 8)).pack(anchor="w", pady=(3, 0))

        section("PROFILES")
        self.profile_var = tk.StringVar()
        self.profile_box = ttk.Combobox(parent, textvariable=self.profile_var, state="readonly")
        self.profile_box.pack(fill="x")
        prow = tk.Frame(parent, bg=BG)
        prow.pack(fill="x", pady=3)
        for text, cmd in (("Save", self._save_profile), ("Load", self._load_profile),
                          ("Delete", self._delete_profile)):
            tk.Button(prow, text=text, bg=PANEL2, fg=FG, activebackground="#2a3040",
                      activeforeground=FG, relief="flat", bd=0, padx=8, pady=4,
                      font=("Segoe UI", 8), cursor="hand2", command=cmd).pack(side="left", padx=(0, 4))

        self.status_var = tk.StringVar(value="Idle · firmware lighting active")
        tk.Label(parent, textvariable=self.status_var, bg=BG, fg=MUTED,
                 font=("Segoe UI", 8), wraplength=270, justify="left").pack(anchor="w", pady=(12, 0))

        self._reload_profiles()

    # -- keyboard ----------------------------------------------------------
    def _draw_keyboard(self):
        c = self.canvas
        c.delete("all")
        self._rects.clear()
        w = max(c.winfo_width(), 400)
        h = max(c.winfo_height(), 260)
        margin = 16
        unit = (w - 2 * margin) / 17.5
        gap = max(3.0, unit * 0.07)
        key_h = (h - 2 * margin) / 5 - gap
        for key in core.KEYS:
            x0 = margin + key.x * unit
            y0 = margin + key.row * (key_h + gap)
            x1 = x0 + key.w * unit - gap
            y1 = y0 + key_h
            rid = c.create_rectangle(x0, y0, x1, y1, fill=KEY_OFF,
                                     outline=KEY_EDGE, width=1,
                                     tags=(f"key{key.led}",))
            self._rects[key.led] = rid
            label = key.label
            if len(label) > 5:
                label = {"Backspace": "Bksp", "PgUp": "PgUp", "PgDn": "PgDn",
                         "Enter": "Enter", "Shift": "Shift", "Ctrl": "Ctrl",
                         "Space": "Space"}.get(label, label[:5])
            fs = max(6, min(9, int(key_h * 0.26)))
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=label, fill="#9aa3b8",
                          font=("Segoe UI", fs), tags=(f"key{key.led}", f"lbl{key.led}"))

    def _on_canvas_click(self, event):
        item = self.canvas.find_withtag("current")
        if not item:
            return
        tags = self.canvas.gettags(item[0])
        led = None
        for t in tags:
            if t.startswith("key"):
                try:
                    led = int(t[3:])
                except ValueError:
                    pass
        if led is None:
            return
        current = core.rgb_to_hex(self.last_colors[led])
        rgb, value = colorchooser.askcolor(color=current, title="Key colour")
        if not value:
            return
        if self.state.effect != "per_key":
            self._seed_per_key()
            self.state.effect = "per_key"
            self.effect_var.set("per_key")
        self.state.per_key[led] = value
        self._log(f"per-key LED 0x{led:02X} -> {value}")

    def _seed_per_key(self):
        if self.state.per_key:
            return
        for key in core.KEYS:
            self.state.per_key[key.led] = core.rgb_to_hex(self.last_colors[key.led])

    def _paint_all(self):
        self._seed_per_key()
        for key in core.KEYS:
            self.state.per_key[key.led] = self.state.color
        self.state.effect = "per_key"
        self.effect_var.set("per_key")
        self._log("all keys painted with current colour")

    # -- preview -----------------------------------------------------------
    def _tick_preview(self):
        try:
            t_ms = (time.perf_counter() - self._t0) * 1000.0
            colors = self.engine.frame(self.state, t_ms)
            self.last_colors = colors
            for key in core.KEYS:
                rid = self._rects.get(key.led)
                if rid is None:
                    continue
                c = colors[key.led]
                fill = "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in c)
                self.canvas.itemconfigure(rid, fill=fill)
        except Exception as exc:  # keep the UI alive
            self._log(f"preview error: {exc}", error=True)
        self.root.after(60, self._tick_preview)

    # -- controls ----------------------------------------------------------
    def _on_effect(self, _event=None):
        effect = self.effect_var.get()
        if effect == "screen":
            if not self.screen.available():
                messagebox.showerror("Screen sync unavailable",
                                     "Pillow is not installed.\n\npip install Pillow")
                self.effect_var.set(self.state.effect)
                return
            self._log("screen sync reads your display; it stays local")
        if effect == "music":
            if not self._enable_audio():
                self.effect_var.set(self.state.effect)
                return
        else:
            self._stop_audio()
        if effect == "per_key":
            self._seed_per_key()
        self.state.effect = effect
        self._log(f"effect = {effect}")

    def _enable_audio(self) -> bool:
        if self.audio:
            return True
        if not AudioReactive.available():
            messagebox.showerror("Music-reactive unavailable",
                                 "Install numpy and soundcard:\n\npip install numpy soundcard")
            return False
        if not messagebox.askyesno(
                "System audio access",
                "Music-reactive mode captures your system audio (loopback) to drive "
                "the lighting.\n\nAudio is analysed locally and never stored or sent "
                "anywhere.\n\nEnable audio capture?",
                icon="warning"):
            return False
        try:
            audio = AudioReactive(self.state)
            audio.start()
            self.audio = audio
            self._log("audio loopback started")
            return True
        except Exception as exc:
            messagebox.showerror("Audio unavailable", str(exc))
            return False

    def _stop_audio(self):
        if self.audio:
            self.audio.stop()
            self.audio = None

    def _pick_color(self):
        rgb, value = colorchooser.askcolor(color=self.state.color, title="Base colour")
        if value:
            self.state.color = value
            self.swatch.configure(bg=value, activebackground=value)
            self._log(f"base colour = {value}")

    def _on_brightness(self, value):
        self.state.brightness = int(float(value))
        self.bright_label.configure(text=f"Brightness  {self.state.brightness}%")

    def _on_speed(self, value):
        self.state.speed = int(float(value))
        self.speed_label.configure(text=f"Speed  {self.state.speed}%")

    # -- streaming ---------------------------------------------------------
    def _confirm_start(self) -> bool:
        dlg = tk.Toplevel(self.root)
        dlg.title("Confirm first RGB write")
        dlg.configure(bg=BG)
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()
        text = (
            "This will send HID output reports to the keyboard receiver.\n\n"
            "Device      Hydra  10  (VID 0x3554 / PID 0xFA09)\n"
            "Interface    usage page 0xFF02, report 0x13 (19 bytes)\n"
            "Command      0x88 only - live lighting\n\n"
            "Why it is safe\n"
            "  - 0x88 is a transient streaming frame, not stored configuration.\n"
            "  - The config command 0x04 (non-volatile) is not implemented.\n"
            "  - No firmware, EEPROM, driver, or persistent setting is touched.\n\n"
            "Rollback\n"
            "  Stop -> wait 2 s -> the firmware lighting resumes.\n"
            "  If needed: unplug the receiver, wait 5 s, replug, test Fn keys.\n\n"
            "You can stop at any time with the Stop button."
        )
        tk.Label(dlg, text=text, bg=BG, fg=FG, justify="left",
                 font=("Segoe UI", 9)).pack(padx=20, pady=(18, 10))
        result = {"ok": False}
        bar = tk.Frame(dlg, bg=BG)
        bar.pack(fill="x", padx=20, pady=(0, 16))

        def go():
            result["ok"] = True
            dlg.destroy()

        tk.Button(bar, text="I understand - start", bg=ACCENT, fg="#04222a",
                  relief="flat", bd=0, padx=12, pady=7, font=("Segoe UI Semibold", 9),
                  command=go).pack(side="right")
        tk.Button(bar, text="Cancel", bg=PANEL2, fg=FG, relief="flat", bd=0,
                  padx=12, pady=7, command=dlg.destroy).pack(side="right", padx=(0, 8))
        dlg.wait_window()
        return result["ok"]

    def _start(self):
        if self.controller is not None:
            return
        if not self._device_ok:
            messagebox.showerror("Receiver not found",
                                 "The Hydra 10 receiver (3554:FA09) with a 19-byte "
                                 "output report 0x13 was not found.\n\n"
                                 "Check the dongle and that the board is in 2.4 GHz mode.")
            return
        if not self._confirm_start():
            return
        if self.state.effect == "music" and not self.audio:
            if not self._enable_audio():
                self.state.effect = "solid"
                self.effect_var.set("solid")
        try:
            self.controller = core.HydraController()
            self.controller.start(self.state, self.engine, on_error=self._stream_error)
            self.status_var.set("Streaming · command 0x88")
            self.device_dot.configure(fg=OK)
            self._log("streaming started (report 0x13, command 0x88)")
        except Exception as exc:
            self.controller = None
            messagebox.showerror("Could not start", str(exc))
            self._log(f"start failed: {exc}", error=True)

    def _stream_error(self, message: str):
        self.root.after(0, lambda: self._handle_stream_error(message))

    def _handle_stream_error(self, message: str):
        self._log(f"stream stopped: {message}", error=True)
        self._stop(silent=True)
        messagebox.showerror("Streaming stopped", message)

    def _stop(self, silent: bool = False):
        if self.controller is not None:
            try:
                self.controller.stop()
                self.controller.close()
            except Exception:
                pass
            self.controller = None
        self._stop_audio()
        self.status_var.set("Stopped · firmware lighting active")
        self.device_dot.configure(fg=OK if self._device_ok else MUTED)
        if not silent:
            self._log("stopped; firmware lighting should resume within ~1 s")

    def _return_to_stock(self):
        self._stop()
        messagebox.showinfo(
            "Return to stock lighting",
            "Software control is stopped, so the keyboard's own lighting is back.\n\n"
            "To be certain:\n"
            "1. Wait 2 seconds.\n"
            "2. Press your usual Fn lighting keys.\n"
            "3. If anything looks stuck, unplug the receiver, wait 5 s, replug.\n\n"
            "No persistent setting was changed by this app.")

    # -- profiles ----------------------------------------------------------
    def _profiles(self) -> list[Path]:
        PROFILE_DIR.mkdir(exist_ok=True)
        return sorted(PROFILE_DIR.glob("*.json"))

    def _reload_profiles(self):
        names = [p.stem for p in self._profiles()]
        self.profile_box.configure(values=names)
        if names and self.profile_var.get() not in names:
            self.profile_var.set(names[0])

    def _save_profile(self):
        name = simpledialog.askstring("Save profile", "Profile name:", parent=self.root)
        if not name:
            return
        safe = "".join(c for c in name if c.isalnum() or c in " -_").strip()
        if not safe:
            return
        data = {
            "effect": self.state.effect,
            "color": self.state.color,
            "brightness": self.state.brightness,
            "speed": self.state.speed,
            "per_key": {str(k): v for k, v in self.state.per_key.items()},
        }
        path = PROFILE_DIR / f"{safe}.json"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self._reload_profiles()
        self.profile_var.set(safe)
        self._log(f"profile saved: {path.name}")

    def _load_profile(self):
        name = self.profile_var.get()
        if not name:
            return
        path = PROFILE_DIR / f"{name}.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            effect = data.get("effect", "solid")
            if effect not in core.EFFECTS:
                effect = "solid"
            self.state.effect = effect
            self.state.color = data.get("color", "#22d3ee")
            self.state.brightness = int(data.get("brightness", 100))
            self.state.speed = int(data.get("speed", 50))
            self.state.per_key = {int(k): v for k, v in data.get("per_key", {}).items()}
            for v in self.state.per_key.values():
                core.hex_to_rgb(v)
        except Exception as exc:
            messagebox.showerror("Profile error", str(exc))
            return
        self.effect_var.set(self.state.effect)
        self.swatch.configure(bg=self.state.color, activebackground=self.state.color)
        self.bright.set(self.state.brightness)
        self.speed.set(self.state.speed)
        self.bright_label.configure(text=f"Brightness  {self.state.brightness}%")
        self.speed_label.configure(text=f"Speed  {self.state.speed}%")
        self._log(f"profile loaded: {name}")

    def _delete_profile(self):
        name = self.profile_var.get()
        if not name:
            return
        if not messagebox.askyesno("Delete profile", f"Delete '{name}'?"):
            return
        try:
            (PROFILE_DIR / f"{name}.json").unlink()
        except Exception:
            pass
        self._reload_profiles()
        self._log(f"profile deleted: {name}")

    # -- device ------------------------------------------------------------
    def _refresh_device_async(self):
        def work():
            try:
                infos = [r for r in core.find_receivers() if r.output_ok]
                err = None
            except Exception as exc:
                infos, err = [], str(exc)
            self.root.after(0, lambda: self._set_device(infos, err))

        threading.Thread(target=work, daemon=True, name="hydra-discover").start()

    def _set_device(self, infos, err):
        if infos:
            self._device_ok = True
            info = infos[0]
            self.device_var.set(f"{info.product}  ·  {core.VID:04X}:{core.PID:04X}  ·  report 0x13 ok")
            self.device_dot.configure(fg=OK)
            self._log(f"receiver found: {info.product} ({info.manufacturer})")
        else:
            self._device_ok = False
            self.device_var.set("receiver not found")
            self.device_dot.configure(fg=DANGER)
            if err:
                self._log(f"discovery error: {err}", error=True)

    # -- misc --------------------------------------------------------------
    def _log(self, message: str, error: bool = False):
        stamp = time.strftime("%H:%M:%S")
        self.log_box.configure(state="normal")
        self.log_box.insert("end", f"[{stamp}] {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _sync_controls(self):
        self.effect_var.set(self.state.effect)
        self.swatch.configure(bg=self.state.color, activebackground=self.state.color)
        self.bright.set(self.state.brightness)
        self.speed.set(self.state.speed)

    def _on_close(self):
        try:
            self._stop(silent=True)
        finally:
            self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
