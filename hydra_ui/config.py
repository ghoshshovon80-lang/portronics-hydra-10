"""Persistent application settings, theme preferences, and Windows startup helper."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from hydra_ui.profiles import app_dir

APP_VERSION = "2.1.1"
GITHUB_REPO = "ghoshshovon80-lang/portronics-hydra-10"
SETTINGS_PATH = app_dir() / "settings.json"
RUN_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_REG_NAME = "PortronicsHydra10RGB"

DEFAULT_RECENTS = [
    "#22d3ee",
    "#7c5cfc",
    "#f43f5e",
    "#22c55e",
    "#f59e0b",
    "#3b82f6",
    "#ec4899",
    "#f8fafc",
]


@dataclass
class AppSettings:
    theme: str = "dark"
    sync_accent_with_rgb: bool = True
    custom_accent: str = "#22d3ee"
    recent_colors: list[str] = field(default_factory=lambda: list(DEFAULT_RECENTS))
    rate_profile: str = "safe"
    wired_order: str = "RGB"
    hotkey_mode: str = "fn_esc"
    launch_minimized: bool = False
    start_with_windows: bool = False
    auto_start_rgb: bool = False
    idle_timeout_min: int = 0       # 0 = disabled
    idle_action: str = "dim"        # "dim" (15%) or "off" (0%)
    auto_switch_enabled: bool = False
    default_profile: str = "Cyber Cyan"
    last_profile: str = ""
    app_rules: list[dict[str, str]] = field(default_factory=list)
    # Sync studio defaults
    screen_zone: str = "full"
    screen_fps: int = 30
    screen_saturation: float = 1.25
    screen_smoothing: float = 0.35
    music_sensitivity: float = 1.15
    music_smoothing: float = 0.30
    music_floor: float = 0.16
    music_palette: str = "rainbow"
    music_custom_colors: list[str] = field(default_factory=lambda: ["#ff3b30", "#7c5cfc", "#22d3ee"])
    reactive_enabled: bool = False


def load_settings() -> AppSettings:
    defaults = AppSettings()
    if not SETTINGS_PATH.exists():
        return defaults
    try:
        raw = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return defaults
    except Exception:
        return defaults

    valid_fields = {f for f in asdict(defaults)}
    filtered = {k: v for k, v in raw.items() if k in valid_fields}
    try:
        cfg = AppSettings(**filtered)
    except Exception:
        return defaults
    if not cfg.recent_colors:
        cfg.recent_colors = list(DEFAULT_RECENTS)
    return cfg


def save_settings(cfg: AppSettings) -> None:
    try:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
    except Exception:
        pass


def push_recent_color(cfg: AppSettings, hex_color: str) -> list[str]:
    norm = hex_color.strip().lower()
    if norm == "#000000" or len(norm) != 7 or not norm.startswith("#"):
        return cfg.recent_colors
    recents = [c for c in cfg.recent_colors if c.lower() != norm]
    recents.insert(0, norm)
    cfg.recent_colors = recents[:8]
    return cfg.recent_colors


def _startup_command(launch_minimized: bool) -> str:
    flag = " --minimized" if launch_minimized else ""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return f'"{exe}"{flag}'
    root = Path(__file__).resolve().parent.parent
    pyw = Path(sys.executable).with_name("pythonw.exe")
    interp = pyw if pyw.exists() else Path(sys.executable)
    script = root / "gui_qt.py"
    return f'"{interp}" "{script}"{flag}'


def is_windows_startup_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, RUN_REG_NAME)
            return True
    except OSError:
        return False


def set_windows_startup(enabled: bool, launch_minimized: bool = False) -> tuple[bool, str | None]:
    if sys.platform != "win32":
        return False, "Windows startup registry is only supported on Windows."
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(
                    key, RUN_REG_NAME, 0, winreg.REG_SZ, _startup_command(launch_minimized)
                )
            else:
                try:
                    winreg.DeleteValue(key, RUN_REG_NAME)
                except FileNotFoundError:
                    pass
        return True, None
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)
