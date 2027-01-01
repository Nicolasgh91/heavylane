//! Puntos donde los tests cortan o frenan el proceso.
//!
//! El binario normal no hace nada acá. El de prueba se compila con
//! `--features fault-injection`: muere en el punto que diga `HEAVYLANE_FAULT` y
//! se congela en el que diga `HEAVYLANE_PAUSE`, hasta que le llegue SIGCONT.

#[cfg(not(feature = "fault-injection"))]
pub fn checkpoint(_name: &str) {}

#[cfg(feature = "fault-injection")]
pub fn checkpoint(name: &str) {
    use crate::system::sys;
    for (variable, signum) in [("HEAVYLANE_PAUSE", sys::SIGSTOP), ("HEAVYLANE_FAULT", sys::SIGKILL)] {
        if std::env::var_os(variable).is_some_and(|point| point == name) {
            let _ = sys::kill(std::process::id().cast_signed(), signum);
        }
    }
}
