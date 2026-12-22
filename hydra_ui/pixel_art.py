"""Pixel Art & Shape Studio engine: presets, animations, bitmap font, JSON I/O & image import.

Pure Python (no Qt dependency) so it can be unit-tested headlessly and called safely
from the HID streaming thread.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import threading
from typing import Iterable

from backend import rgb_controller as core
from hydra_ui.profiles import app_dir, sanitise

# --------------------------------------------------------------------------
# Constants & Color Swatches
# --------------------------------------------------------------------------
STORAGE_DIR = app_dir() / "pixel_art"
SCHEMA_VERSION = 1
MAX_FRAMES = 4
MIN_FPS = 1.0
MAX_FPS = 15.0

ANIM_MODES: tuple[tuple[str, str], ...] = (
    ("static", "Static"),
    ("heartbeat", "Heartbeat Pulse"),
    ("reveal", "Reveal Transition"),
    ("frames", "Frame Loop"),
    ("scroll_text", "Scroll Text"),
)

QUICK_SWATCHES: tuple[tuple[str, str], ...] = (
    ("Red", "#ff1e32"),
    ("Pink", "#ff5ea8"),
    ("White", "#f8fafc"),
    ("Soft White", "#c2cce0"),
    ("Yellow", "#ffd60a"),
    ("Cyan", "#00e5ff"),
    ("Green", "#22e55c"),
    ("Purple", "#a855f7"),
    ("Orange", "#ff7b00"),
    ("Blue", "#2563eb"),
    ("Black / Off", "#000000"),
)

PRESET_CATEGORIES: tuple[str, ...] = (
    "All",
    "Love & Emojis",
    "Pop & Gaming",
    "Symbols & Text",
    "Custom",
)

# Row-ordered physical key index lookup (row 0..4)
_KEYS_BY_ROW: list[list[core.Key]] = [
    sorted((k for k in core.KEYS if k.row == r), key=lambda k: k.x)
    for r in range(5)
]
_KEY_BY_LED: dict[int, core.Key] = {k.led: k for k in core.KEYS}
_LABEL_LOOKUP: dict[tuple[int, str], int] = {}
for _k in core.KEYS:
    _LABEL_LOOKUP[(_k.row, _k.label.upper())] = _k.led


def _norm_hex(value: str, fallback: str = "#000000") -> str:
    s = str(value or "").strip().lower()
    if not s:
        return fallback
    if not s.startswith("#"):
        s = "#" + s
    if len(s) == 4:
        s = "#" + "".join(ch * 2 for ch in s[1:])
    if len(s) != 7:
        return fallback
    try:
        int(s[1:], 16)
    except ValueError:
        return fallback
    return s


def _hex_to_rgb_safe(value: str, fallback: tuple[int, int, int] = (0, 0, 0)) -> tuple[int, int, int]:
    try:
        return core.hex_to_rgb(_norm_hex(value))
    except Exception:
        return fallback


def _lerp_rgb(
    a: tuple[int, int, int], b: tuple[int, int, int], t: float
) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, t))
    return (
        max(0, min(255, int(round(a[0] + (b[0] - a[0]) * u)))),
        max(0, min(255, int(round(a[1] + (b[1] - a[1]) * u)))),
        max(0, min(255, int(round(a[2] + (b[2] - a[2]) * u)))),
    )


def _scale_rgb(rgb: tuple[int, int, int], k: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, k))
    return (
        max(0, min(255, int(round(rgb[0] * u)))),
        max(0, min(255, int(round(rgb[1] * u)))),
        max(0, min(255, int(round(rgb[2] * u)))),
    )


def _grid_to_frame(
    rows: list[str],
    palette: dict[str, str],
    bg_color: str = "#000000",
    *,
    width: float = 17.25,
    x_offset: float = 0.0,
) -> dict[int, str]:
    """Project a 5-row ASCII art grid onto exact physical Hydra 10 key centers."""
    bg = _norm_hex(bg_color)
    out: dict[int, str] = {}
    ncols = max((len(r) for r in rows), default=1)
    for k in core.KEYS:
        cx = k.x + k.w * 0.5 - x_offset
        if k.row < len(rows):
            row_str = rows[k.row]
            col_f = (cx / max(1e-6, width)) * ncols
            col_i = int(round(col_f - 0.5))
            if 0 <= col_i < len(row_str):
                ch = row_str[col_i]
                if ch in palette:
                    out[k.led] = _norm_hex(palette[ch], bg)
                    continue
        out[k.led] = bg
    return out


def _main_block_frame(
    rows: list[str],
    palette: dict[str, str],
    bg_color: str = "#000000",
) -> dict[int, str]:
    """Map exact row-wise ASCII strings onto the Hydra 10 main block (plus optional nav keys).

    Each row string corresponds visually left-to-right to the physical keys in that row.
    Spacebar and wide keys are handled naturally via explicit key-index mapping helper `_by_labels`.
    """
    return _grid_to_frame(rows, palette, bg_color=bg_color, width=15.0)


def _by_labels(
    bg_color: str,
    groups: Iterable[tuple[str, Iterable[tuple[int, str] | str]]],
) -> dict[int, str]:
    """Build a precise 68-key frame by explicitly naming keys per row (zero guesswork)."""
    bg = _norm_hex(bg_color)
    frame: dict[int, str] = {k.led: bg for k in core.KEYS}
    for color_hex, items in groups:
        c = _norm_hex(color_hex, bg)
        for item in items:
            if isinstance(item, tuple):
                row, lbl = item
                led = _LABEL_LOOKUP.get((row, lbl.upper()))
                if led is not None:
                    frame[led] = c
            else:
                # Match unique label across rows
                up = item.upper()
                for k in core.KEYS:
                    if k.label.upper() == up:
                        frame[k.led] = c
    return frame


def _by_led_groups(
    bg_color: str,
    groups: Iterable[tuple[str, Iterable[int]]],
) -> dict[int, str]:
    bg = _norm_hex(bg_color)
    frame: dict[int, str] = {k.led: bg for k in core.KEYS}
    for color_hex, leds in groups:
        c = _norm_hex(color_hex, bg)
        for led in leds:
            if led in core.KEY_LED_SET:
                frame[led] = c
    return frame


# --------------------------------------------------------------------------
# Data Model & JSON Serialization
# --------------------------------------------------------------------------
def empty_frame(bg_color: str = "#000000") -> dict[int, str]:
    bg = _norm_hex(bg_color)
    return {k.led: bg for k in core.KEYS}


def sanitize_frame(frame: dict | None, bg_color: str = "#000000") -> dict[int, str]:
    bg = _norm_hex(bg_color)
    clean = empty_frame(bg)
    if isinstance(frame, dict):
        for k, v in frame.items():
            try:
                led = int(k)
            except (TypeError, ValueError):
                continue
            if led in core.KEY_LED_SET:
                clean[led] = _norm_hex(str(v), bg)
    return clean


@dataclass
class PixelArtDesign:
    name: str
    category: str = "Custom"
    mode: str = "static"
    bg_color: str = "#000000"
    fg_color: str = "#ff1e32"
    fps: float = 4.0
    scroll_text: str = "HI"
    frames: list[dict[int, str]] = field(default_factory=lambda: [empty_frame()])
    builtin: bool = False

    def __post_init__(self) -> None:
        self.name = str(self.name or "Untitled").strip() or "Untitled"
        self.bg_color = _norm_hex(self.bg_color, "#000000")
        self.fg_color = _norm_hex(self.fg_color, "#ff1e32")
        valid_modes = {k for k, _ in ANIM_MODES}
        if self.mode not in valid_modes:
            self.mode = "static"
        self.fps = max(MIN_FPS, min(MAX_FPS, float(self.fps)))
        self.scroll_text = str(self.scroll_text or "")[:32]
        if not self.frames:
            self.frames = [empty_frame(self.bg_color)]
        self.frames = [sanitize_frame(f, self.bg_color) for f in self.frames[:MAX_FRAMES]]

    def clone(self, *, builtin: bool = False) -> "PixelArtDesign":
        return PixelArtDesign(
            name=self.name,
            category=self.category,
            mode=self.mode,
            bg_color=self.bg_color,
            fg_color=self.fg_color,
            fps=self.fps,
            scroll_text=self.scroll_text,
            frames=[dict(f) for f in self.frames],
            builtin=builtin,
        )

    def to_dict(self) -> dict:
        return {
            "schema": "hydra10_pixel_art",
            "version": SCHEMA_VERSION,
            "name": self.name,
            "category": self.category,
            "mode": self.mode,
            "bg_color": _norm_hex(self.bg_color),
            "fg_color": _norm_hex(self.fg_color),
            "fps": round(float(self.fps), 2),
            "scroll_text": self.scroll_text,
            "frames": [{str(k): _norm_hex(v) for k, v in f.items() if k in core.KEY_LED_SET} for f in self.frames],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PixelArtDesign":
        if not isinstance(data, dict):
            raise ValueError("Pixel art JSON must be an object.")
        schema = data.get("schema")
        if schema not in (None, "hydra10_pixel_art"):
            raise ValueError(f"Unsupported pixel art schema: {schema!r}")
        raw_frames = data.get("frames")
        bg = _norm_hex(str(data.get("bg_color", "#000000")))
        if isinstance(raw_frames, list) and raw_frames:
            frames = [sanitize_frame(f, bg) for f in raw_frames[:MAX_FRAMES]]
        elif isinstance(data.get("pixels"), dict):
            frames = [sanitize_frame(data["pixels"], bg)]
        else:
            raise ValueError("Pixel art JSON is missing 'frames' data.")
        return cls(
            name=str(data.get("name", "Imported Shape")),
            category=str(data.get("category", "Custom") or "Custom"),
            mode=str(data.get("mode", "static")),
            bg_color=bg,
            fg_color=_norm_hex(str(data.get("fg_color", "#ff1e32"))),
            fps=float(data.get("fps", 4.0)),
            scroll_text=str(data.get("scroll_text", "HI")),
            frames=frames,
            builtin=False,
        )


# --------------------------------------------------------------------------
# Crisp 4-Row Bitmap Font (renders above the 6.25u Spacebar with razor clarity!)
# --------------------------------------------------------------------------
_FONT_4R: dict[str, list[str]] = {
    "A": [".##.", "#..#", "####", "#..#"],
    "B": ["###.", "#.#.", "###.", "###."],
    "C": [".###", "#...", "#...", ".###"],
    "D": ["###.", "#..#", "#..#", "###."],
    "E": ["####", "###.", "#...", "####"],
    "F": ["####", "###.", "#...", "#..."],
    "G": [".###", "#...", "#.##", ".###"],
    "H": ["#..#", "####", "#..#", "#..#"],
    "I": ["###", ".#.", ".#.", "###"],
    "J": ["..##", "...#", "#..#", ".##."],
    "K": ["#..#", "##..", "#.#.", "#..#"],
    "L": ["#...", "#...", "#...", "####"],
    "M": ["#...#", "##.##", "#.#.#", "#...#"],
    "N": ["#..#", "##.#", "#.##", "#..#"],
    "O": [".##.", "#..#", "#..#", ".##."],
    "P": ["###.", "#..#", "###.", "#..."],
    "Q": [".##.", "#..#", "#.##", ".###"],
    "R": ["###.", "#..#", "###.", "#..#"],
    "S": [".###", "##..", "..##", "###."],
    "T": ["###", ".#.", ".#.", ".#."],
    "U": ["#..#", "#..#", "#..#", ".##."],
    "V": ["#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#.#.#", "##.##", "#...#"],
    "X": ["#..#", ".##.", ".##.", "#..#"],
    "Y": ["#.#.", ".#..", ".#..", ".#.."],
    "Z": ["####", "..#.", ".#..", "####"],
    "0": [".##.", "#.##", "##.#", ".##."],
    "1": [".#.", "##.", ".#.", "###"],
    "2": ["###.", "..#.", ".#..", "####"],
    "3": ["###.", ".##.", "...#", "###."],
    "4": ["#..#", "####", "...#", "...#"],
    "5": ["####", "###.", "...#", "###."],
    "6": [".###", "###.", "#..#", ".##."],
    "7": ["####", "..#.", ".#..", ".#.."],
    "8": [".##.", ".##.", "#..#", ".##."],
    "9": [".##.", ".###", "...#", "###."],
    "!": ["#", "#", ".", "#"],
    "?": ["###", "..#", ".#.", ".#."],
    "+": ["...", ".#.", "###", ".#."],
    "-": ["...", "###", "...", "..."],
    ".": [".", ".", ".", "#"],
    ":": ["#", ".", "#", "."],
    "<": ["..#", ".#.", "#..", ".#."],
    ">": ["#..", ".#.", "..#", ".#."],
    "♥": [".#.#.", "#####", ".###.", "..#.."],
    " ": ["..", "..", "..", ".."],
}


def build_text_bitmap(text: str) -> list[list[bool]]:
    """Build a 4-row boolean pixel strip aligned to Hydra 10 rows 0..3."""
    up = (text or " ").upper()
    rows: list[list[bool]] = [[] for _ in range(4)]
    for idx, ch in enumerate(up):
        glyph = _FONT_4R.get(ch, _FONT_4R[" "])
        for r in range(4):
            rows[r].extend(c == "#" for c in glyph[r])
            if idx < len(up) - 1:
                rows[r].append(False)  # 1-column letter spacing
    return rows


def render_text_to_frame(
    text: str,
    fg_color: str = "#00e5ff",
    bg_color: str = "#000000",
    offset_x: float = 0.0,
    center: bool = False,
) -> dict[int, str]:
    """Render 4-row bitmap text cleanly across Hydra 10 rows 0..3 (avoids Spacebar distortion)."""
    bitmap = build_text_bitmap(text)
    strip_w = max(1, len(bitmap[0]))
    fg = _norm_hex(fg_color, "#00e5ff")
    bg = _norm_hex(bg_color, "#000000")
    out = empty_frame(bg)

    if center:
        start_x = (15.0 - strip_w) * 0.5
        for k in core.KEYS:
            if k.row >= 4:
                continue
            cx = k.x + k.w * 0.5
            col = int(math.floor(cx - start_x))
            if 0 <= col < strip_w and bitmap[k.row][col]:
                out[k.led] = fg
    else:
        pad = 5
        cycle_w = strip_w + pad
        shift = offset_x % cycle_w
        for k in core.KEYS:
            if k.row >= 4:
                continue
            cx = k.x + k.w * 0.5
            col = int(math.floor(cx + shift)) % cycle_w
            if 0 <= col < strip_w and bitmap[k.row][col]:
                out[k.led] = fg
    return out


# --------------------------------------------------------------------------
# Built-In Preset Shape Library (Hand-tuned to Hydra 10's 68-key layout)
# --------------------------------------------------------------------------
def _build_builtin_presets() -> list[PixelArtDesign]:
    soft_white = "#b8c4d8"
    dim_blue = "#0b1a33"
    dark = "#000000"
    red = "#ff1e32"
    crimson = "#e11d48"
    pink = "#ff5ea8"
    yellow = "#ffd60a"
    amber = "#ffaa00"
    cyan = "#00e5ff"
    blue = "#1d6dff"
    green = "#22e55c"
    lime = "#84ff1a"
    purple = "#a855f7"
    orange = "#ff7b00"
    white = "#f8fafc"
    silver = "#dbeafe"

    presets: list[PixelArtDesign] = []

    # ---- Love & Emojis ----
    heart_frame = _by_labels(
        soft_white,
        [
            (red, [
                (0, "4"), (0, "5"), (0, "8"), (0, "9"),
                (1, "E"), (1, "R"), (1, "T"), (1, "Y"), (1, "U"), (1, "I"), (1, "O"),
                (2, "F"), (2, "G"), (2, "H"), (2, "J"), (2, "K"),
                (3, "V"), (3, "B"), (3, "N"),
            ]),
            (pink, [
                (0, "4"), (1, "E"), (1, "Y"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Heart",
        category="Love & Emojis",
        mode="heartbeat",
        bg_color=soft_white,
        fg_color=red,
        fps=4.0,
        frames=[heart_frame],
        builtin=True,
    ))

    broken_heart = _by_labels(
        soft_white,
        [
            (crimson, [
                (0, "3"), (0, "4"), (0, "5"), (0, "8"), (0, "9"), (0, "0"),
                (1, "W"), (1, "E"), (1, "R"), (1, "T"), (1, "U"), (1, "I"), (1, "O"),
                (2, "D"), (2, "F"), (2, "H"), (2, "J"), (2, "K"),
                (3, "V"), (3, "N"),
            ]),
            (dark, [
                (0, "6"), (0, "7"), (1, "Y"), (2, "G"), (3, "B"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Broken Heart",
        category="Love & Emojis",
        mode="heartbeat",
        bg_color=soft_white,
        fg_color=crimson,
        fps=3.0,
        frames=[broken_heart],
        builtin=True,
    ))

    smiley = _by_labels(
        dim_blue,
        [
            (yellow, [
                (0, "4"), (0, "5"), (0, "6"), (0, "7"), (0, "8"), (0, "9"),
                (1, "E"), (1, "O"),
                (2, "D"), (2, "L"),
                (3, "C"), (3, "V"), (3, "B"), (3, "N"), (3, "M"),
            ]),
            (cyan, [
                (1, "R"), (1, "I"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Smiley Face",
        category="Love & Emojis",
        mode="static",
        bg_color=dim_blue,
        fg_color=yellow,
        fps=4.0,
        frames=[smiley],
        builtin=True,
    ))

    wink_f1 = dict(smiley)
    wink_f2 = _by_labels(
        dim_blue,
        [
            (yellow, [
                (0, "4"), (0, "5"), (0, "6"), (0, "7"), (0, "8"), (0, "9"),
                (1, "E"), (1, "O"),
                (2, "D"), (2, "L"),
                (3, "C"), (3, "V"), (3, "B"), (3, "N"), (3, "M"),
            ]),
            (cyan, [
                (1, "R"),
            ]),
            (pink, [
                (1, "U"), (1, "I"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Wink Face",
        category="Love & Emojis",
        mode="frames",
        bg_color=dim_blue,
        fg_color=yellow,
        fps=2.5,
        frames=[wink_f1, wink_f2],
        builtin=True,
    ))

    angry = _by_labels(
        dark,
        [
            (orange, [
                (0, "3"), (0, "4"), (0, "9"), (0, "0"),
                (1, "R"), (1, "T"), (1, "Y"), (1, "U"),
            ]),
            (red, [
                (1, "E"), (1, "I"),
                (2, "D"), (2, "F"), (2, "J"), (2, "K"),
                (3, "X"), (3, "V"), (3, "B"), (3, "N"), (3, ","),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Angry Face",
        category="Love & Emojis",
        mode="heartbeat",
        bg_color=dark,
        fg_color=red,
        fps=5.0,
        frames=[angry],
        builtin=True,
    ))

    # ---- Pop Culture & Gaming ----
    avengers = _by_labels(
        dim_blue,
        [
            (cyan, [
                (0, "6"), (0, "7"),
                (1, "T"), (1, "U"),
                (2, "F"), (2, "G"), (2, "H"), (2, "J"),
                (3, "C"), (3, "M"),
            ]),
            (silver, [
                (0, "7"),
                (1, "Y"),
                (2, "G"), (2, "H"),
            ]),
            (blue, [
                (0, "3"), (0, "4"), (0, "9"), (0, "0"),
                (1, "W"), (1, "O"),
                (2, "S"), (2, ";"),
                (3, "X"), (3, "."),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Avengers",
        category="Pop & Gaming",
        mode="heartbeat",
        bg_color=dim_blue,
        fg_color=cyan,
        fps=3.5,
        frames=[avengers],
        builtin=True,
    ))

    batman = _by_labels(
        dark,
        [
            (amber, [
                (0, "5"), (0, "8"),
                (1, "W"), (1, "E"), (1, "R"), (1, "T"), (1, "Y"), (1, "U"), (1, "I"), (1, "O"), (1, "P"),
                (2, "S"), (2, "D"), (2, "F"), (2, "G"), (2, "H"), (2, "J"), (2, "K"), (2, "L"),
                (3, "V"), (3, "B"), (3, "N"),
            ]),
            (yellow, [
                (1, "Y"), (1, "U"),
                (2, "G"), (2, "H"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Batman",
        category="Pop & Gaming",
        mode="reveal",
        bg_color=dark,
        fg_color=amber,
        fps=3.0,
        frames=[batman],
        builtin=True,
    ))

    pokeball = _by_labels(
        dark,
        [
            (red, [
                (0, "4"), (0, "5"), (0, "6"), (0, "7"), (0, "8"), (0, "9"),
                (1, "E"), (1, "R"), (1, "T"), (1, "Y"), (1, "U"), (1, "I"), (1, "O"),
            ]),
            (dark, [
                (2, "D"), (2, "F"), (2, "J"), (2, "K"),
            ]),
            (white, [
                (3, "C"), (3, "V"), (3, "B"), (3, "N"), (3, "M"),
            ]),
            (cyan, [
                (2, "G"), (2, "H"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Pokéball",
        category="Pop & Gaming",
        mode="heartbeat",
        bg_color=dark,
        fg_color=red,
        fps=4.0,
        frames=[pokeball],
        builtin=True,
    ))

    crosshair = _by_labels(
        dark,
        [
            (green, [
                (0, "6"), (0, "7"),
                (1, "Y"),
                (2, "D"), (2, "F"), (2, "J"), (2, "K"),
                (3, "B"),
            ]),
            (red, [
                (2, "G"), (2, "H"),
            ]),
            (cyan, [
                (0, "4"), (0, "9"),
                (1, "E"), (1, "O"),
                (3, "X"), (3, ","),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Crosshair",
        category="Pop & Gaming",
        mode="reveal",
        bg_color=dark,
        fg_color=green,
        fps=4.0,
        frames=[crosshair],
        builtin=True,
    ))

    invader_f1 = _by_labels(
        dark,
        [
            (lime, [
                (0, "4"), (0, "9"),
                (1, "E"), (1, "R"), (1, "T"), (1, "Y"), (1, "U"), (1, "I"), (1, "O"),
                (2, "S"), (2, "D"), (2, "F"), (2, "G"), (2, "H"), (2, "J"), (2, "K"), (2, "L"),
                (3, "X"), (3, "V"), (3, "N"), (3, ","),
            ]),
            (purple, [
                (1, "R"), (1, "I"),
            ]),
        ],
    )
    invader_f2 = _by_labels(
        dark,
        [
            (lime, [
                (0, "3"), (0, "0"),
                (1, "E"), (1, "R"), (1, "T"), (1, "Y"), (1, "U"), (1, "I"), (1, "O"),
                (2, "S"), (2, "D"), (2, "F"), (2, "G"), (2, "H"), (2, "J"), (2, "K"), (2, "L"),
                (3, "Z"), (3, "C"), (3, "M"), (3, "."),
            ]),
            (cyan, [
                (1, "R"), (1, "I"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Space Invader",
        category="Pop & Gaming",
        mode="frames",
        bg_color=dark,
        fg_color=lime,
        fps=3.0,
        frames=[invader_f1, invader_f2],
        builtin=True,
    ))

    # ---- Symbols & Quick Text ----
    arrows = _by_labels(
        dark,
        [
            (cyan, [(3, "Up"), (1, "W")]),
            (green, [(4, "Left"), (2, "A")]),
            (amber, [(4, "Down"), (2, "S")]),
            (red, [(4, "Right"), (2, "D")]),
            (purple, [
                (0, "6"), (0, "7"),
                (1, "T"), (1, "U"),
                (2, "F"), (2, "J"),
                (3, "C"), (3, "M"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Arrows",
        category="Symbols & Text",
        mode="static",
        bg_color=dark,
        fg_color=cyan,
        fps=4.0,
        frames=[arrows],
        builtin=True,
    ))

    music_note = _by_labels(
        dim_blue,
        [
            (pink, [
                (0, "7"), (0, "8"), (0, "9"), (0, "0"),
                (1, "U"), (1, "P"),
                (2, "J"), (2, ";"),
                (3, "V"), (3, "B"), (3, "M"), (3, ","),
            ]),
            (cyan, [
                (0, "8"), (0, "9"),
                (3, "V"), (3, "M"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Music Note",
        category="Symbols & Text",
        mode="heartbeat",
        bg_color=dim_blue,
        fg_color=pink,
        fps=4.5,
        frames=[music_note],
        builtin=True,
    ))

    power_icon = _by_labels(
        dark,
        [
            (red, [(0, "7"), (1, "Y"), (1, "U")]),
            (green, [
                (1, "R"), (1, "O"),
                (2, "D"), (2, "L"),
                (3, "C"), (3, "V"), (3, "B"), (3, "N"), (3, "M"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Power Icon",
        category="Symbols & Text",
        mode="heartbeat",
        bg_color=dark,
        fg_color=green,
        fps=3.0,
        frames=[power_icon],
        builtin=True,
    ))

    lightning = _by_labels(
        dim_blue,
        [
            (yellow, [
                (0, "8"), (0, "9"),
                (1, "U"), (1, "I"),
                (2, "F"), (2, "G"), (2, "H"), (2, "J"),
                (3, "B"), (3, "N"),
            ]),
            (cyan, [
                (0, "9"), (2, "G"), (2, "H"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Lightning Bolt",
        category="Symbols & Text",
        mode="reveal",
        bg_color=dim_blue,
        fg_color=yellow,
        fps=5.0,
        frames=[lightning],
        builtin=True,
    ))

    checkmark = _by_labels(
        dark,
        [
            (green, [
                (0, "0"), (0, "-"),
                (1, "O"), (1, "P"),
                (2, "D"), (2, "K"), (2, "L"),
                (3, "C"), (3, "V"), (3, "B"),
            ]),
        ],
    )
    presets.append(PixelArtDesign(
        name="Checkmark",
        category="Symbols & Text",
        mode="reveal",
        bg_color=dark,
        fg_color=green,
        fps=3.5,
        frames=[checkmark],
        builtin=True,
    ))

    # Static / Scroll text presets
    for label, text, fg, bg, mode in (
        ("Text: HI", "HI", cyan, dark, "static"),
        ("Text: GG", "GG", green, dark, "static"),
        ("Text: OK", "OK", yellow, dark, "static"),
        ("Text: LOVE", "LOVE", red, soft_white, "scroll_text"),
    ):
        presets.append(PixelArtDesign(
            name=label,
            category="Symbols & Text",
            mode=mode,
            bg_color=bg,
            fg_color=fg,
            fps=4.0,
            scroll_text=text,
            frames=[render_text_to_frame(text, fg, bg, center=True)],
            builtin=True,
        ))

    return presets


BUILTIN_PRESETS: list[PixelArtDesign] = _build_builtin_presets()


def list_builtin_presets() -> list[PixelArtDesign]:
    return [p.clone(builtin=True) for p in BUILTIN_PRESETS]


# --------------------------------------------------------------------------
# Animation & Frame Sampling Engine (Thread-safe for HID streaming thread)
# --------------------------------------------------------------------------
class PixelArtEngine:
    """Thread-safe renderer producing 96-element RGB tuples for EffectEngine."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        default = BUILTIN_PRESETS[0].clone(builtin=False)
        self._editor_design: PixelArtDesign = default
        self._applied_design: PixelArtDesign = default.clone(builtin=False)
        self._live_preview: bool = False
        self._playing: bool = True

    @property
    def live_preview(self) -> bool:
        with self._lock:
            return self._live_preview

    def set_live_preview(self, enabled: bool) -> None:
        with self._lock:
            self._live_preview = bool(enabled)

    def set_playing(self, playing: bool) -> None:
        with self._lock:
            self._playing = bool(playing)

    @property
    def playing(self) -> bool:
        with self._lock:
            return self._playing

    def set_editor_design(self, design: PixelArtDesign) -> None:
        with self._lock:
            self._editor_design = design.clone(builtin=False)

    def apply_editor_to_output(self) -> None:
        with self._lock:
            self._applied_design = self._editor_design.clone(builtin=False)

    def is_static_output(self) -> bool:
        with self._lock:
            d = self._editor_design if self._live_preview else self._applied_design
            if not self._playing:
                return True
            if d.mode == "static":
                return True
            if d.mode == "frames" and len(d.frames) <= 1:
                return True
            return False

    def active_design(self) -> PixelArtDesign:
        with self._lock:
            return (self._editor_design if self._live_preview else self._applied_design).clone()

    def sample(self, t_ms: float) -> list[tuple[int, int, int]]:
        """Return 96-slot RGB tuple list for the hardware stream (thread-safe)."""
        with self._lock:
            design = self._editor_design if self._live_preview else self._applied_design
            playing = self._playing
        return render_design_frame(design, t_ms if playing else 0.0)

    def sample_design(self, design: PixelArtDesign, t_ms: float) -> list[tuple[int, int, int]]:
        """Render an arbitrary design snapshot (used by UI preview canvas)."""
        return render_design_frame(design, t_ms)


def render_design_frame(design: PixelArtDesign, t_ms: float) -> list[tuple[int, int, int]]:
    """Pure function: render any PixelArtDesign at time t_ms -> 96 RGB tuples."""
    out: list[tuple[int, int, int]] = [(0, 0, 0)] * 96
    bg_rgb = _hex_to_rgb_safe(design.bg_color, (0, 0, 0))
    bg_hex = _norm_hex(design.bg_color)
    fps = max(MIN_FPS, min(MAX_FPS, float(design.fps)))
    speed = fps / 4.0  # 4 FPS = 1.0x reference pace
    t_s = max(0.0, float(t_ms)) * 0.001
    mode = design.mode

    if mode == "scroll_text":
        offset = t_s * (fps * 0.9)
        fmap = render_text_to_frame(design.scroll_text or " ", design.fg_color, bg_hex, offset_x=offset)
        for k in core.KEYS:
            out[k.led] = _hex_to_rgb_safe(fmap.get(k.led, bg_hex), bg_rgb)
        return out

    frames = design.frames or [empty_frame(bg_hex)]
    base_frame = frames[0]

    if mode == "static" or (mode == "frames" and len(frames) == 1):
        for k in core.KEYS:
            out[k.led] = _hex_to_rgb_safe(base_frame.get(k.led, bg_hex), bg_rgb)
        return out

    if mode == "frames":
        idx = int(t_s * fps) % len(frames)
        cur = frames[idx]
        for k in core.KEYS:
            out[k.led] = _hex_to_rgb_safe(cur.get(k.led, bg_hex), bg_rgb)
        return out

    if mode == "heartbeat":
        # Authentic lub-dub cardiac double pulse (steady background, pulsing foreground)
        cycle = (t_s * (0.85 * speed)) % 1.0
        beat1 = math.exp(-((cycle - 0.18) / 0.075) ** 2)
        beat2 = 0.72 * math.exp(-((cycle - 0.36) / 0.065) ** 2)
        pulse = 0.28 + 0.72 * min(1.0, beat1 + beat2)
        for k in core.KEYS:
            hex_c = _norm_hex(base_frame.get(k.led, bg_hex), bg_hex)
            rgb = _hex_to_rgb_safe(hex_c, bg_rgb)
            if hex_c != bg_hex:
                out[k.led] = _scale_rgb(rgb, pulse)
            else:
                out[k.led] = bg_rgb
        return out

    if mode == "reveal":
        # 0.00..0.32 wipe BG on LTR | 0.32..0.64 fade FG shape in | 0.64..0.90 hold | 0.90..1.00 fade out
        cycle = (t_s * (0.36 * speed)) % 1.0
        for k in core.KEYS:
            col_norm = max(0.0, min(1.0, k.col))
            hex_c = _norm_hex(base_frame.get(k.led, bg_hex), bg_hex)
            rgb = _hex_to_rgb_safe(hex_c, bg_rgb)
            is_fg = hex_c != bg_hex
            if cycle < 0.32:
                prog = cycle / 0.32
                bg_k = max(0.0, min(1.0, (prog * 1.25 - col_norm * 0.85) * 3.0))
                out[k.led] = _scale_rgb(bg_rgb, bg_k)
            elif cycle < 0.64:
                prog = (cycle - 0.32) / 0.32
                if is_fg:
                    fg_k = max(0.0, min(1.0, (prog * 1.35 - col_norm * 0.55) * 2.2))
                    out[k.led] = _lerp_rgb(bg_rgb, rgb, fg_k)
                else:
                    out[k.led] = bg_rgb
            elif cycle < 0.90:
                out[k.led] = rgb
            else:
                fade = max(0.0, 1.0 - (cycle - 0.90) / 0.10)
                out[k.led] = _scale_rgb(rgb, fade)
        return out

    # Fallback: static base frame
    for k in core.KEYS:
        out[k.led] = _hex_to_rgb_safe(base_frame.get(k.led, bg_hex), bg_rgb)
    return out


# --------------------------------------------------------------------------
# Persistence & JSON Import/Export
# --------------------------------------------------------------------------
def _ensure_dir() -> Path:
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    return STORAGE_DIR


def list_custom_designs() -> list[PixelArtDesign]:
    """Load all user-saved custom shapes from STORAGE_DIR."""
    d = _ensure_dir()
    items: list[PixelArtDesign] = []
    for path in sorted(d.glob("*.json"), key=lambda p: p.stem.lower()):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            design = PixelArtDesign.from_dict(data)
            design.builtin = False
            items.append(design)
        except Exception:
            continue
    return items


def save_custom_design(design: PixelArtDesign) -> str:
    safe = sanitise(design.name)
    if not safe:
        raise ValueError("Design name cannot be empty.")
    d = _ensure_dir()
    payload = design.clone(builtin=False)
    payload.name = safe
    payload.category = "Custom"
    (d / f"{safe}.json").write_text(json.dumps(payload.to_dict(), indent=2), encoding="utf-8")
    return safe


def delete_custom_design(name: str) -> None:
    safe = sanitise(name)
    if not safe:
        return
    (STORAGE_DIR / f"{safe}.json").unlink(missing_ok=True)


def export_design_json(design: PixelArtDesign, dest_path: str | Path) -> Path:
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(design.to_dict(), indent=2), encoding="utf-8")
    return dest


def import_design_json(src_path: str | Path) -> PixelArtDesign:
    src = Path(src_path)
    data = json.loads(src.read_text(encoding="utf-8"))
    design = PixelArtDesign.from_dict(data)
    design.builtin = False
    return design


# --------------------------------------------------------------------------
# Lightweight Image-to-Matrix Importer (PNG/JPG/BMP/WEBP -> 68 keys)
# --------------------------------------------------------------------------
def image_to_matrix(image_path: str | Path, bg_color: str = "#000000") -> dict[int, str]:
    """Downsample a PNG/JPG icon cleanly onto the Hydra 10 physical LED matrix."""
    from PIL import Image

    bg_rgb = _hex_to_rgb_safe(bg_color, (0, 0, 0))
    img = Image.open(str(image_path)).convert("RGBA")
    canvas = Image.new("RGBA", img.size, (*bg_rgb, 255))
    canvas.alpha_composite(img)
    rgb_img = canvas.convert("RGB")

    # Downsample smoothly onto an 18x5 grid matching Hydra 10's physical aspect ratio
    grid_w, grid_h = 18, 5
    small = rgb_img.resize((grid_w, grid_h), Image.Resampling.LANCZOS)
    px = small.load()

    frame: dict[int, str] = {}
    for k in core.KEYS:
        cx = k.x + k.w * 0.5
        gx = max(0, min(grid_w - 1, int(round((cx / 17.25) * (grid_w - 1)))))
        gy = max(0, min(grid_h - 1, k.row))
        r, g, b = px[gx, gy]
        frame[k.led] = core.rgb_to_hex((r, g, b))
    return frame
