"""INV-01 e INV-02: nunca más trabajos que lugares, y siempre por orden de llegada."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from support import queue, start, write_config

JOB = 'echo "start $1" >> "$0"; sleep 0.02; echo "end $1" >> "$0"'


class OrderTests(unittest.TestCase):
    def test_a_hundred_processes(self) -> None:
        for slots in (1, 2, 4):
            with self.subTest(slots=slots):
                self._run(100, slots)

    def _run(self, count: int, slots: int) -> None:
        with queue() as (home, running):
            write_config(home, f'[scheduler]\nslots = {slots}\npoll_interval = "50ms"\n')
            log = Path(home) / "order.log"
            for index in range(count):
                args = ["run", "--", "sh", "-c", JOB, str(log), str(index)]
                running.append(start(args, home))
            seqs = {}
            for index, process in enumerate(running):
                _, err = process.communicate(timeout=100)
                self.assertEqual(process.returncode, 0, err)
                seqs[str(index)] = int(re.findall(r"^heavylane: seq=(\d+)$", err, re.M)[0])
            order, live, peak = [], 0, 0
            for line in log.read_text(encoding="utf-8").splitlines():
                what, index = line.split()
                live += 1 if what == "start" else -1
                peak = max(peak, live)
                if what == "start":
                    order.append(seqs[index])
            self.assertEqual(sorted(order), list(range(1, count + 1)))
            self.assertLessEqual(peak, slots)
            if slots == 1:
                self.assertEqual(order, sorted(order))
