"""Tipos de snapshot, ticket y resultado. Sin I/O."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PersistedState = Literal["waiting", "admitted", "running"]


@dataclass(frozen=True)
class Identity:
    pid: int
    start_time: str
    boot_id: str


@dataclass(frozen=True)
class Limits:
    slots: int
    poll_interval: float
    budget: int | None = None
    min_available: int | None = None
    timeout: float | None = None
    grace: float = 10.0


@dataclass(frozen=True)
class JobView:
    seq: int
    state: PersistedState | None
    lock_held: bool
    reservation: int
    orphan: bool
    label: str = ""
    exe: str = ""
    argc: int = 0


@dataclass(frozen=True)
class Snapshot:
    jobs: tuple[JobView, ...]


@dataclass(frozen=True)
class Admit:
    seq: int


@dataclass(frozen=True)
class Wait:
    reason: str


@dataclass(frozen=True)
class Result:
    outcome: str
    exit_code: int
    seq: int
