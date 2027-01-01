"""Ramas de admisión, almacenamiento y scheduler que el camino feliz no toca."""

from __future__ import annotations

import os
import signal
import tempfile
import unittest
from pathlib import Path

from heavylane.core.admission import decide
from heavylane.core.model import Admit, Identity, JobView, Limits, Snapshot, Wait
from heavylane.core.scheduler import Scheduler
from heavylane.storage.securefs import (
    SecurefsError,
    StateDir,
    read_file,
    replace_file,
    unlink,
)
from heavylane.storage.tickets import TicketStore


class AdmissionBranches(unittest.TestCase):
    def test_budget_and_memory_can_wait(self) -> None:
        snapshot = Snapshot((JobView(1, "waiting", True, 8, False),))
        limits = Limits(slots=1, poll_interval=0.2, budget=4, min_available=10)
        self.assertEqual(decide(snapshot, 1, limits, 100), Wait("budget"))
        limits = Limits(slots=1, poll_interval=0.2, budget=16, min_available=10)
        self.assertEqual(decide(snapshot, 1, limits, 3), Wait("memory"))
        self.assertEqual(decide(snapshot, 1, limits, 10), Admit(1))
        self.assertEqual(decide(snapshot, 1, limits, None), Admit(1))

    def test_missing_job_waits(self) -> None:
        snapshot = Snapshot(())
        limits = Limits(slots=1, poll_interval=0.2)
        self.assertEqual(decide(snapshot, 1, limits, None), Wait("not_waiting"))


class StorageBranches(unittest.TestCase):
    def test_symlink_and_wrong_mode_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "real"
            target.mkdir(mode=0o700)
            link = Path(tmp) / "link"
            link.symlink_to(target)
            with self.assertRaises(SecurefsError):
                StateDir(link).open()
            loose = Path(tmp) / "loose"
            loose.mkdir(mode=0o755)
            os.chmod(loose, 0o755)
            with self.assertRaises(SecurefsError):
                StateDir(loose).open()

    def test_context_manager_and_missing_unlink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, StateDir(Path(tmp) / "state") as state:
            unlink(state.fd, "absent")
            replace_file(state.fd, "note", b"ok\n")
            self.assertEqual(read_file(state.fd, "note"), b"ok\n")

    def test_oversize_write_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                with self.assertRaises(SecurefsError):
                    replace_file(state.fd, "big", b"x" * (64 * 1024 + 1))
            finally:
                state.close()

    def test_unreadable_json_goes_to_quarantine_and_bad_sequence_recovers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "state"
            state = StateDir(root)
            state.open()
            try:
                store = TicketStore(state)
                with store.coordinator():
                    seq, lock_fd = store.create({"state": "waiting", "reservation": 0})
                store.remove(seq, lock_fd)
                (root / "tickets" / "3.lock").write_text("", encoding="utf-8")
                (root / "tickets" / "3.json").write_text("nope\n", encoding="utf-8")
                os.chmod(root / "tickets" / "3.lock", 0o600)
                os.chmod(root / "tickets" / "3.json", 0o600)
                (root / "sequence").write_text("nope\n", encoding="utf-8")
                os.chmod(root / "sequence", 0o600)
                with store.coordinator():
                    store.scan()
                    nxt, fd = store.create({"state": "waiting", "reservation": 0})
                self.assertTrue(store.sequence_recovered)
                self.assertEqual(nxt, 1)
                self.assertTrue((root / "quarantine" / "3.json").exists())
                store.remove(nxt, fd)
            finally:
                state.close()


class SchedulerBranches(unittest.TestCase):
    def test_submit_wait_snapshot_cancel_and_release(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                limits = Limits(slots=1, poll_interval=0.01)
                scheduler = Scheduler(TicketStore(state), limits, sleep=lambda _delay: None)
                handle = scheduler.submit("true", 1, label="t")
                scheduler.wait(handle)
                scheduler.attach(handle, Identity(os.getpid(), "start", "boot"))
                snap = scheduler.snapshot()
                self.assertEqual(snap.jobs[0].state, "running")
                previous = signal.signal(signal.SIGTERM, signal.SIG_IGN)
                try:
                    scheduler.cancel(handle.seq)
                    scheduler.cancel(999)
                finally:
                    signal.signal(signal.SIGTERM, previous)
                scheduler.release(handle)
                self.assertEqual(scheduler.snapshot().jobs, ())
            finally:
                state.close()

    def test_dead_waiter_ticket_is_removed_on_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                store = TicketStore(state)
                scheduler = Scheduler(store, Limits(slots=1, poll_interval=0.01))
                handle = scheduler.submit("true", 1)
                os.close(handle.lock_fd)
                handle.lock_fd = -1
                self.assertEqual(scheduler.snapshot().jobs, ())
            finally:
                state.close()

    def test_second_waiter_polls_until_the_slot_frees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                limits = Limits(slots=1, poll_interval=0.01)
                scheduler = Scheduler(TicketStore(state), limits)
                first = scheduler.submit("true", 1)
                scheduler.wait(first)
                second = scheduler.submit("true", 1)
                polls = {"n": 0}

                def sleep(_delay: float) -> None:
                    polls["n"] += 1
                    if polls["n"] == 1:
                        scheduler.release(first)

                scheduler.sleep = sleep
                scheduler.wait(second)
                self.assertGreaterEqual(polls["n"], 1)
                scheduler.release(second)
            finally:
                state.close()

    def test_reservation_over_budget_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                limits = Limits(slots=1, poll_interval=0.01, budget=1)
                scheduler = Scheduler(TicketStore(state), limits)
                with self.assertRaises(ValueError):
                    scheduler.submit("true", 1, reservation=2)
            finally:
                state.close()
