"""Reglas deny y ask de settings.json."""

from __future__ import annotations

import json
import os
import plistlib
import pwd
import re
import subprocess
import sys
from pathlib import Path

from heavylane.classify.lexer import Segment, parse

_WRAPPERS = {"timeout", "time", "nice", "nohup", "stdbuf", "command", "builtin", "noglob"}
_TIMEOUT_FLAGS_WITH_VALUE = {"-k", "--kill-after", "-s", "--signal"}
_STDBUF_FLAGS_WITH_VALUE = {"-i", "-o", "-e", "--input", "--output", "--error"}
_DISALLOWED_FLAGS = {"--disallowedTools", "--disallowed-tools"}
_SETTINGS_LIMIT = 2 * 1024 * 1024
_WALK = object()


def settings_paths(
    cwd: Path,
    home: Path,
    managed_root: Path | None = None,
) -> tuple[Path, ...]:
    found = [
        _user_settings(home),
        _config_dir(home) / "remote-settings.json",
        cwd / ".claude" / "settings.json",
        cwd / ".claude" / "settings.local.json",
    ]
    root = git_root(cwd)
    if root is not None:
        local = root / ".claude" / "settings.local.json"
        if local not in found:
            found.append(local)
    found.extend(_managed_paths(managed_root))
    found.extend(_managed_plists())
    return tuple(found)


def load_rules(
    cwd: Path,
    home: Path,
    *,
    managed_root: Path | None = None,
    cli_argv: list[str] | None | object = _WALK,
) -> tuple[str, ...]:
    found: list[str] = []
    for path in settings_paths(cwd, home, managed_root):
        found.extend(_read_source(path))
    argv = _claude_argv() if cli_argv is _WALK else cli_argv
    if argv is None:
        found.append("*")
    elif isinstance(argv, list):
        found.extend(_cli_rules(argv, cwd))
    return tuple(found)


def matches_any(command: str, rules: tuple[str, ...]) -> bool:
    return command_is_restricted(command, rules)


def command_is_restricted(command: str, rules: tuple[str, ...]) -> bool:
    if not rules:
        return False
    if any(_blanket(rule) for rule in rules):
        return True
    parsed = parse(command)
    if parsed.unknown:
        return True
    return any(_segment_restricted(segment, rules) for segment in parsed.segments)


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


def git_root(start: Path) -> Path | None:
    try:
        current = start.resolve()
    except OSError:
        return None
    for path in (current, *current.parents):
        marker = path / ".git"
        if marker.is_dir():
            return path
        if marker.is_file():
            return _worktree_root(marker) or path
    return None


def strip_for_match(argv: tuple[str, ...], assignments: tuple[str, ...]) -> str:
    del assignments
    current = list(argv)
    changed = True
    while current and changed:
        changed = False
        name = Path(current[0]).name
        if name == "command" and len(current) >= 2 and current[1] in {"-v", "-V"}:
            break
        if name in _WRAPPERS:
            current = _strip_wrapper(name, current[1:])
            changed = True
            continue
        if name == "xargs" and len(current) >= 2 and not current[1].startswith("-"):
            current = current[1:]
            changed = True
            continue
        if _assignment(current[0]):
            current = current[1:]
            changed = True
    return " ".join(current)


def _segment_restricted(segment: Segment, rules: tuple[str, ...]) -> bool:
    stripped = strip_for_match(segment.argv, segment.assignments)
    if stripped and any(rule_matches(rule, stripped) for rule in rules):
        return True
    return any(_segment_restricted(child, rules) for child in segment.inner)


def _blanket(rule: str) -> bool:
    return rule.strip() in {"*", "Bash", "Bash(*)"}


def _config_dir(home: Path) -> Path:
    override = os.environ.get("CLAUDE_CONFIG_DIR")
    if override:
        return Path(override)
    return home / ".claude"


def _user_settings(home: Path) -> Path:
    return _config_dir(home) / "settings.json"


def _system_managed_root() -> Path:
    if sys.platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode")
    return Path("/etc/claude-code")


def _managed_paths(managed_root: Path | None) -> list[Path]:
    root = managed_root if managed_root is not None else _system_managed_root()
    found = [root / "managed-settings.json"]
    dropin = root / "managed-settings.d"
    if dropin.is_dir():
        try:
            found.extend(
                sorted(path for path in dropin.glob("*.json") if not path.name.startswith("."))
            )
        except OSError:
            found.append(dropin)
    return found


def _managed_plists() -> list[Path]:
    if sys.platform != "darwin":
        return []
    name = "com.anthropic.claudecode.plist"
    found = [Path("/Library/Managed Preferences") / name]
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return found
    found.insert(0, Path("/Library/Managed Preferences") / user / name)
    return found


def _cli_rules(argv: list[str], cwd: Path) -> list[str]:
    found: list[str] = []
    index = 0
    while index < len(argv):
        item = argv[index]
        flag, eq, attached = item.partition("=")
        if flag in _DISALLOWED_FLAGS or flag == "--settings":
            values: list[str] = []
            if eq:
                values.append(attached)
                index += 1
            else:
                index += 1
                if index >= len(argv):
                    return ["*"]
                if flag == "--settings":
                    values.append(argv[index])
                    index += 1
                else:
                    while index < len(argv) and not argv[index].startswith("-"):
                        values.append(argv[index])
                        index += 1
                    if not values:
                        return ["*"]
            for value in values:
                found.extend(_flag_rules(flag, value, cwd))
            continue
        index += 1
    return found


def _flag_rules(flag: str, value: str, cwd: Path) -> list[str]:
    if flag in _DISALLOWED_FLAGS:
        return [part.strip() for part in value.split(",") if part.strip()]
    text = value.strip()
    if text.startswith("{"):
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError:
            return ["*"]
        return _rules_from_object(loaded)
    path = Path(text)
    if not path.is_absolute():
        path = cwd / path
    return _read_source(path)


def _claude_argv() -> list[str] | None:
    pid = os.getppid()
    seen = 0
    while pid > 1 and seen < 32:
        seen += 1
        argv = _argv_of(pid)
        if argv is None:
            return None
        if _is_claude(argv):
            return argv
        parent = _parent_of(pid)
        if parent is None:
            return None
        if parent == pid:
            return []
        pid = parent
    return []


def _is_claude(argv: list[str]) -> bool:
    return any(Path(part).name in {"claude", "claude-code"} for part in argv)


def _argv_of(pid: int) -> list[str] | None:
    if sys.platform == "linux":
        try:
            raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        except OSError:
            return None
        if not raw:
            return []
        return [part.decode("utf-8", "replace") for part in raw.split(b"\0") if part]
    if sys.platform == "darwin":
        completed = subprocess.run(
            ["/bin/ps", "-o", "command=", "-p", str(pid)],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            return None
        return completed.stdout.split()
    return None


def _parent_of(pid: int) -> int | None:
    if sys.platform == "linux":
        try:
            text = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
        except OSError:
            return None
        for line in text.splitlines():
            if line.startswith("PPid:"):
                return int(line.split()[1])
        return None
    if sys.platform == "darwin":
        completed = subprocess.run(
            ["/bin/ps", "-o", "ppid=", "-p", str(pid)],
            check=False,
            capture_output=True,
            text=True,
        )
        stamp = completed.stdout.strip()
        return int(stamp) if stamp.isdigit() else None
    return None


def _worktree_root(marker: Path) -> Path | None:
    try:
        text = marker.read_text(encoding="utf-8")
    except OSError:
        return None
    if not text.startswith("gitdir:"):
        return None
    gitdir = Path(text.split(":", 1)[1].strip())
    if not gitdir.is_absolute():
        gitdir = (marker.parent / gitdir).resolve()
    common = gitdir / "commondir"
    if common.is_file():
        try:
            relative = common.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        shared = (gitdir / relative).resolve()
        return shared.parent if shared.name == ".git" else shared
    return gitdir.parent if gitdir.name == ".git" else None


def _read_source(path: Path) -> list[str]:
    if path.suffix == ".plist":
        return _read_plist(path)
    rules = _read_rules(path)
    if path.is_file() and _has_policy_helper(path):
        return [*rules, "*"]
    return rules


def _read_plist(path: Path) -> list[str]:
    if path.is_symlink() and not path.exists():
        return ["*"]
    if not path.exists():
        return []
    if not path.is_file():
        return ["*"]
    try:
        with path.open("rb") as handle:
            loaded = plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return ["*"]
    rules = _rules_from_object(loaded)
    if isinstance(loaded, dict) and loaded.get("policyHelper"):
        return [*rules, "*"]
    return rules


def _read_rules(path: Path) -> list[str]:
    if path.is_symlink() and not path.exists():
        return ["*"]
    if not path.exists():
        return []
    if not path.is_file():
        return ["*"]
    try:
        if path.stat().st_size > _SETTINGS_LIMIT:
            return ["*"]
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ["*"]
    return _rules_from_object(loaded)


def _has_policy_helper(path: Path) -> bool:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return False
    return isinstance(loaded, dict) and bool(loaded.get("policyHelper"))


def _rules_from_object(loaded: object) -> list[str]:
    if not isinstance(loaded, dict):
        return ["*"]
    permissions = loaded.get("permissions", {})
    if permissions in ({}, None):
        nested = loaded.get("settings")
        if isinstance(nested, dict):
            return _rules_from_object(nested)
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


def _strip_wrapper(name: str, rest: list[str]) -> list[str]:
    current = list(rest)
    if name == "timeout":
        while current and current[0].startswith("-"):
            flag = current[0]
            current = current[1:]
            if flag in _TIMEOUT_FLAGS_WITH_VALUE and current:
                current = current[1:]
        if current:
            current = current[1:]
        return current
    if name == "nice":
        if current[:1] == ["-n"] and len(current) >= 2:
            return current[2:]
        if current and current[0].startswith("-"):
            return current[1:]
        return current
    if name == "stdbuf":
        while current and current[0].startswith("-"):
            flag = current[0]
            current = current[1:]
            if flag in _STDBUF_FLAGS_WITH_VALUE and current:
                current = current[1:]
        return current
    if name == "command":
        while current and current[0].startswith("-"):
            current = current[1:]
        return current
    while current and current[0].startswith("-") and name == "time":
        current = current[1:]
    return current


def _assignment(word: str) -> bool:
    if "=" not in word or word.startswith("="):
        return False
    name = word.split("=", 1)[0]
    return (
        bool(name)
        and (name[0].isalpha() or name[0] == "_")
        and all(ch.isalnum() or ch == "_" for ch in name)
    )
