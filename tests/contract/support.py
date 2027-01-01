"""Herramientas de los tests que prueban el binario de Rust desde afuera."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BIN = os.environ["HEAVYLANE_BIN"]
# El mismo programa, compilado para poder morir en un punto elegido.
FAULT_BIN = os.environ["HEAVYLANE_FAULT_BIN"]
# La versión en Python, para las pruebas que usan las dos a la vez.
SOURCE = Path(__file__).parents[2] / "src"


def environment(home: str) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("HEAVYLANE_JOB_ID", None)
    env["HEAVYLANE_STATE_DIR"] = str(Path(home) / "state")
    env["HOME"] = home
    env["PYTHONPATH"] = str(SOURCE)
    return env


def start(
    args: list[str], home: str, *, program: str = BIN, **options: Any
) -> subprocess.Popen[str]:
    options.setdefault("stdout", subprocess.PIPE)
    options.setdefault("stderr", subprocess.PIPE)
    options.setdefault("env", environment(home))
    return subprocess.Popen([program, *args], text=True, **options)


def start_python(args: list[str], home: str) -> subprocess.Popen[str]:
    return start(["-m", "heavylane", *args], home, program=sys.executable)


def call(args: list[str], home: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [BIN, *args],
        check=False,
        capture_output=True,
        text=True,
        env=environment(home),
        timeout=30,
    )


def write_config(home: str, text: str) -> None:
    path = Path(home) / ".config" / "heavylane"
    path.mkdir(parents=True, exist_ok=True)
    target = path / "config.toml"
    target.write_text(text, encoding="utf-8")
    target.chmod(0o600)


def jobs(home: str) -> list[dict[str, Any]]:
    found = json.loads(call(["status", "--json"], home).stdout)["jobs"]
    assert isinstance(found, list)
    return found


def states(home: str) -> dict[int, str]:
    return {job["seq"]: job["state"] for job in jobs(home)}


def tickets(home: str) -> Path:
    return Path(home) / "state" / "tickets"


def events(home: str) -> list[dict[str, Any]]:
    path = Path(home) / "state" / "history.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def until(condition: Callable[[], Any], what: str) -> Any:
    """Espera a que algo pase. Si no pasa, el test falla y dice qué faltó."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        found = condition()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError(f"no pasó a tiempo: {what}")


def until_state(home: str, seq: int, state: str) -> None:
    until(lambda: states(home).get(seq) == state, f"{seq} en {state}")


def state(pid: int) -> str:
    """La letra con que `ps` cuenta qué hace un proceso, o nada si no existe."""
    done = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], check=False, capture_output=True, text=True
    )
    return done.stdout.strip()[:1]


def alive(pid: int) -> bool:
    """Si un proceso sigue corriendo. Uno terminado que nadie juntó no cuenta."""
    return state(pid) not in ("", "Z")


@contextmanager
def queue() -> Iterator[tuple[str, list[subprocess.Popen[str]]]]:
    """Una cola propia. Al salir no queda nada de ella corriendo."""
    with tempfile.TemporaryDirectory() as home:
        running: list[subprocess.Popen[str]] = []
        try:
            yield home, running
        finally:
            for process in running:
                if process.poll() is None:
                    process.kill()
            for ticket in tickets(home).glob("*.json"):
                _stop_orphan(ticket)
            for process in running:
                process.communicate()


def _stop_orphan(ticket: Path) -> None:
    try:
        os.killpg(json.loads(ticket.read_text(encoding="utf-8"))["child"]["pid"], signal.SIGKILL)
    except (OSError, ValueError, TypeError, KeyError):
        return


# Un comando con un nieto. Los dos ignoran TERM y dejan anotado quiénes son.
_STUBBORN = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
pid = os.fork()
if pid:
    with open(sys.argv[1] + ".tmp", "w") as file:
        file.write(f"{os.getpid()} {pid}")
    os.rename(sys.argv[1] + ".tmp", sys.argv[1])
time.sleep(60)
"""


def stubborn(home: str) -> tuple[list[str], Callable[[], list[int]]]:
    """El comando, y una función que espera a que arranque y dice sus pids."""
    marker = Path(home) / "pids"

    def pids() -> list[int]:
        until(marker.exists, "arranca el comando con su nieto")
        return [int(pid) for pid in marker.read_text(encoding="utf-8").split()]

    return [sys.executable, "-c", _STUBBORN, str(marker)], pids
