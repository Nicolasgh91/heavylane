"""Identidad (pid, start_time, boot_id) y señales al grupo."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

_BOOT_ID: str | None = None


def boot_id() -> str:
    global _BOOT_ID
    if _BOOT_ID is None:
        _BOOT_ID = _read_boot_id()
    return _BOOT_ID


def _read_boot_id() -> str:
    if sys.platform == "linux":
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    if sys.platform == "darwin":
        completed = subprocess.run(
            ["/usr/sbin/sysctl", "-n", "kern.boottime"],
            check=True,
            capture_output=True,
            text=True,
        )
        return completed.stdout.strip()
    raise RuntimeError(f"unsupported platform: {sys.platform}")


def start_time(pid: int) -> str | None:
    if sys.platform == "linux":
        try:
            raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        close = raw.rfind(")")
        if close < 0:
            return None
        fields = raw[close + 2 :].split()
        if len(fields) < 20:
            return None
        return fields[19]
    if sys.platform == "darwin":
        completed = subprocess.run(
            ["/bin/ps", "-o", "lstart=", "-p", str(pid)],
            check=False,
            capture_output=True,
            text=True,
        )
        stamp = completed.stdout.strip()
        return stamp or None
    raise RuntimeError(f"unsupported platform: {sys.platform}")


def identity(pid: int) -> tuple[int, str, str] | None:
    started = start_time(pid)
    if started is None:
        return None
    return (pid, started, boot_id())


def same_process(pid: int, recorded_start: str, recorded_boot: str) -> bool:
    current = identity(pid)
    if current is None:
        return False
    return current[1] == recorded_start and current[2] == recorded_boot


def group_alive(pgid: int) -> bool | None:
    """True si el grupo vive, False si murió, None si no es nuestro."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return None
    return True


def group_is_ours(pgid: int, recorded_start: str, recorded_boot: str) -> bool:
    if recorded_boot != boot_id():
        return False
    alive = group_alive(pgid)
    if alive is not True:
        return False
    current = identity(pgid)
    if current is None:
        return True
    return current[1] == recorded_start and current[2] == recorded_boot


def signal_group(pgid: int, sig: signal.Signals, recorded_start: str, recorded_boot: str) -> bool:
    if not group_is_ours(pgid, recorded_start, recorded_boot):
        return False
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    return True


def signal_owner(pid: int, recorded_start: str, recorded_boot: str, sig: signal.Signals) -> bool:
    if not same_process(pid, recorded_start, recorded_boot):
        return False
    try:
        os.kill(pid, sig)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    return True
