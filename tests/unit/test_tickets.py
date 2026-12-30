"""El flock del ticket sobrevive al reemplazo del JSON."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from heavylane.storage.securefs import StateDir
from heavylane.storage.tickets import TicketStore, _lock_held


class TicketLockTests(unittest.TestCase):
    def test_json_replace_keeps_the_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                store = TicketStore(state)
                with store.coordinator():
                    seq, lock_fd = store.create({"state": "waiting", "reservation": 0})
                    store.update(seq, {"seq": seq, "state": "running", "reservation": 0})
                    self.assertTrue(_lock_held(state.tickets_fd, f"{seq}.lock"))
                store.remove(seq, lock_fd)
            finally:
                state.close()

    def test_unlocked_pair_mismatch_is_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = StateDir(Path(tmp) / "state")
            state.open()
            try:
                (Path(tmp) / "state" / "tickets" / "4.json").write_text("{}\n", encoding="utf-8")
                store = TicketStore(state)
                with store.coordinator():
                    found = store.scan()
                self.assertEqual(found, [])
                self.assertFalse((Path(tmp) / "state" / "tickets" / "4.json").exists())
            finally:
                state.close()
