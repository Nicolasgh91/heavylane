"""INV-04 a INV-10 y los caminos de cancel, anidado y status."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


def _env(tmp: str) -> dict[str, str]:
    env = os.environ.copy()
    env["HEAVYLANE_STATE_DIR"] = tmp
    env["HOME"] = tmp
    return env


def _config(tmp: str, text: str) -> None:
    path = Path(tmp) / ".config" / "heavylane"
    path.mkdir(parents=True)
    target = path / "config.toml"
    target.write_text(text, encoding="utf-8")
    target.chmod(0o600)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_until_running(test: unittest.TestCase, tmp: str) -> None:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        status = _run(["status", "--json"], tmp)
        jobs = json.loads(status.stdout)["jobs"]
        if any(job["state"] == "running" for job in jobs):
            return
        time.sleep(0.05)
    test.fail("job did not reach running")


def _run(args: list[str], tmp: str, timeout: float = 15) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "heavylane", *args],
        check=False,
        capture_output=True,
        text=True,
        env=_env(tmp),
        timeout=timeout,
    )


class ReliableTests(unittest.TestCase):
    def test_timeout_kills_grandchild_that_ignores_term(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _config(tmp, '[limits]\ntimeout = "2s"\ngrace = "1s"\n')
            marker = Path(tmp) / "child.pid"
            script = (
                "import os,signal,time,pathlib\n"
                "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                "pid=os.fork()\n"
                "if pid==0:\n"
                " signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                " time.sleep(30)\n"
                " os._exit(0)\n"
                f"pathlib.Path({str(marker)!r}).write_text(str(pid))\n"
                "time.sleep(30)\n"
            )
            completed = _run(["run", "--", sys.executable, "-c", script], tmp, timeout=10)
            self.assertEqual(completed.returncode, 124)
            self.assertIn("outcome=timeout", completed.stderr)
            child = int(marker.read_text(encoding="utf-8"))
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and Path(f"/proc/{child}").exists():
                time.sleep(0.05)
            self.assertFalse(Path(f"/proc/{child}").exists())

    def test_invalid_config_exits_125(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _config(tmp, "slots = 1\n")
            completed = _run(["run", "--", "true"], tmp)
        self.assertEqual(completed.returncode, 125)

    def test_metacharacters_are_not_interpreted_by_a_shell(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run(
                [
                    "run",
                    "--",
                    sys.executable,
                    "-c",
                    "import sys; print(sys.argv[1])",
                    "a; echo pwned | cat",
                ],
                tmp,
            )
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(completed.stdout, "a; echo pwned | cat\n")

    def test_secret_argument_is_absent_from_state_and_status(self) -> None:
        marker = "phase2-argv-canary-9f3a"
        with tempfile.TemporaryDirectory() as tmp:
            completed = _run(
                ["run", "--", sys.executable, "-c", "import sys; sys.argv[1]", marker],
                tmp,
            )
            self.assertEqual(completed.returncode, 0)
            blob = ""
            for path in Path(tmp).rglob("*"):
                if path.is_file():
                    blob += path.read_text(encoding="utf-8", errors="replace")
            status = _run(["status", "--json"], tmp)
        self.assertNotIn(marker, blob)
        self.assertNotIn(marker, status.stdout)
        self.assertNotIn(marker, completed.stderr)

    def test_killed_supervisor_does_not_block_the_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _config(tmp, '[limits]\ngrace = "1s"\n')
            env = _env(tmp)
            holder = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "sleep", "30"],
                env=env,
                stderr=subprocess.PIPE,
            )
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                tickets = list((Path(tmp) / "tickets").glob("*.json"))
                if tickets:
                    break
                time.sleep(0.05)
            holder.send_signal(signal.SIGKILL)
            holder.wait(timeout=5)
            if holder.stderr is not None:
                holder.stderr.close()
            completed = _run(["run", "--", "true"], tmp, timeout=10)
        self.assertEqual(completed.returncode, 0)
        self.assertIn("outcome=completed", completed.stderr)

    def test_status_json_separates_confirmed_from_observed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = _env(tmp)
            holder = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "sleep", "2"],
                env=env,
                stderr=subprocess.PIPE,
            )
            try:
                deadline = time.monotonic() + 5
                payload = {"jobs": []}
                while time.monotonic() < deadline:
                    status = _run(["status", "--json"], tmp)
                    payload = json.loads(status.stdout)
                    if payload["jobs"]:
                        break
                    time.sleep(0.05)
                self.assertEqual(payload["jobs"][0]["confirmed"], "held")
                self.assertEqual(payload["jobs"][0]["observed"], "none")
                self.assertNotIn("token", status.stdout)
            finally:
                holder.wait(timeout=10)
                if holder.stderr is not None:
                    holder.stderr.close()

    def test_nested_run_does_not_queue_again(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            inner = (
                "import subprocess,sys\n"
                "raise SystemExit(subprocess.call("
                "[sys.executable,'-m','heavylane','run','--','true']))\n"
            )
            completed = _run(["run", "--", sys.executable, "-c", inner], tmp, timeout=10)
        self.assertEqual(completed.returncode, 0)
        self.assertIn("outcome=completed seq=1", completed.stderr)

    def test_max_wait_abandons_the_waiter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = _env(tmp)
            holder = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "sleep", "8"],
                env=env,
                stderr=subprocess.PIPE,
            )
            try:
                deadline = time.monotonic() + 5
                running = False
                while time.monotonic() < deadline:
                    status = _run(["status", "--json"], tmp)
                    jobs = json.loads(status.stdout)["jobs"]
                    if any(job["state"] == "running" for job in jobs):
                        running = True
                        break
                    time.sleep(0.05)
                self.assertTrue(running)
                completed = _run(["run", "--max-wait", "1s", "--", "true"], tmp, timeout=8)
            finally:
                if holder.poll() is None:
                    holder.kill()
                holder.wait(timeout=10)
                if holder.stderr is not None:
                    holder.stderr.close()
        self.assertEqual(completed.returncode, 75)
        self.assertIn("outcome=abandoned", completed.stderr)

    def test_cancel_stops_a_running_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = _env(tmp)
            holder = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "sleep", "20"],
                env=env,
                stderr=subprocess.PIPE,
            )
            try:
                _wait_until_running(self, tmp)
                cancelled = _run(["cancel", "1"], tmp)
                code = holder.wait(timeout=10)
                err = holder.stderr.read().decode() if holder.stderr is not None else ""
            finally:
                if holder.poll() is None:
                    holder.kill()
                if holder.stderr is not None:
                    holder.stderr.close()
        self.assertEqual(cancelled.returncode, 0)
        self.assertEqual(code, 143)
        self.assertIn("outcome=cancelled", err)

    def test_late_sigterm_after_cancel_keeps_exit_143(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = _env(tmp)
            holder = subprocess.Popen(
                [sys.executable, "-m", "heavylane", "run", "--", "sleep", "20"],
                env=env,
                stderr=subprocess.PIPE,
            )
            sent = False
            try:
                _wait_until_running(self, tmp)
                ticket = next((Path(tmp) / "tickets").glob("*.json"))
                record = json.loads(ticket.read_text(encoding="utf-8"))
                child = record["child"]["pid"]
                record["cancel_requested"] = True
                ticket.write_text(json.dumps(record), encoding="utf-8")
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and holder.poll() is None:
                    if not _pid_alive(child):
                        try:
                            os.kill(holder.pid, signal.SIGTERM)
                            sent = True
                        except ProcessLookupError:
                            sent = False
                        break
                    time.sleep(0.001)
                code = holder.wait(timeout=10)
                err = holder.stderr.read().decode() if holder.stderr is not None else ""
            finally:
                if holder.poll() is None:
                    holder.kill()
                if holder.stderr is not None:
                    holder.stderr.close()
        self.assertTrue(sent)
        self.assertEqual(code, 143)
        self.assertIn("outcome=cancelled", err)

    def test_explain_does_not_run_the_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "ran"
            completed = _run(
                [
                    "run",
                    "--explain",
                    "--",
                    sys.executable,
                    "-c",
                    f"open({str(marker)!r},'w').close()",
                ],
                tmp,
            )
            self.assertEqual(completed.returncode, 0)
            self.assertIn("heavylane: explain", completed.stderr)
            self.assertFalse(marker.exists())
