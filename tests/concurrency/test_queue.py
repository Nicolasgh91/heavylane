"""INV-01 e INV-02 con procesos reales."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

WORKER = Path(__file__).with_name("worker.py")


def _spawn(state: str, slots: int, log: Path, count: int) -> list[subprocess.Popen[bytes]]:
    env = os.environ.copy()
    procs = []
    for index in range(count):
        procs.append(
            subprocess.Popen(
                [sys.executable, str(WORKER), state, str(slots), str(log), str(index)],
                env=env,
            )
        )
    return procs


class QueueConcurrency(unittest.TestCase):
    def test_slots_cap_and_fifo(self) -> None:
        for slots in (1, 2, 4):
            with self.subTest(slots=slots):
                self._run_case(slots, 100)

    def _run_case(self, slots: int, count: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = str(Path(tmp) / "state")
            log = Path(tmp) / "order.log"
            log.write_text("", encoding="utf-8")
            procs = _spawn(state, slots, log, count)
            for proc in procs:
                self.assertEqual(proc.wait(timeout=180), 0)
            lines = log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), count)
            seqs = [int(line.split(":", 1)[0]) for line in lines]
            self.assertEqual(len(set(seqs)), count)
            if slots == 1:
                self.assertEqual(seqs, sorted(seqs))
            peak = int(log.with_suffix(".peak").read_text(encoding="utf-8"))
            self.assertLessEqual(peak, slots)
            self.assertGreaterEqual(peak, 1)
