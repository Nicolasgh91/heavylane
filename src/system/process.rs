//! Identidad de un proceso y señales a su grupo.
//!
//! Un pid solo no alcanza: se reutiliza. La identidad es `(pid, inicio, boot)` y
//! se comprueba antes de cada señal (ADR 0003).

use std::io;
use std::sync::OnceLock;

use crate::core::model::Identity;
use crate::system::sys;

/// El entorno del comando lleva acá el token de su trabajo.
pub const TOKEN_VARIABLE: &str = "HEAVYLANE_JOB_ID";

/// Con qué se demuestra que un grupo sin líder es del trabajo.
#[derive(Debug, Clone, Copy)]
pub enum Proof<'a> {
    /// Lo lanzó este mismo proceso, que recién lo vio terminar.
    Parent,
    /// La huella del token, que algún miembro del grupo tiene que llevar.
    Token(&'a str),
}

/// Qué arranque de la máquina es este. No cambia mientras el proceso viva.
pub fn boot_id() -> io::Result<String> {
    static BOOT_ID: OnceLock<String> = OnceLock::new();
    if let Some(found) = BOOT_ID.get() {
        return Ok(found.clone());
    }
    let found = read_boot_id()?;
    Ok(BOOT_ID.get_or_init(|| found).clone())
}

#[cfg(target_os = "linux")]
fn read_boot_id() -> io::Result<String> {
    Ok(std::fs::read_to_string("/proc/sys/kernel/random/boot_id")?.trim().to_owned())
}

#[cfg(not(target_os = "linux"))]
fn read_boot_id() -> io::Result<String> {
    Ok(output("/usr/sbin/sysctl", &["-n", "kern.boottime"])?.trim().to_owned())
}

#[cfg(not(target_os = "linux"))]
fn output(program: &str, args: &[&str]) -> io::Result<String> {
    let out = std::process::Command::new(program).args(args).output()?;
    Ok(String::from_utf8_lossy(&out.stdout).into_owned())
}

/// Los campos de `/proc/<pid>/stat` que siguen al nombre, que puede traer de todo.
#[cfg(target_os = "linux")]
fn stat_fields(pid: i32) -> Option<Vec<String>> {
    let raw = std::fs::read(format!("/proc/{pid}/stat")).ok()?;
    let text = String::from_utf8_lossy(&raw);
    let (_, rest) = text.rsplit_once(')')?;
    Some(rest.split_whitespace().map(str::to_owned).collect())
}

#[cfg(target_os = "linux")]
fn start_time(pid: i32) -> Option<String> {
    stat_fields(pid)?.get(19).cloned()
}

#[cfg(not(target_os = "linux"))]
fn start_time(pid: i32) -> Option<String> {
    let stamp = output("/bin/ps", &["-o", "lstart=", "-p", &pid.to_string()]).ok()?;
    Some(stamp.trim().to_owned()).filter(|stamp| !stamp.is_empty())
}

#[must_use]
pub fn identity(pid: i32) -> Option<Identity> {
    Some(Identity { pid, start_time: start_time(pid)?, boot_id: boot_id().ok()? })
}

/// Si el grupo tiene algún proceso. Uno ajeno cuenta como que no.
#[must_use]
pub fn group_alive(pgid: i32) -> bool {
    sys::kill_group(pgid, 0).is_ok()
}

#[must_use]
pub fn group_is_ours(leader: &Identity, proof: Proof<'_>) -> bool {
    if boot_id().ok().as_ref() != Some(&leader.boot_id) || !group_alive(leader.pid) {
        return false;
    }
    match (start_time(leader.pid), proof) {
        (Some(start), _) => start == leader.start_time,
        // Mientras el grupo tenga miembros, el núcleo no reutiliza su número.
        (None, Proof::Parent) => true,
        (None, Proof::Token(hash)) => group_has_token(leader.pid, hash),
    }
}

/// El grupo pudo vaciarse y su número pasar a otro, que también perdió al líder.
#[cfg(target_os = "linux")]
fn group_has_token(pgid: i32, hash: &str) -> bool {
    use crate::encoding::sha256;
    let Ok(entries) = std::fs::read_dir("/proc") else {
        return false;
    };
    let wanted = pgid.to_string();
    let prefix = format!("{TOKEN_VARIABLE}=");
    entries
        .flatten()
        .filter_map(|entry| entry.file_name().to_str()?.parse().ok())
        .filter(|pid| stat_fields(*pid).is_some_and(|fields| fields.get(2) == Some(&wanted)))
        .filter_map(|pid| std::fs::read(format!("/proc/{pid}/environ")).ok())
        .any(|environ| {
            environ
                .split(|byte| *byte == 0)
                .filter_map(|entry| entry.strip_prefix(prefix.as_bytes()))
                .any(|token| sha256::hex(token) == hash)
        })
}

/// macOS no deja leer el entorno de otro proceso: queda la regla del grupo.
#[cfg(not(target_os = "linux"))]
fn group_has_token(_pgid: i32, _hash: &str) -> bool {
    true
}

/// Señala al grupo si es del trabajo. Devuelve si llegó.
pub fn signal_group(leader: &Identity, proof: Proof<'_>, signum: i32) -> bool {
    group_is_ours(leader, proof) && sys::kill_group(leader.pid, signum).is_ok()
}

/// Señala a un proceso si sigue siendo el mismo.
#[cfg(target_os = "linux")]
pub fn signal_owner(owner: &Identity, signum: i32) -> bool {
    use std::os::fd::AsFd;
    // Primero la referencia y después la comprobación: entre una y otra el
    // número ya no puede pasar a otro proceso sin que se note.
    match sys::open_process(owner.pid) {
        Ok(process) => {
            identity(owner.pid).as_ref() == Some(owner) && sys::signal_process(process.as_fd(), signum).is_ok()
        }
        // Un núcleo anterior a 5.3, o un filtro que no lo permite.
        Err(error) if error.kind() != io::ErrorKind::NotFound && error.raw_os_error() != Some(3) => {
            identity(owner.pid).as_ref() == Some(owner) && sys::kill(owner.pid, signum).is_ok()
        }
        Err(_) => false,
    }
}

#[cfg(not(target_os = "linux"))]
pub fn signal_owner(owner: &Identity, signum: i32) -> bool {
    identity(owner.pid).as_ref() == Some(owner) && sys::kill(owner.pid, signum).is_ok()
}

#[cfg(test)]
mod tests {
    use super::{Proof, group_alive, group_is_ours, identity, signal_group, signal_owner};
    use crate::core::model::Identity;
    use crate::system::sys;
    use std::os::unix::process::CommandExt;
    use std::process::{Child, Command};

    fn sleeper(token: Option<&str>) -> (Child, Identity) {
        let mut command = Command::new("sleep");
        command.arg("30").process_group(0).env_remove(super::TOKEN_VARIABLE);
        if let Some(token) = token {
            command.env(super::TOKEN_VARIABLE, token);
        }
        let child = command.spawn().expect("sleep");
        let id = identity(child.id().cast_signed()).expect("identidad");
        (child, id)
    }

    #[test]
    fn a_reused_pid_is_never_signalled() {
        let (mut child, real) = sleeper(None);
        let other = Identity { start_time: "1".into(), ..real.clone() };
        let old_boot = Identity { boot_id: "otro".into(), ..real.clone() };
        for fake in [other, old_boot] {
            assert!(!group_is_ours(&fake, Proof::Parent));
            assert!(!signal_group(&fake, Proof::Parent, sys::SIGKILL));
            assert!(!signal_owner(&fake, sys::SIGKILL));
        }
        assert!(child.try_wait().expect("sigue").is_none());
        assert!(signal_owner(&real, sys::SIGKILL));
        child.wait().expect("termina");
        assert!(!signal_owner(&real, sys::SIGKILL));
    }

    /// Un grupo que perdió a su líder y conserva un nieto.
    #[cfg(target_os = "linux")]
    fn leaderless(token: &str) -> Identity {
        let mut child = Command::new("sh")
            .args(["-c", "sleep 30 &"])
            .process_group(0)
            .env(super::TOKEN_VARIABLE, token)
            .spawn()
            .expect("sh");
        let id = identity(child.id().cast_signed()).expect("identidad");
        child.wait().expect("termina el líder");
        id
    }

    #[test]
    #[cfg(target_os = "linux")]
    fn a_group_without_leader_needs_the_token() {
        use crate::encoding::sha256;
        let leader = leaderless("el-token");
        assert!(group_alive(leader.pid));
        assert!(!signal_group(&leader, Proof::Token(&sha256::hex(b"otro")), sys::SIGKILL));
        assert!(group_alive(leader.pid));
        assert!(signal_group(&leader, Proof::Token(&sha256::hex(b"el-token")), sys::SIGKILL));
    }

    #[test]
    fn group_zero_and_one_are_refused() {
        for pgid in [-1, 0, 1] {
            assert!(sys::kill_group(pgid, 0).is_err());
            assert!(!group_alive(pgid));
        }
    }
}
