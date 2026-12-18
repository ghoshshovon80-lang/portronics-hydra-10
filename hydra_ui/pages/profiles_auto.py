"""Profiles & Automation page: profile CRUD, JSON import/export, per-app auto-switching & idle timer."""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import automation, profiles
from hydra_ui.widgets.toggle_switch import ToggleSwitch

IDLE_TIMEOUT_OPTIONS = (
    (0, "Disabled (Always On)"),
    (1, "1 minute"),
    (5, "5 minutes"),
    (10, "10 minutes"),
    (15, "15 minutes"),
    (30, "30 minutes"),
    (60, "60 minutes"),
)


class ProfilesAutomationPage(QWidget):
    profileLoaded = Signal(str)
    profilesChanged = Signal()
    autoSwitchChanged = Signal(bool, str, list)  # enabled, default_profile, rules
    idleConfigChanged = Signal(int, str)         # timeout_min, action ("dim" | "off")

    def __init__(self, state: core.LightingState, parent=None):
        super().__init__(parent)
        self.state = state
        self._rules: list[dict[str, str]] = []
        self._syncing = False
        self._build_ui()
        self.refresh_profiles()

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

        head = QHBoxLayout()
        tbox = QVBoxLayout()
        tbox.setSpacing(1)
        title = QLabel("Profiles & Automation")
        title.setObjectName("PageTitle")
        sub = QLabel("Save/export RGB profiles, auto-switch per active game or app, and configure idle auto-dim")
        sub.setObjectName("Muted")
        tbox.addWidget(title)
        tbox.addWidget(sub)
        head.addLayout(tbox)
        head.addStretch(1)
        root.addLayout(head)

        cols = QHBoxLayout()
        cols.setSpacing(12)
        cols.addWidget(self._build_profiles_card(), 46)
        cols.addWidget(self._build_automation_col(), 54)
        root.addLayout(cols)
        root.addStretch(1)

    def _build_profiles_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        title = QLabel("Lighting Profiles (.json)")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        folder_btn = QPushButton("Open Folder")
        folder_btn.setProperty("role", "ghost")
        folder_btn.clicked.connect(self._open_folder)
        head.addWidget(folder_btn)
        lay.addLayout(head)

        top_btns = QHBoxLayout()
        top_btns.setSpacing(6)
        new_btn = QPushButton("+ Save Current As…")
        new_btn.setProperty("role", "primary")
        new_btn.clicked.connect(self._new_profile)
        top_btns.addWidget(new_btn)

        imp_btn = QPushButton("Import .json")
        imp_btn.clicked.connect(self._import_profile)
        top_btns.addWidget(imp_btn)
        top_btns.addStretch(1)
        lay.addLayout(top_btns)

        self.profile_list = QListWidget()
        self.profile_list.setMinimumHeight(250)
        self.profile_list.itemDoubleClicked.connect(lambda _i: self._load_profile())
        self.profile_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.profile_list.customContextMenuRequested.connect(self._profile_menu)
        lay.addWidget(self.profile_list, 1)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        load_btn = QPushButton("Activate")
        load_btn.setProperty("role", "primary")
        load_btn.clicked.connect(self._load_profile)
        actions.addWidget(load_btn)
        for label, slot in (
            ("Overwrite", self._overwrite_profile),
            ("Duplicate", self._duplicate_profile),
            ("Rename", self._rename_profile),
            ("Export", self._export_profile),
            ("Delete", self._delete_profile),
        ):
            btn = QPushButton(label)
            if label == "Delete":
                btn.setProperty("role", "danger")
            btn.clicked.connect(slot)
            actions.addWidget(btn)
        lay.addLayout(actions)

        self.profile_status = QLabel("")
        self.profile_status.setObjectName("Mono")
        lay.addWidget(self.profile_status)
        return card

    def _build_automation_col(self) -> QWidget:
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Per-App Auto-Switch Card
        app_card = QFrame()
        app_card.setObjectName("Card")
        al = QVBoxLayout(app_card)
        al.setContentsMargins(16, 14, 16, 14)
        al.setSpacing(9)

        a_head = QHBoxLayout()
        a_title = QLabel("Per-App Auto-Profile Switching")
        a_title.setObjectName("SectionTitle")
        a_head.addWidget(a_title)
        a_head.addStretch(1)
        self.auto_badge = QLabel("Disabled")
        self.auto_badge.setObjectName("BadgeNeutral")
        a_head.addWidget(self.auto_badge)
        self.auto_toggle = ToggleSwitch(checked=False)
        self.auto_toggle.toggled.connect(self._emit_auto_cfg)
        a_head.addWidget(self.auto_toggle)
        al.addLayout(a_head)

        self.fg_label = QLabel("Active Window: detecting…")
        self.fg_label.setObjectName("Mono")
        al.addWidget(self.fg_label)

        def_row = QHBoxLayout()
        def_row.addWidget(QLabel("Default / Fallback Profile"))
        def_row.addStretch(1)
        self.default_profile_combo = QComboBox()
        self.default_profile_combo.setMinimumWidth(190)
        self.default_profile_combo.currentIndexChanged.connect(self._emit_auto_cfg)
        def_row.addWidget(self.default_profile_combo)
        al.addLayout(def_row)

        self.rules_table = QTableWidget(0, 2)
        self.rules_table.setHorizontalHeaderLabels(["Application (.exe)", "Linked Profile"])
        self.rules_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.rules_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.rules_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rules_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rules_table.setMinimumHeight(140)
        al.addWidget(self.rules_table)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        self.exe_edit = QLineEdit()
        self.exe_edit.setPlaceholderText("e.g. Code.exe, chrome.exe, HD-Player.exe")
        add_row.addWidget(self.exe_edit, 1)

        pick_btn = QPushButton("Running…")
        pick_btn.setToolTip("Pick from currently running Windows apps")
        pick_btn.clicked.connect(self._pick_running_app)
        add_row.addWidget(pick_btn)

        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._browse_exe)
        add_row.addWidget(browse_btn)
        al.addLayout(add_row)

        rule_btns = QHBoxLayout()
        rule_btns.setSpacing(6)
        rule_btns.addWidget(QLabel("Profile:"))
        self.rule_profile_combo = QComboBox()
        self.rule_profile_combo.setMinimumWidth(160)
        rule_btns.addWidget(self.rule_profile_combo, 1)

        add_rule_btn = QPushButton("+ Link App")
        add_rule_btn.setProperty("role", "primary")
        add_rule_btn.clicked.connect(self._add_rule)
        rule_btns.addWidget(add_rule_btn)

        rem_rule_btn = QPushButton("Remove")
        rem_rule_btn.setProperty("role", "danger")
        rem_rule_btn.clicked.connect(self._remove_rule)
        rule_btns.addWidget(rem_rule_btn)
        al.addLayout(rule_btns)

        lay.addWidget(app_card)

        # Idle Sleep / Auto-Dim Card
        idle_card = QFrame()
        idle_card.setObjectName("Card")
        il = QVBoxLayout(idle_card)
        il.setContentsMargins(16, 14, 16, 14)
        il.setSpacing(8)

        i_head = QHBoxLayout()
        i_title = QLabel("Idle Sleep & Auto-Dim Timer")
        i_title.setObjectName("SectionTitle")
        i_head.addWidget(i_title)
        i_head.addStretch(1)
        self.idle_badge = QLabel("Active")
        self.idle_badge.setObjectName("BadgeNeutral")
        i_head.addWidget(self.idle_badge)
        il.addLayout(i_head)

        i_desc = QLabel(
            "Automatically dim or turn off keyboard RGB after mouse/keyboard inactivity, and wake instantly on any input."
        )
        i_desc.setObjectName("Muted")
        i_desc.setWordWrap(True)
        il.addWidget(i_desc)

        r_time = QHBoxLayout()
        r_time.addWidget(QLabel("Inactivity Timeout"))
        r_time.addStretch(1)
        self.idle_combo = QComboBox()
        for mins, label in IDLE_TIMEOUT_OPTIONS:
            self.idle_combo.addItem(label, mins)
        self.idle_combo.currentIndexChanged.connect(self._emit_idle_cfg)
        r_time.addWidget(self.idle_combo)
        il.addLayout(r_time)

        r_act = QHBoxLayout()
        r_act.addWidget(QLabel("When Idle"))
        r_act.addStretch(1)
        self.idle_action_combo = QComboBox()
        self.idle_action_combo.addItem("Dim RGB to 15%", "dim")
        self.idle_action_combo.addItem("Turn RGB Off (0%)", "off")
        self.idle_action_combo.currentIndexChanged.connect(self._emit_idle_cfg)
        r_act.addWidget(self.idle_action_combo)
        il.addLayout(r_act)

        lay.addWidget(idle_card)
        lay.addStretch(1)
        return wrap

    # -- Profile CRUD ----------------------------------------------------
    def refresh_profiles(self):
        selected = self._selected_name()
        names = profiles.profile_names()

        self.profile_list.clear()
        for name in names:
            QListWidgetItem(name, self.profile_list)
        if selected:
            self._select_name(selected)

        self._syncing = True
        cur_def = self.default_profile_combo.currentText()
        cur_rule = self.rule_profile_combo.currentText()
        self.default_profile_combo.clear()
        self.rule_profile_combo.clear()
        for name in names:
            self.default_profile_combo.addItem(name)
            self.rule_profile_combo.addItem(name)
        if cur_def and cur_def in names:
            self.default_profile_combo.setCurrentText(cur_def)
        if cur_rule and cur_rule in names:
            self.rule_profile_combo.setCurrentText(cur_rule)
        self._syncing = False

        if self.profile_list.count() == 0:
            self.profile_status.setText("No saved profiles yet.")
        else:
            self.profile_status.setText(f"{self.profile_list.count()} profile(s) · {profiles.PROFILE_DIR}")

    def _selected_name(self) -> str | None:
        item = self.profile_list.currentItem()
        return item.text() if item else None

    def _select_name(self, name: str):
        for i in range(self.profile_list.count()):
            if self.profile_list.item(i).text() == name:
                self.profile_list.setCurrentRow(i)
                return

    def _new_profile(self):
        name, ok = QInputDialog.getText(self, "Save Profile As", "Profile name:")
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
        self.profilesChanged.emit()

    def _overwrite_profile(self):
        name = self._selected_name()
        if not name:
            return
        if QMessageBox.question(self, "Overwrite Profile", f"Save current lighting into “{name}”?") != QMessageBox.Yes:
            return
        profiles.save_state(name, self.state)
        self.profile_status.setText(f"Updated profile: {name}")
        self.profilesChanged.emit()

    def _duplicate_profile(self):
        name = self._selected_name()
        if not name:
            return
        new_name, ok = QInputDialog.getText(self, "Duplicate Profile", "New profile name:", text=f"{name} Copy")
        if not ok or not new_name.strip():
            return
        try:
            dup = profiles.duplicate(name, new_name)
        except Exception as exc:
            QMessageBox.warning(self, "Could not duplicate", str(exc))
            return
        self.refresh_profiles()
        self._select_name(dup)
        self.profilesChanged.emit()

    def _load_profile(self):
        name = self._selected_name()
        if not name:
            return
        self.profileLoaded.emit(name)
        self.profile_status.setText(f"Activated profile: {name}")

    def _rename_profile(self):
        name = self._selected_name()
        if not name:
            return
        new, ok = QInputDialog.getText(self, "Rename Profile", "New name:", text=name)
        if not ok or not new.strip() or new == name:
            return
        try:
            renamed = profiles.rename(name, new)
        except Exception as exc:
            QMessageBox.warning(self, "Could not rename", str(exc))
            return
        self.refresh_profiles()
        self._select_name(renamed)
        self.profilesChanged.emit()

    def _delete_profile(self):
        name = self._selected_name()
        if not name:
            return
        if QMessageBox.question(self, "Delete Profile", f"Delete “{name}”?") != QMessageBox.Yes:
            return
        profiles.delete(name)
        self.refresh_profiles()
        self.profile_status.setText(f"Deleted profile: {name}")
        self.profilesChanged.emit()

    def _export_profile(self):
        name = self._selected_name()
        if not name:
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Export Profile", f"{name}.json", "JSON profile (*.json)")
        if dest:
            try:
                profiles.export(name, dest)
                self.profile_status.setText(f"Exported to {dest}")
            except Exception as exc:
                QMessageBox.warning(self, "Could not export", str(exc))

    def _import_profile(self):
        src, _ = QFileDialog.getOpenFileName(self, "Import Profile", "", "JSON profile (*.json)")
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
        self.profilesChanged.emit()

    def _profile_menu(self, pos):
        item = self.profile_list.itemAt(pos)
        if item:
            self.profile_list.setCurrentItem(item)
        menu = QMenu(self)
        menu.addAction("Activate", self._load_profile)
        menu.addAction("Overwrite with Current", self._overwrite_profile)
        menu.addAction("Duplicate", self._duplicate_profile)
        menu.addAction("Rename", self._rename_profile)
        menu.addAction("Export .json", self._export_profile)
        menu.addSeparator()
        menu.addAction("Delete", self._delete_profile)
        menu.exec(self.profile_list.mapToGlobal(pos))

    def _open_folder(self):
        profiles.PROFILE_DIR.mkdir(exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(profiles.PROFILE_DIR)))

    # -- App rules & Idle automation -------------------------------------
    def _pick_running_app(self):
        apps = automation.list_running_apps()
        if not apps:
            QMessageBox.information(self, "Running Apps", "Could not enumerate running processes.")
            return
        choice, ok = QInputDialog.getItem(self, "Select Running Application", "Process (.exe):", apps, 0, False)
        if ok and choice:
            self.exe_edit.setText(choice)

    def _browse_exe(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose Application", "", "Executables (*.exe);;All files (*)")
        if path:
            self.exe_edit.setText(os.path.basename(path))

    def _add_rule(self):
        exe = self.exe_edit.text().strip()
        prof = self.rule_profile_combo.currentText().strip()
        if not exe or not prof:
            QMessageBox.warning(self, "Missing Info", "Enter an application executable (e.g. Code.exe) and select a profile.")
            return
        if not exe.lower().endswith(".exe"):
            exe += ".exe"
        self._rules = [r for r in self._rules if r.get("exe", "").lower() != exe.lower()]
        self._rules.append({"exe": exe, "profile": prof})
        self._refresh_rules_table()
        self.exe_edit.clear()
        self._emit_auto_cfg()

    def _remove_rule(self):
        row = self.rules_table.currentRow()
        if 0 <= row < len(self._rules):
            self._rules.pop(row)
            self._refresh_rules_table()
            self._emit_auto_cfg()

    def _refresh_rules_table(self):
        self.rules_table.setRowCount(len(self._rules))
        for i, rule in enumerate(self._rules):
            self.rules_table.setItem(i, 0, QTableWidgetItem(rule.get("exe", "")))
            self.rules_table.setItem(i, 1, QTableWidgetItem(rule.get("profile", "")))

    def _emit_auto_cfg(self):
        if self._syncing:
            return
        enabled = self.auto_toggle.isChecked()
        self._update_auto_badge(enabled)
        self.autoSwitchChanged.emit(enabled, self.default_profile_combo.currentText(), list(self._rules))

    def _emit_idle_cfg(self):
        if self._syncing:
            return
        mins = int(self.idle_combo.currentData() or 0)
        act = str(self.idle_action_combo.currentData() or "dim")
        self.idleConfigChanged.emit(mins, act)

    def _update_auto_badge(self, enabled: bool):
        if enabled:
            self.auto_badge.setText("● Active")
            self.auto_badge.setObjectName("BadgeConnected")
        else:
            self.auto_badge.setText("Disabled")
            self.auto_badge.setObjectName("BadgeNeutral")
        self.auto_badge.style().unpolish(self.auto_badge)
        self.auto_badge.style().polish(self.auto_badge)

    def apply_settings(self, auto_enabled: bool, default_prof: str, rules: list[dict], idle_min: int, idle_act: str):
        self._syncing = True
        self._rules = [dict(r) for r in rules]
        self._refresh_rules_table()
        self.auto_toggle.setChecked(auto_enabled)
        self._update_auto_badge(auto_enabled)
        if default_prof:
            self.default_profile_combo.setCurrentText(default_prof)
        idx = self.idle_combo.findData(idle_min)
        if idx >= 0:
            self.idle_combo.setCurrentIndex(idx)
        aidx = self.idle_action_combo.findData(idle_act)
        if aidx >= 0:
            self.idle_action_combo.setCurrentIndex(aidx)
        self._syncing = False

    def update_live_foreground(self, exe: str, title: str, matched_profile: str | None):
        short_title = title if len(title) <= 38 else title[:35] + "…"
        suffix = f" → Profile: {matched_profile}" if matched_profile else ""
        self.fg_label.setText(f"Active Window: {exe or '—'} ({short_title or 'Desktop'}){suffix}")

    def update_idle_status(
        self, is_idle: bool, idle_secs: float, timeout_min: int, suppressed: bool = False
    ):
        if suppressed:
            self.idle_badge.setText("● Always-Wake (Music)")
            self.idle_badge.setObjectName("BadgeConnected")
        elif timeout_min <= 0:
            self.idle_badge.setText("Timer Off")
            self.idle_badge.setObjectName("BadgeNeutral")
        elif is_idle:
            self.idle_badge.setText("● Idle Active")
            self.idle_badge.setObjectName("BadgeConnected")
        else:
            rem = max(0, int(timeout_min * 60 - idle_secs))
            self.idle_badge.setText(f"Armed · {rem}s")
            self.idle_badge.setObjectName("BadgeNeutral")
        self.idle_badge.style().unpolish(self.idle_badge)
        self.idle_badge.style().polish(self.idle_badge)

    def apply_palette(self, tokens: dict[str, str]):
        self.auto_toggle.set_palette_colors(tokens["accent"], tokens["border"], tokens["text"])
