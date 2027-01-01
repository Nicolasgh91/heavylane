"""Crea el proceso y no lo ejecuta antes de release."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import NoReturn

from heavylane import checkpoint as checkpoint_mod
from heavylane.core.model import Identity, Result
from heavylane.system import process


@dataclass
class Job:
    proc: subprocess.Popen[bytes]
    release_fd: int
    err_fd: int
    identity: Identity
    launch_errno: int | None = None


_FORWARD: dict[str, int | None] = {"signum": None}
_PREVIOUS: dict[int, object] = {}


def spawn(argv: list[str], env: dict[str, str], token: str) -> Job:
    release_r, release_w = os.pipe()
    err_r, err_w = os.pipe()
    os.set_inheritable(release_r, True)
    os.set_inheritable(release_w, False)
    os.set_inheritable(err_r, False)
    os.set_inheritable(err_w, True)
    child_env = dict(env)
    child_env["HEAVYLANE_JOB_ID"] = token
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "heavylane.execution.bootstrap",
            str(release_r),
            str(err_w),
            "--",
            *argv,
        ],
        env=child_env,
        start_new_session=True,
        pass_fds=(release_r, err_w),
        close_fds=True,
    )
    os.close(release_r)
    os.close(err_w)
    found = process.identity(proc.pid)
    if found is None:
        os.close(release_w)
        os.close(err_r)
        proc.wait()
        raise RuntimeError("child exited before identity was recorded")
    checkpoint_mod.checkpoint("spawned")
    return Job(
        proc=proc,
        release_fd=release_w,
        err_fd=err_r,
        identity=Identity(found[0], found[1], found[2]),
    )


def release(job: Job) -> None:
    os.write(job.release_fd, b"1")
    os.close(job.release_fd)
    job.release_fd = -1
    reported = os.read(job.err_fd, 32)
    os.close(job.err_fd)
    job.err_fd = -1
    if reported:
        job.launch_errno = int(reported.decode() or "0")
    checkpoint_mod.checkpoint("released")


def nested_exec(argv: list[str]) -> NoReturn:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    if hasattr(signal, "SIGXFSZ"):
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    os.execvp(argv[0], argv)
    raise RuntimeError("execvp returned")


def wait(
    job: Job,
    seq: int,
    timeout: float | None = None,
    grace: float = 10.0,
    cancelled: Callable[[], bool] | None = None,
) -> Result:
    _install_forward(job)
    started = time.monotonic()
    timed_out = False
    was_cancelled = False
    try:
        while job.proc.poll() is None:
            if cancelled is not None and cancelled():
                was_cancelled = True
                _stop_group(job, grace)
                break
            if timeout is not None and time.monotonic() - started >= timeout:
                timed_out = True
                _stop_group(job, grace)
                break
            time.sleep(0.05)
        code = job.proc.wait()
    finally:
        _restore_forward()
        _kill_leftovers(job)
    if job.launch_errno is not None:
        exit_code = 127 if job.launch_errno == 2 else 126
        return Result("launch_error", exit_code, seq)
    if timed_out:
        return Result("timeout", 124, seq)
    if was_cancelled or (cancelled is not None and cancelled()):
        return Result("cancelled", 143, seq)
    signum = _FORWARD["signum"]
    if signum is not None:
        return Result("signaled", 128 + signum, seq)
    if code < 0:
        return Result("signaled", 128 + (-code), seq)
    if code == 0:
        return Result("completed", 0, seq)
    return Result("failed", code, seq)


def _install_forward(job: Job) -> None:
    _FORWARD["signum"] = None

    def handle(signum: int, frame: object) -> None:
        del frame
        _FORWARD["signum"] = signum
        process.signal_group(
            job.identity.pid,
            signal.Signals(signum),
            job.identity.start_time,
            job.identity.boot_id,
        )

    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        _PREVIOUS[signum] = signal.getsignal(signum)
        signal.signal(signum, handle)


def _restore_forward() -> None:
    for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        previous = _PREVIOUS.get(signum, signal.SIG_DFL)
        if previous is None:
            previous = signal.SIG_DFL
        signal.signal(signum, previous)  # type: ignore[arg-type]


def _stop_group(job: Job, grace: float) -> None:
    process.signal_group(
        job.identity.pid,
        signal.SIGTERM,
        job.identity.start_time,
        job.identity.boot_id,
    )
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        if job.proc.poll() is not None and process.group_alive(job.identity.pid) is False:
            return
        time.sleep(0.05)
    process.signal_group(
        job.identity.pid,
        signal.SIGKILL,
        job.identity.start_time,
        job.identity.boot_id,
    )


def _kill_leftovers(job: Job) -> None:
    if process.group_alive(job.identity.pid) is True:
        process.signal_group(
            job.identity.pid,
            signal.SIGKILL,
            job.identity.start_time,
            job.identity.boot_id,
        )
