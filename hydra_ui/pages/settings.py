"""Settings & Updates page: hardware tuning, UI customization, startup, updates & safety."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import config
from hydra_ui.hotkeys import HOTKEY_MODES
from hydra_ui.updater import UpdateCheckerThread
from hydra_ui.widgets.icons import SpinIconButton
from hydra_ui.widgets.toggle_switch import ToggleSwitch


def _card(title: str) -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    head = QHBoxLayout()
    lbl = QLabel(title)
    lbl.setObjectName("SectionTitle")
    head.addWidget(lbl)
    head.addStretch(1)
    lay.addLayout(head)
    return card, lay, head


class SettingsPage(QWidget):
    reconnectRequested = Signal()
    refreshHardwareRequested = Signal()
    rateChanged = Signal(str)
    wiredOrderChanged = Signal(str)
    disconnectHotkeyChanged = Signal(str)
    themeChanged = Signal(str)
    accentSyncChanged = Signal(bool, str)
    startupChanged = Signal(bool, bool)     # start_with_windows, launch_minimized
    autoStartRgbChanged = Signal(bool)
    settingsImported = Signal(dict)

    def __init__(self, state: core.LightingState, cfg: config.AppSettings, parent=None):
        super().__init__(parent)
        self.state = state
        self.cfg = cfg
        self._syncing = False
        self._tokens: dict[str, str] = {}
        self._update_thread: UpdateCheckerThread | None = None
        self._latest_release_url = f"https://github.com/{config.GITHUB_REPO}/releases"
        self._build_ui()
        self.apply_config(cfg)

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
        root.setContentsMargins(2, 2, 10, 8)
        root.setSpacing(12)

        head = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(1)
        title = QLabel("Settings & Updates")
        title.setObjectName("PageTitle")
        sub = QLabel("Hardware transport tuning, UI customization, Windows startup & GitHub updates")
        sub.setObjectName("Muted")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head.addLayout(tbox)
        head.addStretch(1)
        root.addLayout(head)

        cols = QHBoxLayout()
        cols.setSpacing(12)
        cols.addLayout(self._build_left_col(), 1)
        cols.addLayout(self._build_right_col(), 1)
        root.addLayout(cols)
        root.addStretch(1)

    def _build_left_col(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(12)

        # Hardware & Connection
        card, inner, hw_head = _card("Hardware & HID Transport")
        self.hw_reset_btn = SpinIconButton(kind="reset", feedback_text="Reset!", size=30)
        self.hw_reset_btn.setToolTip("Reset hardware transport settings to defaults")
        self.hw_reset_btn.clicked.connect(self.reset_hardware_defaults)
        hw_head.addWidget(self.hw_reset_btn)

        conn_row = QHBoxLayout()
        conn_row.setSpacing(10)
        self.conn_status = QLabel("Looking for Hydra 10…")
        self.conn_status.setObjectName("Muted")
        self.conn_status.setWordWrap(True)
        conn_row.addWidget(self.conn_status, 1)
        self.hw_refresh_btn = SpinIconButton(kind="refresh", feedback_text="Refreshed!", size=32)
        self.hw_refresh_btn.setToolTip("Re-initialize HID device handles & restart stream")
        self.hw_refresh_btn.clicked.connect(self.refreshHardwareRequested)
        conn_row.addWidget(self.hw_refresh_btn)
        inner.addLayout(conn_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(5)
        self.conn_device = self._grid_value(grid, 0, "Device", "—")
        self.conn_receiver = self._grid_value(grid, 1, "Mode / VID:PID", "Wired 258A:010C / 2.4G 3554:FA09")
        self.conn_report = self._grid_value(grid, 2, "HID Report", "checking…")
        inner.addLayout(grid)

        r_rate = QHBoxLayout()
        r_rate.addWidget(QLabel("Streaming Pacing"))
        self.rate_combo = QComboBox()
        self.rate_combo.setMinimumWidth(250)
        self.rate_combo.addItem("Safe (30 FPS Wired / 60 c/s 2.4G)", "safe")
        self.rate_combo.addItem("Fast (45 FPS Wired / 64 c/s 2.4G)", "fast")
        self.rate_combo.currentIndexChanged.connect(
            lambda _i: (not self._syncing) and self.rateChanged.emit(str(self.rate_combo.currentData()))
        )
        r_rate.addWidget(self.rate_combo, 1)
        inner.addLayout(r_rate)

        r_ord = QHBoxLayout()
        r_ord.addWidget(QLabel("Wired Color Order"))
        self.wired_order = QComboBox()
        self.wired_order.setMinimumWidth(250)
        self.wired_order.addItem("RGB (Standard)", "RGB")
        self.wired_order.addItem("GRB (Alternate Controller)", "GRB")
        self.wired_order.currentIndexChanged.connect(
            lambda _i: (not self._syncing) and self.wiredOrderChanged.emit(str(self.wired_order.currentData()))
        )
        r_ord.addWidget(self.wired_order, 1)
        inner.addLayout(r_ord)

        r_hk = QHBoxLayout()
        r_hk.addWidget(QLabel("RGB Release Shortcut"))
        self.hotkey_combo = QComboBox()
        self.hotkey_combo.setMinimumWidth(250)
        for key, label in HOTKEY_MODES:
            self.hotkey_combo.addItem(label, key)
        self.hotkey_combo.currentIndexChanged.connect(
            lambda _i: (not self._syncing) and self.disconnectHotkeyChanged.emit(str(self.hotkey_combo.currentData()))
        )
        r_hk.addWidget(self.hotkey_combo, 1)
        inner.addLayout(r_hk)
        col.addWidget(card)

        # Diagnostics
        diag, dlay, _ = _card("Stream Diagnostics")
        dgrid = QGridLayout()
        dgrid.setHorizontalSpacing(14)
        dgrid.setVerticalSpacing(5)
        self.stat_frames = self._grid_value(dgrid, 0, "Frames Sent", "0")
        self.stat_chunks = self._grid_value(dgrid, 1, "Packets Sent", "0")
        self.stat_fps = self._grid_value(dgrid, 2, "Measured FPS", "—")
        self.stat_error = self._grid_value(dgrid, 3, "Last Error", "none")
        dlay.addLayout(dgrid)
        col.addWidget(diag)

        # Safety card
        safety, slay, _ = _card("Protocol Safety Model")
        s_txt = QLabel(
            "Transient live-stream only: cmd 0x08 on 520-byte feature report 0x06 (USB Wired 258A:010C) "
            "and cmd 0x88 on 19-byte output report 0x13 (2.4 GHz 3554:FA09). Non-volatile flash command 0x04 "
            "is never implemented or sent. Stopping control returns lighting to onboard firmware within ~1 second."
        )
        s_txt.setObjectName("Muted")
        s_txt.setWordWrap(True)
        slay.addWidget(s_txt)
        col.addWidget(safety)
        return col

    def _build_right_col(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(12)

        # Appearance & Startup
        ui_card, ul, ui_head = _card("Appearance & Windows Startup")
        self.ui_reset_btn = SpinIconButton(kind="reset", feedback_text="Reset!", size=30)
        self.ui_reset_btn.setToolTip("Reset appearance & startup settings to defaults")
        self.ui_reset_btn.clicked.connect(self.reset_appearance_defaults)
        ui_head.addWidget(self.ui_reset_btn)

        r_th = QHBoxLayout()
        r_th.addWidget(QLabel("UI Theme"))
        r_th.addStretch(1)
        self.theme_combo = QComboBox()
        self.theme_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.theme_combo.setMinimumContentsLength(14)
        self.theme_combo.addItem("Deep Matte Dark (#0F1115)", "dark")
        self.theme_combo.addItem("Clean Studio Light", "light")
        self.theme_combo.currentIndexChanged.connect(
            lambda _i: (not self._syncing) and self.themeChanged.emit(str(self.theme_combo.currentData()))
        )
        r_th.addWidget(self.theme_combo, 1)
        ul.addLayout(r_th)

        r_sync = QHBoxLayout()
        r_sync.addWidget(QLabel("Sync UI Accent with Keyboard RGB"))
        r_sync.addStretch(1)
        self.accent_sync_toggle = ToggleSwitch(checked=True)
        self.accent_sync_toggle.toggled.connect(self._emit_accent)
        r_sync.addWidget(self.accent_sync_toggle)
        ul.addLayout(r_sync)

        r_acc = QHBoxLayout()
        r_acc.addWidget(QLabel("Custom / Fallback Accent Color"))
        r_acc.addStretch(1)
        self.accent_btn = QPushButton()
        self.accent_btn.setProperty("role", "swatch")
        self.accent_btn.setFixedSize(64, 24)
        self.accent_btn.setCursor(Qt.PointingHandCursor)
        self.accent_btn.clicked.connect(self._pick_accent)
        r_acc.addWidget(self.accent_btn)
        ul.addLayout(r_acc)

        r_win = QHBoxLayout()
        r_win.addWidget(QLabel("Start with Windows"))
        r_win.addStretch(1)
        self.startup_toggle = ToggleSwitch(checked=False)
        self.startup_toggle.toggled.connect(self._emit_startup)
        r_win.addWidget(self.startup_toggle)
        ul.addLayout(r_win)

        r_min = QHBoxLayout()
        r_min.addWidget(QLabel("Launch Minimized to System Tray"))
        r_min.addStretch(1)
        self.minimized_toggle = ToggleSwitch(checked=False)
        self.minimized_toggle.toggled.connect(self._emit_startup)
        r_min.addWidget(self.minimized_toggle)
        ul.addLayout(r_min)

        r_auto = QHBoxLayout()
        r_auto.addWidget(QLabel("Auto-Start Software RGB on Launch"))
        r_auto.addStretch(1)
        self.autostart_rgb_toggle = ToggleSwitch(checked=False)
        self.autostart_rgb_toggle.toggled.connect(
            lambda c: (not self._syncing) and self.autoStartRgbChanged.emit(c)
        )
        r_auto.addWidget(self.autostart_rgb_toggle)
        ul.addLayout(r_auto)
        col.addWidget(ui_card)

        # Updates & Backup
        upd_card, udl, _ = _card("Updates & Configuration Backup")
        ver_row = QHBoxLayout()
        ver_lbl = QLabel(f"Installed Version:  v{config.APP_VERSION}")
        ver_lbl.setObjectName("DeviceName")
        ver_row.addWidget(ver_lbl)
        ver_row.addStretch(1)
        self.check_upd_btn = QPushButton("Check for Updates")
        self.check_upd_btn.setProperty("role", "primary")
        self.check_upd_btn.clicked.connect(self._check_updates)
        ver_row.addWidget(self.check_upd_btn)
        udl.addLayout(ver_row)

        self.upd_status = QLabel("Checks GitHub Releases for ghoshshovon80-lang/portronics-hydra-10")
        self.upd_status.setObjectName("Muted")
        self.upd_status.setWordWrap(True)
        udl.addWidget(self.upd_status)

        upd_btns = QHBoxLayout()
        self.open_rel_btn = QPushButton("Open GitHub Releases")
        self.open_rel_btn.setProperty("role", "ghost")
        self.open_rel_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._latest_release_url)))
        upd_btns.addWidget(self.open_rel_btn)
        upd_btns.addStretch(1)

        exp_btn = QPushButton("Export All Settings…")
        exp_btn.clicked.connect(self._export_settings)
        upd_btns.addWidget(exp_btn)
        imp_btn = QPushButton("Import Settings…")
        imp_btn.clicked.connect(self._import_settings)
        upd_btns.addWidget(imp_btn)
        udl.addLayout(upd_btns)

        col.addWidget(upd_card)
        return col

    def _grid_value(self, grid: QGridLayout, row: int, label: str, value: str) -> QLabel:
        lbl = QLabel(label)
        lbl.setObjectName("Muted")
        val = QLabel(value)
        val.setObjectName("Mono")
        grid.addWidget(lbl, row, 0)
        grid.addWidget(val, row, 1)
        return val

    def _emit_accent(self):
        if not self._syncing:
            self.accentSyncChanged.emit(self.accent_sync_toggle.isChecked(), self.cfg.custom_accent)

    def _pick_accent(self):
        c = QColorDialog.getColor(QColor(self.cfg.custom_accent), self, "Custom UI Accent")
        if c.isValid():
            self.cfg.custom_accent = c.name()
            self._update_accent_swatch()
            self.accentSyncChanged.emit(self.accent_sync_toggle.isChecked(), self.cfg.custom_accent)

    def _emit_startup(self):
        if not self._syncing:
            self.startupChanged.emit(self.startup_toggle.isChecked(), self.minimized_toggle.isChecked())

    def _check_updates(self):
        if self._update_thread and self._update_thread.isRunning():
            return
        self.check_upd_btn.setEnabled(False)
        self.upd_status.setText("Checking GitHub Releases…")
        self._update_thread = UpdateCheckerThread(config.APP_VERSION, config.GITHUB_REPO, self)
        self._update_thread.finishedCheck.connect(self._on_update_result)
        self._update_thread.start()

    def _on_update_result(self, res: dict):
        self.check_upd_btn.setEnabled(True)
        status = res.get("status")
        url = res.get("release_url")
        if url:
            self._latest_release_url = url
        if status == "update_available":
            ver = res.get("latest_version", "")
            self.upd_status.setText(f"Update available: v{ver}! Click 'Open GitHub Releases' to download.")
            self.open_rel_btn.setText(f"Download v{ver} →")
        elif status == "up_to_date":
            self.upd_status.setText(f"You are up to date (v{config.APP_VERSION}).")
        elif status == "no_releases":
            self.upd_status.setText("Connected to GitHub · No published releases yet (running local build).")
        else:
            self.upd_status.setText(f"Could not check updates: {res.get('error', 'offline')}")

    def _export_settings(self):
        dest, _ = QFileDialog.getSaveFileName(self, "Export App Settings", "hydra10_settings.json", "JSON (*.json)")
        if not dest:
            return
        try:
            config.save_settings(self.cfg)
            Path(dest).write_text(config.SETTINGS_PATH.read_text(encoding="utf-8"), encoding="utf-8")
            QMessageBox.information(self, "Exported", f"Settings saved to {dest}")
        except Exception as exc:
            QMessageBox.warning(self, "Export failed", str(exc))

    def _import_settings(self):
        src, _ = QFileDialog.getOpenFileName(self, "Import App Settings", "", "JSON (*.json)")
        if not src:
            return
        try:
            data = json.loads(Path(src).read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Invalid settings JSON")
            self.settingsImported.emit(data)
        except Exception as exc:
            QMessageBox.warning(self, "Import failed", str(exc))

    def apply_config(self, cfg: config.AppSettings):
        self.cfg = cfg
        self._syncing = True
        for combo, val in (
            (self.rate_combo, cfg.rate_profile),
            (self.wired_order, cfg.wired_order),
            (self.hotkey_combo, cfg.hotkey_mode),
            (self.theme_combo, cfg.theme),
        ):
            idx = combo.findData(val)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self.accent_sync_toggle.setChecked(cfg.sync_accent_with_rgb)
        self.startup_toggle.setChecked(cfg.start_with_windows or config.is_windows_startup_enabled())
        self.minimized_toggle.setChecked(cfg.launch_minimized)
        self.autostart_rgb_toggle.setChecked(cfg.auto_start_rgb)
        self._syncing = False
        self._update_accent_swatch()

    def _update_accent_swatch(self):
        border = self._tokens.get("border", "#2A2F3A")
        self.accent_btn.setStyleSheet(
            f"background:{self.cfg.custom_accent}; border:1px solid {border}; border-radius:6px;"
        )

    def set_device(self, info, ok: bool, error: str | None):
        if ok and info is not None:
            product = info.product or "Hydra 10"
            mfr = f" ({info.manufacturer})" if info.manufacturer else ""
            self.conn_device.setText(f"{product}{mfr}")
            self.conn_receiver.setText(
                f"{info.mode_label} · {info.vid:04X}:{info.pid:04X} · 0x{info.usage_page:04X}"
            )
            if info.is_wired:
                self.conn_status.setText("Connected · USB Wired mode (30–45 FPS continuous)")
                self.conn_report.setText("report 0x06 · 519-byte feature (cmd 0x08)")
            else:
                self.conn_status.setText("Connected · 2.4 GHz dongle (8–10 FPS chunked RF)")
                self.conn_report.setText("report 0x13 · 19-byte output (cmd 0x88)")
        else:
            self.conn_status.setText("Device Disconnected — Reconnecting… Plug in USB cable or 2.4 GHz dongle.")
            self.conn_device.setText("—")
            self.conn_receiver.setText("—")
            self.conn_report.setText("waiting for device…")
            if error:
                self.conn_status.setToolTip(error)

    def set_stats(self, frames: int, chunks: int, fps: float | None, last_error: str | None):
        self.stat_frames.setText(str(frames))
        self.stat_chunks.setText(str(chunks))
        self.stat_fps.setText("—" if fps is None else f"{fps:.1f}")
        self.stat_error.setText(last_error or "none")

    def reset_hardware_defaults(self):
        self._syncing = True
        for combo, val in (
            (self.rate_combo, "safe"),
            (self.wired_order, "RGB"),
            (self.hotkey_combo, "fn_esc"),
        ):
            idx = combo.findData(val)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        self._syncing = False
        self.rateChanged.emit("safe")
        self.wiredOrderChanged.emit("RGB")
        self.disconnectHotkeyChanged.emit("fn_esc")

    def reset_appearance_defaults(self):
        self._syncing = True
        idx = self.theme_combo.findData("dark")
        if idx >= 0:
            self.theme_combo.setCurrentIndex(idx)
        self.accent_sync_toggle.setChecked(True)
        self.cfg.custom_accent = "#22d3ee"
        self.startup_toggle.setChecked(False)
        self.minimized_toggle.setChecked(False)
        self.autostart_rgb_toggle.setChecked(False)
        self._syncing = False
        self._update_accent_swatch()
        self.themeChanged.emit("dark")
        self.accentSyncChanged.emit(True, "#22d3ee")
        self.startupChanged.emit(False, False)
        self.autoStartRgbChanged.emit(False)

    def apply_palette(self, tokens: dict[str, str]):
        self._tokens = tokens
        for sw in (
            self.accent_sync_toggle,
            self.startup_toggle,
            self.minimized_toggle,
            self.autostart_rgb_toggle,
        ):
            sw.set_palette_colors(tokens["accent"], tokens["border"], tokens["text"])
        for btn in (self.hw_refresh_btn, self.hw_reset_btn, self.ui_reset_btn):
            btn.set_palette_tokens(tokens)
        self._update_accent_swatch()
