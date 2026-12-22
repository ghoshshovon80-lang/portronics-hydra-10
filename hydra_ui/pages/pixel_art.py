"""Pixel Art & Shape Studio page: custom painter, preset shapes, animations & JSON/image I/O."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QColorDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import pixel_art as pa
from hydra_ui.widgets.icons import SpinIconButton
from hydra_ui.widgets.pixel_canvas import MiniShapeThumb, PixelCanvasWidget
from hydra_ui.widgets.toggle_switch import ToggleSwitch


class _PresetCard(QFrame):
    """Clickable dark-mode card with miniature Hydra 10 keyboard thumbnail."""

    clicked = Signal()

    def __init__(self, design: pa.PixelArtDesign, parent=None):
        super().__init__(parent)
        self.design = design
        self._tokens: dict[str, str] = {}
        self.setObjectName("SubCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setCursor(Qt.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 5)
        lay.setSpacing(4)

        preview_frame = design.frames[0]
        if design.mode == "scroll_text":
            preview_frame = pa.render_text_to_frame(
                design.scroll_text or design.name, design.fg_color, design.bg_color, center=True
            )
        self.thumb = MiniShapeThumb(preview_frame)
        lay.addWidget(self.thumb)

        row = QHBoxLayout()
        row.setContentsMargins(1, 0, 1, 0)
        row.setSpacing(4)
        self.name_lbl = QLabel(design.name)
        self.name_lbl.setStyleSheet("font-size: 11px; font-weight: 600;")
        self.name_lbl.setMinimumWidth(0)
        row.addWidget(self.name_lbl, 1)

        tag_text = "ANIM" if design.mode in ("frames", "scroll_text") else (
            "PULSE" if design.mode == "heartbeat" else (
                "WIPE" if design.mode == "reveal" else "STATIC"
            )
        )
        self.tag_lbl = QLabel(tag_text)
        self.tag_lbl.setObjectName("Faint")
        self.tag_lbl.setStyleSheet("font-size: 9px; font-weight: 700;")
        row.addWidget(self.tag_lbl)
        lay.addLayout(row)

    def apply_palette(self, tokens: dict[str, str], selected: bool = False) -> None:
        self._tokens = tokens
        self.thumb.set_palette_colors(tokens["input"], tokens["hover"], tokens["border"])
        border = tokens["accent"] if selected else tokens["border"]
        bg = tokens["selection"] if selected else tokens["panel2"]
        self.setStyleSheet(
            f"_PresetCard {{ background: {bg}; border: 1px solid {border}; border-radius: 10px; }}"
            f"_PresetCard:hover {{ border-color: {tokens['accent']}; background: {tokens['hover']}; }}"
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class PixelArtPage(QWidget):
    """Flagship Pixel Art & Shape Studio page."""

    applyRequested = Signal(bool)        # True = Apply & activate, False = Stop
    livePreviewToggled = Signal(bool)    # True = stream live edits over HID
    animationStateChanged = Signal()     # Notify MainWindow to sync Always-Wake / static hint

    def __init__(
        self,
        state: core.LightingState,
        art_engine: pa.PixelArtEngine,
        parent=None,
    ):
        super().__init__(parent)
        self.state = state
        self.art_engine = art_engine
        self._tokens: dict[str, str] = {}
        self._syncing = False

        # Working design state
        self._design: pa.PixelArtDesign = pa.list_builtin_presets()[0].clone(builtin=False)
        self._current_frame_idx: int = 0
        self._active_category: str = "All"
        self._selected_preset_key: str = "builtin:Heart"
        self._applied_active: bool = False
        self._live_preview: bool = False
        self._anim_preview: bool = False
        self._undo_stack: list[dict[int, str]] = []
        self._redo_stack: list[dict[int, str]] = []

        self._preset_cards: list[tuple[str, _PresetCard]] = []
        self._frame_btns: list[tuple[QPushButton, MiniShapeThumb]] = []

        self._anim_t0 = time.perf_counter()
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(45)
        self._anim_timer.timeout.connect(self._tick_anim_preview)

        self._build_ui()
        self._push_design_to_engine()
        self._sync_ui_from_design()
        self._rebuild_preset_grid()
        self._update_status_badge()

    # ------------------------------------------------------------------
    # Public status helpers used by MainWindow
    # ------------------------------------------------------------------
    def is_active(self) -> bool:
        """True while a shape/animation is applied to the keyboard or live streaming."""
        return self._applied_active or self._live_preview

    def set_applied_active(self, active: bool) -> None:
        self._applied_active = bool(active)
        self.apply_btn.setText("Stop Shape" if active else "Apply to Keyboard")
        self.apply_btn.setProperty("role", "danger" if active else "primary")
        self.apply_btn.style().unpolish(self.apply_btn)
        self.apply_btn.style().polish(self.apply_btn)
        self._update_status_badge()
        self.animationStateChanged.emit()

    def set_live_preview_state(self, enabled: bool) -> None:
        self._live_preview = bool(enabled)
        self.art_engine.set_live_preview(self._live_preview)
        self.canvas.set_live_preview(self._live_preview)
        if self.live_toggle.isChecked() != self._live_preview:
            self.live_toggle.blockSignals(True)
            self.live_toggle.setChecked(self._live_preview)
            self.live_toggle.blockSignals(False)
        self._update_status_badge()

    def shutdown(self) -> None:
        self._anim_timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._anim_preview:
            self._anim_t0 = time.perf_counter()
            self._anim_timer.start()

    def hideEvent(self, event) -> None:
        self._anim_timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------------
    # UI Layout
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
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
        root.setContentsMargins(2, 2, 10, 8)
        root.setSpacing(12)

        # ---- Header ----
        head = QHBoxLayout()
        head.setSpacing(10)
        tbox = QVBoxLayout()
        tbox.setSpacing(1)
        title = QLabel("Pixel Art & Shape Studio")
        title.setObjectName("PageTitle")
        sub = QLabel(
            "Paint 68-key shapes & animate loops over transient HID (0x08 / 0x88)"
        )
        sub.setObjectName("Muted")
        sub.setWordWrap(True)
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head.addLayout(tbox, 1)

        self.status_badge = QLabel("Standby")
        self.status_badge.setObjectName("BadgeNeutral")
        head.addWidget(self.status_badge)

        self.apply_btn = QPushButton("Apply to Keyboard")
        self.apply_btn.setProperty("role", "primary")
        self.apply_btn.setMinimumHeight(34)
        self.apply_btn.setMinimumWidth(140)
        self.apply_btn.setCursor(Qt.PointingHandCursor)
        self.apply_btn.clicked.connect(self._on_apply_clicked)
        head.addWidget(self.apply_btn)

        self.reset_btn = SpinIconButton(kind="reset", feedback_text="Reset!", size=32)
        self.reset_btn.setToolTip("Reset Pixel Art Studio to default Heart preset")
        self.reset_btn.clicked.connect(self.reset_to_default)
        head.addWidget(self.reset_btn)
        root.addLayout(head)

        # ---- Hero Canvas Card ----
        hero = QFrame()
        hero.setObjectName("HeroCard")
        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(14, 12, 14, 12)
        h_lay.setSpacing(10)

        self.canvas = PixelCanvasWidget()
        self.canvas.strokeStarted.connect(self._on_stroke_started)
        self.canvas.pixelChanged.connect(self._on_pixel_changed)
        self.canvas.frameReplaced.connect(self._on_frame_replaced)
        self.canvas.colorPicked.connect(self._on_color_picked)
        h_lay.addWidget(self.canvas)

        # Single spacious toolbar row (guaranteed to fit comfortably at 1120px+)
        bar = QHBoxLayout()
        bar.setSpacing(6)

        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self.tool_btns: dict[str, QPushButton] = {}
        for key, label, tip in (
            ("brush", "Brush", "Paint keys (click or drag)"),
            ("eraser", "Eraser", "Revert key to background color (or right-click any key)"),
            ("fill", "Fill", "Replace all keys matching the clicked color"),
            ("eyedropper", "Picker", "Pick foreground color (right-click for background)"),
        ):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("role", "pill")
            btn.setStyleSheet("padding: 5px 11px;")
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, t=key: self._set_tool(t))
            self.tool_group.addButton(btn)
            self.tool_btns[key] = btn
            bar.addWidget(btn)
        self.tool_btns["brush"].setChecked(True)

        bar.addSpacing(4)
        self.undo_btn = QPushButton("Undo")
        self.undo_btn.setProperty("role", "ghost")
        self.undo_btn.setStyleSheet("padding: 5px 10px;")
        self.undo_btn.setToolTip("Undo last stroke")
        self.undo_btn.clicked.connect(self._undo)
        bar.addWidget(self.undo_btn)

        self.redo_btn = QPushButton("Redo")
        self.redo_btn.setProperty("role", "ghost")
        self.redo_btn.setStyleSheet("padding: 5px 10px;")
        self.redo_btn.setToolTip("Redo undone stroke")
        self.redo_btn.clicked.connect(self._redo)
        bar.addWidget(self.redo_btn)

        self.clear_btn = QPushButton("Clear")
        self.clear_btn.setProperty("role", "ghost")
        self.clear_btn.setStyleSheet("padding: 5px 10px;")
        self.clear_btn.setToolTip("Clear current frame to active background color")
        self.clear_btn.clicked.connect(self._clear_frame)
        bar.addWidget(self.clear_btn)

        bar.addStretch(1)

        lp_lbl = QLabel("Live Preview")
        lp_lbl.setObjectName("Muted")
        bar.addWidget(lp_lbl)
        self.live_toggle = ToggleSwitch(checked=False)
        self.live_toggle.setToolTip("Stream every brush stroke live to the physical keyboard")
        self.live_toggle.toggled.connect(self._on_live_toggled)
        bar.addWidget(self.live_toggle)

        h_lay.addLayout(bar)
        root.addWidget(hero)

        # ---- 2-Column Studio Body ----
        cols = QHBoxLayout()
        cols.setSpacing(12)
        left_col = self._build_left_column()
        right_col = self._build_right_column()
        cols.addWidget(left_col, 1)
        cols.addWidget(right_col, 1)
        root.addLayout(cols)
        root.addStretch(1)

    def _build_left_column(self) -> QWidget:
        wrap = QWidget()
        wrap.setMinimumWidth(0)
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ---- Colors Card ----
        c_card = QFrame()
        c_card.setObjectName("Card")
        c_lay = QVBoxLayout(c_card)
        c_lay.setContentsMargins(16, 14, 16, 14)
        c_lay.setSpacing(10)

        c_head = QHBoxLayout()
        c_title = QLabel("Colors & Background")
        c_title.setObjectName("SectionTitle")
        c_head.addWidget(c_title)
        c_head.addStretch(1)
        self.fill_bg_btn = QPushButton("Fill Background")
        self.fill_bg_btn.setProperty("role", "ghost")
        self.fill_bg_btn.setToolTip("Apply Background color to unpainted/background keys")
        self.fill_bg_btn.clicked.connect(self._fill_background)
        c_head.addWidget(self.fill_bg_btn)
        c_lay.addLayout(c_head)

        pick_row = QHBoxLayout()
        pick_row.setSpacing(12)

        # Foreground picker
        fg_box = QHBoxLayout()
        fg_box.setSpacing(6)
        fg_lbl = QLabel("FG")
        fg_lbl.setObjectName("Muted")
        fg_box.addWidget(fg_lbl)
        self.fg_swatch = QPushButton()
        self.fg_swatch.setProperty("role", "swatch")
        self.fg_swatch.setFixedSize(44, 26)
        self.fg_swatch.setCursor(Qt.PointingHandCursor)
        self.fg_swatch.clicked.connect(lambda: self._pick_color_dialog(False))
        fg_box.addWidget(self.fg_swatch)
        self.fg_hex = QLineEdit("#ff1e32")
        self.fg_hex.setMaxLength(7)
        self.fg_hex.setFixedWidth(82)
        self.fg_hex.editingFinished.connect(lambda: self._on_hex_edited(False))
        fg_box.addWidget(self.fg_hex)
        pick_row.addLayout(fg_box)

        pick_row.addStretch(1)

        # Background picker
        bg_box = QHBoxLayout()
        bg_box.setSpacing(6)
        bg_lbl = QLabel("BG")
        bg_lbl.setObjectName("Muted")
        bg_box.addWidget(bg_lbl)
        self.bg_swatch = QPushButton()
        self.bg_swatch.setProperty("role", "swatch")
        self.bg_swatch.setFixedSize(44, 26)
        self.bg_swatch.setCursor(Qt.PointingHandCursor)
        self.bg_swatch.clicked.connect(lambda: self._pick_color_dialog(True))
        bg_box.addWidget(self.bg_swatch)
        self.bg_hex = QLineEdit("#b8c4d8")
        self.bg_hex.setMaxLength(7)
        self.bg_hex.setFixedWidth(82)
        self.bg_hex.editingFinished.connect(lambda: self._on_hex_edited(True))
        bg_box.addWidget(self.bg_hex)
        pick_row.addLayout(bg_box)
        c_lay.addLayout(pick_row)

        sw_lbl = QLabel("Quick Palette Swatches (Left-click: FG · Right-click: BG)")
        sw_lbl.setObjectName("Faint")
        sw_lbl.setWordWrap(True)
        c_lay.addWidget(sw_lbl)

        sw_row = QHBoxLayout()
        sw_row.setSpacing(5)
        for name, hex_c in pa.QUICK_SWATCHES:
            btn = QPushButton()
            btn.setProperty("role", "swatch")
            btn.setFixedSize(24, 22)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(f"{name} ({hex_c.upper()})")
            btn.setContextMenuPolicy(Qt.CustomContextMenu)
            btn.setStyleSheet(f"background: {hex_c}; border: 1px solid #2A2F3A; border-radius: 6px;")
            btn.clicked.connect(lambda _c=False, v=hex_c: self._set_fg_color(v))
            btn.customContextMenuRequested.connect(lambda _pos, v=hex_c: self._set_bg_color(v))
            sw_row.addWidget(btn)
        sw_row.addStretch(1)
        c_lay.addLayout(sw_row)
        lay.addWidget(c_card)

        # ---- Animation & Playback Card ----
        a_card = QFrame()
        a_card.setObjectName("Card")
        a_lay = QVBoxLayout(a_card)
        a_lay.setContentsMargins(16, 14, 16, 14)
        a_lay.setSpacing(10)

        a_head = QHBoxLayout()
        a_title = QLabel("Animation & Playback")
        a_title.setObjectName("SectionTitle")
        a_head.addWidget(a_title)
        a_head.addStretch(1)
        pv_lbl = QLabel("Preview Motion")
        pv_lbl.setObjectName("Faint")
        a_head.addWidget(pv_lbl)
        self.anim_preview_toggle = ToggleSwitch(checked=False)
        self.anim_preview_toggle.setToolTip("Preview animation directly on the virtual canvas above")
        self.anim_preview_toggle.toggled.connect(self._on_anim_preview_toggled)
        a_head.addWidget(self.anim_preview_toggle)
        a_lay.addLayout(a_head)

        mode_grid = QGridLayout()
        # Compact horizontal margins inside Pixel Art Studio
        mode_grid.setHorizontalSpacing(5)
        mode_grid.setVerticalSpacing(5)
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_btns: dict[str, QPushButton] = {}
        for idx, (mkey, mlabel) in enumerate(pa.ANIM_MODES):
            btn = QPushButton(mlabel)
            btn.setCheckable(True)
            btn.setProperty("role", "mode")
            btn.setStyleSheet("padding: 6px 8px; text-align: center;")
            btn.setMinimumHeight(30)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, m=mkey: self._set_anim_mode(m))
            self.mode_group.addButton(btn)
            self.mode_btns[mkey] = btn
            mode_grid.addWidget(btn, idx // 3, idx % 3)
        a_lay.addLayout(mode_grid)

        # FPS / Speed Slider
        sp_head = QHBoxLayout()
        sp_head.addWidget(QLabel("FPS / Animation Speed"))
        sp_head.addStretch(1)
        self.fps_lbl = QLabel("4.0 FPS")
        self.fps_lbl.setObjectName("Mono")
        sp_head.addWidget(self.fps_lbl)
        a_lay.addLayout(sp_head)

        self.fps_slider = QSlider(Qt.Horizontal)
        self.fps_slider.setRange(10, 150)  # 1.0 .. 15.0 FPS
        self.fps_slider.setValue(40)
        self.fps_slider.valueChanged.connect(self._on_fps_changed)
        a_lay.addWidget(self.fps_slider)

        # Contextual animation options
        self.anim_stack = QStackedWidget()
        self.anim_stack.setStyleSheet("background: transparent;")
        # 0: static/heartbeat/reveal tip
        tip_w = QWidget()
        tip_w.setStyleSheet("background: transparent;")
        tw_lay = QVBoxLayout(tip_w)
        tw_lay.setContentsMargins(0, 2, 0, 0)
        self.anim_tip_lbl = QLabel(
            "Heartbeat breathes foreground keys gently over a steady background. "
            "Reveal wipes the background on first, then fades in the shape."
        )
        self.anim_tip_lbl.setObjectName("Muted")
        self.anim_tip_lbl.setWordWrap(True)
        tw_lay.addWidget(self.anim_tip_lbl)
        self.anim_stack.addWidget(tip_w)

        # 1: frame-by-frame loop (2-4 keyframes)
        fr_w = QWidget()
        fr_w.setStyleSheet("background: transparent;")
        fr_lay = QVBoxLayout(fr_w)
        fr_lay.setContentsMargins(0, 2, 0, 0)
        fr_lay.setSpacing(8)
        self.frame_strip_row = QHBoxLayout()
        self.frame_strip_row.setSpacing(6)
        fr_lay.addLayout(self.frame_strip_row)

        fr_btns = QHBoxLayout()
        fr_btns.setSpacing(6)
        self.add_frame_btn = QPushButton("+ Add Frame")
        self.add_frame_btn.clicked.connect(self._add_frame)
        self.dup_frame_btn = QPushButton("Duplicate")
        self.dup_frame_btn.clicked.connect(self._duplicate_frame)
        self.del_frame_btn = QPushButton("Delete Frame")
        self.del_frame_btn.clicked.connect(self._delete_frame)
        fr_btns.addWidget(self.add_frame_btn)
        fr_btns.addWidget(self.dup_frame_btn)
        fr_btns.addWidget(self.del_frame_btn)
        fr_btns.addStretch(1)
        fr_lay.addLayout(fr_btns)
        self.anim_stack.addWidget(fr_w)

        # 2: scroll text input
        tx_w = QWidget()
        tx_w.setStyleSheet("background: transparent;")
        tx_lay = QVBoxLayout(tx_w)
        tx_lay.setContentsMargins(0, 2, 0, 0)
        tx_lay.setSpacing(6)
        tx_row = QHBoxLayout()
        tx_row.addWidget(QLabel("Scroll Text"))
        self.scroll_text_edit = QLineEdit("HI")
        self.scroll_text_edit.setMaxLength(32)
        self.scroll_text_edit.setPlaceholderText("e.g. HI, GG, LOVE, HYDRA")
        self.scroll_text_edit.textChanged.connect(self._on_scroll_text_changed)
        tx_row.addWidget(self.scroll_text_edit, 1)
        self.stamp_text_btn = QPushButton("Stamp to Grid")
        self.stamp_text_btn.setProperty("role", "ghost")
        self.stamp_text_btn.setToolTip("Copy centered text pixels into the editable canvas frame")
        self.stamp_text_btn.clicked.connect(self._stamp_text_to_grid)
        tx_row.addWidget(self.stamp_text_btn)
        tx_lay.addLayout(tx_row)
        tx_note = QLabel("Text renders on rows 0–3 for crisp legibility above the 6.25u Spacebar.")
        tx_note.setObjectName("Faint")
        tx_note.setWordWrap(True)
        tx_lay.addWidget(tx_note)
        self.anim_stack.addWidget(tx_w)

        from PySide6.QtWidgets import QSizePolicy
        self.anim_stack.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        a_lay.addWidget(self.anim_stack)
        lay.addWidget(a_card)
        lay.addStretch(1)
        return wrap

    def _build_right_column(self) -> QWidget:
        wrap = QWidget()
        wrap.setMinimumWidth(0)
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ---- Preset Library Card ----
        p_card = QFrame()
        p_card.setObjectName("Card")
        p_lay = QVBoxLayout(p_card)
        p_lay.setContentsMargins(16, 14, 16, 14)
        p_lay.setSpacing(10)

        p_head = QHBoxLayout()
        p_title = QLabel("Preset Shape Library")
        p_title.setObjectName("SectionTitle")
        p_head.addWidget(p_title)
        p_head.addStretch(1)
        self.preset_count_lbl = QLabel("")
        self.preset_count_lbl.setObjectName("Mono")
        p_head.addWidget(self.preset_count_lbl)
        p_lay.addLayout(p_head)

        # Category filter tabs (compact single-line labels)
        cat_labels = {
            "All": "All",
            "Love & Emojis": "Emojis",
            "Pop & Gaming": "Gaming",
            "Symbols & Text": "Symbols",
            "Custom": "Custom",
        }
        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.cat_group = QButtonGroup(self)
        self.cat_group.setExclusive(True)
        for cat in pa.PRESET_CATEGORIES:
            btn = QPushButton(cat_labels.get(cat, cat))
            btn.setCheckable(True)
            btn.setProperty("role", "subtab")
            btn.setStyleSheet("padding: 4px 8px;")
            btn.setToolTip(cat)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, c=cat: self._set_category(c))
            self.cat_group.addButton(btn)
            tabs.addWidget(btn)
            if cat == "All":
                btn.setChecked(True)
        tabs.addStretch(1)
        p_lay.addLayout(tabs)

        # Scrollable grid of clickable thumbnail cards
        self.preset_scroll = QScrollArea()
        self.preset_scroll.setWidgetResizable(True)
        self.preset_scroll.setFrameShape(QFrame.NoFrame)
        self.preset_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.preset_scroll.setMinimumHeight(230)
        self.preset_scroll.setMaximumHeight(280)

        self.preset_grid_host = QWidget()
        self.preset_grid_host.setStyleSheet("background: transparent;")
        self.preset_grid = QGridLayout(self.preset_grid_host)
        self.preset_grid.setContentsMargins(0, 2, 6, 4)
        self.preset_grid.setHorizontalSpacing(8)
        self.preset_grid.setVerticalSpacing(8)
        self.preset_scroll.setWidget(self.preset_grid_host)
        p_lay.addWidget(self.preset_scroll)
        lay.addWidget(p_card)

        # ---- Persistence, Sharing & Image Import Card ----
        io_card = QFrame()
        io_card.setObjectName("Card")
        io_lay = QVBoxLayout(io_card)
        io_lay.setContentsMargins(16, 14, 16, 14)
        io_lay.setSpacing(10)

        io_title = QLabel("Save, Share & Image Import")
        io_title.setObjectName("SectionTitle")
        io_lay.addWidget(io_title)

        row1 = QHBoxLayout()
        row1.setSpacing(8)
        save_btn = QPushButton("Save Shape")
        save_btn.setProperty("role", "primary")
        save_btn.clicked.connect(self._save_custom)
        row1.addWidget(save_btn)

        self.del_custom_btn = QPushButton("Delete Custom")
        self.del_custom_btn.setProperty("role", "danger")
        self.del_custom_btn.clicked.connect(self._delete_custom)
        row1.addWidget(self.del_custom_btn)
        io_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        imp_json_btn = QPushButton("Import JSON")
        imp_json_btn.clicked.connect(self._import_json)
        row2.addWidget(imp_json_btn)

        exp_json_btn = QPushButton("Export JSON")
        exp_json_btn.clicked.connect(self._export_json)
        row2.addWidget(exp_json_btn)

        imp_img_btn = QPushButton("Import Image")
        imp_img_btn.setToolTip("Downsample a small PNG/JPG icon onto the 68-key LED matrix")
        imp_img_btn.clicked.connect(self._import_image)
        row2.addWidget(imp_img_btn)
        io_lay.addLayout(row2)

        io_note = QLabel(
            f"Custom shapes are stored in JSON format under {pa.STORAGE_DIR.name}/ inside your app directory."
        )
        io_note.setObjectName("Faint")
        io_note.setWordWrap(True)
        io_lay.addWidget(io_note)
        lay.addWidget(io_card)
        lay.addStretch(1)
        return wrap

    # ------------------------------------------------------------------
    # State Sync & Engine Push
    # ------------------------------------------------------------------
    def _push_design_to_engine(self) -> None:
        self.art_engine.set_editor_design(self._design)
        if self._live_preview or self._applied_active:
            self.state.pixel_art_is_static = self.art_engine.is_static_output()
        if self._anim_preview:
            self._anim_t0 = time.perf_counter()

    def _sync_ui_from_design(self) -> None:
        self._syncing = True
        self._current_frame_idx = max(0, min(len(self._design.frames) - 1, self._current_frame_idx))
        self.canvas.set_colors(self._design.fg_color, self._design.bg_color)
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self.fg_hex.setText(self._design.fg_color.upper())
        self.bg_hex.setText(self._design.bg_color.upper())
        self._update_color_swatches()

        btn = self.mode_btns.get(self._design.mode)
        if btn is not None:
            btn.setChecked(True)

        self.fps_slider.setValue(int(round(self._design.fps * 10)))
        self.fps_lbl.setText(f"{self._design.fps:.1f} FPS")
        self.scroll_text_edit.setText(self._design.scroll_text)

        if self._design.mode == "frames":
            self.anim_stack.setCurrentIndex(1)
        elif self._design.mode == "scroll_text":
            self.anim_stack.setCurrentIndex(2)
        else:
            self.anim_stack.setCurrentIndex(0)

        self.del_custom_btn.setEnabled(self._selected_preset_key.startswith("custom:"))
        self._syncing = False
        self._rebuild_frame_strip()
        self._update_undo_buttons()

    def _update_color_swatches(self) -> None:
        border = self._tokens.get("border", "#272C37")
        self.fg_swatch.setStyleSheet(
            f"background: {self._design.fg_color}; border: 1px solid {border}; border-radius: 6px;"
        )
        self.bg_swatch.setStyleSheet(
            f"background: {self._design.bg_color}; border: 1px solid {border}; border-radius: 6px;"
        )

    def _update_undo_buttons(self) -> None:
        self.undo_btn.setEnabled(bool(self._undo_stack))
        self.redo_btn.setEnabled(bool(self._redo_stack))

    def _update_status_badge(self) -> None:
        if self._applied_active and self._live_preview:
            text, obj = "● Shape Active · Live Preview ON", "BadgeConnected"
        elif self._applied_active:
            text, obj = "● Shape Active", "BadgeConnected"
        elif self._live_preview:
            text, obj = "● Live Preview ON", "BadgeConnected"
        else:
            text, obj = "Standby", "BadgeNeutral"
        self.status_badge.setText(text)
        self.status_badge.setObjectName(obj)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

    # ------------------------------------------------------------------
    # Canvas Editing & Undo/Redo
    # ------------------------------------------------------------------
    def _set_tool(self, tool: str) -> None:
        self.canvas.set_tool(tool)
        if tool in ("brush", "eraser", "fill") and self._anim_preview:
            self.anim_preview_toggle.setChecked(False)

    def _push_undo(self) -> None:
        snap = dict(self._design.frames[self._current_frame_idx])
        self._undo_stack.append(snap)
        if len(self._undo_stack) > 40:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_buttons()

    def _on_stroke_started(self) -> None:
        if self._anim_preview:
            self.anim_preview_toggle.setChecked(False)
        self._push_undo()

    def _on_pixel_changed(self, led: int, hex_color: str) -> None:
        self._design.frames[self._current_frame_idx][led] = hex_color
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()

    def _on_frame_replaced(self, new_frame: dict) -> None:
        self._design.frames[self._current_frame_idx] = pa.sanitize_frame(new_frame, self._design.bg_color)
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()

    def _on_color_picked(self, hex_color: str, is_bg: bool) -> None:
        if is_bg:
            self._set_bg_color(hex_color)
        else:
            self._set_fg_color(hex_color)
            self.tool_btns["brush"].setChecked(True)
            self.canvas.set_tool("brush")

    def _undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(dict(self._design.frames[self._current_frame_idx]))
        self._design.frames[self._current_frame_idx] = self._undo_stack.pop()
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()
        self._update_undo_buttons()

    def _redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(dict(self._design.frames[self._current_frame_idx]))
        self._design.frames[self._current_frame_idx] = self._redo_stack.pop()
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()
        self._update_undo_buttons()

    def _clear_frame(self) -> None:
        self._push_undo()
        self._design.frames[self._current_frame_idx] = pa.empty_frame(self._design.bg_color)
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()

    # ------------------------------------------------------------------
    # Colors
    # ------------------------------------------------------------------
    def _set_fg_color(self, hex_c: str) -> None:
        norm = pa._norm_hex(hex_c, self._design.fg_color)
        self._design.fg_color = norm
        self.fg_hex.setText(norm.upper())
        self.canvas.set_colors(self._design.fg_color, self._design.bg_color)
        self._update_color_swatches()
        self._push_design_to_engine()

    def _set_bg_color(self, hex_c: str) -> None:
        norm = pa._norm_hex(hex_c, self._design.bg_color)
        self._design.bg_color = norm
        self.bg_hex.setText(norm.upper())
        self.canvas.set_colors(self._design.fg_color, self._design.bg_color)
        self._update_color_swatches()
        self._push_design_to_engine()

    def _fill_background(self) -> None:
        self._push_undo()
        old_bg = self._design.bg_color
        frame = self._design.frames[self._current_frame_idx]
        # Replace existing background keys; if whole frame is uniform, fill entire grid
        replaced = 0
        for k in core.KEYS:
            if frame.get(k.led, old_bg) == old_bg:
                frame[k.led] = self._design.bg_color
                replaced += 1
        if replaced == 0:
            self._design.frames[self._current_frame_idx] = pa.empty_frame(self._design.bg_color)
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()

    def _pick_color_dialog(self, is_bg: bool) -> None:
        cur = self._design.bg_color if is_bg else self._design.fg_color
        title = "Select Background Color" if is_bg else "Select Foreground Color"
        c = QColorDialog.getColor(QColor(cur), self, title)
        if not c.isValid():
            return
        if is_bg:
            old_bg = self._design.bg_color
            new_bg = c.name().lower()
            self._push_undo()
            self._design.bg_color = new_bg
            for f in self._design.frames:
                for k in core.KEYS:
                    if f.get(k.led) == old_bg:
                        f[k.led] = new_bg
            self.bg_hex.setText(new_bg.upper())
            self.canvas.set_colors(self._design.fg_color, new_bg)
            self.canvas.set_frame(self._design.frames[self._current_frame_idx])
            self._update_color_swatches()
            self._refresh_current_frame_thumb()
            self._push_design_to_engine()
        else:
            self._set_fg_color(c.name())

    def _on_hex_edited(self, is_bg: bool) -> None:
        if self._syncing:
            return
        edit = self.bg_hex if is_bg else self.fg_hex
        val = edit.text().strip()
        if not val.startswith("#"):
            val = "#" + val
        c = QColor(val)
        if not c.isValid():
            edit.setText((self._design.bg_color if is_bg else self._design.fg_color).upper())
            return
        if is_bg:
            old_bg = self._design.bg_color
            new_bg = c.name().lower()
            self._push_undo()
            self._design.bg_color = new_bg
            for f in self._design.frames:
                for k in core.KEYS:
                    if f.get(k.led) == old_bg:
                        f[k.led] = new_bg
            self.canvas.set_colors(self._design.fg_color, new_bg)
            self.canvas.set_frame(self._design.frames[self._current_frame_idx])
            self._update_color_swatches()
            self._refresh_current_frame_thumb()
            self._push_design_to_engine()
        else:
            self._set_fg_color(c.name())

    # ------------------------------------------------------------------
    # Animation & Keyframes
    # ------------------------------------------------------------------
    def _set_anim_mode(self, mode: str) -> None:
        self._design.mode = mode
        if mode == "frames" and len(self._design.frames) < 2:
            self._design.frames.append(dict(self._design.frames[0]))
        if mode == "frames":
            self.anim_stack.setCurrentIndex(1)
            self._rebuild_frame_strip()
        elif mode == "scroll_text":
            self.anim_stack.setCurrentIndex(2)
        else:
            self.anim_stack.setCurrentIndex(0)
        self._push_design_to_engine()
        self.animationStateChanged.emit()

    def _on_fps_changed(self, value: int) -> None:
        fps = value / 10.0
        self._design.fps = fps
        self.fps_lbl.setText(f"{fps:.1f} FPS")
        if not self._syncing:
            self._push_design_to_engine()

    def _on_scroll_text_changed(self, txt: str) -> None:
        self._design.scroll_text = txt
        if not self._syncing:
            self._push_design_to_engine()

    def _stamp_text_to_grid(self) -> None:
        self._push_undo()
        fmap = pa.render_text_to_frame(
            self._design.scroll_text or "HI",
            self._design.fg_color,
            self._design.bg_color,
            center=True,
        )
        self._design.frames[self._current_frame_idx] = fmap
        self.canvas.set_frame(fmap)
        self._refresh_current_frame_thumb()
        self._push_design_to_engine()

    def _on_anim_preview_toggled(self, enabled: bool) -> None:
        self._anim_preview = bool(enabled)
        if self._anim_preview:
            self._anim_t0 = time.perf_counter()
            if self.isVisible():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()
            self.canvas.set_display_colors(None)
            self.canvas.set_frame(self._design.frames[self._current_frame_idx])

    def _tick_anim_preview(self) -> None:
        if not self._anim_preview or not self.isVisible():
            return
        t_ms = (time.perf_counter() - self._anim_t0) * 1000.0
        colors = self.art_engine.sample_design(self._design, t_ms)
        self.canvas.set_display_colors(colors)

    def _rebuild_frame_strip(self) -> None:
        while self.frame_strip_row.count():
            item = self.frame_strip_row.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._frame_btns.clear()

        border = self._tokens.get("border", "#272C37")
        accent = self._tokens.get("accent", "#22d3ee")
        inp = self._tokens.get("input", "#12151B")
        hov = self._tokens.get("hover", "#242936")

        for idx, frame in enumerate(self._design.frames):
            slot = QFrame()
            sel = idx == self._current_frame_idx
            slot.setStyleSheet(
                f"QFrame {{ background: {inp}; border: 1.5px solid {accent if sel else border}; border-radius: 8px; }}"
            )
            sl = QVBoxLayout(slot)
            sl.setContentsMargins(4, 4, 4, 3)
            sl.setSpacing(2)
            thumb = MiniShapeThumb(frame)
            thumb.setFixedSize(96, 30)
            thumb.set_palette_colors(inp, hov, border)
            sl.addWidget(thumb)

            btn = QPushButton(f"Frame {idx + 1}")
            btn.setProperty("role", "subtab")
            btn.setCheckable(True)
            btn.setChecked(sel)
            btn.clicked.connect(lambda _c=False, i=idx: self._select_frame(i))
            sl.addWidget(btn)
            self._frame_btns.append((btn, thumb))
            self.frame_strip_row.addWidget(slot)
        self.frame_strip_row.addStretch(1)

        self.add_frame_btn.setEnabled(len(self._design.frames) < pa.MAX_FRAMES)
        self.dup_frame_btn.setEnabled(len(self._design.frames) < pa.MAX_FRAMES)
        self.del_frame_btn.setEnabled(len(self._design.frames) > 1)

    def _refresh_current_frame_thumb(self) -> None:
        if 0 <= self._current_frame_idx < len(self._frame_btns):
            _btn, thumb = self._frame_btns[self._current_frame_idx]
            thumb.set_frame(self._design.frames[self._current_frame_idx])

    def _select_frame(self, idx: int) -> None:
        if 0 <= idx < len(self._design.frames):
            self._current_frame_idx = idx
            self.canvas.set_frame(self._design.frames[idx])
            self._undo_stack.clear()
            self._redo_stack.clear()
            self._update_undo_buttons()
            self._rebuild_frame_strip()

    def _add_frame(self) -> None:
        if len(self._design.frames) >= pa.MAX_FRAMES:
            return
        self._design.frames.append(pa.empty_frame(self._design.bg_color))
        self._current_frame_idx = len(self._design.frames) - 1
        self._rebuild_frame_strip()
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._push_design_to_engine()
        self.animationStateChanged.emit()

    def _duplicate_frame(self) -> None:
        if len(self._design.frames) >= pa.MAX_FRAMES:
            return
        copy = dict(self._design.frames[self._current_frame_idx])
        self._design.frames.insert(self._current_frame_idx + 1, copy)
        self._current_frame_idx += 1
        self._rebuild_frame_strip()
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._push_design_to_engine()
        self.animationStateChanged.emit()

    def _delete_frame(self) -> None:
        if len(self._design.frames) <= 1:
            return
        self._design.frames.pop(self._current_frame_idx)
        self._current_frame_idx = max(0, min(self._current_frame_idx, len(self._design.frames) - 1))
        self._rebuild_frame_strip()
        self.canvas.set_frame(self._design.frames[self._current_frame_idx])
        self._push_design_to_engine()
        self.animationStateChanged.emit()

    # ------------------------------------------------------------------
    # Presets, Persistence & Import/Export
    # ------------------------------------------------------------------
    def _set_category(self, category: str) -> None:
        self._active_category = category
        self._rebuild_preset_grid()

    def _rebuild_preset_grid(self) -> None:
        while self.preset_grid.count():
            item = self.preset_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._preset_cards.clear()

        entries: list[tuple[str, pa.PixelArtDesign]] = []
        if self._active_category != "Custom":
            for p in pa.list_builtin_presets():
                if self._active_category == "All" or p.category == self._active_category:
                    entries.append((f"builtin:{p.name}", p))
        if self._active_category in ("All", "Custom"):
            for c in pa.list_custom_designs():
                entries.append((f"custom:{c.name}", c))

        cols = 2
        for idx, (key, design) in enumerate(entries):
            card = _PresetCard(design)
            if self._tokens:
                card.apply_palette(self._tokens, selected=(key == self._selected_preset_key))
            card.clicked.connect(lambda k=key, d=design: self._load_preset(k, d))
            self._preset_cards.append((key, card))
            self.preset_grid.addWidget(card, idx // cols, idx % cols)

        self.preset_grid.setRowStretch((len(entries) + cols - 1) // cols, 1)
        self.preset_count_lbl.setText(f"{len(entries)} shape(s)")

    def _load_preset(self, key: str, design: pa.PixelArtDesign) -> None:
        self._selected_preset_key = key
        self._design = design.clone(builtin=False)
        self._current_frame_idx = 0
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._sync_ui_from_design()
        self._push_design_to_engine()
        if self._applied_active:
            self.art_engine.apply_editor_to_output()
        for ckey, card in self._preset_cards:
            if self._tokens:
                card.apply_palette(self._tokens, selected=(ckey == key))
        self.animationStateChanged.emit()

    def _save_custom(self) -> None:
        name, ok = QInputDialog.getText(self, "Save Custom Shape", "Shape name:", text=self._design.name)
        if not ok or not name.strip():
            return
        try:
            self._design.name = name.strip()
            saved = pa.save_custom_design(self._design)
            self._selected_preset_key = f"custom:{saved}"
            self._rebuild_preset_grid()
            self.del_custom_btn.setEnabled(True)
            QMessageBox.information(self, "Shape Saved", f"Saved '{saved}' to your custom shape library.")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Save Failed", str(exc))

    def _delete_custom(self) -> None:
        if not self._selected_preset_key.startswith("custom:"):
            return
        name = self._selected_preset_key.split(":", 1)[1]
        if (
            QMessageBox.question(self, "Delete Shape", f"Delete custom shape '{name}'?")
            != QMessageBox.Yes
        ):
            return
        pa.delete_custom_design(name)
        self._selected_preset_key = "builtin:Heart"
        self._rebuild_preset_grid()
        self.del_custom_btn.setEnabled(False)

    def _export_json(self) -> None:
        default_name = f"{pa.sanitise(self._design.name) or 'hydra_shape'}.json"
        dest, _ = QFileDialog.getSaveFileName(self, "Export Shape JSON", default_name, "JSON (*.json)")
        if not dest:
            return
        try:
            pa.export_design_json(self._design, dest)
            QMessageBox.information(self, "Exported", f"Shape exported to:\n{dest}")
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Export Failed", str(exc))

    def _import_json(self) -> None:
        src, _ = QFileDialog.getOpenFileName(self, "Import Shape JSON", "", "JSON (*.json)")
        if not src:
            return
        try:
            imported = pa.import_design_json(src)
            saved = pa.save_custom_design(imported)
            self._selected_preset_key = f"custom:{saved}"
            self._load_preset(self._selected_preset_key, imported)
            self._rebuild_preset_grid()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _import_image(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self, "Import Image to Matrix", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if not src:
            return
        try:
            frame = pa.image_to_matrix(src, bg_color=self._design.bg_color)
            self._push_undo()
            self._design.frames[self._current_frame_idx] = frame
            self.canvas.set_frame(frame)
            self._refresh_current_frame_thumb()
            self._push_design_to_engine()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Image Import Failed", str(exc))

    # ------------------------------------------------------------------
    # Hardware Control
    # ------------------------------------------------------------------
    def _on_live_toggled(self, enabled: bool) -> None:
        self._live_preview = bool(enabled)
        self.art_engine.set_live_preview(self._live_preview)
        self.canvas.set_live_preview(self._live_preview)
        self._push_design_to_engine()
        self._update_status_badge()
        self.livePreviewToggled.emit(self._live_preview)

    def _on_apply_clicked(self) -> None:
        if self._applied_active:
            self.applyRequested.emit(False)
        else:
            self.art_engine.set_editor_design(self._design)
            self.art_engine.apply_editor_to_output()
            self.state.pixel_art_is_static = self.art_engine.is_static_output()
            self.applyRequested.emit(True)

    def reset_to_default(self) -> None:
        default = pa.list_builtin_presets()[0]
        self._selected_preset_key = f"builtin:{default.name}"
        self._design = default.clone(builtin=False)
        self._current_frame_idx = 0
        self._undo_stack.clear()
        self._redo_stack.clear()
        if self._anim_preview:
            self.anim_preview_toggle.setChecked(False)
        self._set_tool("brush")
        self.tool_btns["brush"].setChecked(True)
        self._sync_ui_from_design()
        self._push_design_to_engine()
        if self._applied_active:
            self.art_engine.apply_editor_to_output()
        for ckey, card in self._preset_cards:
            if self._tokens:
                card.apply_palette(self._tokens, selected=(ckey == self._selected_preset_key))
        self.animationStateChanged.emit()

    def apply_palette(self, tokens: dict[str, str]) -> None:
        self._tokens = dict(tokens)
        self.canvas.set_palette(tokens)
        self.reset_btn.set_palette_tokens(tokens)
        self.live_toggle.set_palette_colors(tokens["accent"], tokens["border"], tokens["text"])
        self.anim_preview_toggle.set_palette_colors(tokens["accent"], tokens["border"], tokens["text"])
        self._update_color_swatches()
        self._rebuild_frame_strip()
        for ckey, card in self._preset_cards:
            card.apply_palette(tokens, selected=(ckey == self._selected_preset_key))
