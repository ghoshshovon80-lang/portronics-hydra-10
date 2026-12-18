"""Profile helpers. Backwards-compatible JSON schema with extended studio fields."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from backend import rgb_controller as core

_DEFAULT_PROFILES: dict[str, dict] = {
    "Cyber Cyan": {
        "effect": "solid",
        "color": "#22d3ee",
        "color2": "#7c5cfc",
        "brightness": 100,
        "speed": 50,
        "per_key": {},
    },
    "Neon Dual Gradient": {
        "effect": "gradient",
        "color": "#22d3ee",
        "color2": "#ec4899",
        "direction": "ltr",
        "brightness": 100,
        "speed": 50,
        "per_key": {},
    },
    "Crimson Gaming": {
        "effect": "breathing",
        "color": "#ff3b30",
        "color2": "#ff9500",
        "breath_min": 18,
        "breath_max": 100,
        "breath_curve": "ease",
        "brightness": 100,
        "speed": 42,
        "per_key": {},
    },
    "Aurora Wave": {
        "effect": "rainbow_wave",
        "color": "#22d3ee",
        "direction": "ltr",
        "brightness": 95,
        "speed": 58,
        "per_key": {},
    },
}


def resource_path(relative_path: str | Path) -> Path:
    """Resolve bundled read-only asset paths (supports PyInstaller sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative_path


def app_dir() -> Path:
    """Return writable data directory for profiles, settings, and bindings."""
    import tempfile

    candidates = [
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent,
        Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PortronicsHydra10",
        Path(tempfile.gettempdir()) / "PortronicsHydra10",
    ]
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_probe"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return candidate
        except OSError:
            continue
    return candidates[-1]


PROFILE_DIR = app_dir() / "profiles"


def sanitise(name: str) -> str:
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip()
    return safe


def seed_defaults_if_empty() -> None:
    """Populate starter profiles only when the profiles directory has none."""
    try:
        PROFILE_DIR.mkdir(parents=True, exist_ok=True)
        if any(PROFILE_DIR.glob("*.json")):
            return
        for name, data in _DEFAULT_PROFILES.items():
            (PROFILE_DIR / f"{name}.json").write_text(
                json.dumps(data, indent=2), encoding="utf-8"
            )
    except OSError:
        pass


def list_profiles() -> list[Path]:
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(PROFILE_DIR.glob("*.json"), key=lambda p: p.stem.lower())


def profile_names() -> list[str]:
    return [p.stem for p in list_profiles()]


def load_data(name: str) -> dict:
    path = PROFILE_DIR / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("profile is not a JSON object")
    return data


def state_to_dict(state: core.LightingState) -> dict:
    return {
        "effect": state.effect,
        "color": state.color,
        "color2": state.color2,
        "brightness": state.brightness,
        "speed": state.speed,
        "direction": state.direction,
        "breath_min": state.breath_min,
        "breath_max": state.breath_max,
        "breath_curve": state.breath_curve,
        "music_palette": state.music_palette,
        "music_floor": state.music_floor,
        "music_custom_colors": list(state.music_custom_colors),
        "sysmon_metric": state.sysmon_metric,
        "reactive_mode": state.reactive_mode,
        "per_key": {str(k): v for k, v in state.per_key.items()},
    }


def save_state(name: str, state: core.LightingState) -> str:
    safe = sanitise(name)
    if not safe:
        raise ValueError("profile name is empty")
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    data = state_to_dict(state)
    (PROFILE_DIR / f"{safe}.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    return safe


def duplicate(src: str, new_name: str) -> str:
    safe = sanitise(new_name)
    if not safe:
        raise ValueError("profile name is empty")
    data = load_data(src)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    (PROFILE_DIR / f"{safe}.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    return safe


def delete(name: str):
    (PROFILE_DIR / f"{name}.json").unlink(missing_ok=True)


def rename(old: str, new: str) -> str:
    safe = sanitise(new)
    if not safe:
        raise ValueError("profile name is empty")
    shutil.move(str(PROFILE_DIR / f"{old}.json"), str(PROFILE_DIR / f"{safe}.json"))
    return safe


def export(name: str, dest: str):
    shutil.copyfile(PROFILE_DIR / f"{name}.json", dest)


def import_file(src: str) -> str:
    data = json.loads(Path(src).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "effect" not in data:
        raise ValueError("not a Hydra 10 profile")
    safe = sanitise(Path(src).stem) or "imported"
    candidate = safe
    n = 2
    while (PROFILE_DIR / f"{candidate}.json").exists():
        candidate = f"{safe} {n}"
        n += 1
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    (PROFILE_DIR / f"{candidate}.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )
    return candidate


def apply_data(data: dict, state: core.LightingState):
    effect = data.get("effect", "solid")
    if effect not in core.EFFECTS:
        effect = "solid"
    state.effect = effect
    state.color = str(data.get("color", "#22d3ee"))
    state.color2 = str(data.get("color2", state.color2))
    state.brightness = max(0, min(100, int(data.get("brightness", 100))))
    state.speed = max(0, min(100, int(data.get("speed", 50))))
    direction = str(data.get("direction", "ltr"))
    state.direction = direction if direction in ("ltr", "rtl") else "ltr"
    state.breath_min = max(0, min(90, int(data.get("breath_min", 8))))
    state.breath_max = max(10, min(100, int(data.get("breath_max", 100))))
    curve = str(data.get("breath_curve", "sine"))
    state.breath_curve = curve if curve in ("sine", "ease", "triangle") else "sine"
    state.music_palette = str(data.get("music_palette", state.music_palette))
    state.music_floor = max(0.05, min(0.45, float(data.get("music_floor", state.music_floor))))
    custom_c = data.get("music_custom_colors")
    if isinstance(custom_c, list) and len(custom_c) == 3:
        state.music_custom_colors = (str(custom_c[0]), str(custom_c[1]), str(custom_c[2]))
    state.sysmon_metric = str(data.get("sysmon_metric", state.sysmon_metric))
    state.reactive_mode = str(data.get("reactive_mode", state.reactive_mode))

    per_key = data.get("per_key", {}) or {}
    parsed: dict[int, str] = {}
    for k, v in per_key.items():
        led = int(k)
        core.hex_to_rgb(str(v))
        if 0 <= led < 96:
            parsed[led] = str(v)
    state.per_key = parsed
