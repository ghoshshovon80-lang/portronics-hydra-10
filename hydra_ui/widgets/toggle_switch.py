"""Modern animated pill toggle switch widget."""

from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton


class ToggleSwitch(QAbstractButton):
    def __init__(self, parent=None, checked: bool = False):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(44, 24)
        self._pos = 1.0 if checked else 0.0
        self._accent = QColor("#22d3ee")
        self._track_off = QColor("#2A2F3A")
        self._knob = QColor("#F3F5F9")

        self._anim = QPropertyAnimation(self, b"thumbPos", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def set_palette_colors(self, accent: str, border: str, text: str) -> None:
        self._accent = QColor(accent)
        self._track_off = QColor(border)
        self._knob = QColor(text)
        self.update()

    def _get_thumb_pos(self) -> float:
        return self._pos

    def _set_thumb_pos(self, val: float) -> None:
        self._pos = val
        self.update()

    thumbPos = Property(float, _get_thumb_pos, _set_thumb_pos)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        track = QRectF(1, 1, w - 2, h - 2)
        bg = self._accent if self.isChecked() else self._track_off
        if not self.isEnabled():
            bg = QColor(bg)
            bg.setAlpha(110)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(track, (h - 2) / 2.0, (h - 2) / 2.0)

        knob_d = h - 8
        x = 4.0 + self._pos * (w - knob_d - 8.0)
        p.setBrush(self._knob)
        p.drawEllipse(QRectF(x, 4.0, knob_d, knob_d))
        p.end()
