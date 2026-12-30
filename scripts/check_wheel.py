"""Falla si el wheel trae algo fuera del paquete o le falta un módulo."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

REQUIRED = {
    "heavylane/__init__.py",
    "heavylane/__main__.py",
    "heavylane/checkpoint.py",
    "heavylane/cli.py",
    "heavylane/config.py",
    "heavylane/core/model.py",
    "heavylane/core/admission.py",
    "heavylane/core/scheduler.py",
    "heavylane/execution/supervisor.py",
    "heavylane/execution/bootstrap.py",
    "heavylane/system/process.py",
    "heavylane/system/memory.py",
    "heavylane/storage/securefs.py",
    "heavylane/storage/tickets.py",
    "heavylane/storage/history.py",
    "heavylane/classify/lexer.py",
    "heavylane/classify/classifier.py",
    "heavylane/classify/rules.py",
    "heavylane/classify/default_rules.toml",
    "heavylane/integrations/claude_code/adapter.py",
    "heavylane/integrations/claude_code/permissions.py",
}


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        sys.stderr.write("usage: check_wheel.py WHEEL\n")
        return 2
    wheel = Path(argv[1])
    with zipfile.ZipFile(wheel) as archive:
        names = {name for name in archive.namelist() if not name.endswith("/")}
    missing = sorted(REQUIRED - names)
    unexpected = sorted(
        name for name in names if not name.startswith("heavylane/") and ".dist-info/" not in name
    )
    if missing or unexpected:
        for name in missing:
            sys.stderr.write(f"missing: {name}\n")
        for name in unexpected:
            sys.stderr.write(f"unexpected: {name}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
