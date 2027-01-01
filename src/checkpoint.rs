//! Puntos donde los tests cortan el proceso.
//!
//! El binario normal no hace nada acá. El de prueba se compila con
//! `--features fault-injection` y muere en el punto que diga `HEAVYLANE_FAULT`.

#[cfg(not(feature = "fault-injection"))]
pub fn checkpoint(_name: &str) {}

#[cfg(feature = "fault-injection")]
pub fn checkpoint(name: &str) {
    if std::env::var_os("HEAVYLANE_FAULT").is_some_and(|point| point == name) {
        let _ = crate::system::sys::kill(std::process::id().cast_signed(), crate::system::sys::SIGKILL);
    }
}
