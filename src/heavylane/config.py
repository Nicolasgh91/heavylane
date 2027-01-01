"""Carga de la configuración del usuario."""

from __future__ import annotations

import os
import re
import stat
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

FACTORY_SLOTS = 1
FACTORY_POLL_INTERVAL = 0.2
FACTORY_TIMEOUT = 30 * 60
FACTORY_GRACE = 10.0

_POLL = re.compile(r"^(\d+)ms$")
_DURATION = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?$")
_SIZE = re.compile(r"^(\d+)(KiB|MiB|GiB)$")
_SIZE_FACTOR = {"KiB": 1024, "MiB": 1024**2, "GiB": 1024**3}

_TOP = {"version", "scheduler", "limits", "memory", "hook"}
_SCHEDULER = {"slots", "poll_interval"}
_LIMITS = {"timeout", "grace"}
_MEMORY = {"budget", "default_reservation", "min_available"}
_HOOK = {"unknown", "max_wait", "heavy"}
_HEAVY = {"argv", "command", "any_arg"}


class ConfigError(Exception):
    """La configuración no se puede usar."""


@dataclass(frozen=True)
class Config:
    slots: int
    poll_interval: float
    timeout: float
    grace: float
    budget: int | None
    default_reservation: int | None
    min_available: int | None
    hook_unknown: str
    hook_max_wait: float
    hook_heavy: tuple[dict[str, object], ...]


def state_dir() -> Path:
    override = os.environ.get("HEAVYLANE_STATE_DIR")
    if override:
        return Path(override)
    xdg = os.environ.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg) / "heavylane"
    return Path.home() / ".local" / "state" / "heavylane"


def config_path() -> Path:
    return Path.home() / ".config" / "heavylane" / "config.toml"


def load(path: Path | None = None, platform: str | None = None) -> Config:
    target = config_path() if path is None else path
    system = sys.platform if platform is None else platform
    if not target.exists():
        return factory()
    _check_file(target)
    try:
        raw = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read config: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config must be a table")
    return _parse(raw, system)


def factory() -> Config:
    return Config(
        slots=FACTORY_SLOTS,
        poll_interval=FACTORY_POLL_INTERVAL,
        timeout=float(FACTORY_TIMEOUT),
        grace=FACTORY_GRACE,
        budget=None,
        default_reservation=None,
        min_available=None,
        hook_unknown="allow",
        hook_max_wait=600.0,
        hook_heavy=(),
    )


def parse_duration(value: object) -> float:
    if not isinstance(value, str):
        raise ConfigError("duration must be a string")
    match = _DURATION.fullmatch(value)
    if match is None or value == "":
        raise ConfigError(f"invalid duration: {value}")
    hours, minutes, seconds = (int(part) if part else 0 for part in match.groups())
    total = hours * 3600 + minutes * 60 + seconds
    if total <= 0 or total > 7 * 24 * 3600:
        raise ConfigError(f"duration out of range: {value}")
    return float(total)


def parse_poll_interval(value: object) -> float:
    if not isinstance(value, str):
        raise ConfigError("poll_interval must be a string")
    match = _POLL.fullmatch(value)
    if match is None:
        raise ConfigError(f"invalid poll_interval: {value}")
    millis = int(match.group(1))
    if millis <= 0 or millis > 1000:
        raise ConfigError(f"poll_interval out of range: {value}")
    return millis / 1000


def parse_size(value: object) -> int:
    if not isinstance(value, str):
        raise ConfigError("size must be a string")
    match = _SIZE.fullmatch(value)
    if match is None:
        raise ConfigError(f"invalid size: {value}")
    amount = int(match.group(1))
    if amount <= 0:
        raise ConfigError(f"size out of range: {value}")
    return amount * _SIZE_FACTOR[match.group(2)]


def _check_file(path: Path) -> None:
    if path.is_symlink():
        raise ConfigError("config must not be a symlink")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ConfigError("config must be a regular file")
    if info.st_uid != os.geteuid():
        raise ConfigError("config is not owned by the current user")
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ConfigError("config must not be writable by group or others")


def _parse(raw: dict[str, object], platform: str) -> Config:
    _reject_unknown(raw, _TOP, "config")
    version = raw.get("version", 1)
    if version != 1:
        raise ConfigError("version must be 1")
    base = factory()
    slots = base.slots
    poll = base.poll_interval
    timeout = base.timeout
    grace = base.grace
    budget = base.budget
    reservation = base.default_reservation
    minimum = base.min_available
    unknown = base.hook_unknown
    max_wait = base.hook_max_wait
    heavy: tuple[dict[str, object], ...] = ()

    scheduler = raw.get("scheduler", {})
    if not isinstance(scheduler, dict):
        raise ConfigError("scheduler must be a table")
    _reject_unknown(scheduler, _SCHEDULER, "scheduler")
    if "slots" in scheduler:
        slots = _int_in(scheduler["slots"], 1, 64, "slots")
    if "poll_interval" in scheduler:
        poll = parse_poll_interval(scheduler["poll_interval"])

    limits = raw.get("limits", {})
    if not isinstance(limits, dict):
        raise ConfigError("limits must be a table")
    _reject_unknown(limits, _LIMITS, "limits")
    if "timeout" in limits:
        timeout = parse_duration(limits["timeout"])
    if "grace" in limits:
        grace = parse_duration(limits["grace"])

    if "memory" in raw:
        memory = raw["memory"]
        if not isinstance(memory, dict):
            raise ConfigError("memory must be a table")
        _reject_unknown(memory, _MEMORY, "memory")
        if "budget" in memory:
            budget = parse_size(memory["budget"])
        if "default_reservation" in memory:
            reservation = parse_size(memory["default_reservation"])
        if "min_available" in memory:
            if platform == "darwin":
                raise ConfigError("min_available is not supported on macOS")
            minimum = parse_size(memory["min_available"])

    if "hook" in raw:
        hook = raw["hook"]
        if not isinstance(hook, dict):
            raise ConfigError("hook must be a table")
        _reject_unknown(hook, _HOOK, "hook")
        if "unknown" in hook:
            if hook["unknown"] not in {"allow", "ask", "deny"}:
                raise ConfigError("hook.unknown must be allow, ask or deny")
            unknown = str(hook["unknown"])
        if "max_wait" in hook:
            max_wait = parse_duration(hook["max_wait"])
        if "heavy" in hook:
            heavy = _parse_heavy(hook["heavy"])

    return Config(
        slots=slots,
        poll_interval=poll,
        timeout=timeout,
        grace=grace,
        budget=budget,
        default_reservation=reservation,
        min_available=minimum,
        hook_unknown=unknown,
        hook_max_wait=max_wait,
        hook_heavy=heavy,
    )


def _parse_heavy(value: object) -> tuple[dict[str, object], ...]:
    if not isinstance(value, list):
        raise ConfigError("hook.heavy must be an array of tables")
    found: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            raise ConfigError("hook.heavy entries must be tables")
        _reject_unknown(item, _HEAVY, "hook.heavy")
        parsed: dict[str, object] = {}
        if "argv" in item:
            argv = item["argv"]
            if not isinstance(argv, list) or not all(isinstance(part, str) for part in argv):
                raise ConfigError("hook.heavy.argv must be a list of strings")
            parsed["argv"] = list(argv)
        if "command" in item:
            if not isinstance(item["command"], str):
                raise ConfigError("hook.heavy.command must be a string")
            parsed["command"] = item["command"]
        if "any_arg" in item:
            if not isinstance(item["any_arg"], str):
                raise ConfigError("hook.heavy.any_arg must be a string")
            parsed["any_arg"] = item["any_arg"]
        found.append(parsed)
    return tuple(found)


def _reject_unknown(table: dict[str, object], allowed: set[str], label: str) -> None:
    extra = set(table) - allowed
    if extra:
        names = ", ".join(sorted(extra))
        raise ConfigError(f"unknown key in {label}: {names}")


def _int_in(value: object, low: int, high: int, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{label} must be an integer")
    if value < low or value > high:
        raise ConfigError(f"{label} out of range")
    return value
