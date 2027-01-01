"""El grafo de imports de src/heavylane no cruza capas."""

from __future__ import annotations

import ast
import importlib
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
ROOT = SRC / "heavylane"

# Qué puede importar cada módulo, además de la biblioteca estándar.
# Un prefijo cubre sus submódulos.
ALLOW: dict[str, frozenset[str]] = {
    "heavylane": frozenset(),
    "heavylane.checkpoint": frozenset(),
    "heavylane.__main__": frozenset({"heavylane.cli"}),
    "heavylane.cli": frozenset(
        {
            "heavylane.core.scheduler",
            "heavylane.core.model",
            "heavylane.execution.supervisor",
            "heavylane.classify",
            "heavylane.storage.history",
            "heavylane.storage.tickets",
            "heavylane.storage.securefs",
            "heavylane.config",
            "heavylane.integrations.claude_code",
        }
    ),
    "heavylane.config": frozenset(),
    "heavylane.core": frozenset(
        {
            "heavylane.core.model",
            "heavylane.core.admission",
            "heavylane.core.scheduler",
        }
    ),
    "heavylane.core.model": frozenset(),
    "heavylane.core.admission": frozenset({"heavylane.core.model"}),
    "heavylane.core.scheduler": frozenset(
        {
            "heavylane.core.admission",
            "heavylane.core.model",
            "heavylane.storage.tickets",
            "heavylane.system.process",
            "heavylane.system.memory",
            "heavylane.checkpoint",
        }
    ),
    "heavylane.execution": frozenset(
        {"heavylane.execution.supervisor", "heavylane.execution.bootstrap"}
    ),
    "heavylane.execution.supervisor": frozenset(
        {
            "heavylane.core.model",
            "heavylane.system.process",
            "heavylane.system.memory",
            "heavylane.execution.bootstrap",
            "heavylane.checkpoint",
        }
    ),
    "heavylane.execution.bootstrap": frozenset(
        {
            "heavylane.core.model",
            "heavylane.system.process",
            "heavylane.system.memory",
        }
    ),
    "heavylane.system": frozenset({"heavylane.system.process", "heavylane.system.memory"}),
    "heavylane.system.process": frozenset(),
    "heavylane.system.memory": frozenset(),
    "heavylane.storage": frozenset(
        {
            "heavylane.storage.securefs",
            "heavylane.storage.tickets",
            "heavylane.storage.history",
        }
    ),
    "heavylane.storage.securefs": frozenset(),
    "heavylane.storage.tickets": frozenset({"heavylane.storage.securefs", "heavylane.checkpoint"}),
    "heavylane.storage.history": frozenset({"heavylane.storage.securefs"}),
    "heavylane.classify": frozenset(
        {
            "heavylane.classify.lexer",
            "heavylane.classify.classifier",
            "heavylane.classify.rules",
        }
    ),
    "heavylane.classify.lexer": frozenset({"heavylane.classify"}),
    "heavylane.classify.classifier": frozenset({"heavylane.classify"}),
    "heavylane.classify.rules": frozenset({"heavylane.classify"}),
    "heavylane.integrations": frozenset({"heavylane.integrations.claude_code"}),
    "heavylane.integrations.claude_code": frozenset(
        {
            "heavylane.integrations.claude_code.adapter",
            "heavylane.integrations.claude_code.permissions",
            "heavylane.classify",
            "heavylane.config",
            "heavylane.storage.history",
        }
    ),
    "heavylane.integrations.claude_code.adapter": frozenset(
        {
            "heavylane.integrations.claude_code.permissions",
            "heavylane.classify",
            "heavylane.config",
            "heavylane.storage.history",
        }
    ),
    "heavylane.integrations.claude_code.permissions": frozenset(
        {"heavylane.classify", "heavylane.config"}
    ),
}


def module_name(path: Path) -> str:
    rel = path.relative_to(SRC).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _allowed(module: str, imported: str) -> bool:
    if imported.split(".", 1)[0] != "heavylane":
        return imported.split(".", 1)[0] in sys.stdlib_module_names
    allowed = ALLOW[module]
    return any(imported == item or imported.startswith(item + ".") for item in allowed)


def _resolve_from(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    parts = module.split(".")
    if not is_package:
        parts = parts[:-1]
    if node.level > 1:
        parts = parts[: -(node.level - 1)]
    if node.module:
        parts.extend(node.module.split("."))
    return ".".join(parts)


def violations(module: str, source: str, is_package: bool) -> list[str]:
    tree = ast.parse(source)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "__import__":
                found.append("__import__")
            if isinstance(func, ast.Attribute) and func.attr == "__import__":
                found.append("__import__")
        imported: list[str] = []
        if isinstance(node, ast.Import):
            imported = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from(module, is_package, node)
            if base:
                children = [
                    f"{base}.{alias.name}"
                    for alias in node.names
                    if f"{base}.{alias.name}" in ALLOW
                ]
                imported = children if children else [base]
        for name in imported:
            top = name.split(".", 1)[0]
            if top == "importlib" or name == "importlib":
                found.append("importlib")
            elif not _allowed(module, name):
                found.append(name)
    return found


class LayerTests(unittest.TestCase):
    def test_allowlist_matches_modules_on_disk(self) -> None:
        on_disk = {module_name(path) for path in ROOT.rglob("*.py")}
        self.assertEqual(on_disk, set(ALLOW))

    def test_source_respects_the_layer_graph(self) -> None:
        for path in sorted(ROOT.rglob("*.py")):
            module = module_name(path)
            source = path.read_text(encoding="utf-8")
            found = violations(module, source, path.name == "__init__.py")
            self.assertEqual(found, [], msg=f"{module}: {found}")

    def test_scheduler_cannot_import_history(self) -> None:
        source = "from heavylane.storage.history import append\n"
        self.assertEqual(
            violations("heavylane.core.scheduler", source, False),
            ["heavylane.storage.history"],
        )

    def test_scheduler_can_import_tickets(self) -> None:
        source = "from heavylane.storage.tickets import scan\n"
        self.assertEqual(violations("heavylane.core.scheduler", source, False), [])

    def test_function_level_import_is_seen(self) -> None:
        source = "def load() -> None:\n    import heavylane.storage.history\n"
        self.assertEqual(
            violations("heavylane.core.scheduler", source, False),
            ["heavylane.storage.history"],
        )

    def test_importlib_is_rejected(self) -> None:
        source = "import importlib\n"
        self.assertIn("importlib", violations("heavylane.core.model", source, False))

    def test_dunder_import_is_rejected(self) -> None:
        source = "x = __import__('os')\n"
        self.assertIn("__import__", violations("heavylane.core.model", source, False))

    def test_third_party_import_is_rejected(self) -> None:
        source = "import requests\n"
        self.assertEqual(violations("heavylane.cli", source, False), ["requests"])

    def test_relative_import_of_admission_is_allowed(self) -> None:
        source = "from .admission import decide\n"
        self.assertEqual(violations("heavylane.core.scheduler", source, False), [])

    def test_relative_import_of_history_is_rejected(self) -> None:
        source = "from ..storage.history import append\n"
        self.assertEqual(
            violations("heavylane.core.scheduler", source, False),
            ["heavylane.storage.history"],
        )

    def test_hook_cannot_import_the_queue(self) -> None:
        source = "from heavylane.core.scheduler import submit\n"
        self.assertEqual(
            violations("heavylane.integrations.claude_code.adapter", source, False),
            ["heavylane.core.scheduler"],
        )

    def test_every_module_imports(self) -> None:
        sys.path.insert(0, str(SRC))
        try:
            for path in sorted(ROOT.rglob("*.py")):
                importlib.import_module(module_name(path))
        finally:
            sys.path.remove(str(SRC))


if __name__ == "__main__":
    unittest.main()
