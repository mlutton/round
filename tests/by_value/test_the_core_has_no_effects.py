"""Every module under `treadle/core/` is free of effects: a check of its source, read with `ast`.

Where a module sits is its classification: the core is the folder `treadle/core/` and its
sub-folders. The data below says what a core module may use; anything not on it fails, so a new
import or a new name fails until someone adds it here, on purpose. No module is excused: there is
no baseline of exceptions, and a core module that cannot pass is changed, or its effect moves to
`treadle/shell/`.

A core module may:

- import a standard library module only if it is a key of `ALLOWED_NAMES`, and use only the names
  listed for it: `from m import n` passes when `n` is listed for `m`, and `import m` passes when
  every use is `m.n` with `n` listed and nothing after it in the chain (so `json.codecs.open`,
  `dataclasses.sys` and `typing.get_type_hints` fail, though each module is allowed);
- import other modules of `treadle.core`, and use what they define, but not the standard library
  modules they import themselves (`ledger.json.codecs` fails: a module name read off a core module,
  and so does `from treadle.core.ledger import json`);
- not use any `treadle.` chain or import that leaves `treadle.core` (the shell, or a flat module);
- not use a core module as a value (assigned, passed, put in a container, returned): only
  `module.name` passes, as for the standard library;
- not use a frame or generator attribute (`FRAME_ATTRIBUTES`), as an attribute or as a keyword of a
  `match` class pattern;
- not use an attribute or name that starts with `_`, with these exceptions: a single underscore
  on `self` or `cls` (a class's own private state), a bare name with one leading underscore (a
  module's own private helper, which is its own binding), and the dunders in `DUNDER_EXCEPTIONS`;
- use a built-in name only if it is in `BUILTINS_ALLOWED` (`type` with one argument only), whether
  used, assigned or taken as a parameter;
- import only at the top of the module, as plain statements (not in a function, a class, `if`,
  `try` or `with`), and never with `as`;
- import a name from a core module only if that module defines it: a name it imported itself is
  refused, so import it from where it is defined.

What the check does not claim. It judges what a core module imports and names, never what its code
does with an object it is handed. A core function given a `Path` that calls `path.read_text()`, or
given a callable that runs a command, or a hook for `json.loads` or a `default_factory`, passes: no
import or name of the effect appears in the core. What a reviewer looks for is exactly that: a core
function that calls a method on a handed-in object whose result depends on the world (the disk, a
process, the clock, the environment, a lock), or that hands such an object on. The shell hands the
core values and plans, never an object that reaches the world. Also not claimed, because none of it
reaches outside the process: text built from attributes by `str.format`, and changing an allowed
module's own attributes (`json.loads = ...`). `type` is allowed only as a one-argument call by name;
a call that returns `type` (`type(object)(...)`) can still make a class, which reaches nothing
outside the process. What is closed, and tested by planted sources: the reach through an allowed
module, a core module's own imports (a name it imported itself cannot be imported from it, and no
import is renamed or made below the top of a module), a built-in not on `BUILTINS_ALLOWED`, dunder
and underscore attributes, frame and generator attributes, class-pattern keywords, and `treadle`
chains that leave the core. Whether to close the first gap further is the owner's to
rule, and until it is ruled it is a known gap.

`check_source` is the checking logic: source text and a module's dotted name in, a list of
problems out. The tests of the check feed it planted modules, and the last tests walk the real
core. These tests read source text; they make no folder and start no process.
"""

import ast
import builtins
import functools
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "treadle" / "core"

# What a core module may use from the standard library: each module, with the names of it that may
# be used. They are the names the core uses today (and in the in-flight and place modules built to
# the layout), each plain computation over values. A module or a name not here is refused, so `os`,
# `subprocess`, `fcntl`, `pathlib`, `shutil`, `socket`, `tempfile`, `time`, `datetime`, `random`,
# `sys` and any not thought of fail closed, and so does a name of a listed module that reaches the
# world through it (`json.codecs`, `re.enum`, `typing.get_type_hints`). Add one only after asking:
# does it read the disk, the clock, the environment or a process, return a module or an object that
# does, or read an attribute, a frame or a module's namespace, or evaluate a name, from text?
ALLOWED_NAMES = {
    "collections.abc": frozenset({"Collection", "Iterable", "Mapping", "Sequence"}),  # annotations
    "dataclasses": frozenset({"dataclass", "field"}),  # plain records
    "hashlib": frozenset({"sha256"}),  # a hash of bytes it was handed
    "json": frozenset({"JSONDecodeError", "dumps", "loads"}),  # over values; files are the shell's
    "re": frozenset({"compile", "fullmatch"}),  # pattern matching over text
    "typing": frozenset({"Any"}),  # a marker; the names that evaluate a string are not listed
}

# The package a core module may import from, and the one it may not.
CORE_PACKAGE = "treadle.core"
ROOT_PACKAGE = "treadle"

# Module names that may not be read off a core module, or imported as a name from one (the table of
# what each core module imported is the exact rule; this is the backstop for a module not in the
# table). It holds every standard library module name, so an ordinary name that shares one (`copy`,
# `types`) is refused by it: the refusal says what to do, and to allow such a name, rename it, or
# remove it from this set with a comment saying why it is no door to a module.
WORLD_MODULES = frozenset(sys.stdlib_module_names) | {ROOT_PACKAGE}

# Attributes that reach a frame, and through it every local and global of the call stack.
FRAME_ATTRIBUTES = frozenset(
    {
        "gi_frame", "cr_frame", "ag_frame", "tb_frame", "tb_next", "f_back", "f_locals", "f_globals",
        "f_builtins", "f_code", "gi_code", "cr_code", "ag_code", "gi_yieldfrom", "cr_await", "ag_await",
    }
)

# The modules of the core itself: none may be read off another core module or imported as a name
# from one, so a core module is never handed on as a value that carries what it imported.
CORE_MODULE_NAMES = frozenset(path.stem for path in CORE.rglob("*.py") if path.stem != "__init__")
WORLD_MODULES = WORLD_MODULES | CORE_MODULE_NAMES  # extended: the core's own module names too

# The dunders a core module may use, each with its reason. Every other name or attribute that
# starts with `__` is refused (`__class__`, `__subclasses__`, `__globals__`, `__loader__`,
# `__spec__`, `__path__`, `__getattribute__`, `__dict__`, `__builtins__`, ...).
DUNDER_EXCEPTIONS = {
    "__init__": "an error class calls super().__init__ with its message",
    "__name__": "the name of a type, in a refusal's text (type(error).__name__)",
}

# The other uses of a name that starts with `_`, each with its reason (the dunders are above).
PRIVATE_EXCEPTIONS = {
    "self._x, cls._x": "a class reads its own private state",
    "_name (one underscore, a bare name)": "a module's own helper, defined in the module; importing one from another module is refused",
}

# The built-ins a core module may use: the ones it uses today. A bare name that is a built-in and
# is not here is refused, wherever it appears (used, assigned, or taken as a parameter), so `open`,
# `print`, `input`, `exec`, `eval`, `compile`, `getattr`, `globals`, `license`, `credits`, `help` and
# the rest fail closed. A name is added when the code needs it, after asking: does it read the disk,
# a name or an attribute by text, a frame, or evaluate text?
BUILTINS_ALLOWED = frozenset(
    {
        "Exception", "RecursionError", "TypeError", "ValueError",
        "all", "any", "bool", "bytes", "dict", "enumerate", "float", "frozenset", "int", "isinstance",
        "len", "list", "max", "object", "ord", "property", "round", "set", "sorted", "str", "super",
        "tuple", "type",
    }
)  # fmt: skip
# `license`, `credits`, `copyright`, `help`, `exit` and `quit` are added by the `site` module, so they are
# absent from `dir(builtins)` under `python3 -S`; they are listed here so the check holds either way.
BUILTIN_NAMES = frozenset(dir(builtins)) | {"license", "credits", "copyright", "help", "exit", "quit"}


def dotted_of(path: Path) -> tuple[str, bool]:
    """The module a file under the package is, and whether it is a package: treadle/core/m.py is treadle.core.m."""
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    is_package = parts[-1] == "__init__"
    if is_package:
        parts = parts[:-1]
    return ".".join(parts), is_package


def _from_base(node: ast.ImportFrom, module: str, is_package: bool) -> str:
    """The module a `from ... import` names, relative imports resolved against `module`."""
    base = node.module or ""
    if node.level:
        # level 1 is the package the module sits in; each more goes one up.
        here = module.split(".")
        keep = len(here) - node.level + (1 if is_package else 0)
        if keep < 1:
            raise ValueError(f"{module} imports above the package")
        base = ".".join(here[:keep] + ([node.module] if node.module else []))
    return base


def _in_core(name: str) -> bool:
    return name == CORE_PACKAGE or name.startswith(CORE_PACKAGE + ".")


def imported_names(source: str) -> set[str]:
    """Every name a module binds by an import, at any depth."""
    return {
        (alias.asname or alias.name).split(".")[0]
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }


@functools.cache
def _real_table() -> tuple:
    return tuple((k, frozenset(v)) for k, v in _build_table().items())


def _build_table() -> dict[str, set[str]]:
    return {dotted_of(path)[0]: imported_names(path.read_text(encoding="utf-8")) for path in core_modules()}


def core_import_table() -> dict[str, set[str]]:
    """For each real core module (dotted name), the names it binds by an import."""
    return {k: set(v) for k, v in _real_table()}


def _judge_imports(
    tree: ast.Module, module: str, is_package: bool, table: dict[str, set[str]], problems: list[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """Judge each import; return the names bound to a standard library module (name -> module) and
    the names bound to a core module (name -> its dotted name)."""
    bound: dict[str, str] = {}
    from_core: dict[str, str] = {}
    top = {id(node) for node in tree.body}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if id(node) not in top:
            problems.append(f"line {node.lineno}: imports below the top of the module; import at the top, as a plain statement")
        for alias in node.names:
            if alias.asname:
                problems.append(f"line {node.lineno}: imports {alias.name} as {alias.asname}; an import keeps its own name")
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _in_core(alias.name):
                    continue
                if alias.name in ALLOWED_NAMES and "." not in alias.name:
                    bound[alias.name] = alias.name
                elif alias.name == ROOT_PACKAGE or alias.name.startswith(ROOT_PACKAGE + "."):
                    problems.append(f"line {node.lineno}: imports {alias.name}, which is outside {CORE_PACKAGE}")
                else:
                    problems.append(f"line {node.lineno}: imports {alias.name}, which is not on the allow-list")
            continue
        base = _from_base(node, module, is_package)
        for alias in node.names:
            full = f"{base}.{alias.name}"
            if alias.name in WORLD_MODULES and _in_core(base) and base != CORE_PACKAGE:
                problems.append(f"line {node.lineno}: imports the module {full} as a name; import the module itself")
            elif alias.name.startswith("_"):
                problems.append(f"line {node.lineno}: imports {full}; a name that starts with _ is private to its module")
            elif alias.name == "*":
                problems.append(f"line {node.lineno}: imports * from {base}; name what is used")
            elif base in ALLOWED_NAMES:
                if alias.name not in ALLOWED_NAMES[base]:
                    problems.append(f"line {node.lineno}: imports {full}, which is not on the allow-list")
            elif base == CORE_PACKAGE:
                if alias.name not in CORE_MODULE_NAMES:
                    problems.append(f"line {node.lineno}: imports {full}, which is not a module of the core")
                from_core[alias.name] = full  # a core module
            elif _in_core(base):
                if alias.name in table.get(base, set()):
                    problems.append(f"line {node.lineno}: imports {full}, which {base} imported itself; import it from where it is defined")
            elif base == ROOT_PACKAGE or base.startswith(ROOT_PACKAGE + "."):
                problems.append(f"line {node.lineno}: imports {full}, which is outside {CORE_PACKAGE}")
            else:
                problems.append(f"line {node.lineno}: imports {full}, which is not on the allow-list")
    return bound, from_core


def _dotted(node: ast.expr) -> str:
    """`a.b.c` for an attribute chain written on a plain name; empty when it starts on anything else."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _judge_attribute(attr: str, own: bool, line: str, problems: list[str]) -> None:
    """The rules for an attribute read, or a keyword of a class pattern, which reads one."""
    if attr in FRAME_ATTRIBUTES:
        problems.append(f"{line} uses .{attr}; a frame or generator attribute is refused")
    elif attr.startswith("__") and attr not in DUNDER_EXCEPTIONS:
        problems.append(f"{line} uses .{attr}; an attribute that starts with __ is refused")
    elif attr.startswith("_") and not attr.startswith("__") and not own:
        problems.append(f"{line} uses .{attr}; a private attribute is read only on self or cls")


def _judge_uses(
    tree: ast.AST, bound: dict[str, str], from_core: dict[str, str], table: dict[str, set[str]], problems: list[str]
) -> None:
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    for node in ast.walk(tree):
        line = f"line {getattr(node, 'lineno', 0)}:"
        if isinstance(node, ast.Name):
            if node.id in BUILTIN_NAMES and node.id not in BUILTINS_ALLOWED:
                problems.append(f"{line} mentions {node.id}, a built-in that is not on the allow-list")
            elif node.id == "type":
                parent = parents.get(node)
                called = isinstance(parent, ast.Call) and parent.func is node
                if not (called and len(parent.args) == 1 and not parent.keywords and not isinstance(parent.args[0], ast.Starred)):
                    problems.append(f"{line} uses type other than as type(x) with one argument")
            elif node.id.startswith("__") and node.id not in DUNDER_EXCEPTIONS:
                problems.append(f"{line} mentions {node.id}; a name that starts with __ is refused")
            elif node.id in bound or node.id == ROOT_PACKAGE:
                _judge_chain(node, parents, bound.get(node.id), table, problems, line)
            elif node.id in from_core:
                parent = parents.get(node)
                if not (isinstance(parent, ast.Attribute) and parent.value is node):
                    problems.append(f"{line} uses the core module {node.id} as a value; use only {node.id}.name")
                elif parent.attr in WORLD_MODULES or parent.attr in table.get(from_core[node.id], set()):
                    problems.append(f"{line} reads {parent.attr}, which the core module {node.id} imported itself")
        elif isinstance(node, ast.arg) and node.arg in BUILTIN_NAMES and node.arg not in BUILTINS_ALLOWED:
            problems.append(f"{line} mentions {node.arg}, a built-in that is not on the allow-list")
        elif isinstance(node, ast.Attribute):
            own = isinstance(node.value, ast.Name) and node.value.id in ("self", "cls")
            _judge_attribute(node.attr, own, line, problems)
        elif isinstance(node, ast.MatchClass):
            for attr in node.kwd_attrs:
                _judge_attribute(attr, False, line, problems)


def _judge_chain(
    name: ast.Name, parents: dict, module: str | None, table: dict[str, set[str]], problems: list[str], line: str
) -> None:
    """A use of a name bound to a standard library module, or of `treadle`: judge the chain after it."""
    parent = parents.get(name)
    onward = isinstance(parent, ast.Attribute) and parent.value is name
    if module is None:  # `treadle`: the chain must go on into the core
        if not (onward and parent.attr == "core"):
            problems.append(f"{line} reaches {_dotted(parent) if onward else name.id}, which is outside {CORE_PACKAGE}")
        else:  # treadle.core.<module>.<name>: the name is not a module the core module imported
            chain, node = [], parent
            while isinstance(parents.get(node), ast.Attribute) and parents[node].value is node:
                node = parents[node]
                chain.append(node.attr)
            if len(chain) < 2:
                problems.append(f"{line} uses a core module as a value; use only module.name")
            elif chain[1] in WORLD_MODULES or chain[1] in table.get(f"{CORE_PACKAGE}.{chain[0]}", set()):
                problems.append(f"{line} reads {chain[1]}, which the core module {chain[0]} imported itself")
        return
    if not onward:
        problems.append(f"{line} uses the module {module} itself; use only its listed names")
    elif parent.attr not in ALLOWED_NAMES[module]:
        problems.append(f"{line} uses {module}.{parent.attr}, which is not on the allow-list")
    elif isinstance(parents.get(parent), ast.Attribute) and parents[parent].value is parent:
        problems.append(f"{line} goes on past {module}.{parent.attr}; use only the listed name")


def check_source(
    source: str, module: str, is_package: bool = False, table: dict[str, set[str]] | None = None
) -> list[str]:
    """Every way `source`, the module named `module`, is not free of effects; empty when it is.

    `table` says, for each core module, the names it binds by an import; by default it is read from
    the real core, and a test of the check passes its own.
    """
    tree = ast.parse(source)
    problems: list[str] = []
    table = core_import_table() if table is None else table
    bound, from_core = _judge_imports(tree, module, is_package, table, problems)
    _judge_uses(tree, bound, from_core, table, problems)
    return problems


def core_modules() -> list[Path]:
    return sorted(CORE.rglob("*.py"))


class TheCheckFails(unittest.TestCase):
    """Tests of the check itself: a module with one planted fault fails, a clean one passes."""

    def problems(self, source: str, module: str = "treadle.core.planted") -> list[str]:
        return check_source(source, module)

    def fails(self, source: str, said: str | None = None) -> None:
        found = self.problems(source + "\n")
        self.assertTrue(found, f"passed: {source!r}")
        if said is not None:
            self.assertTrue(any(said in line for line in found), found)

    def test_a_clean_module_passes(self):
        source = (
            "import json\nimport re\nimport hashlib\nimport typing\nimport dataclasses\n"
            "from collections.abc import Mapping, Sequence\n"
            "from dataclasses import dataclass, field\nfrom typing import Any\n"
            "from treadle.core import shapes\nfrom treadle.core.ledger import x\nimport treadle.core.schema\n"
            "from . import ledger\nfrom .ledger import y\n"
            "class E(Exception):\n    def __init__(self, m):\n        super().__init__(m)\n        self._m = m\n"
            "    def __post_init__(self): pass\n"
            "def _helper(a): return a\n"
            "def f(a, e: typing.Any): return (re.compile(a).pattern, json.dumps(a), hashlib.sha256(b'').hexdigest(),"
            " type(e).__name__, _helper(a), treadle.core.schema.judge, dataclasses.field(), json.JSONDecodeError)\n"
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
            "from os import *",
            "import collections.abc",
        ):
            with self.subTest(statement=statement):
                self.assertEqual(len(self.problems(statement + "\n")), 1)

    def test_an_import_nobody_listed_fails_until_it_is_added(self):
        found = self.problems("import secrets\n")
        self.assertEqual(len(found), 1)
        self.assertIn("allow-list", found[0])

    def test_a_name_nobody_listed_fails_from_an_allowed_module(self):
        for statement in (
            "from typing import get_type_hints",
            "from __future__ import annotations",
            "from json import codecs",
            "from re import enum",
            "from dataclasses import sys",
            "from collections import deque",
            "from hashlib import file_digest",
        ):
            with self.subTest(statement=statement):
                self.fails(statement, "allow-list")

    def test_an_allowed_module_does_not_hand_out_the_world(self):
        for source in (
            "import json\ndef f(p): return json.codecs.open(p).read()",
            "import dataclasses\ndef f(p): return dataclasses.builtins.open(p).read()",
            "import dataclasses\ndef f(): return dataclasses.sys.modules['os'].system('true')",
            "import typing\ndef f(): return typing.sys.modules['subprocess']",
            "import collections\ndef f(): return collections._sys.modules['os'].environ",
            "import re\ndef f(): return re.enum.sys.argv",
            "import dataclasses\ndef f(x): return dataclasses.inspect.getsource(x)",
            "import hashlib\ndef f(fp): return hashlib.file_digest(fp, 'sha256')",
            "import typing\ndef f(): return typing.operator.attrgetter('system')",
            "import re\ndef f(): return re.functools",
            "import json\ndef f(): return json.decoder.re",
            "import dataclasses as d\nf = d.sys.exit",
            "import typing\ndef f(x: \"__import__('os').getpid()\"): pass\ndef g(): return typing.get_type_hints(f)",
            "import json\nx = json.dumps.__globals__",
        ):
            with self.subTest(source=source):
                self.fails(source)

    def test_a_chain_past_a_listed_name_fails(self):
        self.fails("import json\nx = json.JSONDecodeError.args", "past json.JSONDecodeError")
        self.fails("import json\nx = json", "the module json itself")
        self.fails("import json\nf(json)", "the module json itself")

    def test_dunders_and_private_attributes_fail(self):
        for source in (
            "def f():\n    for c in ().__class__.__base__.__subclasses__():\n        return c.__init__.__globals__['system']('true')",
            "def g(): pass\ndef f(p): return g.__globals__['__builtins__']['open'](p)",
            "def f(p): return __loader__.get_data(p)",
            "def f(p): return __spec__.loader.get_data(p)",
            "def f(m, n): return type(m).__dict__[n]",
            "def f(m): return object.__getattribute__(m, 'system')",
            "def f(): return f.__builtins__['open']",
            "def f(): return f.__globals__['__builtins__'].__import__('os')",
            "def f():\n    try:\n        1/0\n    except Exception as e:\n        return e.__traceback__.tb_frame.f_back.f_globals",
            "def f(x=().__class__.__base__.__subclasses__()): return x",
            "__path__.append('/x')",
            "x = __file__",
            "import treadle.core\ndef f(): return treadle.__dict__['shell']",
            "import treadle.core as c\ndef f(): return c.__package__",
            "def f(m): return m._private",
            "def f(): return other._hidden",
            "import re\ndef f(): return re._compile",
        ):
            with self.subTest(source=source):
                self.fails(source)

    def test_a_module_read_off_a_core_module_fails(self):
        for source in (
            "from treadle.core import ledger\ndef f(p): return ledger.json.codecs.open(p)",
            "from treadle.core import ledger as core\ndef f(): return core.sys.modules",
            "from . import ledger\ndef f(): return ledger.os",
            "from .ledger import json\ndef f(): return json.codecs",
            "import treadle.core.ledger as c\ndef f(): return c.subprocess",
            "import treadle.core.ledger\ndef f(): return treadle.core.ledger.sys",
        ):
            with self.subTest(source=source):
                self.fails(source)
        self.assertEqual(self.problems("from treadle.core import ledger\nx = ledger.check_form\n"), [])
        self.assertEqual(self.problems("import treadle.core.ledger\nx = treadle.core.ledger.check_form\n"), [])

    def test_an_import_is_judged_wherever_it_sits(self):
        for source in (
            "def f():\n    import os\n    return os.getcwd()",
            "if True:\n    import os",
            "try:\n    import os\nexcept ImportError:\n    os = None",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from pathlib import Path",
        ):
            with self.subTest(source=source):
                self.fails(source)

    def test_a_private_name_cannot_be_imported_from_another_module(self):
        self.fails("from treadle.core.ledger import _private", "private to its module")
        self.fails("from json import _default_decoder", "private to its module")

    def test_a_write_through_a_handed_object_is_the_same_known_gap(self):
        self.assertEqual(self.problems("def f(path, s): path.write_text(s)\n"), [])

    def test_the_private_exceptions_are_explained(self):
        self.assertTrue(PRIVATE_EXCEPTIONS and all(PRIVATE_EXCEPTIONS.values()))

    def test_frame_and_generator_attributes_fail(self):
        for source in (
            "def f(p):\n    g = (x for x in [0])\n    return g.gi_frame.f_builtins['open'](p).read()",
            "def f():\n    g = (x for x in [0])\n    return g.gi_frame.f_builtins['__import__']('os').getcwd()",
            "def f(p):\n    g = (x for x in [0])\n    return g.gi_frame.f_globals['json'].codecs.open(p)",
            "async def a():\n    yield 1\ndef f(): return a().ag_frame.f_builtins",
            "async def a(): pass\ndef f(): return a().cr_frame.f_builtins",
            "def f(e): return e.tb_next",
            "def f(g): return g.gi_code",
            "def f(fr): return fr.f_back",
        ):
            with self.subTest(source=source):
                self.fails(source, "refused")

    def test_every_frame_attribute_is_refused_by_itself(self):
        for attr in sorted(FRAME_ATTRIBUTES):
            with self.subTest(attr=attr):
                self.fails(f"def f(x): return x.{attr}", "refused")

    def test_a_standard_library_module_keeps_its_own_name(self):
        for source in (
            "import json as j\ndef f(): return j.dumps",
            "import json as j\ndef f(): return j.codecs",
            "import re as open",
            "import json as print\nprint.dumps(1)",
        ):
            with self.subTest(source=source):
                self.fails(source)

    def test_a_module_imported_in_one_core_module_is_no_door_from_another(self):
        # Two modules: `a` imports (here, under names the check refuses to alias) what `b` then reaches.
        text = "import json\nfrom treadle.core import ledger\nx = ledger.check_form\n"
        table = {"treadle.core.shapes": imported_names(text)}
        self.assertEqual(table["treadle.core.shapes"], {"json", "ledger"})
        for source in (
            "from treadle.core.shapes import json\n",
            "from treadle.core.shapes import ledger\ndef f(): return ledger.json\n",
            "from treadle.core import shapes\ndef f(p): return shapes.json.codecs.open(p)\n",
            "from treadle.core import shapes\ndef f(): return shapes.ledger.json\n",
            "import treadle.core.shapes\ndef f(): return treadle.core.shapes.ledger.json.codecs\n",
        ):
            with self.subTest(source=source):
                self.assertTrue(check_source(source, "treadle.core.b", table=table), source)
        self.assertEqual(check_source("from treadle.core.shapes import x\n", "treadle.core.b", table=table), [])

    def test_a_name_that_is_not_a_core_module_fails(self):
        self.fails("from treadle.core import os\nos.getcwd()", "not a module of the core")
        self.fails("from . import os", "not a module of the core")
        self.fails("def f(a): return type(*a)", "type other than as type(x)")

    def test_an_import_in_a_class_or_any_scope_fails(self):
        for source in (
            "class A:\n    import json\ndef f(p): return A.json.codecs.open(p)",
            "class A:\n    from treadle.core import ledger\ndef f(p): return A.ledger.json.codecs.open(p)",
            "class A:\n    import json\n    def f(self, p): return self.json.codecs.open(p)",
            "def f():\n    import json",
            "if True:\n    import json",
            "try:\n    import json\nexcept ImportError:\n    pass",
            "with x:\n    import json",
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import json",
        ):
            with self.subTest(source=source):
                self.fails(source, "below the top")

    def test_no_import_is_renamed(self):
        for source in (
            "import json as j",
            "from json import loads as l",
            "from treadle.core import ledger as L",
            "import treadle.core.ledger as c",
            "from treadle.core.ledger import check_form as cf",
        ):
            with self.subTest(source=source):
                self.fails(source, "keeps its own name")

    def test_a_built_in_not_on_the_list_fails(self):
        for name in ("license", "credits", "copyright", "help", "open", "print", "input", "getattr", "hasattr", "dir",
                     "memoryview", "iter", "next", "repr", "zip", "range", "min", "sum", "map", "filter", "id"):
            with self.subTest(name=name):
                self.fails(f"def f(): return {name}", "built-in")
        self.fails("def f(license): pass", "built-in")
        for source in ("X = type('X', (), {})", "t = type", "type(type)(1)", "def f(a): return type(*a)", "f(type)", "type(x=1)"):
            with self.subTest(source=source):
                self.fails(source, "type other than as type(x)")
        self.assertEqual(self.problems("def f(x): return type(x).__name__, len(x), isinstance(x, str)\n"), [])

    def test_the_allowed_built_ins_are_built_ins(self):
        self.assertLessEqual(BUILTINS_ALLOWED, BUILTIN_NAMES)

    def test_a_class_pattern_keyword_is_an_attribute_read(self):
        for source in (
            "def f():\n    match ():\n        case object(__class__=t):\n            return t",
            "def f():\n    match ():\n        case object(__base__=b):\n            return b",
            "def f(p):\n    match (x for x in [0]):\n        case object(gi_frame=fr):\n            return fr.f_builtins['open'](p)",
            "def f(x):\n    match x:\n        case object(_hidden=h):\n            return h",
        ):
            with self.subTest(source=source):
                self.fails(source)
        self.assertEqual(self.problems("def f(x):\n    match x:\n        case object(name=n):\n            return n\n"), [])

    def test_a_core_module_is_never_a_value_nor_a_door_to_what_it_imported(self):
        for source in (
            "from treadle.core.ledger import json\ndef f(): return json.decoder.re.enum.sys.modules['os']",
            "from treadle.core.ledger import json\ndef f(p): return json.codecs.open(p)",
            "from treadle.core.ledger import re\ndef f(): return re.enum",
            "from treadle.core.ledger import shapes\ndef f(): return shapes",
            "from treadle.core import ledger\nm = ledger\ndef f(p): return m.json.codecs.open(p)",
            "from treadle.core import ledger\ndef g(self): return self.json.codecs\nx = g(ledger)",
            "from treadle.core import ledger\ndef f(p): return [ledger][0].json.codecs.open(p)",
            "from treadle.core import ledger\ndef f(): return ledger",
            "from . import ledger\nx = {'k': ledger}",
            "import treadle.core.ledger as c\ndef f(): return (c,)",
            "import treadle.core.ledger\nm = treadle.core.ledger",
            "import treadle.core\nx = treadle.core",
            "import treadle.core.ledger\ndef f(): return treadle.core.ledger.json.decoder",
        ):
            with self.subTest(source=source):
                self.fails(source)

    def test_a_private_attribute_of_self_or_cls_passes(self):
        self.assertEqual(self.problems("class A:\n    def f(self): return self._x\n    def g(cls): return cls._y\n"), [])

    def test_an_exception_dunder_passes_and_is_explained(self):
        self.assertEqual(self.problems("def f(e): return type(e).__name__\n"), [])
        for name, reason in DUNDER_EXCEPTIONS.items():
            self.assertTrue(name.startswith("__") and reason, name)

    def test_a_treadle_chain_that_leaves_the_core_fails(self):
        for source in (
            "import treadle.core.schema\ndef f(): return treadle.place",
            "import treadle.core.schema\ndef f(): return treadle.shell.ledger.Ledger",
            "import treadle.core\ntreadle.shell.ledger.Ledger",
            "def f(): return treadle.place.make_place",
            "import treadle.core\ndef f(): return treadle",
            "from treadle import schema",
            "from treadle import place",
            "import treadle.place",
            "import treadle",
            "from treadle import *",
            "from treadle.core import *",
        ):
            with self.subTest(source=source):
                self.fails(source)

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
                self.assertIn("outside treadle.core", found[0])

    def test_a_planted_open_print_or_input_fails(self):
        for source in (
            "open('x')",
            "def f():\n    return open('x').read()",
            "print('x')",
            "input()",
            "reader = open",
            "def f(g=print): pass",
            "exec('1')",
            "eval('1')",
            "__import__('os')",
            "compile('1', 'x', 'eval')",
            "breakpoint()",
            "__builtins__",
            "getattr(json, 'x')",
            "setattr(a, 'b', 1)",
            "globals()",
            "locals()",
            "vars(a)",
            "exit()",
            "def f(print): pass",
        ):
            with self.subTest(source=source):
                found = self.problems(source + "\n")
                self.assertTrue(found and all("mentions" in line for line in found), found)

    def test_a_method_that_shares_a_forbidden_name_is_not_the_builtin(self):
        self.assertEqual(self.problems("import re\nre.compile('a')\nx.open\n"), [])

    def test_known_gap_an_effect_through_an_object_the_core_is_handed_passes(self):
        # Pinned so the gap is stated, not hidden: see "What the check does not claim" above.
        for source in ("def f(path): return path.read_text()", "def f(run): return run(['git', 'status'])"):
            self.assertEqual(self.problems(source + "\n"), [])

    def test_a_problem_names_its_line(self):
        self.assertTrue(self.problems("import json\nimport os\n")[0].startswith("line 2:"))

    def test_an_import_above_the_package_is_an_error(self):
        with self.assertRaises(ValueError):
            check_source("from ... import x\n", "treadle.core.m")

    def test_a_relative_import_is_judged_by_where_it_lands(self):
        self.assertEqual(check_source("from . import ledger\n", "treadle.core", True), [])
        self.assertEqual(check_source("from .. import ledger\n", "treadle.core.sub.m"), [])
        self.assertEqual(len(check_source("from .. import shell\n", "treadle.core.m")), 1)
        self.assertEqual(len(check_source("from .. import place\n", "treadle.core.m")), 1)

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
