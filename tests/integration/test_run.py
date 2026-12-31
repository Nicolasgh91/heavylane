"""heavylane run ejecuta un comando y respeta stdout."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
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
                    "import time; time.sleep(1.5)",
                ],
                env=env,
                stderr=subprocess.PIPE,
            )
            waiter = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "true"],
                env=env,
                stderr=subprocess.PIPE,
            )
            lock = Path(tmp) / "coordinator.lock"
            acquired = False
            try:
                import time

                deadline = time.monotonic() + 1.2
                while time.monotonic() < deadline:
                    if lock.exists() and waiter.poll() is None and holder.poll() is None:
                        fd = os.open(lock, os.O_RDWR)
                        try:
                            import fcntl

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
                holder.wait(timeout=10)
                waiter.wait(timeout=10)
                if holder.stderr is not None:
                    holder.stderr.close()
                if waiter.stderr is not None:
                    waiter.stderr.close()
