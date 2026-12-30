"""Enumeración de snapshots chicos contra decide()."""

from __future__ import annotations

import itertools
import unittest

from heavylane.core.admission import decide
from heavylane.core.model import Admit, JobView, Limits, Snapshot

_STATES = ("waiting", "admitted", "running", None)


def _occupies(job: JobView) -> bool:
    if job.orphan:
        return True
    return job.lock_held and job.state in {"admitted", "running", None}


class AdmissionEnumeration(unittest.TestCase):
    def test_admit_only_first_waiter_and_never_over_slots(self) -> None:
        limits_by_slots = {slots: Limits(slots=slots, poll_interval=0.2) for slots in (1, 2)}
        choices = list(itertools.product(_STATES, (False, True), (False, True)))
        for slots, limits in limits_by_slots.items():
            for combo in itertools.product(choices, repeat=3):
                jobs = []
                for index, (state, held, orphan) in enumerate(combo, start=1):
                    jobs.append(
                        JobView(
                            seq=index,
                            state=state,
                            lock_held=held,
                            reservation=0,
                            orphan=orphan and not held,
                        )
                    )
                snapshot = Snapshot(tuple(jobs))
                occupying = sum(1 for job in jobs if _occupies(job))
                waiting = [job.seq for job in jobs if job.lock_held and job.state == "waiting"]
                first = min(waiting) if waiting else None
                for job in jobs:
                    decision = decide(snapshot, job.seq, limits, None)
                    if isinstance(decision, Admit):
                        self.assertEqual(job.seq, first)
                        self.assertLess(occupying, slots)
                        self.assertTrue(job.lock_held)
                        self.assertEqual(job.state, "waiting")

    def test_later_waiter_does_not_pass_an_earlier_one(self) -> None:
        snapshot = Snapshot(
            (
                JobView(1, "waiting", True, 0, False),
                JobView(2, "waiting", True, 0, False),
            )
        )
        limits = Limits(slots=1, poll_interval=0.2)
        self.assertIsInstance(decide(snapshot, 2, limits, None).reason, str)
        self.assertEqual(decide(snapshot, 1, limits, None), Admit(1))
