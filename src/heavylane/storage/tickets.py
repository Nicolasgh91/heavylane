"""Tickets bajo el lock del coordinador."""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from heavylane import checkpoint as checkpoint_mod
from heavylane.storage.securefs import StateDir, read_file, replace_file, unlink

_LOCK_FLAGS = os.O_RDWR | os.O_CREAT


class TicketStore:
    def __init__(self, state: StateDir) -> None:
        self.state = state
        self.sequence_recovered = False

    @contextmanager
    def coordinator(self) -> Iterator[None]:
        fd = os.open(
            "coordinator.lock",
            _LOCK_FLAGS | os.O_NOFOLLOW,
            0o600,
            dir_fd=self.state.fd,
        )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def create(self, record: dict[str, Any]) -> tuple[int, int]:
        seq = self._next_seq()
        lock_name = f"{seq}.lock"
        lock_fd = os.open(
            lock_name,
            _LOCK_FLAGS | os.O_NOFOLLOW,
            0o600,
            dir_fd=self.state.tickets_fd,
        )
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        record = dict(record)
        record["seq"] = seq
        replace_file(self.state.tickets_fd, f"{seq}.json", _encode(record))
        replace_file(self.state.fd, "sequence", f"{seq}\n".encode())
        checkpoint_mod.checkpoint("ticket_created")
        return seq, lock_fd

    def update(self, seq: int, record: dict[str, Any]) -> None:
        replace_file(self.state.tickets_fd, f"{seq}.json", _encode(record))
        checkpoint_mod.checkpoint("ticket_updated")

    def remove(self, seq: int, lock_fd: int | None) -> None:
        unlink(self.state.tickets_fd, f"{seq}.json")
        unlink(self.state.tickets_fd, f"{seq}.lock")
        if lock_fd is not None:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)

    def scan(self) -> list[dict[str, Any]]:
        names = os.listdir(self.state.tickets_fd)
        seqs = _seqs(names)
        found: list[dict[str, Any]] = []
        for seq in sorted(seqs):
            item = self._scan_one(seq)
            if item is not None:
                found.append(item)
        return found

    def _scan_one(self, seq: int) -> dict[str, Any] | None:
        lock_name = f"{seq}.lock"
        json_name = f"{seq}.json"
        names = set(os.listdir(self.state.tickets_fd))
        has_lock = lock_name in names
        has_json = json_name in names
        held = has_lock and _lock_held(self.state.tickets_fd, lock_name)
        if not held:
            if has_lock and not has_json:
                unlink(self.state.tickets_fd, lock_name)
                return None
            if has_json and not has_lock:
                unlink(self.state.tickets_fd, json_name)
                return None
            record = _read_record(self.state.tickets_fd, json_name)
            if record is None:
                self._quarantine(json_name, seq)
                if has_lock:
                    unlink(self.state.tickets_fd, lock_name)
                return None
            record["lock_held"] = False
            return record
        if not has_json:
            return {"seq": seq, "lock_held": True, "state": None, "reservation": 0}
        record = _read_record(self.state.tickets_fd, json_name)
        if record is None:
            return {"seq": seq, "lock_held": True, "state": None, "reservation": 0}
        record["lock_held"] = True
        return record

    def _quarantine(self, json_name: str, seq: int) -> None:
        try:
            data = read_file(self.state.tickets_fd, json_name)
        except OSError:
            unlink(self.state.tickets_fd, json_name)
            return
        replace_file(self.state.quarantine_fd, f"{seq}.json", data)
        unlink(self.state.tickets_fd, json_name)

    def _next_seq(self) -> int:
        self.sequence_recovered = False
        try:
            raw = read_file(self.state.fd, "sequence").decode("utf-8").strip()
            current = int(raw)
            if current < 0:
                raise ValueError
            return current + 1
        except FileNotFoundError:
            return 1
        except (OSError, UnicodeError, ValueError):
            self.sequence_recovered = True
            highest = 0
            for seq in _seqs(os.listdir(self.state.tickets_fd)):
                highest = max(highest, seq)
            return highest + 1


def _encode(record: dict[str, Any]) -> bytes:
    payload = {key: value for key, value in record.items() if key != "lock_held"}
    return (json.dumps(payload, separators=(",", ":"), sort_keys=True) + "\n").encode()


def _read_record(dir_fd: int, name: str) -> dict[str, Any] | None:
    try:
        raw = read_file(dir_fd, name)
        loaded = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(loaded, dict):
        return None
    return loaded


def _lock_held(dir_fd: int, name: str) -> bool:
    try:
        fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW, dir_fd=dir_fd)
    except FileNotFoundError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


def _seqs(names: list[str]) -> set[int]:
    found: set[int] = set()
    for name in names:
        stem, dot, suffix = name.partition(".")
        if dot and suffix in {"lock", "json"} and stem.isdigit():
            found.add(int(stem))
    return found
