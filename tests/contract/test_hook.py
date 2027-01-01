"""`classify` y el hook de Claude Code: contra la versión en Python y desde afuera."""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import time
import unittest
from pathlib import Path
from typing import Any

from support import BIN, SOURCE, call, environment, events, queue, write_config

sys.path.insert(0, str(SOURCE))

from heavylane.classify.classifier import Classification, classify, suggest  # noqa: E402
from heavylane.classify.lexer import Segment, parse  # noqa: E402
from heavylane.integrations.claude_code.permissions import command_is_restricted  # noqa: E402

FORMATS = os.environ["HEAVYLANE_FORMATS_BIN"]
SEED = 20270101
CASES = 30_000

WORDS = [
    *[
        "pytest",
        "make",
        "test",
        "build",
        "npm",
        "run",
        "cargo",
        "ls",
        "git",
        "push",
        "echo",
        "jest",
    ],
    *[
        "timeout",
        "300",
        "-k",
        "5",
        "nice",
        "-n",
        "env",
        "-u",
        "FOO",
        "A=1",
        "nohup",
        "time",
        "command",
    ],
    *[
        "uv",
        "poetry",
        "npx",
        "--yes",
        "python3",
        "-m",
        "/usr/bin/pytest",
        "xargs",
        "stdbuf",
        "-o",
        "-v",
    ],
    *["bash -c 'pytest -q'", "sh -c 'ls; make test'", 'bash -c "echo $(pytest)"', "bash", "-c"],
    *[
        "$(pytest)",
        "$(ls)",
        '"$(make test)"',
        "(pytest)",
        "(ls)",
        "> out",
        "2>&1",
        "< in",
        "'a b'",
        '"c d"',
    ],
]
JOINERS = [" ", " ", " ", " ", " ", " ", " && ", "; ", " | ", " || ", "\n", " & ", "  "]
NOISE = [*"'\"`$()<>|&;\\= \t\nñ-", "$(", "<<", ";;", "|&"]
RULES = [
    *["Bash(pytest *)", "Bash(git push:*)", "Bash(ls)", "Bash(make * test)", "Bash(npm *)", "Edit"],
    *["Bash(* push)", "Bash(echo)", "Bash(cargo*)", "Bash(git)", "Read(x)", "Bash(*a*b*)"],
]


def command(rng: random.Random) -> str:
    text = rng.choice(WORDS)
    for _ in range(rng.randint(0, 7)):
        text += rng.choice(JOINERS) + rng.choice(WORDS)
    for _ in range(rng.choice([0, 0, 0, 1, 2])):
        at = rng.randint(0, len(text))
        text = text[:at] + rng.choice(NOISE) + text[at + rng.choice([0, 1]) :]
    return text


def probe(name: str, inputs: list[str]) -> list[Any]:
    lines = "\n".join(f"{name} {text.encode().hex()}" for text in inputs)
    done = subprocess.run([FORMATS], input=lines, capture_output=True, text=True, check=True)
    return [json.loads(line) for line in done.stdout.splitlines()]


def levels(segments: tuple[Segment, ...]) -> int:
    return max((1 + levels(segment.inner) for segment in segments), default=0)


def describe(text: str, found: Classification) -> list[Any]:
    wanted = suggest(text, found, "10m") if found.verdict == "heavy" else ""
    return [found.verdict, found.rule_id, found.nested and found.verdict == "heavy", wanted]


class SameAsPythonTests(unittest.TestCase):
    def test_classify(self) -> None:
        rng = random.Random(SEED)
        texts = [command(rng) for _ in range(CASES)]
        seen: dict[str, int] = {}
        for text, ours in zip(texts, probe("classify", texts), strict=True):
            # Python solo mira un nivel adentro de otro comando. Rust los mira todos.
            if levels(parse(text).segments) > 2:
                continue
            theirs = describe(text, classify(text))
            self.assertEqual(ours, theirs, repr(text))
            seen[theirs[0]] = seen.get(theirs[0], 0) + 1
        for verdict in ("safe", "heavy", "unknown"):
            self.assertGreater(seen[verdict], CASES // 50, seen)

    def test_restricted(self) -> None:
        rng = random.Random(SEED)
        cases = [(command(rng), rng.sample(RULES, rng.randint(0, 4))) for _ in range(CASES)]
        inputs = [json.dumps({"command": text, "rules": rules}) for text, rules in cases]
        seen = {True: 0, False: 0}
        for (text, rules), ours in zip(cases, probe("restricted", inputs), strict=True):
            theirs = command_is_restricted(text, tuple(rules))
            self.assertEqual(ours, theirs, f"{text!r} {rules}")
            seen[theirs] += 1
        self.assertGreater(min(seen.values()), CASES // 50, seen)

    def test_factory_rules_are_the_same_file(self) -> None:
        name = Path("classify") / "default_rules.toml"
        ours = (SOURCE / name).read_bytes()
        self.assertEqual(ours, (SOURCE / "heavylane" / name).read_bytes())


class HookTests(unittest.TestCase):
    def _hook(self, home: str, payload: Any, settings: dict[str, Any] | None = None) -> Any:
        """Lo que responde el hook, o `None` si calla."""
        folder = Path(home) / "claude"
        folder.mkdir(exist_ok=True)
        (folder / "settings.json").write_text(json.dumps(settings or {}), encoding="utf-8")
        done = subprocess.run(
            [BIN, "hook", "claude-code"],
            check=False,
            capture_output=True,
            text=True,
            input=payload if isinstance(payload, str) else json.dumps(payload),
            env=environment(home) | {"CLAUDE_CONFIG_DIR": str(folder)},
            timeout=10,
        )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return json.loads(done.stdout)["hookSpecificOutput"] if done.stdout else None

    def _ask(self, home: str, text: str, deny: list[str] | None = None) -> Any:
        payload = {"tool_name": "Bash", "cwd": home, "tool_input": {"command": text}}
        return self._hook(home, payload, {"permissions": {"deny": deny or []}})

    def test_heavy_is_denied_and_safe_is_silent(self) -> None:
        with queue() as (home, _):
            answer = self._ask(home, "cd ñandú && pytest -q")
            self.assertEqual(answer["hookEventName"], "PreToolUse")
            self.assertEqual(answer["permissionDecision"], "deny")
            wanted = "cd ñandú && heavylane run --max-wait 10m -- pytest -q"
            self.assertTrue(answer["permissionDecisionReason"].endswith(wanted))
            self.assertIsNone(self._ask(home, "ls"))
            self.assertIsNone(self._ask(home, wanted))

    def test_a_forbidden_command_cannot_hide_in_heavylane(self) -> None:
        with queue() as (home, _):
            for text in (
                "heavylane run -- git push",
                "heavylane run -- pytest && heavylane run -- git push",
                "heavylane run -- bash -c 'git push'",
                "echo $(heavylane run -- git push)",
                "heavylane run -- git push; echo `date`",
            ):
                answer = self._ask(home, text, ["Bash(git push *)"])
                self.assertEqual(answer["permissionDecision"], "deny", text)
                self.assertIsNone(
                    self._ask(home, text.replace("git push", "git status; true")), text
                )

    def test_what_it_cannot_read_does_not_block_anyone(self) -> None:
        with queue() as (home, _):
            for payload in (
                "",
                "{",
                "[]",
                "{}",
                {"tool_name": "Edit", "tool_input": {"command": "pytest"}},
                {"tool_name": "Bash", "tool_input": {}},
                {"tool_name": "Bash", "tool_input": {"command": 1}},
                {"tool_name": "Bash", "tool_input": {"command": ""}},
                json.dumps({"tool_name": "Bash", "tool_input": {"command": "pytest " * 200_000}}),
            ):
                self.assertIsNone(self._hook(home, payload), str(payload)[:80])
            write_config(home, "nope")
            self.assertIsNone(self._ask(home, "pytest"))

    def test_the_history_never_has_the_command(self) -> None:
        with queue() as (home, _):
            self._ask(home, "pytest secreto-9f3a")
            (event,) = events(home)
            self.assertEqual(
                (event["event"], event["verdict"], event["rule"]),
                ("command_classified", "heavy", "pytest"),
            )
            text = (Path(home) / "state" / "history.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("secreto", text)

    def test_p95_is_under_100_ms(self) -> None:
        with queue() as (home, _):
            samples = []
            for _ in range(40):
                started = time.perf_counter()
                self._ask(home, "pytest && git push origin main")
                samples.append(time.perf_counter() - started)
            self.assertLess(sorted(samples)[int(0.95 * (len(samples) - 1))], 0.1)

    def test_classify_command(self) -> None:
        with queue() as (home, _):
            self.assertEqual(call(["classify", "--", "make", "test"], home).stdout, "heavy\n")
            done = call(["classify", "--json", "--", "echo $(pytest)"], home)
            self.assertEqual(
                json.loads(done.stdout), {"verdict": "heavy", "rule": "pytest", "nested": True}
            )
            write_config(home, '[[hook.heavy]]\nargv = ["terraform", "apply"]\n')
            self.assertEqual(call(["classify", "--", "terraform apply"], home).stdout, "heavy\n")
            write_config(home, '[[hook.heavy]]\ncommand = "x"\n')
            self.assertEqual(call(["classify", "--", "ls"], home).returncode, 125)
