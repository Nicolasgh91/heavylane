"""Admisión pura: decide a partir de un snapshot."""

from __future__ import annotations

from heavylane.core.model import Admit, JobView, Limits, Snapshot, Wait


def _occupies_slot(job: JobView) -> bool:
    if job.orphan:
        return True
    return job.lock_held and job.state in {"admitted", "running", None}


def decide(
    snapshot: Snapshot,
    job_id: int,
    limits: Limits,
    available: int | None,
) -> Admit | Wait:
    """Admite solo al primer trabajo en espera, si hay lugar."""
    current = next((job for job in snapshot.jobs if job.seq == job_id), None)
    if current is None or not current.lock_held or current.state != "waiting":
        return Wait("not_waiting")

    waiting = [job.seq for job in snapshot.jobs if job.lock_held and job.state == "waiting"]
    if not waiting or min(waiting) != job_id:
        return Wait("not_first")

    occupying = [job for job in snapshot.jobs if _occupies_slot(job)]
    if len(occupying) >= limits.slots:
        return Wait("slots")

    if limits.budget is not None:
        reserved = sum(job.reservation for job in occupying)
        if reserved + current.reservation > limits.budget:
            return Wait("budget")
        if (
            limits.min_available is not None
            and available is not None
            and available < limits.min_available
        ):
            return Wait("memory")

    return Admit(job_id)
