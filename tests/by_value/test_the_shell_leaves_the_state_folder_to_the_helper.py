"""No shell module but the state-folder helper calls a file-system function the helper wraps, unless it is listed.

The helper is `treadle/shell/state_folder.py`. Everything Treadle does under its state folder (open, make, list,
lock, remove) goes through it: no link followed, work relative to an open folder descriptor, removal by descriptor
with a device and mount check. This test reads, with `ast`, every other module under `treadle/shell/` and fails
when one uses a file-system function the helper wraps (`os.open`, `os.mkdir`, `os.listdir`, `os.path.realpath`,
`shutil.rmtree`, `tempfile.mkdtemp`, `fcntl.flock`, the built-in `open`, a `Path` method such as `.mkdir` or
`.read_text`, and the rest of `BANNED_FUNCTIONS`, `BANNED_MODULES` and `BANNED_METHODS`).

What it does not claim. Whether a path is under the state folder cannot be decided by reading source: the path is a
value, known only when the code runs. So the check cannot say "this call is on a state-folder path". It does this
instead: every call of a wrapped function outside the helper must be on `ALLOWED_CALLS`, by module, enclosing
function and call, with the number of such calls and a reason saying why its path is not under the state folder
(Shuttle's records, an item file, the ledger repository, the package's own data). A new call, a call in another
function, a second call where one is listed, and an entry that no longer matches a call, all fail. The list is the
review: a reviewer reads each reason. Also not claimed:

- A method is judged by its name, whatever its receiver: `.mkdir` on anything is a call of the wrapped `Path.mkdir`,
  and a method of another class that shares one of those names is flagged too (rename it, or list it with a reason).
  `.replace` and `.remove` are not on the list because `str.replace`, `list.remove` and the helper's own `remove` share
  the names; `os.replace` and `os.remove` are.
- A path that reaches the world through an object a module is handed (a callable or a `Path` argument), or through a
  subprocess (git and Shuttle run with whatever the command does), is not seen. The folder a subprocess runs in is
  made, opened and checked through the helper; what the subprocess does there is its own.
- Only what a module imports and names is judged. The imports are an allow-list (`ALLOWED_IMPORTS`), as the core
  check's are, so `io.open`, `codecs.open`, `posix.open`, `glob`, `importlib` and the like fail until added on purpose.
  Reading a name by text (`getattr`, `eval`, `__import__`, `globals`, `vars`) and a module used as a value are refused.

`check_source` is the checking logic: source text and a module's dotted name in, problems and the wrapped calls found
out. The tests of the check feed it planted modules; the last tests read the real shell. These tests make no folder
and start no process.
"""

import ast
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "treadle" / "shell"
HELPER = SHELL / "state_folder.py"

# The standard library modules a shell module may import, each with the reason. A module not here is refused: that
# closes the routes (`io`, `codecs`, `posix`, `glob`, `importlib`, `ctypes`, `mmap`, `zipfile`, ...) no list of
# names could. Importing one of these is no use of a wrapped function: the uses are judged below.
ALLOWED_IMPORTS = {
    "collections.abc": "annotations",
    "contextlib": "context managers",
    "dataclasses": "plain records",
    "datetime": "the clock, for the time of a ledger line",
    "errno": "error numbers",
    "fcntl": "the lock; every use is judged as a call",
    "json": "documents as text",
    "os": "the environment, process ids and signals; every file-system use is judged as a call",
    "os.path": "paths as text; every file-system use is judged as a call",
    "pathlib": "paths as values; every method that reaches the disk is judged as a call",
    "shutil": "removing a tree; every use is judged as a call",
    "signal": "stopping Shuttle",
    "stat": "mode tests on a value",
    "subprocess": "running git and Shuttle",
    "sys": "the interpreter's name and arguments",
    "tempfile": "scratch folders; every use is judged as a call",
    "typing": "annotations",
}

# Modules whose every attribute is a wrapped call (a use of any name of one is a call to list).
BANNED_MODULES = frozenset({"fcntl", "shutil", "tempfile"})

# Dotted names, as written after import renaming is undone (`import os as o` makes `o.open` be `os.open`).
BANNED_FUNCTIONS = frozenset(
    {f"os.{name}" for name in (
        "open", "fdopen", "mkdir", "makedirs", "rmdir", "removedirs", "unlink", "remove", "rename", "renames",
        "replace", "listdir", "scandir", "lstat", "stat", "fstat", "chmod", "fchmod", "lchmod", "chown", "fchown",
        "lchown", "link", "symlink", "readlink", "truncate", "ftruncate", "utime", "mkfifo", "mknod", "access",
        "chdir", "fchdir", "chroot", "walk", "fwalk", "read", "write", "pread", "pwrite", "sendfile", "fsync",
        "fdatasync", "lseek", "dup", "dup2",
    )}
    | {f"os.path.{name}" for name in (
        "realpath", "exists", "lexists", "isdir", "isfile", "islink", "ismount", "getsize", "getmtime",
        "getatime", "getctime", "samefile", "sameopenfile", "samestat",
    )}
    | {"sys.modules", "sys.meta_path", "sys.path_hooks", "sys.path_importer_cache"}  # a way to a module by name
)  # fmt: skip

# Methods judged by their name alone (the receiver cannot be known).
BANNED_METHODS = frozenset(
    {
        "mkdir", "rmdir", "unlink", "read_text", "write_text", "read_bytes", "write_bytes", "open", "iterdir",
        "is_dir", "is_file", "is_symlink", "is_mount", "exists", "lstat", "stat", "chmod", "lchmod", "rename",
        "touch", "glob", "rglob", "symlink_to", "hardlink_to", "readlink", "resolve", "samefile", "walk",
        "listdir", "scandir", "makedirs", "rmtree",
    }
)  # fmt: skip

# Built-ins that are a wrapped call (`open`) or read a name or run text.
BANNED_CALL_BUILTINS = frozenset({"open"})
BANNED_DYNAMIC_BUILTINS = frozenset(
    {"getattr", "setattr", "delattr", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "breakpoint"}
)
DUNDERS_ALLOWED = frozenset({"__init__", "__enter__", "__exit__", "__name__", "__file__"})

# Where a call of a wrapped function outside the helper is allowed: (module, enclosing function, call) -> (how
# many, why its path is not under the state folder). A method is written with a leading dot. `<module>` is code at
# the top of a module.
ALLOWED_CALLS = {
    ("treadle.shell.ledger", "Ledger._open_at", ".mkdir"): (1, "the ledger repository's own folder, not the state folder (the settings refuse one inside the other)"),
    ("treadle.shell.ledger", "Ledger._open_at", ".iterdir"): (1, "the ledger repository's own folder"),
    ("treadle.shell.ledger", "Ledger._open_at", "os.open"): (1, "the ledger repository's marker file"),
    ("treadle.shell.ledger", "Ledger._open_at", "os.fdopen"): (1, "the ledger repository's marker file"),
    ("treadle.shell.ledger", "_read_marker", ".read_text"): (1, "the ledger repository's marker file"),
    ("treadle.shell.ledger", "_read_marker", ".is_file"): (1, "the ledger repository's marker file"),
    ("treadle.shell.ledger", "_read_marker", ".is_symlink"): (1, "the ledger repository's marker file"),
    ("treadle.shell.ledger", "Ledger._restore", ".unlink"): (1, "an untracked file under the ledger repository's picks/"),
    ("treadle.shell.ledger", "Ledger._restore", ".is_dir"): (1, "the ledger repository's picks/"),
    ("treadle.shell.ledger", "Ledger._restore", "os.walk"): (1, "the ledger repository's picks/"),
    ("treadle.shell.ledger", "Ledger._restore", "os.rmdir"): (1, "an empty folder under the ledger repository's picks/"),
    ("treadle.shell.ledger", "Ledger._restore", ".mkdir"): (1, "the ledger repository's picks/"),
    ("treadle.shell.ledger", "Ledger._locked", "os.open"): (1, "the ledger repository's own folder, locked while a write is made"),
    ("treadle.shell.ledger", "Ledger._locked", "fcntl.flock"): (1, "the lock on the ledger repository's own folder"),
    ("treadle.shell.ledger", "Write._facts", ".is_symlink"): (1, "a pick's state-lines file in the ledger repository"),
    ("treadle.shell.ledger", "Write._facts", ".read_text"): (1, "a pick's state-lines file in the ledger repository"),
    ("treadle.shell.ledger", "Write._facts", ".is_file"): (1, "a pick's state-lines file in the ledger repository"),
    ("treadle.shell.ledger", "Write._facts", "os.listdir"): (1, "a pick's folder in the ledger repository"),
    ("treadle.shell.ledger", "Write._do", ".mkdir"): (1, "a pick's folder in the ledger repository"),
    ("treadle.shell.ledger", "Write._do", "open"): (2, "a pick's files in the ledger repository"),
    ("treadle.shell.place", "make_fixture_place", ".mkdir"): (2, "the `place` command's own scratch clone and its destination folder, named on the command line"),
    ("treadle.shell.place", "make_fixture_place", "shutil.rmtree"): (1, "the destination folder the `place` command made itself, after a failure"),
    ("treadle.shell.place", "make_fixture_place", "tempfile.TemporaryDirectory"): (1, "the `place` command's scratch folder, outside any state folder"),
    ("treadle.shell.place", "make_place_from_item", ".read_bytes"): (1, "the item file named on the command line"),
    ("treadle.shell.commands", "substitute_support", ".resolve"): (1, "a support path beside the item file"),
    ("treadle.shell.schema", "<module>", ".resolve"): (1, "the folder of Treadle's own data files in the package"),
    ("treadle.shell.schema", "load_schema", ".read_text"): (1, "Treadle's own shape files in the package"),
    ("treadle.shell.shuttle", "make_reference", ".read_bytes"): (1, "a file Shuttle was asked to keep, outside the state folder"),
    ("treadle.shell.shuttle", "read_kept", "os.open"): (1, "a file Shuttle kept, read without following a link"),
    ("treadle.shell.shuttle", "read_kept", "os.fdopen"): (1, "a file Shuttle kept"),
    ("treadle.shell.shuttle", "read_kept", "os.fstat"): (1, "a file Shuttle kept"),
    ("treadle.shell.shuttle", "run", "os.path.lexists"): (1, "the record Shuttle writes, in the records folder the call names"),
    ("treadle.shell.shuttle", "run", ".is_file"): (1, "the record Shuttle writes, in the records folder the call names"),
    ("treadle.shell.shuttle", "run", ".mkdir"): (1, "the documents folder the call names"),
    ("treadle.shell.shuttle", "run", ".write_text"): (1, "the request document in the documents folder the call names"),
    ("treadle.shell.shuttle", "_record_bytes", ".open"): (1, "the record Shuttle wrote"),
}  # fmt: skip

CHECKED_PACKAGE = "treadle.shell"
HELPER_MODULE = "treadle.shell.state_folder"
STDLIB = frozenset(sys.stdlib_module_names)
MODULES_AS_NAMES = frozenset(ALLOWED_IMPORTS) | {"os.path"}


def dotted_of(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_banned(name: str) -> bool:
    """A wrapped function; a constant of a banned module (`fcntl.LOCK_EX`, all capitals) is no call."""
    if name in BANNED_FUNCTIONS:
        return True
    return any(name.startswith(module + ".") for module in BANNED_MODULES) and not name.rsplit(".", 1)[1].isupper()


def _aliases(tree: ast.Module, module: str, problems: list[str]) -> dict[str, str]:
    """The name each import binds, at any depth, to the dotted name it stands for; imports are judged here."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                _judge_stdlib_or_treadle(alias.name, node.lineno, problems)
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    aliases[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                here = module.split(".")
                base = ".".join(here[: len(here) - node.level] + ([node.module] if node.module else []))
            _judge_stdlib_or_treadle(base, node.lineno, problems)
            for alias in node.names:
                full = f"{base}.{alias.name}"
                if alias.name == "*":
                    problems.append(f"line {node.lineno}: imports * from {base}; name what is used")
                    continue
                if _is_banned(full):
                    problems.append(f"line {node.lineno}: imports {full} by name; use it as {base}.{alias.name} so the check sees each call")
                if base.split(".")[0] == "treadle" and (alias.name in STDLIB or alias.name == "Path"):
                    problems.append(f"line {node.lineno}: imports {alias.name} from {base}, which is a module that {base} imported itself")
                aliases[alias.asname or alias.name] = full
    return aliases


def _judge_stdlib_or_treadle(name: str, line: int, problems: list[str]) -> None:
    if name == "treadle" or name.startswith("treadle."):
        return
    if name not in ALLOWED_IMPORTS:
        problems.append(f"line {line}: imports {name}, which is not on the allow-list")


def _resolve(node: ast.expr, aliases: dict[str, str]) -> str | None:
    """`a.b.c` for a chain on a plain name, with the first name's import undone; None when it starts on anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name) or node.id not in aliases:
        return None
    return ".".join([aliases[node.id], *reversed(parts)])


def check_source(source: str, module: str) -> tuple[list[str], Counter]:
    """The problems in `source` (the module `module`), and the wrapped calls it makes as a count of (function, call)."""
    tree = ast.parse(source)
    problems: list[str] = []
    found: Counter = Counter()
    aliases = _aliases(tree, module, problems)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

    def enclosing(node: ast.AST) -> str:
        names = []
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
        return ".".join(reversed(names)) or "<module>"

    for node in ast.walk(tree):
        line = f"line {getattr(node, 'lineno', 0)}:"
        if isinstance(node, ast.Name):
            _judge_name(node, aliases, parents, enclosing, found, problems, line)
        elif isinstance(node, ast.Attribute):
            _judge_attribute(node, aliases, parents, enclosing, found, problems, line)
        elif isinstance(node, ast.arg) and node.arg in BANNED_DYNAMIC_BUILTINS | BANNED_CALL_BUILTINS:
            problems.append(f"{line} takes a parameter named {node.arg}; it hides a built-in the check judges")
    return problems, found


def _judge_name(node, aliases, parents, enclosing, found, problems, line) -> None:
    name = node.id
    parent = parents.get(node)
    onward = isinstance(parent, ast.Attribute) and parent.value is node
    if name in aliases:
        target = aliases[name]
        if target in MODULES_AS_NAMES and not onward:
            problems.append(f"{line} uses the module {target} as a value; use only {name}.name")
        elif _is_banned(target):  # a name imported from a module, used by itself (the import is refused too)
            found[(enclosing(node), target)] += 1
        return
    if name in BANNED_DYNAMIC_BUILTINS:
        problems.append(f"{line} uses {name}, which reads a name or runs text")
    elif name in BANNED_CALL_BUILTINS:
        found[(enclosing(node), name)] += 1
    elif name.startswith("__") and name not in DUNDERS_ALLOWED:
        problems.append(f"{line} mentions {name}; a name that starts with __ is refused")


def _judge_attribute(node, aliases, parents, enclosing, found, problems, line) -> None:
    attr = node.attr
    if attr.startswith("__") and attr not in DUNDERS_ALLOWED:
        problems.append(f"{line} uses .{attr}; an attribute that starts with __ is refused")
    resolved = _resolve(node, aliases)
    if resolved is not None:
        segments = resolved.split(".")
        if segments[0] == "treadle" and any(segment in STDLIB for segment in segments[1:]):
            problems.append(f"{line} reaches {resolved}, a standard library module a Treadle module imported itself")
        if _is_banned(resolved):
            found[(enclosing(node), resolved)] += 1
        elif attr in BANNED_METHODS:  # a method of a class read off an imported name, such as Path.mkdir
            found[(enclosing(node), "." + attr)] += 1
    elif attr in BANNED_METHODS:
        found[(enclosing(node), "." + attr)] += 1


def shell_modules() -> list[Path]:
    return sorted(path for path in SHELL.rglob("*.py") if path != HELPER)


def allowed_for(module: str) -> Counter:
    return Counter({(function, call): count for (m, function, call), (count, _) in ALLOWED_CALLS.items() if m == module})


def judge_module(source: str, module: str) -> list[str]:
    """Everything wrong with one shell module: its problems, and each wrapped call not matching the list exactly."""
    problems, found = check_source(source, module)
    allowed = allowed_for(module)
    for key in sorted(set(found) | set(allowed)):
        if found[key] != allowed[key]:
            function, call = key
            problems.append(f"{module} {function}: {found[key]} call(s) of {call}, {allowed[key]} allowed")
    return problems


class TheCheckFails(unittest.TestCase):
    def problems(self, source: str, module: str = "treadle.shell.planted") -> list[str]:
        return judge_module(source, module)

    def test_a_clean_module_passes(self):
        self.assertEqual(self.problems("import os\nfrom pathlib import Path\n\ndef f(p):\n    return os.getpid(), Path(p).name\n"), [])

    def test_a_wrapped_os_call_fails(self):
        for call in ("os.open(p, 0)", "os.mkdir(p)", "os.rmdir(p)", "os.unlink(p)", "os.listdir(p)", "os.lstat(p)",
                     "os.chmod(p, 0)", "os.walk(p)", "os.path.realpath(p)", "os.path.lexists(p)"):
            with self.subTest(call):
                self.assertTrue(self.problems(f"import os\n\ndef f(p):\n    {call}\n"), call)

    def test_a_renamed_import_is_seen(self):
        self.assertTrue(self.problems("import os as o\n\ndef f(p):\n    o.open(p, 0)\n"))
        self.assertTrue(self.problems("import os.path as osp\n\ndef f(p):\n    osp.realpath(p)\n"))
        self.assertTrue(self.problems("from os import path as pth\n\ndef f(p):\n    pth.lexists(p)\n"))

    def test_a_name_imported_from_a_module_is_seen(self):
        problems = self.problems("from os import open as op\n\ndef f(p):\n    op(p, 0)\n")
        self.assertTrue(any("imports os.open by name" in p for p in problems), problems)
        self.assertTrue(any("call(s) of os.open" in p for p in problems), problems)
        self.assertTrue(self.problems("from os import mkdir\n"))
        self.assertTrue(self.problems("from os import *\n"))

    def test_a_banned_module_fails_on_any_name(self):
        for use in ("shutil.rmtree(p)", "shutil.copytree(p, p)", "tempfile.mkdtemp()", "fcntl.flock(1, 2)", "tempfile.TemporaryDirectory()"):
            module = use.split(".")[0]
            with self.subTest(use):
                self.assertTrue(self.problems(f"import {module}\n\ndef f(p):\n    {use}\n"), use)

    def test_the_built_in_open_fails(self):
        self.assertTrue(self.problems("def f(p):\n    open(p)\n"))
        self.assertTrue(self.problems("def f(p):\n    with open(p, 'w') as h:\n        h.write('x')\n"))

    def test_a_path_method_fails_whatever_it_is_called_on(self):
        for method in ("mkdir", "unlink", "rmdir", "read_text", "write_text", "read_bytes", "open", "iterdir", "is_dir",
                       "is_file", "is_symlink", "exists", "stat", "lstat", "chmod", "rename", "resolve", "glob", "touch"):
            with self.subTest(method):
                self.assertTrue(self.problems(f"def f(p):\n    p.{method}()\n"), method)
                self.assertTrue(self.problems(f"from pathlib import Path\n\ndef f(p):\n    Path(p).{method}()\n"), method)

    def test_a_module_used_as_a_value_fails(self):
        self.assertTrue(self.problems("import os\n\ndef f():\n    fs = os\n    return fs\n"))
        self.assertTrue(self.problems("import os\n\ndef f(g):\n    g(os)\n"))
        self.assertTrue(self.problems("from os import path\n\ndef f(g):\n    g(path)\n"))
        self.assertTrue(self.problems("import os\n\ndef f(p):\n    op = os.open\n    op(p, 0)\n"))

    def test_a_standard_library_module_not_listed_fails(self):
        for source in ("import io\n", "import codecs\n", "import posix\n", "import glob\n", "import importlib\n",
                       "import ctypes\n", "from io import open\n", "import builtins\n", "from importlib import import_module\n"):
            with self.subTest(source):
                self.assertTrue(any("not on the allow-list" in p for p in self.problems(source)), source)

    def test_a_name_read_by_text_fails(self):
        for use in ("getattr(os, 'open')", "eval('1')", "exec('1')", "__import__('os')", "globals()", "vars(os)", "setattr(os, 'x', 1)"):
            with self.subTest(use):
                self.assertTrue(self.problems(f"import os\n\ndef f():\n    {use}\n"), use)

    def test_a_dunder_door_fails(self):
        self.assertTrue(self.problems("def f(x):\n    return x.__class__.__subclasses__()\n"))
        self.assertTrue(self.problems("def f():\n    return __builtins__\n"))
        self.assertEqual(self.problems("class A:\n    def __init__(self):\n        self.n = __name__\n"), [])

    def test_a_standard_library_module_read_off_a_treadle_module_fails(self):
        self.assertTrue(self.problems("from treadle.shell import state_folder\n\ndef f(p):\n    state_folder.os.open(p, 0)\n"))
        self.assertTrue(self.problems("from treadle.shell.state_folder import os\n"))
        self.assertTrue(self.problems("from treadle.shell.state_folder import Path\n"))
        self.assertTrue(self.problems("import treadle.shell.place as p\n\ndef f():\n    p.shutil.rmtree('x')\n"))

    def test_a_relative_import_of_the_helper_is_judged_by_where_it_lands(self):
        self.assertEqual(self.problems("from . import state_folder\n\ndef f(p):\n    return state_folder.real_path(p)\n"), [])
        self.assertTrue(self.problems("from .state_folder import os\n"))

    def test_the_helper_itself_is_the_only_module_left_out(self):
        self.assertTrue(HELPER.exists())
        self.assertNotIn(HELPER, shell_modules())
        self.assertIn(SHELL / "place.py", shell_modules())

    def test_a_listed_call_passes_only_as_often_as_listed(self):
        key = ("treadle.shell.planted", "f", ".mkdir")
        self.addCleanup(ALLOWED_CALLS.pop, key, None)
        ALLOWED_CALLS[key] = (1, "a planted reason")
        self.assertEqual(self.problems("def f(p):\n    p.mkdir()\n"), [])
        self.assertTrue(self.problems("def f(p):\n    p.mkdir()\n    p.mkdir()\n"))  # a second call
        self.assertTrue(self.problems("def g(p):\n    p.mkdir()\n"))  # another function
        self.assertTrue(self.problems("def f(p):\n    p.rmdir()\n"))  # another call
        self.assertTrue(self.problems("def f(p):\n    return p\n"))  # an entry that matches no call is stale

    def test_a_method_in_a_class_is_named_with_its_class(self):
        self.assertTrue(any("C.m: 1 call(s) of .unlink" in p for p in self.problems("class C:\n    def m(self, p):\n        p.unlink()\n")))

    def test_a_problem_names_its_line(self):
        self.assertTrue(any(p.startswith("line 3:") for p in self.problems("import os\n\nx = os\n")))

    def test_a_module_that_is_not_python_fails_loudly(self):
        with self.assertRaises(SyntaxError):
            self.problems("def (:\n")


class TheShellLeavesTheStateFolderToTheHelper(unittest.TestCase):
    def test_every_allowed_call_has_a_reason_and_a_real_module(self):
        modules = {dotted_of(path) for path in shell_modules()}
        for (module, function, call), (count, reason) in ALLOWED_CALLS.items():
            with self.subTest((module, function, call)):
                self.assertIn(module, modules)
                self.assertGreater(count, 0)
                self.assertGreater(len(reason.split()), 3, "give the reason this path is not under the state folder")

    def test_every_allowed_import_has_a_reason(self):
        for name, reason in ALLOWED_IMPORTS.items():
            with self.subTest(name):
                self.assertTrue(reason)
                self.assertIn(name.split(".")[0], STDLIB)

    def test_every_shell_module_but_the_helper_passes_with_exactly_the_listed_calls(self):
        paths = shell_modules()
        self.assertGreater(len(paths), 4)
        problems = []
        for path in paths:
            module = dotted_of(path)
            problems += [f"{path.name}: {p}" for p in judge_module(path.read_text(encoding="utf-8"), module)]
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
