"""Qt application shell for Hydra 10 RGB."""

from __future__ import annotations

import ctypes
import sys
import time

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from backend import rgb_controller as core
from hydra_ui import dialogs
from hydra_ui.extras import ScreenSampler
from hydra_ui.hotkeys import SoftwareDisconnectWatcher
from hydra_ui.pages.lighting import LightingPage
from hydra_ui.pages.settings import SettingsPage
from hydra_ui.pages.keybindings import KeyBindingsPage
from hydra_ui.profiles import resource_path
from hydra_ui.theme import apply_theme, palette


def load_app_icon() -> QIcon:
    """Load the bundled multi-size application icon."""
    for rel in ("assets/app_icon.ico", "assets/hydra10.ico"):
        icon_path = resource_path(rel)
        if icon_path.exists():
            return QIcon(str(icon_path))
    return QIcon()


class DiscoveryThread(QThread):
    done = Signal(object, object)

    def run(self):
        try:
            infos = [r for r in core.find_receivers() if r.output_ok]
            infos.sort(key=lambda r: (0 if r.is_wired else 1))
            self.done.emit(infos, None)
        except Exception as exc:  # noqa: BLE001
            self.done.emit([], str(exc))


class MiniKeyboard(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tokens: dict[str, str] = {}
        self.setFixedSize(36, 22)

    def set_palette(self, tokens):
        self.tokens = tokens
        self.update()

    def paintEvent(self, _event):
        if not self.tokens:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        unit = self.width() / 18.0
        key_h = self.height() / 5.0
        edge = QColor(self.tokens["muted"])
        edge.setAlpha(170)
        key_fill = QColor(self.tokens["muted"])
        key_fill.setAlpha(60)
        p.setPen(QPen(edge, 0.6))
        p.setBrush(key_fill)
        for key in core.KEYS:
            rect = QRectF(key.x * unit, key.row * key_h, max(1.4, key.w * unit - 0.8), key_h - 0.8)
            p.drawRoundedRect(rect, 1.1, 1.1)
        p.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Portronics Hydra 10 RGB")
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(1280, 800)
        self.setMinimumSize(1100, 700)

        self.state = core.LightingState()
        self.screen = ScreenSampler()
        self.engine = core.EffectEngine(self.screen.sample)
        self.controller: core.HydraController | None = None
        self.receiver_info: core.ReceiverInfo | None = None
        self.device_ok = False
        self.theme_name = "dark"
        self.rate_profile = "safe"
        self._thread: DiscoveryThread | None = None
        self._frames = 0
        self._chunks = 0
        self._error: str | None = None
        self._last_frames = 0
        self._last_fps_time = time.perf_counter()
        self._fps: float | None = None
        self._last_signature: tuple = ()
        self._resume_after_switch = False
        self._software_disconnected = False
        self._session_confirmed = False
        self._quitting = False
        self._tray_notified = False
        self._tray: QSystemTrayIcon | None = None
        self._tray_stop_action: QAction | None = None
        self._tray_reconnect_action: QAction | None = None

        self._bridge = _Bridge()
        self._bridge.streamError.connect(self._on_stream_error)

        self._disconnect_watcher = SoftwareDisconnectWatcher(self)
        self._disconnect_watcher.disconnectTriggered.connect(self._on_disconnect_hotkey)
        self._disconnect_watcher.start()

        self._build_ui()
        self._setup_tray()
        self.apply_theme("dark")
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._update_stats)
        self._timer.start()

        self._hotplug_timer = QTimer(self)
        self._hotplug_timer.setInterval(1500)
        self._hotplug_timer.timeout.connect(self._check_hotplug)
        self._hotplug_timer.start()

        QTimer.singleShot(150, self.discover)

    # ------------------------------------------------------------------
    # Shell
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        lay.addWidget(self._build_top_bar())

        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        banner_lay = QHBoxLayout(self.banner)
        banner_lay.setContentsMargins(14, 8, 14, 8)
        banner_lay.setSpacing(10)
        self.banner_text = QLabel("")
        self.banner_text.setWordWrap(True)
        banner_lay.addWidget(self.banner_text, 1)
        self.banner_action_btn = QPushButton("Reconnect")
        self.banner_action_btn.clicked.connect(self._on_banner_action)
        banner_lay.addWidget(self.banner_action_btn)
        close_btn = QPushButton("✕")
        close_btn.setProperty("role", "icon")
        close_btn.setFixedWidth(30)
        close_btn.clicked.connect(lambda: self.banner.setVisible(False))
        banner_lay.addWidget(close_btn)
        self.banner.setVisible(False)

        banner_wrap = QWidget()
        bw = QHBoxLayout(banner_wrap)
        bw.setContentsMargins(18, 8, 18, 0)
        bw.addWidget(self.banner)
        lay.addWidget(banner_wrap)

        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(18, 10, 18, 6)
        self.pages = QStackedWidget()
        self.lighting_page = LightingPage(self.state, self.engine)
        self.settings_page = SettingsPage(self.state, self.lighting_page)
        self.keybindings_page = KeyBindingsPage(self.state, self.engine)
        self.pages.addWidget(self.lighting_page)
        self.pages.addWidget(self.settings_page)
        self.pages.addWidget(self.keybindings_page)
        body_lay.addWidget(self.pages)
        lay.addWidget(body, 1)

        self.lighting_page.startRequested.connect(self.start_stream)
        self.lighting_page.stopRequested.connect(lambda: self.stop_stream(manual=True))
        self.lighting_page.stockRequested.connect(self.return_to_stock)
        self.settings_page.startRequested.connect(self.start_stream)
        self.settings_page.stopRequested.connect(lambda: self.stop_stream(manual=True))
        self.settings_page.reconnectRequested.connect(self.discover)
        self.settings_page.rateChanged.connect(self._set_rate)
        self.settings_page.wiredOrderChanged.connect(self._set_wired_order)
        self.settings_page.disconnectHotkeyChanged.connect(self._disconnect_watcher.set_mode)

        lay.addWidget(self._build_status_strip())

    def _build_top_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(64)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 0, 18, 0)
        lay.setSpacing(10)

        self.mini = MiniKeyboard()
        lay.addWidget(self.mini)

        name_box = QVBoxLayout()
        name_box.setSpacing(0)
        name = QLabel("Hydra 10 RGB")
        name.setObjectName("DeviceName")
        name_box.addWidget(name)
        self.device_sub = QLabel("Hydra 10 · USB Wired / 2.4 GHz")
        self.device_sub.setObjectName("Faint")
        name_box.addWidget(self.device_sub)
        lay.addLayout(name_box)

        dot_row = QHBoxLayout()
        dot_row.setSpacing(5)
        self.dot = QLabel("●")
        self.dot.setStyleSheet("color: #9A9AA5; font-size: 12px;")
        dot_row.addWidget(self.dot)
        self.device_status = QLabel("Finding receiver…")
        self.device_status.setObjectName("Muted")
        dot_row.addWidget(self.device_status)
        lay.addSpacing(8)
        lay.addLayout(dot_row)

        lay.addStretch(1)

        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.light_tab = QPushButton("Lighting Settings")
        self.light_tab.setCheckable(True)
        self.light_tab.setChecked(True)
        self.light_tab.setProperty("role", "pill")
        self.light_tab.clicked.connect(lambda: self.show_page(0))
        tabs.addWidget(self.light_tab)

        self.bind_tab = QPushButton("Key Bindings")
        self.bind_tab.setCheckable(True)
        self.bind_tab.setProperty("role", "pill")
        self.bind_tab.setToolTip("Host-side remapping — not stored on the keyboard")
        self.bind_tab.clicked.connect(lambda: self.show_page(2))
        tabs.addWidget(self.bind_tab)

        trigger = QPushButton("Trigger Settings")
        trigger.setProperty("role", "pill")
        trigger.setEnabled(False)
        trigger.setToolTip("Not supported on this keyboard")
        tabs.addWidget(trigger)
        lay.addLayout(tabs)

        lay.addStretch(1)

        self.gear = QPushButton("⚙")
        self.gear.setProperty("role", "icon")
        self.gear.setToolTip("Settings")
        self.gear.clicked.connect(lambda: self._show_settings(0))
        lay.addWidget(self.gear)

        self.theme_btn = QPushButton("☾")
        self.theme_btn.setProperty("role", "icon")
        self.theme_btn.setToolTip("Switch theme")
        self.theme_btn.clicked.connect(self.toggle_theme)
        lay.addWidget(self.theme_btn)

        info = QPushButton("ⓘ")
        info.setProperty("role", "icon")
        info.setToolTip("Safety & about")
        info.clicked.connect(lambda: self._show_settings(2))
        lay.addWidget(info)
        return bar

    def _build_status_strip(self) -> QWidget:
        strip = QFrame()
        strip.setObjectName("StatusStrip")
        strip.setFixedHeight(32)
        lay = QHBoxLayout(strip)
        lay.setContentsMargins(18, 0, 18, 0)
        self.status_left = QLabel("Preview only · transient 0x08 / 0x88 · no persistent writes")
        self.status_left.setObjectName("Faint")
        lay.addWidget(self.status_left)
        lay.addStretch(1)
        self.stats_label = QLabel("frames 0 · packets 0")
        self.stats_label.setObjectName("Mono")
        lay.addWidget(self.stats_label)
        return strip

    def show_page(self, index: int):
        self.pages.setCurrentIndex(index)
        self.light_tab.setChecked(index == 0)
        self.bind_tab.setChecked(index == 2)

    def _show_settings(self, section: int):
        self.settings_page.show_section(section)
        self.show_page(1)

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------
    def apply_theme(self, name: str):
        self.theme_name = name
        tokens = apply_theme(QApplication.instance(), name)
        self._tokens = tokens
        self.mini.set_palette(tokens)
        self.lighting_page.apply_palette(tokens)
        self.keybindings_page.apply_palette(tokens)
        self.theme_btn.setText("☀" if name == "dark" else "☾")
        self._paint_status_dot()

    def toggle_theme(self):
        self.apply_theme("light" if self.theme_name == "dark" else "dark")

    # ------------------------------------------------------------------
    # Discovery & seamless hot-plug switching
    # ------------------------------------------------------------------
    def discover(self, resume_stream: bool = False):
        if self.controller is not None:
            self.stop_stream(manual=False)
        self._resume_after_switch = resume_stream
        self.device_status.setText("Finding Hydra 10…")
        self.dot.setStyleSheet("color: #9A9AA5; font-size: 12px;")
        self.lighting_page.start_btn.setEnabled(False)
        self.settings_page.start_btn.setEnabled(False)
        self._thread = DiscoveryThread(self)
        self._thread.done.connect(self._on_discovery)
        self._thread.start()

    def _on_discovery(self, infos, err):
        self._last_signature = core.connected_signature()
        resume = self._resume_after_switch
        self._resume_after_switch = False
        if infos:
            info = infos[0]
            self.receiver_info = info
            self.device_ok = True
            self.banner.setVisible(False)
            self.device_sub.setText(f"{info.mode_label} · {info.vid:04X}:{info.pid:04X}")
            if info.is_wired:
                self.device_status.setText("Connected · USB Wired (0x06)")
                self.status_left.setText("USB Wired · transient cmd 0x08 · no persistent writes")
                self.lighting_page.set_page_status("USB Wired ready · preview only")
            else:
                self.device_status.setText("Connected · 2.4 GHz (0x13)")
                self.status_left.setText("2.4 GHz dongle · transient cmd 0x88 · no persistent writes")
                self.lighting_page.set_page_status("2.4 GHz ready · preview only")
            self.dot.setStyleSheet(f"color: {self._tokens['ok']}; font-size: 12px;")
            self.lighting_page.start_btn.setEnabled(True)
            self.settings_page.start_btn.setEnabled(True)
            self.settings_page.set_device(info, True, None)
            self._update_tray_actions()
            if resume and not self._software_disconnected:
                self.start_stream(skip_confirm=True)
        else:
            self.receiver_info = None
            self.device_ok = False
            self.device_sub.setText("Hydra 10 · USB Wired / 2.4 GHz")
            self.device_status.setText("Device not found")
            self.status_left.setText("Preview only · transient 0x08 / 0x88 · no persistent writes")
            self.dot.setStyleSheet(f"color: {self._tokens['danger']}; font-size: 12px;")
            self.lighting_page.start_btn.setEnabled(False)
            self.settings_page.start_btn.setEnabled(False)
            self.banner_action_btn.setText("Reconnect")
            self.show_banner(
                "Hydra 10 not found. Plug in the USB cable (Wired mode) or 2.4 GHz dongle, "
                "then press Reconnect."
                + (f"  ({err})" if err else "")
            )
            self.settings_page.set_device(None, False, err)
            self._update_tray_actions()

    def _check_hotplug(self):
        if self._quitting or (self._thread is not None and self._thread.isRunning()):
            return
        sig = core.connected_signature()
        if not sig:
            if self.device_ok or self.controller is not None:
                was_streaming = (self.controller is not None) or self._resume_after_switch
                if self.controller is not None:
                    self.stop_stream(manual=False)
                self._resume_after_switch = was_streaming
                self._last_signature = ()
                self.receiver_info = None
                self.device_ok = False
                self.device_sub.setText("Hydra 10 · USB Wired / 2.4 GHz")
                self.device_status.setText("Device not found")
                self.status_left.setText("Preview only · transient 0x08 / 0x88 · no persistent writes")
                self._paint_status_dot()
                self.lighting_page.start_btn.setEnabled(False)
                self.settings_page.start_btn.setEnabled(False)
                self.banner_action_btn.setText("Reconnect")
                self.show_banner(
                    "Hydra 10 disconnected. Plug in the USB cable or 2.4 GHz dongle to auto-reconnect."
                )
                self.settings_page.set_device(None, False, "Device unplugged")
                self._update_tray_actions()
            return

        # New hardware appeared while disconnected
        if not self.device_ok:
            self.discover(resume_stream=self._resume_after_switch)
            return

        # Hardware topology changed while connected (e.g. switched Wired USB <-> 2.4 GHz)
        if sig != self._last_signature:
            has_wired = any(vid == core.WIRED_VID for vid, _, _ in sig)
            cur_wired = bool(self.receiver_info and self.receiver_info.is_wired)
            cur_present = bool(
                self.receiver_info
                and any(
                    vid == self.receiver_info.vid and pid == self.receiver_info.pid
                    for vid, pid, _ in sig
                )
            )
            if (has_wired != cur_wired) or not cur_present:
                was_streaming = self.controller is not None
                self.discover(resume_stream=was_streaming)
            else:
                self._last_signature = sig

    def _paint_status_dot(self):
        if not hasattr(self, "_tokens"):
            return
        colour = self._tokens["ok"] if self.device_ok else (
            self._tokens["muted"] if self._thread and self._thread.isRunning()
            else self._tokens["danger"]
        )
        self.dot.setStyleSheet(f"color: {colour}; font-size: 12px;")

    def show_banner(self, text: str, action_label: str = "Reconnect"):
        self.banner_action_btn.setText(action_label)
        self.banner_text.setText("⚠  " + text)
        self.banner.setVisible(True)

    def _on_banner_action(self):
        if self._software_disconnected:
            self.reconnect_software_rgb()
        else:
            self.discover()

    def reconnect_software_rgb(self):
        """Reconnect software RGB streaming after a hotkey disconnect or stop."""
        self._software_disconnected = False
        if not self.device_ok or self.receiver_info is None:
            self.discover(resume_stream=True)
            return
        self.start_stream(skip_confirm=self._session_confirmed)

    # ------------------------------------------------------------------
    # Streaming
    # ------------------------------------------------------------------
    def start_stream(self, skip_confirm: bool = False):
        if self.controller is not None:
            return
        if not self.device_ok or self.receiver_info is None:
            self.show_banner("No Hydra 10 device available. Connect via USB cable or 2.4 GHz dongle.")
            return
        if self.state.effect == "music" and not (
            self.lighting_page.audio and self.lighting_page.audio.running
        ):
            if not self.lighting_page.enable_audio():
                self.state.effect = "solid"
                self.lighting_page.apply_state_to_ui()
        if not skip_confirm and not dialogs.StartConfirmDialog.ask(self, info=self.receiver_info):
            return
        self._session_confirmed = True
        try:
            ctrl = core.HydraController(self.receiver_info, rate=self.rate_profile)
            ctrl.start(self.state, self.engine,
                       on_error=lambda msg: self._bridge.streamError.emit(msg))
            self.controller = ctrl
            self._software_disconnected = False
            self.banner.setVisible(False)
            self._frames = 0
            self._chunks = 0
            self._error = None
            self._last_frames = 0
            self._last_fps_time = time.perf_counter()
            self._fps = None
            self._disconnect_watcher.set_armed(True)
            self.lighting_page.set_streaming(True)
            self.settings_page.set_streaming(True)
            if self.receiver_info.is_wired:
                self.lighting_page.set_page_status("Streaming · USB Wired (0x08 · Fn+Esc to disconnect)")
                self.status_left.setText("USB Wired · transient cmd 0x08 · Fn+Esc releases RGB")
            else:
                self.lighting_page.set_page_status("Streaming · 2.4 GHz (0x88 · Fn+Esc to disconnect)")
                self.status_left.setText("2.4 GHz dongle · transient cmd 0x88 · Fn+Esc releases RGB")
            self.settings_page.set_device(self.receiver_info, True, None)
            self._update_tray_actions()
        except Exception as exc:
            self.controller = None
            self._disconnect_watcher.set_armed(False)
            self.show_banner(f"Could not start: {exc}")
            QMessageBox.warning(self, "Could not start", str(exc))

    def _set_rate(self, name: str):
        """Pacing profile applies immediately to a running stream."""
        self.rate_profile = name if name in core.RATE_PROFILES else "safe"
        if self.controller is not None:
            self.controller.set_rate(self.rate_profile)

    def _set_wired_order(self, order: str):
        """Change wired RGB/GRB byte order live."""
        self.state.wired_order = order if order in core.WIRED_CHANNEL_ORDERS else "RGB"

    def stop_stream(self, manual: bool = False):
        self._disconnect_watcher.set_armed(False)
        if manual:
            self._resume_after_switch = False
        if self.controller is not None:
            try:
                self.controller.stop()
                self.controller.close()
                self._frames = self.controller.frames_sent
                self._chunks = self.controller.chunks_sent
                self._error = self.controller.last_error
            except Exception:
                pass
            self.controller = None
        if manual:
            self.lighting_page.stop_audio()
        self.lighting_page.set_streaming(False)
        self.settings_page.set_streaming(False)
        self._fps = None
        self.lighting_page.set_page_status("Stopped · firmware lighting active")
        self._update_tray_actions()
        self._update_stats()

    def _on_disconnect_hotkey(self, trigger: str):
        """Software-only disconnect triggered by Fn + Esc (typing stays 100% intact)."""
        if self.controller is None:
            return
        self.stop_stream(manual=True)
        self._software_disconnected = True
        self.lighting_page.set_page_status(f"Disconnected ({trigger}) · onboard mode active")
        self.status_left.setText(
            f"Software RGB disconnected ({trigger}) · typing unaffected · onboard lighting active"
        )
        self.settings_page.conn_status.setText(
            f"RGB interface released ({trigger}) · click Start or Reconnect RGB to resume"
        )
        self.show_banner(
            f"Software RGB disconnected via {trigger}. Keyboard typing stays uninterrupted and onboard lighting is active.",
            action_label="Reconnect RGB",
        )
        if self._tray is not None and self._tray.isVisible() and (not self.isVisible() or self.isMinimized()):
            self._tray.showMessage(
                "Portronics Hydra 10 RGB",
                f"Software RGB disconnected ({trigger}). Onboard lighting active; use tray to reconnect.",
                self.windowIcon(),
                2200,
            )

    def return_to_stock(self):
        self.stop_stream(manual=True)
        dialogs.stock_message(self)

    def _on_stream_error(self, message: str):
        # If hardware was just unplugged or switched modes, let _check_hotplug auto-reconnect
        if not core.connected_signature():
            self.stop_stream(manual=False)
            self._resume_after_switch = True
            return
        self.stop_stream(manual=True)
        self._error = message
        self.show_banner(
            f"Streaming stopped: {message}  Unplug the cable/dongle, wait 5 seconds, "
            "replug, then press Reconnect."
        )
        QMessageBox.warning(
            self, "Streaming stopped",
            f"{message}\n\nStop and unplug the cable/receiver, wait 5 seconds, replug, "
            "then check typing and the Fn lighting keys.",
        )

    # ------------------------------------------------------------------
    # Stats / lifecycle
    # ------------------------------------------------------------------
    def _update_stats(self):
        now = time.perf_counter()
        if self.controller is not None:
            frames = self.controller.frames_sent
            chunks = self.controller.chunks_sent
            self._error = self.controller.last_error
            if now - self._last_fps_time >= 0.5:
                delta = frames - self._last_frames
                self._fps = delta / (now - self._last_fps_time)
                self._last_frames = frames
                self._last_fps_time = now
        else:
            frames, chunks = self._frames, self._chunks
        fps_text = "—" if self._fps is None else f"{self._fps:.1f} fps"
        self.stats_label.setText(
            f"frames {frames} · chunks {chunks} · {fps_text}"
            + (f" · error: {self._error}" if self._error else "")
        )
        self.settings_page.set_stats(frames, chunks, self._fps, self._error)

    # ------------------------------------------------------------------
    # System tray
    # ------------------------------------------------------------------
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self.windowIcon(), self)
        tray.setToolTip("Portronics Hydra 10 RGB Controller")

        menu = QMenu(self)
        open_act = QAction("Open Controller", self)
        open_act.triggered.connect(self.restore_from_tray)
        menu.addAction(open_act)

        reconn_act = QAction("Start / Reconnect Software RGB", self)
        reconn_act.setEnabled(False)
        reconn_act.triggered.connect(self.reconnect_software_rgb)
        menu.addAction(reconn_act)
        self._tray_reconnect_action = reconn_act

        stop_act = QAction("Disconnect Software RGB (Fn+Esc)", self)
        stop_act.setEnabled(False)
        stop_act.triggered.connect(lambda: self.stop_stream(manual=True))
        menu.addAction(stop_act)
        self._tray_stop_action = stop_act

        menu.addSeparator()
        exit_act = QAction("Exit", self)
        exit_act.triggered.connect(self.exit_application)
        menu.addAction(exit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _update_tray_actions(self):
        streaming = self.controller is not None
        if self._tray_stop_action is not None:
            self._tray_stop_action.setEnabled(streaming)
        if self._tray_reconnect_action is not None:
            self._tray_reconnect_action.setEnabled(bool(self.device_ok and not streaming))

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            if self.isVisible() and not self.isMinimized():
                self.raise_()
                self.activateWindow()
            else:
                self.restore_from_tray()

    def restore_from_tray(self):
        if self.isMinimized():
            self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                hwnd = int(self.winId())
                user32 = ctypes.windll.user32
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            except Exception:
                pass

    def exit_application(self):
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def changeEvent(self, event):
        if (
            event.type() == QEvent.WindowStateChange
            and self.isMinimized()
            and self._tray is not None
            and not self._quitting
        ):
            QTimer.singleShot(0, self.hide)
        super().changeEvent(event)

    def closeEvent(self, event):
        if not self._quitting and self._tray is not None and self._tray.isVisible():
            event.ignore()
            self.hide()
            if not self._tray_notified:
                self._tray.showMessage(
                    "Portronics Hydra 10 RGB",
                    "Still running in the system tray. Click to open or right-click to Exit.",
                    self.windowIcon(),
                    2500,
                )
                self._tray_notified = True
            return

        self.stop_stream(manual=True)
        self._disconnect_watcher.stop()
        self.screen.close()
        self.lighting_page.shutdown()
        self.keybindings_page.shutdown()
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(1500)
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)


class _Bridge(QObject):
    streamError = Signal(str)
