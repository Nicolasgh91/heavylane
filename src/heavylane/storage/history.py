"""Historial JSONL con su propio lock."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from typing import Any

from heavylane.storage.securefs import SecurefsError, StateDir, open_file

_LOCK_FLAGS = os.O_RDWR | os.O_CREAT


def append_to(directory: Path, event: dict[str, Any]) -> None:
    try:
        with StateDir(directory) as state:
            append(state, event)
    except SecurefsError as exc:
        raise OSError(str(exc)) from exc


def append(state: StateDir, event: dict[str, Any]) -> None:
    payload = dict(event)
    payload.setdefault("v", 1)
    line = (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode()
    fd = os.open("history.lock", _LOCK_FLAGS | os.O_NOFOLLOW, 0o600, dir_fd=state.fd)
    try:
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        out = open_file(state.fd, "history.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(out, line)
            os.fsync(out)
        finally:
            os.close(out)
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def read_events(state: StateDir) -> list[dict[str, Any]]:
    try:
        fd = open_file(state.fd, "history.jsonl", os.O_RDONLY)
    except FileNotFoundError:
        return []
    try:
        raw = os.read(fd, 8 * 1024 * 1024)
    finally:
        os.close(fd)
    found: list[dict[str, Any]] = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line:
            continue
        try:
            loaded = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(loaded, dict):
            continue
        if loaded.get("v") != 1:
            continue
        found.append(loaded)
    return found
