"""Lightweight GitHub Releases update checker (non-blocking QThread)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

from PySide6.QtCore import QThread, Signal

from hydra_ui.config import APP_VERSION, GITHUB_REPO


def _parse_version(tag: str) -> tuple[int, ...]:
    cleaned = tag.strip().lstrip("vV")
    parts: list[int] = []
    for chunk in cleaned.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


class UpdateCheckerThread(QThread):
    finishedCheck = Signal(dict)

    def __init__(self, current_version: str = APP_VERSION, repo: str = GITHUB_REPO, parent=None):
        super().__init__(parent)
        self.current_version = current_version
        self.repo = repo

    def run(self):
        api_url = f"https://api.github.com/repos/{self.repo}/releases/latest"
        req = urllib.request.Request(
            api_url,
            headers={
                "User-Agent": f"PortronicsHydra10/{self.current_version}",
                "Accept": "application/vnd.github+json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            tag = str(data.get("tag_name") or data.get("name") or "").strip()
            html_url = str(data.get("html_url") or f"https://github.com/{self.repo}/releases")
            notes = str(data.get("body") or "").strip()
            if not tag:
                self.finishedCheck.emit({
                    "status": "up_to_date",
                    "latest_version": self.current_version,
                    "release_url": html_url,
                    "notes": "",
                })
                return
            is_newer = _parse_version(tag) > _parse_version(self.current_version)
            self.finishedCheck.emit({
                "status": "update_available" if is_newer else "up_to_date",
                "latest_version": tag.lstrip("vV"),
                "release_url": html_url,
                "notes": notes[:600],
            })
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                self.finishedCheck.emit({
                    "status": "no_releases",
                    "latest_version": self.current_version,
                    "release_url": f"https://github.com/{self.repo}/releases",
                    "notes": "No published GitHub releases yet.",
                })
            else:
                self.finishedCheck.emit({
                    "status": "error",
                    "error": f"GitHub HTTP {exc.code}: {exc.reason}",
                    "release_url": f"https://github.com/{self.repo}/releases",
                })
        except Exception as exc:  # noqa: BLE001
            self.finishedCheck.emit({
                "status": "error",
                "error": str(exc),
                "release_url": f"https://github.com/{self.repo}/releases",
            })
