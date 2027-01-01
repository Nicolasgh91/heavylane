"""Caminos de fase 2 que la CLI no recorre en proceso."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from heavylane.core.model import Identity, Limits
from heavylane.core.scheduler import Scheduler, WaitEnded
from heavylane.execution import supervisor
from heavylane.storage import history
from heavylane.storage.securefs import StateDir
from heavylane.storage.tickets import TicketStore
from heavylane.system import process


class HistoryTests(unittest.TestCase):
    def test_append_and_read_skips_unknown_versions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                self.assertEqual(history.read_events(state), [])
                history.append(state, {"event": "job_submitted", "seq": 1})
                path = Path(tmp) / "state" / "history.jsonl"
                with path.open("a", encoding="utf-8") as handle:
                    handle.write("\n")
                    handle.write("not-json\n")
                    handle.write("[1]\n")
                    handle.write('{"v": 2, "event": "future"}\n')
                events = history.read_events(state)
            finally:
                state.close()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["event"], "job_submitted")
        self.assertEqual(events[0]["v"], 1)


class SchedulerPhase2Tests(unittest.TestCase):
    def test_wait_ends_on_cancel_signal_and_max_wait(self) -> None:
        previous = signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            self._wait_endings()
        finally:
            signal.signal(signal.SIGTERM, previous)

    def _wait_endings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                limits = Limits(slots=1, poll_interval=0.01)
                scheduler = Scheduler(TicketStore(state), limits, sleep=lambda _delay: None)
                first = scheduler.submit("true", 1)
                scheduler.wait(first)
                cancelled = scheduler.submit("true", 1)
                scheduler.cancel(cancelled.seq)
                with self.assertRaises(WaitEnded) as raised:
                    scheduler.wait(cancelled)
                self.assertEqual(raised.exception.outcome, "cancelled")
                scheduler.release(cancelled)

                signaled = scheduler.submit("true", 1)
                with self.assertRaises(WaitEnded) as raised:
                    scheduler.wait(signaled, interrupted=lambda: True)
                self.assertEqual(raised.exception.outcome, "signaled")
                scheduler.release(signaled)

                abandoned = scheduler.submit("true", 1)
                clock = {"now": 0.0}

                def tick() -> float:
                    clock["now"] += 1.0
                    return clock["now"]

                scheduler.clock = tick
                with self.assertRaises(WaitEnded) as raised:
                    scheduler.wait(abandoned, max_wait=0.5)
                self.assertEqual(raised.exception.outcome, "abandoned")
                scheduler.release(abandoned)
                scheduler.release(first)
            finally:
                state.close()

    def test_token_live_cancel_missing_and_recovered_sequence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            state = StateDir(root)
            state.open()
            try:
                scheduler = Scheduler(TicketStore(state), Limits(slots=1, poll_interval=0.01))
                handle = scheduler.submit("true", 1)
                self.assertTrue(scheduler.token_is_live(handle.token))
                self.assertFalse(scheduler.token_is_live("no-such-token"))
                self.assertFalse(scheduler.cancel(99))
                self.assertFalse(scheduler.cancel_requested(handle.seq))
                scheduler.release(handle)
                (root / "sequence").write_text("nope\n", encoding="utf-8")
                recovered = scheduler.submit("true", 1)
                self.assertEqual(recovered.seq, 1)
                scheduler.release(recovered)
            finally:
                state.close()

    def test_first_waiter_reaps_an_orphan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                limits = Limits(slots=1, poll_interval=0.01, grace=0.0)
                scheduler = Scheduler(
                    TicketStore(state),
                    limits,
                    sleep=lambda _delay: None,
                )
                child = subprocess.Popen(["sleep", "30"], start_new_session=True)
                found = process.identity(child.pid)
                assert found is not None
                store = TicketStore(state)
                record = {
                    "v": 1,
                    "state": "running",
                    "child": {"pid": found[0], "start": found[1], "boot": found[2]},
                    "reservation": 0,
                    "label": "",
                    "exe": "sleep",
                    "argc": 1,
                }
                with store.coordinator():
                    seq, lock_fd = store.create(record)
                    os.close(lock_fd)
                waiter = scheduler.submit("true", 1)

                def sleep(delay: float) -> None:
                    child.poll()
                    time.sleep(delay)

                scheduler.sleep = sleep
                scheduler.wait(waiter)
                child.wait(timeout=5)
                self.assertIsNotNone(child.poll())
                scheduler.release(waiter)
                self.assertGreaterEqual(seq, 1)
            finally:
                state.close()
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=5)


class SupervisorPhase2Tests(unittest.TestCase):
    def test_timeout_and_cancel_stop_the_group(self) -> None:
        job = supervisor.spawn(["sleep", "5"], dict(os.environ), "token")
        supervisor.release(job)
        result = supervisor.wait(job, 1, timeout=0.2, grace=0.2)
        self.assertEqual(result.outcome, "timeout")
        self.assertEqual(result.exit_code, 124)

        job = supervisor.spawn(["sleep", "5"], dict(os.environ), "token")
        supervisor.release(job)
        result = supervisor.wait(job, 2, grace=0.2, cancelled=lambda: True)
        self.assertEqual(result.outcome, "cancelled")
        self.assertEqual(result.exit_code, 143)

    def test_nested_exec_replaces_the_process(self) -> None:
        completed = subprocess.run(
            [
                sys.executable,
                "-c",
                "from heavylane.execution.supervisor import nested_exec; nested_exec(['true'])",
            ],
            check=False,
        )
        self.assertEqual(completed.returncode, 0)

    def test_group_rule_rejects_a_reused_identity(self) -> None:
        self.assertFalse(process.group_is_ours(os.getpid(), "not-the-start", process.boot_id()))
        self.assertFalse(process.signal_group(os.getpid(), signal.SIGTERM, "nope", "boot"))
        self.assertIsNone(process.identity(2**22))
        ident = process.identity(os.getpid())
        assert ident is not None
        self.assertFalse(process.signal_owner(os.getpid(), "nope", ident[2], signal.SIGTERM))
        self.assertEqual(Identity(ident[0], ident[1], ident[2]).pid, os.getpid())
