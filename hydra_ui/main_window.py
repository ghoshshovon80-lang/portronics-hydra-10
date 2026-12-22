"""Modern desktop shell for Portronics Hydra 10 RGB Control Suite."""

from __future__ import annotations

import ctypes
import sys
import time

from PySide6.QtCore import QEvent, QObject, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen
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
from hydra_ui import automation, config, dialogs, profiles
from hydra_ui.extras import AudioReactive, ScreenSampler
from hydra_ui.hotkeys import SoftwareDisconnectWatcher
from hydra_ui.pages.dashboard import DashboardPage
from hydra_ui.pages.keybindings import KeyBindingsPage
from hydra_ui.pages.lighting import LightingPage
from hydra_ui.pages.pixel_art import PixelArtPage
from hydra_ui.pages.profiles_auto import ProfilesAutomationPage
from hydra_ui.pages.settings import SettingsPage
from hydra_ui.pages.sync_studio import SyncStudioPage
from hydra_ui.pixel_art import PixelArtEngine
from hydra_ui.profiles import resource_path
from hydra_ui.theme import apply_theme
from hydra_ui.widgets.icons import SpinIconButton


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
        self.setFixedSize(40, 24)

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
        edge = QColor(self.tokens["accent"])
        edge.setAlpha(185)
        key_fill = QColor(self.tokens["accent"])
        key_fill.setAlpha(55)
        p.setPen(QPen(edge, 0.7))
        p.setBrush(key_fill)
        for key in core.KEYS:
            rect = QRectF(key.x * unit, key.row * key_h, max(1.4, key.w * unit - 0.8), key_h - 0.8)
            p.drawRoundedRect(rect, 1.1, 1.1)
        p.end()


class MainWindow(QMainWindow):
    def __init__(self, start_minimized: bool = False):
        super().__init__()
        self.setWindowTitle("Portronics Hydra 10 RGB Studio")
        icon = load_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
        self.resize(1320, 840)
        self.setMinimumSize(1120, 720)

        profiles.seed_defaults_if_empty()
        self.cfg = config.load_settings()

        self.state = core.LightingState()
        self.state.wired_order = self.cfg.wired_order
        self.state.music_floor = self.cfg.music_floor
        self.state.music_palette = self.cfg.music_palette
        if len(self.cfg.music_custom_colors) == 3:
            self.state.music_custom_colors = tuple(self.cfg.music_custom_colors)  # type: ignore[assignment]

        self.screen = ScreenSampler()
        self.screen.configure(
            zone=self.cfg.screen_zone,
            fps_cap=self.cfg.screen_fps,
            saturation_boost=self.cfg.screen_saturation,
            smoothing=self.cfg.screen_smoothing,
        )
        self.pixel_art_engine = PixelArtEngine()
        self.engine = core.EffectEngine(
            self.screen.sample,
            pixel_art_sampler=self.pixel_art_engine.sample,
        )
        self.audio: AudioReactive | None = None

        self.controller: core.HydraController | None = None
        self.receiver_info: core.ReceiverInfo | None = None
        self.device_ok = False
        self.rate_profile = self.cfg.rate_profile if self.cfg.rate_profile in core.RATE_PROFILES else "safe"
        self.active_profile_name = self.cfg.last_profile or ""
        self._effect_before_off = "solid"
        self._effect_before_pixel_art = "solid"
        self._auto_applied_profile: str | None = None
        self._last_fg_exe = ""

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
        self._session_confirmed = bool(self.cfg.auto_start_rgb)
        self._quitting = False
        self._tray_notified = False
        self._start_minimized = start_minimized or self.cfg.launch_minimized
        self._tokens: dict[str, str] = {}

        self._tray: QSystemTrayIcon | None = None
        self._tray_toggle_stream_act: QAction | None = None
        self._tray_lights_act: QAction | None = None
        self._tray_profile_menu: QMenu | None = None

        self._bridge = _Bridge()
        self._bridge.streamError.connect(self._on_stream_error)

        # Background automation watchers
        self._disconnect_watcher = SoftwareDisconnectWatcher(self, mode=self.cfg.hotkey_mode)
        self._disconnect_watcher.disconnectTriggered.connect(self._on_disconnect_hotkey)
        self._disconnect_watcher.start()

        self._sysmon = automation.SystemMonitorWorker(self.state)
        self._sysmon.start()

        self._reactive_watcher = automation.ReactiveTypingWatcher(self.state, self)
        self._fg_monitor = automation.ForegroundAppMonitor(self)
        self._fg_monitor.foregroundChanged.connect(self._on_foreground_changed)
        self._fg_monitor.start()

        self._idle_monitor = automation.IdleMonitor(self)
        self._idle_monitor.configure(self.cfg.idle_timeout_min, self.cfg.idle_action)
        self._idle_monitor.idleStateChanged.connect(self._on_idle_changed)

        self._accent_timer = QTimer(self)
        self._accent_timer.setSingleShot(True)
        self._accent_timer.setInterval(90)
        self._accent_timer.timeout.connect(self._refresh_theme)

        self._build_ui()
        self._load_initial_profile()
        self._setup_tray()
        self._refresh_theme()

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._update_stats)
        self._timer.start()

        self._hotplug_timer = QTimer(self)
        self._hotplug_timer.setInterval(1500)
        self._hotplug_timer.timeout.connect(self._check_hotplug)
        self._hotplug_timer.start()

        QTimer.singleShot(150, lambda: self.discover(resume_stream=self.cfg.auto_start_rgb))

    # ------------------------------------------------------------------
    # Shell Layout
    # ------------------------------------------------------------------
    def _build_ui(self):
        root = QWidget()
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        shell.addWidget(self._build_sidebar())

        right = QWidget()
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(0, 0, 0, 0)
        r_lay.setSpacing(0)

        # Reconnecting / Hotkey Banner
        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        b_lay = QHBoxLayout(self.banner)
        b_lay.setContentsMargins(14, 8, 14, 8)
        b_lay.setSpacing(10)
        self.banner_text = QLabel("")
        self.banner_text.setWordWrap(True)
        b_lay.addWidget(self.banner_text, 1)
        self.banner_action_btn = QPushButton("Reconnect")
        self.banner_action_btn.clicked.connect(self._on_banner_action)
        b_lay.addWidget(self.banner_action_btn)
        close_btn = QPushButton("✕")
        close_btn.setProperty("role", "icon")
        close_btn.setFixedWidth(28)
        close_btn.clicked.connect(lambda: self.banner.setVisible(False))
        b_lay.addWidget(close_btn)
        self.banner.setVisible(False)

        banner_wrap = QWidget()
        bw = QHBoxLayout(banner_wrap)
        bw.setContentsMargins(18, 10, 18, 0)
        bw.addWidget(self.banner)
        r_lay.addWidget(banner_wrap)

        # Main Pages Stack
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(18, 14, 18, 8)

        self.pages = QStackedWidget()
        self.dashboard_page = DashboardPage(self.state, self.engine)
        self.lighting_page = LightingPage(self.state, self.engine)
        self.sync_page = SyncStudioPage(self.state, self.engine, self.screen)
        self.keybindings_page = KeyBindingsPage(self.state, self.engine)
        self.profiles_page = ProfilesAutomationPage(self.state)
        self.settings_page = SettingsPage(self.state, self.cfg)
        self.pixel_art_page = PixelArtPage(self.state, self.pixel_art_engine)

        for p in (
            self.dashboard_page,
            self.lighting_page,
            self.sync_page,
            self.keybindings_page,
            self.profiles_page,
            self.settings_page,
            self.pixel_art_page,
        ):
            self.pages.addWidget(p)

        body_lay.addWidget(self.pages)
        r_lay.addWidget(body, 1)
        r_lay.addWidget(self._build_status_strip())
        shell.addWidget(right, 1)

        self._wire_signals()

    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 16, 14, 14)
        lay.setSpacing(6)

        # Brand Header
        brand = QHBoxLayout()
        brand.setSpacing(10)
        self.mini = MiniKeyboard()
        brand.addWidget(self.mini)
        btxt = QVBoxLayout()
        btxt.setSpacing(0)
        t1 = QLabel("HYDRA 10")
        t1.setObjectName("DeviceName")
        t2 = QLabel("RGB CONTROL STUDIO")
        t2.setObjectName("Faint")
        btxt.addWidget(t1)
        btxt.addWidget(t2)
        brand.addLayout(btxt)
        brand.addStretch(1)
        lay.addLayout(brand)
        lay.addSpacing(12)

        # Nav Buttons
        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        nav_items = (
            (0, "⌂   Dashboard"),
            (1, "✦   Lighting Studio"),
            (2, "◈   Sync Studio"),
            (6, "▦   Pixel Art Studio"),
            (3, "⌨   Macros && Keybinds"),
            (4, "⊞   Profiles && Auto"),
            (5, "⚙   Settings && Updates"),
        )
        for idx, label in nav_items:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setProperty("role", "nav")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, i=idx: self.show_page(i))
            self.nav_group.addButton(btn, idx)
            lay.addWidget(btn)
            if idx == 0:
                btn.setChecked(True)

        lay.addStretch(1)

        # Sidebar Device & Stream Status Card
        dev_card = QFrame()
        dev_card.setObjectName("SubCard")
        dc_lay = QVBoxLayout(dev_card)
        dc_lay.setContentsMargins(12, 10, 12, 10)
        dc_lay.setSpacing(7)

        dot_row = QHBoxLayout()
        dot_row.setSpacing(6)
        self.dot = QLabel("●")
        self.dot.setStyleSheet("color: #8B94A7; font-size: 11px;")
        dot_row.addWidget(self.dot)
        self.side_conn_lbl = QLabel("Searching…")
        self.side_conn_lbl.setObjectName("SectionTitle")
        dot_row.addWidget(self.side_conn_lbl, 1)
        self.side_refresh_btn = SpinIconButton(kind="refresh", feedback_text="Refreshed!", size=26)
        self.side_refresh_btn.setToolTip("Refresh HID device, audio loopback & screen capture")
        self.side_refresh_btn.clicked.connect(self._refresh_all)
        dot_row.addWidget(self.side_refresh_btn)
        dc_lay.addLayout(dot_row)

        self.side_sub_lbl = QLabel("VID 258A / 3554")
        self.side_sub_lbl.setObjectName("Faint")
        dc_lay.addWidget(self.side_sub_lbl)

        self.side_prof_lbl = QLabel("Profile: Custom")
        self.side_prof_lbl.setObjectName("Mono")
        dc_lay.addWidget(self.side_prof_lbl)

        self.side_stream_btn = QPushButton("Start Software RGB")
        self.side_stream_btn.setProperty("role", "primary")
        self.side_stream_btn.setMinimumHeight(34)
        self.side_stream_btn.clicked.connect(self._toggle_stream)
        dc_lay.addWidget(self.side_stream_btn)

        lay.addWidget(dev_card)
        return side

    def _build_status_strip(self) -> QWidget:
        strip = QFrame()
        strip.setObjectName("StatusStrip")
        strip.setFixedHeight(32)
        lay = QHBoxLayout(strip)
        lay.setContentsMargins(18, 0, 18, 0)
        self.status_left = QLabel("Preview ready · Transient 0x08 / 0x88 only · Zero persistent writes")
        self.status_left.setObjectName("Faint")
        lay.addWidget(self.status_left)
        lay.addStretch(1)
        self.stats_label = QLabel("frames 0 · packets 0 · — fps")
        self.stats_label.setObjectName("Mono")
        lay.addWidget(self.stats_label)
        return strip

    def _wire_signals(self):
        # Dashboard
        self.dashboard_page.startRequested.connect(self.start_stream)
        self.dashboard_page.stopRequested.connect(lambda: self.stop_stream(manual=True))
        self.dashboard_page.toggleOffRequested.connect(self.toggle_lighting_off)
        self.dashboard_page.brightnessChanged.connect(self._on_quick_brightness)
        self.dashboard_page.profileSelected.connect(self.activate_profile)
        self.dashboard_page.navigateRequested.connect(self.show_page)

        # Lighting Studio
        self.lighting_page.set_recent_colors(self.cfg.recent_colors)
        self.lighting_page.effectSelected.connect(self.select_effect)
        self.lighting_page.colorChanged.connect(self._on_color_changed)
        self.lighting_page.recentColorsChanged.connect(self._on_recent_colors)
        self.lighting_page.reactiveToggled.connect(self._on_reactive_toggled)
        self.lighting_page.navigateSyncRequested.connect(lambda: self.show_page(2))

        # Sync Studio
        self.sync_page.apply_settings(
            self.cfg.screen_zone,
            self.cfg.screen_fps,
            self.cfg.screen_saturation,
            self.cfg.screen_smoothing,
            self.cfg.music_sensitivity,
            self.cfg.music_smoothing,
            self.cfg.music_floor,
            self.cfg.music_palette,
            self.cfg.music_custom_colors,
        )
        self.sync_page.activateScreenRequested.connect(lambda: self.select_effect("screen"))
        self.sync_page.toggleMusicRequested.connect(self._toggle_music)
        self.sync_page.refreshScreenRequested.connect(self._refresh_screen)
        self.sync_page.refreshMusicRequested.connect(self._refresh_music)
        self.sync_page.screenConfigChanged.connect(self._on_screen_cfg)
        self.sync_page.musicConfigChanged.connect(self._on_music_cfg)
        self.sync_page.musicCustomColorsChanged.connect(self._on_music_custom_colors)

        # Profiles & Automation
        self.profiles_page.apply_settings(
            self.cfg.auto_switch_enabled,
            self.cfg.default_profile,
            self.cfg.app_rules,
            self.cfg.idle_timeout_min,
            self.cfg.idle_action,
        )
        self.profiles_page.profileLoaded.connect(self.activate_profile)
        self.profiles_page.profilesChanged.connect(self._on_profiles_changed)
        self.profiles_page.autoSwitchChanged.connect(self._on_auto_switch_changed)
        self.profiles_page.idleConfigChanged.connect(self._on_idle_cfg_changed)

        # Settings & Updates
        self.settings_page.reconnectRequested.connect(self.discover)
        self.settings_page.refreshHardwareRequested.connect(self._refresh_hardware)
        self.settings_page.rateChanged.connect(self._set_rate)
        self.settings_page.wiredOrderChanged.connect(self._set_wired_order)
        self.settings_page.disconnectHotkeyChanged.connect(self._on_hotkey_changed)
        self.settings_page.themeChanged.connect(self._on_theme_changed)
        self.settings_page.accentSyncChanged.connect(self._on_accent_sync_changed)
        self.settings_page.startupChanged.connect(self._on_startup_changed)
        self.settings_page.autoStartRgbChanged.connect(self._on_autostart_rgb_changed)
        self.settings_page.settingsImported.connect(self._on_settings_imported)

        # Pixel Art & Shape Studio
        self.pixel_art_page.applyRequested.connect(self._on_pixel_art_apply)
        self.pixel_art_page.livePreviewToggled.connect(self._on_pixel_art_live_preview)
        self.pixel_art_page.animationStateChanged.connect(self._on_pixel_art_state_changed)

    def show_page(self, index: int):
        self.pages.setCurrentIndex(index)
        btn = self.nav_group.button(index)
        if btn is not None:
            btn.setChecked(True)

    # ------------------------------------------------------------------
    # Theme & Dynamic Accent Sync
    # ------------------------------------------------------------------
    def _active_accent_hex(self) -> str:
        if self.cfg.sync_accent_with_rgb:
            return self.state.color
        return self.cfg.custom_accent

    def _refresh_theme(self):
        accent = self._active_accent_hex()
        tokens = apply_theme(QApplication.instance(), self.cfg.theme, accent)
        self._tokens = tokens
        self.mini.set_palette(tokens)
        self.side_refresh_btn.set_palette_tokens(tokens)
        self.dashboard_page.apply_palette(tokens)
        self.lighting_page.apply_palette(tokens)
        self.sync_page.apply_palette(tokens)
        self.keybindings_page.apply_palette(tokens)
        self.profiles_page.apply_palette(tokens)
        self.settings_page.apply_palette(tokens)
        self.pixel_art_page.apply_palette(tokens)
        self._paint_status_dot()

    def _on_color_changed(self, _hex_color: str):
        if self.cfg.sync_accent_with_rgb:
            self._accent_timer.start()

    def _on_recent_colors(self, recents: list[str]):
        self.cfg.recent_colors = recents
        config.save_settings(self.cfg)

    def _on_theme_changed(self, theme_name: str):
        self.cfg.theme = theme_name
        config.save_settings(self.cfg)
        self._refresh_theme()

    def _on_accent_sync_changed(self, sync: bool, custom_hex: str):
        self.cfg.sync_accent_with_rgb = sync
        self.cfg.custom_accent = custom_hex
        config.save_settings(self.cfg)
        self._refresh_theme()

    # ------------------------------------------------------------------
    # Profiles, Effects & Sync
    # ------------------------------------------------------------------
    def _load_initial_profile(self):
        names = profiles.profile_names()
        target = self.cfg.last_profile if self.cfg.last_profile in names else (names[0] if names else "")
        if target:
            self.activate_profile(target, auto=True)
        else:
            self.dashboard_page.refresh_profiles("")
            self.profiles_page.refresh_profiles()

    def activate_profile(self, name: str, auto: bool = False):
        try:
            data = profiles.load_data(name)
            profiles.apply_data(data, self.state)
        except Exception:
            return
        self.active_profile_name = name
        if not auto:
            self.cfg.last_profile = name
            config.save_settings(self.cfg)
        self.side_prof_lbl.setText(f"Profile: {name}")

        if self.state.effect == "music":
            if not self.enable_audio(silent=True):
                self.state.effect = "solid"
        elif self.audio is not None:
            self.stop_audio()

        if self.state.effect != "pixel_art" and self.pixel_art_page.is_active():
            self.pixel_art_page.set_applied_active(False)
            self.pixel_art_page.set_live_preview_state(False)

        self._reactive_watcher.set_enabled(
            self.state.effect == "reactive" and self.cfg.reactive_enabled
        )
        self._sync_idle_suppression()
        self.lighting_page.apply_state_to_ui()
        self.dashboard_page.refresh_profiles(name)
        self.sync_page.update_status(bool(self.audio and self.audio.running), self.audio.device_name if self.audio else "")
        self._rebuild_tray_profiles()
        if self.cfg.sync_accent_with_rgb:
            self._accent_timer.start()

    def _on_profiles_changed(self):
        self.dashboard_page.refresh_profiles(self.active_profile_name)
        self._rebuild_tray_profiles()

    def select_effect(self, key: str) -> bool:
        if key == "screen" and not ScreenSampler.available():
            QMessageBox.warning(self, "Screen Sync Unavailable", "Pillow is not installed.\n\npip install Pillow")
            self.lighting_page.apply_state_to_ui()
            return False

        if key == "music":
            if not self.enable_audio():
                self.lighting_page.apply_state_to_ui()
                return False
        elif self.audio is not None:
            self.stop_audio()

        if key != "off":
            self._effect_before_off = key
        if key != "pixel_art" and self.pixel_art_page.is_active():
            self.pixel_art_page.set_applied_active(False)
            self.pixel_art_page.set_live_preview_state(False)

        self.state.effect = key
        self._reactive_watcher.set_enabled(key == "reactive" and self.cfg.reactive_enabled)
        self._sync_idle_suppression()
        self.lighting_page.apply_state_to_ui()
        self.sync_page.update_status(bool(self.audio and self.audio.running), self.audio.device_name if self.audio else "")
        self._update_tray_actions()
        return True

    def toggle_lighting_off(self):
        if self.state.effect == "off":
            self.select_effect(self._effect_before_off or "solid")
        else:
            self._effect_before_off = self.state.effect
            self.select_effect("off")

    def _on_quick_brightness(self, val: int):
        self.state.brightness = val
        self.lighting_page.apply_state_to_ui()

    def _on_reactive_toggled(self, enabled: bool):
        self.cfg.reactive_enabled = enabled
        config.save_settings(self.cfg)
        self._reactive_watcher.set_enabled(enabled and self.state.effect == "reactive")

    def enable_audio(self, silent: bool = False) -> bool:
        if self.audio and self.audio.running:
            return True
        if not AudioReactive.available():
            if not silent:
                QMessageBox.warning(self, "Music Sync Unavailable", "Install numpy and soundcard:\n\npip install numpy soundcard")
            return False
        if not silent and not dialogs.music_permission(self):
            return False
        try:
            audio = AudioReactive(self.state)
            audio.configure(sensitivity=self.cfg.music_sensitivity, smoothing=self.cfg.music_smoothing)
            audio.start()
            self.audio = audio
            self._sync_idle_suppression()
            self.sync_page.update_status(True, audio.device_name)
            return True
        except Exception as exc:
            if not silent:
                QMessageBox.warning(self, "Audio Unavailable", str(exc))
            return False

    def stop_audio(self):
        if self.audio is not None:
            self.audio.stop()
            self.audio = None
            self.sync_page.update_status(False, "")
        self._sync_idle_suppression()

    def _on_pixel_art_apply(self, active: bool):
        if active:
            if self.state.effect != "pixel_art":
                self._effect_before_pixel_art = self.state.effect
            if self.audio is not None:
                self.stop_audio()
            self.state.pixel_art_is_static = self.pixel_art_engine.is_static_output()
            self.state.effect = "pixel_art"
            self._reactive_watcher.set_enabled(False)
            self.pixel_art_page.set_applied_active(True)
            self._sync_idle_suppression()
            self.lighting_page.apply_state_to_ui()
            self._update_tray_actions()
            if self.device_ok and self.controller is None:
                self.start_stream(skip_confirm=self._session_confirmed)
        else:
            self.pixel_art_page.set_applied_active(False)
            self.pixel_art_page.set_live_preview_state(False)
            fallback = self._effect_before_pixel_art or "solid"
            if fallback == "pixel_art":
                fallback = "solid"
            self.select_effect(fallback)

    def _on_pixel_art_live_preview(self, enabled: bool):
        self.pixel_art_page.set_live_preview_state(enabled)
        if enabled:
            if self.state.effect != "pixel_art":
                self._effect_before_pixel_art = self.state.effect
            if self.audio is not None:
                self.stop_audio()
            self.state.pixel_art_is_static = self.pixel_art_engine.is_static_output()
            self.state.effect = "pixel_art"
            self._reactive_watcher.set_enabled(False)
            if self.device_ok and self.controller is None:
                self.start_stream(skip_confirm=self._session_confirmed)
        else:
            if not self.pixel_art_page._applied_active and self.state.effect == "pixel_art":
                fallback = self._effect_before_pixel_art or "solid"
                if fallback == "pixel_art":
                    fallback = "solid"
                self.select_effect(fallback)
        self._sync_idle_suppression()
        self.lighting_page.apply_state_to_ui()
        self._update_tray_actions()

    def _on_pixel_art_state_changed(self):
        self.state.pixel_art_is_static = self.pixel_art_engine.is_static_output()
        self._sync_idle_suppression()

    def _sync_idle_suppression(self):
        music_active = (self.state.effect == "music") and (self.audio is not None and self.audio.running)
        pixel_active = (self.state.effect == "pixel_art") and self.pixel_art_page.is_active()
        suppress = music_active or pixel_active
        self._idle_monitor.set_suppressed(suppress)
        if suppress:
            self.state.idle_multiplier = 1.0

    def _toggle_music(self):
        if self.audio and self.audio.running:
            self.stop_audio()
            if self.state.effect == "music":
                self.select_effect("solid")
        else:
            if self.enable_audio():
                self.select_effect("music")

    def _refresh_screen(self):
        self.screen.reinitialize()
        self.status_left.setText("Screen Sync GDI capture re-initialized")

    def _refresh_music(self):
        if self.audio is not None and self.audio.running:
            try:
                self.audio.restart()
                self.sync_page.update_status(True, self.audio.device_name)
                self.status_left.setText(f"Audio loopback refreshed ({self.audio.device_name})")
            except Exception as exc:
                QMessageBox.warning(self, "Audio Refresh Failed", str(exc))
        elif self.state.effect == "music":
            self.enable_audio(silent=True)

    def _refresh_hardware(self):
        was_streaming = self.controller is not None
        self.discover(resume_stream=was_streaming)

    def _refresh_all(self):
        self._refresh_screen()
        if self.audio is not None and self.audio.running:
            try:
                self.audio.restart()
                self.sync_page.update_status(True, self.audio.device_name)
            except Exception:
                pass
        self._refresh_hardware()

    def _on_screen_cfg(self, zone: str, fps: int, sat: float, smooth: float):
        self.cfg.screen_zone = zone
        self.cfg.screen_fps = fps
        self.cfg.screen_saturation = sat
        self.cfg.screen_smoothing = smooth
        config.save_settings(self.cfg)
        self.screen.configure(zone=zone, fps_cap=fps, saturation_boost=sat, smoothing=smooth)

    def _on_music_cfg(self, sens: float, smooth: float, floor: float, palette: str):
        self.cfg.music_sensitivity = sens
        self.cfg.music_smoothing = smooth
        self.cfg.music_floor = floor
        self.cfg.music_palette = palette
        config.save_settings(self.cfg)
        self.state.music_floor = floor
        self.state.music_palette = palette
        if self.audio is not None:
            self.audio.configure(sensitivity=sens, smoothing=smooth)

    def _on_music_custom_colors(self, colors: list[str]):
        if len(colors) == 3:
            self.cfg.music_custom_colors = list(colors)
            self.state.music_custom_colors = (colors[0], colors[1], colors[2])
            config.save_settings(self.cfg)

    # ------------------------------------------------------------------
    # Per-App Auto-Switch & Idle Monitor
    # ------------------------------------------------------------------
    def _on_auto_switch_changed(self, enabled: bool, default_prof: str, rules: list):
        self.cfg.auto_switch_enabled = enabled
        self.cfg.default_profile = default_prof
        self.cfg.app_rules = rules
        config.save_settings(self.cfg)
        if not enabled and self._auto_applied_profile is not None:
            self._auto_applied_profile = None
            if default_prof:
                self.activate_profile(default_prof, auto=True)
        elif enabled:
            self._apply_foreground_rule(self._last_fg_exe)

    def _on_foreground_changed(self, exe: str, title: str):
        self._last_fg_exe = exe
        matched = self._match_rule(exe) if self.cfg.auto_switch_enabled else None
        self.profiles_page.update_live_foreground(exe, title, matched)
        if self.cfg.auto_switch_enabled:
            self._apply_foreground_rule(exe)

    def _match_rule(self, exe: str) -> str | None:
        low = exe.strip().lower()
        if not low:
            return None
        for rule in self.cfg.app_rules:
            if rule.get("exe", "").strip().lower() == low:
                return rule.get("profile")
        return None

    def _apply_foreground_rule(self, exe: str):
        matched = self._match_rule(exe)
        if matched:
            if self.active_profile_name != matched:
                self._auto_applied_profile = matched
                self.activate_profile(matched, auto=True)
        elif self._auto_applied_profile is not None:
            self._auto_applied_profile = None
            fallback = self.cfg.default_profile
            if fallback and fallback != self.active_profile_name:
                self.activate_profile(fallback, auto=True)

    def _on_idle_cfg_changed(self, timeout_min: int, action: str):
        self.cfg.idle_timeout_min = timeout_min
        self.cfg.idle_action = action
        config.save_settings(self.cfg)
        self._idle_monitor.configure(timeout_min, action)

    def _on_idle_changed(self, is_idle: bool, multiplier: float):
        self.state.idle_multiplier = 1.0 if self._idle_monitor.suppressed else multiplier
        self.profiles_page.update_idle_status(
            is_idle,
            self._idle_monitor.current_idle_seconds(),
            self.cfg.idle_timeout_min,
            suppressed=self._idle_monitor.suppressed,
        )

    # ------------------------------------------------------------------
    # Hardware Discovery & Hot-Plug
    # ------------------------------------------------------------------
    def discover(self, resume_stream: bool = False):
        if self.controller is not None:
            self.stop_stream(manual=False)
        self._resume_after_switch = resume_stream
        self.side_conn_lbl.setText("Searching…")
        self.side_sub_lbl.setText("Scanning USB / 2.4 GHz")
        self.side_stream_btn.setEnabled(False)
        self.dot.setStyleSheet("color: #8B94A7; font-size: 11px;")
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
            self.side_conn_lbl.setText("USB Wired" if info.is_wired else "2.4 GHz Dongle")
            self.side_sub_lbl.setText(f"{info.vid:04X}:{info.pid:04X} · Ready")
            if info.is_wired:
                self.status_left.setText("USB Wired (258A:010C) · Transient cmd 0x08 · Safe mode")
            else:
                self.status_left.setText("2.4 GHz Dongle (3554:FA09) · Transient cmd 0x88 · Safe mode")
            self.side_stream_btn.setEnabled(True)
            self.dashboard_page.update_device(info, True)
            self.settings_page.set_device(info, True, None)
            self._paint_status_dot()
            self._update_tray_actions()
            if resume and not self._software_disconnected:
                self.start_stream(skip_confirm=True)
        else:
            self.receiver_info = None
            self.device_ok = False
            self.side_conn_lbl.setText("Disconnected")
            self.side_sub_lbl.setText("Reconnecting…")
            self.side_stream_btn.setEnabled(False)
            self.status_left.setText("Device Disconnected — Reconnecting…")
            self.dashboard_page.update_device(None, False)
            self.settings_page.set_device(None, False, err)
            self._paint_status_dot()
            self.show_banner(
                "Device Disconnected — Reconnecting… Plug in your Hydra 10 USB cable (Wired mode) "
                "or 2.4 GHz receiver to resume automatically."
                + (f" ({err})" if err else "")
            )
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
                self.side_conn_lbl.setText("Disconnected")
                self.side_sub_lbl.setText("Reconnecting…")
                self.side_stream_btn.setEnabled(False)
                self.status_left.setText("Device Disconnected — Reconnecting…")
                self.dashboard_page.update_device(None, False)
                self.settings_page.set_device(None, False, "Device unplugged")
                self._paint_status_dot()
                self.show_banner(
                    "Device Disconnected — Reconnecting… Plug in the USB cable or 2.4 GHz dongle."
                )
                self._update_tray_actions()
            return

        if not self.device_ok:
            self.discover(resume_stream=self._resume_after_switch)
            return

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
        if not self._tokens:
            return
        colour = (
            self._tokens["ok"]
            if self.device_ok
            else (
                self._tokens["muted"]
                if self._thread and self._thread.isRunning()
                else self._tokens["danger"]
            )
        )
        self.dot.setStyleSheet(f"color: {colour}; font-size: 11px;")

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
        self._software_disconnected = False
        if not self.device_ok or self.receiver_info is None:
            self.discover(resume_stream=True)
            return
        self.start_stream(skip_confirm=self._session_confirmed)

    # ------------------------------------------------------------------
    # Streaming Lifecycle
    # ------------------------------------------------------------------
    def _toggle_stream(self):
        if self.controller is not None:
            self.stop_stream(manual=True)
        else:
            self.start_stream()

    def start_stream(self, skip_confirm: bool = False):
        if self.controller is not None:
            return
        if not self.device_ok or self.receiver_info is None:
            self.show_banner("Device Disconnected — Connect USB cable or 2.4 GHz dongle first.")
            return
        if self.state.effect == "music" and not (self.audio and self.audio.running):
            if not self.enable_audio():
                self.select_effect("solid")
        if not skip_confirm and not self._session_confirmed:
            if not dialogs.StartConfirmDialog.ask(self, info=self.receiver_info):
                return
        self._session_confirmed = True
        try:
            ctrl = core.HydraController(self.receiver_info, rate=self.rate_profile)
            ctrl.start(
                self.state,
                self.engine,
                on_error=lambda msg: self._bridge.streamError.emit(msg),
            )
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
            self._sync_idle_suppression()
            self.side_stream_btn.setText("Pause Software RGB")
            self.dashboard_page.set_streaming(True, self.device_ok)
            if self.receiver_info.is_wired:
                self.status_left.setText("Streaming · USB Wired (0x08 · Fn+Esc releases RGB)")
            else:
                self.status_left.setText("Streaming · 2.4 GHz (0x88 · Fn+Esc releases RGB)")
            self._update_tray_actions()
        except Exception as exc:
            self.controller = None
            self._disconnect_watcher.set_armed(False)
            self.show_banner(f"Could not start streaming: {exc}")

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
            self.stop_audio()
        self.side_stream_btn.setText("Start Software RGB")
        self.dashboard_page.set_streaming(False, self.device_ok)
        self._fps = None
        if self.device_ok:
            self.status_left.setText("Paused · Onboard firmware lighting active")
        self._update_tray_actions()
        self._update_stats()

    def _on_disconnect_hotkey(self, trigger: str):
        if self.controller is None:
            return
        self.stop_stream(manual=True)
        self._software_disconnected = True
        self.status_left.setText(f"Software RGB released ({trigger}) · Typing active · Firmware lighting on")
        self.show_banner(
            f"Software RGB released via {trigger}. Typing remains uninterrupted and firmware lighting is active.",
            action_label="Reconnect RGB",
        )
        if self._tray is not None and self._tray.isVisible() and (not self.isVisible() or self.isMinimized()):
            self._tray.showMessage(
                "Portronics Hydra 10 RGB",
                f"Software RGB released ({trigger}). Use tray to resume.",
                self.windowIcon(),
                2200,
            )

    def _on_stream_error(self, message: str):
        if not core.connected_signature():
            self.stop_stream(manual=False)
            self._resume_after_switch = True
            return
        self.stop_stream(manual=False)
        self._resume_after_switch = True
        self._error = message
        self.show_banner(
            f"Device Disconnected / Stream interrupted ({message}) — Reconnecting…"
        )

    # ------------------------------------------------------------------
    # Settings callbacks
    # ------------------------------------------------------------------
    def _set_rate(self, name: str):
        self.rate_profile = name if name in core.RATE_PROFILES else "safe"
        self.cfg.rate_profile = self.rate_profile
        config.save_settings(self.cfg)
        if self.controller is not None:
            self.controller.set_rate(self.rate_profile)

    def _set_wired_order(self, order: str):
        val = order if order in core.WIRED_CHANNEL_ORDERS else "RGB"
        self.state.wired_order = val
        self.cfg.wired_order = val
        config.save_settings(self.cfg)

    def _on_hotkey_changed(self, mode: str):
        self.cfg.hotkey_mode = mode
        config.save_settings(self.cfg)
        self._disconnect_watcher.set_mode(mode)

    def _on_startup_changed(self, start_win: bool, launch_min: bool):
        ok, err = config.set_windows_startup(start_win, launch_min)
        if not ok and err:
            QMessageBox.warning(self, "Windows Startup", f"Could not update registry: {err}")
        self.cfg.start_with_windows = start_win
        self.cfg.launch_minimized = launch_min
        config.save_settings(self.cfg)

    def _on_autostart_rgb_changed(self, enabled: bool):
        self.cfg.auto_start_rgb = enabled
        config.save_settings(self.cfg)

    def _on_settings_imported(self, data: dict):
        for k, v in data.items():
            if hasattr(self.cfg, k):
                setattr(self.cfg, k, v)
        config.save_settings(self.cfg)
        self.settings_page.apply_config(self.cfg)
        self.profiles_page.apply_settings(
            self.cfg.auto_switch_enabled,
            self.cfg.default_profile,
            self.cfg.app_rules,
            self.cfg.idle_timeout_min,
            self.cfg.idle_action,
        )
        self._refresh_theme()
        QMessageBox.information(self, "Imported", "Settings imported and applied.")

    # ------------------------------------------------------------------
    # Telemetry & Stats Loop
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
            f"frames {frames} · packets {chunks} · {fps_text}"
            + (f" · error: {self._error}" if self._error else "")
        )
        self.settings_page.set_stats(frames, chunks, self._fps, self._error)

        auto_title = "Auto-Switch ON" if self.cfg.auto_switch_enabled else "Manual Mode"
        idle_txt = f"Idle {self.cfg.idle_timeout_min}m" if self.cfg.idle_timeout_min > 0 else "Idle Off"
        auto_sub = f"{len(self.cfg.app_rules)} rule(s) · {idle_txt}"
        self.dashboard_page.sync_state(
            self._fps,
            frames,
            chunks,
            auto_title,
            auto_sub,
            self._sysmon.cpu_pct,
            self._sysmon.temp_c,
        )
        self.profiles_page.update_idle_status(
            self.state.idle_multiplier < 0.99,
            self._idle_monitor.current_idle_seconds(),
            self.cfg.idle_timeout_min,
            suppressed=self._idle_monitor.suppressed,
        )

    # ------------------------------------------------------------------
    # System Tray
    # ------------------------------------------------------------------
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self.windowIcon(), self)
        tray.setToolTip("Portronics Hydra 10 RGB Studio")

        menu = QMenu(self)
        open_act = QAction("Open Hydra 10 Studio", self)
        open_act.triggered.connect(self.restore_from_tray)
        menu.addAction(open_act)

        self._tray_profile_menu = QMenu("Quick Profile Switch", menu)
        menu.addMenu(self._tray_profile_menu)
        self._rebuild_tray_profiles()

        menu.addSeparator()
        toggle_stream = QAction("Start Software RGB", self)
        toggle_stream.triggered.connect(self._tray_toggle_stream)
        menu.addAction(toggle_stream)
        self._tray_toggle_stream_act = toggle_stream

        lights_act = QAction("Toggle Lighting Off", self)
        lights_act.triggered.connect(self.toggle_lighting_off)
        menu.addAction(lights_act)
        self._tray_lights_act = lights_act

        menu.addSeparator()
        exit_act = QAction("Exit", self)
        exit_act.triggered.connect(self.exit_application)
        menu.addAction(exit_act)

        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray
        self._update_tray_actions()

    def _rebuild_tray_profiles(self):
        if self._tray_profile_menu is None:
            return
        self._tray_profile_menu.clear()
        names = profiles.profile_names()
        if not names:
            empty = QAction("(No saved profiles)", self)
            empty.setEnabled(False)
            self._tray_profile_menu.addAction(empty)
            return
        for name in names:
            act = QAction(name, self)
            act.setCheckable(True)
            act.setChecked(name == self.active_profile_name)
            act.triggered.connect(lambda _c=False, n=name: self.activate_profile(n))
            self._tray_profile_menu.addAction(act)

    def _tray_toggle_stream(self):
        if self.controller is not None:
            self.stop_stream(manual=True)
        else:
            self.reconnect_software_rgb()

    def _update_tray_actions(self):
        streaming = self.controller is not None
        if self._tray_toggle_stream_act is not None:
            self._tray_toggle_stream_act.setEnabled(bool(self.device_ok or streaming))
            self._tray_toggle_stream_act.setText(
                "Pause Software RGB (Return to Firmware)" if streaming else "Resume / Start Software RGB"
            )
        if self._tray_lights_act is not None:
            self._tray_lights_act.setText(
                "Turn Lighting On" if self.state.effect == "off" else "Toggle Lighting Off"
            )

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
                    "Running in the system tray. Click to reopen or right-click to Exit.",
                    self.windowIcon(),
                    2500,
                )
                self._tray_notified = True
            return

        self.stop_stream(manual=True)
        self._disconnect_watcher.stop()
        self._reactive_watcher.stop()
        self._fg_monitor.stop()
        self._sysmon.stop()
        self.screen.close()
        self.pixel_art_page.shutdown()
        self.keybindings_page.shutdown()
        if self._thread is not None and self._thread.isRunning():
            self._thread.wait(1500)
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)


class _Bridge(QObject):
    streamError = Signal(str)
