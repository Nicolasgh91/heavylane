"""INV-03, INV-04 e INV-08: muera quien muera, la cola sigue y no queda nada vivo."""

from __future__ import annotations

import signal
import subprocess
import time
import unittest
from pathlib import Path

from support import (
    BIN,
    FAULT_BIN,
    alive,
    call,
    environment,
    events,
    jobs,
    queue,
    start,
    start_python,
    state,
    states,
    stubborn,
    tickets,
    until,
    until_state,
    write_config,
)

GRACE = '[limits]\ngrace = "1s"\n'


class CrashTests(unittest.TestCase):
    def test_dying_at_any_point_releases_the_queue(self) -> None:
        for point in ("ticket_created", "ticket_updated", "admitted", "spawned", "released"):
            with self.subTest(point=point), queue() as (home, running):
                write_config(home, GRACE)
                env = environment(home) | {"HEAVYLANE_FAULT": point}
                running.append(
                    start(["run", "--", "sleep", "60"], home, program=FAULT_BIN, env=env)
                )
                self.assertEqual(running[0].wait(timeout=20), -signal.SIGKILL)
                done = call(["run", "--", "true"], home)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_cut_between_admission_and_start_runs_nothing(self) -> None:
        for point in ("admitted", "spawned"):
            for how, outcome in (("term", "signaled"), ("cancel", "cancelled")):
                with self.subTest(point=point, how=how), queue() as (home, running):
                    env = environment(home) | {"HEAVYLANE_PAUSE": point}
                    marker = Path(home) / "ran"
                    args = ["run", "--", "touch", str(marker)]
                    running.append(start(args, home, program=FAULT_BIN, env=env))
                    paused = running[0]
                    until(lambda paused=paused: state(paused.pid) == "T", "se congela")
                    if how == "term":
                        paused.terminate()
                    else:
                        self.assertEqual(call(["cancel", "1"], home).returncode, 0)
                    paused.send_signal(signal.SIGCONT)
                    _, err = paused.communicate(timeout=10)
                    self.assertEqual(paused.returncode, 143, err)
                    self.assertIn(f"outcome={outcome}", err)
                    self.assertFalse(marker.exists(), "el comando corrió igual")
                    self.assertEqual(jobs(home), [])

    def test_the_normal_binary_has_no_faults(self) -> None:
        with queue() as (home, running):
            env = environment(home) | {"HEAVYLANE_FAULT": "ticket_created"}
            running.append(start(["run", "--", "true"], home, env=env))
            self.assertEqual(running[0].wait(timeout=20), 0)
            code = Path(BIN).read_bytes()
            for name in (b"HEAVYLANE_FAULT", b"HEAVYLANE_PAUSE"):
                self.assertNotIn(name, code)


class SignalTests(unittest.TestCase):
    def test_term_and_cancel_escalate_to_kill(self) -> None:
        for how, outcome in (("term", "signaled"), ("cancel", "cancelled")):
            with self.subTest(how=how), queue() as (home, running):
                write_config(home, GRACE)
                command, pids = stubborn(home)
                running.append(start(["run", "--", *command], home))
                family = pids()
                if how == "term":
                    running[0].terminate()
                else:
                    self.assertEqual(call(["cancel", "1"], home).returncode, 0)
                _, err = running[0].communicate(timeout=10)
                self.assertEqual(running[0].returncode, 143)
                self.assertIn(f"outcome={outcome}", err)
                self.assertEqual([pid for pid in family if alive(pid)], [])

    def test_the_timeout_kills_the_whole_family(self) -> None:
        with queue() as (home, running):
            write_config(home, GRACE)
            command, pids = stubborn(home)
            running.append(start(["run", "--timeout", "2s", "--", *command], home))
            family = pids()
            self.assertEqual(running[0].wait(timeout=10), 124)
            self.assertEqual([pid for pid in family if alive(pid)], [])

    def test_cancel_does_not_wait_for_the_next_check(self) -> None:
        with queue() as (home, running):
            # Con esta espera entre consultas, solo la señal puede ser rápida.
            write_config(home, '[scheduler]\npoll_interval = "1000ms"\n')
            running.append(start(["run", "--", "sleep", "60"], home))
            until_state(home, 1, "running")
            running.append(start(["run", "--", "sleep", "60"], home))
            until_state(home, 2, "waiting")
            for seq in (2, 1):
                started = time.monotonic()
                call(["cancel", str(seq)], home)
                _, err = running[seq - 1].communicate(timeout=10)
                self.assertLess(time.monotonic() - started, 0.8)
                self.assertEqual(running[seq - 1].returncode, 143)
                self.assertIn("outcome=cancelled", err)
            self.assertEqual(jobs(home), [])

    def test_signals_during_the_whole_shutdown_keep_exit_143(self) -> None:
        """El test de la señal tardía, sin depender de acertar el momento."""
        for _ in range(20):
            with queue() as (home, running):
                running.append(start(["run", "--", "sleep", "60"], home))
                until_state(home, 1, "running")
                call(["cancel", "1"], home)
                while running[0].poll() is None:
                    running[0].terminate()
                _, err = running[0].communicate()
                self.assertEqual(running[0].returncode, 143)
                self.assertIn("outcome=cancelled", err)

    def test_nohup_is_respected(self) -> None:
        with queue() as (home, running):
            args = [BIN, "run", "--", "sleep", "1"]
            running.append(start(args, home, program="nohup", stdin=subprocess.DEVNULL))
            until_state(home, 1, "running")
            running[0].send_signal(signal.SIGHUP)
            _, err = running[0].communicate(timeout=10)
            self.assertIn("outcome=completed", err)


class QueueRecoveryTests(unittest.TestCase):
    def test_a_dead_waiter_leaves_and_the_rest_keep_their_order(self) -> None:
        for signum in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(signal=signum), queue() as (home, running):
                commands = (["sleep", "1.5"], ["sleep", "60"], ["true"])
                for seq, command in enumerate(commands, start=1):
                    running.append(start(["run", "--", *command], home))
                    until(lambda home=home, seq=seq: seq in states(home), "entra a la cola")
                running[1].send_signal(signum)
                running[1].communicate(timeout=10)
                self.assertNotIn(2, states(home))
                self.assertEqual(running[2].wait(timeout=10), 0)

    def test_an_orphan_dies_before_the_next_one_runs(self) -> None:
        # Lo limpia un cliente de Rust, lo haya dejado la versión que lo haya dejado.
        for client in (start, start_python):
            with self.subTest(client=client.__name__), queue() as (home, running):
                write_config(home, GRACE)
                command, pids = stubborn(home)
                running.append(client(["run", "--", *command], home))
                family = pids()
                running[0].kill()
                running[0].wait(timeout=5)
                probe = "for pid in $0 $1; do kill -0 $pid 2>/dev/null && echo vivo; done; true"
                done = call(["run", "--", "sh", "-c", probe, *map(str, family)], home)
                self.assertEqual((done.returncode, done.stdout), (0, ""))
                names = [event["event"] for event in events(home) if event.get("seq") == 1]
                self.assertEqual(
                    names[-3:], ["job_orphaned", "termination_requested", "job_terminated"]
                )

    def test_python_cleans_an_orphan_left_by_rust(self) -> None:
        with queue() as (home, running):
            write_config(home, GRACE)
            running.append(start(["run", "--", "sleep", "60"], home))
            until_state(home, 1, "running")
            running[0].kill()
            running[0].wait(timeout=5)
            running.append(start_python(["run", "--", "true"], home))
            self.assertEqual(running[1].wait(timeout=20), 0)

    def test_an_orphan_without_a_queue_stays_visible(self) -> None:
        with queue() as (home, running):
            command, pids = stubborn(home)
            running.append(start(["run", "--", *command], home))
            family = pids()
            running[0].kill()
            running[0].wait(timeout=5)
            (job,) = jobs(home)
            self.assertEqual((job["confirmed"], job["observed"]), ("free", "orphaned"))
            self.assertTrue(all(alive(pid) for pid in family))

    def test_cancel_reaches_an_orphan(self) -> None:
        with queue() as (home, running):
            running.append(start(["run", "--", "sleep", "60"], home))
            until_state(home, 1, "running")
            running[0].kill()
            running[0].wait(timeout=5)
            self.assertEqual(jobs(home)[0]["observed"], "orphaned")
            self.assertEqual(call(["cancel", "1"], home).returncode, 0)
            until(lambda: jobs(home) == [], "el huérfano termina")

    def test_losing_the_own_ticket_is_an_error_not_a_hang(self) -> None:
        with queue() as (home, running):
            running.append(start(["run", "--", "sleep", "1"], home))
            until_state(home, 1, "running")
            running.append(start(["run", "--", "true"], home))
            until_state(home, 2, "waiting")
            (tickets(home) / "2.lock").unlink()
            _, err = running[1].communicate(timeout=10)
            self.assertEqual(running[1].returncode, 125)
            self.assertIn("the ticket is gone", err)

    def test_a_broken_ticket_does_not_block_the_queue(self) -> None:
        for broken in ("", "{", "[]", '{"state":"???"}', "\x00\x01"):
            with self.subTest(broken=broken), queue() as (home, running):
                running.append(start(["run", "--", "sleep", "1"], home))
                until_state(home, 1, "running")
                running.append(start(["run", "--label", "dos", "--", "true"], home))
                until_state(home, 2, "waiting")
                (tickets(home) / "2.json").write_text(broken, encoding="utf-8")
                until_state(home, 2, "waiting")
                self.assertEqual(jobs(home)[-1]["label"], "dos")
                self.assertEqual(running[1].wait(timeout=10), 0)

    def test_a_broken_ticket_without_owner_goes_to_quarantine(self) -> None:
        with queue() as (home, _):
            self.assertEqual(jobs(home), [])
            for name in ("7.lock", "7.json", ".7.json.123.abcd"):
                (tickets(home) / name).write_text("roto", encoding="utf-8")
            self.assertEqual(jobs(home), [])
            self.assertEqual(list(tickets(home).iterdir()), [])
            kept = Path(home) / "state" / "quarantine" / "7.json"
            self.assertEqual(kept.read_text(encoding="utf-8"), "roto")

    def test_losing_the_counter_keeps_the_order(self) -> None:
        for content in (None, "", "nope", "0", "-3", "1", "99999999999999999999"):
            with self.subTest(content=content), queue() as (home, running):
                running.append(start(["run", "--", "sleep", "1"], home))
                until_state(home, 1, "running")
                running.append(start(["run", "--", "true"], home))
                until_state(home, 2, "waiting")
                counter = Path(home) / "state" / "sequence"
                if content is None:
                    counter.unlink()
                else:
                    counter.write_text(content, encoding="utf-8")
                running.append(start(["run", "--", "true"], home))
                self.assertEqual([process.wait(timeout=10) for process in running], [0, 0, 0])
                admitted = [
                    event["seq"] for event in events(home) if event["event"] == "job_admitted"
                ]
                recovered = [
                    event["seq"] for event in events(home) if event["event"] == "lock_recovered"
                ]
                self.assertEqual((admitted, recovered), ([1, 2, 3], [3]))
