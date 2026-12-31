"""Única puerta a la cola."""

from __future__ import annotations

import hashlib
import os
import random
import secrets
import signal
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


class WaitEnded(Exception):
    """La espera terminó sin admisión."""

    def __init__(self, outcome: str) -> None:
        super().__init__(outcome)
        self.outcome = outcome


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

    def wait(
        self,
        handle: Handle,
        max_wait: float | None = None,
        interrupted: Callable[[], bool] | None = None,
    ) -> None:
        last_reason = ""
        started = self.clock()
        self._waiting_seq = handle.seq
        while True:
            with self.store.coordinator():
                snapshot, records = self._observe_locked()
                self._reap_locked(snapshot, records)
                current = next(
                    (record for record in records if record.get("seq") == handle.seq), None
                )
                if current is not None and current.get("cancel_requested"):
                    raise WaitEnded("cancelled")
                if interrupted is not None and interrupted():
                    raise WaitEnded("signaled")
                if max_wait is not None and self.clock() - started >= max_wait:
                    raise WaitEnded("abandoned")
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

    def cancel(self, seq: int) -> bool:
        owner: dict[str, Any] | None = None
        child: dict[str, Any] | None = None
        orphan = False
        with self.store.coordinator():
            boot = process.boot_id()
            for record in self.store.scan():
                if record.get("seq") != seq:
                    continue
                view = _view(record, boot)
                if not view.lock_held and not view.orphan:
                    return False
                record["cancel_requested"] = True
                self.store.update(seq, record)
                raw_owner = record.get("owner")
                raw_child = record.get("child")
                owner = raw_owner if isinstance(raw_owner, dict) else None
                child = raw_child if isinstance(raw_child, dict) else None
                orphan = view.orphan
                break
            else:
                return False
        self.emit({"event": "job_cancelled", "seq": seq})
        if orphan and child is not None:
            self._signal_child(child, signal.SIGTERM)
            return True
        if owner is not None:
            pid = owner.get("pid")
            start = owner.get("start")
            boot_id = owner.get("boot")
            if isinstance(pid, int) and isinstance(start, str) and isinstance(boot_id, str):
                process.signal_owner(pid, start, boot_id, signal.SIGTERM)
        return True

    def token_is_live(self, token: str) -> bool:
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self.store.coordinator():
            for record in self.store.scan():
                if record.get("job_id") == digest and record.get("lock_held"):
                    return True
        return False

    def cancel_requested(self, seq: int) -> bool:
        with self.store.coordinator():
            record = self._own_record(seq)
        return bool(record and record.get("cancel_requested"))

    def snapshot(self) -> Snapshot:
        with self.store.coordinator():
            return self._snapshot_locked()

    def _own_record(self, seq: int) -> dict[str, Any] | None:
        for record in self.store.scan():
            if record.get("seq") == seq:
                return record
        return None

    def _snapshot_locked(self) -> Snapshot:
        snapshot, _records = self._observe_locked()
        return snapshot

    def _observe_locked(self) -> tuple[Snapshot, list[dict[str, Any]]]:
        jobs: list[JobView] = []
        kept: list[dict[str, Any]] = []
        boot = process.boot_id()
        for record in self.store.scan():
            view = _view(record, boot)
            if not view.lock_held and not view.orphan:
                seq = record.get("seq")
                if isinstance(seq, int):
                    self.store.remove(seq, None)
                continue
            jobs.append(view)
            kept.append(record)
        return Snapshot(tuple(jobs)), kept

    def _reap_locked(self, snapshot: Snapshot, records: list[dict[str, Any]]) -> None:
        waiting = [job.seq for job in snapshot.jobs if job.lock_held and job.state == "waiting"]
        if not waiting:
            return
        first = min(waiting)
        if not self._caller_is_first(first):
            return
        now = self.clock()
        boot = process.boot_id()
        for record in records:
            view = _view(record, boot)
            if not view.orphan:
                continue
            child = record.get("child")
            if not isinstance(child, dict):
                continue
            seq = record.get("seq")
            if not isinstance(seq, int):
                continue
            sent = record.get("term_sent_at")
            if sent is None:
                if self._caller_is_first(first):
                    self._signal_child(child, signal.SIGTERM)
                    record["term_sent_at"] = now
                    self.store.update(seq, record)
                    self.emit({"event": "job_orphaned", "seq": seq})
                    self.emit({"event": "termination_requested", "seq": seq})
                continue
            if (
                isinstance(sent, int | float)
                and now - float(sent) >= self.limits.grace
                and self._caller_is_first(first)
            ):
                self._signal_child(child, signal.SIGKILL)
                self.emit({"event": "job_terminated", "seq": seq})

    def _caller_is_first(self, first: int) -> bool:
        # El primer waiter es el de menor seq. Quien llama a wait() pasa su seq
        # por el handle en curso; acá se decide con el snapshot ya tomado.
        return getattr(self, "_waiting_seq", None) == first

    def _signal_child(self, child: dict[str, Any], sig: signal.Signals) -> None:
        pid = child.get("pid")
        start = child.get("start")
        boot = child.get("boot")
        if isinstance(pid, int) and isinstance(start, str) and isinstance(boot, str):
            process.signal_group(pid, sig, start, boot)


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
        and isinstance(child.get("boot"), str)
        and process.group_is_ours(child["pid"], child["start"], child["boot"])
    ):
        orphan = True
    reservation = record.get("reservation")
    if not isinstance(reservation, int):
        reservation = 0
    seq = record.get("seq")
    if not isinstance(seq, int):
        seq = 0
    label = record.get("label")
    exe = record.get("exe")
    argc = record.get("argc")
    return JobView(
        seq=seq,
        state=persisted,
        lock_held=lock_held,
        reservation=reservation,
        orphan=orphan,
        label=label if isinstance(label, str) else "",
        exe=exe if isinstance(exe, str) else "",
        argc=argc if isinstance(argc, int) else 0,
    )
