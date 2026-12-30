"""Un trabajo de la cola para las pruebas de capacidad y orden."""

from __future__ import annotations

import fcntl
import sys
from pathlib import Path

from heavylane.core.model import Limits
from heavylane.core.scheduler import Scheduler
from heavylane.execution import supervisor
from heavylane.storage.securefs import StateDir
from heavylane.storage.tickets import TicketStore


def main() -> None:
    state_path, slots, log_path, token = sys.argv[1:5]
    limits = Limits(slots=int(slots), poll_interval=0.05)
    with StateDir(Path(state_path)) as state:
        scheduler = Scheduler(TicketStore(state), limits)
        handle = scheduler.submit("worker", 1)
        scheduler.wait(handle)
        peak_path = Path(log_path).with_suffix(".peak")
        live_path = Path(log_path).with_suffix(".live")
        _enter(live_path, peak_path)
        _append(Path(log_path), f"{handle.seq}:{token}\n")
        job = supervisor.spawn(["/bin/sleep", "0.05"], {}, handle.token)
        scheduler.attach(handle, job.identity)
        supervisor.release(job)
        supervisor.wait(job, handle.seq)
        _leave(live_path)
        scheduler.release(handle)


def _append(path: Path, line: str) -> None:
    with path.open("a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.write(line)
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _enter(live_path: Path, peak_path: Path) -> None:
    with live_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read().strip()
        live = int(raw) if raw else 0
        live += 1
        handle.seek(0)
        handle.truncate()
        handle.write(str(live))
        handle.flush()
        peak = 0
        if peak_path.exists():
            peak_raw = peak_path.read_text(encoding="utf-8").strip()
            peak = int(peak_raw) if peak_raw else 0
        if live > peak:
            peak_path.write_text(str(live), encoding="utf-8")
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _leave(live_path: Path) -> None:
    with live_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        handle.seek(0)
        raw = handle.read().strip()
        live = int(raw) if raw else 0
        live = max(0, live - 1)
        handle.seek(0)
        handle.truncate()
        handle.write(str(live))
        handle.flush()
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


if __name__ == "__main__":
    main()
