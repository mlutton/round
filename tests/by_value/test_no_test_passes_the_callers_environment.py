"""No test hands the caller's environment to a process without the one helper.

A test that starts git with the caller's environment can aim it at the caller's
repository: with GIT_DIR set, the test's commits land there. The helper is
`treadle.core.ledger.git_environment` (also reached as
`treadle.core.place.git_environment`), the same one the shell uses.

This reads every .py file under this folder and fails on:

* `os.environ` used for anything but: reading one variable (`os.environ[name]`,
  `os.environ.get(...)`, `name in os.environ`), being the first argument of the
  helper, or being the mapping `mock.patch.dict` patches in this process, as a `with` item without
  `as` or as a decorator (bound to a name, it is the caller's whole environment);
* `from os import environ`;
* a subprocess call with no `env=`, `env=None` or only `**kwargs`: the child
  inherits the caller's environment;
* `os.system`, `os.popen`, `os.exec*`, `os.spawn*`, which inherit it too.

It guards against habit, not intent. It does not follow dynamic access
(`getattr(os, "environ")`), an `os.environ` patched by `mock.patch.object`, an
`env=` built from something that is not `os.environ`, other process starters
(asyncio, pty, multiprocessing), a starter reached by another name
(`run = subprocess.run`, `functools.partial`), programs held in strings, or what the code under test does with
its own environment when a test calls it in this process.
"""

import ast
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
HELPER = "git_environment"
HELPER_MODULES = ("ledger", "place")  # in treadle.core
SUBPROCESS_CALLS = {"run", "Popen", "check_output", "check_call", "call", "getoutput", "getstatusoutput"}
OS_SPAWNERS = {"system", "popen", "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
               "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
               "posix_spawn", "posix_spawnp"}

HOW = "use treadle.core.ledger.git_environment(os.environ, os.devnull)"
MSG_ENVIRON = f"os.environ used for more than reading one variable: {HOW}"
MSG_NO_ENV = f"subprocess call inherits the caller's environment: add env=, and {HOW}"
MSG_SPAWN = f"starts a process with the caller's environment: use subprocess with env=, and {HOW}"


def violations(source: str) -> list[tuple[int, str]]:
    """The (line, reason) pairs for one file's source, in line order."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    os_names, subprocess_names, subprocess_functions, spawn_functions = {"os"}, {"subprocess"}, set(), set()
    helper_modules, found = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "os" and alias.asname:
                    os_names.add(alias.asname)
                if alias.name == "subprocess" and alias.asname:
                    subprocess_names.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                name = alias.asname or alias.name
                if node.module == "treadle.core" and alias.name in HELPER_MODULES:
                    helper_modules.add(name)
                elif node.module == "subprocess" and alias.name in SUBPROCESS_CALLS:
                    subprocess_functions.add(name)
                elif node.module == "os" and alias.name in OS_SPAWNERS:
                    spawn_functions.add(name)
                elif node.module == "os" and alias.name in ("environ", "environb"):
                    found.append((node.lineno, MSG_ENVIRON))

    def is_environ(node):
        return (isinstance(node, ast.Attribute) and node.attr in ("environ", "environb")
                and isinstance(node.value, ast.Name) and node.value.id in os_names)

    def unbound(call):
        """A `with` item without `as`, or a decorator. `patch.dict` hands back `os.environ` itself."""
        parent = parents.get(call)
        if isinstance(parent, ast.withitem):
            return parent.optional_vars is None
        return call in getattr(parent, "decorator_list", ())

    def allowed(node):
        parent = parents.get(node)
        if isinstance(parent, ast.Subscript):
            return parent.value is node and isinstance(parent.ctx, ast.Load)
        if isinstance(parent, ast.Attribute):
            call = parents.get(parent)
            return parent.attr == "get" and isinstance(call, ast.Call) and call.func is parent
        if isinstance(parent, ast.Compare):
            return node in parent.comparators and all(isinstance(op, (ast.In, ast.NotIn)) for op in parent.ops)
        if isinstance(parent, ast.Call) and parent.args and parent.args[0] is node:
            func = parent.func
            if not isinstance(func, ast.Attribute):
                return False
            if func.attr == HELPER:
                return isinstance(func.value, ast.Name) and func.value.id in helper_modules
            patches = (func.attr == "dict" and isinstance(func.value, ast.Attribute) and func.value.attr == "patch"
                       or func.attr == "dict" and isinstance(func.value, ast.Name) and func.value.id == "patch")
            return patches and unbound(parent)
        return False

    def is_subprocess(value):
        """`subprocess`, an alias of it, or another module's `x.subprocess`."""
        return (isinstance(value, ast.Name) and value.id in subprocess_names
                or isinstance(value, ast.Attribute) and value.attr == "subprocess")

    for node in ast.walk(tree):
        if is_environ(node) and not allowed(node):
            found.append((node.lineno, MSG_ENVIRON))
        elif (isinstance(node, ast.Attribute) and node.attr in OS_SPAWNERS
                and isinstance(node.value, ast.Name) and node.value.id in os_names):
            found.append((node.lineno, MSG_SPAWN))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in spawn_functions:
                found.append((node.lineno, MSG_SPAWN))
            starts = (isinstance(func, ast.Attribute) and func.attr in SUBPROCESS_CALLS and is_subprocess(func.value)
                      or isinstance(func, ast.Name) and func.id in subprocess_functions)
            if starts:
                env = [k.value for k in node.keywords if k.arg == "env"]
                if not env or isinstance(env[0], ast.Constant) and env[0].value is None:
                    found.append((node.lineno, MSG_NO_ENV))
    return sorted(set(found))


def scan(folder: Path) -> list[str]:
    return [f"{path.relative_to(folder).as_posix()}:{line}: {why}"
            for path in sorted(folder.rglob("*.py"))
            for line, why in violations(path.read_text(encoding="utf-8"))]


HEADER = "import os, subprocess\nfrom treadle.core import ledger as core\n"


class TheRules(unittest.TestCase):
    def test_each_way_of_passing_the_callers_environment_is_flagged(self):
        for source in (
            "subprocess.run(['x'], env=os.environ)",
            "e = dict(os.environ, A='1')",
            "e = os.environ.copy()",
            "e = {**os.environ}",
            "e = {k: v for k, v in os.environ.items()}",
            "os.environ['A'] = '1'",
            "e = other.git_environment(os.environ, os.devnull)",
            "e = git_environment(os.environ, os.devnull)",
            "e = core.something(os.environ)",
            "from os import environ",
            "with mock.patch.dict(os.environ, {'A': '1'}) as e: subprocess.run(['x'], env=e)",
            "e = mock.patch.dict(os.environ, {'A': '1'}).start()",
            "p = patch.dict(os.environ)",
            "import os as o\ne = dict(o.environ)",
            "subprocess.run(['x'])",
            "subprocess.run(['x'], env=None)",
            "subprocess.run(['x'], **kw)",
            "subprocess.Popen(['x'], cwd='.')",
            "subprocess.check_output(['x'])",
            "import subprocess as sp\nsp.run(['x'])",
            "from subprocess import run\nrun(['x'])",
            "module.subprocess.run(['x'])",
            "os.system('git status')",
            "from os import system\nsystem('x')",
        ):
            with self.subTest(source=source):
                self.assertTrue(violations(HEADER + source), source)

    def test_the_helper_a_single_variable_and_a_built_environment_are_allowed(self):
        for source in (
            "e = core.git_environment(os.environ, os.devnull)",
            "from treadle.core import place\ne = place.git_environment(os.environ, os.devnull)",
            "subprocess.run(['x'], env=core.git_environment(os.environ, os.devnull))",
            "subprocess.run(['x'], env={'PATH': os.environ['PATH']})",
            "p = os.environ.get('PATH', '')",
            "ok = 'PATH' in os.environ",
            "with mock.patch.dict(os.environ, {'A': '1'}): pass",
            "with patch.dict(os.environ, {'A': '1'}): pass",
            "@mock.patch.dict(os.environ, {'A': '1'})\ndef f(): pass",
            "other.run(['x'])",
        ):
            with self.subTest(source=source):
                self.assertEqual(violations(HEADER + source), [], source)

    def test_subfolders_are_scanned_and_a_finding_names_file_and_line(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "sub").mkdir()
            (Path(folder) / "sub" / "test_b.py").write_text("import subprocess\nsubprocess.run(['x'])\n")
            self.assertEqual(scan(Path(folder)), [f"sub/test_b.py:2: {MSG_NO_ENV}"])


class EveryTestFile(unittest.TestCase):
    def test_no_test_passes_the_callers_environment_on(self):
        self.assertIn(HERE / "test_ledger_shell.py", HERE.glob("test_*.py"))
        self.assertEqual("\n".join(scan(HERE)), "")


if __name__ == "__main__":
    unittest.main()
