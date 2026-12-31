"""Reglas deny y ask de settings.json."""

from __future__ import annotations

import json
import re
from pathlib import Path


def settings_paths(cwd: Path, home: Path) -> tuple[Path, Path, Path]:
    return (
        home / ".claude" / "settings.json",
        cwd / ".claude" / "settings.json",
        cwd / ".claude" / "settings.local.json",
    )


def load_rules(cwd: Path, home: Path) -> tuple[str, ...]:
    found: list[str] = []
    for path in settings_paths(cwd, home):
        found.extend(_read_rules(path))
    return tuple(found)


def matches_any(command: str, rules: tuple[str, ...]) -> bool:
    return any(rule_matches(rule, command) for rule in rules)


def rule_matches(rule: str, command: str) -> bool:
    text = rule.strip()
    if text in {"Bash", "Bash(*)"}:
        return True
    if not text.startswith("Bash(") or not text.endswith(")"):
        return text == "*" or text.startswith("Bash")
    pattern = text[5:-1]
    if not pattern:
        return True
    if pattern.endswith(":*"):
        pattern = pattern[:-2] + " *"
    return _glob(pattern, command.strip())


def _read_rules(path: Path) -> list[str]:
    if not path.is_file():
        return []
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ["*"]
    if not isinstance(loaded, dict):
        return ["*"]
    permissions = loaded.get("permissions", {})
    if permissions in ({}, None):
        return []
    if not isinstance(permissions, dict):
        return ["*"]
    found: list[str] = []
    for key in ("deny", "ask"):
        items = permissions.get(key, [])
        if items in (None, []):
            continue
        if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
            return ["*"]
        found.extend(items)
    return found


def _glob(pattern: str, command: str) -> bool:
    if pattern.endswith(" *") and pattern.count("*") == 1:
        prefix = pattern[:-2]
        return command == prefix or command.startswith(prefix + " ")
    regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
    return re.fullmatch(regex, command) is not None
