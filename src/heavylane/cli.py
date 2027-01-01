"""Interfaz de línea de comandos. Única composición de scheduler, supervisor e historial."""

from __future__ import annotations

import json
import os
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from heavylane.classify.classifier import classify
from heavylane.config import ConfigError, load, parse_duration, parse_size, state_dir
from heavylane.core.model import Limits
from heavylane.core.scheduler import Scheduler, WaitEnded
from heavylane.execution import supervisor
from heavylane.integrations.claude_code import adapter
from heavylane.storage import history
from heavylane.storage.securefs import SecurefsError, StateDir
from heavylane.storage.tickets import TicketStore


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["run"]:
        return _run(args[1:])
    if args[:1] == ["status"]:
        return _status(args[1:])
    if args[:1] == ["cancel"]:
        return _cancel(args[1:])
    if args[:1] == ["classify"]:
        return _classify(args[1:])
    if args[:2] == ["hook", "claude-code"]:
        return adapter.main(args[2:])
    sys.stderr.write("heavylane: usage: heavylane run|status|cancel|classify|hook\n")
    return 125


def _run(args: list[str]) -> int:
    try:
        options, command = _parse_run(args)
        config = load()
    except (ConfigError, ValueError) as exc:
        sys.stderr.write(f"heavylane: {exc}\n")
        sys.stderr.write("heavylane: outcome=internal_error seq=0\n")
        return 125
    timeout = options.timeout if options.timeout is not None else config.timeout
    limits = Limits(
        slots=config.slots,
        poll_interval=config.poll_interval,
        budget=config.budget,
        min_available=config.min_available,
        timeout=timeout,
        grace=config.grace,
    )
    if options.explain:
        sys.stderr.write(
            "heavylane: explain "
            f"slots={limits.slots} timeout={limits.timeout} "
            f"grace={limits.grace} poll_interval={limits.poll_interval}\n"
        )
        return 0
    try:
        return _run_command(command, limits, options, state_dir())
    except (SecurefsError, OSError, RuntimeError, ValueError) as exc:
        sys.stderr.write(f"heavylane: {exc}\n")
        sys.stderr.write("heavylane: outcome=internal_error seq=0\n")
        return 125
    finally:
        _ignore_exit_signals()


def _ignore_exit_signals() -> None:
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, signal.SIG_IGN)


def _run_command(
    command: list[str],
    limits: Limits,
    options: RunOptions,
    directory: Path,
) -> int:
    token = os.environ.get("HEAVYLANE_JOB_ID", "")
    interrupted = {"flag": False}

    def _mark(_signum: int, _frame: object) -> None:
        interrupted["flag"] = True

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(signum, _mark)
    with StateDir(directory) as state:
        scheduler = Scheduler(TicketStore(state), limits, emit=_emitter(state))
        if token and not token.isdigit() and scheduler.token_is_live(token):
            supervisor.nested_exec(command)
        handle = scheduler.submit(
            Path(command[0]).name,
            len(command),
            label=options.label,
            reservation=options.reserve or 0,
        )
        sys.stderr.write(f"heavylane: seq={handle.seq}\n")
        try:
            scheduler.wait(
                handle,
                options.max_wait,
                interrupted=lambda: interrupted["flag"],
            )
        except WaitEnded as ended:
            scheduler.release(handle)
            code = {"cancelled": 143, "abandoned": 75, "signaled": 143}[ended.outcome]
            sys.stderr.write(f"heavylane: outcome={ended.outcome} seq={handle.seq}\n")
            return code
        job = supervisor.spawn(command, dict(os.environ), handle.token)
        scheduler.attach(handle, job.identity)
        supervisor.release(job)
        result = supervisor.wait(
            job,
            handle.seq,
            timeout=limits.timeout,
            grace=limits.grace,
            cancelled=lambda: scheduler.cancel_requested(handle.seq),
        )
        scheduler.release(handle)
    _emit_result(directory, result.outcome, result.seq)
    sys.stderr.write(f"heavylane: outcome={result.outcome} seq={result.seq}\n")
    return result.exit_code


def _status(args: list[str]) -> int:
    as_json = args == ["--json"]
    if args and not as_json:
        sys.stderr.write("heavylane: usage: heavylane status [--json]\n")
        return 125
    try:
        config = load()
        limits = Limits(slots=config.slots, poll_interval=config.poll_interval)
        with StateDir(state_dir()) as state:
            snapshot = Scheduler(TicketStore(state), limits).snapshot()
    except (ConfigError, SecurefsError, OSError) as exc:
        sys.stderr.write(f"heavylane: {exc}\n")
        return 125
    rows = []
    for job in snapshot.jobs:
        confirmed = "held" if job.lock_held else "free"
        observed = "orphaned" if job.orphan else "none"
        rows.append(
            {
                "seq": job.seq,
                "state": job.state,
                "confirmed": confirmed,
                "observed": observed,
                "label": job.label,
                "exe": job.exe,
                "argc": job.argc,
            }
        )
    if as_json:
        sys.stdout.write(json.dumps({"jobs": rows}, separators=(",", ":")) + "\n")
        return 0
    if not rows:
        sys.stdout.write("heavylane: idle\n")
        return 0
    for row in rows:
        sys.stdout.write(
            f"seq={row['seq']} state={row['state']} confirmed={row['confirmed']} "
            f"observed={row['observed']} label={row['label']} exe={row['exe']} argc={row['argc']}\n"
        )
    return 0


def _cancel(args: list[str]) -> int:
    if len(args) != 1 or not args[0].isdigit():
        sys.stderr.write("heavylane: usage: heavylane cancel <seq>\n")
        return 125
    seq = int(args[0])
    try:
        config = load()
        limits = Limits(
            slots=config.slots,
            poll_interval=config.poll_interval,
            grace=config.grace,
        )
        with StateDir(state_dir()) as state:
            scheduler = Scheduler(TicketStore(state), limits, emit=_emitter(state))
            found = scheduler.cancel(seq)
    except (ConfigError, SecurefsError, OSError) as exc:
        sys.stderr.write(f"heavylane: {exc}\n")
        return 125
    if not found:
        sys.stderr.write(f"heavylane: no live job seq={seq}\n")
        return 125
    sys.stderr.write(f"heavylane: cancel seq={seq}\n")
    return 0


@dataclass
class RunOptions:
    label: str = ""
    reserve: int | None = None
    max_wait: float | None = None
    timeout: float | None = None
    explain: bool = False


def _classify(args: list[str]) -> int:
    as_json = False
    rest = list(args)
    if rest[:1] == ["--json"]:
        as_json = True
        rest = rest[1:]
    if rest[:1] != ["--"] or len(rest) < 2:
        sys.stderr.write("heavylane: usage: heavylane classify [--json] -- cmd\n")
        return 125
    command = " ".join(rest[1:])
    try:
        config = load()
        found = classify(command, extra=config.hook_heavy)
    except (ConfigError, ValueError) as exc:
        sys.stderr.write(f"heavylane: {exc}\n")
        return 125
    if as_json:
        payload = {
            "verdict": found.verdict,
            "rule": found.rule_id,
            "nested": found.nested,
        }
        sys.stdout.write(json.dumps(payload, separators=(",", ":")) + "\n")
        return 0
    sys.stdout.write(f"{found.verdict}\n")
    return 0


def _parse_run(args: list[str]) -> tuple[RunOptions, list[str]]:
    if "--" not in args:
        raise ValueError("run requires -- before the command")
    split = args.index("--")
    command = args[split + 1 :]
    if not command:
        raise ValueError("run requires a command after --")
    options = RunOptions()
    rest = args[:split]
    index = 0
    while index < len(rest):
        item = rest[index]
        if item == "--explain":
            options.explain = True
            index += 1
            continue
        if item in {"--label", "--reserve", "--max-wait", "--timeout"}:
            if index + 1 >= len(rest):
                raise ValueError(f"{item} requires a value")
            value = rest[index + 1]
            if item == "--label":
                options.label = value
            elif item == "--reserve":
                options.reserve = parse_size(value)
            elif item == "--max-wait":
                options.max_wait = parse_duration(value)
            else:
                options.timeout = parse_duration(value)
            index += 2
            continue
        raise ValueError(f"unknown option: {item}")
    return options, command


def _emitter(state: StateDir) -> Callable[[dict[str, object]], None]:
    def emit(event: dict[str, object]) -> None:
        try:
            history.append(state, event)
        except OSError as exc:
            sys.stderr.write(f"heavylane: history: {exc}\n")

    return emit


def _emit_result(directory: Path, outcome: str, seq: int) -> None:
    event = {
        "completed": "job_completed",
        "failed": "job_failed",
        "cancelled": "job_cancelled",
        "timeout": "job_timeout",
    }.get(outcome)
    if event is None:
        return
    try:
        with StateDir(directory) as state:
            history.append(state, {"event": event, "seq": seq, "outcome": outcome})
    except (OSError, SecurefsError) as exc:
        sys.stderr.write(f"heavylane: history: {exc}\n")
