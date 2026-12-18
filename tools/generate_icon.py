"""Generate a crisp multi-size Windows .ico for Portronics Hydra 10 RGB.

Windows Shell / Explorer / PE icon extractors require uncompressed 32-bit
BMP/DIB frames (BITMAPINFOHEADER + BGRA + 1-bit AND mask) for sizes <= 128px,
and allow PNG compression for 256x256. Pillow's default ICO saver writes PNG
frames for all sizes, which causes Windows Desktop shortcuts and Explorer
caches to render corrupted or generic placeholder icons. This script writes a
standards-compliant hybrid DIB+PNG .ico file directly.
"""

from __future__ import annotations

import io
import math
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


def _lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _gradient_rgb(t: float) -> tuple[int, int, int]:
    stops = [
        (0.00, (34, 211, 238)),   # Cyan
        (0.45, (79, 124, 255)),   # Electric Blue
        (0.75, (147, 83, 255)),   # Violet
        (1.00, (244, 63, 180)),   # Neon Magenta
    ]
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        if t <= t1:
            return _lerp_color(c0, c1, (t - t0) / max(1e-6, t1 - t0))
    return stops[-1][1]


def render_master_icon(size: int = 1024) -> Image.Image:
    """Render a supersampled 1024x1024 gaming peripheral icon."""
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))

    # Outer rounded-square mask
    pad = int(s * 0.04)
    radius = int(s * 0.22)
    mask = Image.new("L", (s, s), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([pad, pad, s - pad, s - pad], radius=radius, fill=255)

    # Rim gradient + matte dark core
    rim_img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    px = rim_img.load()
    for y in range(s):
        ny = y / max(1, s - 1)
        for x in range(s):
            nx = x / max(1, s - 1)
            t = 0.55 * nx + 0.45 * ny
            r, g, b = _gradient_rgb(t)
            px[x, y] = (r, g, b, 255)

    rim_img.putalpha(mask)
    img.alpha_composite(rim_img)

    # Inner dark matte chassis (#0F1115 -> #181B22)
    border_w = max(4, int(s * 0.036))
    inner_mask = Image.new("L", (s, s), 0)
    idraw = ImageDraw.Draw(inner_mask)
    idraw.rounded_rectangle(
        [pad + border_w, pad + border_w, s - pad - border_w, s - pad - border_w],
        radius=max(8, radius - border_w),
        fill=255,
    )
    bg_img = Image.new("RGBA", (s, s), (15, 17, 21, 255))
    bpx = bg_img.load()
    for y in range(s):
        ny = y / max(1, s - 1)
        v_r = int(15 + 10 * (1.0 - ny))
        v_g = int(17 + 12 * (1.0 - ny))
        v_b = int(21 + 16 * (1.0 - ny))
        for x in range(s):
            bpx[x, y] = (v_r, v_g, v_b, 255)
    bg_img.putalpha(inner_mask)
    img.alpha_composite(bg_img)

    # Soft RGB underglow behind keyboard
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    kb_x0, kb_y0 = int(s * 0.125), int(s * 0.285)
    kb_x1, kb_y1 = int(s * 0.875), int(s * 0.715)
    gdraw.rounded_rectangle(
        [kb_x0 - int(s * 0.01), kb_y0 - int(s * 0.01), kb_x1 + int(s * 0.01), kb_y1 + int(s * 0.01)],
        radius=int(s * 0.07),
        fill=(34, 211, 238, 85),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=int(s * 0.045)))
    img.alpha_composite(glow)

    # Keyboard body
    kb_draw = ImageDraw.Draw(img)
    kb_radius = int(s * 0.065)
    kb_draw.rounded_rectangle(
        [kb_x0, kb_y0, kb_x1, kb_y1],
        radius=kb_radius,
        fill=(24, 27, 34, 255),
        outline=(64, 72, 90, 255),
        width=max(2, int(s * 0.012)),
    )

    # Key matrix (5 rows, clean high-contrast silhouettes for small icon legibility)
    rows = 5
    cols = 11
    grid_x0 = kb_x0 + int(s * 0.042)
    grid_y0 = kb_y0 + int(s * 0.052)
    grid_w = (kb_x1 - kb_x0) - int(s * 0.175)  # leave space on right for rotary knob
    grid_h = (kb_y1 - kb_y0) - int(s * 0.104)
    gap = max(2, int(s * 0.011))
    cell_w = (grid_w - (cols - 1) * gap) / cols
    cell_h = (grid_h - (rows - 1) * gap) / rows
    key_r = max(2, int(min(cell_w, cell_h) * 0.24))

    for r in range(rows):
        c = 0
        while c < cols:
            span = 1
            if r == 4 and c == 3:
                span = 4  # spacebar
            x0 = grid_x0 + c * (cell_w + gap)
            y0 = grid_y0 + r * (cell_h + gap)
            x1 = x0 + span * cell_w + (span - 1) * gap
            y1 = y0 + cell_h
            t = (c + span * 0.5) / cols * 0.8 + (r / rows) * 0.2
            rgb = _gradient_rgb(t)
            kb_draw.rounded_rectangle(
                [x0, y0, x1, y1],
                radius=key_r,
                fill=(*rgb, 255),
            )
            c += span

    # Signature Hydra 10 rotary volume knob (top right of keyboard)
    knob_cx = kb_x1 - int(s * 0.072)
    knob_cy = kb_y0 + int((kb_y1 - kb_y0) * 0.29)
    knob_r = int(s * 0.042)
    kb_draw.ellipse(
        [knob_cx - knob_r, knob_cy - knob_r, knob_cx + knob_r, knob_cy + knob_r],
        fill=(18, 21, 27, 255),
        outline=(196, 181, 253, 255),
        width=max(2, int(s * 0.012)),
    )
    inner_r = max(2, int(knob_r * 0.45))
    kb_draw.ellipse(
        [knob_cx - inner_r, knob_cy - inner_r, knob_cx + inner_r, knob_cy + inner_r],
        fill=(34, 211, 238, 255),
    )

    # Small status LEDs below knob
    for idx, color in enumerate(((34, 211, 238), (147, 83, 255), (244, 63, 180))):
        ly = knob_cy + knob_r + int(s * 0.045) + idx * int(s * 0.032)
        lr = max(2, int(s * 0.010))
        kb_draw.ellipse(
            [knob_cx - lr, ly - lr, knob_cx + lr, ly + lr],
            fill=(*color, 230),
        )

    return img


def _encode_dib_entry(im: Image.Image) -> bytes:
    """Encode a Pillow RGBA image as a Windows 32-bit DIB + 1-bit AND mask."""
    im = im.convert("RGBA")
    w, h = im.size
    raw = im.tobytes()  # top-down RGBA

    # BITMAPINFOHEADER (40 bytes); biHeight is 2*h (XOR + AND masks)
    header = struct.pack(
        "<IIIHHIIIIII",
        40,        # biSize
        w,         # biWidth
        h * 2,     # biHeight (XOR + AND)
        1,         # biPlanes
        32,        # biBitCount
        0,         # biCompression (BI_RGB)
        w * h * 4, # biSizeImage
        0, 0, 0, 0,
    )

    # XOR mask: bottom-up BGRA
    xor_rows = bytearray()
    stride = w * 4
    for y in range(h - 1, -1, -1):
        row = raw[y * stride:(y + 1) * stride]
        for x in range(0, stride, 4):
            r, g, b, a = row[x], row[x + 1], row[x + 2], row[x + 3]
            xor_rows += bytes((b, g, r, a))

    # AND mask: 1-bit per pixel, bottom-up, rows padded to 4-byte boundary
    and_row_bytes = ((w + 31) // 32) * 4
    and_rows = bytearray(and_row_bytes * h)
    for y in range(h):
        src_y = h - 1 - y
        for x in range(w):
            a = raw[(src_y * w + x) * 4 + 3]
            if a == 0:
                byte_idx = y * and_row_bytes + (x // 8)
                and_rows[byte_idx] |= 1 << (7 - (x % 8))

    return header + bytes(xor_rows) + bytes(and_rows)


def _encode_png_entry(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.convert("RGBA").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def save_windows_ico(master: Image.Image, dest: Path, sizes: tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)) -> None:
    """Write a multi-size .ico using DIB for <=128px and PNG for 256px."""
    entries: list[tuple[int, int, bytes]] = []
    for sz in sizes:
        resized = master.resize((sz, sz), Image.Resampling.LANCZOS)
        # Slight sharpening on tiny sizes keeps keycaps crisp on Windows taskbar/desktop
        if sz <= 32:
            resized = resized.filter(ImageFilter.UnsharpMask(radius=0.6, percent=80, threshold=2))
        blob = _encode_png_entry(resized) if sz >= 256 else _encode_dib_entry(resized)
        entries.append((sz, sz, blob))

    count = len(entries)
    offset = 6 + 16 * count
    header = struct.pack("<HHH", 0, 1, count)
    dir_entries = bytearray()
    payload = bytearray()

    for w, h, blob in entries:
        wb = 0 if w >= 256 else w
        hb = 0 if h >= 256 else h
        dir_entries += struct.pack(
            "<BBBBHHII",
            wb,
            hb,
            0,      # bColorCount
            0,      # bReserved
            1,      # wPlanes
            32,     # wBitCount
            len(blob),
            offset,
        )
        offset += len(blob)
        payload += blob

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(header + bytes(dir_entries) + bytes(payload))


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    master = render_master_icon(512)
    for target in (root / "assets" / "app_icon.ico", root / "assets" / "hydra10.ico"):
        save_windows_ico(master, target)
        print(f"Wrote {target} ({target.stat().st_size} bytes)")
    # Also save a crisp PNG preview for UI/about usage
    png_out = root / "assets" / "app_icon.png"
    master.resize((256, 256), Image.Resampling.LANCZOS).save(png_out, format="PNG")
    print(f"Wrote {png_out}")


if __name__ == "__main__":
    main()
