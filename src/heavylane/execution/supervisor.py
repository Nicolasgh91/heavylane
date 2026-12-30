"""Crea el proceso y no lo ejecuta antes de release."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass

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


def wait(job: Job, seq: int) -> Result:
    code = job.proc.wait()
    if job.launch_errno is not None:
        outcome = "launch_error"
        exit_code = 127 if job.launch_errno == 2 else 126
        return Result(outcome, exit_code, seq)
    if code < 0:
        return Result("signaled", 128 + (-code), seq)
    if code == 0:
        return Result("completed", 0, seq)
    return Result("failed", code, seq)
