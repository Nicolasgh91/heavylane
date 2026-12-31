"""Carga de reglas. No ejecuta nada."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Rule:
    id: str
    argv: tuple[str, ...] = ()
    command: str = ""
    any_arg: str = ""


@dataclass(frozen=True)
class Rules:
    wrappers: tuple[str, ...]
    items: tuple[Rule, ...]


def load_default() -> Rules:
    raw = Path(__file__).with_name("default_rules.toml").read_text(encoding="utf-8")
    return parse_rules(tomllib.loads(raw))


def parse_rules(raw: dict[str, Any], extra: tuple[Rule, ...] = ()) -> Rules:
    wrappers = raw.get("wrappers", [])
    if not isinstance(wrappers, list) or not all(isinstance(item, str) for item in wrappers):
        raise ValueError("wrappers must be a list of strings")
    items: list[Rule] = []
    for index, entry in enumerate(raw.get("rule", [])):
        if not isinstance(entry, dict):
            raise ValueError("rule must be a table")
        items.append(_rule(entry, f"rule-{index}"))
    items.extend(extra)
    return Rules(tuple(wrappers), tuple(items))


def extra_from_config(entries: tuple[dict[str, object], ...]) -> tuple[Rule, ...]:
    found: list[Rule] = []
    for index, entry in enumerate(entries):
        found.append(_rule(entry, f"config-{index}"))
    return tuple(found)


def _rule(entry: dict[str, Any], fallback: str) -> Rule:
    ident = entry.get("id", fallback)
    if not isinstance(ident, str) or not ident:
        raise ValueError("rule id must be a string")
    argv_raw = entry.get("argv", [])
    if argv_raw and (
        not isinstance(argv_raw, list) or not all(isinstance(part, str) for part in argv_raw)
    ):
        raise ValueError("rule argv must be a list of strings")
    command = entry.get("command", "")
    any_arg = entry.get("any_arg", "")
    if not isinstance(command, str) or not isinstance(any_arg, str):
        raise ValueError("rule command and any_arg must be strings")
    argv = tuple(argv_raw) if isinstance(argv_raw, list) else ()
    if not argv and not (command and any_arg):
        raise ValueError("rule needs argv or command plus any_arg")
    return Rule(ident, argv, command, any_arg)
