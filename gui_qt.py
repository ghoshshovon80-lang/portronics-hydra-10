"""PySide6 entry point for Portronics Hydra 10 RGB Studio."""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from hydra_ui.main_window import MainWindow, load_app_icon
from hydra_ui.theme import app_font

SINGLE_INSTANCE_KEY = "PortronicsHydra10RGB_SingleInstance_v1"
WINDOWS_APP_USER_MODEL_ID = "portronics.hydra10.rgb.controller"


def _set_windows_app_id() -> None:
    """Assign an explicit AppUserModelID so Windows Taskbar uses our custom icon."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                WINDOWS_APP_USER_MODEL_ID
            )
        except Exception:
            pass


def _notify_running_instance(server_name: str) -> bool:
    """If an instance is already listening, tell it to raise and return True."""
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(250):
        sock.write(b"RAISE\n")
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def _start_instance_server(app: QApplication, window: MainWindow, server_name: str) -> QLocalServer:
    """Start local IPC server so subsequent launches focus this window."""
    server = QLocalServer(app)
    if not server.listen(server_name):
        QLocalServer.removeServer(server_name)
        server.listen(server_name)

    def _on_connection():
        while server.hasPendingConnections():
            conn = server.nextPendingConnection()
            if conn is not None:
                conn.waitForReadyRead(100)
                conn.readAll()
                conn.close()
                conn.deleteLater()
        window.restore_from_tray()

    server.newConnection.connect(_on_connection)
    app.aboutToQuit.connect(server.close)
    return server


def main() -> int:
    _set_windows_app_id()
    start_minimized = "--minimized" in sys.argv[1:]

    app = QApplication(sys.argv)
    app.setApplicationName("Portronics Hydra 10 RGB")
    app.setOrganizationName("Portronics Hydra 10")

    if _notify_running_instance(SINGLE_INSTANCE_KEY):
        return 0

    app.setStyle("Fusion")
    app.setFont(app_font())

    icon = load_app_icon()
    if not icon.isNull():
        app.setWindowIcon(icon)

    if QSystemTrayIcon.isSystemTrayAvailable():
        app.setQuitOnLastWindowClosed(False)

    window = MainWindow(start_minimized=start_minimized)
    _server = _start_instance_server(app, window, SINGLE_INSTANCE_KEY)
    if not (window._start_minimized and QSystemTrayIcon.isSystemTrayAvailable()):
        window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
