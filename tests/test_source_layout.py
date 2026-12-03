"""Regression tests for the flat ``src`` module layout."""

import importlib
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SourceLayoutTests(unittest.TestCase):
    def test_modules_import_without_package_prefix(self):
        for module_name in ("cache", "location", "check_in"):
            with self.subTest(module=module_name):
                self.assertIsNotNone(importlib.import_module(module_name))

    def test_console_script_targets_flat_module(self):
        with (ROOT / "pyproject.toml").open("rb") as project_file:
            project = tomllib.load(project_file)

        self.assertEqual(project["project"]["scripts"]["swu-checkin"], "check_in:main")


if __name__ == "__main__":
    unittest.main()
