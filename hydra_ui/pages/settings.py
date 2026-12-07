"""Settings page: connection, configuration files and safety notes."""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import profiles
from hydra_ui.hotkeys import HOTKEY_MODES

VERSION = "2.0"


def _card(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    lay = QVBoxLayout(card)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(9)
    if title:
        lbl = QLabel(title)
        lbl.setObjectName("SectionTitle")
        lay.addWidget(lbl)
    return card, lay


class SettingsPage(QWidget):
    reconnectRequested = Signal()
    startRequested = Signal()
    stopRequested = Signal()
    rateChanged = Signal(str)
    wiredOrderChanged = Signal(str)
    disconnectHotkeyChanged = Signal(str)

    def __init__(self, state: core.LightingState, lighting, parent=None):
        super().__init__(parent)
        self.state = state
        self.lighting = lighting
        self._build_ui()
        self.refresh_profiles()

    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(16)

        side = QFrame()
        side.setObjectName("Card")
        side.setFixedWidth(220)
        side_lay = QVBoxLayout(side)
        side_lay.setContentsMargins(10, 14, 10, 14)
        side_lay.setSpacing(4)

        title = QLabel("Settings")
        title.setObjectName("PageTitle")
        side_lay.addWidget(title)
        side_lay.addSpacing(8)

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        for i, label in enumerate(("Keyboard && Connection", "Configuration Files", "Safety && About")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("role", "nav")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, idx=i: self.show_section(idx))
            self.nav.addButton(btn)
            side_lay.addWidget(btn)
            if i == 0:
                btn.setChecked(True)
        side_lay.addStretch(1)
        hint = QLabel("Hydra 10 RGB\nCommand 0x88 only")
        hint.setObjectName("Faint")
        side_lay.addWidget(hint)
        root.addWidget(side)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(scroll, 1)

        content = QWidget()
        scroll.setWidget(content)
        self.stack = QStackedWidget()
        lay = QVBoxLayout(content)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.addWidget(self.stack)

        self.stack.addWidget(self._build_connection())
        self.stack.addWidget(self._build_profiles())
        self.stack.addWidget(self._build_safety())

    def show_section(self, index: int):
        self.stack.setCurrentIndex(index)
        buttons = self.nav.buttons()
        if 0 <= index < len(buttons):
            buttons[index].setChecked(True)

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------
    def _build_connection(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        card, inner = _card("Keyboard & connection")
        self.conn_status = QLabel("Looking for the receiver…")
        self.conn_status.setObjectName("Muted")
        inner.addWidget(self.conn_status)

        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.conn_device = self._grid_value(grid, 0, "Device", "—")
        self.conn_receiver = self._grid_value(grid, 1, "Mode / VID:PID", "Wired 258A:010C / 2.4G 3554:FA09")
        self.conn_report = self._grid_value(grid, 2, "RGB channel", "checking…")
        inner.addLayout(grid)

        rate_row = QHBoxLayout()
        rate_row.addWidget(QLabel("Streaming rate"))
        self.rate_combo = QComboBox()
        self.rate_combo.addItem("Safe — 30 FPS wired / 60 chunks/s 2.4 GHz", "safe")
        self.rate_combo.addItem("Fast — 45 FPS wired (stable USB) / 64 chunks/s 2.4 GHz", "fast")
        self.rate_combo.currentIndexChanged.connect(
            lambda _i: self.rateChanged.emit(str(self.rate_combo.currentData()))
        )
        rate_row.addWidget(self.rate_combo)
        rate_row.addStretch(1)
        inner.addLayout(rate_row)

        order_row = QHBoxLayout()
        order_row.addWidget(QLabel("Wired colour order"))
        self.wired_order = QComboBox()
        self.wired_order.addItem("RGB (standard)", "RGB")
        self.wired_order.addItem("GRB (alternate controller variant)", "GRB")
        self.wired_order.currentIndexChanged.connect(
            lambda _i: self.wiredOrderChanged.emit(str(self.wired_order.currentData()))
        )
        order_row.addWidget(self.wired_order)
        order_row.addStretch(1)
        inner.addLayout(order_row)

        hotkey_row = QHBoxLayout()
        hotkey_row.addWidget(QLabel("RGB disconnect shortcut"))
        self.hotkey_combo = QComboBox()
        for key, label in HOTKEY_MODES:
            self.hotkey_combo.addItem(label, key)
        self.hotkey_combo.currentIndexChanged.connect(
            lambda _i: self.disconnectHotkeyChanged.emit(str(self.hotkey_combo.currentData()))
        )
        hotkey_row.addWidget(self.hotkey_combo)
        hotkey_row.addStretch(1)
        inner.addLayout(hotkey_row)

        self.rate_hint = QLabel(
            "USB Wired (258A:010C) streams full-board frames at 30 or 45 FPS with automatic "
            "HidD_SetFeature recovery. Fn + Esc stops only software RGB while keeping typing active."
        )
        self.rate_hint.setObjectName("Faint")
        self.rate_hint.setWordWrap(True)
        inner.addWidget(self.rate_hint)

        row = QHBoxLayout()
        self.reconnect_btn = QPushButton("Reconnect")
        self.reconnect_btn.clicked.connect(self.reconnectRequested)
        row.addWidget(self.reconnect_btn)

        self.start_btn = QPushButton("Start software control")
        self.start_btn.setProperty("role", "primary")
        self.start_btn.clicked.connect(self.startRequested)
        row.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stopRequested)
        row.addWidget(self.stop_btn)
        row.addStretch(1)
        inner.addLayout(row)
        lay.addWidget(card)

        diag, dlay = _card("Receiver diagnostics")
        dgrid = QGridLayout()
        dgrid.setHorizontalSpacing(18)
        dgrid.setVerticalSpacing(6)
        self.stat_frames = self._grid_value(dgrid, 0, "Frames sent", "0")
        self.stat_chunks = self._grid_value(dgrid, 1, "Chunks sent", "0")
        self.stat_fps = self._grid_value(dgrid, 2, "Measured FPS", "—")
        self.stat_error = self._grid_value(dgrid, 3, "Last error", "none")
        dlay.addLayout(dgrid)

        note = QLabel(
            "USB Wired streams at 30–60 FPS; 2.4 GHz full-board animation is "
            "limited to ~8–10 FPS. Switching between wired USB and the 2.4 GHz "
            "dongle auto-reconnects seamlessly."
        )
        note.setObjectName("Muted")
        note.setWordWrap(True)
        dlay.addWidget(note)
        lay.addWidget(diag)

        safety, slay = _card("Control")
        slay.addWidget(self._muted(
            "Preview runs without hardware. Nothing is transmitted until you "
            "accept the confirmation dialog. Stop returns the keyboard to its "
            "firmware lighting."
        ))
        lay.addWidget(safety)
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------
    def _build_profiles(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        card, inner = _card("Configuration files")
        inner.addWidget(self._muted(
            "Profiles use the existing JSON schema: effect, colour, brightness, "
            "speed and per-key colours. They are stored in profiles/ next to the app."
        ))

        tools = QHBoxLayout()
        new_btn = QPushButton("+ New file")
        new_btn.clicked.connect(self._new_profile)
        tools.addWidget(new_btn)
        imp_btn = QPushButton("Import")
        imp_btn.clicked.connect(self._import_profile)
        tools.addWidget(imp_btn)
        folder_btn = QPushButton("Open folder")
        folder_btn.setProperty("role", "ghost")
        folder_btn.clicked.connect(self._open_folder)
        tools.addWidget(folder_btn)
        tools.addStretch(1)
        inner.addLayout(tools)

        self.profile_list = QListWidget()
        self.profile_list.setMinimumHeight(220)
        self.profile_list.itemDoubleClicked.connect(lambda _i: self._load_profile())
        self.profile_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.profile_list.customContextMenuRequested.connect(self._profile_menu)
        inner.addWidget(self.profile_list)

        actions = QHBoxLayout()
        load_btn = QPushButton("Load")
        load_btn.setProperty("role", "primary")
        load_btn.clicked.connect(self._load_profile)
        actions.addWidget(load_btn)
        for label, slot in (
            ("Rename", self._rename_profile),
            ("Export", self._export_profile),
            ("Delete", self._delete_profile),
        ):
            btn = QPushButton(label)
            btn.clicked.connect(slot)
            actions.addWidget(btn)
        actions.addStretch(1)
        inner.addLayout(actions)

        self.profile_status = QLabel("")
        self.profile_status.setObjectName("Mono")
        inner.addWidget(self.profile_status)
        lay.addWidget(card)
        lay.addStretch(1)
        return page

    def refresh_profiles(self):
        selected = self._selected_name()
        self.profile_list.clear()
        for name in profiles.profile_names():
            QListWidgetItem(name, self.profile_list)
        if selected:
            self._select_name(selected)
        if self.profile_list.count() == 0:
            self.profile_status.setText("No saved profiles yet.")
        else:
            self.profile_status.setText(f"{self.profile_list.count()} profile(s) · {profiles.PROFILE_DIR}")

    def _selected_name(self) -> str | None:
        item = self.profile_list.currentItem() if hasattr(self, "profile_list") else None
        return item.text() if item else None

    def _select_name(self, name: str):
        for i in range(self.profile_list.count()):
            if self.profile_list.item(i).text() == name:
                self.profile_list.setCurrentRow(i)
                return

    def _new_profile(self):
        name, ok = QInputDialog.getText(self, "New profile", "Profile name:")
        if not ok or not name.strip():
            return
        try:
            saved = profiles.save_state(name, self.state)
        except Exception as exc:
            QMessageBox.warning(self, "Could not save", str(exc))
            return
        self.refresh_profiles()
        self._select_name(saved)
        self.profile_status.setText(f"Saved profile: {saved}")

    def _load_profile(self):
        name = self._selected_name()
        if not name:
            return
        try:
            data = profiles.load_data(name)
            profiles.apply_data(data, self.state)
            self.lighting.apply_state_to_ui()
        except Exception as exc:
            QMessageBox.warning(self, "Could not load", str(exc))
            return
        self.profile_status.setText(f"Loaded profile: {name}")

    def _rename_profile(self):
        name = self._selected_name()
        if not name:
            return
        new, ok = QInputDialog.getText(self, "Rename profile", "New name:", text=name)
        if not ok or not new.strip() or new == name:
            return
        try:
            renamed = profiles.rename(name, new)
        except Exception as exc:
            QMessageBox.warning(self, "Could not rename", str(exc))
            return
        self.refresh_profiles()
        self._select_name(renamed)

    def _delete_profile(self):
        name = self._selected_name()
        if not name:
            return
        if QMessageBox.question(self, "Delete profile", f"Delete “{name}”?") != QMessageBox.Yes:
            return
        profiles.delete(name)
        self.refresh_profiles()
        self.profile_status.setText(f"Deleted profile: {name}")

    def _export_profile(self):
        name = self._selected_name()
        if not name:
            return
        dest, _ = QFileDialog.getSaveFileName(
            self, "Export profile", f"{name}.json", "JSON profile (*.json)"
        )
        if not dest:
            return
        try:
            profiles.export(name, dest)
        except Exception as exc:
            QMessageBox.warning(self, "Could not export", str(exc))
            return
        self.profile_status.setText(f"Exported to {dest}")

    def _import_profile(self):
        src, _ = QFileDialog.getOpenFileName(
            self, "Import profile", "", "JSON profile (*.json)"
        )
        if not src:
            return
        try:
            name = profiles.import_file(src)
        except Exception as exc:
            QMessageBox.warning(self, "Could not import", str(exc))
            return
        self.refresh_profiles()
        self._select_name(name)
        self.profile_status.setText(f"Imported profile: {name}")

    def _profile_menu(self, pos):
        item = self.profile_list.itemAt(pos)
        if item:
            self.profile_list.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("Load", self._load_profile)
        menu.addAction("Rename", self._rename_profile)
        menu.addAction("Export", self._export_profile)
        menu.addSeparator()
        menu.addAction("Delete", self._delete_profile)
        menu.exec(self.profile_list.mapToGlobal(pos))

    def _open_folder(self):
        profiles.PROFILE_DIR.mkdir(exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(profiles.PROFILE_DIR)))

    # ------------------------------------------------------------------
    # Safety
    # ------------------------------------------------------------------
    def _build_safety(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        card, inner = _card("Safety model")
        inner.addWidget(self._muted(
            "This app sends transient live lighting commands only: 0x08 on HID "
            "feature report 0x06 (520 bytes, usage page 0xFF00) for USB Wired "
            "mode, or 0x88 on HID output report 0x13 (usage page 0xFF02) for "
            "the 2.4 GHz dongle. Non-volatile config command 0x04 is never sent."
        ))
        inner.addWidget(self._muted(
            "Stop streaming and the keyboard's own firmware lighting resumes "
            "within about a second. If typing ever misbehaves: stop, unplug the "
            "cable or dongle, wait 5 seconds, replug, and test the Fn keys."
        ))
        lay.addWidget(card)

        card2, inner2 = _card("Hardware limits")
        inner2.addWidget(self._muted(
            "USB Wired (258A:010C): up to 60 FPS full-board Screen & Music sync. "
            "2.4 GHz dongle (3554:FA09): roughly 8–10 FPS full-board due to RF "
            "chunk ceiling (~64 chunks/s). Bluetooth mode is not supported."
        ))
        lay.addWidget(card2)

        card4, inner4 = _card("Host-side features")
        inner4.addWidget(self._muted(
            "Key Bindings is a Windows-level remapper, not keyboard firmware. It "
            "works only while this app is open, stores bindings in bindings.json "
            "on this PC, and starts switched off after every restart. Elevated "
            "apps and some anti-cheat games ignore injected keys. The keyboard "
            "itself stores no remaps."
        ))
        lay.addWidget(card4)

        card3, inner3 = _card("About")
        inner3.addWidget(self._muted(
            f"Hydra 10 RGB {VERSION}\n"
            "GUI: PySide6 / Qt 6 · Backend: rgb_controller.py\n"
            "Devices: Portronics Hydra 10 (USB Wired 258A:010C & 2.4 GHz 3554:FA09)"
        ))
        lay.addWidget(card3)
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------
    def _grid_value(self, grid: QGridLayout, row: int, label: str, value: str) -> QLabel:
        lbl = QLabel(label)
        lbl.setObjectName("Muted")
        val = QLabel(value)
        val.setObjectName("Mono")
        grid.addWidget(lbl, row, 0)
        grid.addWidget(val, row, 1)
        return val

    @staticmethod
    def _muted(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("Muted")
        lbl.setWordWrap(True)
        return lbl

    # ------------------------------------------------------------------
    def set_device(self, info, ok: bool, error: str | None):
        if ok and info is not None:
            product = info.product or "Hydra 10"
            mfr = f" ({info.manufacturer})" if info.manufacturer else ""
            self.conn_device.setText(f"{product}{mfr}")
            self.conn_receiver.setText(
                f"{info.mode_label} · {info.vid:04X}:{info.pid:04X} · usage page 0x{info.usage_page:04X}"
            )
            if info.is_wired:
                self.conn_status.setText("Connected · USB Wired mode (30–45 FPS continuous)")
                self.conn_report.setText(
                    "report 0x06 · 519-byte feature (cmd 0x08) verified"
                    if info.output_ok else "report 0x06 not found"
                )
            else:
                self.conn_status.setText("Connected · 2.4 GHz receiver (read-only discovery complete)")
                self.conn_report.setText(
                    "report 0x13 · 19-byte output (cmd 0x88) verified"
                    if info.output_ok else "report 0x13 not found"
                )
        else:
            self.conn_status.setText("Device not found · plug in USB cable or 2.4 GHz dongle and press Reconnect")
            self.conn_device.setText("—")
            self.conn_receiver.setText("—")
            self.conn_report.setText("not available")
            if error:
                self.conn_status.setToolTip(error)

    def set_stats(self, frames: int, chunks: int, fps: float | None, last_error: str | None):
        self.stat_frames.setText(str(frames))
        self.stat_chunks.setText(str(chunks))
        self.stat_fps.setText("—" if fps is None else f"{fps:.1f}")
        self.stat_error.setText(last_error or "none")

    def set_streaming(self, streaming: bool):
        self.start_btn.setEnabled(not streaming)
        self.stop_btn.setEnabled(streaming)
