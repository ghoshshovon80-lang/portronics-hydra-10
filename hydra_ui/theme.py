"""Premium matte-dark theme engine with dynamic RGB accent synchronization."""

from __future__ import annotations

from string import Template

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

BASE_PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0F1115",
        "sidebar": "#12151B",
        "panel": "#171A21",
        "panel2": "#1E222B",
        "border": "#272C37",
        "text": "#F4F6FA",
        "muted": "#8E97AA",
        "ok": "#34D399",
        "warn": "#F59E0B",
        "danger": "#F87171",
        "input": "#12151B",
        "hover": "#242936",
        "shadow": "#000000",
    },
    "light": {
        "bg": "#F4F6FA",
        "sidebar": "#EAEFF7",
        "panel": "#FFFFFF",
        "panel2": "#F8FAFC",
        "border": "#DCE2EC",
        "text": "#111827",
        "muted": "#64748B",
        "ok": "#16A34A",
        "warn": "#D97706",
        "danger": "#DC2626",
        "input": "#FFFFFF",
        "hover": "#E8EEF7",
        "shadow": "#94A3B8",
    },
}


def _mix_hex(a_hex: str, b_hex: str, t: float) -> str:
    a = QColor(a_hex)
    b = QColor(b_hex)
    r = int(round(a.red() + (b.red() - a.red()) * t))
    g = int(round(a.green() + (b.green() - a.green()) * t))
    bl = int(round(a.blue() + (b.blue() - a.blue()) * t))
    return QColor(r, g, bl).name()


def _sanitize_accent(hex_color: str, fallback: str = "#22d3ee") -> QColor:
    c = QColor(hex_color)
    if not c.isValid():
        return QColor(fallback)
    h, s, v, _ = c.getHsv()
    # Prevent pitch-black / ultra-dark colors from breaking UI button contrast
    if v < 95:
        if s < 25:
            return QColor(fallback)
        c = QColor.fromHsv(max(0, h), max(80, s), 195)
    return c


def palette(name: str = "dark", accent_hex: str = "#22d3ee") -> dict[str, str]:
    base = dict(BASE_PALETTES.get(name, BASE_PALETTES["dark"]))
    ac = _sanitize_accent(accent_hex)
    accent = ac.name()
    lum = (0.2126 * ac.red() + 0.7152 * ac.green() + 0.0722 * ac.blue()) / 255.0
    accent_text = "#0B0E14" if lum > 0.56 else "#FFFFFF"
    accent_soft = _mix_hex(accent, "#FFFFFF" if name == "dark" else "#000000", 0.22)
    selection = _mix_hex(base["panel2"], accent, 0.22 if name == "dark" else 0.16)
    base.update(
        {
            "accent": accent,
            "accent_soft": accent_soft,
            "accent_text": accent_text,
            "selection": selection,
            "glow": accent,
        }
    )
    return base


_QSS = Template(
    """
* {
    font-family: "Segoe UI Variable", "Segoe UI", "Inter", sans-serif;
    outline: none;
}
QWidget {
    background: $bg;
    color: $text;
    font-size: 12px;
}
QMainWindow, QDialog { background: $bg; }
QLabel { background: transparent; }

#Sidebar {
    background: $sidebar;
    border-right: 1px solid $border;
}
#TopBar {
    background: $bg;
    border-bottom: 1px solid $border;
}
#StatusStrip {
    background: $sidebar;
    border-top: 1px solid $border;
}
#Card {
    background: $panel;
    border: 1px solid $border;
    border-radius: 12px;
}
#HeroCard {
    background: $panel;
    border: 1px solid $border;
    border-radius: 14px;
}
#SubCard {
    background: $panel2;
    border: 1px solid $border;
    border-radius: 10px;
}
#Card QLabel, #HeroCard QLabel, #SubCard QLabel { background: transparent; }

#Muted { color: $muted; }
#Faint { color: $muted; font-size: 11px; }
#SectionTitle { font-size: 13px; font-weight: 700; letter-spacing: 0.2px; }
#PageTitle { font-size: 20px; font-weight: 700; letter-spacing: -0.2px; }
#DeviceName { font-size: 14px; font-weight: 700; }
#KpiValue { font-size: 18px; font-weight: 700; color: $text; }
#Mono { font-family: "Cascadia Mono", "Consolas", monospace; font-size: 11px; color: $muted; }

#Banner {
    background: $panel;
    border: 1px solid $warn;
    border-radius: 10px;
}
#BannerDanger {
    background: $panel;
    border: 1px solid $danger;
    border-radius: 10px;
}

#BadgeConnected {
    background: rgba(52, 211, 153, 0.12);
    color: $ok;
    border: 1px solid rgba(52, 211, 153, 0.40);
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
#BadgeDisconnected {
    background: rgba(248, 113, 113, 0.12);
    color: $danger;
    border: 1px solid rgba(248, 113, 113, 0.40);
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
#BadgeNeutral {
    background: $panel2;
    color: $muted;
    border: 1px solid $border;
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}

QPushButton {
    background: $panel2;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 7px 13px;
    font-weight: 500;
}
QPushButton:hover { background: $hover; border-color: $muted; }
QPushButton:pressed { background: $selection; }
QPushButton:disabled { color: $muted; background: $panel; border-color: $border; }

QPushButton[role="primary"] {
    background: $accent;
    color: $accent_text;
    border: 1px solid $accent;
    font-weight: 700;
    padding: 8px 16px;
}
QPushButton[role="primary"]:hover { background: $accent_soft; border-color: $accent_soft; }
QPushButton[role="primary"]:disabled { background: $panel2; color: $muted; border-color: $border; }

QPushButton[role="danger"] {
    background: transparent;
    color: $danger;
    border: 1px solid $danger;
    font-weight: 600;
}
QPushButton[role="danger"]:hover { background: $panel2; }

QPushButton[role="ghost"] {
    background: transparent;
    border: 1px solid $border;
}
QPushButton[role="ghost"]:hover { background: $hover; }

QPushButton[role="nav"] {
    text-align: left;
    background: transparent;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 8px;
    padding: 9px 12px;
    color: $muted;
    font-weight: 600;
    font-size: 12px;
}
QPushButton[role="nav"]:hover {
    background: $hover;
    color: $text;
}
QPushButton[role="nav"]:checked {
    background: $selection;
    color: $text;
    border-color: $border;
    border-left: 3px solid $accent;
}

QPushButton[role="pill"] {
    background: $panel2;
    color: $muted;
    border: 1px solid $border;
    border-radius: 15px;
    padding: 6px 14px;
    font-weight: 600;
}
QPushButton[role="pill"]:hover { background: $hover; color: $text; }
QPushButton[role="pill"]:checked {
    background: $accent;
    color: $accent_text;
    border-color: $accent;
}

QPushButton[role="subtab"] {
    background: transparent;
    color: $muted;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 12px;
    font-weight: 600;
    font-size: 11px;
}
QPushButton[role="subtab"]:hover { background: $hover; color: $text; }
QPushButton[role="subtab"]:checked { background: $selection; color: $text; border-color: $accent; }

QPushButton[role="mode"] {
    text-align: left;
    background: $panel2;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 8px 11px;
    font-size: 11px;
    font-weight: 600;
}
QPushButton[role="mode"]:hover { background: $hover; border-color: $muted; }
QPushButton[role="mode"]:checked {
    background: $selection;
    color: $text;
    border: 1px solid $accent;
}

QPushButton[role="swatch"] {
    border: 1px solid $border;
    border-radius: 6px;
    padding: 0;
}
QPushButton[role="swatch"]:hover { border-color: $text; }

QPushButton[role="icon"] {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px;
    font-size: 15px;
}
QPushButton[role="icon"]:hover { background: $hover; border-color: $border; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 6px 9px;
    selection-background-color: $accent;
    selection-color: $accent_text;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border-color: $accent;
}
QSpinBox, QDoubleSpinBox { padding-right: 14px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: $panel;
    border: 1px solid $border;
    selection-background-color: $accent;
    selection-color: $accent_text;
    padding: 4px;
}

QCheckBox { background: transparent; spacing: 8px; }
QCheckBox::indicator {
    width: 16px; height: 16px;
    border: 1px solid $border;
    border-radius: 4px;
    background: $input;
}
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }

QSlider::groove:horizontal {
    height: 5px;
    background: $border;
    border-radius: 2px;
}
QSlider::sub-page:horizontal { background: $accent; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 15px;
    height: 15px;
    margin: -5px 0;
    border-radius: 7px;
    background: $text;
    border: 2px solid $accent;
}
QSlider::handle:horizontal:hover { background: $accent_soft; }

QListWidget, QTableWidget {
    background: $input;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 4px;
    gridline-color: $border;
}
QListWidget::item { padding: 8px 10px; border-radius: 6px; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $selection; color: $text; border-left: 2px solid $accent; }
QHeaderView::section {
    background: $panel2;
    color: $muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px 8px;
    font-weight: 600;
}

QMenu {
    background: $panel;
    border: 1px solid $border;
    border-radius: 9px;
    padding: 5px;
}
QMenu::item { padding: 6px 22px 6px 12px; border-radius: 6px; }
QMenu::item:selected { background: $accent; color: $accent_text; }

QProgressBar {
    background: $input;
    border: 1px solid $border;
    border-radius: 5px;
    height: 9px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk { background: $accent; border-radius: 4px; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; min-height: 24px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; min-width: 24px; border-radius: 4px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }

QToolTip {
    background: $panel;
    color: $text;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 5px 8px;
}
"""
)


def stylesheet(name: str = "dark", accent_hex: str = "#22d3ee") -> str:
    return _QSS.substitute(palette(name, accent_hex))


def apply_theme(app: QApplication, name: str = "dark", accent_hex: str = "#22d3ee") -> dict[str, str]:
    """Apply the stylesheet and matching Qt palette. Returns the token dict."""
    p = palette(name, accent_hex)
    app.setStyleSheet(_QSS.substitute(p))

    qp = QPalette()
    qp.setColor(QPalette.Window, QColor(p["bg"]))
    qp.setColor(QPalette.WindowText, QColor(p["text"]))
    qp.setColor(QPalette.Base, QColor(p["input"]))
    qp.setColor(QPalette.AlternateBase, QColor(p["panel"]))
    qp.setColor(QPalette.Text, QColor(p["text"]))
    qp.setColor(QPalette.Button, QColor(p["panel2"]))
    qp.setColor(QPalette.ButtonText, QColor(p["text"]))
    qp.setColor(QPalette.Highlight, QColor(p["accent"]))
    qp.setColor(QPalette.HighlightedText, QColor(p["accent_text"]))
    qp.setColor(QPalette.ToolTipBase, QColor(p["panel"]))
    qp.setColor(QPalette.ToolTipText, QColor(p["text"]))
    qp.setColor(QPalette.PlaceholderText, QColor(p["muted"]))
    app.setPalette(qp)
    return p


def app_font() -> QFont:
    font = QFont("Segoe UI Variable", 9)
    font.setStyleStrategy(QFont.PreferAntialias)
    return font
