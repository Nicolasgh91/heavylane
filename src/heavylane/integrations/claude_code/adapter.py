"""Adaptador del hook. No conoce la cola."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from heavylane.classify.classifier import (
    DENY_ENV,
    HEAVY,
    SILENT,
    UNKNOWN,
    Classification,
    classify,
    suggest,
)
from heavylane.config import Config, ConfigError, load, state_dir
from heavylane.integrations.claude_code.permissions import command_is_restricted, load_rules
from heavylane.storage import history

MAX_INPUT = 1024 * 1024

PRINT_CONFIG = """\
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "heavylane hook claude-code"
          }
        ]
      }
    ]
  }
}
"""


def main(argv: list[str]) -> int:
    if argv == ["--print-config"]:
        sys.stdout.write(PRINT_CONFIG)
        return 0
    if argv:
        sys.stderr.write("heavylane: usage: heavylane hook claude-code [--print-config]\n")
        return 125
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        return 0
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return 0
    if not isinstance(payload, dict):
        return 0
    decision = decide(payload)
    if decision is None:
        return 0
    sys.stdout.write(json.dumps(decision, separators=(",", ":")) + "\n")
    return 0


def decide(payload: dict[str, Any], config: Config | None = None) -> dict[str, Any] | None:
    if payload.get("tool_name") != "Bash":
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    command = tool_input.get("command")
    if not isinstance(command, str) or not command:
        return None
    try:
        loaded = config if config is not None else load()
    except ConfigError:
        return None
    found = classify(command, extra=loaded.hook_heavy)
    cwd = Path(str(payload.get("cwd") or "."))
    rules = load_rules(cwd, Path.home())
    _emit(found, command)
    return _decision(command, found, loaded, rules)


def _decision(
    command: str,
    found: Classification,
    config: Config,
    rules: tuple[str, ...],
) -> dict[str, Any] | None:
    if found.verdict == DENY_ENV:
        return _deny("Heavylane niega un segmento que asigna HEAVYLANE_*.")
    if found.wrapped:
        inner = found.inner_command
        if not inner or command_is_restricted(inner, rules):
            return _deny(
                "El comando interior ya está negado o en ask. heavylane run no lo envuelve."
            )
        return None
    if found.verdict == SILENT:
        return None
    segment = command[found.start : found.end].strip() if found.verdict == HEAVY else command
    if found.verdict == HEAVY and (
        command_is_restricted(segment, rules) or command_is_restricted(command, rules)
    ):
        return None
    if found.verdict == HEAVY and found.nested:
        return _deny(
            "Hay un comando pesado dentro de bash -c o $(…). "
            "Sacalo a un segmento propio y anteponé heavylane run --."
        )
    if found.verdict == HEAVY:
        wait = _wait_text(config.hook_max_wait)
        suggested = suggest(command, found, wait)
        return _deny("Comando pesado. Reintentá con run_in_background y este comando: " + suggested)
    if found.verdict == UNKNOWN:
        if config.hook_unknown == "allow":
            return None
        if config.hook_unknown == "ask":
            return _ask("Heavylane no pudo clasificar el comando.")
        return _deny("Heavylane no pudo clasificar el comando.")
    return None


def _deny(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _ask(reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }


def _wait_text(seconds: float) -> str:
    total = int(seconds)
    if total % 60 == 0:
        return f"{total // 60}m"
    return f"{total}s"


def _emit(found: Classification, command: str) -> None:
    del command
    try:
        history.append_to(
            state_dir(),
            {"event": "command_classified", "verdict": found.verdict, "rule": found.rule_id},
        )
    except OSError:
        return
