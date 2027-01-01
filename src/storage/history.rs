//! Lo que pasó, una línea de JSON por evento. Nunca guarda el comando.

use std::fs::File;
use std::io::{self, Write};
use std::os::fd::AsFd;
use std::time::{SystemTime, UNIX_EPOCH};

use crate::core::model::Event;
use crate::encoding::json::{self, Object, Value};
use crate::storage::securefs::{StateDir, open_file, open_lock};
use crate::system::sys;

const CURRENT: &str = "history.jsonl";
/// Lo anterior al último recorte. Entre los dos archivos nunca pasan de 20 MB.
const PREVIOUS: &str = "history.1.jsonl";
const MAX_BYTES: u64 = 10_000_000;

/// Agrega un evento. Usa su propio candado para no frenar la cola.
pub fn append(state: &StateDir, event: &Event) -> io::Result<()> {
    append_at(state, event, SystemTime::now())
}

fn append_at(state: &StateDir, event: &Event, now: SystemTime) -> io::Result<()> {
    let mut line = json::write(&Value::Object(encode(event, now)));
    line.push('\n');
    let guard: File = open_lock(state.root(), "history.lock")?;
    sys::lock(guard.as_fd())?;
    let mut file = open_file(state.root(), CURRENT, sys::APPEND)?;
    if file.metadata()?.len() + line.len() as u64 > MAX_BYTES {
        sys::rename_at(state.root(), CURRENT, PREVIOUS)?;
        file = open_file(state.root(), CURRENT, sys::APPEND)?;
    }
    file.write_all(line.as_bytes())?;
    file.sync_all()
}

fn encode(event: &Event, now: SystemTime) -> Object {
    let now = now.duration_since(UNIX_EPOCH).unwrap_or_default();
    let mut object = Object::from([
        ("v".to_owned(), Value::Int(1)),
        ("at".to_owned(), Value::Float((now.as_secs_f64() * 1000.0).round() / 1000.0)),
        ("event".to_owned(), event.name.into()),
    ]);
    if let Some(seq) = event.seq {
        object.insert("seq".to_owned(), Value::Int(seq.cast_signed()));
    }
    for (key, value) in &event.details {
        object.insert((*key).to_owned(), Value::Str(value.clone()));
    }
    object
}

#[cfg(test)]
mod tests {
    use super::{CURRENT, MAX_BYTES, PREVIOUS, append_at};
    use crate::core::model::Event;
    use crate::storage::securefs::{StateDir, random_hex};
    use std::fs::{self, File};
    use std::io;
    use std::time::{Duration, UNIX_EPOCH};

    #[test]
    fn the_oldest_half_goes_away_and_nothing_else() {
        let path = std::env::temp_dir().join(format!("heavylane-history-{}", random_hex(8).expect("azar")));
        let state = StateDir::open(&path).expect("carpeta");
        let size = |name: &str| fs::metadata(path.join(name)).map_or(0, |info| info.len());
        // La hora va fija: el largo de la línea depende de sus decimales.
        let append = |name| -> io::Result<()> {
            append_at(&state, &Event::new(name, 1), UNIX_EPOCH + Duration::from_millis(1_800_000_000_120))
        };
        append("uno").expect("agrega");
        let line = size(CURRENT);
        assert!(line > 0 && size(PREVIOUS) == 0);

        for round in 0..2 {
            // Un archivo casi lleno: entra justo uno más.
            let file = File::options().write(true).open(path.join(CURRENT)).expect("abre");
            file.set_len(MAX_BYTES - line).expect("agranda");
            append("uno").expect("entra");
            assert_eq!(size(CURRENT), MAX_BYTES, "{round}");
            append("dos").expect("recorta");
            assert_eq!((size(PREVIOUS), size(CURRENT)), (MAX_BYTES, line), "{round}");
            let text = fs::read_to_string(path.join(CURRENT)).expect("lee");
            assert!(text.contains("\"dos\""), "{text}");
        }
        fs::remove_dir_all(&path).expect("borra");
    }
}
