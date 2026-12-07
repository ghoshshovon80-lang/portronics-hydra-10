"""PySide6 entry point for Hydra 10 RGB."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from hydra_ui.main_window import MainWindow
from hydra_ui.theme import app_font


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Hydra 10 RGB")
    app.setOrganizationName("Hydra 10 RGB")
    app.setStyle("Fusion")
    app.setFont(app_font())

    icon_path = Path(__file__).resolve().parent / "assets" / "hydra10.ico"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
