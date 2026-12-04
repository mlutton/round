"""The ledger's core reaches nothing outside the process; the shell holds no rule about an entry."""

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

    def test_the_shell_functions_that_touch_disk_hold_no_rule_about_an_entry(self):
        # Every limit and form lives in the core; the shell names none of them.
        shell = (ROOT / "treadle" / "shell" / "ledger.py").read_text()
        for word in ("fullmatch", "re.compile", "MAX_DOCUMENT_BYTES *", "len(text", "json.dumps"):
            self.assertNotIn(word, shell)


if __name__ == "__main__":
    unittest.main()
