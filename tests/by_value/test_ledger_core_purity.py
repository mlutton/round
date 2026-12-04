"""The ledger's core reaches nothing outside the process (a structural check of its source)."""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class PurityTests(unittest.TestCase):
    ALLOWED = {"json", "re", "dataclasses", "collections.abc"}

    def test_the_core_imports_nothing_that_reaches_outside_the_process(self):
        tree = ast.parse((ROOT / "treadle" / "core" / "ledger.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        self.assertLessEqual(imported, self.ALLOWED)

    def test_the_core_calls_no_open_print_or_input(self):
        tree = ast.parse((ROOT / "treadle" / "core" / "ledger.py").read_text())
        called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertFalse(called & {"open", "print", "input", "exec", "eval", "__import__"})


if __name__ == "__main__":
    unittest.main()
