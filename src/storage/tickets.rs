//! Un ticket por trabajo, en dos archivos (ADR 0013).
//!
//! `<n>.lock` dice si el dueño vive: lo tiene tomado mientras dura el trabajo.
//! `<n>.json` guarda los datos y se reemplaza entero. Todo pasa con el candado
//! del coordinador tomado.

use std::collections::BTreeSet;
use std::fs::File;
use std::io;
use std::os::fd::AsFd;

use crate::checkpoint::checkpoint;
use crate::encoding::json::{self, Object, Value};
use crate::error::{Error, Result};
use crate::storage::securefs::{StateDir, open_file, open_lock, read_file, remove_file, replace_file};
use crate::system::sys;

/// Mientras vive, nadie más toca la cola.
pub struct Coordinator(#[allow(dead_code)] File);

pub struct Ticket {
    pub seq: u64,
    pub lock_held: bool,
    /// `None` si está roto.
    pub record: Option<Object>,
}

pub struct Created {
    pub seq: u64,
    pub lock: File,
    /// El contador estaba perdido, roto o atrasado.
    pub recovered: bool,
}

pub struct TicketStore<'s> {
    state: &'s StateDir,
}

impl<'s> TicketStore<'s> {
    #[must_use]
    pub fn new(state: &'s StateDir) -> Self {
        Self { state }
    }

    pub fn coordinator(&self) -> io::Result<Coordinator> {
        let file = open_lock(self.state.root(), "coordinator.lock")?;
        sys::lock(file.as_fd())?;
        Ok(Coordinator(file))
    }

    pub fn create(&self, _guard: &Coordinator, record: &mut Object) -> Result<Created> {
        let (seq, recovered) = self.next_seq()?;
        let lock = open_lock(self.state.tickets(), &format!("{seq}.lock"))?;
        if !sys::try_lock(lock.as_fd())? {
            return Err(Error::new(format!("ticket {seq} is already taken")));
        }
        record.insert("seq".to_owned(), Value::Int(seq.cast_signed()));
        self.write(seq, record)?;
        replace_file(self.state.root(), "sequence", format!("{seq}\n").as_bytes())?;
        checkpoint("ticket_created");
        Ok(Created { seq, lock, recovered })
    }

    pub fn update(&self, _guard: &Coordinator, seq: u64, record: &Object) -> io::Result<()> {
        self.write(seq, record)?;
        checkpoint("ticket_updated");
        Ok(())
    }

    fn write(&self, seq: u64, record: &Object) -> io::Result<()> {
        let mut text = json::write(&Value::Object(record.clone()));
        text.push('\n');
        replace_file(self.state.tickets(), &format!("{seq}.json"), text.as_bytes())
    }

    pub fn remove(&self, _guard: &Coordinator, seq: u64) -> io::Result<()> {
        remove_file(self.state.tickets(), &format!("{seq}.json"))?;
        remove_file(self.state.tickets(), &format!("{seq}.lock"))
    }

    /// El ticket de un trabajo que sigue vivo, sin mirar los demás.
    #[must_use]
    pub fn read(&self, _guard: &Coordinator, seq: u64) -> Option<Object> {
        let data = read_file(self.state.tickets(), &format!("{seq}.json")).ok()?;
        match json::parse(&data)? {
            Value::Object(record) => Some(record),
            _ => None,
        }
    }

    /// Todos los tickets, por número. De paso limpia lo que dejó un corte.
    pub fn scan(&self, guard: &Coordinator) -> io::Result<Vec<Ticket>> {
        let names: BTreeSet<String> = sys::list_dir(self.state.tickets())?.into_iter().collect();
        for name in names.iter().filter(|name| name.starts_with('.')) {
            // Solo escribe quien tiene el candado, así que este quedó a medias.
            remove_file(self.state.tickets(), name)?;
        }
        let mut found = Vec::new();
        for seq in numbers(&names) {
            if let Some(ticket) = self.scan_one(guard, seq, &names)? {
                found.push(ticket);
            }
        }
        Ok(found)
    }

    /// Busca, del más cercano al más lejano, un ticket anterior con dueño vivo
    /// que cumpla la condición. Casi siempre alcanza con mirar uno.
    pub fn any_before(&self, guard: &Coordinator, seq: u64, matches: impl Fn(&Object) -> bool) -> io::Result<bool> {
        let names = sys::list_dir(self.state.tickets())?.into_iter().collect();
        for previous in numbers(&names).range(..seq).rev() {
            if self.read(guard, *previous).is_some_and(|record| matches(&record))
                && self.is_held(&format!("{previous}.lock"))?
            {
                return Ok(true);
            }
        }
        Ok(false)
    }

    fn scan_one(&self, guard: &Coordinator, seq: u64, names: &BTreeSet<String>) -> io::Result<Option<Ticket>> {
        let (lock_name, json_name) = (format!("{seq}.lock"), format!("{seq}.json"));
        let has_json = names.contains(&json_name);
        let lock_held = names.contains(&lock_name) && self.is_held(&lock_name)?;
        let record = if has_json { self.read(guard, seq) } else { None };
        if lock_held || (record.is_some() && names.contains(&lock_name)) {
            return Ok(Some(Ticket { seq, lock_held, record }));
        }
        if has_json && record.is_none() {
            self.set_aside(&json_name)?;
        }
        self.remove(guard, seq)?;
        Ok(None)
    }

    fn is_held(&self, name: &str) -> io::Result<bool> {
        match open_file(self.state.tickets(), name, sys::READ_WRITE) {
            Ok(file) => Ok(!sys::try_lock(file.as_fd())?),
            Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(false),
            Err(error) => Err(error),
        }
    }

    /// Guarda una copia de un ticket roto sin dueño, para poder mirarlo después.
    fn set_aside(&self, name: &str) -> io::Result<()> {
        match read_file(self.state.tickets(), name) {
            Ok(data) => replace_file(self.state.quarantine(), name, &data),
            Err(_) => Ok(()),
        }
    }

    fn next_seq(&self) -> Result<(u64, bool)> {
        let names = sys::list_dir(self.state.tickets())?.into_iter().collect();
        let highest = numbers(&names).last().copied().unwrap_or(0);
        let stored = match read_file(self.state.root(), "sequence") {
            Ok(data) => std::str::from_utf8(&data).ok().and_then(|text| text.trim().parse::<u64>().ok()),
            Err(error) if error.kind() == io::ErrorKind::NotFound && highest == 0 => Some(0),
            Err(_) => None,
        };
        let recovered = stored.is_none_or(|stored| stored < highest);
        let next = stored.unwrap_or(0).max(highest).checked_add(1).filter(|next| i64::try_from(*next).is_ok());
        // Un contador absurdo está roto: se sigue desde los tickets.
        Ok(next.map_or((highest + 1, true), |next| (next, recovered)))
    }
}

fn numbers(names: &BTreeSet<String>) -> BTreeSet<u64> {
    names
        .iter()
        .filter_map(|name| name.strip_suffix(".lock").or_else(|| name.strip_suffix(".json")))
        .filter(|stem| stem.bytes().all(|byte| byte.is_ascii_digit()))
        .filter_map(|stem| stem.parse().ok())
        .filter(|seq| i64::try_from(*seq).is_ok_and(|seq| seq < i64::MAX))
        .collect()
}
