//! Lanza el comando, lo acompaña y limpia lo que deja.

use std::ffi::OsString;
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::fd::AsFd;
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::path::PathBuf;
use std::process::{Child, Command, ExitStatus};
use std::time::Duration;

use crate::checkpoint::checkpoint;
use crate::core::model::{Identity, Outcome};
use crate::error::{Error, Result};
use crate::execution::bootstrap;
use crate::execution::signals::Signals;
use crate::system::process::{self, Proof, TOKEN_VARIABLE};
use crate::system::sys;

/// Cada cuánto se mira si pidieron cancelar. El aviso normal es una señal: esto
/// es el respaldo.
const CANCEL_CHECK: f64 = 1.0;
/// Cada cuánto se mira si el grupo ya se vació.
const GROUP_CHECK: f64 = 0.05;

pub struct Job {
    child: Child,
    go: Option<File>,
    errors: File,
    pub identity: Identity,
}

/// El mismo programa que está corriendo, aunque lo hayan reemplazado en disco.
fn this_program() -> io::Result<PathBuf> {
    if cfg!(target_os = "linux") { Ok(PathBuf::from("/proc/self/exe")) } else { std::env::current_exe() }
}

/// Crea el proceso. Queda esperando permiso: el comando todavía no corre.
pub fn spawn(command: &[OsString], token: &str) -> Result<Job> {
    let (go_reader, go) = io::pipe()?;
    let (errors, error_writer) = io::pipe()?;
    sys::set_inheritable(go_reader.as_fd(), true)?;
    sys::set_inheritable(error_writer.as_fd(), true)?;
    let number = |fd: &dyn std::os::fd::AsRawFd| fd.as_raw_fd().to_string();
    let child = Command::new(this_program()?)
        .arg0("heavylane")
        .args([bootstrap::COMMAND, &number(&go_reader), &number(&error_writer), "--"])
        .args(command)
        .env(TOKEN_VARIABLE, token)
        .spawn()?;
    let identity = process::identity(child.id().cast_signed())
        .ok_or_else(|| Error::new("child exited before identity was recorded"))?;
    checkpoint("spawned");
    Ok(Job {
        child,
        go: Some(File::from(std::os::fd::OwnedFd::from(go))),
        errors: File::from(std::os::fd::OwnedFd::from(errors)),
        identity,
    })
}

impl Job {
    /// Da permiso y espera a que el comando arranque. Si no pudo, dice cómo terminó.
    pub fn release(&mut self) -> Result<Option<Outcome>> {
        if let Some(mut go) = self.go.take() {
            go.write_all(b"1")?;
        }
        // El extremo del hijo se cierra solo cuando el comando arranca.
        let mut report = String::new();
        self.errors.read_to_string(&mut report)?;
        checkpoint("released");
        if report.is_empty() {
            return Ok(None);
        }
        let status = self.child.wait()?;
        Ok(Some(Outcome::LaunchError { missing: status.code() == Some(127) }))
    }

    /// Lo descarta sin haberlo corrido.
    pub fn abort(mut self) -> Result<()> {
        self.go = None;
        self.child.wait()?;
        Ok(())
    }

    fn signal(&self, signum: i32) {
        process::signal_group(&self.identity, Proof::Parent, signum);
    }

    /// Acompaña al comando hasta el final y no deja nada vivo en su grupo.
    pub fn wait(
        mut self,
        signals: &mut Signals,
        timeout: f64,
        grace: f64,
        cancelled: impl FnMut() -> bool,
    ) -> Result<Outcome> {
        let result = self.follow(signals, timeout, grace, cancelled);
        if result.is_err() {
            // Sin nadie que lo acompañe, el comando no puede seguir.
            self.signal(sys::SIGKILL);
        }
        result
    }

    fn follow(
        &mut self,
        signals: &mut Signals,
        timeout: f64,
        grace: f64,
        mut cancelled: impl FnMut() -> bool,
    ) -> Result<Outcome> {
        let deadline = sys::monotonic() + timeout;
        let mut next_check = sys::monotonic();
        // Por qué se lo corta, y cuándo se deja de pedirlo por las buenas.
        let mut stop: Option<Outcome> = None;
        let mut kill_at: Option<f64> = None;
        let status = loop {
            if let Some(status) = self.child.try_wait()? {
                break status;
            }
            let now = sys::monotonic();
            if let Some(at) = kill_at {
                if now >= at {
                    self.signal(sys::SIGKILL);
                    kill_at = Some(now + grace);
                }
            } else {
                let mut reason = (now >= deadline).then_some(Outcome::Timeout);
                if reason.is_none() && now >= next_check {
                    next_check = now + CANCEL_CHECK;
                    reason = cancelled().then_some(Outcome::Cancelled);
                }
                if let Some(reason) = reason {
                    self.signal(sys::SIGTERM);
                    stop.get_or_insert(reason);
                    kill_at = Some(now + grace);
                }
            }
            let wake = kill_at.unwrap_or(deadline.min(next_check));
            for signum in signals.wait(Duration::from_secs_f64((wake - now).max(0.0)))? {
                self.signal(signum);
                // El primer Ctrl-C lo maneja el comando a su ritmo. Cualquier otro
                // corte, o un segundo Ctrl-C, tiene la gracia como límite.
                if kill_at.is_none() && (signum != sys::SIGINT || stop.is_some()) {
                    kill_at = Some(sys::monotonic() + grace);
                }
                if stop.is_none() {
                    // `cancel` también avisa con una señal: hay que distinguirlo.
                    stop = Some(if cancelled() { Outcome::Cancelled } else { Outcome::Signaled(signum) });
                }
            }
        };
        self.clean(kill_at);
        Ok(stop.unwrap_or_else(|| outcome(status)))
    }

    /// El comando terminó. Si lo cortaron, sus procesos tienen lo que queda de la
    /// gracia para cerrar; si terminó solo, lo que dejó no tiene por qué seguir.
    fn clean(&self, kill_at: Option<f64>) {
        while kill_at.is_some_and(|at| sys::monotonic() < at) {
            if !process::group_is_ours(&self.identity, Proof::Parent) {
                return;
            }
            std::thread::sleep(Duration::from_secs_f64(GROUP_CHECK));
        }
        self.signal(sys::SIGKILL);
    }
}

fn outcome(status: ExitStatus) -> Outcome {
    match (status.signal(), status.code()) {
        (Some(signum), _) => Outcome::Signaled(signum),
        (None, Some(0)) => Outcome::Completed,
        (None, code) => Outcome::Failed(code.and_then(|code| u8::try_from(code).ok()).unwrap_or(1)),
    }
}

/// Dentro de un trabajo que ya tiene su lugar: se reemplaza por el comando, sin
/// volver a la cola. Solo vuelve si no pudo.
#[must_use]
pub fn replace_self(command: &[OsString]) -> Outcome {
    let missing = match command.split_first() {
        Some((program, args)) if sys::restore_default_signals().is_ok() => {
            Command::new(program).args(args).exec().kind() == io::ErrorKind::NotFound
        }
        _ => false,
    };
    Outcome::LaunchError { missing }
}
