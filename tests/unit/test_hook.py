"""Hook de Claude Code: INV-11, permisos y latencia."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from heavylane.config import factory
from heavylane.integrations.claude_code.adapter import decide
from heavylane.integrations.claude_code.permissions import matches_any, rule_matches


def _payload(command: str, cwd: str) -> dict[str, object]:
    return {
        "tool_name": "Bash",
        "cwd": cwd,
        "tool_input": {"command": command},
    }


def _write_settings(root: Path, deny: list[str]) -> None:
    folder = root / ".claude"
    folder.mkdir()
    (folder / "settings.json").write_text(
        json.dumps({"permissions": {"deny": deny}}),
        encoding="utf-8",
    )


class PermissionTests(unittest.TestCase):
    def test_prefix_rule_matches_the_bare_command(self) -> None:
        self.assertTrue(rule_matches("Bash(git push *)", "git push origin main"))
        self.assertFalse(rule_matches("Bash(git push *)", "git status"))

    def test_unreadable_settings_count_as_a_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".claude"
            path.mkdir()
            (path / "settings.json").write_text("{", encoding="utf-8")
            from heavylane.integrations.claude_code.permissions import load_rules

            rules = load_rules(Path(tmp), Path(tmp) / "home")
        self.assertTrue(matches_any("pytest", rules))


class HookTests(unittest.TestCase):
    def test_safe_command_is_silent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(decide(_payload("ls", tmp), factory()))

    def test_heavy_command_is_denied_with_the_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            decision = decide(_payload("pytest && git push origin main", tmp), factory())
        assert decision is not None
        reason = decision["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(decision["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("heavylane run --max-wait 10m -- pytest && git push origin main", reason)
        self.assertIn("run_in_background", reason)

    def test_already_wrapped_heavylane_is_silent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(decide(_payload("heavylane run -- pytest", tmp), factory()))

    def test_heavylane_assignment_is_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            decision = decide(_payload("HEAVYLANE_JOB_ID=1 pytest", tmp), factory())
        assert decision is not None
        self.assertEqual(decision["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_nested_heavy_is_denied_without_rewrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            decision = decide(_payload("bash -c 'pytest'", tmp), factory())
        assert decision is not None
        reason = decision["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("bash -c", reason)
        self.assertNotIn("heavylane run --max-wait", reason)

    def test_denied_heavy_segment_lets_the_original_rule_speak(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_settings(Path(tmp), ["Bash(pytest *)"])
            previous = os.environ.get("HOME")
            os.environ["HOME"] = tmp
            try:
                decision = decide(_payload("pytest -q", tmp), factory())
            finally:
                if previous is None:
                    del os.environ["HOME"]
                else:
                    os.environ["HOME"] = previous
        self.assertIsNone(decision)

    def test_wrapped_denied_command_is_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_settings(Path(tmp), ["Bash(git push *)"])
            previous = os.environ.get("HOME")
            os.environ["HOME"] = tmp
            try:
                decision = decide(
                    _payload("heavylane run -- git push origin main", tmp),
                    factory(),
                )
            finally:
                if previous is None:
                    del os.environ["HOME"]
                else:
                    os.environ["HOME"] = previous
        assert decision is not None
        self.assertEqual(decision["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_unknown_follows_hook_unknown(self) -> None:
        from dataclasses import replace

        with tempfile.TemporaryDirectory() as tmp:
            payload = _payload("echo 'unterminated", tmp)
            self.assertIsNone(decide(payload, factory()))
            asked = decide(payload, replace(factory(), hook_unknown="ask"))
            denied = decide(payload, replace(factory(), hook_unknown="deny"))
        assert asked is not None and denied is not None
        self.assertEqual(asked["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_hook_p95_stays_under_100ms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = _payload("pytest && git push origin main", tmp)
            samples: list[float] = []
            for _ in range(40):
                started = time.perf_counter()
                decide(payload, factory())
                samples.append(time.perf_counter() - started)
        samples.sort()
        p95 = samples[int(0.95 * (len(samples) - 1))]
        self.assertLess(p95, 0.1)
