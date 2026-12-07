"""Custom-painted 68-key Hydra 10 keyboard with live effect preview."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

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
    return QColor("#101014") if lum > 150 else QColor("#F6F6FA")


class KeyboardWidget(QWidget):
    """Draws the board from core.KEYS and animates the selected effect."""

    keyClicked = Signal(int)

    def __init__(self, state: core.LightingState, engine: core.EffectEngine, parent=None):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self.palette_tokens: dict[str, str] = {}
        self.selected_led: int | None = None
        self._colors: list[tuple[int, int, int]] = [(0, 0, 0)] * 96
        self._rects: dict[int, QRectF] = {}
        self._t0 = time.perf_counter()
        self._timer = QTimer(self)
        self._timer.setInterval(33)  # 30 FPS preview; hardware stays at its own rate
        self._timer.timeout.connect(self._tick)
        self.setMinimumHeight(250)
        self.setMouseTracking(True)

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
        # Only the visible board animates, so a hidden page costs no CPU.
        self._timer.start()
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
        knob_w = max(52.0, min(86.0, w * 0.075))
        avail_w = max(120.0, w - 2 * margin - knob_w)
        unit = avail_w / 17.5
        gap = max(2.5, unit * 0.055)
        key_h = min(unit * 1.04, (h - 2 * margin - 4 * gap) / 5)
        if key_h < 18:
            key_h = max(12.0, (h - 2 * margin - 4 * gap) / 5)
        board_w = 17.5 * unit
        total_h = 5 * key_h + 4 * gap
        y0 = (h - total_h) / 2
        body = QRectF(margin - 9, y0 - 11, board_w + 18 + knob_w, total_h + 22)

        accent = QColor(p["accent"])
        # Soft underglow: several translucent rounded rectangles.
        for spread, alpha in ((18, 10), (11, 16), (5, 24)):
            glow = QColor(accent)
            glow.setAlpha(alpha)
            painter.setPen(Qt.NoPen)
            painter.setBrush(glow)
            painter.drawRoundedRect(body.adjusted(-spread, -spread, spread, spread), 18, 18)

        painter.setPen(QPen(QColor(p["border"]), 1))
        painter.setBrush(QColor(p["panel2"]))
        painter.drawRoundedRect(body, 14, 14)

        self._rects.clear()
        for key in core.KEYS:
            x = margin + key.x * unit
            y = y0 + key.row * (key_h + gap)
            rect = QRectF(x, y, max(6.0, key.w * unit - gap), key_h)
            self._rects[key.led] = rect

            rgb = self._colors[key.led] if key.led < len(self._colors) else (0, 0, 0)
            fill = QColor(rgb[0], rgb[1], rgb[2])
            selected = key.led == self.selected_led
            if selected:
                fill = _mix(fill, QColor(p["accent_soft"]), 0.62)

            edge = QColor(p["accent"]) if selected else QColor(p["border"])
            pen = QPen(edge, 2.0 if selected else 1.0)
            painter.setPen(pen)
            painter.setBrush(fill)
            radius = max(3.0, min(9.0, key_h * 0.17))
            painter.drawRoundedRect(rect, radius, radius)

            if selected:
                ring = QColor(p["accent"])
                ring.setAlpha(90)
                painter.setPen(QPen(ring, 4.0))
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), radius + 2, radius + 2)

            label = _ABBREV.get(key.label, key.label)
            if len(label) > 5:
                label = label[:5]
            fs = max(6, min(9, int(key_h * 0.28)))
            font = QFont("Segoe UI", fs)
            if key.w >= 1.5:
                font.setWeight(QFont.Medium)
            painter.setFont(font)
            painter.setPen(QPen(_text_colour(rgb)))
            painter.drawText(rect, Qt.AlignCenter, label)

        self._paint_knob(painter, p, body, margin + board_w, y0, knob_w, key_h)
        painter.end()

    def _paint_knob(self, painter: QPainter, p, body, right_x, y0, knob_w, key_h):
        cx = right_x + knob_w * 0.5
        cy = y0 + key_h * 0.95
        r = max(13.0, min(knob_w * 0.30, key_h * 0.52))

        shadow = QColor(p["shadow"])
        shadow.setAlpha(60)
        painter.setPen(Qt.NoPen)
        painter.setBrush(shadow)
        painter.drawEllipse(QPointF(cx, cy + 2), r + 2, r + 2)

        painter.setPen(QPen(QColor(p["border"]), 1.2))
        painter.setBrush(QColor(p["panel2"]))
        painter.drawEllipse(QPointF(cx, cy), r, r)

        painter.setPen(QPen(QColor(p["accent"]), 1.6))
        for i in range(7):
            ang = -2.35 + i * (4.7 / 6.0)
            x1 = cx + math.cos(ang) * (r - 5)
            y1 = cy - math.sin(ang) * (r - 5)
            x2 = cx + math.cos(ang) * (r - 1)
            y2 = cy - math.sin(ang) * (r - 1)
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        painter.setPen(QPen(QColor(p["muted"]), 1))
        painter.setFont(QFont("Segoe UI", 7, QFont.DemiBold))
        painter.drawText(
            QRectF(cx - knob_w / 2, cy + r + 2, knob_w, 14),
            Qt.AlignCenter,
            "VOL",
        )

    # -- interaction ------------------------------------------------------
    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        pos = event.position()
        for led, rect in self._rects.items():
            if rect.contains(pos):
                self.set_selected(led)
                self.keyClicked.emit(led)
                return
        self.set_selected(None)
