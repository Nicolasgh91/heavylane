"""Cuarenta procesos con un solo lugar y fallas al azar en el medio."""

from __future__ import annotations

import json
import random
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from support import call, events, jobs, queue, start, states, tickets, until, write_config

SEED = 20261231
CLIENTS = 40

# El candado lo suelta el núcleo aunque al trabajo lo maten: si está tomado, hay dos a la vez.
JOB = """
import fcntl, sys, time
gate = open(sys.argv[1] + "/gate", "a")
try:
    fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    open(sys.argv[1] + "/overlap", "a").write("dos a la vez\\n")
time.sleep(float(sys.argv[2]))
"""


class StressTests(unittest.TestCase):
    def test_random_failures(self) -> None:
        rng = random.Random(SEED)
        with queue() as (home, running):
            write_config(home, '[scheduler]\npoll_interval = "50ms"\n[limits]\ngrace = "1s"\n')
            for _ in range(CLIENTS):
                args = [
                    "run",
                    "--",
                    sys.executable,
                    "-c",
                    JOB,
                    home,
                    f"{rng.uniform(0.05, 0.3):.2f}",
                ]
                running.append(
                    start(args, home, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                )
            until(lambda: self._arrived(home) == CLIENTS, "llegan todos a la cola")
            done = dict.fromkeys(("kill", "term", "break", "counter"), 0)
            while any(process.poll() is None for process in running):
                what = rng.choice(list(done))
                if done[what] < 6 and self._fail(what, rng, home, running):
                    done[what] += 1
                time.sleep(rng.uniform(0.02, 0.15))
            self.assertEqual(done, dict.fromkeys(done, 6))
            admitted = [event["seq"] for event in events(home) if event["event"] == "job_admitted"]
            self.assertEqual(admitted, sorted(set(admitted)))
            self.assertEqual(call(["run", "--", "true"], home).returncode, 0)
            self.assertFalse((Path(home) / "overlap").exists(), "hubo dos trabajos a la vez")
            self.assertEqual(jobs(home), [])
            self.assertEqual(list(tickets(home).iterdir()), [])
            left = subprocess.run(
                ["ps", "-eo", "pid,args"], check=True, capture_output=True, text=True
            )
            self.assertEqual([line for line in left.stdout.splitlines() if home in line], [])

    def _arrived(self, home: str) -> int:
        return sum(event["event"] == "job_submitted" for event in events(home))

    def _fail(
        self, what: str, rng: random.Random, home: str, running: list[subprocess.Popen[str]]
    ) -> bool:
        if what == "counter":
            counter = Path(home) / "state" / "sequence"
            if rng.random() < 0.5:
                counter.unlink(missing_ok=True)
            else:
                counter.write_text("roto", encoding="utf-8")
            return True
        if what == "break":
            waiting = [seq for seq, state in states(home).items() if state == "waiting"]
            if not waiting:
                return False
            target = tickets(home) / f"{rng.choice(waiting)}.json"
            if not target.exists():
                return False
            target.write_text(rng.choice(["", "{", json.dumps([1])]), encoding="utf-8")
            return True
        living = [process for process in running if process.poll() is None]
        if not living:
            return False
        rng.choice(living).send_signal(signal.SIGKILL if what == "kill" else signal.SIGTERM)
        return True
