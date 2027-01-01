//! Llamadas a `libc`. Es el único archivo con `unsafe` (ADR 0014).
#![allow(unsafe_code)]

use std::ffi::{CStr, CString};
use std::io;
use std::mem::MaybeUninit;
use std::os::fd::{AsFd, AsRawFd, BorrowedFd, FromRawFd, IntoRawFd, OwnedFd, RawFd};
use std::os::unix::ffi::OsStrExt;
use std::path::Path;
use std::ptr;
use std::sync::atomic::{AtomicI32, Ordering};
use std::time::Duration;

pub const SIGHUP: i32 = libc::SIGHUP;
pub const SIGINT: i32 = libc::SIGINT;
pub const SIGKILL: i32 = libc::SIGKILL;
pub const SIGTERM: i32 = libc::SIGTERM;
#[cfg(feature = "fault-injection")]
pub const SIGSTOP: i32 = libc::SIGSTOP;

pub const READ: i32 = libc::O_RDONLY;
pub const APPEND: i32 = libc::O_WRONLY | libc::O_CREAT | libc::O_APPEND;
pub const CREATE_NEW: i32 = libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL;
pub const LOCK_FILE: i32 = libc::O_RDWR | libc::O_CREAT;
pub const READ_WRITE: i32 = libc::O_RDWR;

/// El resultado de una llamada que devuelve -1 si falla.
fn check(code: libc::c_int) -> io::Result<libc::c_int> {
    if code == -1 { Err(io::Error::last_os_error()) } else { Ok(code) }
}

/// Lo mismo, y repite si la cortó una señal.
fn retry(mut call: impl FnMut() -> libc::c_int) -> io::Result<libc::c_int> {
    loop {
        match check(call()) {
            Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
            other => return other,
        }
    }
}

fn c_string(bytes: &[u8]) -> io::Result<CString> {
    CString::new(bytes).map_err(|_| io::ErrorKind::InvalidInput.into())
}

// --- Archivos ---

const DIR: i32 = libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC;

pub fn open_dir(path: &Path) -> io::Result<OwnedFd> {
    let path = c_string(path.as_os_str().as_bytes())?;
    // SAFETY: `path` termina en cero y vive durante la llamada. Si sale bien, el
    // descriptor es nuevo y de nadie más.
    unsafe { Ok(OwnedFd::from_raw_fd(retry(|| libc::open(path.as_ptr(), DIR))?)) }
}

pub fn open_dir_at(dir: BorrowedFd<'_>, name: &str) -> io::Result<OwnedFd> {
    open_raw(dir, name, DIR)
}

/// Abre un archivo sin seguir enlaces. Si lo crea, queda en 0600.
pub fn open_at(dir: BorrowedFd<'_>, name: &str, flags: i32) -> io::Result<OwnedFd> {
    open_raw(dir, name, flags | libc::O_NOFOLLOW | libc::O_CLOEXEC)
}

fn open_raw(dir: BorrowedFd<'_>, name: &str, flags: i32) -> io::Result<OwnedFd> {
    let name = c_string(name.as_bytes())?;
    let mode: libc::c_uint = 0o600;
    // SAFETY: `name` termina en cero, `dir` está abierto y el modo va siempre,
    // que es lo que `openat` lee cuando crea.
    unsafe { Ok(OwnedFd::from_raw_fd(retry(|| libc::openat(dir.as_raw_fd(), name.as_ptr(), flags, mode))?)) }
}

pub fn mkdir_at(dir: BorrowedFd<'_>, name: &str) -> io::Result<()> {
    let name = c_string(name.as_bytes())?;
    // SAFETY: `name` termina en cero y `dir` está abierto.
    check(unsafe { libc::mkdirat(dir.as_raw_fd(), name.as_ptr(), 0o700) }).map(drop)
}

pub fn rename_at(dir: BorrowedFd<'_>, from: &str, to: &str) -> io::Result<()> {
    let (from, to) = (c_string(from.as_bytes())?, c_string(to.as_bytes())?);
    let fd = dir.as_raw_fd();
    // SAFETY: los dos nombres terminan en cero y `dir` está abierto.
    check(unsafe { libc::renameat(fd, from.as_ptr(), fd, to.as_ptr()) }).map(drop)
}

pub fn unlink_at(dir: BorrowedFd<'_>, name: &str) -> io::Result<()> {
    let name = c_string(name.as_bytes())?;
    // SAFETY: `name` termina en cero y `dir` está abierto.
    check(unsafe { libc::unlinkat(dir.as_raw_fd(), name.as_ptr(), 0) }).map(drop)
}

/// Los nombres de un directorio, sin `.` ni `..`. Saltea los que no son UTF-8:
/// Heavylane no los escribió.
pub fn list_dir(dir: BorrowedFd<'_>) -> io::Result<Vec<String>> {
    let copy = open_dir_at(dir, ".")?;
    let mut names = Vec::new();
    // SAFETY: `fdopendir` se queda con el descriptor y `closedir` lo cierra. Si
    // falla no se lo queda, así que se recupera. Cada entrada se copia antes de
    // pedir la siguiente, que puede pisarla.
    unsafe {
        let raw = copy.into_raw_fd();
        let stream = libc::fdopendir(raw);
        if stream.is_null() {
            let error = io::Error::last_os_error();
            drop(OwnedFd::from_raw_fd(raw));
            return Err(error);
        }
        loop {
            let entry = libc::readdir(stream);
            if entry.is_null() {
                break;
            }
            if let Ok(name) = CStr::from_ptr((*entry).d_name.as_ptr()).to_str()
                && name != "."
                && name != ".."
            {
                names.push(name.to_owned());
            }
        }
        libc::closedir(stream);
    }
    Ok(names)
}

/// Toma un candado y espera lo que haga falta.
pub fn lock(fd: BorrowedFd<'_>) -> io::Result<()> {
    // SAFETY: `fd` está abierto.
    retry(|| unsafe { libc::flock(fd.as_raw_fd(), libc::LOCK_EX) }).map(drop)
}

/// Toma un candado si está libre. Devuelve si lo tomó.
pub fn try_lock(fd: BorrowedFd<'_>) -> io::Result<bool> {
    // SAFETY: `fd` está abierto.
    match retry(|| unsafe { libc::flock(fd.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) }) {
        Ok(_) => Ok(true),
        Err(error) if error.kind() == io::ErrorKind::WouldBlock => Ok(false),
        Err(error) => Err(error),
    }
}

#[must_use]
pub fn effective_uid() -> u32 {
    // SAFETY: no recibe nada y nunca falla.
    unsafe { libc::geteuid() }
}

// --- Descriptores que pasan a un hijo ---

/// Define si un descriptor sobrevive a un `exec`.
pub fn set_inheritable(fd: BorrowedFd<'_>, inheritable: bool) -> io::Result<()> {
    let flags = if inheritable { 0 } else { libc::FD_CLOEXEC };
    // SAFETY: `fd` está abierto y `F_SETFD` recibe un entero.
    check(unsafe { libc::fcntl(fd.as_raw_fd(), libc::F_SETFD, flags) }).map(drop)
}

/// Adopta un descriptor que dejó el proceso padre.
pub fn adopt_fd(raw: RawFd) -> io::Result<OwnedFd> {
    if raw <= libc::STDERR_FILENO {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    // SAFETY: `F_GETFD` solo consulta. Si el descriptor está abierto lo heredó
    // este proceso, que recién arranca y no le dio otro dueño.
    unsafe {
        check(libc::fcntl(raw, libc::F_GETFD))?;
        Ok(OwnedFd::from_raw_fd(raw))
    }
}

// --- Procesos ---

pub fn kill(pid: i32, signum: i32) -> io::Result<()> {
    // SAFETY: no toca memoria. Un pid de 0 o menos señalaría a otros.
    if pid <= 0 { Err(io::ErrorKind::InvalidInput.into()) } else { check(unsafe { libc::kill(pid, signum) }).map(drop) }
}

pub fn kill_group(pgid: i32, signum: i32) -> io::Result<()> {
    // SAFETY: no toca memoria. 0 sería el grupo propio y 1, todos los procesos.
    if pgid <= 1 {
        Err(io::ErrorKind::InvalidInput.into())
    } else {
        check(unsafe { libc::killpg(pgid, signum) }).map(drop)
    }
}

pub fn new_session() -> io::Result<()> {
    // SAFETY: no recibe nada.
    check(unsafe { libc::setsid() }).map(drop)
}

/// Una referencia a un proceso que no cambia aunque su número se reutilice.
#[cfg(target_os = "linux")]
pub fn open_process(pid: i32) -> io::Result<OwnedFd> {
    // SAFETY: recibe dos enteros y devuelve un descriptor nuevo o -1.
    unsafe {
        let raw = check(libc::syscall(libc::SYS_pidfd_open, pid, 0) as libc::c_int)?;
        Ok(OwnedFd::from_raw_fd(raw))
    }
}

#[cfg(target_os = "linux")]
pub fn signal_process(process: BorrowedFd<'_>, signum: i32) -> io::Result<()> {
    let info = ptr::null::<libc::siginfo_t>();
    // SAFETY: con `info` nulo el núcleo la arma solo.
    let code = unsafe { libc::syscall(libc::SYS_pidfd_send_signal, process.as_raw_fd(), signum, info, 0) };
    check(code as libc::c_int).map(drop)
}

/// Segundos de un reloj que no retrocede y que comparten todos los procesos.
#[must_use]
#[allow(clippy::cast_precision_loss)]
pub fn monotonic() -> f64 {
    let mut now = libc::timespec { tv_sec: 0, tv_nsec: 0 };
    // SAFETY: `now` es válido y este reloj existe en Linux y en macOS.
    unsafe { libc::clock_gettime(libc::CLOCK_MONOTONIC, &raw mut now) };
    now.tv_sec as f64 + now.tv_nsec as f64 / 1e9
}

// --- Señales ---

/// Devuelve `SIGPIPE` y `SIGXFSZ` a su comportamiento normal.
///
/// Se llama justo antes de ejecutar el comando del usuario. Rust arranca con
/// `SIGPIPE` ignorada y el comando la heredaría: `yes | head -n1` no terminaría
/// como el comando pelado.
pub fn restore_default_signals() -> io::Result<()> {
    for signum in [libc::SIGPIPE, libc::SIGXFSZ] {
        // SAFETY: `SIG_DFL` no instala código propio y las dos señales existen
        // en Linux y en macOS.
        if unsafe { libc::signal(signum, libc::SIG_DFL) } == libc::SIG_ERR {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

static WAKE: AtomicI32 = AtomicI32::new(-1);

fn errno() -> *mut libc::c_int {
    // SAFETY: devuelve la dirección del `errno` de este hilo, siempre válida.
    #[cfg(target_os = "linux")]
    unsafe {
        libc::__errno_location()
    }
    #[cfg(not(target_os = "linux"))]
    unsafe {
        libc::__error()
    }
}

/// Solo anota la señal en un pipe. Lo demás pasa afuera del manejador.
extern "C" fn on_signal(signum: libc::c_int) {
    let byte = signum as u8;
    // SAFETY: `write` se puede llamar desde un manejador. `errno` se repone para
    // no confundir al código que la señal interrumpió.
    unsafe {
        let saved = *errno();
        libc::write(WAKE.load(Ordering::Relaxed), (&raw const byte).cast(), 1);
        *errno() = saved;
    }
}

/// Empieza a anotar SIGINT, SIGTERM, SIGHUP y SIGCHLD. Devuelve de dónde leerlas.
///
/// Una señal que llega ignorada sigue ignorada: así `nohup` funciona.
pub fn watch_signals() -> io::Result<OwnedFd> {
    let mut fds = [0; 2];
    // SAFETY: `fds` tiene lugar para los dos descriptores, que son nuevos.
    let (reader, writer) = unsafe {
        check(libc::pipe(fds.as_mut_ptr()))?;
        (OwnedFd::from_raw_fd(fds[0]), OwnedFd::from_raw_fd(fds[1]))
    };
    for fd in [&reader, &writer] {
        set_inheritable(fd.as_fd(), false)?;
        // SAFETY: el descriptor está abierto y `F_SETFL` recibe un entero.
        check(unsafe { libc::fcntl(fd.as_raw_fd(), libc::F_SETFL, libc::O_NONBLOCK) })?;
    }
    // El extremo de escritura vive lo que el proceso: lo usa el manejador.
    WAKE.store(writer.into_raw_fd(), Ordering::Relaxed);
    for signum in [libc::SIGINT, libc::SIGTERM, libc::SIGHUP, libc::SIGCHLD] {
        // SAFETY: las dos estructuras viven durante las llamadas y el manejador
        // solo hace cosas permitidas adentro de una señal.
        unsafe {
            let mut old = MaybeUninit::<libc::sigaction>::zeroed().assume_init();
            check(libc::sigaction(signum, ptr::null(), &raw mut old))?;
            if old.sa_sigaction == libc::SIG_IGN && signum != libc::SIGCHLD {
                continue;
            }
            let mut new = MaybeUninit::<libc::sigaction>::zeroed().assume_init();
            new.sa_sigaction = on_signal as extern "C" fn(libc::c_int) as libc::sighandler_t;
            new.sa_flags = libc::SA_RESTART;
            libc::sigemptyset(&raw mut new.sa_mask);
            check(libc::sigaction(signum, &raw const new, ptr::null_mut()))?;
        }
    }
    Ok(reader)
}

/// Espera a que haya algo para leer o a que pase el tiempo.
pub fn wait_readable(fd: BorrowedFd<'_>, timeout: Duration) -> io::Result<()> {
    let mut entry = libc::pollfd { fd: fd.as_raw_fd(), events: libc::POLLIN, revents: 0 };
    // Se redondea para arriba: si no, el último milisegundo giraría en vacío.
    let millis = i32::try_from(timeout.as_micros().div_ceil(1000)).unwrap_or(i32::MAX);
    // SAFETY: `entry` es un solo elemento y vive durante la llamada.
    match check(unsafe { libc::poll(&raw mut entry, 1, millis) }) {
        Err(error) if error.kind() != io::ErrorKind::Interrupted => Err(error),
        _ => Ok(()),
    }
}
