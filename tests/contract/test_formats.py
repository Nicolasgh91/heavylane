"""JSON, TOML y SHA-256 propios contra los de Python, con miles de entradas al azar."""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import subprocess
import sys
import tomllib
import unittest
from collections.abc import Callable
from typing import Any

FORMATS = os.environ["HEAVYLANE_FORMATS_BIN"]
SEED = 20261231
CASES = 30_000
INT64 = range(-(2**63), 2**63)

JSON_SEEDS = [
    '{"a":[1,-2,3.5e3,true,false,null],"b":{"c":"\\u00f1\\ud83d\\ude00\\n\\"\\\\/"}}',
    '[0,-0,0.0,1E+2,1e-2,123456789012345678901234567890,"",{},[]]',
    ' { "ñ" : "día" , "x":"\\b\\f\\r\\t" } ',
]
TOML_SEEDS = [
    'version = 1\n[scheduler]\nslots = 2 # dos\npoll_interval = "200ms"\n'
    '[limits]\ntimeout = "1h"\n',
    "[[hook.heavy]]\nargv = [\"a\", 'b', \"\"\"c\n\"\"\", '''d''']\n"
    '[[hook.heavy]]\ncommand = "x"\n',
    "a.b.c = 1\na.d = {e = 1, f.g = [1, 2,\n 3, ]}\n[x.y]\nz = 0x_1\n[x]\nw = 1_000\n",
    's = """\\\n   uno \\\n  dos\\u00f1\\U0001F600"""\nt = \'C:\\x\'\nu = "\\t\\"\\\\"\n',
    "f = [1.5, -0.0, 1e3, 6.02_2e-2, +1, inf, -inf, nan, 0xFF, 0o17, 0b101]\n"
    "\"k k\" = true\n'q'.r = false\n",
]
PIECES = [
    *"abx019-+_.,:=#'\"\\/{}[]() \t\n\r\x00\x1f\x7fñ😀eEnulltf",
    *['"""', "'''", "[[", "]]", "\r\n", "\\u0041", "\\ud800", "\\n", "1e5", "0x1F", "true"],
    *["a.b", "= 1\n", "[a]\n", "[a.b]\n"],
]


def mutated(rng: random.Random, seeds: list[str]) -> str:
    text = rng.choice(seeds)
    for _ in range(rng.randint(1, 5)):
        at, size = rng.randint(0, len(text)), rng.choice([0, 0, 1, 1, 2, 5, 12])
        other = rng.choice(seeds)
        start = rng.randint(0, len(other))
        piece = rng.choice([rng.choice(PIECES), "", other[start : start + rng.randint(1, 15)]])
        text = text[:at] + piece + text[at + size :]
    return text


def tagged(value: Any) -> Any:
    """El valor con su tipo. Falla si trae algo que Heavylane no admite."""
    match value:
        case None:
            return ["n", 0]
        case bool():
            return ["b", value]
        case int():
            return ["i", value]
        case float():
            return ["f", value]
        case str():
            # Una mitad suelta de un par UTF-16 no es texto: Heavylane la reemplaza.
            return ["s", re.sub("[\ud800-\udfff]", "\ufffd", value)]
        case list():
            return ["a", [tagged(item) for item in value]]
        case dict():
            return ["t", {tagged(key)[1]: tagged(item) for key, item in value.items()}]
    raise ValueError(f"no se admite: {value!r}")


def same(ours: Any, theirs: Any) -> bool:
    if ours is None or theirs is None:
        return ours is theirs
    (kind, mine), (other_kind, other) = ours, theirs
    if kind == "f":
        number = float(mine)
        if math.isnan(number):
            return isinstance(other, float) and math.isnan(other)
        # En JSON, un entero que no entra en 64 bits se lee como decimal.
        big = other_kind == "i" and other not in INT64
        return (other_kind == "f" or big) and number == float(other)
    if kind != other_kind:
        return False
    if kind == "a":
        return len(mine) == len(other) and all(map(same, mine, other))
    if kind == "t":
        return mine.keys() == other.keys() and all(same(mine[key], other[key]) for key in mine)
    return bool(mine == other)


def has_big_int(value: Any) -> bool:
    kind, inner = value
    if kind == "i":
        return inner not in INT64
    children = inner if kind == "a" else inner.values() if kind == "t" else ()
    return any(map(has_big_int, children))


def python_json(text: str) -> Any:
    def refuse(name: str) -> None:
        raise ValueError(name)

    return tagged(json.loads(text, parse_constant=refuse))


def python_toml(text: str) -> Any:
    found = tagged(tomllib.loads(text))
    if has_big_int(found):
        raise ValueError("no entra en 64 bits")
    return found


class FormatTests(unittest.TestCase):
    def _ours(self, lines: list[str]) -> list[Any]:
        done = subprocess.run(
            [FORMATS], input="\n".join(lines), capture_output=True, text=True, check=True
        )
        return [json.loads(line) for line in done.stdout.splitlines()]

    def _compare(self, name: str, seeds: list[str], reference: Callable[[str], Any]) -> None:
        rng = random.Random(SEED)
        texts = [*seeds, *(mutated(rng, seeds) for _ in range(CASES))]
        ours = self._ours([f"{name} {text.encode().hex()}" for text in texts])
        self.assertEqual(len(ours), len(texts))
        valid = 0
        for text, mine in zip(texts, ours, strict=True):
            try:
                theirs = reference(text)
            except ValueError:
                theirs = None
            valid += theirs is not None
            self.assertTrue(same(mine, theirs), f"{text!r}\nRust: {mine}\nPython: {theirs}")
        # Si casi todo fuera inválido, la prueba no diría nada.
        self.assertGreater(valid, CASES // 20)
        self.assertLess(valid, CASES * 19 // 20)

    def test_json(self) -> None:
        self._compare("json", JSON_SEEDS, python_json)

    def test_toml(self) -> None:
        # Desde Python 3.15, tomllib lee TOML 1.1. Heavylane lee 1.0.
        self.assertLess(sys.version_info, (3, 15), "para comparar hace falta Python 3.11 a 3.14")
        self._compare("toml", TOML_SEEDS, python_toml)

    def test_sha256(self) -> None:
        rng = random.Random(SEED)
        blobs = [
            rng.randbytes(size)
            for size in [*range(300), *(rng.randint(300, 5000) for _ in range(500))]
        ]
        ours = self._ours([f"sha256 {blob.hex()}" for blob in blobs])
        self.assertEqual(ours, [hashlib.sha256(blob).hexdigest() for blob in blobs])
