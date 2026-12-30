"""Supervisor y bootstrap en el proceso de prueba, salvo el exec."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest

from heavylane.execution import supervisor


class SupervisorTests(unittest.TestCase):
    def test_spawn_release_and_wait(self) -> None:
        job = supervisor.spawn(["true"], dict(os.environ), "token")
        supervisor.release(job)
        result = supervisor.wait(job, 1)
        self.assertEqual(result.outcome, "completed")
        self.assertEqual(result.exit_code, 0)

    def test_nonzero_command_is_failed(self) -> None:
        job = supervisor.spawn(
            [sys.executable, "-c", "raise SystemExit(3)"],
            dict(os.environ),
            "token",
        )
        supervisor.release(job)
        result = supervisor.wait(job, 2)
        self.assertEqual(result.outcome, "failed")
        self.assertEqual(result.exit_code, 3)

    def test_missing_executable_is_launch_error(self) -> None:
        job = supervisor.spawn(["heavylane-no-such-command"], dict(os.environ), "token")
        supervisor.release(job)
        result = supervisor.wait(job, 7)
        self.assertEqual(result.outcome, "launch_error")
        self.assertEqual(result.exit_code, 127)
        self.assertEqual(result.seq, 7)

    def test_bootstrap_exits_when_parent_closes_the_pipe(self) -> None:
        release_r, release_w = os.pipe()
        err_r, err_w = os.pipe()
        os.close(release_w)
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "heavylane.execution.bootstrap",
                str(release_r),
                str(err_w),
                "--",
                "true",
            ],
            check=False,
            pass_fds=(release_r, err_w),
        )
        os.close(release_r)
        os.close(err_r)
        os.close(err_w)
        self.assertEqual(completed.returncode, 125)

    def test_bootstrap_rejects_an_empty_command(self) -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "heavylane.execution.bootstrap", "0", "1", "--"],
            check=False,
        )
        self.assertEqual(completed.returncode, 125)

    def test_bootstrap_rejects_a_short_argv(self) -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "heavylane.execution.bootstrap"],
            check=False,
        )
        self.assertEqual(completed.returncode, 125)
