"""Macros & Keybinds page: host-side remapping and macro/shortcut helper."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import remap
from hydra_ui.widgets.keyboard import KeyboardWidget
from hydra_ui.widgets.toggle_switch import ToggleSwitch

ACTIONS = [
    ("Remap to key", "key"),
    ("Send text / macro snippet", "text"),
    ("Send shortcut", "shortcut"),
    ("Open app / file", "launch"),
    ("Media key", "media"),
    ("Disable key", "disable"),
]

QUICK_SHORTCUTS = (
    "Custom…",
    "Ctrl+Shift+Esc",
    "Win+Shift+S",
    "Alt+F4",
    "Ctrl+Alt+Del",
    "Win+D",
    "Alt+Tab",
)


class KeyBindingsPage(QWidget):
    def __init__(self, state: core.LightingState, engine: core.EffectEngine, parent=None):
        super().__init__(parent)
        self.state = state
        self.engine = engine
        self.remap = remap.RemapEngine()
        self.bindings: dict[str, dict] = remap.load_bindings()
        self.selected_led: int | None = None
        self._palette_tokens: dict[str, str] = {}
        self._build_ui()
        self.refresh_list()
        self.remap.set_bindings(self.bindings)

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

        head = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(1)
        title = QLabel("Macros & Keybinds")
        title.setObjectName("PageTitle")
        sub = QLabel("Host-side Windows remapper & shortcut helper (non-invasive, stored in bindings.json)")
        sub.setObjectName("Muted")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head.addLayout(tbox)
        head.addStretch(1)

        self.status = QLabel("Inactive")
        self.status.setObjectName("BadgeNeutral")
        head.addWidget(self.status)
        self.enable_toggle = ToggleSwitch(checked=False)
        self.enable_toggle.toggled.connect(self._toggle)
        head.addWidget(self.enable_toggle)
        root.addLayout(head)

        banner = QFrame()
        banner.setObjectName("Banner")
        bl = QHBoxLayout(banner)
        bl.setContentsMargins(12, 8, 12, 8)
        b_lbl = QLabel(
            "⚠  Host-side remapping runs in Windows only while this app is open (nothing is flashed to keyboard EEPROM). "
            "Master switch starts OFF after every restart for safety."
        )
        b_lbl.setObjectName("Muted")
        b_lbl.setWordWrap(True)
        bl.addWidget(b_lbl)
        root.addWidget(banner)

        kb_card = QFrame()
        kb_card.setObjectName("HeroCard")
        kb_lay = QVBoxLayout(kb_card)
        kb_lay.setContentsMargins(12, 10, 12, 10)
        self.board = KeyboardWidget(self.state, self.engine, interactive=True)
        self.board.setMinimumHeight(185)
        self.board.setMaximumHeight(230)
        self.board.keyClicked.connect(self.select_key)
        kb_lay.addWidget(self.board)
        root.addWidget(kb_card)

        body = QHBoxLayout()
        body.setSpacing(12)
        body.addWidget(self._build_editor(), 11)
        body.addWidget(self._build_list(), 9)
        root.addLayout(body)
        root.addStretch(1)

    def _build_editor(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel("Selected Key Action")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        self.selected_label = QLabel("Click a key on the keyboard above.")
        self.selected_label.setObjectName("DeviceName")
        lay.addWidget(self.selected_label)

        self.fn_note = QLabel(
            "Fn is handled inside the keyboard firmware and never reaches Windows, so it cannot be remapped host-side."
        )
        self.fn_note.setObjectName("Faint")
        self.fn_note.setWordWrap(True)
        self.fn_note.setVisible(False)
        lay.addWidget(self.fn_note)

        self.action_combo = QComboBox()
        for label, kind in ACTIONS:
            self.action_combo.addItem(label, kind)
        self.action_combo.currentIndexChanged.connect(self._show_editor)
        lay.addWidget(self.action_combo)

        self.stack = QStackedWidget()
        self.stack.setMinimumHeight(78)

        self.key_combo = QComboBox()
        self.key_combo.addItems(remap.TARGET_NAMES)
        self.key_combo.setCurrentText("B")
        self.stack.addWidget(self.key_combo)

        self.text_edit = QLineEdit()
        self.text_edit.setPlaceholderText("Macro text to type, e.g. gg wp or email")
        self.stack.addWidget(self.text_edit)

        sc_box = QWidget()
        sc_lay = QHBoxLayout(sc_box)
        sc_lay.setContentsMargins(0, 0, 0, 0)
        sc_lay.setSpacing(6)
        self.shortcut_edit = QLineEdit()
        self.shortcut_edit.setPlaceholderText("Shortcut, e.g. Ctrl+Shift+Esc")
        sc_lay.addWidget(self.shortcut_edit, 1)
        self.shortcut_presets = QComboBox()
        self.shortcut_presets.addItems(QUICK_SHORTCUTS)
        self.shortcut_presets.currentTextChanged.connect(self._on_preset_shortcut)
        sc_lay.addWidget(self.shortcut_presets)
        self.stack.addWidget(sc_box)

        launch_box = QWidget()
        launch_lay = QHBoxLayout(launch_box)
        launch_lay.setContentsMargins(0, 0, 0, 0)
        launch_lay.setSpacing(6)
        self.launch_edit = QLineEdit()
        self.launch_edit.setPlaceholderText(r"C:\Windows\notepad.exe")
        launch_lay.addWidget(self.launch_edit, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        launch_lay.addWidget(browse)
        self.stack.addWidget(launch_box)

        self.media_combo = QComboBox()
        for value, label in remap.MEDIA_LABELS.items():
            self.media_combo.addItem(label, value)
        self.stack.addWidget(self.media_combo)

        disable_note = QLabel("The key will be swallowed (useful for disabling Win key while gaming).")
        disable_note.setObjectName("Muted")
        disable_note.setWordWrap(True)
        self.stack.addWidget(disable_note)

        lay.addWidget(self.stack)

        buttons = QHBoxLayout()
        self.apply_btn = QPushButton("Apply Binding")
        self.apply_btn.setProperty("role", "primary")
        self.apply_btn.clicked.connect(self.apply_binding)
        buttons.addWidget(self.apply_btn)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self.remove_binding)
        buttons.addWidget(self.remove_btn)
        buttons.addStretch(1)
        lay.addLayout(buttons)

        self.editor_hint = QLabel("")
        self.editor_hint.setObjectName("Faint")
        self.editor_hint.setWordWrap(True)
        lay.addWidget(self.editor_hint)
        lay.addStretch(1)
        return card

    def _build_list(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(8)

        title = QLabel("Active Bindings")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        self.list = QListWidget()
        self.list.setMinimumHeight(165)
        self.list.itemDoubleClicked.connect(self._list_activated)
        lay.addWidget(self.list, 1)

        row = QHBoxLayout()
        clear = QPushButton("Clear All")
        clear.setProperty("role", "danger")
        clear.clicked.connect(self._clear)
        row.addWidget(clear)
        row.addStretch(1)
        lay.addLayout(row)

        hint = QLabel("Double-click an entry to edit. Toggle the switch at top-right to activate.")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        return card

    def _on_preset_shortcut(self, text: str):
        if text and text != "Custom…":
            self.shortcut_edit.setText(text)

    def select_key(self, led: int):
        key = remap.KEY_BY_LED.get(led)
        if key is None:
            return
        self.selected_led = led
        self.board.set_selected(led)
        self.selected_label.setText(f"{remap.key_display(key)}   ·   LED 0x{led:02X}")

        is_fn = remap.KEY_VK.get(led) is None
        self.fn_note.setVisible(is_fn)
        for widget in (self.action_combo, self.stack, self.apply_btn, self.remove_btn):
            widget.setEnabled(not is_fn)
        if is_fn:
            self.editor_hint.setText("Not remappable host-side.")
            return

        action = self.bindings.get(f"0x{led:02x}")
        if action:
            self._load_action(action)
            self.editor_hint.setText("Existing binding loaded; Apply updates it.")
        else:
            self.action_combo.setCurrentIndex(0)
            self.stack.setCurrentIndex(0)
            self.editor_hint.setText("Choose an action, then click Apply Binding.")
        self.remove_btn.setEnabled(bool(action))

    def _load_action(self, action: dict):
        kind = action.get("type", "key")
        for i, (_label, value) in enumerate(ACTIONS):
            if value == kind:
                self.action_combo.setCurrentIndex(i)
                self.stack.setCurrentIndex(i)
                break
        value = str(action.get("value", ""))
        if kind == "key":
            self.key_combo.setCurrentText(value)
        elif kind == "text":
            self.text_edit.setText(value)
        elif kind == "shortcut":
            self.shortcut_edit.setText(value)
        elif kind == "launch":
            self.launch_edit.setText(value)
        elif kind == "media":
            idx = self.media_combo.findData(value)
            if idx >= 0:
                self.media_combo.setCurrentIndex(idx)

    def _show_editor(self, index: int):
        self.stack.setCurrentIndex(max(0, min(index, self.stack.count() - 1)))

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose an app or file", "", "Programs (*.exe *.bat *.cmd);;All files (*)"
        )
        if path:
            self.launch_edit.setText(path)

    def _current_action(self) -> dict | None:
        kind = self.action_combo.currentData()
        if kind == "key":
            return {"type": "key", "value": self.key_combo.currentText()}
        if kind == "text":
            text = self.text_edit.text()
            return {"type": "text", "value": text} if text else None
        if kind == "shortcut":
            text = self.shortcut_edit.text().strip()
            if not text:
                return None
            if remap.parse_shortcut(text) is None:
                QMessageBox.warning(
                    self,
                    "Shortcut not recognised",
                    "Use names like Ctrl, Shift, Alt, Win and one key, e.g. Ctrl+Shift+Esc.",
                )
                return None
            return {"type": "shortcut", "value": text}
        if kind == "launch":
            path = self.launch_edit.text().strip()
            return {"type": "launch", "value": path} if path else None
        if kind == "media":
            return {"type": "media", "value": self.media_combo.currentData()}
        if kind == "disable":
            return {"type": "disable"}
        return None

    def apply_binding(self):
        if self.selected_led is None or remap.KEY_VK.get(self.selected_led) is None:
            return
        action = self._current_action()
        if action is None:
            QMessageBox.warning(self, "Nothing to apply", "Enter a value for this action.")
            return
        key = f"0x{self.selected_led:02x}"
        self.bindings[key] = action
        self._persist()
        self.editor_hint.setText("Binding saved.")
        self.remove_btn.setEnabled(True)

    def remove_binding(self):
        if self.selected_led is None:
            return
        key = f"0x{self.selected_led:02x}"
        if self.bindings.pop(key, None) is not None:
            self._persist()
            self.editor_hint.setText("Binding removed.")

    def _clear(self):
        if not self.bindings:
            return
        if QMessageBox.question(self, "Clear bindings", f"Remove all {len(self.bindings)} binding(s)?") != QMessageBox.Yes:
            return
        self.bindings.clear()
        self._persist()

    def _persist(self):
        remap.save_bindings(self.bindings)
        self.remap.set_bindings(self.bindings)
        self.refresh_list()
        self._update_status()

    def refresh_list(self):
        self.list.clear()
        for key, action in sorted(self.bindings.items(), key=lambda kv: int(kv[0], 0)):
            try:
                led = int(key, 0)
            except ValueError:
                continue
            physical = remap.KEY_BY_LED.get(led)
            name = remap.key_display(physical) if physical else f"LED {key}"
            item = QListWidgetItem(f"{name}   →   {remap.describe_action(action)}")
            item.setData(Qt.UserRole, led)
            self.list.addItem(item)

    def _list_activated(self, item: QListWidgetItem):
        led = item.data(Qt.UserRole)
        if led is not None:
            self.select_key(int(led))

    def _toggle(self, enabled: bool):
        if enabled:
            if not self.bindings:
                self.enable_toggle.setChecked(False)
                QMessageBox.information(self, "No bindings", "Add at least one binding before enabling.")
                return
            self.remap.set_bindings(self.bindings)
            if not self.remap.start():
                self.enable_toggle.setChecked(False)
                QMessageBox.warning(self, "Could not start", self.remap.error or "Windows refused hook.")
                return
        else:
            self.remap.stop()
        self._update_status()

    def _update_status(self):
        if self.remap.active:
            self.status.setText(f"● Active · {len(self.bindings)} binding(s)")
            self.status.setObjectName("BadgeConnected")
        else:
            self.status.setText("Inactive")
            self.status.setObjectName("BadgeNeutral")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def apply_palette(self, tokens: dict[str, str]):
        self._palette_tokens = tokens
        self.board.set_palette(tokens)
        self.enable_toggle.set_palette_colors(tokens["accent"], tokens["border"], tokens["text"])
        self._update_status()

    def shutdown(self):
        self.remap.stop()
