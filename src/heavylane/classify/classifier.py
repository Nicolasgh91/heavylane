"""Veredicto a partir de reglas. No ejecuta nada."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from heavylane.classify.lexer import Parse, Segment, parse
from heavylane.classify.rules import Rule, Rules, extra_from_config, load_default

SAFE = "safe"
HEAVY = "heavy"
UNKNOWN = "unknown"
SILENT = "silent"
DENY_ENV = "deny_env"


@dataclass(frozen=True)
class Classification:
    verdict: str
    rule_id: str = ""
    nested: bool = False
    start: int = 0
    end: int = 0
    wrapped: bool = False
    inner_command: str = ""


def classify(
    command: str,
    rules: Rules | None = None,
    extra: tuple[dict[str, object], ...] = (),
) -> Classification:
    loaded = rules if rules is not None else load_default()
    if extra:
        loaded = Rules(loaded.wrappers, loaded.items + extra_from_config(extra))
    parsed = parse(command)
    if parsed.unknown:
        return Classification(UNKNOWN)
    return _classify_parse(command, parsed, loaded)


def suggest(command: str, found: Classification, max_wait: str) -> str:
    prefix = f"heavylane run --max-wait {max_wait} -- "
    return command[: found.start] + prefix + command[found.start :]


def _classify_parse(command: str, parsed: Parse, rules: Rules) -> Classification:
    heavy: Classification | None = None
    unknown = False
    silent = False
    wrapped: Classification | None = None
    for segment in parsed.segments:
        found = _classify_segment(command, segment, rules)
        if found.verdict == DENY_ENV:
            return found
        if found.verdict == SILENT:
            silent = True
            wrapped = found
            if found.inner_command:
                inner = classify(found.inner_command, rules)
                if inner.verdict == HEAVY:
                    return Classification(
                        SILENT,
                        inner.rule_id,
                        inner.nested,
                        found.start,
                        found.end,
                        True,
                        found.inner_command,
                    )
            continue
        if found.verdict == HEAVY:
            heavy = found
        elif found.verdict == UNKNOWN:
            unknown = True
        for child in segment.inner:
            nested = _classify_segment(command, child, rules)
            if nested.verdict == DENY_ENV:
                return nested
            if nested.verdict == HEAVY:
                heavy = Classification(HEAVY, nested.rule_id, True, segment.start, segment.end)
            elif nested.verdict == UNKNOWN:
                unknown = True
    if heavy is not None:
        return heavy
    if unknown:
        return Classification(UNKNOWN)
    if wrapped is not None:
        return wrapped
    if silent:
        return Classification(SILENT)
    return Classification(SAFE)


def _classify_segment(command: str, segment: Segment, rules: Rules) -> Classification:
    del command
    if any(name.startswith("HEAVYLANE_") for name in segment.assignments):
        return Classification(DENY_ENV, start=segment.start, end=segment.end)
    argv = _normalize(segment.argv, rules.wrappers)
    if not argv:
        if segment.inner:
            return Classification(SAFE, nested=segment.nested, start=segment.start, end=segment.end)
        return Classification(UNKNOWN, start=segment.start, end=segment.end)
    if Path(argv[0]).name == "heavylane":
        inner = _wrapped_inner(segment.argv)
        return Classification(
            SILENT,
            start=segment.start,
            end=segment.end,
            wrapped=True,
            inner_command=inner,
        )
    for rule in rules.items:
        if _matches(argv, rule):
            return Classification(
                HEAVY,
                rule.id,
                segment.nested,
                segment.start,
                segment.end,
            )
    return Classification(SAFE, nested=segment.nested, start=segment.start, end=segment.end)


def _normalize(argv: tuple[str, ...], wrappers: tuple[str, ...]) -> tuple[str, ...]:
    current = list(argv)
    changed = True
    while current and changed:
        changed = False
        name = Path(current[0]).name
        if name in wrappers:
            current = _strip_wrapper(name, current[1:])
            changed = True
            continue
        if name in {"uv", "poetry"} and len(current) >= 2 and current[1] == "run":
            current = current[2:]
            changed = True
            continue
        if name == "npx":
            current = current[1:]
            while current and current[0].startswith("-"):
                current = current[1:]
            changed = True
            continue
        if name in {"python", "python3"} and len(current) >= 3 and current[1] == "-m":
            current = [current[2], *current[3:]]
            changed = True
    return tuple(current)


def _strip_wrapper(name: str, rest: list[str]) -> list[str]:
    current = list(rest)
    if name == "env":
        while current and (current[0].startswith("-") or _assignment(current[0])):
            if current[0] in {"-u", "--unset"} and len(current) >= 2:
                current = current[2:]
            else:
                current = current[1:]
        return current
    if name == "nice":
        if current[:1] == ["-n"] and len(current) >= 2:
            return current[2:]
        if current and current[0].startswith("-"):
            return current[1:]
        return current
    if name == "timeout":
        while current and current[0].startswith("-"):
            flag = current[0]
            current = current[1:]
            if flag in {"-k", "--kill-after", "-s", "--signal"} and current:
                current = current[1:]
        if current:
            current = current[1:]
        return current
    while current and current[0].startswith("-"):
        current = current[1:]
    return current


def _wrapped_inner(argv: tuple[str, ...]) -> str:
    parts = list(argv)
    if parts and Path(parts[0]).name == "heavylane":
        parts = parts[1:]
    if parts[:1] == ["run"]:
        parts = parts[1:]
    if "--" in parts:
        parts = parts[parts.index("--") + 1 :]
    return " ".join(parts)


def _matches(argv: tuple[str, ...], rule: Rule) -> bool:
    if rule.argv:
        if len(argv) < len(rule.argv):
            return False
        head = (Path(argv[0]).name, *argv[1 : len(rule.argv)])
        return head == rule.argv
    if not argv or Path(argv[0]).name != rule.command:
        return False
    return rule.any_arg in argv[1:]


def _assignment(word: str) -> bool:
    return "=" in word and not word.startswith("=")
