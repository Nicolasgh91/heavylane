"""Corre contra Rust los tests de integración de la versión en Python, sin tocarlos.

El puente hace que `python -m heavylane` sea el binario de Rust.
"""

from __future__ import annotations

import sys
import unittest

# Este necesita que la señal llegue entre que muere el comando y termina Heavylane.
# Rust termina antes y la señal no sale. Lo cubre, sin depender del momento,
# test_recovery.py: test_signals_during_the_whole_shutdown_keep_exit_143.
REPLACED = "test_late_sigterm_after_cancel_keeps_exit_143"


def flatten(suite: unittest.TestSuite) -> list[unittest.TestCase]:
    found: list[unittest.TestCase] = []
    for item in suite:
        found.extend(flatten(item) if isinstance(item, unittest.TestSuite) else [item])
    return found


def main() -> int:
    names = ["integration.test_run", "integration.test_reliable", "integration.test_classify"]
    every = flatten(unittest.defaultTestLoader.loadTestsFromNames(names))
    chosen = [test for test in every if not test.id().endswith(REPLACED)]
    if len(chosen) != len(every) - 1:
        sys.stderr.write(f"falta {REPLACED}: revisá esta lista\n")
        return 1
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(chosen))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
