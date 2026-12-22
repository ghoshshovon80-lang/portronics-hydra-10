"""Interactive custom-painted Hydra 10 Pixel Art canvas & miniature thumbnail widget."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from backend import rgb_controller as core
from hydra_ui.pixel_art import _hex_to_rgb_safe, _norm_hex

_ABBREV = {
    "Backspace": "Bksp",
    "Enter": "Enter",
    "Shift": "Shift",
    "Ctrl": "Ctrl",
    "Alt": "Alt",
    "Space": "Space",
    "Caps": "Caps",
    "PgUp": "PgUp",
    "PgDn": "PgDn",
}


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    u = max(0.0, min(1.0, t))
    return QColor(
        int(round(a.red() + (b.red() - a.red()) * u)),
        int(round(a.green() + (b.green() - a.green()) * u)),
        int(round(a.blue() + (b.blue() - a.blue()) * u)),
        int(round(a.alpha() + (b.alpha() - a.alpha()) * u)),
    )


def _text_color(rgb: tuple[int, int, int]) -> QColor:
    lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    return QColor("#0B0E14") if lum > 142 else QColor("#F3F5F9")


class PixelCanvasWidget(QWidget):
    """Interactive 68-key Hydra 10 pixel art painter supporting click-and-drag editing."""

    strokeStarted = Signal()
    pixelChanged = Signal(int, str)          # led, hex_color
    frameReplaced = Signal(object)           # full {led: hex_color} (e.g. fill bucket)
    colorPicked = Signal(str, bool)          # hex_color, is_background

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tokens: dict[str, str] = {}
        self._frame: dict[int, str] = {k.led: "#000000" for k in core.KEYS}
        self._display_rgb: list[tuple[int, int, int]] | None = None
        self._tool: str = "brush"            # brush | eraser | fill | eyedropper
        self._fg_color: str = "#ff1e32"
        self._bg_color: str = "#000000"
        self._live_preview: bool = False
        self._hovered_led: int | None = None
        self._dragging: bool = False
        self._drag_erase: bool = False
        self._last_painted_led: int | None = None
        self._rects: dict[int, QRectF] = {}
        self._key_by_led: dict[int, core.Key] = {k.led: k for k in core.KEYS}
        self._show_labels: bool = True

        self.setMinimumHeight(195)
        self.setMaximumHeight(235)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    # -- public API -------------------------------------------------------
    def set_palette(self, tokens: dict[str, str]) -> None:
        self._tokens = dict(tokens)
        self.update()

    def set_tool(self, tool: str) -> None:
        if tool in ("brush", "eraser", "fill", "eyedropper"):
            self._tool = tool
            cursor = (
                Qt.CrossCursor
                if tool in ("brush", "eraser")
                else Qt.PointingHandCursor
            )
            self.setCursor(cursor)

    def set_colors(self, fg: str, bg: str) -> None:
        self._fg_color = _norm_hex(fg, "#ff1e32")
        self._bg_color = _norm_hex(bg, "#000000")

    def set_live_preview(self, enabled: bool) -> None:
        self._live_preview = bool(enabled)
        self.update()

    def set_frame(self, frame: dict[int, str]) -> None:
        self._frame = {k.led: _norm_hex(frame.get(k.led, self._bg_color), self._bg_color) for k in core.KEYS}
        self._display_rgb = None
        self.update()

    def set_display_colors(self, colors_96: list[tuple[int, int, int]] | None) -> None:
        """Override displayed colors temporarily during live animation preview."""
        self._display_rgb = colors_96
        self.update()

    # -- painting ---------------------------------------------------------
    def paintEvent(self, _event) -> None:
        p = self._tokens or {
            "bg": "#0F1115",
            "panel": "#171A21",
            "panel2": "#1E222B",
            "border": "#272C37",
            "text": "#F4F6FA",
            "muted": "#8E97AA",
            "accent": "#22d3ee",
            "accent_soft": "#67e8f9",
            "ok": "#34D399",
            "shadow": "#000000",
        }
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        w, h = self.width(), self.height()
        margin = 16.0
        knob_w = max(56.0, min(86.0, w * 0.072))
        avail_w = max(120.0, w - 2 * margin - knob_w)
        unit = avail_w / 17.5
        gap = max(2.8, unit * 0.065)
        key_h = min(unit * 1.05, (h - 2 * margin - 4 * gap) / 5)
        if key_h < 18:
            key_h = max(12.0, (h - 2 * margin - 4 * gap) / 5)
        board_w = 17.5 * unit
        total_h = 5 * key_h + 4 * gap
        x_offset = max(margin, (w - (board_w + knob_w)) / 2.0)
        y0 = (h - total_h) / 2.0
        body = QRectF(x_offset - 12, y0 - 12, board_w + 24 + knob_w, total_h + 24)

        glow_color = QColor(p["ok"] if self._live_preview else p["accent"])
        for spread, alpha in ((15, 11), (8, 18), (3, 28)):
            glow = QColor(glow_color)
            glow.setAlpha(alpha)
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawRoundedRect(body.adjusted(-spread, -spread, spread, spread), 18, 18)

        # Chassis surface
        grad = QLinearGradient(body.topLeft(), body.bottomRight())
        grad.setColorAt(0.0, QColor(p["panel2"]))
        grad.setColorAt(1.0, QColor(p["panel"]))
        border_col = QColor(p["ok"] if self._live_preview else p["border"])
        painter.setPen(QPen(border_col, 1.5 if self._live_preview else 1.25))
        painter.setBrush(grad)
        painter.drawRoundedRect(body, 15, 15)

        # Recessed switch plate
        plate = QRectF(x_offset - 4, y0 - 4, board_w + 8, total_h + 8)
        plate_bg = QColor(p["bg"])
        plate_bg.setAlpha(155)
        painter.setPen(Qt.NoPen)
        painter.setBrush(plate_bg)
        painter.drawRoundedRect(plate, 9, 9)

        self._rects.clear()
        for key in core.KEYS:
            x = x_offset + key.x * unit
            y = y0 + key.row * (key_h + gap)
            rect = QRectF(x, y, max(6.0, key.w * unit - gap), key_h)
            self._rects[key.led] = rect

            if self._display_rgb is not None and key.led < len(self._display_rgb):
                rgb = self._display_rgb[key.led]
            else:
                rgb = _hex_to_rgb_safe(self._frame.get(key.led, "#000000"), (0, 0, 0))

            fill = QColor(rgb[0], rgb[1], rgb[2])
            if rgb[0] + rgb[1] + rgb[2] < 20:
                fill = _mix(QColor(p["panel2"]), fill, 0.55)

            hovered = key.led == self._hovered_led
            if hovered:
                fill = _mix(fill, QColor("#FFFFFF"), 0.16)

            edge = QColor(p["accent"]) if hovered else QColor(p["border"])
            if not hovered and (rgb[0] + rgb[1] + rgb[2] > 60):
                edge = _mix(fill, QColor("#FFFFFF"), 0.18)
            painter.setPen(QPen(edge, 1.8 if hovered else 1.0))
            painter.setBrush(fill)
            radius = max(3.5, min(8.0, key_h * 0.18))
            painter.drawRoundedRect(rect, radius, radius)

            if self._show_labels:
                label = _ABBREV.get(key.label, key.label)
                if len(label) > 5:
                    label = label[:5]
                fs = max(6, min(9, int(key_h * 0.26)))
                font = QFont("Segoe UI", fs)
                if key.w >= 1.5:
                    font.setWeight(QFont.DemiBold)
                painter.setFont(font)
                painter.setPen(QPen(_text_color((fill.red(), fill.green(), fill.blue()))))
                painter.drawText(rect, Qt.AlignCenter, label)

        self._paint_knob(painter, p, x_offset + board_w, y0, knob_w, key_h)
        painter.end()

    def _paint_knob(self, painter: QPainter, p, right_x: float, y0: float, knob_w: float, key_h: float) -> None:
        cx = right_x + knob_w * 0.5 + 3
        cy = y0 + key_h * 0.95
        r = max(13.0, min(knob_w * 0.31, key_h * 0.50))

        shadow = QColor(p["shadow"])
        shadow.setAlpha(85)
        painter.setPen(Qt.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QPointF(cx, cy + 2.5), r + 2.5, r + 2.5)

        painter.setPen(QPen(QColor(p["border"]), 1.4))
        painter.setBrush(QColor(p["panel2"]))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        accent = QColor(p["ok"] if self._live_preview else p["accent"])
        painter.setPen(QPen(accent, 1.8))
        for i in range(7):
            ang = -2.35 + i * (4.7 / 6.0)
            painter.drawLine(
                QPointF(cx + math.cos(ang) * (r - 5), cy - math.sin(ang) * (r - 5)),
                QPointF(cx + math.cos(ang) * (r - 1.2), cy - math.sin(ang) * (r - 1.2)),
            )

        painter.setPen(QPen(QColor(p["muted"]), 1))
        painter.setFont(QFont("Segoe UI", 7, QFont.DemiBold))
        painter.drawText(QRectF(cx - knob_w / 2 + 3, cy + r + 3, knob_w, 14), Qt.AlignCenter, "VOL")

    # -- hit testing & editing --------------------------------------------
    def _hit_led(self, pos: QPointF) -> int | None:
        for led, rect in self._rects.items():
            if rect.contains(pos):
                return led
        return None

    def _apply_tool(self, led: int, *, right_click: bool = False) -> None:
        if led not in core.KEY_LED_SET:
            return
        if right_click:
            if self._tool == "eyedropper":
                self.colorPicked.emit(self._frame.get(led, self._bg_color), True)
                return
            if self._frame.get(led) != self._bg_color:
                self._frame[led] = self._bg_color
                self._display_rgb = None
                self.pixelChanged.emit(led, self._bg_color)
                self.update()
            return

        if self._tool == "eyedropper":
            self.colorPicked.emit(self._frame.get(led, self._bg_color), False)
            return

        if self._tool == "fill":
            target = self._frame.get(led, self._bg_color)
            if target == self._fg_color:
                return
            updated = dict(self._frame)
            for k in core.KEYS:
                if updated.get(k.led, self._bg_color) == target:
                    updated[k.led] = self._fg_color
            self._frame = updated
            self._display_rgb = None
            self.frameReplaced.emit(dict(updated))
            self.update()
            return

        new_hex = self._bg_color if self._tool == "eraser" else self._fg_color
        if self._frame.get(led) != new_hex:
            self._frame[led] = new_hex
            self._display_rgb = None
            self.pixelChanged.emit(led, new_hex)
            self.update()

    def mousePressEvent(self, event) -> None:
        if event.button() not in (Qt.LeftButton, Qt.RightButton):
            return
        led = self._hit_led(event.position())
        if led is None:
            return
        right = event.button() == Qt.RightButton
        if self._tool != "eyedropper":
            self.strokeStarted.emit()
        self._dragging = self._tool in ("brush", "eraser") or right
        self._drag_erase = right
        self._last_painted_led = led
        self._apply_tool(led, right_click=right)

    def mouseMoveEvent(self, event) -> None:
        led = self._hit_led(event.position())
        if led != self._hovered_led:
            self._hovered_led = led
            self.update()
        if self._dragging and led is not None and led != self._last_painted_led:
            self._last_painted_led = led
            self._apply_tool(led, right_click=self._drag_erase)
        if led is not None and not self._dragging:
            k = self._key_by_led.get(led)
            c = self._frame.get(led, self._bg_color).upper()
            if k:
                QToolTip.showText(
                    event.globalPosition().toPoint(),
                    f"{k.label} · LED 0x{led:02X} · {c}",
                    self,
                )
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, _event) -> None:
        self._dragging = False
        self._drag_erase = False
        self._last_painted_led = None

    def leaveEvent(self, event) -> None:
        if self._hovered_led is not None:
            self._hovered_led = None
            self.update()
        super().leaveEvent(event)


class MiniShapeThumb(QWidget):
    """Crisp miniature Hydra 10 keyboard thumbnail for preset cards & frame strips."""

    def __init__(self, frame: dict[int, str] | None = None, parent=None):
        super().__init__(parent)
        self._frame: dict[int, str] = dict(frame) if frame else {}
        self._bg_panel = QColor("#12151B")
        self._unlit = QColor("#252A35")
        self._border = QColor("#272C37")
        self.setFixedHeight(36)
        self.setMinimumWidth(72)

    def set_frame(self, frame: dict[int, str]) -> None:
        self._frame = dict(frame)
        self.update()

    def set_palette_colors(self, bg_panel: str, unlit: str, border: str) -> None:
        self._bg_panel = QColor(bg_panel)
        self._unlit = QColor(unlit)
        self._border = QColor(border)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        p.setPen(QPen(self._border, 1.0))
        p.setBrush(self._bg_panel)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 6, 6)

        pad_x, pad_y = 5.0, 4.0
        unit = (w - 2 * pad_x) / 17.25
        key_h = (h - 2 * pad_y) / 5.0
        p.setPen(Qt.NoPen)
        for k in core.KEYS:
            rgb = _hex_to_rgb_safe(self._frame.get(k.led, "#000000"), (0, 0, 0))
            if rgb[0] + rgb[1] + rgb[2] < 18:
                p.setBrush(self._unlit)
            else:
                p.setBrush(QColor(rgb[0], rgb[1], rgb[2]))
            rect = QRectF(
                pad_x + k.x * unit,
                pad_y + k.row * key_h,
                max(2.0, k.w * unit - 1.1),
                max(2.0, key_h - 1.1),
            )
            p.drawRoundedRect(rect, 1.3, 1.3)
        p.end()
