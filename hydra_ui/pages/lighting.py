"""Lighting Settings page: modes, parameters, colour and host extras."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QButtonGroup,
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import profiles
from hydra_ui.dialogs import music_permission
from hydra_ui.extras import AudioReactive, ScreenSampler
from hydra_ui.widgets.color_wheel import ColorWheel
from hydra_ui.widgets.keyboard import KeyboardWidget

MODES: list[tuple[str, str]] = [
    ("off", "Off"),
    ("solid", "Solid"),
    ("breathing", "Breathing"),
    ("spectrum", "Spectrum"),
    ("rainbow", "Rainbow"),
    ("rainbow_wave", "Rainbow Wave"),
    ("pulse", "Pulse"),
    ("per_key", "Per-Key"),
    ("screen", "Screen Sync"),
    ("music", "Music Sync"),
]

PRESETS = [
    ("Red", "#ff3b30"),
    ("Orange", "#ff9500"),
    ("Yellow", "#ffd60a"),
    ("Green", "#34c759"),
    ("Cyan", "#22d3ee"),
    ("Blue", "#2f6bff"),
    ("Magenta", "#d946ef"),
    ("Black", "#000000"),
]


def _hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setObjectName("Divider")
    line.setStyleSheet("color: #3A3A40;")
    return line


class LightingPage(QWidget):
    startRequested = Signal()
    stopRequested = Signal()
    stockRequested = Signal()

    def __init__(self, state: core.LightingState, engine: core.EffectEngine, parent=None):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self.screen = ScreenSampler()
        self.audio: AudioReactive | None = None
        self._undo: list[dict[int, str]] = []
        self._syncing = False
        self._palette_tokens: dict[str, str] = {}
        self._streaming = False

        self._build_ui()
        self.apply_state_to_ui()
        self._meter_timer = QTimer(self)
        self._meter_timer.setInterval(100)
        self._meter_timer.timeout.connect(self._update_meters)
        self._meter_timer.start()
        self._update_extras_status()

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        content = QWidget()
        scroll.setWidget(content)
        root = QVBoxLayout(content)
        root.setContentsMargins(2, 2, 10, 2)
        root.setSpacing(9)

        self.keyboard = KeyboardWidget(self.state, self.engine)
        self.keyboard.setMinimumHeight(215)
        self.keyboard.setMaximumHeight(290)
        self.keyboard.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.keyboard.keyClicked.connect(self._on_key_clicked)
        root.addWidget(self.keyboard, 2)

        panel = QFrame()
        panel.setObjectName("Card")
        panel_layout = QHBoxLayout(panel)
        panel_layout.setContentsMargins(14, 12, 14, 12)
        panel_layout.setSpacing(20)

        panel_layout.addWidget(self._build_modes(), 38)
        panel_layout.addWidget(self._build_parameters(), 27)
        panel_layout.addWidget(self._build_colour(), 35)
        root.addWidget(panel, 0)

        root.addWidget(self._build_sleep_card(), 0)
        root.addWidget(self._build_extras(), 0)
        root.addStretch(1)

        # Keep Start/Stop outside the scroll area so they are always reachable.
        outer.addLayout(self._build_controls())

    def _build_modes(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        title = QLabel("Backlight lamp")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(5)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QPushButton] = {}
        for i, (key, label) in enumerate(MODES):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("role", "mode")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(27)
            btn.clicked.connect(lambda _checked=False, k=key: self.select_effect(k))
            self.mode_group.addButton(btn)
            self.mode_buttons[key] = btn
            grid.addWidget(btn, i // 3, i % 3)
        lay.addLayout(grid)
        lay.addStretch(1)
        return box

    def _build_parameters(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        title = QLabel("Parameters")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        self.bright_value = QLabel("100%")
        self.bright_value.setObjectName("Mono")
        self.bright_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addLayout(self._slider_row("Brightness", self.bright_value))
        self.bright = QSlider(Qt.Horizontal)
        self.bright.setRange(0, 100)
        self.bright.valueChanged.connect(self._on_brightness)
        lay.addWidget(self.bright)

        self.speed_value = QLabel("50%")
        self.speed_value.setObjectName("Mono")
        self.speed_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addLayout(self._slider_row("Speed", self.speed_value))
        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(0, 100)
        self.speed.valueChanged.connect(self._on_speed)
        lay.addWidget(self.speed)

        colour_row = QHBoxLayout()
        colour_row.setContentsMargins(0, 8, 0, 0)
        colour_row.addWidget(QLabel("Colour"))
        colour_row.addStretch(1)
        self.swatch = QPushButton()
        self.swatch.setProperty("role", "swatch")
        self.swatch.setFixedSize(64, 26)
        self.swatch.setCursor(Qt.PointingHandCursor)
        self.swatch.clicked.connect(self._pick_colour)
        colour_row.addWidget(self.swatch)
        lay.addLayout(colour_row)
        lay.addStretch(1)
        return box

    def _slider_row(self, text: str, value_label: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 8, 0, 0)
        row.addWidget(QLabel(text))
        row.addStretch(1)
        row.addWidget(value_label)
        return row

    def _build_colour(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        title = QLabel("Custom colour")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        self.wheel = ColorWheel()
        self.wheel.setMinimumHeight(120)
        self.wheel.setMaximumHeight(160)
        self.wheel.colorChanged.connect(self._on_wheel)
        lay.addWidget(self.wheel, 1)

        presets = QHBoxLayout()
        presets.setSpacing(6)
        for name, value in PRESETS:
            btn = QPushButton()
            btn.setProperty("role", "swatch")
            btn.setFixedSize(23, 23)
            btn.setToolTip(name)
            btn.setCursor(Qt.PointingHandCursor)
            edge = "#66666f" if value == "#000000" else "#3A3A40"
            btn.setStyleSheet(
                f"background:{value}; border:1px solid {edge}; border-radius:6px;"
            )
            btn.clicked.connect(lambda _c=False, v=value: self.set_colour(QColor(v), "preset"))
            presets.addWidget(btn)
        presets.addStretch(1)
        lay.addLayout(presets)

        rgb = QHBoxLayout()
        rgb.setSpacing(5)
        self.rgb_spins: list[QSpinBox] = []
        for label in ("R", "G", "B"):
            rgb.addWidget(QLabel(label))
            spin = QSpinBox()
            spin.setRange(0, 255)
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
            spin.setFixedWidth(62)
            spin.valueChanged.connect(self._on_rgb)
            self.rgb_spins.append(spin)
            rgb.addWidget(spin)
        rgb.addStretch(1)
        lay.addLayout(rgb)
        return box

    def _build_sleep_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = QLabel("Backlight sleep")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addWidget(QLabel("Idle timeout"))
        self.sleep_combo = QComboBox()
        self.sleep_combo.addItem("Firmware default — not adjustable")
        self.sleep_combo.setEnabled(False)
        self.sleep_combo.setFixedWidth(240)
        self.sleep_combo.setToolTip(
            "The Hydra 10 has no software-accessible sleep timer. "
            "Fn + X turns lighting off; Fn + \\ turns it on and cycles modes."
        )
        head.addWidget(self.sleep_combo)
        head.addStretch(1)
        badge = QLabel("Firmware-controlled")
        badge.setObjectName("Faint")
        head.addWidget(badge)
        lay.addLayout(head)

        note = QLabel(
            "The board turns its lighting off after a period with no key presses. "
            "The timer lives in the keyboard firmware: continuous lighting frames "
            "did not reset it in testing, so this app cannot extend it. Press any "
            "key to wake the board."
        )
        note.setObjectName("Faint")
        note.setWordWrap(True)
        lay.addWidget(note)
        return card

    def _build_extras(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)

        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.subtabs = QButtonGroup(self)
        self.subtabs.setExclusive(True)
        for i, label in enumerate(("Per-Key", "Screen Sync", "Music Sync")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("role", "subtab")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, idx=i: self._set_subtab(idx))
            self.subtabs.addButton(btn)
            tabs.addWidget(btn)
            if i == 0:
                btn.setChecked(True)
        tabs.addStretch(1)
        self.extra_hint = QLabel("")
        self.extra_hint.setObjectName("Faint")
        tabs.addWidget(self.extra_hint)
        lay.addLayout(tabs)

        self.extra_stack = QStackedWidget()
        self.extra_stack.setMinimumHeight(62)
        self.extra_stack.setMaximumHeight(82)
        self.extra_stack.addWidget(self._build_per_key())
        self.extra_stack.addWidget(self._build_screen())
        self.extra_stack.addWidget(self._build_music())
        lay.addWidget(self.extra_stack)
        return card

    def _build_per_key(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(8)

        text = QLabel(
            "Click a key on the board above to paint it. "
            "Unmapped matrix slots are kept black automatically."
        )
        text.setObjectName("Muted")
        text.setWordWrap(True)
        lay.addWidget(text, 1)

        self.paint_count = QLabel("0 keys")
        self.paint_count.setObjectName("Mono")
        lay.addWidget(self.paint_count)

        self.paint_hint_swatch = QPushButton()
        self.paint_hint_swatch.setProperty("role", "swatch")
        self.paint_hint_swatch.setFixedSize(26, 22)
        self.paint_hint_swatch.setEnabled(False)
        lay.addWidget(self.paint_hint_swatch)

        for label, slot in (
            ("Paint all", self._paint_all),
            ("Undo", self._undo_paint),
            ("Clear", self._clear_paint),
        ):
            btn = QPushButton(label)
            if label == "Paint all":
                btn.setProperty("role", "primary")
            btn.clicked.connect(slot)
            lay.addWidget(btn)
        return box

    def _build_screen(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(10)

        text = QLabel(
            "Samples your primary display into 68 key colours on this PC. "
            "It reads the screen locally, never stores or uploads it, and is "
            "limited to roughly 8–10 FPS over the 2.4 GHz receiver."
        )
        text.setObjectName("Muted")
        text.setWordWrap(True)
        lay.addWidget(text, 1)

        self.screen_status = QLabel("")
        self.screen_status.setObjectName("Mono")
        lay.addWidget(self.screen_status)

        self.screen_btn = QPushButton("Use Screen Sync")
        self.screen_btn.setProperty("role", "ghost")
        self.screen_btn.clicked.connect(lambda: self.select_effect("screen"))
        lay.addWidget(self.screen_btn)
        return box

    def _build_music(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 2, 0, 0)
        lay.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(2)
        text = QLabel(
            "Captures system audio (loopback) on this PC and maps bass / mid / "
            "treble to colour. Audio is analysed locally and never stored."
        )
        text.setObjectName("Muted")
        text.setWordWrap(True)
        left.addWidget(text)
        self.audio_device = QLabel("Audio not enabled")
        self.audio_device.setObjectName("Faint")
        left.addWidget(self.audio_device)
        lay.addLayout(left, 1)

        meters = QGridLayout()
        meters.setHorizontalSpacing(6)
        meters.setVerticalSpacing(2)
        self.meter_bars: dict[str, QProgressBar] = {}
        for row, key in enumerate(("level", "bass", "mid", "treble")):
            lbl = QLabel(key.capitalize())
            lbl.setObjectName("Faint")
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setFixedWidth(92)
            self.meter_bars[key] = bar
            meters.addWidget(lbl, row, 0)
            meters.addWidget(bar, row, 1)
        lay.addLayout(meters)

        self.music_btn = QPushButton("Enable audio")
        self.music_btn.setProperty("role", "ghost")
        self.music_btn.clicked.connect(self._toggle_music)
        lay.addWidget(self.music_btn)
        return box

    def _build_controls(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setContentsMargins(2, 4, 10, 2)
        bar.setSpacing(8)

        self.start_btn = QPushButton("Start software control")
        self.start_btn.setProperty("role", "primary")
        self.start_btn.setMinimumHeight(40)
        self.start_btn.clicked.connect(self.startRequested)
        bar.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setMinimumHeight(40)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stopRequested)
        bar.addWidget(self.stop_btn)

        self.stock_btn = QPushButton("Return to stock lighting")
        self.stock_btn.setMinimumHeight(40)
        self.stock_btn.clicked.connect(self.stockRequested)
        bar.addWidget(self.stock_btn)

        self.page_status = QLabel("Preview only · nothing is sent until you start")
        self.page_status.setObjectName("Faint")
        bar.addStretch(1)
        bar.addWidget(self.page_status)
        return bar

    # ------------------------------------------------------------------
    # Colour / sliders
    # ------------------------------------------------------------------
    def _on_brightness(self, value: int):
        self.state.brightness = value
        self.bright_value.setText(f"{value}%")

    def _on_speed(self, value: int):
        self.state.speed = value
        self.speed_value.setText(f"{value}%")

    def _pick_colour(self):
        colour = QColorDialog.getColor(QColor(self.state.color), self, "Base colour")
        if colour.isValid():
            self.set_colour(colour, "picker")

    def _on_wheel(self, colour: QColor):
        self.set_colour(colour, "wheel")

    def _on_rgb(self, _value=None):
        if self._syncing:
            return
        r, g, b = (s.value() for s in self.rgb_spins)
        self.set_colour(QColor(r, g, b), "rgb")

    def set_colour(self, colour: QColor, source: str = ""):
        if not colour.isValid():
            return
        value = colour.name()
        self.state.color = value
        self._syncing = True
        if source != "wheel":
            self.wheel.set_color(colour)
        for spin, part in zip(self.rgb_spins, (colour.red(), colour.green(), colour.blue())):
            spin.setValue(part)
        self._syncing = False
        self.swatch.setStyleSheet(
            f"background:{value}; border:1px solid {self._border()}; border-radius:6px;"
        )
        self.paint_hint_swatch.setStyleSheet(
            f"background:{value}; border:1px solid {self._border()}; border-radius:6px;"
        )

    def _border(self) -> str:
        return self._palette_tokens.get("border", "#3A3A40")

    # ------------------------------------------------------------------
    # Modes / extras
    # ------------------------------------------------------------------
    def _set_subtab(self, index: int):
        self.extra_stack.setCurrentIndex(index)
        buttons = self.subtabs.buttons()
        for i, btn in enumerate(buttons):
            btn.setChecked(i == index)
        hints = (
            "Click a key to paint it",
            "Host-side sampling · local only",
            "Host-side loopback · local only",
        )
        self.extra_hint.setText(hints[index])

    def select_effect(self, key: str) -> bool:
        if key == "screen":
            if not ScreenSampler.available():
                QMessageBox.warning(
                    self, "Screen sync unavailable",
                    "Pillow is not installed.\n\npip install Pillow",
                )
                self._check_mode(self.state.effect)
                return False
            self._set_subtab(1)
        if key == "music":
            if not self.enable_audio():
                self._check_mode(self.state.effect)
                return False
            self._set_subtab(2)
        elif self.audio is not None:
            self.stop_audio()
        if key == "per_key":
            self._seed_per_key()
            self._set_subtab(0)

        self.state.effect = key
        self._check_mode(key)
        self._update_extras_status()
        self.keyboard.refresh_now()
        return True

    def _check_mode(self, key: str):
        btn = self.mode_buttons.get(key)
        if btn is not None:
            btn.setChecked(True)

    def _seed_per_key(self):
        if self.state.per_key:
            return
        for key in core.KEYS:
            rgb = self.keyboard._colors[key.led]
            self.state.per_key[key.led] = core.rgb_to_hex(rgb)

    def enable_audio(self) -> bool:
        if self.audio and self.audio.running:
            return True
        if not AudioReactive.available():
            QMessageBox.warning(
                self, "Music-reactive unavailable",
                "Install numpy and soundcard:\n\npip install numpy soundcard",
            )
            return False
        if not music_permission(self):
            return False
        try:
            audio = AudioReactive(self.state)
            audio.start()
            self.audio = audio
            self.audio_device.setText(f"Loopback: {audio.device_name}")
            self.music_btn.setText("Audio enabled")
            return True
        except Exception as exc:
            QMessageBox.warning(self, "Audio unavailable", str(exc))
            return False

    def stop_audio(self):
        if self.audio is not None:
            self.audio.stop()
            self.audio = None
            self.music_btn.setText("Enable audio")
            self.audio_device.setText("Audio not enabled")

    def _toggle_music(self):
        if self.audio and self.audio.running:
            self.stop_audio()
            if self.state.effect == "music":
                self.select_effect("solid")
        else:
            if self.enable_audio():
                self.select_effect("music")

    def _update_meters(self):
        if not hasattr(self, "meter_bars"):
            return
        for key, bar in self.meter_bars.items():
            bar.setValue(int(max(0.0, min(1.0, getattr(self.state, key))) * 100))

    def _update_extras_status(self):
        if not hasattr(self, "screen_status"):
            return
        self.screen_status.setText("Available" if ScreenSampler.available() else "Pillow missing")
        self.screen_btn.setEnabled(ScreenSampler.available())
        if self.audio and self.audio.running:
            self.music_btn.setText("Audio enabled")
        else:
            self.music_btn.setText("Enable audio")
        self.paint_count.setText(f"{len(self.state.per_key)} keys")
        self.paint_hint_swatch.setStyleSheet(
            f"background:{self.state.color}; border:1px solid {self._border()}; border-radius:6px;"
        )

    # ------------------------------------------------------------------
    # Per-key
    # ------------------------------------------------------------------
    def _on_key_clicked(self, led: int):
        on_per_key = self.extra_stack.currentIndex() == 0 or self.state.effect == "per_key"
        if not on_per_key or led not in core.KEY_LED_SET:
            return
        current = self.state.per_key.get(led, self.state.color)
        colour = QColorDialog.getColor(QColor(current), self, f"Colour for LED 0x{led:02X}")
        if not colour.isValid():
            return
        self._push_undo()
        if self.state.effect != "per_key":
            self.select_effect("per_key")
        self.state.per_key[led] = colour.name()
        self._update_extras_status()
        self.keyboard.refresh_now()

    def _push_undo(self):
        self._undo.append(dict(self.state.per_key))
        if len(self._undo) > 20:
            self._undo.pop(0)

    def _paint_all(self):
        self._push_undo()
        if self.state.effect != "per_key":
            self.select_effect("per_key")
        for key in core.KEYS:
            self.state.per_key[key.led] = self.state.color
        self._update_extras_status()
        self.keyboard.refresh_now()

    def _undo_paint(self):
        if not self._undo:
            return
        self.state.per_key = self._undo.pop()
        self._update_extras_status()
        self.keyboard.refresh_now()

    def _clear_paint(self):
        self._push_undo()
        self.state.per_key = {}
        self._update_extras_status()
        self.keyboard.refresh_now()

    # ------------------------------------------------------------------
    # State / theme / lifecycle
    # ------------------------------------------------------------------
    def apply_state_to_ui(self):
        self._syncing = True
        self.bright.setValue(self.state.brightness)
        self.speed.setValue(self.state.speed)
        self.bright_value.setText(f"{self.state.brightness}%")
        self.speed_value.setText(f"{self.state.speed}%")
        colour = QColor(self.state.color)
        self.wheel.set_color(colour)
        for spin, part in zip(self.rgb_spins, (colour.red(), colour.green(), colour.blue())):
            spin.setValue(part)
        self._syncing = False
        self.swatch.setStyleSheet(
            f"background:{self.state.color}; border:1px solid {self._border()}; border-radius:6px;"
        )
        self._check_mode(self.state.effect)
        if self.state.effect == "per_key":
            self._set_subtab(0)
        elif self.state.effect == "screen":
            self._set_subtab(1)
        elif self.state.effect == "music":
            self._set_subtab(2)
        self._update_extras_status()
        self.keyboard.refresh_now()

    def apply_palette(self, tokens: dict[str, str]):
        self._palette_tokens = tokens
        self.keyboard.set_palette(tokens)
        self.swatch.setStyleSheet(
            f"background:{self.state.color}; border:1px solid {tokens['border']}; border-radius:6px;"
        )
        self.paint_hint_swatch.setStyleSheet(
            f"background:{self.state.color}; border:1px solid {tokens['border']}; border-radius:6px;"
        )

    def set_streaming(self, streaming: bool):
        self._streaming = streaming
        self.start_btn.setEnabled(not streaming)
        self.stop_btn.setEnabled(streaming)
        self.page_status.setText(
            "Streaming · command 0x88" if streaming
            else "Preview only · nothing is sent until you start"
        )

    def set_page_status(self, text: str):
        self.page_status.setText(text)

    def shutdown(self):
        self.stop_audio()
