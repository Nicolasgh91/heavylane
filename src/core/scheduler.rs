//! La única puerta a la cola.

use std::fs::File;
use std::time::Duration;

use crate::checkpoint::checkpoint;
use crate::core::admission::decide;
use crate::core::model::{Decision, Event, Identity, JobView, Limits, Outcome, State};
use crate::encoding::json::{Object, Value};
use crate::encoding::sha256;
use crate::error::{Error, Result};
use crate::storage::securefs::random_hex;
use crate::storage::tickets::{Coordinator, TicketStore};
use crate::system::process::{self, Proof};
use crate::system::{memory, sys};

/// El lugar de un trabajo en la cola. Su candado vive lo que viva esto.
pub struct Handle {
    pub seq: u64,
    pub token: String,
    record: Object,
    #[allow(dead_code)]
    lock: File,
}

/// Lo que un trabajo cuenta de sí mismo. El comando no: solo su nombre.
pub struct Request<'a> {
    pub exe: &'a str,
    pub argc: usize,
    pub label: &'a str,
    pub reservation: i64,
}

/// Cómo duerme quien espera. Devuelve la señal que lo despertó, si hubo.
pub trait Sleeper {
    fn sleep(&mut self, time: Duration) -> Result<Option<i32>>;
}

pub struct Scheduler<'s> {
    store: TicketStore<'s>,
    limits: Limits,
    emit: &'s dyn Fn(Event),
}

impl<'s> Scheduler<'s> {
    #[must_use]
    pub fn new(store: TicketStore<'s>, limits: Limits, emit: &'s dyn Fn(Event)) -> Self {
        Self { store, limits, emit }
    }

    pub fn submit(&self, request: &Request<'_>) -> Result<Handle> {
        if self.limits.budget.is_some_and(|budget| request.reservation > budget) {
            (self.emit)(Event { name: "command_rejected", seq: None, detail: Some(("reason", "reservation".into())) });
            return Err(Error::new("reservation exceeds budget"));
        }
        let owner = process::identity(std::process::id().cast_signed())
            .ok_or_else(|| Error::new("cannot read owner identity"))?;
        let token = random_hex(16)?;
        let mut record = Object::from([
            ("v".to_owned(), Value::Int(1)),
            ("job_id".to_owned(), Value::Str(sha256::hex(token.as_bytes()))),
            ("state".to_owned(), State::Waiting.name().into()),
            ("owner".to_owned(), encode_identity(&owner)),
            ("child".to_owned(), Value::Null),
            ("reservation".to_owned(), Value::Int(request.reservation)),
            ("label".to_owned(), request.label.into()),
            ("exe".to_owned(), request.exe.into()),
            ("argc".to_owned(), Value::Int(i64::try_from(request.argc).unwrap_or(i64::MAX))),
            ("cancel_requested".to_owned(), Value::Bool(false)),
            ("term_sent_at".to_owned(), Value::Null),
        ]);
        let guard = self.store.coordinator()?;
        let created = self.store.create(&guard, &mut record)?;
        drop(guard);
        let seq = created.seq;
        if created.recovered {
            (self.emit)(Event::new("lock_recovered", seq));
        }
        (self.emit)(Event::new("job_submitted", seq).with("label", request.label));
        (self.emit)(Event::new("ticket_acquired", seq));
        Ok(Handle { seq, token, record, lock: created.lock })
    }

    /// Espera el turno. Devuelve `None` si entró, o cómo terminó la espera.
    pub fn wait(
        &self,
        handle: &mut Handle,
        max_wait: Option<f64>,
        sleeper: &mut dyn Sleeper,
    ) -> Result<Option<Outcome>> {
        let started = sys::monotonic();
        let mut last_reason = "";
        let mut signal = sleeper.sleep(Duration::ZERO)?;
        loop {
            let guard = self.store.coordinator()?;
            // Quien tiene a otro adelante no revisa la cola entera: con muchos
            // esperando, eso solo ocuparía la máquina que se quiere cuidar.
            let first =
                !self.store.any_before(&guard, handle.seq, |record| state_of(record) == Some(State::Waiting))?;
            let jobs = if first {
                let (jobs, records) = self.observe(&guard, Some(handle))?;
                self.reap(&guard, handle.seq, &jobs, records)?;
                jobs
            } else {
                self.keep_alive(&guard, handle)?;
                Vec::new()
            };
            if cancel_requested(&handle.record) {
                return Ok(Some(Outcome::Cancelled));
            }
            if let Some(signum) = signal {
                return Ok(Some(Outcome::Signaled(signum)));
            }
            if max_wait.is_some_and(|limit| sys::monotonic() - started >= limit) {
                return Ok(Some(Outcome::Abandoned));
            }
            let decision = if first {
                decide(&jobs, handle.seq, &self.limits, memory::available())
            } else {
                Decision::Wait("not_first")
            };
            let reason = match decision {
                Decision::Admit => {
                    handle.record.insert("state".to_owned(), State::Admitted.name().into());
                    self.store.update(&guard, handle.seq, &handle.record)?;
                    drop(guard);
                    (self.emit)(Event::new("job_admitted", handle.seq));
                    checkpoint("admitted");
                    return Ok(None);
                }
                Decision::Wait(reason) => reason,
            };
            // Nadie duerme con el candado tomado.
            drop(guard);
            if reason != last_reason {
                (self.emit)(Event::new("job_waiting", handle.seq).with("reason", reason));
                last_reason = reason;
            }
            let nap = self.limits.poll_interval * (1.0 + jitter()?);
            signal = sleeper.sleep(Duration::from_secs_f64(nap))?;
        }
    }

    /// Anota el proceso del trabajo. Devuelve si lo cancelaron mientras tanto.
    pub fn attach(&self, handle: &mut Handle, child: &Identity) -> Result<bool> {
        let guard = self.store.coordinator()?;
        self.refresh(&guard, handle);
        handle.record.insert("state".to_owned(), State::Running.name().into());
        handle.record.insert("child".to_owned(), encode_identity(child));
        self.store.update(&guard, handle.seq, &handle.record)?;
        drop(guard);
        (self.emit)(Event::new("job_started", handle.seq));
        Ok(cancel_requested(&handle.record))
    }

    /// Deja el lugar libre.
    pub fn release(&self, handle: Handle) -> Result<()> {
        let guard = self.store.coordinator()?;
        self.store.remove(&guard, handle.seq)?;
        Ok(())
    }

    /// Pide que un trabajo termine. Devuelve `false` si no hay ninguno vivo con ese número.
    pub fn cancel(&self, seq: u64) -> Result<bool> {
        let guard = self.store.coordinator()?;
        let (jobs, mut records) = self.observe(&guard, None)?;
        let Some(index) = jobs.iter().position(|job| job.seq == seq) else {
            return Ok(false);
        };
        let Some(record) = records[index].as_mut() else {
            return Err(Error::new(format!("ticket {seq} cannot be read; try again")));
        };
        record.insert("cancel_requested".to_owned(), Value::Bool(true));
        self.store.update(&guard, seq, record)?;
        drop(guard);
        (self.emit)(Event::new("cancel_requested", seq));
        let target = if jobs[index].orphan { "child" } else { "owner" };
        if let Some(identity) = decode_identity(record.get(target)) {
            if jobs[index].orphan {
                process::signal_group(&identity, Proof::Token(job_id(record)), sys::SIGTERM);
            } else {
                process::signal_owner(&identity, sys::SIGTERM);
            }
        }
        Ok(true)
    }

    /// Si el token es de un trabajo con dueño vivo.
    pub fn token_is_live(&self, token: &str) -> Result<bool> {
        let hash = sha256::hex(token.as_bytes());
        let guard = self.store.coordinator()?;
        let tickets = self.store.scan(&guard)?;
        Ok(tickets
            .iter()
            .any(|ticket| ticket.lock_held && ticket.record.as_ref().is_some_and(|record| job_id(record) == hash)))
    }

    pub fn is_cancelled(&self, handle: &mut Handle) -> Result<bool> {
        let guard = self.store.coordinator()?;
        self.keep_alive(&guard, handle)?;
        Ok(cancel_requested(&handle.record))
    }

    pub fn snapshot(&self) -> Result<Vec<JobView>> {
        let guard = self.store.coordinator()?;
        Ok(self.observe(&guard, None)?.0)
    }

    /// Lo único que otros cambian en un ticket ajeno es el pedido de cancelar.
    fn refresh(&self, guard: &Coordinator, handle: &mut Handle) {
        if self.store.read(guard, handle.seq).is_some_and(|record| cancel_requested(&record)) {
            handle.record.insert("cancel_requested".to_owned(), Value::Bool(true));
        }
    }

    /// Cuida el ticket propio: lo repara si está roto y mira si lo cancelaron.
    fn keep_alive(&self, guard: &Coordinator, handle: &mut Handle) -> Result<()> {
        match self.store.read(guard, handle.seq).filter(|record| state_of(record).is_some()) {
            Some(record) if cancel_requested(&record) => {
                handle.record.insert("cancel_requested".to_owned(), Value::Bool(true));
            }
            Some(_) => {}
            None => self.store.update(guard, handle.seq, &handle.record)?,
        }
        Ok(())
    }

    /// Mira la cola. Borra los tickets sin dueño ni proceso y, si `mine` está
    /// roto, lo vuelve a escribir: así nadie traba la cola por un archivo dañado.
    #[allow(clippy::type_complexity)]
    fn observe(
        &self,
        guard: &Coordinator,
        mut mine: Option<&mut Handle>,
    ) -> Result<(Vec<JobView>, Vec<Option<Object>>)> {
        let boot = process::boot_id()?;
        let (mut jobs, mut records) = (Vec::new(), Vec::new());
        let mut seen = false;
        for mut ticket in self.store.scan(guard)? {
            if let Some(handle) = mine.as_deref_mut().filter(|handle| handle.seq == ticket.seq) {
                seen = true;
                if ticket.record.as_ref().and_then(state_of).is_none() {
                    self.store.update(guard, handle.seq, &handle.record)?;
                    ticket.record = Some(handle.record.clone());
                } else if ticket.record.as_ref().is_some_and(cancel_requested) {
                    handle.record.insert("cancel_requested".to_owned(), Value::Bool(true));
                }
            }
            let job = view(ticket.seq, ticket.lock_held, ticket.record.as_ref(), &boot);
            if !job.lock_held && !job.orphan {
                self.store.remove(guard, job.seq)?;
                if ticket.record.as_ref().is_some_and(|record| term_sent_at(record).is_some()) {
                    (self.emit)(Event::new("job_terminated", job.seq));
                }
                continue;
            }
            jobs.push(job);
            records.push(ticket.record);
        }
        if mine.is_some() && !seen {
            return Err(Error::new("the ticket is gone: someone removed it from the state dir"));
        }
        Ok((jobs, records))
    }

    /// El primero de la cola limpia los trabajos que perdieron a su dueño:
    /// primero TERM y, si pasa la gracia, KILL.
    fn reap(&self, guard: &Coordinator, me: u64, jobs: &[JobView], records: Vec<Option<Object>>) -> Result<()> {
        let first =
            jobs.iter().filter(|job| job.lock_held && job.state == Some(State::Waiting)).map(|job| job.seq).min();
        if first != Some(me) {
            return Ok(());
        }
        let now = sys::monotonic();
        for (job, record) in jobs.iter().zip(records) {
            let Some(mut record) = record.filter(|_| job.orphan) else {
                continue;
            };
            let Some(child) = decode_identity(record.get("child")) else {
                continue;
            };
            match term_sent_at(&record) {
                None => {
                    process::signal_group(&child, Proof::Token(job_id(&record)), sys::SIGTERM);
                    record.insert("term_sent_at".to_owned(), Value::Float(now));
                    self.store.update(guard, job.seq, &record)?;
                    (self.emit)(Event::new("job_orphaned", job.seq));
                    (self.emit)(Event::new("termination_requested", job.seq));
                }
                Some(sent) if now - sent >= self.limits.grace => {
                    process::signal_group(&child, Proof::Token(job_id(&record)), sys::SIGKILL);
                }
                Some(_) => {}
            }
        }
        Ok(())
    }
}

/// Un número entre 0 y 1, para que dos que esperan no pregunten siempre juntos.
fn jitter() -> Result<f64> {
    let random = u32::from_str_radix(&random_hex(4)?, 16).unwrap_or(0);
    Ok(f64::from(random) / f64::from(u32::MAX))
}

fn encode_identity(identity: &Identity) -> Value {
    Value::Object(Object::from([
        ("pid".to_owned(), Value::Int(identity.pid.into())),
        ("start".to_owned(), identity.start_time.as_str().into()),
        ("boot".to_owned(), identity.boot_id.as_str().into()),
    ]))
}

fn decode_identity(value: Option<&Value>) -> Option<Identity> {
    let object = value?.as_object()?;
    Some(Identity {
        pid: i32::try_from(object.get("pid")?.as_int()?).ok()?,
        start_time: object.get("start")?.as_str()?.to_owned(),
        boot_id: object.get("boot")?.as_str()?.to_owned(),
    })
}

fn state_of(record: &Object) -> Option<State> {
    State::parse(record.get("state")?.as_str()?)
}

fn job_id(record: &Object) -> &str {
    record.get("job_id").and_then(Value::as_str).unwrap_or("")
}

fn cancel_requested(record: &Object) -> bool {
    record.get("cancel_requested") == Some(&Value::Bool(true))
}

fn term_sent_at(record: &Object) -> Option<f64> {
    record.get("term_sent_at")?.as_float()
}

fn view(seq: u64, lock_held: bool, record: Option<&Object>, boot: &str) -> JobView {
    let empty = Object::new();
    let record = record.unwrap_or(&empty);
    let state = state_of(record);
    let started = matches!(state, Some(State::Admitted | State::Running));
    let orphan = !lock_held
        && started
        && decode_identity(record.get("child"))
            .is_some_and(|child| child.boot_id == boot && process::group_is_ours(&child, Proof::Token(job_id(record))));
    let text = |key: &str| record.get(key).and_then(Value::as_str).unwrap_or("").to_owned();
    let number = |key: &str| record.get(key).and_then(Value::as_int).unwrap_or(0);
    JobView {
        seq,
        state,
        lock_held,
        reservation: number("reservation"),
        orphan,
        label: text("label"),
        exe: text("exe"),
        argc: number("argc"),
    }
}
