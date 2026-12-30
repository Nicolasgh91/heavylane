"""Directorio de estado abierto una vez, con dir_fd."""

from __future__ import annotations

import os
import stat
from pathlib import Path

MAX_FILE_BYTES = 64 * 1024
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


class SecurefsError(Exception):
    """El directorio de estado no es usable."""


class StateDir:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.fd = -1
        self.tickets_fd = -1
        self.quarantine_fd = -1

    def open(self) -> None:
        if self.path.is_symlink():
            raise SecurefsError("state dir must not be a symlink")
        if not self.path.exists():
            self.path.mkdir(mode=0o700, parents=True)
            os.chmod(self.path, 0o700)
        self.fd = _open_dir(self.path)
        _ensure_child_dir(self.fd, "tickets")
        _ensure_child_dir(self.fd, "quarantine")
        self.tickets_fd = os.open("tickets", _DIR_FLAGS, dir_fd=self.fd)
        self.quarantine_fd = os.open("quarantine", _DIR_FLAGS, dir_fd=self.fd)
        _verify_dir(self.tickets_fd)
        _verify_dir(self.quarantine_fd)

    def close(self) -> None:
        for fd in (self.quarantine_fd, self.tickets_fd, self.fd):
            if fd >= 0:
                os.close(fd)
        self.fd = -1
        self.tickets_fd = -1
        self.quarantine_fd = -1

    def __enter__(self) -> StateDir:
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _open_dir(path: Path) -> int:
    try:
        fd = os.open(path, _DIR_FLAGS)
    except OSError as exc:
        raise SecurefsError(f"cannot open state dir: {path}") from exc
    try:
        _verify_dir(fd)
    except Exception:
        os.close(fd)
        raise
    return fd


def _verify_dir(fd: int) -> None:
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode):
        raise SecurefsError("state path is not a directory")
    if info.st_uid != os.geteuid():
        raise SecurefsError("state dir is not owned by the current user")
    if stat.S_IMODE(info.st_mode) != 0o700:
        raise SecurefsError("state dir mode must be 0700")


def _ensure_child_dir(parent_fd: int, name: str) -> None:
    created = False
    try:
        os.mkdir(name, 0o700, dir_fd=parent_fd)
        created = True
    except FileExistsError:
        pass
    fd = os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    try:
        if created:
            os.fchmod(fd, 0o700)
        _verify_dir(fd)
    finally:
        os.close(fd)


def open_file(dir_fd: int, name: str, flags: int, mode: int = 0o600) -> int:
    fd = os.open(name, flags | os.O_NOFOLLOW, mode, dir_fd=dir_fd)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        raise SecurefsError(f"not a regular file: {name}")
    if info.st_uid != os.geteuid():
        os.close(fd)
        raise SecurefsError(f"file owner mismatch: {name}")
    return fd


def read_file(dir_fd: int, name: str) -> bytes:
    fd = open_file(dir_fd, name, os.O_RDONLY)
    try:
        info = os.fstat(fd)
        if info.st_size > MAX_FILE_BYTES:
            raise SecurefsError(f"file too large: {name}")
        data = os.read(fd, MAX_FILE_BYTES + 1)
    finally:
        os.close(fd)
    if len(data) > MAX_FILE_BYTES:
        raise SecurefsError(f"file too large: {name}")
    return data


def replace_file(dir_fd: int, name: str, data: bytes) -> None:
    if len(data) > MAX_FILE_BYTES:
        raise SecurefsError(f"file too large: {name}")
    tmp = f".{name}.{os.getpid()}.{os.urandom(4).hex()}"
    fd = open_file(dir_fd, tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    os.rename(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
    os.fsync(dir_fd)


def unlink(dir_fd: int, name: str) -> None:
    try:
        os.unlink(name, dir_fd=dir_fd)
    except FileNotFoundError:
        return
