"""
Portronics Hydra 10 - 2.4 GHz receiver RGB controller.

SAFETY MODEL
------------
* Only one command family is implemented: 0x88 (live lighting), sent on HID
  output report 0x13 of usage page 0xFF02.
* There is no generic "send bytes" entry point. The packet builder hard-codes
  0x88 and asserts it on every chunk.
* The config command 0x04 (non-volatile, can break typing) is not implemented.
* The 7-byte feature report 0x06 on usage page 0xFF04 is never opened.
* No firmware, EEPROM, driver, or persistent setting is touched.
* Nothing is sent unless the caller opts in with allow_write=True (CLI:
  --allow-write, GUI: explicit confirmation dialog).

The 0x88 frame is a streaming overlay: stop sending, and the keyboard's own
firmware effect resumes. See rollback.md.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
import math
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

_dll_candidates = [
    Path(__file__).resolve().parent.parent,
    Path(__file__).resolve().parent.parent.parent,
]
_meipass = getattr(sys, "_MEIPASS", None)
if _meipass:
    _dll_candidates.insert(0, Path(_meipass))

for _dll_dir in _dll_candidates:
    if sys.platform == "win32" and _dll_dir.is_dir():
        os.environ["PATH"] = f"{_dll_dir}{os.pathsep}{os.environ.get('PATH', '')}"
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(str(_dll_dir))

try:
    import hid
except ImportError:  # pragma: no cover
    hid = None


class _HidDeviceCompat:
    """Adapter exposing cython-hidapi's `hid.device()` interface on `hid.Device`."""

    def __init__(self) -> None:
        self._dev = None

    def open_path(self, path: bytes | str) -> None:
        raw_path = path.encode("utf-8") if isinstance(path, str) else path
        self._dev = hid.Device(path=raw_path)

    def get_report_descriptor(self) -> bytes:
        return self._dev.get_report_descriptor()

    def write(self, data: bytes | bytearray) -> int:
        return self._dev.write(bytes(data))

    def close(self) -> None:
        if self._dev is not None:
            try:
                self._dev.close()
            finally:
                self._dev = None


def _new_hid_device():
    return hid.device() if hasattr(hid, "device") else _HidDeviceCompat()

# --------------------------------------------------------------------------
# Hardware identity
# --------------------------------------------------------------------------
VID = 0x3554
PID = 0xFA09
PRODUCT_HINT = "Hydra"

REPORT_ID = 0x13
PAYLOAD_SIZE = 19          # bytes after the report ID
CHUNK = 14                 # lighting payload bytes per chunk
CMD_LIGHTING = 0x88        # the only command this module can emit
CHUNKS_PER_SEC = 60        # measured clean ceiling is ~64
CHUNK_GAP_S = 0.013        # start-to-start
MAX_CHUNKS = 7             # 7 colours + 68 keys = 96 bytes = 7 chunks
KEYFRAME_INTERVAL_S = 3.0  # full 96-slot refresh (unmapped slots black)

# Pacing profiles. The 2.4 GHz dongle is the bottleneck, not the host: a
# full-board frame is 6-7 chunks and the measured clean ceiling is ~64
# chunks/s, so ~8.6-10.7 FPS is the practical maximum.
RATE_PROFILES: dict[str, tuple[int, float]] = {
    "safe": (60, 0.013),   # default; ~8.6 FPS full board, ~10 FPS solid
    "fast": (64, 0.012),   # measured ceiling; ~9.1 FPS full board
}

# --------------------------------------------------------------------------
# 68-key layout. led = hardware matrix index (column-major, 6-stride).
# x/w are key units; row 0..4. Geometry matches the Hydra 10 (65%-style).
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Key:
    label: str
    row: int
    x: float
    w: float
    led: int

    @property
    def col(self) -> float:
        return (self.x + self.w / 2.0) / 17.5


KEYS: list[Key] = [
    Key("Esc", 0, 0, 1, 1), Key("1", 0, 1, 1, 7), Key("2", 0, 2, 1, 13),
    Key("3", 0, 3, 1, 19), Key("4", 0, 4, 1, 25), Key("5", 0, 5, 1, 31),
    Key("6", 0, 6, 1, 37), Key("7", 0, 7, 1, 43), Key("8", 0, 8, 1, 49),
    Key("9", 0, 9, 1, 55), Key("0", 0, 10, 1, 61), Key("-", 0, 11, 1, 67),
    Key("=", 0, 12, 1, 73), Key("Backspace", 0, 13, 2, 79),
    Key("Del", 0, 16.25, 1, 91),
    Key("Tab", 1, 0, 1.5, 2), Key("Q", 1, 1.5, 1, 8), Key("W", 1, 2.5, 1, 14),
    Key("E", 1, 3.5, 1, 20), Key("R", 1, 4.5, 1, 26), Key("T", 1, 5.5, 1, 32),
    Key("Y", 1, 6.5, 1, 38), Key("U", 1, 7.5, 1, 44), Key("I", 1, 8.5, 1, 50),
    Key("O", 1, 9.5, 1, 56), Key("P", 1, 10.5, 1, 62), Key("[", 1, 11.5, 1, 68),
    Key("]", 1, 12.5, 1, 74), Key("\\", 1, 13.5, 1.5, 80),
    Key("Home", 1, 16.25, 1, 92),
    Key("Caps", 2, 0, 1.75, 3), Key("A", 2, 1.75, 1, 9), Key("S", 2, 2.75, 1, 15),
    Key("D", 2, 3.75, 1, 21), Key("F", 2, 4.75, 1, 27), Key("G", 2, 5.75, 1, 33),
    Key("H", 2, 6.75, 1, 39), Key("J", 2, 7.75, 1, 45), Key("K", 2, 8.75, 1, 51),
    Key("L", 2, 9.75, 1, 57), Key(";", 2, 10.75, 1, 63), Key("'", 2, 11.75, 1, 69),
    Key("Enter", 2, 12.75, 2.25, 81),
    Key("PgUp", 2, 16.25, 1, 93),
    Key("Shift", 3, 0, 2.25, 4), Key("Z", 3, 2.25, 1, 10), Key("X", 3, 3.25, 1, 16),
    Key("C", 3, 4.25, 1, 22), Key("V", 3, 5.25, 1, 28), Key("B", 3, 6.25, 1, 34),
    Key("N", 3, 7.25, 1, 40), Key("M", 3, 8.25, 1, 46), Key(",", 3, 9.25, 1, 52),
    Key(".", 3, 10.25, 1, 58), Key("/", 3, 11.25, 1, 64),
    Key("Shift", 3, 12.25, 1.75, 82), Key("Up", 3, 15.25, 1, 88),
    Key("PgDn", 3, 16.25, 1, 94),
    Key("Ctrl", 4, 0, 1.25, 5), Key("Win", 4, 1.25, 1.25, 11),
    Key("Alt", 4, 2.5, 1.25, 17), Key("Space", 4, 3.75, 6.25, 35),
    Key("Alt", 4, 10, 1.25, 53), Key("Fn", 4, 11.25, 1.25, 59),
    Key("Ctrl", 4, 12.5, 1.25, 65), Key("Left", 4, 14, 1, 83),
    Key("Down", 4, 15.25, 1, 89), Key("Right", 4, 16.25, 1, 95),
]
KEY_LEDS = [k.led for k in KEYS]
KEY_LED_SET = set(KEY_LEDS)
UNMAPPED = [i for i in range(96) if i not in KEY_LED_SET]

assert len(KEYS) == 68, "layout must contain 68 keys"
assert len(set(KEY_LEDS)) == 68, "duplicate LED index in layout"

# --------------------------------------------------------------------------
# Colour helpers
# --------------------------------------------------------------------------
def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.strip().lstrip("#")
    if len(value) != 6:
        raise ValueError(f"expected RRGGBB, got {value!r}")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def rgb_to_hex(rgb: Iterable[float]) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(v)))):02x}" for v in rgb)


def hsv_to_rgb(h: float, s: float, v: float) -> tuple[int, int, int]:
    h = h % 360
    c = v * s
    x = c * (1 - abs((h / 60) % 2 - 1))
    m = v - c
    if h < 60:
        r, g, b = c, x, 0
    elif h < 120:
        r, g, b = x, c, 0
    elif h < 180:
        r, g, b = 0, c, x
    elif h < 240:
        r, g, b = 0, x, c
    elif h < 300:
        r, g, b = x, 0, c
    else:
        r, g, b = c, 0, x
    return tuple(int(round((n + m) * 255)) for n in (r, g, b))  # type: ignore[return-value]


def scale(rgb: tuple[int, int, int], pct: float) -> tuple[int, int, int]:
    k = max(0.0, min(100.0, pct)) / 100.0
    return tuple(int(round(c * k)) for c in rgb)  # type: ignore[return-value]


def _dist2(a, b) -> float:
    dr, dg, db = a[0] - b[0], a[1] - b[1], a[2] - b[2]
    return 2 * dr * dr + 4 * dg * dg + 3 * db * db


def median_cut(points: list[tuple[int, int, int]], k: int) -> list[tuple[int, int, int]]:
    """Split RGB points into at most k clusters (median cut)."""
    if k <= 1 or len(points) <= k:
        return list(points)
    boxes = [list(points)]
    while len(boxes) < k:
        best_i, best_score = -1, -1.0
        for i, box in enumerate(boxes):
            if len(box) < 2:
                continue
            for ch in range(3):
                lo = min(p[ch] for p in box)
                hi = max(p[ch] for p in box)
                score = (hi - lo) * len(box) * (2 if ch == 1 else 1)
                if score > best_score:
                    best_i, best_score = i, score
        if best_i < 0:
            break
        box = boxes.pop(best_i)
        # choose channel with largest spread
        spreads = [max(p[c] for p in box) - min(p[c] for p in box) for c in range(3)]
        ch = spreads.index(max(spreads))
        box.sort(key=lambda p: p[ch])
        mid = len(box) // 2
        boxes.extend([box[:mid], box[mid:]])
    out = []
    for box in boxes:
        n = len(box)
        out.append(tuple(int(round(sum(p[c] for p in box) / n)) for c in range(3)))  # type: ignore[arg-type]
    return out


def group_leds(colors: list[tuple[int, int, int]], max_groups: int,
               indices: Iterable[int] | None = None) -> list[tuple[tuple[int, int, int], list[int]]]:
    """Group LED indices sharing a colour, merging down to max_groups."""
    buckets: dict[tuple[int, int, int], list[int]] = {}
    for idx in (range(len(colors)) if indices is None else indices):
        c = colors[idx]
        buckets.setdefault((c[0], c[1], c[2]), []).append(idx)
    if len(buckets) <= max_groups:
        return [(c, ids) for c, ids in buckets.items()]

    points = list(buckets.keys())
    centers = median_cut(points, max_groups)
    merged: dict[tuple[int, int, int], list[int]] = {c: [] for c in centers}
    for c, ids in buckets.items():
        best = min(centers, key=lambda p: _dist2(p, c))
        merged[best].extend(ids)
    return [(c, ids) for c, ids in merged.items() if ids]


# --------------------------------------------------------------------------
# Frame building (0x88 only)
# --------------------------------------------------------------------------
def encode_groups(groups: list[tuple[tuple[int, int, int], list[int]]]) -> bytes:
    out = bytearray()
    for (r, g, b), indices in groups:
        if not indices:
            continue
        if len(indices) > 255:
            raise ValueError("group too large")
        out += bytes((r & 0xFF, g & 0xFF, b & 0xFF, len(indices)))
        out += bytes(i & 0xFF for i in indices)
    return bytes(out)


def build_chunks(payload: bytes) -> list[bytes]:
    if not payload:
        return []
    total = (len(payload) + CHUNK - 1) // CHUNK
    if total > 255:
        raise ValueError("payload needs more than 255 chunks")
    chunks = []
    for i in range(total):
        part = payload[i * CHUNK:(i + 1) * CHUNK]
        data = bytearray(PAYLOAD_SIZE)
        data[0] = CMD_LIGHTING
        data[1] = total
        data[2] = i
        data[3] = 0x10 + len(part)
        data[4:4 + len(part)] = part
        data[18] = (REPORT_ID + sum(data[:18])) & 0xFF
        assert data[0] == 0x88
        chunks.append(bytes(data))
    return chunks


def build_solid_chunks(rgb: tuple[int, int, int], indices: list[int] | None = None) -> list[bytes]:
    idx = indices if indices is not None else KEY_LEDS
    return build_chunks(encode_groups([(rgb, idx)]))


def describe_chunks(chunks: list[bytes]) -> str:
    return " ".join((bytes([REPORT_ID]) + c).hex(" ") for c in chunks)


# --------------------------------------------------------------------------
# Effects
# --------------------------------------------------------------------------
EFFECTS = ("off", "solid", "breathing", "spectrum", "rainbow", "rainbow_wave",
           "pulse", "per_key", "screen", "music")


@dataclass
class LightingState:
    effect: str = "solid"
    color: str = "#22d3ee"
    brightness: int = 100
    speed: int = 50
    per_key: dict[int, str] = field(default_factory=dict)
    max_chunks: int = MAX_CHUNKS
    # music values written by the optional audio thread
    level: float = 0.0
    bass: float = 0.0
    mid: float = 0.0
    treble: float = 0.0

    def speed_factor(self) -> float:
        return 0.15 + (max(0, min(100, self.speed)) / 100.0) * 2.35


class EffectEngine:
    """Pure effect math: t (ms) -> 96 RGB triples."""

    def __init__(self, screen_sampler: Callable[[], list[tuple[int, int, int]]] | None = None):
        self._screen = screen_sampler

    def frame(self, state: LightingState, t_ms: float) -> list[tuple[int, int, int]]:
        out = [(0, 0, 0)] * 96
        base = hex_to_rgb(state.color)
        b = state.brightness
        sf = state.speed_factor()
        effect = state.effect

        if effect == "off":
            return out

        if effect == "screen" and self._screen is not None:
            sampled = self._screen()
            for k, rgb in zip(KEYS, sampled):
                out[k.led] = scale(rgb, b)
            return out

        if effect == "music":
            level = max(0.0, min(1.0, state.level))
            # low frequencies -> red, mids -> green, highs -> blue, scaled by level
            out_rgb = (
                int(min(255, state.bass * 255 * 1.2)),
                int(min(255, state.mid * 255 * 1.2)),
                int(min(255, state.treble * 255 * 1.2)),
            )
            dim = 0.15 + 0.85 * level
            return [scale(out_rgb, b * dim)] * 96

        if effect == "per_key":
            for led, value in list(state.per_key.items()):
                if 0 <= led < 96:
                    out[led] = scale(hex_to_rgb(value), b)
            return out

        for key in KEYS:
            if effect == "solid":
                rgb = base
            elif effect == "breathing":
                phase = (t_ms * 0.001 * sf) % (2 * math.pi)
                wave = (math.sin(phase) + 1) / 2
                rgb = scale(base, b * (0.08 + 0.92 * wave))
                out[key.led] = rgb
                continue
            elif effect == "spectrum":
                rgb = hsv_to_rgb((t_ms * 0.06 * sf) % 360, 1, 1)
            elif effect == "rainbow":
                rgb = hsv_to_rgb((key.col * 360 + t_ms * 0.03 * sf) % 360, 1, 1)
            elif effect == "rainbow_wave":
                rgb = hsv_to_rgb((key.row * 40 + key.col * 220 + t_ms * 0.08 * sf) % 360, 0.95, 1)
            elif effect == "pulse":
                dist = math.hypot(key.col - 0.5, (key.row - 2) / 4)
                phase = t_ms * 0.0035 * sf - dist * 4.2
                wave = (math.sin(phase) + 1) / 2
                rgb = scale(base, b * (0.06 + 0.94 * wave))
                out[key.led] = rgb
                continue
            else:
                rgb = base
            out[key.led] = scale(rgb, b)
        return out


# --------------------------------------------------------------------------
# Device access
# --------------------------------------------------------------------------
def _descriptor_reports(desc: bytes) -> dict[int, dict[str, int]]:
    """Minimal parser: report_id -> {input,output,feature} byte sizes."""
    reports: dict[int, dict[str, int]] = {}
    i = 0
    size = count = report_id = 0
    page = 0
    while i < len(desc):
        p = desc[i]
        if p == 0xFE:
            i += 3 + desc[i + 1]
            continue
        n = (0, 1, 2, 4)[p & 3]
        typ = (p >> 2) & 3
        tag = (p >> 4) & 0xF
        val = int.from_bytes(desc[i + 1:i + 1 + n], "little") if n else 0
        i += 1 + n
        if typ == 1:
            if tag == 0:
                page = val
            elif tag == 7:
                size = val
            elif tag == 8:
                report_id = val
            elif tag == 9:
                count = val
        elif typ == 0 and tag in (8, 9, 11):
            kind = {8: "input", 9: "output", 11: "feature"}[tag]
            e = reports.setdefault(report_id, {"input": 0, "output": 0, "feature": 0})
            e[kind] += (size * count + 7) // 8
    return reports


@dataclass
class ReceiverInfo:
    path: bytes
    product: str
    manufacturer: str
    interface: int
    usage_page: int
    usage: int
    output_ok: bool
    reports: dict[int, dict[str, int]]
    descriptor_hex: str

    def summary(self) -> str:
        lines = [
            f"product      : {self.product}",
            f"manufacturer : {self.manufacturer}",
            f"VID:PID      : {VID:04X}:{PID:04X}",
            f"interface    : {self.interface}",
            f"usage page   : 0x{self.usage_page:04X} / 0x{self.usage:02X}",
            f"report 0x13  : {self.reports.get(0x13, {})}",
            f"RGB channel  : {'OK (19-byte output)' if self.output_ok else 'NOT FOUND'}",
        ]
        return "\n".join(lines)


def require_hid():
    if hid is None:
        raise RuntimeError("hidapi is not installed. Run: pip install hidapi")


def has_receiver_present() -> bool:
    """Fast read-only presence check for the 3554:FA09 2.4 GHz receiver."""
    if hid is None:
        return False
    try:
        return any(
            d.get("usage_page", 0) >= 0xFF00 for d in hid.enumerate(VID, PID)
        )
    except Exception:
        return False


@contextmanager
def _high_res_timer():
    """Request 1 ms Windows multimedia timer resolution during active streaming."""
    winmm = None
    if sys.platform == "win32":
        try:
            winmm = ctypes.windll.winmm
            winmm.timeBeginPeriod(1)
        except Exception:
            winmm = None
    try:
        yield
    finally:
        if winmm is not None:
            try:
                winmm.timeEndPeriod(1)
            except Exception:
                pass


def find_receivers() -> list[ReceiverInfo]:
    """Read-only discovery. Opens each vendor collection to read its descriptor."""
    require_hid()
    found: list[ReceiverInfo] = []
    for d in hid.enumerate(VID, PID):
        if d.get("usage_page", 0) < 0xFF00:
            continue
        path = d["path"]
        desc = b""
        reports: dict[int, dict[str, int]] = {}
        try:
            dev = _new_hid_device()
            dev.open_path(path)
            try:
                desc = bytes(dev.get_report_descriptor())
            finally:
                dev.close()
            reports = _descriptor_reports(desc)
        except Exception:
            desc = b""
        out = reports.get(REPORT_ID, {}).get("output", 0)
        found.append(ReceiverInfo(
            path=path,
            product=d.get("product_string") or "",
            manufacturer=d.get("manufacturer_string") or "",
            interface=d.get("interface_number", -1),
            usage_page=d.get("usage_page", 0),
            usage=d.get("usage", 0),
            output_ok=(out == PAYLOAD_SIZE),
            reports=reports,
            descriptor_hex=desc.hex(),
        ))
    return found


class HydraController:
    """Owns the HID handle. Refuses to open without a verified 0x13 output."""

    def __init__(self, info: ReceiverInfo | None = None, rate: str = "safe"):
        require_hid()
        self.info = info or self._pick()
        if not self.info.output_ok:
            raise RuntimeError(
                "Receiver does not advertise a 19-byte output report 0x13 on "
                "usage page 0xFF02. Refusing to open."
            )
        self.chunks_per_sec, self.chunk_gap = RATE_PROFILES.get(
            rate, RATE_PROFILES["safe"]
        )
        self.rate = rate if rate in RATE_PROFILES else "safe"
        self._dev = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_error: str | None = None
        self.frames_sent = 0
        self.chunks_sent = 0

    def set_rate(self, rate: str):
        """Change chunk pacing live. Only timing changes; the command is 0x88."""
        if rate in RATE_PROFILES:
            self.chunks_per_sec, self.chunk_gap = RATE_PROFILES[rate]
            self.rate = rate

    @staticmethod
    def _pick() -> ReceiverInfo:
        candidates = [r for r in find_receivers() if r.output_ok]
        if not candidates:
            raise RuntimeError(
                "No Hydra 10 receiver with output report 0x13 found. "
                "Is the 2.4 GHz receiver plugged in and the board switched to 2.4 GHz?"
            )
        return candidates[0]

    # -- lifecycle ---------------------------------------------------------
    def open(self):
        if self._dev is None:
            dev = _new_hid_device()
            dev.open_path(self.info.path)
            self._dev = dev

    def close(self):
        self.stop()
        with self._lock:
            if self._dev is not None:
                try:
                    self._dev.close()
                finally:
                    self._dev = None

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- raw frame send ----------------------------------------------------
    def send_chunks(self, chunks: list[bytes]):
        """Send pre-built 0x88 chunks. Validates every byte of the command."""
        if not self._dev:
            self.open()
        for i, chunk in enumerate(chunks):
            if len(chunk) != PAYLOAD_SIZE or chunk[0] != CMD_LIGHTING:
                raise RuntimeError("refusing to send a non-0x88 packet")
            t0 = time.perf_counter()
            n = self._dev.write(bytes([REPORT_ID]) + chunk)
            if n != PAYLOAD_SIZE + 1:
                raise RuntimeError(f"short HID write: {n} bytes")
            self.chunks_sent += 1
            if i < len(chunks) - 1:
                elapsed = time.perf_counter() - t0
                if elapsed < self.chunk_gap:
                    time.sleep(self.chunk_gap - elapsed)

    def send_colors(self, colors: list[tuple[int, int, int]], max_chunks: int = MAX_CHUNKS):
        max_groups = max(1, (max_chunks * CHUNK - len(KEY_LEDS)) // 4)
        groups = group_leds(colors, max_groups, KEY_LEDS)
        payload = encode_groups(groups)
        chunks = build_chunks(payload)
        if len(chunks) > MAX_CHUNKS + 3:
            raise RuntimeError("internal error: frame exceeds chunk budget")
        self.send_chunks(chunks)
        return len(chunks)

    # -- streaming ---------------------------------------------------------
    def start(self, state: LightingState, engine: EffectEngine | None = None,
              on_error: Callable[[str], None] | None = None):
        if self._thread and self._thread.is_alive():
            return
        self.open()
        self._stop.clear()
        engine = engine or EffectEngine()
        self._thread = threading.Thread(
            target=self._run, args=(state, engine, on_error), daemon=True, name="hydra-stream"
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout)

    def _run(self, state: LightingState, engine: EffectEngine, on_error):
        start = time.perf_counter()
        last_hash = None
        last_send = 0.0
        last_full = start
        max_groups = max(1, (MAX_CHUNKS * CHUNK - len(KEY_LEDS)) // 4)
        try:
            with _high_res_timer():
                while not self._stop.is_set():
                    frame_start = time.perf_counter()
                    t_ms = (frame_start - start) * 1000.0
                    colors = engine.frame(state, t_ms)

                    # Keyframe (68 keys + the 28 unmapped matrix slots held black)
                    # every few seconds. The first frame is a normal 6-chunk frame.
                    full_due = (frame_start - last_full) >= KEYFRAME_INTERVAL_S
                    groups = group_leds(colors, max_groups, KEY_LEDS)
                    if full_due:
                        groups.append(((0, 0, 0), list(UNMAPPED)))
                        last_full = frame_start

                    chunks = build_chunks(encode_groups(groups))
                    digest = hash(b"".join(chunks))
                    static = state.effect in ("solid", "per_key", "off")

                    # Static colours are refreshed at 1 Hz, not at the animation rate.
                    if static and digest == last_hash and (frame_start - last_send) < 1.0:
                        time.sleep(0.015)
                        continue

                    self.send_chunks(chunks)
                    self.frames_sent += 1
                    last_hash = digest
                    last_send = frame_start

                    budget = len(chunks) / self.chunks_per_sec
                    elapsed = time.perf_counter() - frame_start
                    if budget > elapsed:
                        time.sleep(budget - elapsed)
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            if on_error:
                on_error(str(exc))


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def cmd_info():
    print(f"VID:PID {VID:04X}:{PID:04X}")
    infos = find_receivers()
    if not infos:
        print("No matching HID collections found.")
        return 1
    for i, info in enumerate(infos):
        print(f"\n[{i}] {info.summary()}")
        print(f"    descriptor: {info.descriptor_hex}")
    ok = [i for i in infos if i.output_ok]
    print(f"\n{len(ok)} collection(s) with a verified 19-byte output report 0x13.")
    print("Read-only discovery. No report was sent.")
    return 0 if ok else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="Portronics Hydra 10 receiver RGB controller")
    ap.add_argument("--info", action="store_true", help="read-only identification, then exit")
    ap.add_argument("--dry-run", action="store_true", help="build and print packets, send nothing")
    ap.add_argument("--solid", metavar="RRGGBB", help="solid colour to send")
    ap.add_argument("--effect", default="solid",
                    choices=["solid", "breathing", "spectrum", "rainbow", "rainbow_wave", "pulse"],
                    help="effect to stream for --seconds (default solid)")
    ap.add_argument("--rate", default="safe", choices=sorted(RATE_PROFILES),
                    help="chunk pacing profile (default safe)")
    ap.add_argument("--seconds", type=float, default=3.0, help="duration for --solid (default 3)")
    ap.add_argument("--allow-write", action="store_true", help="required to transmit anything")
    args = ap.parse_args(argv)

    if args.info:
        return cmd_info()

    if not args.solid and args.effect == "solid":
        ap.print_help()
        return 0

    color_hex = (args.solid or "22d3ee").lstrip("#")
    color = hex_to_rgb(color_hex)
    chunks = build_solid_chunks(color)
    print(f"solid #{color_hex} -> {len(chunks)} chunk(s), {len(chunks) * 20} bytes on wire")
    print(f"effect={args.effect} rate={args.rate} "
          f"({RATE_PROFILES[args.rate][0]} chunks/s)")
    print(describe_chunks(chunks))

    if args.dry_run:
        print("dry run: nothing sent")
        return 0
    if not args.allow_write:
        print("refusing to write without --allow-write", file=sys.stderr)
        return 3

    info = HydraController._pick()
    print(info.summary())
    ctrl = HydraController(info, rate=args.rate)
    state = LightingState(effect=args.effect, color="#" + color_hex, brightness=100)
    ctrl.start(state)
    try:
        time.sleep(max(0.2, args.seconds))
    finally:
        ctrl.stop()
        ctrl.close()
    print(f"frames={ctrl.frames_sent} chunks={ctrl.chunks_sent}")
    if ctrl.last_error:
        print(f"stream error: {ctrl.last_error}", file=sys.stderr)
        return 4
    print("stopped; the keyboard's firmware lighting should resume")
    return 0


if __name__ == "__main__":
    sys.exit(main())
