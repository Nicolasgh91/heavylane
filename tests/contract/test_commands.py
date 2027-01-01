"""Comandos, historial y argumentos."""

from __future__ import annotations

import json
import os
import subprocess
import time
import unittest
from pathlib import Path

from support import BIN, call, environment, events, queue, start, until_state, write_config


class CommandTests(unittest.TestCase):
    def test_every_job_ends_with_one_event_and_a_time(self) -> None:
        with queue() as (home, running):
            before = time.time()
            write_config(home, '[limits]\ngrace = "1s"\n')
            ends = {
                1: (["--", "true"], "completed"),
                2: (["--", "false"], "failed"),
                3: (["--timeout", "1s", "--", "sleep", "9"], "timeout"),
                4: (["--", "no-such-command"], "launch_error"),
                5: (["--", "sh", "-c", "kill -9 $$"], "signaled"),
            }
            for args, _ in ends.values():
                call(["run", *args], home)
            running.append(start(["run", "--", "sleep", "9"], home))
            until_state(home, 6, "running")
            call(["run", "--max-wait", "1s", "--", "true"], home)
            call(["cancel", "6"], home)
            running[0].communicate(timeout=10)
            expected = {seq: f"job_{name}" for seq, (_, name) in ends.items()}
            expected |= {6: "job_cancelled", 7: "job_abandoned"}
            found = events(home)
            last = {event["seq"]: event["event"] for event in found}
            self.assertEqual(last, expected)
            self.assertEqual(
                sorted(event["seq"] for event in found if "outcome" in event), list(range(1, 8))
            )
            self.assertTrue(all(before - 1 <= event["at"] <= time.time() + 1 for event in found))

    def test_inside(self) -> None:
        with queue() as (home, running):
            self.assertEqual(call(["inside"], home).returncode, 1)
            self.assertEqual(call(["run", "--", BIN, "inside"], home).returncode, 0)
            for token in ("", "1", "inventado"):
                env = environment(home) | {"HEAVYLANE_JOB_ID": token}
                running.append(start(["inside"], home, env=env))
                self.assertEqual(running[-1].wait(timeout=10), 1)
            write_config(home, "nope")
            self.assertEqual(call(["inside"], home).returncode, 125)

    def test_status_exits_0_busy_or_idle(self) -> None:
        with queue() as (home, running):
            self.assertEqual(call(["status"], home).stdout, "heavylane: idle\n")
            running.append(start(["run", "--label", "uno\ndos", "--", "sleep", "60"], home))
            until_state(home, 1, "running")
            done = call(["status", "--json"], home)
            self.assertEqual(
                (done.returncode, json.loads(done.stdout)["jobs"][0]["label"]), (0, "uno\ndos")
            )
            text = call(["status"], home)
            self.assertEqual((text.returncode, text.stdout.count("\n")), (0, 1))
            self.assertIn("label=uno dos", text.stdout)

    def test_the_option_wins_over_the_config(self) -> None:
        with queue() as (home, _):
            write_config(home, '[limits]\ntimeout = "1h"\n')
            started = time.monotonic()
            self.assertEqual(
                call(["run", "--timeout", "1s", "--", "sleep", "60"], home).returncode, 124
            )
            self.assertLess(time.monotonic() - started, 5)

    def test_an_argument_that_is_not_utf8_arrives_intact(self) -> None:
        with queue() as (home, _):
            args = [os.fsencode(BIN), b"run", b"--", b"printf", b"%s", b"\xff\xfe"]
            done = subprocess.run(
                args, check=False, capture_output=True, env=environment(home), timeout=10
            )
            self.assertEqual((done.returncode, done.stdout), (0, b"\xff\xfe"))

    def test_memory_keys_say_they_do_nothing_yet(self) -> None:
        with queue() as (home, _):
            write_config(home, '[memory]\ndefault_reservation = "1GiB"\n')
            done = call(["run", "--", "true"], home)
            self.assertEqual(done.returncode, 0)
            self.assertIn("warning: memory.default_reservation has no effect yet", done.stderr)

    def test_a_reservation_over_the_budget_is_rejected(self) -> None:
        with queue() as (home, _):
            write_config(home, '[memory]\nbudget = "1GiB"\n')
            self.assertEqual(call(["run", "--reserve", "1GiB", "--", "true"], home).returncode, 0)
            done = call(["run", "--reserve", "2GiB", "--", "true"], home)
            self.assertEqual(done.returncode, 125)
            self.assertIn("reservation exceeds budget", done.stderr)
            self.assertEqual(events(home)[-1]["event"], "command_rejected")

    def test_a_nested_command_that_does_not_exist(self) -> None:
        with queue() as (home, _):
            done = call(["run", "--", BIN, "run", "--", "no-such-command"], home)
            self.assertEqual(done.returncode, 127)
            self.assertEqual(done.stderr.count("heavylane: seq="), 1)
            self.assertIn("outcome=launch_error", done.stderr)

    def test_a_broken_history_does_not_change_the_result(self) -> None:
        with queue() as (home, _):
            self.assertEqual(call(["status"], home).returncode, 0)
            (Path(home) / "state" / "history.jsonl").mkdir()
            done = call(["run", "--", "echo", "hola"], home)
            self.assertEqual((done.returncode, done.stdout), (0, "hola\n"))
            self.assertIn("heavylane: history:", done.stderr)

    def test_bad_usage_is_125(self) -> None:
        with queue() as (home, _):
            for args in (
                ["cancel"],
                ["cancel", "x"],
                ["cancel", "-1"],
                ["cancel", "99"],
                ["status", "--nope"],
                ["inside", "x"],
                ["classify"],
                ["classify", "--"],
                ["classify", "true"],
                ["classify", "--nope", "--", "true"],
                ["hook"],
                ["hook", "otro"],
                ["hook", "claude-code", "--nope"],
            ):
                done = call(args, home)
                self.assertEqual((done.returncode, done.stdout), (125, ""), args)
                self.assertTrue(done.stderr.startswith("heavylane: "), args)
