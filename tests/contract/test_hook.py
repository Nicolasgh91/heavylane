"""`classify` y el hook de Claude Code, desde afuera."""

from __future__ import annotations

import json
import os
import subprocess
import time
import unittest
from pathlib import Path
from typing import Any

from support import BIN, call, environment, events, queue, write_config

FORMATS = os.environ["HEAVYLANE_FORMATS_BIN"]


class RecordedTests(unittest.TestCase):
    """Dos mil comandos al azar, con lo que respondía la versión en Python."""

    recorded = json.loads(Path(__file__).with_name("commands.json").read_text(encoding="utf-8"))

    def _probe(self, name: str, inputs: list[str]) -> list[Any]:
        lines = "\n".join(f"{name} {text.encode().hex()}" for text in inputs)
        done = subprocess.run([FORMATS], input=lines, capture_output=True, text=True, check=True)
        return [json.loads(line) for line in done.stdout.splitlines()]

    def test_classify(self) -> None:
        cases = self.recorded["classify"]
        self.assertEqual(len(cases), 1000)
        found = self._probe("classify", [text for text, _ in cases])
        for (text, expected), ours in zip(cases, found, strict=True):
            self.assertEqual(ours, expected, repr(text))

    def test_restricted(self) -> None:
        cases = self.recorded["restricted"]
        self.assertEqual(len(cases), 1000)
        inputs = [json.dumps({"command": text, "rules": rules}) for text, rules, _ in cases]
        for (text, rules, expected), ours in zip(
            cases, self._probe("restricted", inputs), strict=True
        ):
            self.assertEqual(ours, expected, f"{text!r} {rules}")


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
