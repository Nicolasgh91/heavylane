"""heavylane run ejecuta un comando y respeta stdout."""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


def _run(args: list[str], state: str, timeout: float = 10) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HEAVYLANE_STATE_DIR"] = state
    env["HOME"] = state
    return subprocess.run(
        [sys.executable, "-m", "heavylane", *args],
        check=False,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


class RunTests(unittest.TestCase):
    def test_run_returns_command_stdout_and_outcome_on_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run(["run", "--", sys.executable, "-c", "print('ok')"], tmp)
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "ok\n")
        self.assertIn("heavylane: outcome=completed seq=1", completed.stderr)
        self.assertNotIn("heavylane:", completed.stdout)

    def test_missing_command_is_launch_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run(["run", "--", "heavylane-no-such-command"], tmp)
        self.assertEqual(completed.returncode, 127)
        self.assertIn("outcome=launch_error", completed.stderr)

    def test_yes_pipe_head_terminates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["HEAVYLANE_STATE_DIR"] = tmp
            env["HOME"] = tmp
            producer = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "yes"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
            )
            assert producer.stdout is not None
            consumer = subprocess.Popen(
                ["head", "-n", "1"],
                stdin=producer.stdout,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            producer.stdout.close()
            try:
                head_out, _ = consumer.communicate(timeout=5)
                _, err = producer.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                producer.kill()
                consumer.kill()
                self.fail("yes | head did not terminate")
        self.assertEqual(head_out, b"y\n")
        self.assertIn(b"heavylane: outcome=", err)

    def test_coordinator_lock_is_free_while_waiting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["HEAVYLANE_STATE_DIR"] = tmp
            env["HOME"] = tmp
            holder = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "heavylane",
                    "run",
                    "--",
                    sys.executable,
                    "-c",
                    "import time; time.sleep(8)",
                ],
                env=env,
                stderr=subprocess.PIPE,
            )
            waiter = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "heavylane",
                    "run",
                    "--",
                    sys.executable,
                    "-c",
                    "import time; time.sleep(8)",
                ],
                env=env,
                stderr=subprocess.PIPE,
            )
            lock = Path(tmp) / "coordinator.lock"
            acquired = False
            try:
                _wait_for_running_and_waiting(self, tmp)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    jobs = _jobs(tmp)
                    states = {job["state"] for job in jobs}
                    if "running" in states and "waiting" in states and lock.exists():
                        fd = os.open(lock, os.O_RDWR)
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            acquired = True
                            fcntl.flock(fd, fcntl.LOCK_UN)
                        except BlockingIOError:
                            pass
                        finally:
                            os.close(fd)
                    if acquired:
                        break
                    time.sleep(0.02)
                self.assertTrue(acquired)
            finally:
                _stop(holder)
                _stop(waiter)


def _jobs(state: str) -> list[dict[str, object]]:
    completed = _run(["status", "--json"], state)
    payload = json.loads(completed.stdout)
    jobs = payload["jobs"]
    assert isinstance(jobs, list)
    return jobs


def _wait_for_running_and_waiting(test: unittest.TestCase, state: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        states = {job["state"] for job in _jobs(state)}
        if "running" in states and "waiting" in states:
            return
        time.sleep(0.05)
    test.fail("queue did not reach one running job and one waiting job")


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)
    if process.stderr is not None:
        process.stderr.close()
