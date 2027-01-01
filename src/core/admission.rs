//! Quién entra. Función pura: no lee ni escribe nada.

use crate::core::model::{Decision, JobView, Limits, State};

fn occupies_slot(job: &JobView) -> bool {
    job.orphan || (job.lock_held && job.state != Some(State::Waiting))
}

fn is_waiting(job: &JobView) -> bool {
    job.lock_held && job.state == Some(State::Waiting)
}

/// Solo entra el primero de los que esperan, y si hay lugar.
#[must_use]
pub fn decide(jobs: &[JobView], seq: u64, limits: &Limits, available: Option<i64>) -> Decision {
    let Some(current) = jobs.iter().find(|job| job.seq == seq).filter(|job| is_waiting(job)) else {
        return Decision::Wait("not_waiting");
    };
    if jobs.iter().any(|job| is_waiting(job) && job.seq < seq) {
        return Decision::Wait("not_first");
    }
    if jobs.iter().filter(|job| occupies_slot(job)).count() >= limits.slots {
        return Decision::Wait("slots");
    }
    if let Some(budget) = limits.budget {
        let reserved: i64 = jobs.iter().filter(|job| occupies_slot(job)).map(|job| job.reservation).sum();
        if reserved.saturating_add(current.reservation) > budget {
            return Decision::Wait("budget");
        }
        if matches!((limits.min_available, available), (Some(minimum), Some(free)) if free < minimum) {
            return Decision::Wait("memory");
        }
    }
    Decision::Admit
}

#[cfg(test)]
mod tests {
    use super::{decide, is_waiting, occupies_slot};
    use crate::core::model::{Decision, JobView, Limits, State};

    fn limits(slots: usize) -> Limits {
        Limits { slots, poll_interval: 0.1, budget: None, min_available: None, timeout: 1.0, grace: 1.0 }
    }

    fn job(seq: u64, state: Option<State>, lock_held: bool, orphan: bool) -> JobView {
        JobView {
            seq,
            state,
            lock_held,
            orphan: orphan && !lock_held,
            reservation: 0,
            label: String::new(),
            exe: String::new(),
            argc: 0,
        }
    }

    /// INV-01 e INV-02 contra todas las colas de hasta cinco trabajos.
    #[test]
    fn every_small_queue_respects_slots_and_order() {
        let states = [None, Some(State::Waiting), Some(State::Admitted), Some(State::Running)];
        let kinds: Vec<_> = states
            .iter()
            .flat_map(|state| {
                [(true, false), (false, false), (false, true)].map(|(held, orphan)| (*state, held, orphan))
            })
            .collect();
        let mut queues = 0;
        for size in 1..=5u32 {
            for mut code in 0..kinds.len().pow(size) {
                let jobs: Vec<_> = (1..=u64::from(size))
                    .map(|seq| {
                        let (state, held, orphan) = kinds[code % kinds.len()];
                        code /= kinds.len();
                        job(seq, state, held, orphan)
                    })
                    .collect();
                let busy = jobs.iter().filter(|job| occupies_slot(job)).count();
                let first = jobs.iter().filter(|job| is_waiting(job)).map(|job| job.seq).min();
                for slots in 1..=3 {
                    for seq in 1..=u64::from(size) {
                        let admitted = decide(&jobs, seq, &limits(slots), None) == Decision::Admit;
                        assert_eq!(admitted, busy < slots && first == Some(seq), "{jobs:?} {seq} {slots}");
                    }
                }
                queues += 1;
            }
        }
        assert_eq!(queues, 12 + 144 + 1728 + 20736 + 248_832);
    }

    #[test]
    fn budget_counts_who_is_inside() {
        let mut inside = job(1, Some(State::Running), true, false);
        inside.reservation = 6;
        let mut waiting = job(2, Some(State::Waiting), true, false);
        waiting.reservation = 5;
        let mut limits = Limits { budget: Some(10), min_available: Some(100), ..limits(2) };
        let jobs = [inside, waiting];
        assert_eq!(decide(&jobs, 2, &limits, None), Decision::Wait("budget"));
        limits.budget = Some(11);
        assert_eq!(decide(&jobs, 2, &limits, Some(99)), Decision::Wait("memory"));
        assert_eq!(decide(&jobs, 2, &limits, Some(100)), Decision::Admit);
        assert_eq!(decide(&jobs, 2, &limits, None), Decision::Admit);
    }

    #[test]
    fn a_job_that_is_not_there_waits() {
        assert_eq!(decide(&[], 1, &limits(1), None), Decision::Wait("not_waiting"));
    }
}
