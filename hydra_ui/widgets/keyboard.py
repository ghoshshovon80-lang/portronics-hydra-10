"""Custom-painted 68-key Hydra 10 keyboard vector canvas with live effect preview."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from backend import rgb_controller as core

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
    t = max(0.0, min(1.0, t))
    return QColor(
        int(a.red() + (b.red() - a.red()) * t),
        int(a.green() + (b.green() - a.green()) * t),
        int(a.blue() + (b.blue() - a.blue()) * t),
        int(a.alpha() + (b.alpha() - a.alpha()) * t),
    )


def _text_colour(rgb: tuple[int, int, int]) -> QColor:
    r, g, b = rgb
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return QColor("#0B0E14") if lum > 145 else QColor("#F3F5F9")


class KeyboardWidget(QWidget):
    """Scalable top-down vector representation of the Portronics Hydra 10 (68 keys + knob)."""

    keyClicked = Signal(int)

    def __init__(
        self,
        state: core.LightingState,
        engine: core.EffectEngine,
        parent=None,
        interactive: bool = True,
    ):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self.interactive = interactive
        self.palette_tokens: dict[str, str] = {}
        self.selected_led: int | None = None
        self.hovered_led: int | None = None
        self._colors: list[tuple[int, int, int]] = [(0, 0, 0)] * 96
        self._rects: dict[int, QRectF] = {}
        self._key_by_led: dict[int, core.Key] = {k.led: k for k in core.KEYS}
        self._t0 = time.perf_counter()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        if interactive:
            self.setCursor(Qt.PointingHandCursor)

    # -- public -----------------------------------------------------------
    def set_palette(self, tokens: dict[str, str]):
        self.palette_tokens = tokens
        self.update()

    def set_selected(self, led: int | None):
        self.selected_led = led
        self.update()

    def refresh_now(self):
        self._tick()

    # -- visibility -------------------------------------------------------
    def showEvent(self, event):
        self._timer.start()
        self._tick()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    # -- preview ----------------------------------------------------------
    def _tick(self):
        try:
            t_ms = (time.perf_counter() - self._t0) * 1000.0
            self._colors = self.engine.frame(self.state, t_ms)
        except Exception:
            self._colors = [(0, 0, 0)] * 96
        self.update()

    # -- painting ---------------------------------------------------------
    def paintEvent(self, _event):
        p = self.palette_tokens
        if not p:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        w, h = self.width(), self.height()
        margin = 16.0
        knob_w = max(56.0, min(88.0, w * 0.075))
        avail_w = max(120.0, w - 2 * margin - knob_w)
        unit = avail_w / 17.5
        gap = max(2.6, unit * 0.06)
        key_h = min(unit * 1.04, (h - 2 * margin - 4 * gap) / 5)
        if key_h < 18:
            key_h = max(12.0, (h - 2 * margin - 4 * gap) / 5)
        board_w = 17.5 * unit
        total_h = 5 * key_h + 4 * gap
        x_offset = max(margin, (w - (board_w + knob_w)) / 2.0)
        y0 = (h - total_h) / 2.0
        body = QRectF(x_offset - 11, y0 - 12, board_w + 22 + knob_w, total_h + 24)

        accent = QColor(p["accent"])
        for spread, alpha in ((16, 12), (9, 20), (4, 30)):
            glow = QColor(accent)
            glow.setAlpha(alpha)
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawRoundedRect(body.adjusted(-spread, -spread, spread, spread), 18, 18)

        # Brushed matte chassis gradient
        chassis_grad = QLinearGradient(body.topLeft(), body.bottomRight())
        chassis_grad.setColorAt(0.0, QColor(p["panel2"]))
        chassis_grad.setColorAt(1.0, QColor(p["panel"]))
        painter.setPen(QPen(QColor(p["border"]), 1.3))
        painter.setBrush(chassis_grad)
        painter.drawRoundedRect(body, 15, 15)

        # Subtle inner recessed plate
        plate = QRectF(x_offset - 4, y0 - 4, board_w + 8, total_h + 8)
        painter.setPen(Qt.NoPen)
        plate_bg = QColor(p["bg"])
        plate_bg.setAlpha(120)
        painter.setBrush(plate_bg)
        painter.drawRoundedRect(plate, 9, 9)

        self._rects.clear()
        for key in core.KEYS:
            x = x_offset + key.x * unit
            y = y0 + key.row * (key_h + gap)
            rect = QRectF(x, y, max(6.0, key.w * unit - gap), key_h)
            self._rects[key.led] = rect

            rgb = self._colors[key.led] if key.led < len(self._colors) else (0, 0, 0)
            fill = QColor(rgb[0], rgb[1], rgb[2])
            # Give unlit keys a subtle keycap body instead of invisible holes
            if rgb[0] + rgb[1] + rgb[2] < 24:
                fill = _mix(QColor(p["panel2"]), fill, 0.4)

            selected = key.led == self.selected_led
            hovered = self.interactive and key.led == self.hovered_led
            if selected:
                fill = _mix(fill, QColor(p["accent_soft"]), 0.52)
            elif hovered:
                fill = _mix(fill, QColor("#FFFFFF"), 0.16)

            edge = QColor(p["accent"]) if selected else (
                QColor(p["accent_soft"]) if hovered else QColor(p["border"])
            )
            pen = QPen(edge, 2.0 if selected else (1.5 if hovered else 1.0))
            painter.setPen(pen)
            painter.setBrush(fill)
            radius = max(3.5, min(8.0, key_h * 0.18))
            painter.drawRoundedRect(rect, radius, radius)

            if selected:
                ring = QColor(p["accent"])
                ring.setAlpha(95)
                painter.setPen(QPen(ring, 3.8))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)

            label = _ABBREV.get(key.label, key.label)
            if len(label) > 5:
                label = label[:5]
            fs = max(6, min(9, int(key_h * 0.27)))
            font = QFont("Segoe UI", fs)
            if key.w >= 1.5:
                font.setWeight(QFont.DemiBold)
            painter.setFont(font)
            painter.setPen(QPen(_text_colour((fill.red(), fill.green(), fill.blue()))))
            painter.drawText(rect, Qt.AlignCenter, label)

        self._paint_knob(painter, p, x_offset + board_w, y0, knob_w, key_h)
        painter.end()

    def _paint_knob(self, painter: QPainter, p, right_x, y0, knob_w, key_h):
        cx = right_x + knob_w * 0.5 + 3
        cy = y0 + key_h * 0.95
        r = max(13.0, min(knob_w * 0.31, key_h * 0.52))

        shadow = QColor(p["shadow"])
        shadow.setAlpha(85)
        painter.setPen(Qt.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QPointF(cx, cy + 2.5), r + 2.5, r + 2.5)

        painter.setPen(QPen(QColor(p["border"]), 1.4))
        painter.setBrush(QColor(p["panel2"]))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        painter.setPen(QPen(QColor(p["accent"]), 1.8))
        for i in range(7):
            ang = -2.35 + i * (4.7 / 6.0)
            x1 = cx + math.cos(ang) * (r - 5)
            y1 = cy - math.sin(ang) * (r - 5)
            x2 = cx + math.cos(ang) * (r - 1.2)
            y2 = cy - math.sin(ang) * (r - 1.2)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        painter.setPen(QPen(QColor(p["muted"]), 1))
        painter.setFont(QFont("Segoe UI", 7, QFont.DemiBold))
        painter.drawText(
            QRectF(cx - knob_w / 2 + 3, cy + r + 3, knob_w, 14),
            Qt.AlignCenter,
            "VOL",
        )

    # -- interaction ------------------------------------------------------
    def mouseMoveEvent(self, event):
        if not self.interactive:
            return
        pos = event.position()
        hit = None
        for led, rect in self._rects.items():
            if rect.contains(pos):
                hit = led
                break
        if hit != self.hovered_led:
            self.hovered_led = hit
            self.update()
        if hit is not None:
            k = self._key_by_led.get(hit)
            rgb = self._colors[hit] if hit < len(self._colors) else (0, 0, 0)
            hex_c = core.rgb_to_hex(rgb)
            if k:
                QToolTip.showText(
                    event.globalPosition().toPoint(),
                    f"{k.label} · LED 0x{hit:02X} · {hex_c}",
                    self,
                )
        else:
            QToolTip.hideText()

    def leaveEvent(self, event):
        if self.hovered_led is not None:
            self.hovered_led = None
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if not self.interactive or event.button() != Qt.LeftButton:
            return
        pos = event.position()
        for led, rect in self._rects.items():
            if rect.contains(pos):
                self.set_selected(led)
                self.keyClicked.emit(led)
                return
        self.set_selected(None)
