"""
iphone_mount/config.py

User configuration — reads/writes ~/.config/iphone-mount/config.ini
"""

from __future__ import annotations

import configparser
import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

_CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "iphone-mount"
_CONFIG_FILE = _CONFIG_DIR / "config.ini"

_DEFAULTS: dict[str, dict[str, str]] = {
    "General": {
        "mount_point": str(Path.home() / "iPhone"),
        "auto_mount": "false",
        "notify": "true",
    }
}


def load() -> configparser.ConfigParser:
    """Load config from disk, creating defaults if missing."""
    cfg = configparser.ConfigParser()

    # Seed defaults
    for section, values in _DEFAULTS.items():
        cfg[section] = values

    if _CONFIG_FILE.exists():
        try:
            cfg.read(_CONFIG_FILE)
            logger.debug("Config loaded from %s", _CONFIG_FILE)
        except configparser.Error as exc:
            logger.warning("Could not read config (%s) — using defaults", exc)

    return cfg


def save(cfg: configparser.ConfigParser) -> None:
    """Persist config to disk."""
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with open(_CONFIG_FILE, "w") as fh:
        cfg.write(fh)
    logger.debug("Config saved to %s", _CONFIG_FILE)


def get_mount_point(cfg: configparser.ConfigParser) -> Path:
    return Path(cfg.get("General", "mount_point", fallback=str(Path.home() / "iPhone")))


def get_auto_mount(cfg: configparser.ConfigParser) -> bool:
    return cfg.getboolean("General", "auto_mount", fallback=False)


def get_notify(cfg: configparser.ConfigParser) -> bool:
    return cfg.getboolean("General", "notify", fallback=True)
