"""Sync Studio page: Screen Sync (Ambilight) & Music Sync (WASAPI Audio Visualizer)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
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
from hydra_ui.widgets.keyboard import KeyboardWidget

MUSIC_PALETTE_OPTIONS = (
    ("base", "Sync with Active Base Color"),
    ("cyberpunk", "Cyberpunk (Magenta · Violet · Cyan)"),
    ("fire", "Inferno (Red · Orange · Gold)"),
    ("aurora", "Aurora (Emerald · Cyan · Blue)"),
    ("spectrum", "Spectrum Flow"),
    ("mono", "Studio Monochrome"),
)


class SyncStudioPage(QWidget):
    activateScreenRequested = Signal()
    toggleMusicRequested = Signal()
    screenConfigChanged = Signal(str, int, float, float)     # zone, fps, sat, smooth
    musicConfigChanged = Signal(float, float, float, str)  # sens, smooth, floor, palette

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
        sub = QLabel("Local, zero-upload Ambilight Screen Sync & WASAPI Loopback Music Visualizer")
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
        title = QLabel("Screen Sync (Ambilight)")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.screen_badge = QLabel("Win32 GDI Ready" if ScreenSampler.available() else "Unavailable")
        self.screen_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.screen_badge)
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
        self.screen_btn = QPushButton("Activate Screen Sync")
        self.screen_btn.setProperty("role", "primary")
        self.screen_btn.setMinimumHeight(38)
        self.screen_btn.setEnabled(ScreenSampler.available())
        self.screen_btn.clicked.connect(self.activateScreenRequested)
        lay.addWidget(self.screen_btn)
        return card

    def _build_music_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Music Sync (WASAPI Visualizer)")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.music_badge = QLabel("Audio Standby" if AudioReactive.available() else "Unavailable")
        self.music_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.music_badge)
        lay.addLayout(head)

        self.audio_device_lbl = QLabel("Loopback: Default system output device (local FFT)")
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
        self.palette_combo.setMinimumContentsLength(16)
        for key, label in MUSIC_PALETTE_OPTIONS:
            self.palette_combo.addItem(label, key)
        self.palette_combo.currentIndexChanged.connect(self._emit_music_cfg)
        p_row.addWidget(self.palette_combo, 1)
        lay.addLayout(p_row)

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
        self.floor_slider.setRange(5, 40)
        self.floor_slider.setValue(16)
        self.floor_slider.valueChanged.connect(self._emit_music_cfg)
        lay.addWidget(self.floor_slider)

        lay.addStretch(1)
        self.music_btn = QPushButton("Enable && Activate Music Sync")
        self.music_btn.setProperty("role", "primary")
        self.music_btn.setMinimumHeight(38)
        self.music_btn.setEnabled(AudioReactive.available())
        self.music_btn.clicked.connect(self.toggleMusicRequested)
        lay.addWidget(self.music_btn)
        return card

    @staticmethod
    def _slider_head(label: str, val_lbl: QLabel) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        row.addStretch(1)
        row.addWidget(val_lbl)
        return row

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
        if not self._syncing:
            self.musicConfigChanged.emit(sens, smooth, floor, pal)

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
        self.floor_slider.setValue(int(round(floor * 100)))
        pidx = self.palette_combo.findData(palette)
        if pidx >= 0:
            self.palette_combo.setCurrentIndex(pidx)
        self._syncing = False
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
            self.audio_device_lbl.setText("Loopback: Default system output device (local FFT)")
        self.music_badge.style().unpolish(self.music_badge)
        self.music_badge.style().polish(self.music_badge)

    def _update_meters(self):
        if not self.isVisible():
            return
        for key, bar in self.meter_bars.items():
            bar.setValue(int(max(0.0, min(1.0, getattr(self.state, key))) * 100))

    def apply_palette(self, tokens: dict[str, str]):
        self.keyboard.set_palette(tokens)
