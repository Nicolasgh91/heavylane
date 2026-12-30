"""Carga de la configuración del usuario."""

from __future__ import annotations

import os
from pathlib import Path

FACTORY_SLOTS = 1
FACTORY_POLL_INTERVAL = 0.2


def state_dir() -> Path:
    override = os.environ.get("HEAVYLANE_STATE_DIR")
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "heavylane"
    return Path.home() / ".local" / "state" / "heavylane"
