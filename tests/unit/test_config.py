"""Configuración TOML estricta."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from heavylane.config import ConfigError, load, parse_duration, parse_poll_interval, parse_size


class ConfigTests(unittest.TestCase):
    def test_missing_file_uses_factory(self) -> None:
        loaded = load(Path("/no/such/heavylane-config.toml"))
        self.assertEqual(loaded.slots, 1)
        self.assertEqual(loaded.poll_interval, 0.2)

    def test_unknown_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text("version = 1\nextra = 1\n", encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaises(ConfigError):
                load(path)

    def test_macos_min_available_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text('[memory]\nmin_available = "1GiB"\n', encoding="utf-8")
            path.chmod(0o600)
            with self.assertRaises(ConfigError):
                load(path, platform="darwin")
            loaded = load(path, platform="linux")
            self.assertEqual(loaded.min_available, 1024**3)

    def test_duration_poll_and_size_parsers(self) -> None:
        self.assertEqual(parse_duration("1h2m3s"), 3723)
        self.assertEqual(parse_poll_interval("200ms"), 0.2)
        self.assertEqual(parse_size("1GiB"), 1024**3)
        with self.assertRaises(ConfigError):
            parse_duration("30m30")
        with self.assertRaises(ConfigError):
            parse_poll_interval("2s")
