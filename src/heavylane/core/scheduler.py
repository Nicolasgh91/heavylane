"""Única puerta a la cola."""

from __future__ import annotations

import hashlib
import os
import random
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from heavylane import checkpoint as checkpoint_mod
from heavylane.core.admission import decide
from heavylane.core.model import Admit, Identity, JobView, Limits, Snapshot, Wait
from heavylane.storage.tickets import TicketStore
from heavylane.system import memory, process

Emit = Callable[[dict[str, Any]], None]
Clock = Callable[[], float]
Sleeper = Callable[[float], None]


def _noop_emit(event: dict[str, Any]) -> None:
    del event


@dataclass
class Handle:
    seq: int
    token: str
    lock_fd: int
    record: dict[str, Any]


class Scheduler:
    def __init__(
        self,
        store: TicketStore,
        limits: Limits,
        emit: Emit | None = None,
        clock: Clock | None = None,
        sleep: Sleeper | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.store = store
        self.limits = limits
        self.emit = emit or _noop_emit
        self.clock = clock or time.monotonic
        self.sleep = sleep or time.sleep
        self.rng = rng or random.SystemRandom()

    def submit(self, exe: str, argc: int, label: str = "", reservation: int = 0) -> Handle:
        if self.limits.budget is not None and reservation > self.limits.budget:
            self.emit({"event": "command_rejected", "reason": "reservation"})
            raise ValueError("reservation exceeds budget")
        token = secrets.token_hex(16)
        owner = process.identity(os.getpid())
        if owner is None:
            raise RuntimeError("cannot read owner identity")
        record: dict[str, Any] = {
            "v": 1,
            "job_id": hashlib.sha256(token.encode()).hexdigest(),
            "state": "waiting",
            "owner": {"pid": owner[0], "start": owner[1], "boot": owner[2]},
            "child": None,
            "reservation": reservation,
            "label": label,
            "exe": exe,
            "argc": argc,
            "cancel_requested": False,
            "term_sent_at": None,
        }
        with self.store.coordinator():
            seq, lock_fd = self.store.create(record)
            if self.store.sequence_recovered:
                self.emit({"event": "lock_recovered", "seq": seq})
        record["seq"] = seq
        self.emit({"event": "job_submitted", "seq": seq, "label": label})
        self.emit({"event": "ticket_acquired", "seq": seq})
        return Handle(seq=seq, token=token, lock_fd=lock_fd, record=record)

    def wait(self, handle: Handle) -> None:
        last_reason = ""
        while True:
            with self.store.coordinator():
                snapshot = self._snapshot_locked()
                decision = decide(
                    snapshot,
                    handle.seq,
                    self.limits,
                    memory.available(),
                )
                if isinstance(decision, Admit):
                    handle.record["state"] = "admitted"
                    self.store.update(handle.seq, handle.record)
                    self.emit({"event": "job_admitted", "seq": handle.seq})
                    checkpoint_mod.checkpoint("admitted")
                    return
                reason = decision.reason if isinstance(decision, Wait) else "wait"
            if reason != last_reason:
                self.emit({"event": "job_waiting", "seq": handle.seq, "reason": reason})
                last_reason = reason
            delay = self.limits.poll_interval + self.rng.uniform(0, self.limits.poll_interval)
            self.sleep(delay)

    def attach(self, handle: Handle, child: Identity) -> None:
        handle.record["state"] = "running"
        handle.record["child"] = {
            "pid": child.pid,
            "start": child.start_time,
            "boot": child.boot_id,
        }
        with self.store.coordinator():
            self.store.update(handle.seq, handle.record)
        self.emit({"event": "job_started", "seq": handle.seq})

    def release(self, handle: Handle) -> None:
        with self.store.coordinator():
            self.store.remove(handle.seq, handle.lock_fd)
        handle.lock_fd = -1

    def cancel(self, seq: int) -> None:
        with self.store.coordinator():
            for record in self.store.scan():
                if record.get("seq") == seq and record.get("lock_held"):
                    record["cancel_requested"] = True
                    self.store.update(seq, record)
                    return

    def snapshot(self) -> Snapshot:
        with self.store.coordinator():
            return self._snapshot_locked()

    def _snapshot_locked(self) -> Snapshot:
        jobs: list[JobView] = []
        boot = process.boot_id()
        for record in self.store.scan():
            view = _view(record, boot)
            if not view.lock_held and not view.orphan:
                seq = record.get("seq")
                if isinstance(seq, int):
                    self.store.remove(seq, None)
                continue
            jobs.append(view)
        return Snapshot(tuple(jobs))


def _view(record: dict[str, Any], boot: str) -> JobView:
    state = record.get("state")
    persisted = state if state in {"waiting", "admitted", "running"} else None
    lock_held = bool(record.get("lock_held"))
    orphan = False
    child = record.get("child")
    if (
        not lock_held
        and persisted in {"admitted", "running"}
        and isinstance(child, dict)
        and child.get("boot") == boot
        and isinstance(child.get("pid"), int)
        and isinstance(child.get("start"), str)
        and process.same_process(child["pid"], child["start"], child["boot"])
    ):
        orphan = True
    reservation = record.get("reservation")
    if not isinstance(reservation, int):
        reservation = 0
    seq = record.get("seq")
    if not isinstance(seq, int):
        seq = 0
    return JobView(
        seq=seq,
        state=persisted,
        lock_held=lock_held,
        reservation=reservation,
        orphan=orphan,
    )
