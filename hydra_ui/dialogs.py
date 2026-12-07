"""Safety dialogs used by the Qt GUI."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)


class StartConfirmDialog(QDialog):
    """Explicit opt-in before the first HID output report."""

    def __init__(self, parent=None, info=None):
        super().__init__(parent)
        self.setWindowTitle("Confirm first RGB write")
        self.setModal(True)
        self.setMinimumWidth(520)
        self._ok = False

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 18)
        root.setSpacing(12)

        title = QLabel("Start software lighting?")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        wired = bool(getattr(info, "is_wired", False))
        if wired:
            body_html = (
                "This sends transient live-lighting HID reports over USB Wired mode.<br><br>"
                "<b>Device</b>&nbsp;&nbsp; Hydra 10 &nbsp; (USB Wired · VID 0x258A / PID 0x010C)<br>"
                "<b>Channel</b>&nbsp; usage page 0xFF00, feature report 0x06 (520 bytes)<br>"
                "<b>Command</b>&nbsp; 0x08 only &mdash; transient RAM live lighting<br><br>"
                "<b>Why it is safe</b><br>"
                "• 0x08 streams transient RAM colours only; nothing is written to flash.<br>"
                "• Non-volatile config command 0x04 is not implemented.<br>"
                "• No firmware, EEPROM, driver or persistent setting is touched.<br><br>"
                "<b>Rollback</b><br>"
                "Stop → wait about 2 s → firmware lighting resumes.<br>"
                "If needed: unplug USB cable, wait 5 s, replug, test the Fn keys."
            )
        else:
            body_html = (
                "This sends HID output reports to the 2.4 GHz keyboard receiver.<br><br>"
                "<b>Device</b>&nbsp;&nbsp; Hydra 10 &nbsp; (2.4 GHz · VID 0x3554 / PID 0xFA09)<br>"
                "<b>Channel</b>&nbsp; usage page 0xFF02, report 0x13 (19 bytes)<br>"
                "<b>Command</b>&nbsp; 0x88 only &mdash; live lighting<br><br>"
                "<b>Why it is safe</b><br>"
                "• 0x88 is a transient streaming frame, not stored configuration.<br>"
                "• The config command 0x04 (non-volatile) is not implemented.<br>"
                "• No firmware, EEPROM, driver or persistent setting is touched.<br><br>"
                "<b>Rollback</b><br>"
                "Stop → wait about 2 s → the firmware lighting resumes.<br>"
                "If needed: unplug the receiver, wait 5 s, replug, test the Fn keys."
            )

        body = QLabel(body_html)
        body.setWordWrap(True)
        body.setTextFormat(Qt.RichText)
        root.addWidget(body)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet("color: palette(mid);")
        root.addWidget(line)

        note = QLabel("You can stop at any time with the Stop button.")
        note.setObjectName("Muted")
        root.addWidget(note)

        bar = QHBoxLayout()
        bar.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        start = QPushButton("I understand — start")
        start.setProperty("role", "primary")
        start.clicked.connect(self._accept)
        bar.addWidget(cancel)
        bar.addWidget(start)
        root.addLayout(bar)

    def _accept(self):
        self._ok = True
        self.accept()

    @staticmethod
    def ask(parent=None, info=None) -> bool:
        dlg = StartConfirmDialog(parent, info=info)
        dlg.exec()
        return dlg._ok


def stock_message(parent=None):
    QMessageBox.information(
        parent,
        "Return to stock lighting",
        "Software control is stopped, so the keyboard's own lighting is back.\n\n"
        "To be certain:\n"
        "1. Wait 2 seconds.\n"
        "2. Press your usual Fn lighting keys.\n"
        "3. If anything looks stuck, unplug the receiver, wait 5 s, replug.\n\n"
        "No persistent setting was changed by this app.",
    )


def music_permission(parent=None) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle("System audio access")
    box.setIcon(QMessageBox.Warning)
    box.setText("Music-reactive mode captures system audio (loopback).")
    box.setInformativeText(
        "Audio is analysed locally to drive the lighting. It is never stored "
        "or sent anywhere.\n\nEnable audio capture?"
    )
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.setDefaultButton(QMessageBox.No)
    return box.exec() == QMessageBox.Yes
