"""Lexer, reglas y sugerencia de prefijo."""

from __future__ import annotations

import unittest

from heavylane.classify.classifier import classify, suggest
from heavylane.classify.lexer import parse
from heavylane.classify.rules import extra_from_config, load_default, parse_rules


class LexerTests(unittest.TestCase):
    def test_quotes_keep_operators_inside_the_word(self) -> None:
        parsed = parse("echo 'a && b'")
        self.assertFalse(parsed.unknown)
        self.assertEqual(parsed.segments[0].argv, ("echo", "a && b"))

    def test_assignment_is_not_argv0(self) -> None:
        parsed = parse("FOO=1 pytest")
        self.assertEqual(parsed.segments[0].assignments, ("FOO",))
        self.assertEqual(parsed.segments[0].argv, ("pytest",))

    def test_unsupported_syntax_is_unknown(self) -> None:
        self.assertTrue(parse("echo `pytest`").unknown)
        self.assertTrue(parse("cat <<EOF").unknown)


class RuleTests(unittest.TestCase):
    def test_default_rules_load(self) -> None:
        loaded = load_default()
        self.assertIn("timeout", loaded.wrappers)
        self.assertTrue(any(rule.id == "pytest" for rule in loaded.items))

    def test_user_rule_marks_terraform_apply(self) -> None:
        extra = extra_from_config(({"argv": ["terraform", "apply"]},))
        found = classify("terraform apply", extra=({"argv": ["terraform", "apply"]},))
        self.assertEqual(found.verdict, "heavy")
        self.assertEqual(extra[0].argv, ("terraform", "apply"))

    def test_rule_needs_a_matcher(self) -> None:
        with self.assertRaises(ValueError):
            parse_rules({"rule": [{"id": "empty"}]})


class SuggestTests(unittest.TestCase):
    def test_prefix_stays_in_front_of_the_wrapper(self) -> None:
        found = classify("timeout 300 pytest")
        self.assertEqual(
            suggest("timeout 300 pytest", found, "10m"),
            "heavylane run --max-wait 10m -- timeout 300 pytest",
        )

    def test_prefix_covers_only_the_heavy_segment(self) -> None:
        command = "pytest && git push origin main"
        found = classify(command)
        self.assertEqual(
            suggest(command, found, "10m"),
            "heavylane run --max-wait 10m -- pytest && git push origin main",
        )
