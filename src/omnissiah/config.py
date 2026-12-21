"""Persistent preferences, kept in %APPDATA%\\OmnissiahHymn."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path

from .engine import clamp

log = logging.getLogger(__name__)


def data_dir() -> Path:
    override = os.environ.get("OMNISSIAH_HYMN_HOME")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA")
    if base:
        return Path(base) / "OmnissiahHymn"
    return Path.home() / "AppData" / "Roaming" / "OmnissiahHymn"


@dataclass
class Config:
    volume: float = 0.60
    silent: bool = False

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        path = path or (data_dir() / "config.json")
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return cls()
            volume = clamp(float(raw.get("volume", 0.60)), 0.0, 1.0)
            silent = bool(raw.get("silent", False))
            return cls(volume=volume, silent=silent)
        except FileNotFoundError:
            return cls()
        except Exception as exc:
            log.warning("ignoring unreadable config %s: %s", path, exc)
            return cls()

    def save(self, path: Path | None = None) -> None:
        path = path or (data_dir() / "config.json")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            data = asdict(self)
            data["volume"] = round(clamp(float(self.volume), 0.0, 1.0), 4)
            data["silent"] = bool(self.silent)
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        except Exception as exc:
            log.warning("could not save config %s: %s", path, exc)
