//! La carpeta de estado: se abre una vez y de ahí todo es relativo a ella.

use std::fs::{DirBuilder, File, Permissions};
use std::io::{self, Read, Write};
use std::os::fd::{AsFd, BorrowedFd, OwnedFd};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, PermissionsExt};
use std::path::Path;

use crate::error::{Error, Result};
use crate::system::sys;

pub const MAX_FILE_BYTES: u64 = 64 * 1024;

pub struct StateDir {
    root: OwnedFd,
    tickets: OwnedFd,
    quarantine: OwnedFd,
}

impl StateDir {
    pub fn open(path: &Path) -> Result<Self> {
        if path.is_symlink() {
            return Err(Error::new("state dir must not be a symlink"));
        }
        if !path.exists() {
            // Otro pudo crearla recién: abajo se comprueba lo que haya quedado.
            DirBuilder::new().recursive(true).mode(0o700).create(path)?;
        }
        let root = sys::open_dir(path)
            .map_err(|error| Error::new(format!("cannot open state dir: {}: {error}", path.display())))?;
        let root = checked_dir(root)?;
        let tickets = child_dir(root.as_fd(), "tickets")?;
        let quarantine = child_dir(root.as_fd(), "quarantine")?;
        Ok(Self { root, tickets, quarantine })
    }

    #[must_use]
    pub fn root(&self) -> BorrowedFd<'_> {
        self.root.as_fd()
    }

    #[must_use]
    pub fn tickets(&self) -> BorrowedFd<'_> {
        self.tickets.as_fd()
    }

    #[must_use]
    pub fn quarantine(&self) -> BorrowedFd<'_> {
        self.quarantine.as_fd()
    }
}

fn checked_dir(dir: OwnedFd) -> Result<OwnedFd> {
    let file = File::from(dir);
    let info = file.metadata()?;
    if info.uid() != sys::effective_uid() {
        return Err(Error::new("state dir is not owned by the current user"));
    }
    if info.mode() & 0o7777 != 0o700 {
        return Err(Error::new("state dir mode must be 0700"));
    }
    Ok(file.into())
}

fn child_dir(parent: BorrowedFd<'_>, name: &str) -> Result<OwnedFd> {
    match sys::mkdir_at(parent, name) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => return Err(error.into()),
        _ => {}
    }
    checked_dir(sys::open_dir_at(parent, name)?)
}

/// Abre un archivo propio y común. Nunca sigue un enlace.
pub fn open_file(dir: BorrowedFd<'_>, name: &str, flags: i32) -> io::Result<File> {
    let file = File::from(sys::open_at(dir, name, flags)?);
    let info = file.metadata()?;
    if !info.is_file() || info.uid() != sys::effective_uid() {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied, format!("unsafe file: {name}")));
    }
    Ok(file)
}

/// Abre un archivo de candado. Lo crea si falta.
pub fn open_lock(dir: BorrowedFd<'_>, name: &str) -> io::Result<File> {
    let file = open_file(dir, name, sys::LOCK_FILE)?;
    file.set_permissions(Permissions::from_mode(0o600))?;
    Ok(file)
}

pub fn read_file(dir: BorrowedFd<'_>, name: &str) -> io::Result<Vec<u8>> {
    let mut data = Vec::new();
    open_file(dir, name, sys::READ)?.take(MAX_FILE_BYTES + 1).read_to_end(&mut data)?;
    if data.len() as u64 > MAX_FILE_BYTES {
        return Err(io::Error::new(io::ErrorKind::FileTooLarge, format!("file too large: {name}")));
    }
    Ok(data)
}

/// Reemplaza un archivo de una vez: se ve el viejo o el nuevo, nunca uno a medias.
pub fn replace_file(dir: BorrowedFd<'_>, name: &str, data: &[u8]) -> io::Result<()> {
    if data.len() as u64 > MAX_FILE_BYTES {
        return Err(io::Error::new(io::ErrorKind::FileTooLarge, format!("file too large: {name}")));
    }
    let temporary = format!(".{name}.{}.{}", std::process::id(), random_hex(4)?);
    let written = open_file(dir, &temporary, sys::CREATE_NEW).and_then(|mut file| {
        file.write_all(data)?;
        file.sync_all()
    });
    if let Err(error) = written.and_then(|()| sys::rename_at(dir, &temporary, name)) {
        let _ = sys::unlink_at(dir, &temporary);
        return Err(error);
    }
    File::from(dir.try_clone_to_owned()?).sync_all()
}

/// Borra un archivo. Que ya no esté no es un error.
pub fn remove_file(dir: BorrowedFd<'_>, name: &str) -> io::Result<()> {
    match sys::unlink_at(dir, name) {
        Err(error) if error.kind() != io::ErrorKind::NotFound => Err(error),
        _ => Ok(()),
    }
}

/// Bytes al azar del sistema, en hexadecimal.
pub fn random_hex(bytes: usize) -> io::Result<String> {
    let mut data = vec![0; bytes];
    File::open("/dev/urandom")?.read_exact(&mut data)?;
    Ok(data.iter().map(|byte| format!("{byte:02x}")).collect())
}

#[cfg(test)]
mod tests {
    use super::{MAX_FILE_BYTES, StateDir, open_file, random_hex, read_file, remove_file, replace_file};
    use crate::system::sys;
    use std::fs::{self, Permissions};
    use std::os::unix::fs::{PermissionsExt, symlink};
    use std::path::PathBuf;

    struct Temporary(PathBuf);

    impl Temporary {
        fn new() -> Self {
            let path = std::env::temp_dir().join(format!("heavylane-test-{}", random_hex(8).expect("azar")));
            fs::create_dir(&path).expect("carpeta");
            Self(path)
        }
    }

    impl Drop for Temporary {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn an_unsafe_state_dir_is_rejected() {
        let home = Temporary::new();
        let real = home.0.join("real");
        drop(StateDir::open(&real).expect("la crea"));
        assert_eq!(fs::metadata(&real).expect("existe").permissions().mode() & 0o777, 0o700);

        symlink(&real, home.0.join("link")).expect("enlace");
        assert!(StateDir::open(&home.0.join("link")).is_err());

        for loose in ["", "tickets", "quarantine"] {
            fs::set_permissions(real.join(loose), Permissions::from_mode(0o755)).expect("permisos");
            assert!(StateDir::open(&real).is_err(), "{loose:?}");
            fs::set_permissions(real.join(loose), Permissions::from_mode(0o700)).expect("permisos");
        }
        assert!(StateDir::open(&real).is_ok());

        fs::remove_dir(real.join("tickets")).expect("vacía");
        symlink(&home.0, real.join("tickets")).expect("enlace");
        assert!(StateDir::open(&real).is_err());
    }

    #[test]
    fn files_are_private_bounded_and_never_links() {
        let home = Temporary::new();
        let path = home.0.join("state");
        let state = StateDir::open(&path).expect("carpeta");
        remove_file(state.root(), "absent").expect("no estaba");
        replace_file(state.root(), "note", b"ok\n").expect("escribe");
        assert_eq!(read_file(state.root(), "note").expect("lee"), b"ok\n");
        assert_eq!(fs::metadata(path.join("note")).expect("existe").permissions().mode() & 0o777, 0o600);

        let limit = usize::try_from(MAX_FILE_BYTES).expect("entra");
        assert!(replace_file(state.root(), "big", &vec![0; limit]).is_ok());
        assert!(replace_file(state.root(), "big", &vec![0; limit + 1]).is_err());
        fs::write(path.join("big"), vec![0; limit + 1]).expect("escribe");
        assert!(read_file(state.root(), "big").is_err());

        symlink(path.join("note"), path.join("link")).expect("enlace");
        assert!(read_file(state.root(), "link").is_err());
        assert!(open_file(state.root(), "tickets", sys::READ).is_err());
        let left = fs::read_dir(&path)
            .expect("lista")
            .flatten()
            .filter(|entry| entry.file_name().as_encoded_bytes()[0] == b'.');
        assert_eq!(left.count(), 0);
    }
}
