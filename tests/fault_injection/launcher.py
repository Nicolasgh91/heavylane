"""Mata el proceso en un checkpoint. No usa variables de prueba."""

from __future__ import annotations

import os
import signal
import sys

from heavylane import checkpoint as checkpoint_mod
from heavylane.cli import main


def main_launcher() -> None:
    point = sys.argv[1]
    command = sys.argv[2:]

    def checkpoint(name: str) -> None:
        if name == point:
            os.kill(os.getpid(), signal.SIGKILL)

    checkpoint_mod.checkpoint = checkpoint
    raise SystemExit(main(["run", "--", *command]))


if __name__ == "__main__":
    main_launcher()
