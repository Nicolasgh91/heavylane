"""CLI classify y hook."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest


def _env(tmp: str) -> dict[str, str]:
    env = os.environ.copy()
    env["HEAVYLANE_STATE_DIR"] = tmp
    env["HOME"] = tmp
    return env


class ClassifyCliTests(unittest.TestCase):
    def test_classify_prints_the_verdict(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = subprocess.run(
                [sys.executable, "-m", "heavylane", "classify", "--json", "--", "pytest"],
                check=False,
                capture_output=True,
                text=True,
                env=_env(tmp),
            )
        self.assertEqual(completed.returncode, 0)
        self.assertEqual(json.loads(completed.stdout)["verdict"], "heavy")

    def test_print_config_emits_the_hook_fragment(self) -> None:
        completed = subprocess.run(
            [sys.executable, "-m", "heavylane", "hook", "claude-code", "--print-config"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(completed.returncode, 0)
        payload = json.loads(completed.stdout)
        self.assertIn("PreToolUse", payload["hooks"])

    def test_hook_reads_stdin_and_denies_pytest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            completed = subprocess.run(
                [sys.executable, "-m", "heavylane", "hook", "claude-code"],
                check=False,
                capture_output=True,
                text=True,
                env=_env(tmp),
                input=json.dumps(
                    {
                        "tool_name": "Bash",
                        "cwd": tmp,
                        "tool_input": {"command": "pytest"},
                    }
                ),
            )
        self.assertEqual(completed.returncode, 0)
        payload = json.loads(completed.stdout)
        self.assertEqual(payload["hookSpecificOutput"]["permissionDecision"], "deny")
