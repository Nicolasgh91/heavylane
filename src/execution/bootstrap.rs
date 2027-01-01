//! Arranque en dos tiempos, del lado del hijo (ADR 0004).
//!
//! Espera a que el padre anote quién es y recién ahí se convierte en el comando.
//! Si el padre muere antes, no corre nada.

use std::ffi::OsString;
use std::fs::File;
use std::io::{Read, Write};
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::process::CommandExt;
use std::process::Command;

use crate::system::sys;

/// El nombre con que Heavylane se llama a sí mismo. No es para usar a mano.
pub const COMMAND: &str = "__bootstrap";

const INTERNAL_ERROR: u8 = 125;

/// Recibe `<permiso> <errores> -- comando…`. Si todo sale bien, no vuelve.
#[must_use]
pub fn main(args: &[OsString]) -> u8 {
    let [go, errors, separator, program, rest @ ..] = args else {
        return INTERNAL_ERROR;
    };
    let (Some(go), Some(errors)) = (adopt(go), adopt(errors)) else {
        return INTERNAL_ERROR;
    };
    if separator != "--" || sys::new_session().is_err() || sys::set_inheritable(errors.as_fd(), false).is_err() {
        return INTERNAL_ERROR;
    }
    let mut permission = [0];
    if File::from(go).read_exact(&mut permission).is_err() || sys::restore_default_signals().is_err() {
        return INTERNAL_ERROR;
    }
    let error = Command::new(program).args(rest).exec();
    let code = error.raw_os_error().unwrap_or(0);
    let _ = File::from(errors).write_all(code.to_string().as_bytes());
    if error.kind() == std::io::ErrorKind::NotFound { 127 } else { 126 }
}

fn adopt(text: &OsString) -> Option<OwnedFd> {
    sys::adopt_fd(text.to_str()?.parse().ok()?).ok()
}
