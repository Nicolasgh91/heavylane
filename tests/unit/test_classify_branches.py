"""Ramas del clasificador, el lexer y las reglas que la tabla feliz no toca."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from heavylane.classify.classifier import classify
from heavylane.classify.lexer import parse
from heavylane.classify.rules import parse_rules
from heavylane.storage.history import append_to


class ClassifyBranchTests(unittest.TestCase):
    def test_subshell_and_wrappers_with_flags(self) -> None:
        self.assertEqual(classify("(ls)").verdict, "safe")
        self.assertEqual(classify("npx --yes jest").verdict, "heavy")
        self.assertEqual(classify("env -u FOO pytest").verdict, "heavy")
        self.assertEqual(classify("nice -n 10 pytest").verdict, "heavy")
        self.assertEqual(classify("nice -5 pytest").verdict, "heavy")
        self.assertEqual(classify("timeout -k 1 5 pytest").verdict, "heavy")
        self.assertEqual(classify("command -- pytest").verdict, "heavy")
        self.assertEqual(classify("heavylane").verdict, "silent")
        self.assertEqual(classify("heavylane status").verdict, "silent")

    def test_nested_deny_and_unknown(self) -> None:
        self.assertEqual(classify("echo $(HEAVYLANE_X=1 ls)").verdict, "deny_env")
        self.assertEqual(classify("echo $(echo `x`)").verdict, "unknown")
        self.assertEqual(classify("FOO=1").verdict, "unknown")

    def test_command_plus_any_arg_rule(self) -> None:
        found = classify(
            "tool --heavy",
            extra=({"command": "tool", "any_arg": "--heavy"},),
        )
        self.assertEqual(found.verdict, "heavy")
        self.assertEqual(
            classify("tool --light", extra=({"command": "tool", "any_arg": "--heavy"},)).verdict,
            "safe",
        )

    def test_invalid_rules_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_rules({"wrappers": "env"})
        with self.assertRaises(ValueError):
            parse_rules({"rule": ["x"]})
        with self.assertRaises(ValueError):
            parse_rules({"rule": [{"id": ""}]})
        with self.assertRaises(ValueError):
            parse_rules({"rule": [{"argv": [1]}]})
        with self.assertRaises(ValueError):
            parse_rules({"rule": [{"command": 1, "any_arg": "x"}]})

    def test_lexer_rejects_broken_groups_and_deep_nesting(self) -> None:
        self.assertTrue(parse("(ls").unknown)
        self.assertTrue(parse("echo $(pytest").unknown)
        self.assertTrue(parse("bash -c").unknown)
        deep = "echo $(echo $(echo $(echo $(echo $(pytest)))))"
        self.assertTrue(parse(deep).unknown)
        self.assertTrue(parse("echo >").unknown)
        self.assertFalse(parse("echo hi > out").unknown)
        self.assertFalse(parse("(pytest)").unknown)
        self.assertEqual(classify("(pytest)").verdict, "heavy")

    def test_append_to_writes_history(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            append_to(Path(tmp) / "state", {"event": "command_classified"})
            text = (Path(tmp) / "state" / "history.jsonl").read_text(encoding="utf-8")
        self.assertIn("command_classified", text)

    def test_append_to_rejects_a_bad_state_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state"
            path.mkdir(mode=0o755)
            with self.assertRaises(OSError):
                append_to(path, {"event": "x"})
