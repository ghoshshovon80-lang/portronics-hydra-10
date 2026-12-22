"""
Portronics Hydra 10 - Dual-Mode RGB controller (USB Wired + 2.4 GHz Receiver).

SAFETY MODEL
------------
* Only transient RAM live-lighting commands are implemented:
  - 2.4 GHz wireless receiver (3554:FA09): command 0x88 on HID output report
    0x13 of usage page 0xFF02.
  - USB Wired mode (258A:010C): transient stream command 0x08 on 520-byte HID
    feature report 0x06 of usage page 0xFF00 (MI_01&Col06).
* There is no generic "send bytes" entry point. Packet builders hard-code and
  assert the transient command bytes (0x88 wireless / 0x08 wired) on every frame.
* Non-volatile config write command 0x04 (which can break typing) is NEVER
  implemented or sent.
* The 7-byte feature report 0x06 on wireless 0xFF04 and non-streaming wired
  collections (Col03 / Col05) are never opened.
* No firmware, EEPROM, driver, or persistent setting is touched.
* Nothing is sent unless the caller opts in with allow_write=True (CLI:
  --allow-write, GUI: explicit confirmation dialog).

Both 0x88 (2.4 GHz) and 0x08 (USB Wired) are transient streaming overlays:
stop sending, and the keyboard's own firmware effect resumes. See rollback.md.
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

    def send_feature_report(self, data: bytes | bytearray) -> int:
        return self._dev.send_feature_report(bytes(data))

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
WIRED_VID = 0x258A
WIRED_PID = 0x010C
WIRED_USAGE_PAGE = 0xFF00
PRODUCT_HINT = "Hydra"

SUPPORTED_DEVICES: tuple[tuple[int, int, str], ...] = (
    (WIRED_VID, WIRED_PID, "wired_usb"),
    (VID, PID, "wireless_24g"),
)

# 2.4 GHz wireless dongle (3554:FA09) constants
REPORT_ID = 0x13
PAYLOAD_SIZE = 19          # bytes after the report ID
CHUNK = 14                 # lighting payload bytes per chunk
CMD_LIGHTING = 0x88        # the only wireless command this module can emit
CHUNKS_PER_SEC = 60        # measured clean ceiling is ~64
CHUNK_GAP_S = 0.013        # start-to-start
MAX_CHUNKS = 7             # 7 colours + 68 keys = 96 bytes = 7 chunks
KEYFRAME_INTERVAL_S = 3.0  # full 96-slot refresh (unmapped slots black)

# USB Wired mode (258A:010C) transient live-streaming constants
WIRED_REPORT_ID = 0x06
WIRED_PAYLOAD_SIZE = 519   # descriptor Feature size (520 bytes total w/ RID)
WIRED_PACKET_SIZE = 520    # 8-byte header + interleaved RGB triplets
CMD_WIRED_STREAM = 0x08    # transient RAM live-stream command only (no 0x04)
WIRED_HEADER = bytes((WIRED_REPORT_ID, CMD_WIRED_STREAM, 0x00, 0x00, 0x01, 0x00, 0x7A, 0x01))
_ZERO_WIRED = bytes(WIRED_PACKET_SIZE)
WIRED_CHANNEL_ORDERS = ("RGB", "GRB")

# Pacing profiles.
# - 2.4 GHz dongle is chunk-rate limited (~64 chunks/s -> ~8.6-10.7 FPS).
# - USB Wired streams single 520-byte feature frames (30 or 45 FPS, leaving a
#   USB control-transfer settle margin so HidD_SetFeature stays rock-solid).
RATE_PROFILES: dict[str, tuple[int, float]] = {
    "safe": (60, 0.013),   # default; ~8.6 FPS full board, ~10 FPS solid
    "fast": (64, 0.012),   # measured ceiling; ~9.1 FPS full board
}
WIRED_RATE_PROFILES: dict[str, tuple[int, float]] = {
    "safe": (30, 1.0 / 30.0),   # smooth 30 FPS USB wired streaming
    "fast": (45, 1.0 / 45.0),   # 45 FPS wired ceiling with clean USB control margin
}
_MIN_WIRED_IDLE_S = 0.004       # settle gap between HidD_SetFeature calls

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

_KEY_GEO: tuple[tuple[int, int, float, float], ...] = tuple(
    (k.led, k.row, k.col, math.hypot(k.col - 0.5, (k.row - 2) / 4))
    for k in KEYS
)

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
# Wired USB frame building (0x08 transient RAM stream only)
# --------------------------------------------------------------------------
def build_wired_frame(
    colors: list[tuple[int, int, int]],
    order: str = "RGB",
    buf: bytearray | None = None,
) -> bytearray:
    """Build a 520-byte transient live-stream Feature report (cmd 0x08) for 258A:010C."""
    pkt = buf if buf is not None else bytearray(WIRED_PACKET_SIZE)
    if len(pkt) != WIRED_PACKET_SIZE:
        raise ValueError(f"wired packet buffer must be {WIRED_PACKET_SIZE} bytes")
    pkt[:] = _ZERO_WIRED
    pkt[0:8] = WIRED_HEADER
    swap_rg = order.upper() == "GRB"
    limit = min(len(colors), 96)
    for idx in range(limit):
        r, g, b = colors[idx]
        off = 8 + idx * 3
        if swap_rg:
            pkt[off] = g & 0xFF
            pkt[off + 1] = r & 0xFF
        else:
            pkt[off] = r & 0xFF
            pkt[off + 1] = g & 0xFF
        pkt[off + 2] = b & 0xFF
    assert pkt[0] == WIRED_REPORT_ID and pkt[1] == CMD_WIRED_STREAM
    return pkt


# --------------------------------------------------------------------------
# Effects
# --------------------------------------------------------------------------
EFFECTS = (
    "off",
    "solid",
    "gradient",
    "breathing",
    "pulse",
    "spectrum",
    "rainbow",
    "rainbow_wave",
    "reactive",
    "sysmon",
    "per_key",
    "pixel_art",
    "screen",
    "music",
)

MUSIC_PALETTE_STOPS: dict[str, tuple[tuple[int, int, int], ...]] = {
    "rainbow": (
        (255, 24, 24),    # Red
        (255, 120, 0),    # Orange
        (255, 225, 0),    # Yellow
        (20, 240, 70),    # Green
        (0, 225, 255),    # Cyan
        (35, 95, 255),    # Blue
        (175, 40, 255),   # Violet
        (255, 24, 24),    # Wrap back to Red cleanly
    ),
    "fire": (
        (215, 12, 12),    # Deep Red
        (255, 88, 0),     # Bright Orange
        (255, 185, 10),   # Amber
        (255, 235, 45),   # Golden Yellow
    ),
    "cyberpunk": (
        (255, 20, 150),   # Hot Magenta
        (145, 45, 255),   # Deep Violet
        (0, 230, 255),    # Electric Cyan
        (245, 245, 35),   # Acid Yellow
        (255, 20, 150),   # Loop
    ),
    "aurora": (
        (16, 225, 125),   # Emerald Green
        (0, 235, 200),    # Aqua
        (0, 205, 255),    # Cyan
        (35, 90, 255),    # Deep Blue
        (160, 65, 255),   # Violet
        (16, 225, 125),   # Loop
    ),
    "sunset": (
        (230, 22, 55),    # Crimson
        (255, 92, 65),    # Coral
        (255, 155, 12),   # Amber
        (255, 215, 40),   # Gold
        (165, 70, 235),   # Soft Purple
        (230, 22, 55),    # Loop
    ),
    "matrix": (
        (15, 145, 45),    # Deep Emerald
        (135, 255, 20),   # Bright Lime
        (20, 255, 90),    # Neon Green
        (0, 225, 185),    # Teal
        (230, 255, 240),  # White peak flash
    ),
    "mono": (
        (160, 215, 255),  # Ice Blue
        (225, 240, 255),  # Cool White
        (255, 255, 255),  # Pure White
    ),
}

_SYSMON_METER_LEDS = (7, 13, 19, 25, 31, 37, 43, 49, 55, 61, 67, 73)  # keys 1..=
_SYSMON_METER_INDEX = {led: idx for idx, led in enumerate(_SYSMON_METER_LEDS)}


def _lerp_rgb(
    a: tuple[int, int, int], b: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _gradient_sample(stops: tuple[tuple[int, int, int], ...], t: float) -> tuple[int, int, int]:
    """Smoothly interpolate across an arbitrary list of RGB color stops."""
    if not stops:
        return (34, 211, 238)
    if len(stops) == 1:
        return stops[0]
    t = max(0.0, min(1.0, t))
    scaled = t * (len(stops) - 1)
    idx = min(len(stops) - 2, int(scaled))
    frac = scaled - idx
    return _lerp_rgb(stops[idx], stops[idx + 1], frac)


def _scale_led_rgb(
    rgb: tuple[int, int, int], energy: float, bk: float, floor: float
) -> tuple[int, int, int]:
    """Gamma-balanced RGB scaling that preserves hue vibrancy and never outputs black when bk > 0."""
    e = max(floor, min(1.0, energy))
    # Gentle LED perceptual gamma keeps mid/low beats colorful while punching highs
    k = bk * (e ** 1.18)
    r = int(round(rgb[0] * k))
    g = int(round(rgb[1] * k))
    b = int(round(rgb[2] * k))
    if bk > 0.01 and r == 0 and g == 0 and b == 0:
        min_k = bk * max(0.08, floor)
        r = max(1, int(round(rgb[0] * min_k))) if rgb[0] else 0
        g = max(1, int(round(rgb[1] * min_k))) if rgb[1] else 0
        b = max(1, int(round(rgb[2] * min_k))) if rgb[2] else 0
        if r == 0 and g == 0 and b == 0:
            return (2, 4, 6)
    return (r, g, b)


def _safe_unit(val: float) -> float:
    if not isinstance(val, (int, float)) or not math.isfinite(val):
        return 0.0
    return max(0.0, min(1.0, float(val)))


def _sysmon_color(load: float) -> tuple[int, int, int]:
    """Interpolate cool blue -> green -> amber -> red for 0..1 load/temp."""
    t = max(0.0, min(1.0, load))
    stops = (
        (0.00, (34, 211, 238)),
        (0.35, (34, 197, 94)),
        (0.68, (245, 158, 11)),
        (1.00, (239, 68, 68)),
    )
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            return _lerp_rgb(c0, c1, (t - t0) / max(1e-6, t1 - t0))
    return stops[-1][1]


@dataclass
class LightingState:
    effect: str = "solid"
    color: str = "#22d3ee"
    color2: str = "#7c5cfc"
    brightness: int = 100
    speed: int = 50
    direction: str = "ltr"
    breath_min: int = 8
    breath_max: int = 100
    breath_curve: str = "sine"
    idle_multiplier: float = 1.0
    per_key: dict[int, str] = field(default_factory=dict)
    max_chunks: int = MAX_CHUNKS
    wired_order: str = "RGB"
    # music values written by the optional audio thread
    level: float = 0.0
    bass: float = 0.0
    mid: float = 0.0
    treble: float = 0.0
    music_palette: str = "rainbow"
    music_floor: float = 0.16
    music_custom_colors: tuple[str, str, str] = ("#ff3b30", "#7c5cfc", "#22d3ee")
    music_last_ts: float = 0.0
    # system monitor values written by SystemMonitorWorker
    sysmon_load: float = 0.0
    sysmon_temp: float | None = None
    sysmon_metric: str = "auto"
    # reactive typing state written by ReactiveTypingWatcher
    reactive_mode: str = "ripple"
    reactive_hits: dict[int, float] = field(default_factory=dict)
    reactive_heat: dict[int, float] = field(default_factory=dict)
    # pixel art studio static hint (avoids redundant HID writes when holding a static shape)
    pixel_art_is_static: bool = False

    def speed_factor(self) -> float:
        return 0.15 + (max(0, min(100, self.speed)) / 100.0) * 2.35


class EffectEngine:
    """Pure effect math: t (ms) -> 96 RGB triples."""

    def __init__(
        self,
        screen_sampler: Callable[[], list[tuple[int, int, int]]] | None = None,
        pixel_art_sampler: Callable[[float], list[tuple[int, int, int]]] | None = None,
    ):
        self._screen = screen_sampler
        self._pixel_art = pixel_art_sampler
        self._hex_cache: dict[str, tuple[int, int, int]] = {}

    def _rgb_cached(self, hex_color: str) -> tuple[int, int, int]:
        rgb = self._hex_cache.get(hex_color)
        if rgb is None:
            rgb = hex_to_rgb(hex_color)
            if len(self._hex_cache) > 256:
                self._hex_cache.clear()
            self._hex_cache[hex_color] = rgb
        return rgb

    @staticmethod
    def _breath_wave(phase: float, curve: str) -> float:
        unit = (phase % (2 * math.pi)) / (2 * math.pi)
        if curve == "triangle":
            return 1.0 - abs(2.0 * unit - 1.0)
        raw = (math.sin(phase) + 1.0) * 0.5
        if curve == "ease":
            return raw * raw * (3.0 - 2.0 * raw)
        return raw

    def frame(self, state: LightingState, t_ms: float) -> list[tuple[int, int, int]]:
        out = [(0, 0, 0)] * 96
        base = self._rgb_cached(state.color)
        base2 = self._rgb_cached(state.color2)
        b = state.brightness
        idle_k = max(0.0, min(1.0, state.idle_multiplier))
        bk = (max(0.0, min(100.0, b)) / 100.0) * idle_k
        sf = state.speed_factor()
        effect = state.effect
        dir_sign = -1.0 if state.direction == "rtl" else 1.0

        if effect == "off" or bk <= 0.001:
            return out

        if effect == "screen" and self._screen is not None:
            sampled = self._screen()
            for k, (r, g, bl) in zip(KEYS, sampled):
                out[k.led] = (int(round(r * bk)), int(round(g * bk)), int(round(bl * bk)))
            return out

        if effect == "pixel_art" and self._pixel_art is not None:
            sampled = self._pixel_art(t_ms)
            for k in KEYS:
                r, g, bl = sampled[k.led] if k.led < len(sampled) else (0, 0, 0)
                out[k.led] = (
                    max(0, min(255, int(round(r * bk)))),
                    max(0, min(255, int(round(g * bk)))),
                    max(0, min(255, int(round(bl * bk)))),
                )
            return out

        if effect == "music":
            level = _safe_unit(state.level)
            bass = _safe_unit(state.bass)
            mid = _safe_unit(state.mid)
            treble = _safe_unit(state.treble)
            # If audio thread stalled/paused >0.45s without fresh samples, decay gracefully to ambient floor
            if state.music_last_ts > 0.0:
                stale_s = time.monotonic() - state.music_last_ts
                if stale_s > 0.45:
                    fade = max(0.0, 1.0 - (stale_s - 0.45) * 1.2)
                    level *= fade
                    bass *= fade
                    mid *= fade
                    treble *= fade

            floor = max(0.10, min(0.45, float(state.music_floor) if math.isfinite(state.music_floor) else 0.16))
            shimmer = 0.88 + 0.12 * math.sin(t_ms * 0.0024)
            eff_floor = floor * shimmer
            flow_phase = t_ms * 0.0022 * (0.65 + 1.45 * level)
            pal = state.music_palette
            if pal == "spectrum":
                pal = "rainbow"

            if pal == "freq_split":
                # Bass = Red/Orange (bottom), Mid = Yellow/Green (middle), Treble = Cyan/Blue/Violet (top)
                bass_stops = ((255, 28, 20), (255, 115, 0))
                mid_stops = ((255, 225, 0), (20, 240, 85))
                treb_stops = ((0, 225, 255), (45, 95, 255), (175, 40, 255))
                for led, row, col, _ in _KEY_GEO:
                    wave = 0.5 + 0.5 * math.sin(flow_phase - col * 3.8)
                    if row >= 3:
                        c = _gradient_sample(bass_stops, 0.55 * wave + 0.45 * bass)
                        band = max(bass, level * 0.65)
                    elif row >= 1:
                        c = _gradient_sample(mid_stops, 0.55 * col + 0.45 * wave)
                        band = max(mid, level * 0.60)
                    else:
                        c = _gradient_sample(treb_stops, (col * 0.7 + wave * 0.3) % 1.0)
                        band = max(treble, level * 0.55)
                    energy = eff_floor + (1.0 - eff_floor) * min(1.0, band * 1.15)
                    out[led] = _scale_led_rgb(c, energy, bk, eff_floor)
                return out

            if pal == "custom":
                c_stops = tuple(self._rgb_cached(h) for h in state.music_custom_colors)
                for led, row, col, dist in _KEY_GEO:
                    wave = 0.5 + 0.5 * math.sin(flow_phase - col * 4.0)
                    # Blend Primary -> Secondary -> Peak based on spatial position & beat energy
                    t_color = max(0.0, min(1.0, 0.45 * col + 0.30 * bass + 0.25 * wave))
                    c = _gradient_sample(c_stops, t_color)
                    band = bass if row >= 3 else (mid if row >= 1 else treble)
                    energy = eff_floor + (1.0 - eff_floor) * min(1.0, 0.60 * band + 0.40 * level + 0.12 * wave * level)
                    out[led] = _scale_led_rgb(c, energy, bk, eff_floor)
                return out

            if pal in MUSIC_PALETTE_STOPS:
                stops = MUSIC_PALETTE_STOPS[pal]
                for led, row, col, dist in _KEY_GEO:
                    wave = 0.5 + 0.5 * math.sin(flow_phase - col * 4.2 + row * 0.45)
                    if pal == "fire":
                        height_pos = (4.0 - row) / 4.0
                        reach = min(1.0, floor + bass * 0.75 + level * 0.45)
                        flame = max(0.0, 1.0 - max(0.0, height_pos - reach) * 2.1)
                        c = _gradient_sample(stops, min(1.0, height_pos * 0.65 + bass * 0.35 + wave * 0.15))
                        energy = eff_floor + (1.0 - eff_floor) * flame
                    elif pal == "matrix":
                        drop = (col * 0.65 + row * 0.18 + t_ms * 0.00045 * (0.6 + level * 1.6)) % 1.0
                        c = _gradient_sample(stops, min(1.0, 0.75 * drop + 0.30 * bass))
                        band = max(bass if row >= 3 else (mid if row >= 1 else treble), level * 0.65)
                        energy = eff_floor + (1.0 - eff_floor) * min(1.0, band * 1.15)
                    elif pal == "mono":
                        c = _gradient_sample(stops, 0.5 * wave + 0.5 * level)
                        band = max(bass if row >= 3 else (mid if row >= 1 else treble), level * 0.75)
                        energy = eff_floor + (1.0 - eff_floor) * min(1.0, band * 1.12)
                    else:
                        # Rainbow, Cyberpunk, Aurora, Sunset: smooth multi-stop color flow + radial bass surge
                        scroll = (t_ms * 0.00028 * (0.7 + 1.5 * level)) + bass * 0.18
                        t_stop = (col * 0.72 + row * 0.07 + scroll) % 1.0
                        c = _gradient_sample(stops, t_stop)
                        radial = max(0.0, 1.0 - abs(dist - ((flow_phase * 0.32) % 0.75)) * 2.1)
                        band = max(bass if row >= 3 else (mid if row >= 1 else treble), radial * bass * 0.85, level * 0.68)
                        energy = eff_floor + (1.0 - eff_floor) * min(1.0, band * 1.15)
                    out[led] = _scale_led_rgb(c, energy, bk, eff_floor)
                return out

            # Fallback "base" palette: vivid dual-tone wave using state.color -> state.color2
            c1 = base if (base[0] + base[1] + base[2]) > 0 else (34, 211, 238)
            c2 = base2 if (base2[0] + base2[1] + base2[2]) > 0 else (124, 92, 252)
            for led, row, col, dist in _KEY_GEO:
                wave = 0.5 + 0.5 * math.sin(flow_phase - col * 4.2)
                mix_t = max(0.0, min(1.0, 0.55 * bass + 0.25 * wave + 0.20 * (1.0 - dist * 1.4)))
                c = _lerp_rgb(c1, c2, mix_t)
                band = bass if row >= 3 else (mid if row >= 1 else treble)
                energy = eff_floor + (1.0 - eff_floor) * min(1.0, 0.55 * band + 0.45 * level + 0.12 * wave * level)
                out[led] = _scale_led_rgb(c, energy, bk, eff_floor)
            return out

        if effect == "per_key":
            for led, value in list(state.per_key.items()):
                if 0 <= led < 96:
                    r, g, bl = self._rgb_cached(value)
                    out[led] = (int(round(r * bk)), int(round(g * bk)), int(round(bl * bk)))
            return out

        br, bg, bb = base
        if effect == "solid":
            c = (int(round(br * bk)), int(round(bg * bk)), int(round(bb * bk)))
            for led, _, _, _ in _KEY_GEO:
                out[led] = c
            return out

        if effect == "gradient":
            for led, row, col, _ in _KEY_GEO:
                t_pos = (1.0 - col) if dir_sign < 0 else col
                t_mix = max(0.0, min(1.0, t_pos * 0.85 + (row / 4.0) * 0.15))
                r, g, bl = _lerp_rgb(base, base2, t_mix)
                out[led] = (int(round(r * bk)), int(round(g * bk)), int(round(bl * bk)))
            return out

        if effect == "breathing":
            phase = (t_ms * 0.001 * sf) % (2 * math.pi)
            wave = self._breath_wave(phase, state.breath_curve)
            lo = max(0.0, min(0.95, state.breath_min / 100.0))
            hi = max(lo + 0.02, min(1.0, state.breath_max / 100.0))
            k = bk * (lo + (hi - lo) * wave)
            c = (int(round(br * k)), int(round(bg * k)), int(round(bb * k)))
            for led, _, _, _ in _KEY_GEO:
                out[led] = c
            return out

        if effect == "spectrum":
            rgb = scale(hsv_to_rgb((t_ms * 0.06 * sf) % 360, 1, 1), b * idle_k)
            for led, _, _, _ in _KEY_GEO:
                out[led] = rgb
            return out

        if effect == "rainbow":
            t_shift = t_ms * 0.03 * sf * dir_sign
            for led, _, col, _ in _KEY_GEO:
                r, g, bl = hsv_to_rgb((col * 360 + t_shift) % 360, 1, 1)
                out[led] = (int(round(r * bk)), int(round(g * bk)), int(round(bl * bk)))
            return out

        if effect == "rainbow_wave":
            t_shift = t_ms * 0.08 * sf * dir_sign
            for led, row, col, _ in _KEY_GEO:
                r, g, bl = hsv_to_rgb((row * 40 + col * 220 + t_shift) % 360, 0.95, 1)
                out[led] = (int(round(r * bk)), int(round(g * bk)), int(round(bl * bk)))
            return out

        if effect == "pulse":
            t_phase = t_ms * 0.0035 * sf
            lo = max(0.0, min(0.9, state.breath_min / 100.0))
            hi = max(lo + 0.05, min(1.0, state.breath_max / 100.0))
            for led, _, _, dist in _KEY_GEO:
                wave = (math.sin(t_phase - dist * 4.2) + 1) * 0.5
                k = bk * (lo + (hi - lo) * wave)
                out[led] = (int(round(br * k)), int(round(bg * k)), int(round(bb * k)))
            return out

        if effect == "reactive":
            now = time.perf_counter()
            decay_s = max(0.35, 1.45 - (sf * 0.35))
            hits = state.reactive_hits
            heat_map = state.reactive_heat
            amb = (int(round(base2[0] * 0.14 * bk)), int(round(base2[1] * 0.14 * bk)), int(round(base2[2] * 0.14 * bk)))
            active_hits: list[tuple[int, float, float, float]] = []
            if hits:
                for k in KEYS:
                    ts = hits.get(k.led)
                    if ts is not None:
                        age = now - ts
                        if age <= decay_s:
                            active_hits.append((k.row, k.col, age, max(0.0, 1.0 - age / decay_s)))

            for k in KEYS:
                intensity = 0.0
                if state.reactive_mode == "heatmap":
                    intensity = min(1.0, heat_map.get(k.led, 0.0))
                ts = hits.get(k.led)
                if ts is not None:
                    age = now - ts
                    if age <= decay_s:
                        intensity = max(intensity, 1.0 - age / decay_s)
                if state.reactive_mode == "ripple" and active_hits:
                    for h_row, h_col, age, fade in active_hits:
                        d = math.hypot((k.col - h_col) * 4.0, (k.row - h_row) * 0.55)
                        ring_r = age * 4.5
                        ring = max(0.0, 1.0 - abs(d - ring_r) * 1.4) * fade * 0.85
                        intensity = max(intensity, ring)
                if state.reactive_mode == "heatmap":
                    warm = _lerp_rgb(base2, (255, 60, 40), intensity)
                    r, g, bl = _lerp_rgb(base2, warm, min(1.0, intensity * 1.2))
                    k_scale = bk * (0.16 + 0.84 * intensity)
                    out[k.led] = (int(round(r * k_scale)), int(round(g * k_scale)), int(round(bl * k_scale)))
                elif intensity > 0.01:
                    r, g, bl = _lerp_rgb((amb[0], amb[1], amb[2]), (int(br * bk), int(bg * bk), int(bb * bk)), intensity)
                    out[k.led] = (r, g, bl)
                else:
                    out[k.led] = amb
            return out

        if effect == "sysmon":
            load = max(0.0, min(1.0, state.sysmon_load))
            tone = _sysmon_color(load)
            lit_count = max(1, int(round(load * len(_SYSMON_METER_LEDS))))
            meter_active = set(_SYSMON_METER_LEDS[:lit_count])
            for led, row, _, _ in _KEY_GEO:
                meter_idx = _SYSMON_METER_INDEX.get(led)
                if meter_idx is not None:
                    if led in meter_active:
                        idx_pos = meter_idx / max(1, len(_SYSMON_METER_LEDS) - 1)
                        mc = _sysmon_color(idx_pos)
                        out[led] = (int(round(mc[0] * bk)), int(round(mc[1] * bk)), int(round(mc[2] * bk)))
                    else:
                        out[led] = (int(round(tone[0] * 0.14 * bk)), int(round(tone[1] * 0.14 * bk)), int(round(tone[2] * 0.14 * bk)))
                else:
                    pulse = 0.72 + 0.28 * math.sin(t_ms * 0.002 * (0.6 + load * 1.4))
                    k = bk * (0.35 + 0.65 * load) * pulse
                    out[led] = (int(round(tone[0] * k)), int(round(tone[1] * k)), int(round(tone[2] * k)))
            return out

        c = (int(round(br * bk)), int(round(bg * bk)), int(round(bb * bk)))
        for led, _, _, _ in _KEY_GEO:
            out[led] = c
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
    vid: int = VID
    pid: int = PID
    transport: str = "wireless_24g"

    @property
    def is_wired(self) -> bool:
        return self.transport == "wired_usb"

    @property
    def mode_label(self) -> str:
        return "USB Wired" if self.is_wired else "2.4 GHz Dongle"

    def summary(self) -> str:
        if self.is_wired:
            rep_line = f"report 0x06  : {self.reports.get(WIRED_REPORT_ID, {})}"
            chan = "OK (519-byte feature 0x08)" if self.output_ok else "NOT FOUND"
        else:
            rep_line = f"report 0x13  : {self.reports.get(REPORT_ID, {})}"
            chan = "OK (19-byte output 0x88)" if self.output_ok else "NOT FOUND"
        lines = [
            f"product      : {self.product}",
            f"manufacturer : {self.manufacturer}",
            f"mode         : {self.mode_label}",
            f"VID:PID      : {self.vid:04X}:{self.pid:04X}",
            f"interface    : {self.interface}",
            f"usage page   : 0x{self.usage_page:04X} / 0x{self.usage:02X}",
            rep_line,
            f"RGB channel  : {chan}",
        ]
        return "\n".join(lines)


def require_hid():
    if hid is None:
        raise RuntimeError("hidapi is not installed. Run: pip install hidapi")


def connected_signature() -> tuple[tuple[int, int, bytes], ...]:
    """Lightweight read-only HID presence signature (both wired USB & 2.4 GHz)."""
    if hid is None:
        return ()
    sigs: list[tuple[int, int, bytes]] = []
    for vid, pid, _ in SUPPORTED_DEVICES:
        try:
            for d in hid.enumerate(vid, pid):
                if d.get("usage_page", 0) >= 0xFF00:
                    p = d.get("path", b"")
                    raw = p.encode("utf-8") if isinstance(p, str) else bytes(p)
                    sigs.append((vid, pid, raw))
        except Exception:
            continue
    return tuple(sorted(sigs))


def has_receiver_present() -> bool:
    """Fast read-only presence check for either USB Wired or 2.4 GHz dongle."""
    return bool(connected_signature())


@contextmanager
def _high_res_timer():
    """Request 1 ms Windows timer resolution and prevent system/USB sleep while streaming."""
    winmm = None
    kernel32 = None
    if sys.platform == "win32":
        try:
            winmm = ctypes.windll.winmm
            winmm.timeBeginPeriod(1)
        except Exception:
            winmm = None
        try:
            kernel32 = ctypes.windll.kernel32
            # ES_CONTINUOUS (0x80000000) | ES_SYSTEM_REQUIRED (0x00000001)
            kernel32.SetThreadExecutionState(0x80000001)
        except Exception:
            kernel32 = None
    try:
        yield
    finally:
        if kernel32 is not None:
            try:
                kernel32.SetThreadExecutionState(0x80000000)
            except Exception:
                pass
        if winmm is not None:
            try:
                winmm.timeEndPeriod(1)
            except Exception:
                pass


def find_receivers() -> list[ReceiverInfo]:
    """Read-only discovery for USB Wired (258A:010C) and 2.4 GHz dongle (3554:FA09)."""
    require_hid()
    found: list[ReceiverInfo] = []
    for vid, pid, transport in SUPPORTED_DEVICES:
        for d in hid.enumerate(vid, pid):
            usage_page = d.get("usage_page", 0)
            if usage_page < 0xFF00:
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
            if transport == "wired_usb":
                feat = reports.get(WIRED_REPORT_ID, {}).get("feature", 0)
                channel_ok = (usage_page == WIRED_USAGE_PAGE and feat == WIRED_PAYLOAD_SIZE)
            else:
                out = reports.get(REPORT_ID, {}).get("output", 0)
                channel_ok = (out == PAYLOAD_SIZE)
            found.append(ReceiverInfo(
                path=path,
                product=d.get("product_string") or ("Hydra 10" if transport == "wired_usb" else ""),
                manufacturer=d.get("manufacturer_string") or "",
                interface=d.get("interface_number", -1),
                usage_page=usage_page,
                usage=d.get("usage", 0),
                output_ok=channel_ok,
                reports=reports,
                descriptor_hex=desc.hex(),
                vid=vid,
                pid=pid,
                transport=transport,
            ))
    return found


class HydraController:
    """Owns the HID handle. Supports verified 0x88 (2.4 GHz) or 0x08 (USB Wired)."""

    def __init__(self, info: ReceiverInfo | None = None, rate: str = "safe"):
        require_hid()
        self.info = info or self._pick()
        if not self.info.output_ok:
            raise RuntimeError(
                "Device does not advertise a verified RGB stream report "
                "(2.4 GHz 0x13 output or USB Wired 0x06 feature). Refusing to open."
            )
        profiles = WIRED_RATE_PROFILES if self.info.is_wired else RATE_PROFILES
        self.chunks_per_sec, self.chunk_gap = profiles.get(rate, profiles["safe"])
        self.rate = rate if rate in profiles else "safe"
        self._dev = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._wired_buf = bytearray(WIRED_PACKET_SIZE)
        self.last_error: str | None = None
        self.frames_sent = 0
        self.chunks_sent = 0
        self.recoveries = 0

    def set_rate(self, rate: str):
        """Change frame/chunk pacing live without altering protocol safety."""
        profiles = WIRED_RATE_PROFILES if self.info.is_wired else RATE_PROFILES
        if rate in profiles:
            self.chunks_per_sec, self.chunk_gap = profiles[rate]
            self.rate = rate

    @staticmethod
    def _pick() -> ReceiverInfo:
        candidates = [r for r in find_receivers() if r.output_ok]
        if not candidates:
            raise RuntimeError(
                "No Hydra 10 device found (USB Wired 258A:010C or 2.4 GHz 3554:FA09). "
                "Plug in the USB cable or 2.4 GHz receiver."
            )
        # Prefer USB Wired mode when both wired cable and 2.4 GHz dongle are present
        for cand in candidates:
            if cand.is_wired:
                return cand
        return candidates[0]

    # -- lifecycle ---------------------------------------------------------
    def open(self):
        with self._lock:
            if self._dev is None:
                dev = _new_hid_device()
                dev.open_path(self.info.path)
                self._dev = dev

    def _reopen(self):
        """Recover from transient Windows HID errors (e.g. HidD_SetFeature 0x0000001F)."""
        with self._lock:
            if self._dev is not None:
                try:
                    self._dev.close()
                except Exception:
                    pass
                self._dev = None
            time.sleep(0.04)
            try:
                dev = _new_hid_device()
                dev.open_path(self.info.path)
                self._dev = dev
                return
            except Exception:
                pass
            for cand in find_receivers():
                if cand.output_ok and cand.transport == self.info.transport:
                    dev = _new_hid_device()
                    dev.open_path(cand.path)
                    self.info = cand
                    self._dev = dev
                    return
            raise RuntimeError(
                f"Hydra 10 ({self.info.mode_label}) HID interface could not be reopened"
            )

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
        """Send pre-built 0x88 chunks with validation and transient write recovery."""
        if not self._dev:
            self.open()
        for chunk in chunks:
            if len(chunk) != PAYLOAD_SIZE or chunk[0] != CMD_LIGHTING:
                raise RuntimeError("refusing to send a non-0x88 packet")
        for i, chunk in enumerate(chunks):
            if self._stop.is_set():
                return
            t0 = time.perf_counter()
            frame = bytes([REPORT_ID]) + chunk
            last_exc: Exception | None = None
            for attempt in range(4):
                try:
                    with self._lock:
                        dev = self._dev
                        if dev is None:
                            raise RuntimeError("HID handle closed")
                        n = dev.write(frame)
                    if n != PAYLOAD_SIZE + 1:
                        raise RuntimeError(f"short HID write: {n} bytes")
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    if self._stop.is_set():
                        return
                    self.recoveries += 1
                    time.sleep(0.03 * (attempt + 1))
                    self._reopen()
            if last_exc is not None:
                raise last_exc
            self.chunks_sent += 1
            if i < len(chunks) - 1:
                elapsed = time.perf_counter() - t0
                if elapsed < self.chunk_gap:
                    time.sleep(self.chunk_gap - elapsed)

    def send_wired_frame(self, colors: list[tuple[int, int, int]], order: str = "RGB") -> int:
        """Send one 520-byte transient 0x08 Feature report with auto-recovery on 0x1F."""
        if not self.info.is_wired:
            raise RuntimeError("wired feature report called on a non-wired transport")
        if not self._dev:
            self.open()
        pkt = build_wired_frame(colors, order=order, buf=self._wired_buf)
        if len(pkt) != WIRED_PACKET_SIZE or pkt[0] != WIRED_REPORT_ID or pkt[1] != CMD_WIRED_STREAM:
            raise RuntimeError("refusing to send a non-0x08 wired packet")
        raw_pkt = bytes(pkt)
        last_exc: Exception | None = None
        for attempt in range(5):
            if self._stop.is_set():
                return 0
            try:
                with self._lock:
                    dev = self._dev
                    if dev is None:
                        raise RuntimeError("HID handle closed")
                    n = dev.send_feature_report(raw_pkt)
                if n != WIRED_PACKET_SIZE:
                    raise RuntimeError(
                        f"short HID feature write: {n} bytes (expected {WIRED_PACKET_SIZE})"
                    )
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                if self._stop.is_set():
                    return 0
                self.recoveries += 1
                time.sleep(0.04 * (attempt + 1))
                self._reopen()
        if last_exc is not None:
            raise last_exc
        self.chunks_sent += 1
        return 1

    def send_colors(self, colors: list[tuple[int, int, int]], max_chunks: int = MAX_CHUNKS,
                    wired_order: str = "RGB"):
        if self.info.is_wired:
            return self.send_wired_frame(colors, order=wired_order)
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

    def _run_wired(self, state: LightingState, engine: EffectEngine, start: float):
        last_key = None
        last_send = 0.0
        while not self._stop.is_set():
            frame_start = time.perf_counter()
            t_ms = (frame_start - start) * 1000.0
            colors = engine.frame(state, t_ms)
            static = state.effect in ("solid", "gradient", "per_key", "off") or (
                state.effect == "pixel_art" and state.pixel_art_is_static
            )
            if static:
                digest = hash((tuple(colors[led] for led in KEY_LEDS), state.wired_order))
                # Active keep-alive every 0.25 s prevents wired controller timeout
                if digest == last_key and (frame_start - last_send) < 0.25:
                    time.sleep(0.015)
                    continue
                last_key = digest
            else:
                last_key = None

            self.send_wired_frame(colors, order=state.wired_order)
            self.frames_sent += 1
            last_send = time.perf_counter()

            _, frame_budget = WIRED_RATE_PROFILES.get(self.rate, WIRED_RATE_PROFILES["safe"])
            elapsed = last_send - frame_start
            sleep_for = max(_MIN_WIRED_IDLE_S, frame_budget - elapsed)
            time.sleep(sleep_for)

    def _run(self, state: LightingState, engine: EffectEngine, on_error):
        start = time.perf_counter()
        last_hash = None
        last_send = 0.0
        last_full = start
        max_groups = max(1, (MAX_CHUNKS * CHUNK - len(KEY_LEDS)) // 4)
        try:
            with _high_res_timer():
                if self.info.is_wired:
                    self._run_wired(state, engine, start)
                    return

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
                    static = state.effect in ("solid", "gradient", "per_key", "off") or (
                        state.effect == "pixel_art" and state.pixel_art_is_static
                    )

                    # Static colours are refreshed every 0.5 s to maintain active overlay.
                    if static and digest == last_hash and (frame_start - last_send) < 0.5:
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
    print(f"Supported targets: USB Wired {WIRED_VID:04X}:{WIRED_PID:04X} (0x08) | "
          f"2.4 GHz {VID:04X}:{PID:04X} (0x88)")
    infos = find_receivers()
    if not infos:
        print("No matching HID collections found.")
        return 1
    for i, info in enumerate(infos):
        print(f"\n[{i}] {info.summary()}")
        print(f"    descriptor: {info.descriptor_hex}")
    ok = [i for i in infos if i.output_ok]
    print(f"\n{len(ok)} collection(s) with a verified RGB stream report.")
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
                    help="pacing profile (2.4 GHz: 60/64 chunks/s; USB wired: 30/45 FPS)")
    ap.add_argument("--order", default="RGB", choices=WIRED_CHANNEL_ORDERS,
                    help="channel order for USB Wired mode (default RGB)")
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
    full_colors = [color if i in KEY_LED_SET else (0, 0, 0) for i in range(96)]
    wired_pkt = build_wired_frame(full_colors, order=args.order)
    print(f"2.4 GHz solid #{color_hex} -> {len(chunks)} chunk(s), {len(chunks) * 20} bytes on wire")
    print(describe_chunks(chunks))
    print(f"USB Wired solid #{color_hex} ({args.order}) -> {len(wired_pkt)}B Feature report 0x06 (cmd 0x08)")
    print("wired header+first3:", bytes(wired_pkt[:20]).hex(" "))

    if args.dry_run:
        print("dry run: nothing sent")
        return 0
    if not args.allow_write:
        print("refusing to write without --allow-write", file=sys.stderr)
        return 3

    info = HydraController._pick()
    print(info.summary())
    ctrl = HydraController(info, rate=args.rate)
    state = LightingState(
        effect=args.effect, color="#" + color_hex, brightness=100, wired_order=args.order
    )
    ctrl.start(state)
    try:
        time.sleep(max(0.2, args.seconds))
    finally:
        ctrl.stop()
        ctrl.close()
    print(f"frames={ctrl.frames_sent} packets_or_chunks={ctrl.chunks_sent}")
    if ctrl.last_error:
        print(f"stream error: {ctrl.last_error}", file=sys.stderr)
        return 4
    print("stopped; the keyboard's firmware lighting should resume")
    return 0


if __name__ == "__main__":
    sys.exit(main())
