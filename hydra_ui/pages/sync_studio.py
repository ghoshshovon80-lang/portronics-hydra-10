"""Sync Studio page: Screen Sync (Ambilight) & Music Sync (WASAPI Audio Visualizer)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui.extras import SCREEN_ZONES, AudioReactive, ScreenSampler
from hydra_ui.widgets.icons import SpinIconButton
from hydra_ui.widgets.keyboard import KeyboardWidget

MUSIC_PALETTE_OPTIONS = (
    ("rainbow", "Full Rainbow Spectrum"),
    ("fire", "Bass Fire / Lava"),
    ("cyberpunk", "Cyberpunk / Synthwave"),
    ("aurora", "Ocean Aurora"),
    ("sunset", "Sunset Glow"),
    ("matrix", "Emerald Matrix / Toxic"),
    ("freq_split", "RGB Frequency Split (Bass·Mid·Treble)"),
    ("mono", "Monochrome Beat Pulse"),
    ("custom", "Custom Multi-Stop Picker"),
    ("base", "Sync with Active Base Color"),
)


class SyncStudioPage(QWidget):
    activateScreenRequested = Signal()
    toggleMusicRequested = Signal()
    refreshScreenRequested = Signal()
    refreshMusicRequested = Signal()
    screenConfigChanged = Signal(str, int, float, float)     # zone, fps, sat, smooth
    musicConfigChanged = Signal(float, float, float, str)  # sens, smooth, floor, palette
    musicCustomColorsChanged = Signal(list)                # [primary, secondary, peak]

    def __init__(
        self,
        state: core.LightingState,
        engine: core.EffectEngine,
        screen: ScreenSampler,
        parent=None,
    ):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self.screen = screen
        self._syncing = False
        self._tokens: dict[str, str] = {}
        self._custom_colors: list[str] = list(state.music_custom_colors)
        self._build_ui()

        self._meter_timer = QTimer(self)
        self._meter_timer.setInterval(33)
        self._meter_timer.timeout.connect(self._update_meters)
        self._meter_timer.start()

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
        root.setContentsMargins(2, 2, 10, 6)
        root.setSpacing(12)

        # Header
        head = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(1)
        title = QLabel("Sync Studio")
        title.setObjectName("PageTitle")
        sub = QLabel("Local, zero-upload Ambilight Screen Sync & Always-Wake WASAPI Music Visualizer")
        sub.setObjectName("Muted")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head.addLayout(tbox)
        head.addStretch(1)
        root.addLayout(head)

        # Live preview
        kb_card = QFrame()
        kb_card.setObjectName("HeroCard")
        kb_lay = QVBoxLayout(kb_card)
        kb_lay.setContentsMargins(12, 10, 12, 10)
        self.keyboard = KeyboardWidget(self.state, self.engine, interactive=False)
        self.keyboard.setMinimumHeight(180)
        self.keyboard.setMaximumHeight(225)
        kb_lay.addWidget(self.keyboard)
        root.addWidget(kb_card)

        cols = QHBoxLayout()
        cols.setSpacing(12)
        cols.addWidget(self._build_screen_card(), 1)
        cols.addWidget(self._build_music_card(), 1)
        root.addLayout(cols)
        root.addStretch(1)

    def _build_screen_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("Screen Sync (Ambilight)")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.screen_badge = QLabel("Win32 GDI Ready" if ScreenSampler.available() else "Unavailable")
        self.screen_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.screen_badge)

        self.screen_reset_btn = SpinIconButton(kind="reset", feedback_text="Reset!", size=30)
        self.screen_reset_btn.setToolTip("Reset Screen Sync settings to defaults")
        self.screen_reset_btn.clicked.connect(self.reset_screen_defaults)
        head.addWidget(self.screen_reset_btn)
        lay.addLayout(head)

        desc = QLabel(
            "Low-latency Win32 GDI StretchBlt capture extracts dominant screen colors across 68 keys locally."
        )
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        lay.addWidget(desc)

        z_row = QHBoxLayout()
        z_row.addWidget(QLabel("Capture Zone"))
        z_row.addStretch(1)
        self.zone_combo = QComboBox()
        self.zone_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.zone_combo.setMinimumContentsLength(14)
        for key, label in SCREEN_ZONES:
            self.zone_combo.addItem(label, key)
        self.zone_combo.currentIndexChanged.connect(self._emit_screen_cfg)
        z_row.addWidget(self.zone_combo, 1)
        lay.addLayout(z_row)

        self.fps_lbl = QLabel("30 FPS")
        self.fps_lbl.setObjectName("Mono")
        lay.addLayout(self._slider_head("Capture FPS Cap", self.fps_lbl))
        self.fps_slider = QSlider(Qt.Horizontal)
        self.fps_slider.setRange(5, 60)
        self.fps_slider.setValue(30)
        self.fps_slider.valueChanged.connect(self._emit_screen_cfg)
        lay.addWidget(self.fps_slider)

        self.sat_lbl = QLabel("1.25x")
        self.sat_lbl.setObjectName("Mono")
        lay.addLayout(self._slider_head("Color Saturation Boost", self.sat_lbl))
        self.sat_slider = QSlider(Qt.Horizontal)
        self.sat_slider.setRange(100, 220)
        self.sat_slider.setValue(125)
        self.sat_slider.valueChanged.connect(self._emit_screen_cfg)
        lay.addWidget(self.sat_slider)

        self.sc_smooth_lbl = QLabel("35%")
        self.sc_smooth_lbl.setObjectName("Mono")
        lay.addLayout(self._slider_head("Transition Smoothing", self.sc_smooth_lbl))
        self.sc_smooth_slider = QSlider(Qt.Horizontal)
        self.sc_smooth_slider.setRange(0, 85)
        self.sc_smooth_slider.setValue(35)
        self.sc_smooth_slider.valueChanged.connect(self._emit_screen_cfg)
        lay.addWidget(self.sc_smooth_slider)

        lay.addStretch(1)
        sc_actions = QHBoxLayout()
        sc_actions.setSpacing(10)
        self.screen_btn = QPushButton("Activate Screen Sync")
        self.screen_btn.setProperty("role", "primary")
        self.screen_btn.setMinimumHeight(38)
        self.screen_btn.setEnabled(ScreenSampler.available())
        self.screen_btn.clicked.connect(self.activateScreenRequested)
        sc_actions.addWidget(self.screen_btn, 1)

        self.screen_refresh_btn = SpinIconButton(kind="refresh", feedback_text="Refreshed!", size=38)
        self.screen_refresh_btn.setToolTip("Refresh screen capture handle & clear cache")
        self.screen_refresh_btn.clicked.connect(self.refreshScreenRequested)
        sc_actions.addWidget(self.screen_refresh_btn)
        lay.addLayout(sc_actions)
        return card

    def _build_music_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel("Music Sync (WASAPI Visualizer)")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.music_badge = QLabel("Audio Standby" if AudioReactive.available() else "Unavailable")
        self.music_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.music_badge)

        self.music_reset_btn = SpinIconButton(kind="reset", feedback_text="Reset!", size=30)
        self.music_reset_btn.setToolTip("Reset Music Sync settings to defaults")
        self.music_reset_btn.clicked.connect(self.reset_music_defaults)
        head.addWidget(self.music_reset_btn)
        lay.addLayout(head)

        self.audio_device_lbl = QLabel("Loopback: Default system output device (2048-FFT Log AGC)")
        self.audio_device_lbl.setObjectName("Faint")
        lay.addWidget(self.audio_device_lbl)

        # Live meters
        meters = QGridLayout()
        meters.setHorizontalSpacing(10)
        meters.setVerticalSpacing(4)
        self.meter_bars: dict[str, QProgressBar] = {}
        for row, key in enumerate(("level", "bass", "mid", "treble")):
            lbl = QLabel(key.capitalize())
            lbl.setObjectName("Faint")
            bar = QProgressBar()
            bar.setRange(0, 100)
            self.meter_bars[key] = bar
            meters.addWidget(lbl, row, 0)
            meters.addWidget(bar, row, 1)
        lay.addLayout(meters)

        p_row = QHBoxLayout()
        p_row.addWidget(QLabel("Color Palette"))
        p_row.addStretch(1)
        self.palette_combo = QComboBox()
        self.palette_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.palette_combo.setMinimumContentsLength(18)
        for key, label in MUSIC_PALETTE_OPTIONS:
            self.palette_combo.addItem(label, key)
        self.palette_combo.currentIndexChanged.connect(self._emit_music_cfg)
        p_row.addWidget(self.palette_combo, 1)
        lay.addLayout(p_row)

        # Custom multi-stop picker row (shown when "custom" palette is selected)
        self.custom_stops_row = QWidget()
        cs_lay = QHBoxLayout(self.custom_stops_row)
        cs_lay.setContentsMargins(0, 0, 0, 0)
        cs_lay.setSpacing(8)
        cs_lbl = QLabel("Custom Stops")
        cs_lbl.setObjectName("Muted")
        cs_lay.addWidget(cs_lbl)
        cs_lay.addStretch(1)
        self.custom_stop_btns: list[QPushButton] = []
        for idx, stop_name in enumerate(("Primary", "Secondary", "Peak")):
            lbl = QLabel(stop_name)
            lbl.setObjectName("Faint")
            cs_lay.addWidget(lbl)
            btn = QPushButton()
            btn.setProperty("role", "swatch")
            btn.setFixedSize(40, 22)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"Pick {stop_name} color stop")
            btn.clicked.connect(lambda _c=False, i=idx: self._pick_custom_stop(i))
            self.custom_stop_btns.append(btn)
            cs_lay.addWidget(btn)
        lay.addWidget(self.custom_stops_row)

        self.sens_lbl = QLabel("1.15x")
        self.sens_lbl.setObjectName("Mono")
        lay.addLayout(self._slider_head("Audio Sensitivity", self.sens_lbl))
        self.sens_slider = QSlider(Qt.Horizontal)
        self.sens_slider.setRange(40, 250)
        self.sens_slider.setValue(115)
        self.sens_slider.valueChanged.connect(self._emit_music_cfg)
        lay.addWidget(self.sens_slider)

        self.mu_smooth_lbl = QLabel("30%")
        self.mu_smooth_lbl.setObjectName("Mono")
        lay.addLayout(self._slider_head("Decay Smoothing", self.mu_smooth_lbl))
        self.mu_smooth_slider = QSlider(Qt.Horizontal)
        self.mu_smooth_slider.setRange(10, 85)
        self.mu_smooth_slider.setValue(30)
        self.mu_smooth_slider.valueChanged.connect(self._emit_music_cfg)
        lay.addWidget(self.mu_smooth_slider)

        self.floor_lbl = QLabel("16%")
        self.floor_lbl.setObjectName("Mono")
        lay.addLayout(self._slider_head("Keep-Alive Ambient Floor", self.floor_lbl))
        self.floor_slider = QSlider(Qt.Horizontal)
        self.floor_slider.setRange(10, 45)
        self.floor_slider.setValue(16)
        self.floor_slider.valueChanged.connect(self._emit_music_cfg)
        lay.addWidget(self.floor_slider)

        lay.addStretch(1)
        mu_actions = QHBoxLayout()
        mu_actions.setSpacing(10)
        self.music_btn = QPushButton("Enable && Activate Music Sync")
        self.music_btn.setProperty("role", "primary")
        self.music_btn.setMinimumHeight(38)
        self.music_btn.setEnabled(AudioReactive.available())
        self.music_btn.clicked.connect(self.toggleMusicRequested)
        mu_actions.addWidget(self.music_btn, 1)

        self.music_refresh_btn = SpinIconButton(kind="refresh", feedback_text="Refreshed!", size=38)
        self.music_refresh_btn.setToolTip("Refresh WASAPI audio loopback endpoint")
        self.music_refresh_btn.clicked.connect(self.refreshMusicRequested)
        mu_actions.addWidget(self.music_refresh_btn)
        lay.addLayout(mu_actions)
        return card

    @staticmethod
    def _slider_head(label: str, val_lbl: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        row.addStretch(1)
        row.addWidget(val_lbl)
        return row

    def _pick_custom_stop(self, idx: int):
        cur = self._custom_colors[idx] if idx < len(self._custom_colors) else "#22d3ee"
        c = QColorDialog.getColor(QColor(cur), self, "Select Custom Music Stop Color")
        if c.isValid():
            self._custom_colors[idx] = c.name()
            self._refresh_custom_swatches()
            self.musicCustomColorsChanged.emit(list(self._custom_colors))

    def _refresh_custom_swatches(self):
        border = self._tokens.get("border", "#2A2F3A")
        for idx, btn in enumerate(self.custom_stop_btns):
            col = self._custom_colors[idx] if idx < len(self._custom_colors) else "#22d3ee"
            btn.setStyleSheet(f"background:{col}; border:1px solid {border}; border-radius:6px;")

    def _emit_screen_cfg(self):
        zone = str(self.zone_combo.currentData())
        fps = self.fps_slider.value()
        sat = self.sat_slider.value() / 100.0
        smooth = self.sc_smooth_slider.value() / 100.0
        self.fps_lbl.setText(f"{fps} FPS")
        self.sat_lbl.setText(f"{sat:.2f}x")
        self.sc_smooth_lbl.setText(f"{self.sc_smooth_slider.value()}%")
        if not self._syncing:
            self.screenConfigChanged.emit(zone, fps, sat, smooth)

    def _emit_music_cfg(self):
        sens = self.sens_slider.value() / 100.0
        smooth = self.mu_smooth_slider.value() / 100.0
        floor = self.floor_slider.value() / 100.0
        pal = str(self.palette_combo.currentData())
        self.sens_lbl.setText(f"{sens:.2f}x")
        self.mu_smooth_lbl.setText(f"{self.mu_smooth_slider.value()}%")
        self.floor_lbl.setText(f"{self.floor_slider.value()}%")
        self.custom_stops_row.setVisible(pal == "custom")
        if not self._syncing:
            self.musicConfigChanged.emit(sens, smooth, floor, pal)

    def reset_screen_defaults(self):
        self._syncing = True
        idx = self.zone_combo.findData("full")
        if idx >= 0:
            self.zone_combo.setCurrentIndex(idx)
        self.fps_slider.setValue(30)
        self.sat_slider.setValue(125)
        self.sc_smooth_slider.setValue(35)
        self._syncing = False
        self._emit_screen_cfg()

    def reset_music_defaults(self):
        self._syncing = True
        pidx = self.palette_combo.findData("rainbow")
        if pidx >= 0:
            self.palette_combo.setCurrentIndex(pidx)
        self.sens_slider.setValue(115)
        self.mu_smooth_slider.setValue(30)
        self.floor_slider.setValue(16)
        self._custom_colors = ["#ff3b30", "#7c5cfc", "#22d3ee"]
        self._syncing = False
        self._refresh_custom_swatches()
        self._emit_music_cfg()
        self.musicCustomColorsChanged.emit(list(self._custom_colors))

    def apply_settings(
        self,
        zone: str,
        fps: int,
        sat: float,
        sc_smooth: float,
        sens: float,
        mu_smooth: float,
        floor: float,
        palette: str,
        custom_colors: list[str] | None = None,
    ):
        self._syncing = True
        idx = self.zone_combo.findData(zone)
        if idx >= 0:
            self.zone_combo.setCurrentIndex(idx)
        self.fps_slider.setValue(fps)
        self.sat_slider.setValue(int(round(sat * 100)))
        self.sc_smooth_slider.setValue(int(round(sc_smooth * 100)))
        self.sens_slider.setValue(int(round(sens * 100)))
        self.mu_smooth_slider.setValue(int(round(mu_smooth * 100)))
        self.floor_slider.setValue(max(10, int(round(floor * 100))))
        if custom_colors and len(custom_colors) == 3:
            self._custom_colors = list(custom_colors)
        pidx = self.palette_combo.findData(palette)
        if pidx >= 0:
            self.palette_combo.setCurrentIndex(pidx)
        self._syncing = False
        self._refresh_custom_swatches()
        self._emit_screen_cfg()
        self._emit_music_cfg()

    def update_status(self, audio_running: bool, device_name: str):
        is_screen = self.state.effect == "screen"
        self.screen_btn.setText("Screen Sync Active" if is_screen else "Activate Screen Sync")
        if is_screen:
            self.screen_badge.setText("● Active")
            self.screen_badge.setObjectName("BadgeConnected")
        else:
            self.screen_badge.setText("Win32 GDI Ready" if ScreenSampler.available() else "Unavailable")
            self.screen_badge.setObjectName("BadgeNeutral")
        self.screen_badge.style().unpolish(self.screen_badge)
        self.screen_badge.style().polish(self.screen_badge)

        if audio_running:
            self.music_badge.setText("● Always-Wake Active")
            self.music_badge.setObjectName("BadgeConnected")
            self.music_btn.setText("Stop Music Sync")
            self.audio_device_lbl.setText(f"Loopback: {device_name or 'Default Device'} · Idle sleep paused")
        else:
            self.music_badge.setText("Audio Standby" if AudioReactive.available() else "Unavailable")
            self.music_badge.setObjectName("BadgeNeutral")
            self.music_btn.setText("Enable && Activate Music Sync")
            self.audio_device_lbl.setText("Loopback: Default system output device (2048-FFT Log AGC)")
        self.music_badge.style().unpolish(self.music_badge)
        self.music_badge.style().polish(self.music_badge)

    def _update_meters(self):
        if not self.isVisible():
            return
        for key, bar in self.meter_bars.items():
            bar.setValue(int(max(0.0, min(1.0, getattr(self.state, key))) * 100))

    def apply_palette(self, tokens: dict[str, str]):
        self._tokens = tokens
        self.keyboard.set_palette(tokens)
        for btn in (
            self.screen_refresh_btn,
            self.screen_reset_btn,
            self.music_refresh_btn,
            self.music_reset_btn,
        ):
            btn.set_palette_tokens(tokens)
        self._refresh_custom_swatches()
