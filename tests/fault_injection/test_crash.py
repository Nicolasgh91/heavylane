"""INV-03: un dueño muerto suelta el lock y la cola sigue."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LAUNCHER = Path(__file__).with_name("launcher.py")
POINTS = ("ticket_created", "admitted", "spawned", "released", "ticket_updated")


class CrashTests(unittest.TestCase):
    def test_sigkill_at_each_checkpoint_releases_the_queue(self) -> None:
        for point in POINTS:
            with self.subTest(point=point):
                self._crash_then_run(point)

    def _crash_then_run(self, point: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env["HEAVYLANE_STATE_DIR"] = tmp
            env["HOME"] = tmp
            victim = subprocess.Popen(
                [
                    sys.executable,
                    str(LAUNCHER),
                    point,
                    sys.executable,
                    "-c",
                    "import time; time.sleep(30)",
                ],
                env=env,
            )
            victim.wait(timeout=10)
            self.assertEqual(victim.returncode, -signal.SIGKILL)
            _reap_children(tmp)
            completed = subprocess.run(
                [sys.executable, "-m", "heavylane", "run", "--", "true"],
                check=False,
                capture_output=True,
                text=True,
                env=env,
                timeout=10,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)


def _reap_children(state: str) -> None:
    tickets = Path(state) / "tickets"
    if not tickets.exists():
        return
    for path in tickets.glob("*.json"):
        text = path.read_text(encoding="utf-8")
        marker = '"child":{"boot":'
        if marker not in text and '"child": {' not in text and '"child":{' not in text:
            continue
        key = '"pid":'
        start = text.find(key, text.find('"child"'))
        if start < 0:
            continue
        digits = []
        for char in text[start + len(key) :]:
            if char.isdigit():
                digits.append(char)
            elif digits:
                break
        if not digits:
            continue
        pid = int("".join(digits))
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            continue
        except PermissionError:
            continue
