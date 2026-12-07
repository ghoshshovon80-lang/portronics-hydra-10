"""PySide6 entry point for Portronics Hydra 10 RGB."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from hydra_ui.main_window import MainWindow, load_app_icon
from hydra_ui.theme import app_font


def _set_windows_app_id() -> None:
    """Assign an explicit AppUserModelID so Windows Taskbar uses our custom icon."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "portronics.hydra10.rgb.controller"
            )
        except Exception:
            pass


def main() -> int:
    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("Portronics Hydra 10 RGB")
    app.setOrganizationName("Portronics Hydra 10")
    app.setStyle("Fusion")
    app.setFont(app_font())

    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    if QSystemTrayIcon.isSystemTrayAvailable():
        app.setQuitOnLastWindowClosed(False)

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
