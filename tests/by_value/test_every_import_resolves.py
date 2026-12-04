"""Every module under `treadle/` imports, and every import written inside a function resolves.

An import inside a function runs only when the function runs, so a typo in one can merge and fail
later. This test imports each module of the package (found by walking it, so a new module is
covered with no list to edit), then reads each module's source with `ast` and resolves every
`import` and `from ... import` found inside a function or method body: the module must import, and
each name taken with `from` must exist on it or be a submodule of it. Relative imports are resolved
against the module's own package. One failure message per bad import, naming file and line.
"""

import ast
import importlib
import importlib.util
import pkgutil
import sys
import tempfile
import unittest
from pathlib import Path

import treadle

ROOT = Path(__file__).resolve().parents[2]
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def module_names():
    """The dotted name of the package and of every module below it."""
    names = ["treadle"]
    for info in pkgutil.walk_packages(treadle.__path__, "treadle.", onerror=_raise):
        names.append(info.name)
    return names


def _raise(name):
    raise ImportError(f"cannot walk package {name}")


def function_imports(tree):
    """The import nodes written inside a function or method body, at any depth."""
    found = []

    def visit(node, inside):
        for child in ast.iter_child_nodes(node):
            now = inside or isinstance(child, FUNCTIONS)
            if now and isinstance(child, (ast.Import, ast.ImportFrom)):
                found.append(child)
            visit(child, now)

    visit(tree, False)
    return found


def bad_imports(source, package, filename="<source>"):
    """Messages, one per import in a function body of `source` that does not resolve.

    `package` is the dotted name relative imports resolve against."""
    messages = []
    for node in function_imports(ast.parse(source)):
        where = f"{filename}:{node.lineno}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                try:
                    importlib.import_module(alias.name)
                except Exception as error:
                    messages.append(f"{where}: import {alias.name} fails: {error}")
            continue
        target = "." * node.level + (node.module or "")
        try:
            module = importlib.import_module(
                importlib.util.resolve_name(target, package) if node.level else target
            )
        except Exception as error:
            messages.append(f"{where}: from {target} import ... fails: {error}")
            continue
        for alias in node.names:
            if alias.name == "*" or hasattr(module, alias.name):
                continue
            try:
                importlib.import_module(f"{module.__name__}.{alias.name}")
            except Exception:
                messages.append(f"{where}: {module.__name__} has no name {alias.name}")
    return messages


def problems_in(names):
    """Messages for every module of `names` that does not import, or has a bad function import."""
    problems = []
    for name in names:
        try:
            importlib.import_module(name)
        except Exception as error:
            problems.append(f"{name}: does not import: {error}")
            continue
        spec = importlib.util.find_spec(name)
        if not spec or not spec.origin or not spec.origin.endswith(".py"):
            continue
        path = Path(spec.origin)
        shown = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
        problems.extend(bad_imports(path.read_text(encoding="utf-8"), spec.parent, shown))
    return problems


class EveryImportResolves(unittest.TestCase):
    def test_every_module_imports_and_every_function_import_resolves(self):
        names = module_names()
        self.assertIn("treadle.core.schema", names)
        problems = problems_in(names)
        self.assertEqual(problems, [], "\n" + "\n".join(problems))


class TheCheckCatchesBadImports(unittest.TestCase):
    def test_a_missing_module_in_a_function_is_found(self):
        source = "def f():\n    import treadle_no_such_module\n"
        found = bad_imports(source, "treadle", "x.py")
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("x.py:2:"))

    def test_a_missing_name_in_a_method_is_found(self):
        source = "class C:\n    def m(self):\n        from json import no_such_name\n"
        found = bad_imports(source, "treadle", "x.py")
        self.assertEqual(len(found), 1)
        self.assertIn("x.py:3:", found[0])
        self.assertIn("no_such_name", found[0])

    def test_a_missing_relative_name_is_found(self):
        source = "def f():\n    from .core import no_such_name\n"
        self.assertEqual(len(bad_imports(source, "treadle", "x.py")), 1)

    def test_a_bad_import_under_if_try_or_with_in_a_function_is_found(self):
        for wrapper in ("if True:", "try:", "with open(__file__):"):
            with self.subTest(wrapper):
                source = f"def f():\n    {wrapper}\n        import treadle_no_such_module\n"
                if wrapper == "try:":
                    source += "    finally:\n        pass\n"
                self.assertEqual(len(bad_imports(source, "treadle", "x.py")), 1)

    def test_a_bad_import_in_a_nested_function_is_found(self):
        source = "def f():\n    def g():\n        import treadle_no_such_module\n"
        self.assertEqual(len(bad_imports(source, "treadle", "x.py")), 1)

    def test_a_module_that_does_not_import_is_reported(self):
        found = problems_in(["treadle_no_such_module_at_all"])
        self.assertEqual(len(found), 1)
        self.assertIn("does not import", found[0])

    def test_a_submodule_not_yet_imported_resolves_as_a_from_name(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "treadle_tmp_pkg"
            package.mkdir()
            (package / "__init__.py").write_text("")
            (package / "sub.py").write_text("")
            sys.path.insert(0, folder)
            self.addCleanup(sys.path.remove, folder)
            self.addCleanup(lambda: [sys.modules.pop(k) for k in list(sys.modules) if k.startswith("treadle_tmp_pkg")])
            importlib.invalidate_caches()
            source = "def f():\n    from treadle_tmp_pkg import sub\n"
            self.assertEqual(bad_imports(source, "treadle", "x.py"), [])

    def test_good_imports_and_top_level_ones_pass(self):
        source = (
            "import treadle_no_such_module_at_top\n"
            "def f():\n    import json\n    from os import path\n    from .core import shapes\n"
        )
        self.assertEqual(bad_imports(source, "treadle", "x.py"), [])


if __name__ == "__main__":
    unittest.main()
