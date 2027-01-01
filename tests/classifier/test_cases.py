"""Tabla de casos del clasificador y entradas que no deben romper el lexer."""

from __future__ import annotations

import json
import random
import unittest
from pathlib import Path

from heavylane.classify.classifier import classify
from heavylane.classify.lexer import parse

CASES = Path(__file__).with_name("cases.json")


class ClassifierCases(unittest.TestCase):
    def test_cases_json(self) -> None:
        rows = json.loads(CASES.read_text(encoding="utf-8"))
        for row in rows:
            found = classify(row["command"])
            self.assertEqual(found.verdict, row["verdict"], msg=row["command"])
            if "nested" in row:
                self.assertEqual(found.nested, row["nested"], msg=row["command"])

    def test_random_input_does_not_crash(self) -> None:
        rng = random.Random(3)
        alphabet = "abc|&;$'\"`()<>\\\n\t =-"
        for _ in range(200):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
            parse(text)
            classify(text)
