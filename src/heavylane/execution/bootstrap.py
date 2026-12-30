"""Arranque en dos tiempos, del lado del hijo."""

from __future__ import annotations

import contextlib
import os
import signal
import sys


def main(argv: list[str]) -> None:
    if len(argv) < 5 or argv[3] != "--":
        sys.exit(125)
    release_fd = int(argv[1])
    err_fd = int(argv[2])
    command = argv[4:]
    if not command:
        sys.exit(125)
    payload = os.read(release_fd, 1)
    os.close(release_fd)
    if payload == b"":
        sys.exit(125)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    if hasattr(signal, "SIGXFSZ"):
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    os.set_inheritable(err_fd, False)
    try:
        _save_coverage_before_exec()
        os.execvp(command[0], command)
    except OSError as exc:
        code = 127 if exc.errno == 2 else 126
        with contextlib.suppress(OSError):
            os.write(err_fd, str(exc.errno or 0).encode())
        sys.exit(code)


def _save_coverage_before_exec() -> None:
    """exec reemplaza el proceso; si coverage ya está midiendo, guarda antes."""
    module = sys.modules.get("coverage")
    if module is None:
        return
    current = module.Coverage.current()
    if current is not None:
        current.save()


if __name__ == "__main__":
    main(sys.argv)
