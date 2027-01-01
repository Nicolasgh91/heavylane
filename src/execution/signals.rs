//! Las señales que recibe Heavylane, leídas fuera del manejador.

use std::fs::File;
use std::io::Read;
use std::os::fd::AsFd;
use std::time::{Duration, Instant};

use crate::core::scheduler::Sleeper;
use crate::error::Result;
use crate::system::sys;

pub struct Signals(File);

impl Signals {
    /// Desde acá, ninguna señal de corte termina el proceso sin aviso.
    pub fn watch() -> Result<Self> {
        Ok(Self(File::from(sys::watch_signals()?)))
    }

    /// Duerme hasta que llegue una señal o termine un hijo. Devuelve los pedidos
    /// de corte, en orden: el fin de un hijo solo despierta.
    pub fn wait(&mut self, time: Duration) -> Result<Vec<i32>> {
        sys::wait_readable(self.0.as_fd(), time)?;
        let mut bytes = [0; 64];
        let count = self.0.read(&mut bytes).unwrap_or(0);
        Ok(bytes[..count]
            .iter()
            .map(|byte| i32::from(*byte))
            .filter(|signum| [sys::SIGINT, sys::SIGTERM, sys::SIGHUP].contains(signum))
            .collect())
    }
}

impl Sleeper for Signals {
    /// Acá el fin de un hijo no despierta. En macOS, mirar la cola lanza `ps`: si
    /// su final acortara la espera, se volvería a mirar sin parar.
    fn sleep(&mut self, time: Duration) -> Result<Option<i32>> {
        let end = Instant::now() + time;
        loop {
            let left = end.saturating_duration_since(Instant::now());
            if let Some(signum) = self.wait(left)?.first() {
                return Ok(Some(*signum));
            }
            if left.is_zero() {
                return Ok(None);
            }
        }
    }
}
