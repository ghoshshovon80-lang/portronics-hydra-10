"""Crisp vector icons and animated circular Reset/Refresh buttons."""

from __future__ import annotations

import math

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QPushButton, QToolTip


def _draw_reset_vector(p: QPainter, cx: float, cy: float, r: float, color: QColor) -> None:
    """Counter-clockwise single arc with arrowhead + center origin dot (Reset to Default)."""
    pen = QPen(color, 1.85, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    p.drawArc(rect, 130 * 16, -270 * 16)

    ang = math.radians(130)
    ax = cx + math.cos(ang) * r
    ay = cy - math.sin(ang) * r
    p.setBrush(color)
    p.setPen(Qt.NoPen)
    tri = QPolygonF([
        QPointF(ax - 1.3, ay + 1.1),
        QPointF(ax + 3.8, ay + 0.7),
        QPointF(ax + 0.1, ay - 3.6),
    ])
    p.drawPolygon(tri)
    # Center origin dot distinguishes Reset from Refresh at any scale
    p.drawEllipse(QPointF(cx, cy), 1.8, 1.8)


def _draw_refresh_vector(p: QPainter, cx: float, cy: float, r: float, color: QColor) -> None:
    """Browser/Chrome-style dual opposing clockwise arrows (Refresh / Re-sync)."""
    pen = QPen(color, 1.85, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    # Top-right clockwise arc & bottom-left clockwise arc
    p.drawArc(rect, 40 * 16, 135 * 16)
    p.drawArc(rect, 220 * 16, 135 * 16)

    p.setBrush(color)
    p.setPen(Qt.NoPen)
    for deg, sign in ((40, 1.0), (220, -1.0)):
        ang = math.radians(deg)
        ax = cx + math.cos(ang) * r
        ay = cy - math.sin(ang) * r
        tri = QPolygonF([
            QPointF(ax + 1.2 * sign, ay + 1.2 * sign),
            QPointF(ax - 3.4 * sign, ay + 0.4 * sign),
            QPointF(ax + 0.3 * sign, ay - 3.2 * sign),
        ])
        p.drawPolygon(tri)


def make_reset_icon(color: str = "#F3F5F9", size: int = 18) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    _draw_reset_vector(p, size / 2.0, size / 2.0, size / 2.0 - 3.2, QColor(color))
    p.end()
    return QIcon(pm)


def make_refresh_icon(color: str = "#F3F5F9", size: int = 18) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    _draw_refresh_vector(p, size / 2.0, size / 2.0, size / 2.0 - 3.2, QColor(color))
    p.end()
    return QIcon(pm)


class SpinIconButton(QPushButton):
    """Circular dark-mode icon button with hover glow, 360-deg spin animation, and feedback."""

    def __init__(self, kind: str = "reset", feedback_text: str = "Reset!", parent=None, size: int = 32):
        super().__init__(parent)
        self.kind = kind  # "reset" or "refresh"
        self.feedback_text = feedback_text
        self._angle = 0.0
        self._flash = 0.0
        self._hovered = False
        self._fg = QColor("#F4F6FA")
        self._muted = QColor("#8E97AA")
        self._bg = QColor("#1E222B")
        self._border = QColor("#272C37")
        self._accent = QColor("#22d3ee")

        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setFlat(True)

        self._spin_anim = QPropertyAnimation(self, b"rotationAngle", self)
        self._spin_anim.setDuration(420)
        self._spin_anim.setEasingCurve(QEasingCurve.OutCubic)

        self._flash_anim = QPropertyAnimation(self, b"flashOpacity", self)
        self._flash_anim.setDuration(650)
        self._flash_anim.setEasingCurve(QEasingCurve.OutQuad)

        self.clicked.connect(self.trigger_animation)

    def set_palette_tokens(self, tokens: dict[str, str]) -> None:
        self._fg = QColor(tokens.get("text", "#F4F6FA"))
        self._muted = QColor(tokens.get("muted", "#8E97AA"))
        self._bg = QColor(tokens.get("panel2", "#1E222B"))
        self._border = QColor(tokens.get("border", "#272C37"))
        self._accent = QColor(tokens.get("accent", "#22d3ee"))
        self.update()

    def _get_angle(self) -> float:
        return self._angle

    def _set_angle(self, val: float) -> None:
        self._angle = val
        self.update()

    rotationAngle = Property(float, _get_angle, _set_angle)

    def _get_flash(self) -> float:
        return self._flash

    def _set_flash(self, val: float) -> None:
        self._flash = val
        self.update()

    flashOpacity = Property(float, _get_flash, _set_flash)

    def trigger_animation(self) -> None:
        self._spin_anim.stop()
        if self.kind == "reset":
            self._spin_anim.setStartValue(0.0)
            self._spin_anim.setEndValue(-360.0)
        else:
            self._spin_anim.setStartValue(0.0)
            self._spin_anim.setEndValue(360.0)
        self._spin_anim.start()

        self._flash_anim.stop()
        self._flash_anim.setStartValue(1.0)
        self._flash_anim.setEndValue(0.0)
        self._flash_anim.start()

        if self.feedback_text and self.isVisible():
            pos = self.mapToGlobal(self.rect().topLeft())
            QToolTip.showText(pos, self.feedback_text, self, self.rect(), 1100)
            QTimer.singleShot(1100, QToolTip.hideText)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0

        # Circular dark-mode surface + subtle accent hover/flash glow
        bg = QColor(self._bg)
        border = QColor(self._accent if (self._hovered or self._flash > 0.05) else self._border)
        if self._hovered:
            bg = bg.lighter(118)

        if self._flash > 0.01 or self._hovered:
            glow = QColor(self._accent)
            glow.setAlpha(int(round(max(45 if self._hovered else 0, 120 * self._flash))))
            p.setPen(QPen(glow, 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRectF(1.2, 1.2, w - 2.4, h - 2.4))

        p.setPen(QPen(border, 1.2))
        p.setBrush(bg)
        p.drawEllipse(QRectF(2.0, 2.0, w - 4.0, h - 4.0))

        icon_color = QColor(
            self._accent if (self._flash > 0.25 or self._hovered)
            else (self._muted if self.kind == "reset" else self._fg)
        )
        p.save()
        p.translate(cx, cy)
        p.rotate(self._angle)
        radius = min(w, h) * 0.27
        if self.kind == "reset":
            _draw_reset_vector(p, 0.0, 0.0, radius, icon_color)
        else:
            _draw_refresh_vector(p, 0.0, 0.0, radius, icon_color)
        p.restore()
        p.end()
