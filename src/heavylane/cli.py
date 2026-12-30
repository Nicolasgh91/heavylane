"""Interfaz de línea de comandos. Única composición de scheduler, supervisor e historial."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from heavylane.config import FACTORY_POLL_INTERVAL, FACTORY_SLOTS, state_dir
from heavylane.core.model import Limits
from heavylane.core.scheduler import Scheduler
from heavylane.execution import supervisor
from heavylane.storage.securefs import SecurefsError, StateDir
from heavylane.storage.tickets import TicketStore


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["run"]:
        return _run(args[1:])
    sys.stderr.write("heavylane: usage: heavylane run -- command\n")
    return 125


def _run(args: list[str]) -> int:
    if "--" not in args:
        sys.stderr.write("heavylane: run requires -- before the command\n")
        return 125
    split = args.index("--")
    command = args[split + 1 :]
    if not command or args[:split]:
        sys.stderr.write("heavylane: run requires a command after --\n")
        return 125
    limits = Limits(slots=FACTORY_SLOTS, poll_interval=FACTORY_POLL_INTERVAL)
    try:
        return _run_command(command, limits, state_dir())
    except (SecurefsError, OSError, RuntimeError, ValueError) as exc:
        sys.stderr.write(f"heavylane: {exc}\n")
        sys.stderr.write("heavylane: outcome=internal_error seq=0\n")
        return 125


def _run_command(command: list[str], limits: Limits, directory: Path) -> int:
    with StateDir(directory) as state:
        scheduler = Scheduler(TicketStore(state), limits)
        handle = scheduler.submit(Path(command[0]).name, len(command))
        sys.stderr.write(f"heavylane: seq={handle.seq}\n")
        scheduler.wait(handle)
        job = supervisor.spawn(command, dict(os.environ), handle.token)
        scheduler.attach(handle, job.identity)
        supervisor.release(job)
        result = supervisor.wait(job, handle.seq)
        scheduler.release(handle)
    sys.stderr.write(f"heavylane: outcome={result.outcome} seq={result.seq}\n")
    return result.exit_code
