"""Every module under `treadle/core/` is free of effects: a check of its source, read with `ast`.

Where a module sits is its classification: the core is the folder `treadle/core/` and its
sub-folders. The one list below says what a core module may import; anything not on it fails, so
a new import fails until someone adds it here, on purpose. No module is excused: there is no
baseline of exceptions, and a core module that cannot pass is changed, or its effect moves to
`treadle/shell/`.

A core module may import:

- the standard library modules in `ALLOWED_STDLIB`, none of which reaches outside the process;
- other modules of `treadle.core`.

It may not import `treadle.shell`, any other module, or mention a name in `FORBIDDEN_NAMES`
(called, assigned or passed).

`check_source` is the checking logic: source text and a module's dotted name in, a list of
problems out. The tests of the check feed it planted modules, and the last test walks the real
core. These tests read source text; they make no folder and start no process.
"""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "treadle" / "core"

# What a core module may import from the standard library, by top-level name. Each is plain
# computation over values. A module not here is refused (so `os`, `subprocess`, `fcntl`, `pathlib`,
# `shutil`, `socket`, `tempfile`, `time`, `datetime`, `random`, `sys` and any not thought of fail
# closed). Add one only after asking: does it read the disk, the clock, the environment or a
# process, or load a module or a name from text?
ALLOWED_STDLIB = frozenset(
    {
        "collections",  # collections.abc: Mapping, Sequence, Iterable
        "dataclasses",  # plain records
        "hashlib",  # a hash of bytes it was handed
        "json",  # dumps and loads over values; files are the shell's
        "re",  # pattern matching over text
        "typing",  # annotations
    }
)

# The package a core module may import, and the one it may not.
CORE_PACKAGE = "treadle.core"
SHELL_PACKAGE = "treadle.shell"
PACKAGES = ("treadle", CORE_PACKAGE)  # `from <these> import name` imports the module `name`

# Built-ins that reach the world, or reach it by import. A core module may not mention them at all.
FORBIDDEN_NAMES = frozenset(
    {
        "open", "print", "input", "exec", "eval", "compile", "__import__", "breakpoint", "builtins", "__builtins__",
        "getattr", "setattr", "delattr", "globals", "locals", "vars", "exit", "quit", "help",
    }
)


def dotted_of(path: Path) -> tuple[str, bool]:
    """The module a file under the package is, and whether it is a package: treadle/core/m.py is treadle.core.m."""
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    return ".".join(parts), is_package


def _imported(node: ast.AST, module: str, is_package: bool) -> list[str]:
    """The modules an import statement loads, as full dotted names."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    assert isinstance(node, ast.ImportFrom)
    base = node.module or ""
    if node.level:
        # A relative import: level 1 is the package the module sits in; each more goes one up.
        here = module.split(".")
        keep = len(here) - node.level + (1 if is_package else 0)
        if keep < 1:
            raise ValueError(f"{module} imports above the package")
        package = here[:keep]
        base = ".".join(package + ([node.module] if node.module else []))
    if base in PACKAGES:
        return [f"{base}.{alias.name}" for alias in node.names]
    return [base]


def _dotted(node: ast.Attribute) -> str:
    """`a.b.c` for an attribute chain written on a plain name; empty when it starts on anything else."""
    parts = [node.attr]
    value = node.value
    while isinstance(value, ast.Attribute):
        parts.append(value.attr)
        value = value.value
    return ".".join([value.id, *reversed(parts)]) if isinstance(value, ast.Name) else ""


def check_source(source: str, module: str, is_package: bool = False) -> list[str]:
    """Every way `source`, the module named `module`, is not free of effects; empty when it is."""
    problems = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for target in _imported(node, module, is_package):
                if target == SHELL_PACKAGE or target.startswith(SHELL_PACKAGE + "."):
                    problems.append(f"line {node.lineno}: imports {target}; the core never imports the shell")
                elif target == CORE_PACKAGE or target.startswith(CORE_PACKAGE + "."):
                    continue
                elif target.split(".")[0] not in ALLOWED_STDLIB:
                    problems.append(f"line {node.lineno}: imports {target}, which is not on the allow-list")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            problems.append(f"line {node.lineno}: mentions {node.id}")
        elif isinstance(node, ast.arg) and node.arg in FORBIDDEN_NAMES:
            problems.append(f"line {node.lineno}: mentions {node.arg}")
        elif isinstance(node, ast.Attribute) and _dotted(node) == SHELL_PACKAGE:
            problems.append(f"line {node.lineno}: reaches {SHELL_PACKAGE}; the core never reaches the shell")
    return problems


def core_modules() -> list[Path]:
    return sorted(CORE.rglob("*.py"))


class TheCheckFails(unittest.TestCase):
    """Tests of the check itself: a module with one planted fault fails, a clean one passes."""

    def problems(self, source: str, module: str = "treadle.core.planted") -> list[str]:
        return check_source(source, module)

    def test_a_clean_module_passes(self):
        source = (
            "import json\nimport re\nimport hashlib\nfrom collections.abc import Mapping\n"
            "from dataclasses import dataclass\nfrom typing import Any\n"
            "from treadle.core import shapes\nfrom treadle.core.ledger import x\nimport treadle.core.schema\n"
            "from . import ledger\nfrom .ledger import y\n"
            "def f(a): return re.compile(a).pattern\n"
        )
        self.assertEqual(self.problems(source), [])

    def test_a_planted_import_fails(self):
        for statement in (
            "import os",
            "import subprocess",
            "import fcntl",
            "import os.path",
            "import time",
            "import datetime",
            "import random",
            "import sys",
            "import tempfile",
            "import shutil",
            "import socket",
            "from pathlib import Path",
            "from os import environ",
            "from datetime import datetime",
            "import importlib",
            "import contextlib",
        ):
            with self.subTest(statement=statement):
                self.assertEqual(len(self.problems(statement + "\n")), 1)

    def test_an_import_nobody_listed_fails_until_it_is_added(self):
        found = self.problems("import secrets\n")
        self.assertEqual(len(found), 1)
        self.assertIn("allow-list", found[0])

    def test_an_import_from_the_shell_fails(self):
        for statement in (
            "from treadle.shell import ledger",
            "from treadle.shell.ledger import Ledger",
            "import treadle.shell.ledger",
            "from treadle import shell",
            "from ..shell import ledger",
            "from ..shell.ledger import Ledger",
        ):
            with self.subTest(statement=statement):
                found = self.problems(statement + "\n")
                self.assertEqual(len(found), 1)
                self.assertIn("never imports the shell", found[0])

    def test_a_planted_open_print_or_input_fails(self):
        for source in (
            "open('x')",
            "def f():\n    return open('x').read()\n",
            "print('x')",
            "input()",
            "reader = open",
            "def f(g=print): pass",
            "exec('1')",
            "eval('1')",
            "__import__('os')",
            "compile('1', 'x', 'eval')",
            "breakpoint()",
            "builtins",
            "__builtins__",
            "getattr(json, 'x')",
            "globals()",
            "def f(print): pass",
        ):
            with self.subTest(source=source):
                found = self.problems(source + "\n")
                self.assertTrue(found and all("mentions" in line for line in found), found)

    def test_a_method_that_shares_a_forbidden_name_is_not_the_builtin(self):
        self.assertEqual(self.problems("import re\nre.compile('a')\nx.open\n"), [])

    def test_reaching_the_shell_by_attribute_fails(self):
        found = self.problems("import treadle.core\ntreadle.shell.ledger.Ledger\n")
        self.assertEqual(len(found), 1)
        self.assertIn("never reaches the shell", found[0])

    def test_a_non_core_treadle_module_fails(self):
        self.assertEqual(len(self.problems("from treadle import schema\nimport treadle.place\n")), 2)

    def test_an_import_above_the_package_is_an_error(self):
        with self.assertRaises(ValueError):
            check_source("from ... import x\n", "treadle.core.m")

    def test_a_problem_names_its_line(self):
        self.assertTrue(self.problems("import json\nimport os\n")[0].startswith("line 2:"))

    def test_a_relative_import_is_judged_by_where_it_lands(self):
        self.assertEqual(check_source("from . import x\n", "treadle.core", True), [])
        self.assertEqual(check_source("from .. import core\n", "treadle.core.sub.m"), [])
        self.assertEqual(len(check_source("from .. import shell\n", "treadle.core.m")), 1)

    def test_a_module_that_is_not_python_fails_loudly(self):
        with self.assertRaises(SyntaxError):
            self.problems("def (:\n")


class TheCoreIsFreeOfEffects(unittest.TestCase):
    def test_the_walk_finds_the_core(self):
        names = {path.name for path in core_modules()}
        self.assertTrue({"ledger.py", "shuttle.py", "shapes.py", "schema.py", "commands.py"} <= names, names)

    def test_every_core_module_passes_with_no_exception(self):
        for path in core_modules():
            module, is_package = dotted_of(path)
            with self.subTest(module=module):
                self.assertEqual(check_source(path.read_text(encoding="utf-8"), module, is_package), [])


if __name__ == "__main__":
    unittest.main()
