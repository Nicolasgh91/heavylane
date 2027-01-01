"""Mide cuánta memoria ocupan diez clientes esperando su turno.

Uso: python scripts/measure_memory.py <binario de heavylane>

Solo Linux. PSS reparte lo compartido entre los procesos: la suma es lo que
ocupan de verdad.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLIENTS = 10


def measure(command: list[str]) -> tuple[float, float]:
    with tempfile.TemporaryDirectory() as home:
        env = os.environ | {"HEAVYLANE_STATE_DIR": f"{home}/state", "HOME": home}
        env["PYTHONPATH"] = str(Path(__file__).parents[1] / "src")
        quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "env": env}
        clients = [subprocess.Popen([*command, "run", "--", "sleep", "30"], **quiet)]
        time.sleep(1)
        waiting = [
            subprocess.Popen([*command, "run", "--", "true"], **quiet) for _ in range(CLIENTS)
        ]
        time.sleep(3)
        try:
            return _sum(waiting, "Rss"), _sum(waiting, "Pss")
        finally:
            for client in [*waiting, *clients]:
                client.terminate()
            for client in [*waiting, *clients]:
                client.wait(timeout=30)


def _sum(processes: list[subprocess.Popen[bytes]], field: str) -> float:
    total = 0
    for process in processes:
        text = Path(f"/proc/{process.pid}/smaps_rollup").read_text(encoding="utf-8")
        total += next(
            int(line.split()[1]) for line in text.splitlines() if line.startswith(f"{field}:")
        )
    return total / 1024


def main() -> None:
    for name, command in (("Python", [sys.executable, "-m", "heavylane"]), ("Rust", [sys.argv[1]])):
        rss, pss = measure(command)
        print(f"{name}: {CLIENTS} esperando, RSS {rss:.1f} MB, PSS {pss:.1f} MB")


if __name__ == "__main__":
    main()
