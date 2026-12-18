"""Lighting Studio page: interactive keyboard map, advanced effects & HSV/Hex/RGB picker."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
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
    QLineEdit,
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
from hydra_ui.widgets.color_wheel import ColorWheel
from hydra_ui.widgets.keyboard import KeyboardWidget
from hydra_ui.widgets.toggle_switch import ToggleSwitch

MODES: list[tuple[str, str]] = [
    ("off", "Off"),
    ("solid", "Solid"),
    ("gradient", "Dual Gradient"),
    ("breathing", "Breathing"),
    ("pulse", "Pulse"),
    ("spectrum", "Color Cycle"),
    ("rainbow", "Rainbow Flow"),
    ("rainbow_wave", "Rainbow Wave"),
    ("reactive", "Reactive Typing"),
    ("sysmon", "System Temp"),
    ("per_key", "Per-Key Paint"),
    ("screen", "Screen Sync"),
    ("music", "Music Sync"),
]

PRESETS = [
    ("Cyan", "#22d3ee"),
    ("Violet", "#7c5cfc"),
    ("Crimson", "#ff3b30"),
    ("Amber", "#f59e0b"),
    ("Emerald", "#22c55e"),
    ("Blue", "#3b82f6"),
    ("Magenta", "#ec4899"),
    ("White", "#f8fafc"),
]


class LightingPage(QWidget):
    effectSelected = Signal(str)
    colorChanged = Signal(str)
    recentColorsChanged = Signal(list)
    reactiveToggled = Signal(bool)
    navigateSyncRequested = Signal()

    def __init__(self, state: core.LightingState, engine: core.EffectEngine, parent=None):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self._undo: list[dict[int, str]] = []
        self._syncing = False
        self._palette_tokens: dict[str, str] = {}
        self._recent_colors: list[str] = [v for _, v in PRESETS]
        self._recent_buttons: list[QPushButton] = []
        self._build_ui()
        self.apply_state_to_ui()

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
        root.setSpacing(10)

        # Page header
        head = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(1)
        title = QLabel("Lighting Studio")
        title.setObjectName("PageTitle")
        sub = QLabel("Real-time 68-key vector preview · Click any key in Per-Key mode to customize")
        sub.setObjectName("Muted")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head.addLayout(tbox)
        head.addStretch(1)
        self.effect_badge = QLabel("Solid · #22D3EE")
        self.effect_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.effect_badge)
        root.addLayout(head)

        # Interactive keyboard canvas
        kb_card = QFrame()
        kb_card.setObjectName("HeroCard")
        kb_lay = QVBoxLayout(kb_card)
        kb_lay.setContentsMargins(12, 10, 12, 10)
        self.keyboard = KeyboardWidget(self.state, self.engine, interactive=True)
        self.keyboard.setMinimumHeight(185)
        self.keyboard.setMaximumHeight(225)
        self.keyboard.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.keyboard.keyClicked.connect(self._on_key_clicked)
        kb_lay.addWidget(self.keyboard)
        root.addWidget(kb_card)

        # Main studio 2-column grid
        cols = QHBoxLayout()
        cols.setSpacing(12)
        cols.addWidget(self._build_left_column(), 52)
        cols.addWidget(self._build_right_column(), 48)
        root.addLayout(cols)
        root.addStretch(1)

    def _build_left_column(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # Effects grid card
        eff_card = QFrame()
        eff_card.setObjectName("Card")
        eff_lay = QVBoxLayout(eff_card)
        eff_lay.setContentsMargins(14, 12, 14, 12)
        eff_lay.setSpacing(8)

        title = QLabel("Lighting Effects")
        title.setObjectName("SectionTitle")
        eff_lay.addWidget(title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons: dict[str, QPushButton] = {}
        for i, (key, label) in enumerate(MODES):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("role", "mode")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setMinimumHeight(32)
            btn.clicked.connect(lambda _c=False, k=key: self.select_effect(k))
            self.mode_group.addButton(btn)
            self.mode_buttons[key] = btn
            grid.addWidget(btn, i // 3, i % 3)
        eff_lay.addLayout(grid)
        lay.addWidget(eff_card)

        # Sliders card (Brightness & Speed)
        param_card = QFrame()
        param_card.setObjectName("Card")
        p_lay = QVBoxLayout(param_card)
        p_lay.setContentsMargins(14, 12, 14, 12)
        p_lay.setSpacing(8)
        p_title = QLabel("Intensity & Motion")
        p_title.setObjectName("SectionTitle")
        p_lay.addWidget(p_title)

        b_head = QHBoxLayout()
        b_head.addWidget(QLabel("Master Brightness"))
        b_head.addStretch(1)
        self.bright_value = QLabel("100%")
        self.bright_value.setObjectName("Mono")
        b_head.addWidget(self.bright_value)
        p_lay.addLayout(b_head)
        self.bright = QSlider(Qt.Horizontal)
        self.bright.setRange(0, 100)
        self.bright.valueChanged.connect(self._on_brightness)
        p_lay.addWidget(self.bright)

        s_head = QHBoxLayout()
        s_head.addWidget(QLabel("Animation Speed"))
        s_head.addStretch(1)
        self.speed_value = QLabel("50%")
        self.speed_value.setObjectName("Mono")
        s_head.addWidget(self.speed_value)
        p_lay.addLayout(s_head)
        self.speed = QSlider(Qt.Horizontal)
        self.speed.setRange(0, 100)
        self.speed.valueChanged.connect(self._on_speed)
        p_lay.addWidget(self.speed)
        lay.addWidget(param_card)

        # Context-aware Effect Options card
        opt_card = QFrame()
        opt_card.setObjectName("Card")
        opt_lay = QVBoxLayout(opt_card)
        opt_lay.setContentsMargins(14, 12, 14, 12)
        opt_lay.setSpacing(6)
        opt_title = QLabel("Effect Options")
        opt_title.setObjectName("SectionTitle")
        opt_lay.addWidget(opt_title)

        self.opt_stack = QStackedWidget()
        self.opt_stack.addWidget(self._build_opt_general())     # 0: solid/off/spectrum
        self.opt_stack.addWidget(self._build_opt_gradient())    # 1: gradient
        self.opt_stack.addWidget(self._build_opt_breathing())   # 2: breathing/pulse
        self.opt_stack.addWidget(self._build_opt_direction())   # 3: rainbow/rainbow_wave
        self.opt_stack.addWidget(self._build_opt_reactive())    # 4: reactive
        self.opt_stack.addWidget(self._build_opt_sysmon())      # 5: sysmon
        self.opt_stack.addWidget(self._build_opt_per_key())     # 6: per_key
        self.opt_stack.addWidget(self._build_opt_sync_link())   # 7: screen/music
        opt_lay.addWidget(self.opt_stack)
        lay.addWidget(opt_card)
        lay.addStretch(1)
        return wrap

    def _build_right_column(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Color Studio")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.swatch = QPushButton()
        self.swatch.setProperty("role", "swatch")
        self.swatch.setFixedSize(56, 24)
        self.swatch.setCursor(Qt.PointingHandCursor)
        self.swatch.setToolTip("Open OS Color Dialog")
        self.swatch.clicked.connect(self._pick_colour)
        head.addWidget(self.swatch)
        lay.addLayout(head)

        self.wheel = ColorWheel()
        self.wheel.setMinimumHeight(180)
        self.wheel.setMaximumHeight(210)
        self.wheel.colorChanged.connect(self._on_wheel)
        lay.addWidget(self.wheel)

        # Hex + RGB + HSV grid
        hex_row = QHBoxLayout()
        hex_row.addWidget(QLabel("Hex"))
        self.hex_edit = QLineEdit("#22d3ee")
        self.hex_edit.setMaxLength(7)
        self.hex_edit.setFixedWidth(96)
        self.hex_edit.editingFinished.connect(self._on_hex_edited)
        hex_row.addWidget(self.hex_edit)
        hex_row.addStretch(1)
        pick_btn = QPushButton("System Picker…")
        pick_btn.setProperty("role", "ghost")
        pick_btn.clicked.connect(self._pick_colour)
        hex_row.addWidget(pick_btn)
        lay.addLayout(hex_row)

        rgb_row = QHBoxLayout()
        rgb_row.setSpacing(6)
        self.rgb_spins: list[QSpinBox] = []
        for label in ("R", "G", "B"):
            rgb_row.addWidget(QLabel(label))
            spin = QSpinBox()
            spin.setRange(0, 255)
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
            spin.valueChanged.connect(self._on_rgb)
            self.rgb_spins.append(spin)
            rgb_row.addWidget(spin, 1)
        lay.addLayout(rgb_row)

        hsv_row = QHBoxLayout()
        hsv_row.setSpacing(6)
        self.hsv_spins: list[QSpinBox] = []
        for label, hi in (("H°", 359), ("S%", 100), ("V%", 100)):
            hsv_row.addWidget(QLabel(label))
            spin = QSpinBox()
            spin.setRange(0, hi)
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
            spin.valueChanged.connect(self._on_hsv)
            self.hsv_spins.append(spin)
            hsv_row.addWidget(spin, 1)
        lay.addLayout(hsv_row)

        # Quick presets
        p_lbl = QLabel("Quick Swatches")
        p_lbl.setObjectName("Faint")
        lay.addWidget(p_lbl)
        presets_row = QHBoxLayout()
        presets_row.setSpacing(6)
        for name, value in PRESETS:
            btn = QPushButton()
            btn.setProperty("role", "swatch")
            btn.setFixedSize(26, 24)
            btn.setToolTip(f"{name} ({value})")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(f"background:{value}; border:1px solid #2A2F3A; border-radius:6px;")
            btn.clicked.connect(lambda _c=False, v=value: self.set_colour(QColor(v), "preset", record_recent=True))
            presets_row.addWidget(btn)
        presets_row.addStretch(1)
        lay.addLayout(presets_row)

        # Recent swatches
        r_lbl = QLabel("Recent Colors")
        r_lbl.setObjectName("Faint")
        lay.addWidget(r_lbl)
        self.recent_row = QHBoxLayout()
        self.recent_row.setSpacing(6)
        for _ in range(8):
            btn = QPushButton()
            btn.setProperty("role", "swatch")
            btn.setFixedSize(26, 24)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _c=False, b=btn: self.set_colour(QColor(b.property("hex_color") or "#22d3ee"), "recent")
            )
            self._recent_buttons.append(btn)
            self.recent_row.addWidget(btn)
        self.recent_row.addStretch(1)
        lay.addLayout(self.recent_row)
        self._refresh_recent_swatches()

        lay.addStretch(1)
        return card

    # -- Effect options sub-panels ---------------------------------------
    def _build_opt_general(self) -> QWidget:
        lbl = QLabel(
            "Select a color on the right or adjust Brightness and Speed above. "
            "All changes stream live via transient RAM packets (0x08 wired / 0x88 2.4 GHz)."
        )
        lbl.setObjectName("Muted")
        lbl.setWordWrap(True)
        return lbl

    def _build_opt_gradient(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(QLabel("Secondary Gradient Color"))
        row.addStretch(1)
        self.color2_btn = QPushButton()
        self.color2_btn.setProperty("role", "swatch")
        self.color2_btn.setFixedSize(64, 24)
        self.color2_btn.setCursor(Qt.PointingHandCursor)
        self.color2_btn.clicked.connect(self._pick_color2)
        row.addWidget(self.color2_btn)
        lay.addLayout(row)

        drow = QHBoxLayout()
        drow.addWidget(QLabel("Gradient Direction"))
        drow.addStretch(1)
        self.grad_dir_combo = QComboBox()
        self.grad_dir_combo.addItem("Left → Right", "ltr")
        self.grad_dir_combo.addItem("Right → Left", "rtl")
        self.grad_dir_combo.currentIndexChanged.connect(
            lambda _i: self._set_direction(str(self.grad_dir_combo.currentData()))
        )
        drow.addWidget(self.grad_dir_combo)
        lay.addLayout(drow)
        return box

    def _build_opt_breathing(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Min / Max Depth"))
        row1.addStretch(1)
        self.bmin_spin = QSpinBox()
        self.bmin_spin.setRange(0, 85)
        self.bmin_spin.setSuffix("%")
        self.bmin_spin.valueChanged.connect(self._on_breath_params)
        self.bmax_spin = QSpinBox()
        self.bmax_spin.setRange(15, 100)
        self.bmax_spin.setSuffix("%")
        self.bmax_spin.valueChanged.connect(self._on_breath_params)
        row1.addWidget(self.bmin_spin)
        row1.addWidget(self.bmax_spin)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Wave Curve"))
        row2.addStretch(1)
        self.curve_combo = QComboBox()
        self.curve_combo.addItem("Smooth Sine", "sine")
        self.curve_combo.addItem("Cubic Ease-In-Out", "ease")
        self.curve_combo.addItem("Linear Triangle", "triangle")
        self.curve_combo.currentIndexChanged.connect(self._on_breath_params)
        row2.addWidget(self.curve_combo)
        lay.addLayout(row2)
        return box

    def _build_opt_direction(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("Flow Direction"))
        lay.addStretch(1)
        self.flow_dir_combo = QComboBox()
        self.flow_dir_combo.addItem("Left → Right", "ltr")
        self.flow_dir_combo.addItem("Right → Left", "rtl")
        self.flow_dir_combo.currentIndexChanged.connect(
            lambda _i: self._set_direction(str(self.flow_dir_combo.currentData()))
        )
        lay.addWidget(self.flow_dir_combo)
        return box

    def _build_opt_reactive(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Enable Passive Keystroke Hook"))
        r1.addStretch(1)
        self.reactive_toggle = ToggleSwitch(checked=False)
        self.reactive_toggle.toggled.connect(self.reactiveToggled)
        r1.addWidget(self.reactive_toggle)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Visual Style"))
        r2.addStretch(1)
        self.reactive_combo = QComboBox()
        self.reactive_combo.addItem("Key Ripple Wave", "ripple")
        self.reactive_combo.addItem("Typing Heatmap", "heatmap")
        self.reactive_combo.addItem("Single Key Spark", "spark")
        self.reactive_combo.currentIndexChanged.connect(
            lambda _i: setattr(self.state, "reactive_mode", str(self.reactive_combo.currentData()))
        )
        r2.addWidget(self.reactive_combo)
        lay.addLayout(r2)

        r3 = QHBoxLayout()
        r3.addWidget(QLabel("Ambient Base Color"))
        r3.addStretch(1)
        self.reactive_base_btn = QPushButton()
        self.reactive_base_btn.setProperty("role", "swatch")
        self.reactive_base_btn.setFixedSize(64, 22)
        self.reactive_base_btn.clicked.connect(self._pick_color2)
        r3.addWidget(self.reactive_base_btn)
        lay.addLayout(r3)
        return box

    def _build_opt_sysmon(self) -> QWidget:
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        r1 = QHBoxLayout()
        r1.addWidget(QLabel("Sensor Source"))
        r1.addStretch(1)
        self.sysmon_combo = QComboBox()
        self.sysmon_combo.addItem("Auto (Thermal + CPU Load)", "auto")
        self.sysmon_combo.addItem("CPU + RAM Load %", "cpu_load")
        self.sysmon_combo.addItem("Thermal Zone °C (if exposed)", "cpu_temp")
        self.sysmon_combo.currentIndexChanged.connect(
            lambda _i: setattr(self.state, "sysmon_metric", str(self.sysmon_combo.currentData()))
        )
        r1.addWidget(self.sysmon_combo)
        lay.addLayout(r1)
        note = QLabel("Number row (1..=) displays live load/temp bar; board shifts Cyan → Green → Amber → Red.")
        note.setObjectName("Faint")
        note.setWordWrap(True)
        lay.addWidget(note)
        return box

    def _build_opt_per_key(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.paint_count = QLabel("0 keys painted")
        self.paint_count.setObjectName("Mono")
        lay.addWidget(self.paint_count)
        lay.addStretch(1)
        for label, slot in (("Paint All", self._paint_all), ("Undo", self._undo_paint), ("Clear", self._clear_paint)):
            btn = QPushButton(label)
            if label == "Paint All":
                btn.setProperty("role", "primary")
            btn.clicked.connect(slot)
            lay.addWidget(btn)
        return box

    def _build_opt_sync_link(self) -> QWidget:
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("Configure Capture Zones, FPS Cap, Audio Sensitivity & Palettes in Sync Studio.")
        lbl.setObjectName("Muted")
        lbl.setWordWrap(True)
        lay.addWidget(lbl, 1)
        btn = QPushButton("Open Sync Studio →")
        btn.setProperty("role", "primary")
        btn.clicked.connect(self.navigateSyncRequested)
        lay.addWidget(btn)
        return box

    # -- Handlers --------------------------------------------------------
    def _set_direction(self, d: str):
        self.state.direction = d if d in ("ltr", "rtl") else "ltr"
        self.keyboard.refresh_now()

    def _on_breath_params(self):
        if self._syncing:
            return
        lo = self.bmin_spin.value()
        hi = max(lo + 5, self.bmax_spin.value())
        self.state.breath_min = lo
        self.state.breath_max = hi
        self.state.breath_curve = str(self.curve_combo.currentData())

    def _on_brightness(self, value: int):
        self.state.brightness = value
        self.bright_value.setText(f"{value}%")

    def _on_speed(self, value: int):
        self.state.speed = value
        self.speed_value.setText(f"{value}%")

    def _pick_colour(self):
        colour = QColorDialog.getColor(QColor(self.state.color), self, "Primary Color")
        if colour.isValid():
            self.set_colour(colour, "picker", record_recent=True)

    def _pick_color2(self):
        colour = QColorDialog.getColor(QColor(self.state.color2), self, "Secondary Color")
        if colour.isValid():
            self.state.color2 = colour.name()
            self._update_secondary_swatches()
            self.keyboard.refresh_now()

    def _on_wheel(self, colour: QColor):
        self.set_colour(colour, "wheel", record_recent=False)

    def _on_hex_edited(self):
        if self._syncing:
            return
        txt = self.hex_edit.text().strip()
        if not txt.startswith("#"):
            txt = "#" + txt
        c = QColor(txt)
        if c.isValid():
            self.set_colour(c, "hex", record_recent=True)

    def _on_rgb(self):
        if self._syncing:
            return
        r, g, b = (s.value() for s in self.rgb_spins)
        self.set_colour(QColor(r, g, b), "rgb", record_recent=False)

    def _on_hsv(self):
        if self._syncing:
            return
        h, s, v = (sp.value() for sp in self.hsv_spins)
        c = QColor.fromHsv(h, int(round(s * 2.55)), int(round(v * 2.55)))
        self.set_colour(c, "hsv", record_recent=False)

    def set_colour(self, colour: QColor, source: str = "", record_recent: bool = False):
        if not colour.isValid():
            return
        value = colour.name()
        self.state.color = value
        self._syncing = True
        if source != "wheel":
            self.wheel.set_color(colour)
        if source != "hex":
            self.hex_edit.setText(value.upper())
        if source != "rgb":
            for spin, part in zip(self.rgb_spins, (colour.red(), colour.green(), colour.blue())):
                spin.setValue(part)
        if source != "hsv":
            h, s, v, _ = colour.getHsv()
            self.hsv_spins[0].setValue(max(0, h))
            self.hsv_spins[1].setValue(int(round(s / 2.55)))
            self.hsv_spins[2].setValue(int(round(v / 2.55)))
        self._syncing = False

        self._update_primary_swatches()
        self._update_badge()
        if record_recent:
            self.add_recent_color(value)
        self.colorChanged.emit(value)

    def set_recent_colors(self, colors: list[str]):
        self._recent_colors = list(colors[:8])
        self._refresh_recent_swatches()

    def add_recent_color(self, hex_color: str):
        norm = hex_color.lower()
        if norm == "#000000":
            return
        recents = [c for c in self._recent_colors if c.lower() != norm]
        recents.insert(0, norm)
        self._recent_colors = recents[:8]
        self._refresh_recent_swatches()
        self.recentColorsChanged.emit(list(self._recent_colors))

    def _refresh_recent_swatches(self):
        border = self._border()
        for idx, btn in enumerate(self._recent_buttons):
            if idx < len(self._recent_colors):
                c = self._recent_colors[idx]
                btn.setVisible(True)
                btn.setProperty("hex_color", c)
                btn.setToolTip(c.upper())
                btn.setStyleSheet(f"background:{c}; border:1px solid {border}; border-radius:6px;")
            else:
                btn.setVisible(False)

    def _border(self) -> str:
        return self._palette_tokens.get("border", "#2A2F3A")

    def _update_primary_swatches(self):
        self.swatch.setStyleSheet(
            f"background:{self.state.color}; border:1px solid {self._border()}; border-radius:6px;"
        )

    def _update_secondary_swatches(self):
        style = f"background:{self.state.color2}; border:1px solid {self._border()}; border-radius:6px;"
        self.color2_btn.setStyleSheet(style)
        self.reactive_base_btn.setStyleSheet(style)

    def _update_badge(self):
        eff = self.state.effect.replace("_", " ").title()
        self.effect_badge.setText(f"{eff} · {self.state.color.upper()}")

    def select_effect(self, key: str):
        if key == "per_key" and not self.state.per_key:
            for k in core.KEYS:
                rgb = self.keyboard._colors[k.led]
                self.state.per_key[k.led] = core.rgb_to_hex(rgb)
        self.effectSelected.emit(key)

    def _sync_opt_panel(self, effect: str):
        mapping = {
            "gradient": 1,
            "breathing": 2,
            "pulse": 2,
            "rainbow": 3,
            "rainbow_wave": 3,
            "reactive": 4,
            "sysmon": 5,
            "per_key": 6,
            "screen": 7,
            "music": 7,
        }
        self.opt_stack.setCurrentIndex(mapping.get(effect, 0))

    # -- Per-key painting ------------------------------------------------
    def _on_key_clicked(self, led: int):
        if self.state.effect != "per_key" or led not in core.KEY_LED_SET:
            return
        current = self.state.per_key.get(led, self.state.color)
        colour = QColorDialog.getColor(QColor(current), self, f"Key Color (LED 0x{led:02X})")
        if not colour.isValid():
            return
        self._undo.append(dict(self.state.per_key))
        if len(self._undo) > 20:
            self._undo.pop(0)
        self.state.per_key[led] = colour.name()
        self.paint_count.setText(f"{len(self.state.per_key)} keys painted")
        self.keyboard.refresh_now()

    def _paint_all(self):
        self._undo.append(dict(self.state.per_key))
        for k in core.KEYS:
            self.state.per_key[k.led] = self.state.color
        self.paint_count.setText(f"{len(self.state.per_key)} keys painted")
        self.keyboard.refresh_now()

    def _undo_paint(self):
        if self._undo:
            self.state.per_key = self._undo.pop()
            self.paint_count.setText(f"{len(self.state.per_key)} keys painted")
            self.keyboard.refresh_now()

    def _clear_paint(self):
        self._undo.append(dict(self.state.per_key))
        self.state.per_key = {}
        self.paint_count.setText("0 keys painted")
        self.keyboard.refresh_now()

    # -- State sync ------------------------------------------------------
    def apply_state_to_ui(self):
        self._syncing = True
        self.bright.setValue(self.state.brightness)
        self.speed.setValue(self.state.speed)
        self.bright_value.setText(f"{self.state.brightness}%")
        self.speed_value.setText(f"{self.state.speed}%")

        colour = QColor(self.state.color)
        self.wheel.set_color(colour)
        self.hex_edit.setText(self.state.color.upper())
        for spin, part in zip(self.rgb_spins, (colour.red(), colour.green(), colour.blue())):
            spin.setValue(part)
        h, s, v, _ = colour.getHsv()
        self.hsv_spins[0].setValue(max(0, h))
        self.hsv_spins[1].setValue(int(round(s / 2.55)))
        self.hsv_spins[2].setValue(int(round(v / 2.55)))

        self.bmin_spin.setValue(self.state.breath_min)
        self.bmax_spin.setValue(self.state.breath_max)
        for combo, val in (
            (self.grad_dir_combo, self.state.direction),
            (self.flow_dir_combo, self.state.direction),
            (self.curve_combo, self.state.breath_curve),
            (self.reactive_combo, self.state.reactive_mode),
            (self.sysmon_combo, self.state.sysmon_metric),
        ):
            idx = combo.findData(val)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self._syncing = False

        btn = self.mode_buttons.get(self.state.effect)
        if btn is not None:
            btn.setChecked(True)
        self._sync_opt_panel(self.state.effect)
        self.paint_count.setText(f"{len(self.state.per_key)} keys painted")
        self._update_primary_swatches()
        self._update_secondary_swatches()
        self._update_badge()
        self.keyboard.refresh_now()

    def apply_palette(self, tokens: dict[str, str]):
        self._palette_tokens = tokens
        self.keyboard.set_palette(tokens)
        self.reactive_toggle.set_palette_colors(tokens["accent"], tokens["border"], tokens["text"])
        self._update_primary_swatches()
        self._update_secondary_swatches()
        self._refresh_recent_swatches()
