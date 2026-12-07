"""Profile helpers. The JSON schema is unchanged from the original app."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from backend import rgb_controller as core


def resource_path(relative_path: str | Path) -> Path:
    """Resolve bundled read-only asset paths (supports PyInstaller sys._MEIPASS)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative_path


def app_dir() -> Path:
    """Return writable data directory for profiles and host-side key bindings."""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        try:
            probe = exe_dir / ".write_probe"
            probe.write_text("", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return exe_dir
        except OSError:
            local_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "PortronicsHydra10"
            local_dir.mkdir(parents=True, exist_ok=True)
            return local_dir
    return Path(__file__).resolve().parent.parent


PROFILE_DIR = app_dir() / "profiles"


def sanitise(name: str) -> str:
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip()
    return safe


def list_profiles() -> list[Path]:
    PROFILE_DIR.mkdir(exist_ok=True)
    return sorted(PROFILE_DIR.glob("*.json"), key=lambda p: p.stem.lower())


def profile_names() -> list[str]:
    return [p.stem for p in list_profiles()]


def load_data(name: str) -> dict:
    path = PROFILE_DIR / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("profile is not a JSON object")
    return data


def save_state(name: str, state: core.LightingState) -> str:
    safe = sanitise(name)
    if not safe:
        raise ValueError("profile name is empty")
    PROFILE_DIR.mkdir(exist_ok=True)
    data = {
        "effect": state.effect,
        "color": state.color,
        "brightness": state.brightness,
        "speed": state.speed,
        "per_key": {str(k): v for k, v in state.per_key.items()},
    }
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
    PROFILE_DIR.mkdir(exist_ok=True)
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
    state.brightness = max(0, min(100, int(data.get("brightness", 100))))
    state.speed = max(0, min(100, int(data.get("speed", 50))))
    per_key = data.get("per_key", {}) or {}
    parsed: dict[int, str] = {}
    for k, v in per_key.items():
        led = int(k)
        core.hex_to_rgb(str(v))
        if 0 <= led < 96:
            parsed[led] = str(v)
    state.per_key = parsed
