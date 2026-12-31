"""Hook de Claude Code: INV-11, permisos y latencia."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from heavylane.config import factory
from heavylane.integrations.claude_code.adapter import decide
from heavylane.integrations.claude_code.permissions import (
    command_is_restricted,
    load_rules,
    matches_any,
    rule_matches,
    strip_for_match,
)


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

    def test_wrapper_is_stripped_before_the_rule_match(self) -> None:
        self.assertEqual(strip_for_match(("timeout", "30", "pytest"), ()), "pytest")
        self.assertTrue(command_is_restricted("timeout 30 pytest", ("Bash(pytest *)",)))
        self.assertTrue(command_is_restricted("FOO=1 pytest", ("Bash(pytest *)",)))

    def test_git_root_local_settings_are_read_from_a_subdirectory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".git").mkdir()
            nested = root / "src"
            nested.mkdir()
            folder = root / ".claude"
            folder.mkdir()
            (folder / "settings.local.json").write_text(
                json.dumps({"permissions": {"deny": ["Bash(pytest *)"]}}),
                encoding="utf-8",
            )
            rules = load_rules(
                nested,
                root / "home",
                managed_root=root / "managed",
                cli_argv=[],
            )
        self.assertTrue(command_is_restricted("pytest", rules))

    def test_compound_and_substitution_match_an_inner_deny(self) -> None:
        rules = ("Bash(pytest *)",)
        self.assertTrue(command_is_restricted("ls && pytest -q", rules))
        self.assertTrue(command_is_restricted('echo "$(pytest -q)"', rules))
        self.assertFalse(command_is_restricted("ls && git status", rules))

    def test_xargs_with_flags_is_not_stripped(self) -> None:
        self.assertEqual(strip_for_match(("xargs", "pytest"), ()), "pytest")
        self.assertEqual(strip_for_match(("xargs", "-n1", "pytest"), ()), "xargs -n1 pytest")
        self.assertEqual(strip_for_match(("command", "-v", "pytest"), ()), "command -v pytest")

    def test_managed_settings_are_read_from_the_injected_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            managed = root / "managed"
            managed.mkdir()
            (managed / "managed-settings.json").write_text(
                json.dumps({"permissions": {"deny": ["Bash(pytest *)"]}}),
                encoding="utf-8",
            )
            rules = load_rules(root, root / "home", managed_root=managed, cli_argv=[])
        self.assertTrue(command_is_restricted("timeout 30 pytest", rules))

    def test_unreadable_managed_settings_count_as_a_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            managed = root / "managed"
            managed.mkdir()
            (managed / "managed-settings.json").write_text("{", encoding="utf-8")
            rules = load_rules(root, root / "home", managed_root=managed, cli_argv=[])
        self.assertTrue(matches_any("pytest", rules))

    def test_cli_deny_flags_are_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rules = load_rules(
                root,
                root / "home",
                managed_root=root / "managed",
                cli_argv=["claude", "--disallowed-tools", "Bash(pytest *)", "Edit"],
            )
        self.assertTrue(command_is_restricted("pytest -q", rules))

    def test_cli_settings_inline_json_is_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload = json.dumps({"permissions": {"ask": ["Bash(pytest *)"]}})
            rules = load_rules(
                root,
                root / "home",
                managed_root=root / "managed",
                cli_argv=["claude", "--settings", payload],
            )
        self.assertTrue(command_is_restricted("pytest", rules))

    def test_unreadable_settings_count_as_a_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".claude"
            path.mkdir()
            (path / "settings.json").write_text("{", encoding="utf-8")
            rules = load_rules(
                Path(tmp),
                Path(tmp) / "home",
                managed_root=Path(tmp) / "managed",
                cli_argv=[],
            )
        self.assertTrue(matches_any("pytest", rules))


def _point_claude_home(root: str) -> tuple[str | None, str | None]:
    previous = (os.environ.get("HOME"), os.environ.get("CLAUDE_CONFIG_DIR"))
    os.environ["HOME"] = root
    os.environ["CLAUDE_CONFIG_DIR"] = str(Path(root) / ".claude")
    return previous


def _restore_claude_home(previous: tuple[str | None, str | None]) -> None:
    home, config_dir = previous
    if home is None:
        os.environ.pop("HOME", None)
    else:
        os.environ["HOME"] = home
    if config_dir is None:
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
    else:
        os.environ["CLAUDE_CONFIG_DIR"] = config_dir


class HookTests(unittest.TestCase):
    def setUp(self) -> None:
        self._home = tempfile.TemporaryDirectory()
        self._previous_home = _point_claude_home(self._home.name)
        self._argv = patch(
            "heavylane.integrations.claude_code.permissions._claude_argv",
            return_value=[],
        )
        self._managed = patch(
            "heavylane.integrations.claude_code.permissions._managed_paths",
            return_value=[],
        )
        self._argv.start()
        self._managed.start()

    def tearDown(self) -> None:
        self._managed.stop()
        self._argv.stop()
        _restore_claude_home(self._previous_home)
        self._home.cleanup()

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
            previous = _point_claude_home(tmp)
            try:
                decision = decide(_payload("pytest -q", tmp), factory())
            finally:
                _restore_claude_home(previous)
        self.assertIsNone(decision)

    def test_wrapped_command_behind_timeout_is_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_settings(Path(tmp), ["Bash(pytest *)"])
            previous = _point_claude_home(tmp)
            try:
                first = decide(_payload("timeout 30 pytest", tmp), factory())
                retry = decide(
                    _payload("heavylane run --max-wait 10m -- timeout 30 pytest", tmp),
                    factory(),
                )
            finally:
                _restore_claude_home(previous)
        self.assertIsNone(first)
        assert retry is not None
        self.assertEqual(retry["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_wrapped_denied_command_is_denied(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_settings(Path(tmp), ["Bash(git push *)"])
            previous = _point_claude_home(tmp)
            try:
                decision = decide(
                    _payload("heavylane run -- git push origin main", tmp),
                    factory(),
                )
            finally:
                _restore_claude_home(previous)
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
