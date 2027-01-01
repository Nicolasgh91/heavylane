//! Lo que pasó, una línea de JSON por evento. Nunca guarda el comando.

use std::fs::File;
use std::io::{self, Write};
use std::os::fd::AsFd;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::core::model::Event;
use crate::encoding::json::{self, Object, Value};
use crate::storage::securefs::{StateDir, open_file, open_lock};
use crate::system::sys;

/// Agrega un evento. Usa su propio candado para no frenar la cola.
pub fn append(state: &StateDir, event: &Event) -> io::Result<()> {
    let mut line = json::write(&Value::Object(encode(event)));
    line.push('\n');
    let guard: File = open_lock(state.root(), "history.lock")?;
    sys::lock(guard.as_fd())?;
    let mut file = open_file(state.root(), "history.jsonl", sys::APPEND)?;
    file.write_all(line.as_bytes())?;
    file.sync_all()
}

fn encode(event: &Event) -> Object {
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    let mut object = Object::from([
        ("v".to_owned(), Value::Int(1)),
        ("at".to_owned(), Value::Float((now.as_secs_f64() * 1000.0).round() / 1000.0)),
        ("event".to_owned(), event.name.into()),
    ]);
    if let Some(seq) = event.seq {
        object.insert("seq".to_owned(), Value::Int(seq.cast_signed()));
    }
    if let Some((key, value)) = &event.detail {
        object.insert((*key).to_owned(), Value::Str(value.clone()));
    }
    object
}
