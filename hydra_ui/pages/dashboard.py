"""Dashboard / Device Home page."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import profiles
from hydra_ui.widgets.keyboard import KeyboardWidget


class DashboardPage(QWidget):
    startRequested = Signal()
    stopRequested = Signal()
    toggleOffRequested = Signal()
    brightnessChanged = Signal(int)
    profileSelected = Signal(str)
    navigateRequested = Signal(int)

    def __init__(self, state: core.LightingState, engine: core.EffectEngine, parent=None):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self._tokens: dict[str, str] = {}
        self._syncing = False
        self._profile_buttons: list[QPushButton] = []
        self._build_ui()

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

        # Page header
        head = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("Device Home")
        title.setObjectName("PageTitle")
        subtitle = QLabel("Portronics Hydra 10 · 65% Dual-Mode Mechanical Keyboard")
        subtitle.setObjectName("Muted")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        head.addLayout(title_box)
        head.addStretch(1)

        self.mode_badge = QLabel("Searching…")
        self.mode_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.mode_badge)
        root.addLayout(head)

        # Hero device card
        hero = QFrame()
        hero.setObjectName("HeroCard")
        hero_lay = QVBoxLayout(hero)
        hero_lay.setContentsMargins(16, 14, 16, 14)
        hero_lay.setSpacing(12)

        hero_top = QHBoxLayout()
        dev_meta = QVBoxLayout()
        dev_meta.setSpacing(1)
        dev_name = QLabel("Portronics Hydra 10")
        dev_name.setObjectName("DeviceName")
        self.power_label = QLabel("Power: Waiting for device · Transient live RGB (0x08 / 0x88)")
        self.power_label.setObjectName("Faint")
        dev_meta.addWidget(dev_name)
        dev_meta.addWidget(self.power_label)
        hero_top.addLayout(dev_meta)
        hero_top.addStretch(1)

        self.studio_btn = QPushButton("Open Lighting Studio →")
        self.studio_btn.setProperty("role", "ghost")
        self.studio_btn.clicked.connect(lambda: self.navigateRequested.emit(1))
        hero_top.addWidget(self.studio_btn)
        hero_lay.addLayout(hero_top)

        self.keyboard = KeyboardWidget(self.state, self.engine, interactive=False)
        self.keyboard.setMinimumHeight(210)
        self.keyboard.setMaximumHeight(265)
        self.keyboard.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        hero_lay.addWidget(self.keyboard)

        controls = QHBoxLayout()
        controls.setSpacing(10)

        self.start_btn = QPushButton("Start RGB")
        self.start_btn.setProperty("role", "primary")
        self.start_btn.setMinimumHeight(36)
        self.start_btn.clicked.connect(self.startRequested)
        controls.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Pause / Firmware")
        self.stop_btn.setMinimumHeight(36)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stopRequested)
        controls.addWidget(self.stop_btn)

        self.lights_off_btn = QPushButton("Lights Off")
        self.lights_off_btn.setMinimumHeight(36)
        self.lights_off_btn.clicked.connect(self.toggleOffRequested)
        controls.addWidget(self.lights_off_btn)

        controls.addSpacing(8)
        b_lbl = QLabel("Brightness")
        b_lbl.setObjectName("Muted")
        controls.addWidget(b_lbl)
        self.bright_slider = QSlider(Qt.Horizontal)
        self.bright_slider.setRange(0, 100)
        self.bright_slider.setMinimumWidth(90)
        self.bright_slider.setMaximumWidth(150)
        self.bright_slider.valueChanged.connect(self._on_bright)
        controls.addWidget(self.bright_slider, 1)
        self.bright_pct = QLabel("100%")
        self.bright_pct.setObjectName("Mono")
        self.bright_pct.setFixedWidth(36)
        controls.addWidget(self.bright_pct)
        controls.addStretch(1)
        hero_lay.addLayout(controls)
        root.addWidget(hero)

        # KPI Cards Row
        kpi_grid = QGridLayout()
        kpi_grid.setHorizontalSpacing(10)
        kpi_grid.setVerticalSpacing(10)

        self.kpi_effect_val, self.kpi_effect_sub = self._make_kpi(
            kpi_grid, 0, 0, "ACTIVE EFFECT", "Solid", "#22d3ee · 100%"
        )
        self.kpi_fps_val, self.kpi_fps_sub = self._make_kpi(
            kpi_grid, 0, 1, "STREAM TELEMETRY", "Idle", "0 frames · 0 packets"
        )
        self.kpi_auto_val, self.kpi_auto_sub = self._make_kpi(
            kpi_grid, 0, 2, "AUTOMATION", "Manual Mode", "Auto-switch off · Idle off"
        )
        self.kpi_sys_val, self.kpi_sys_sub = self._make_kpi(
            kpi_grid, 0, 3, "SYSTEM MONITOR", "—", "CPU & Thermal ready"
        )
        root.addLayout(kpi_grid)

        # Quick Profile Switcher
        prof_card = QFrame()
        prof_card.setObjectName("Card")
        prof_lay = QVBoxLayout(prof_card)
        prof_lay.setContentsMargins(16, 12, 16, 14)
        prof_lay.setSpacing(10)

        p_head = QHBoxLayout()
        p_title = QLabel("Quick Profile Switcher")
        p_title.setObjectName("SectionTitle")
        p_head.addWidget(p_title)
        p_head.addStretch(1)
        manage_btn = QPushButton("Manage Profiles && App Rules →")
        manage_btn.setProperty("role", "ghost")
        manage_btn.clicked.connect(lambda: self.navigateRequested.emit(4))
        p_head.addWidget(manage_btn)
        prof_lay.addLayout(p_head)

        self.profile_grid = QGridLayout()
        self.profile_grid.setHorizontalSpacing(8)
        self.profile_grid.setVerticalSpacing(8)
        prof_lay.addLayout(self.profile_grid)
        root.addWidget(prof_card)
        root.addStretch(1)

    def _make_kpi(
        self, grid: QGridLayout, row: int, col: int, label: str, value: str, sub: str
    ) -> tuple[QLabel, QLabel]:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(3)
        lbl = QLabel(label)
        lbl.setObjectName("Faint")
        val = QLabel(value)
        val.setObjectName("KpiValue")
        sub_lbl = QLabel(sub)
        sub_lbl.setObjectName("Muted")
        lay.addWidget(lbl)
        lay.addWidget(val)
        lay.addWidget(sub_lbl)
        grid.addWidget(card, row, col)
        return val, sub_lbl

    def _on_bright(self, val: int):
        self.bright_pct.setText(f"{val}%")
        if not self._syncing:
            self.brightnessChanged.emit(val)

    def refresh_profiles(self, active_profile: str = ""):
        while self.profile_grid.count():
            item = self.profile_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._profile_buttons.clear()

        names = profiles.profile_names()
        if not names:
            lbl = QLabel("No profiles saved yet. Create one in Profiles & Automation.")
            lbl.setObjectName("Muted")
            self.profile_grid.addWidget(lbl, 0, 0)
            return

        for idx, name in enumerate(names[:12]):
            try:
                data = profiles.load_data(name)
                eff = str(data.get("effect", "solid")).replace("_", " ").title()
                col = str(data.get("color", "#22d3ee"))
            except Exception:
                eff = "Profile"
                col = "#22d3ee"
            btn = QPushButton(f"●  {name}  ·  {eff}")
            btn.setCheckable(True)
            btn.setChecked(name == active_profile)
            btn.setProperty("role", "mode")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(36)
            btn.setToolTip(f"Switch to {name} ({eff}, {col})")
            btn.clicked.connect(lambda _c=False, n=name: self.profileSelected.emit(n))
            self._profile_buttons.append(btn)
            self.profile_grid.addWidget(btn, idx // 3, idx % 3)

    def update_device(self, info: core.ReceiverInfo | None, ok: bool):
        if ok and info is not None:
            if info.is_wired:
                self.mode_badge.setText(f"● USB Wired · {info.vid:04X}:{info.pid:04X}")
                self.power_label.setText(
                    "Power: USB-C Bus Powered (Active) · Protocol: 0x08 Transient Feature Stream"
                )
            else:
                self.mode_badge.setText(f"● 2.4 GHz Dongle · {info.vid:04X}:{info.pid:04X}")
                self.power_label.setText(
                    "Power: 2.4 GHz Wireless RF (Battery level not exposed by HID) · Protocol: 0x88"
                )
            self.mode_badge.setObjectName("BadgeConnected")
            self.start_btn.setEnabled(self.stop_btn.isEnabled() is False)
        else:
            self.mode_badge.setText("● Disconnected — Reconnecting…")
            self.mode_badge.setObjectName("BadgeDisconnected")
            self.power_label.setText(
                "No Hydra 10 HID interface detected · Plug in USB cable or 2.4 GHz receiver"
            )
            self.start_btn.setEnabled(False)
        self.mode_badge.style().unpolish(self.mode_badge)
        self.mode_badge.style().polish(self.mode_badge)

    def set_streaming(self, streaming: bool, device_ok: bool):
        self.start_btn.setEnabled(device_ok and not streaming)
        self.stop_btn.setEnabled(streaming)

    def sync_state(
        self,
        fps: float | None,
        frames: int,
        chunks: int,
        auto_summary: str,
        auto_sub: str,
        sys_load_pct: float,
        sys_temp_c: float | None,
    ):
        self._syncing = True
        self.bright_slider.setValue(self.state.brightness)
        self.bright_pct.setText(f"{self.state.brightness}%")
        self._syncing = False

        eff_label = self.state.effect.replace("_", " ").title()
        self.kpi_effect_val.setText(eff_label)
        self.kpi_effect_sub.setText(
            f"{self.state.color.upper()} · {self.state.brightness}% · Speed {self.state.speed}%"
        )
        self.lights_off_btn.setText(
            "Lights On" if self.state.effect == "off" else "Lights Off"
        )

        if self.stop_btn.isEnabled():
            self.kpi_fps_val.setText(f"{fps:.1f} FPS" if fps is not None else "Active")
        else:
            self.kpi_fps_val.setText("Firmware Mode")
        self.kpi_fps_sub.setText(f"{frames} frames · {chunks} packets")

        self.kpi_auto_val.setText(auto_summary)
        self.kpi_auto_sub.setText(auto_sub)

        if sys_temp_c is not None:
            self.kpi_sys_val.setText(f"{sys_load_pct:.0f}% · {sys_temp_c:.0f}°C")
            self.kpi_sys_sub.setText("CPU Load & Thermal Sensor")
        else:
            self.kpi_sys_val.setText(f"{sys_load_pct:.0f}% CPU")
            self.kpi_sys_sub.setText("Live System Utilization")

    def apply_palette(self, tokens: dict[str, str]):
        self._tokens = tokens
        self.keyboard.set_palette(tokens)
