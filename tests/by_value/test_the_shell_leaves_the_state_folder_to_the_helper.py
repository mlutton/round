"""No shell module but the state-folder helper calls a file-system function the helper wraps, unless it is listed.

The helper is `treadle/shell/state_folder.py`. Everything Treadle does under its state folder (open, make, list,
lock, remove) goes through it: no link followed, work relative to an open folder descriptor, removal by descriptor
with a device and mount check. This test reads, with `ast`, every other module under `treadle/shell/` and fails
when one uses a file-system function the helper wraps (`os.open`, `os.mkdir`, `os.listdir`, `os.path.realpath`,
`shutil.rmtree`, `tempfile.mkdtemp`, `fcntl.flock`, the built-in `open`, a `Path` method such as `.mkdir` or
`.read_text`, and the rest of `WRAPPED`, `BANNED_MODULES` and `BANNED_METHODS`).

How it is built, as the core check is. For each standard-library module a shell module may import, the names of it
that may be used are an exact list (`ALLOWED_NAMES`); anything else fails, so a chain through a module to another
module (`os.path.os.remove`, `pathlib.os.remove`, `subprocess.os.link`, `os.sys.modules`), a function nobody listed
(`os.lockf`, `os.setxattr`, `os.system`) and `from pathlib import os` all fail. A name of a module that is a wrapped
call is not refused but counted, and must be on `ALLOWED_CALLS`. Imports are an allow-list too (`ALLOWED_IMPORTS`).
A name that starts with `_` is refused when read off a Treadle module, so a shell module cannot reach the helper's
internals.

What it does not claim. Whether a path is under the state folder cannot be decided by reading source: the path is a
value, known only when the code runs. So the check cannot say "this call is on a state-folder path". It does this
instead: every call of a wrapped function outside the helper must be on `ALLOWED_CALLS`, by module, enclosing
function and call, with the number of such calls and a reason saying why its path is not under the state folder, or,
where nothing yet keeps it out, saying so. A new call, a call in another function, a second call where one is
listed, and an entry that no longer matches a call, all fail. The list is the review: a reviewer reads each reason.
The routes that remain unclaimed:

- A method is judged by its name, whatever its receiver, and on every chain, including one read off a name a Treadle
  module imported (`state_folder.Path.unlink`): the names in `BANNED_METHODS` are the public `pathlib.Path` methods
  that reach the disk on Python 3.11 through 3.14 (including `move`, `copy`, `move_into`, `copy_into`, `walk`,
  `is_junction`, `owner`, `group`) and `replace`. A reference counts as a call (`rep = Path.replace`). `replace` has
  no shape rule: a `str.replace` call is listed in `ALLOWED_CALLS` like any other. A method of another class that
  shares a name is flagged too (rename it, or list it with a reason). A public `Path` method a later Python adds is
  not known until it is added to `BANNED_METHODS`.
- A private attribute (`_name`) on any receiver other than `self` or `cls` is listed like a call. `self` and `cls` are
  trusted only where the structure makes them a class's own state: the first parameter of a function directly in a
  class body, never rebound (an assignment, `for`, `with`, `except`, walrus, comprehension, `import`, `def`, `class`,
  `global` or a match capture of that name, or a parameter of that name anywhere else, is refused). A class may have
  only a built-in exception, `object`, a class of its own module, a Treadle class or `ALLOWED_BASES` as a base, never
  a `pathlib`, `os`, `io`, `shutil` or `tempfile` class (so no subclass of `Path` inherits private disk methods), and
  no class keyword. A private `Path` method is therefore reached only through a receiver the check lists.
- Every keyword of a class pattern is refused, whatever its name: each reads an attribute.
- Names off an object whose type is not known from source: a method not on the list, called on a value that reaches
  the disk by another route (a callable or a `Path` handed in), is not seen. Only the attribute names in
  `DOOR_ATTRIBUTES` (a module an object hands out: `.os`, `.sys`, `.parser`) are refused on any receiver.
- A subprocess (git, Shuttle) runs with whatever the command does; the folder it runs in is made, opened and checked
  through the helper, what it does there is its own. Git runs in clones and places by their paths.
- `Folder.fd` is a raw descriptor; the check does not follow what a shell module does with a descriptor except through
  the `os` names above (`os.close` is allowed, `os.read`, `os.write`, `os.fstat` and the rest are wrapped).
- Reading a name by text (`getattr`, `eval`, `__import__`, `globals`, `vars`) and a module used as a value are refused.

`check_source` is the checking logic: source text and a module's dotted name in, problems and the wrapped calls found
out. The tests of the check feed it planted modules, one for each route the check closes; the last tests read the
real shell. These tests make no folder and start no process.
"""

import ast
import builtins
import sys
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELL = ROOT / "treadle" / "shell"
HELPER = SHELL / "state_folder.py"

# The standard library modules a shell module may import, each with the reason. A module not here is refused.
ALLOWED_IMPORTS = {
    "collections.abc": "annotations",
    "contextlib": "context managers",
    "dataclasses": "plain records",
    "datetime": "the clock, for the time of a ledger line",
    "errno": "error numbers",
    "fcntl": "the lock; every name of it is judged as a call",
    "json": "documents as text",
    "os": "the environment, process ids and signals; every file-system name is judged as a call",
    "os.path": "paths as text; every file-system name is judged as a call",
    "pathlib": "paths as values; every method that reaches the disk is judged as a call",
    "shutil": "removing a tree; every name is judged as a call",
    "signal": "stopping Shuttle",
    "stat": "mode tests on a value",
    "subprocess": "running git and Shuttle",
    "sys": "the interpreter's name and arguments",
    "tempfile": "scratch folders; every name is judged as a call",
    "typing": "annotations",
}

# For each allowed module, the names of it a shell module may use (exact: anything else fails). A name that is a
# wrapped call is not here: it is counted and must be on ALLOWED_CALLS. Modules in BANNED_MODULES list no names.
ALLOWED_NAMES = {
    "collections.abc": frozenset({"Callable", "Collection", "Iterable", "Iterator", "Mapping", "Sequence"}),
    "contextlib": frozenset({"contextmanager"}),
    "dataclasses": frozenset({"dataclass", "field"}),
    "datetime": frozenset({"datetime", "timezone"}),
    "errno": frozenset({"errorcode"}),
    "fcntl": frozenset(),
    "json": frozenset({"JSONDecodeError", "dumps", "loads"}),
    "os": frozenset({"environ", "devnull", "getpid", "killpg", "close", "path"}),
    "os.path": frozenset({"dirname", "join"}),
    "pathlib": frozenset({"Path"}),
    "shutil": frozenset(),
    "signal": frozenset(),
    "stat": frozenset(),
    "subprocess": frozenset({"Popen", "run", "CompletedProcess", "TimeoutExpired"}),
    "sys": frozenset({"executable", "argv"}),
    "tempfile": frozenset(),
    "typing": frozenset({"Any", "NamedTuple"}),
}
# In these modules a name in all capitals is a constant (`os.O_RDWR`, `signal.SIGTERM`, `subprocess.PIPE`), no call.
CONSTANT_MODULES = frozenset({"os", "errno", "fcntl", "signal", "stat", "subprocess"})

# Modules whose every function is a wrapped call (a use of any name of one is a call to list).
BANNED_MODULES = frozenset({"fcntl", "shutil", "tempfile"})

# The wrapped functions: dotted names, as written after import renaming is undone.
WRAPPED = frozenset(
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
)  # fmt: skip

# Methods judged by their name alone (the receiver cannot be known): every Path method that reaches the disk,
# Python 3.11 through 3.14, and the names of the os functions that a Path-like object may share.
BANNED_METHODS = frozenset(
    {
        "mkdir", "rmdir", "unlink", "read_text", "write_text", "read_bytes", "write_bytes", "open", "iterdir",
        "is_dir", "is_file", "is_symlink", "is_mount", "is_junction", "is_socket", "is_fifo", "is_block_device",
        "is_char_device", "exists", "lstat", "stat", "chmod", "lchmod", "rename", "touch", "glob", "rglob",
        "symlink_to", "hardlink_to", "link_to", "readlink", "resolve", "samefile", "walk", "owner", "group",
        "copy", "copy_into", "move", "move_into", "replace", "listdir", "scandir", "makedirs", "rmtree",
    }
)  # fmt: skip

# Attribute names that hand out a module from any object (`pathlib.os`, `x.parser`): refused on any receiver.
DOOR_ATTRIBUTES = frozenset(
    {"os", "sys", "shutil", "io", "builtins", "importlib", "ctypes", "posix", "subprocess", "pathlib", "tempfile",
     "fcntl", "glob", "codecs", "posixpath", "genericpath", "parser", "pathmod"}
)  # fmt: skip

# Built-ins that are a wrapped call (`open`) or read a name or run text.
BANNED_CALL_BUILTINS = frozenset({"open"})
BANNED_DYNAMIC_BUILTINS = frozenset(
    {"getattr", "setattr", "delattr", "eval", "exec", "compile", "__import__", "globals", "locals", "vars", "breakpoint"}
)
DUNDERS_ALLOWED = frozenset({"__init__", "__enter__", "__exit__", "__name__", "__file__"})

# `self` and `cls` are trusted for a class's own private state only where the structure makes them what they say:
# the first parameter of a function directly in a class body, never rebound (see `_judge_structure`).
OWN_NAMES = frozenset({"self", "cls"})

# The base classes a shell class may have, besides a built-in exception, `object` and a class of this module or of
# another Treadle module. A class whose base is anything else from the standard library, `Path` and its kin included,
# inherits what the check cannot see.
ALLOWED_BASES = {
    "typing.NamedTuple": "a plain record",
}

# Where a call of a wrapped function outside the helper is allowed: (module, enclosing function, call) -> (how
# many, why its path is not under the state folder, or what holds it today). A method is written with a leading
# dot. `<module>` is code at the top of a module.
LEDGER = "the ledger repository, which Ledger.open refuses to be inside the state folder or to hold it (a Ledger made directly skips that check)"
SHUTTLE = "a path the caller passes; no Treadle code calls this yet, so nothing yet keeps it out of the state folder: whoever connects it must, or must go through the helper"
PLACE_COMMAND = "the `place` command's own folder, named on the command line; nothing refuses one inside the state folder"
PACKAGE = "Treadle's own data in the package, not the state folder (the settings refuse a state folder inside Treadle's checkout)"
ALLOWED_CALLS = {
    ("treadle.shell.ledger", "Ledger._open_at", ".mkdir"): (1, f"the folder of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._open_at", ".iterdir"): (1, f"the folder of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._open_at", "os.open"): (1, f"the marker file of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._open_at", "os.fdopen"): (1, f"the marker file of {LEDGER}"),
    ("treadle.shell.ledger", "_read_marker", ".read_text"): (1, f"the marker file of {LEDGER}"),
    ("treadle.shell.ledger", "_read_marker", ".is_file"): (1, f"the marker file of {LEDGER}"),
    ("treadle.shell.ledger", "_read_marker", ".is_symlink"): (1, f"the marker file of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._restore", ".unlink"): (1, f"an untracked file under picks/ of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._restore", ".is_dir"): (1, f"picks/ of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._restore", "os.walk"): (1, f"picks/ of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._restore", "os.rmdir"): (1, f"an empty folder under picks/ of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._restore", ".mkdir"): (1, f"picks/ of {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._locked", "os.open"): (1, f"the folder of {LEDGER}, locked while a write is made"),
    ("treadle.shell.ledger", "Ledger._locked", "fcntl.flock"): (1, f"the lock on the folder of {LEDGER}"),
    ("treadle.shell.ledger", "Write._facts", ".is_symlink"): (1, f"a pick's state-lines file in {LEDGER}"),
    ("treadle.shell.ledger", "Write._facts", ".read_text"): (1, f"a pick's state-lines file in {LEDGER}"),
    ("treadle.shell.ledger", "Write._facts", ".is_file"): (1, f"a pick's state-lines file in {LEDGER}"),
    ("treadle.shell.ledger", "Write._facts", "os.listdir"): (1, f"a pick's folder in {LEDGER}"),
    ("treadle.shell.ledger", "Write._do", ".mkdir"): (1, f"a pick's folder in {LEDGER}"),
    ("treadle.shell.ledger", "Write._do", "open"): (2, f"a pick's files in {LEDGER}"),
    ("treadle.shell.ledger", "Ledger._open_at", "._git"): (3, "a private method of the Ledger class, called by the class's own classmethod on the instance it just made; no disk call of its own"),
    ("treadle.shell.ledger", "Ledger._open_at", "._locked"): (1, "a private method of the Ledger class, called by the class's own classmethod on the instance it just made"),
    ("treadle.shell.ledger", "Ledger._open_at", "._show"): (1, "a private method of the Ledger class, called by the class's own classmethod on the instance it just made"),
    ("treadle.shell.ledger", "Ledger._open_at", "._succeeds"): (1, "a private method of the Ledger class, called by the class's own classmethod on the instance it just made"),
    ("treadle.shell.ledger", "Ledger.write", "._open"): (1, "the private state of the Write object that Ledger.write made and closes"),
    ("treadle.shell.ledger", "Ledger.write", "._broken"): (1, "the private state of the Write object that Ledger.write made and checks"),
    ("treadle.shell.place", "make_fixture_place", ".mkdir"): (2, f"the scratch clone (in a temporary folder) and the destination of the `place` command: {PLACE_COMMAND}"),
    ("treadle.shell.place", "make_fixture_place", "shutil.rmtree"): (1, f"the destination the `place` command made itself, after a failure: {PLACE_COMMAND}"),
    ("treadle.shell.place", "make_fixture_place", "tempfile.TemporaryDirectory"): (1, "the `place` command's scratch folder, in the system's temporary folder"),
    ("treadle.shell.place", "make_place_from_item", ".read_bytes"): (1, "the item file named on the command line; nothing refuses one inside the state folder"),
    ("treadle.shell.commands", "substitute_support", ".resolve"): (1, "a support path named in an item, beside the item file; nothing refuses one inside the state folder, and it is only resolved, not opened"),
    ("treadle.shell.schema", "<module>", ".resolve"): (1, f"the folder of {PACKAGE}"),
    ("treadle.shell.schema", "load_schema", ".read_text"): (1, f"the shape files of {PACKAGE}"),
    ("treadle.shell.shuttle", "make_reference", ".read_bytes"): (1, f"a file Shuttle was asked to keep: {SHUTTLE}"),
    ("treadle.shell.shuttle", "read_kept", "os.open"): (1, f"a file Shuttle kept, read without following a link: {SHUTTLE}"),
    ("treadle.shell.shuttle", "read_kept", "os.fdopen"): (1, f"a file Shuttle kept: {SHUTTLE}"),
    ("treadle.shell.shuttle", "read_kept", "os.fstat"): (1, f"a file Shuttle kept: {SHUTTLE}"),
    ("treadle.shell.shuttle", "run", "os.path.lexists"): (1, f"the record Shuttle writes, in the records folder the call names: {SHUTTLE}"),
    ("treadle.shell.shuttle", "run", ".is_file"): (1, f"the record Shuttle writes, in the records folder the call names: {SHUTTLE}"),
    ("treadle.shell.shuttle", "run", ".mkdir"): (1, f"the documents folder the call names: {SHUTTLE}"),
    ("treadle.shell.shuttle", "run", ".write_text"): (1, f"the request document in the documents folder the call names: {SHUTTLE}"),
    ("treadle.shell.shuttle", "_record_bytes", ".open"): (1, f"the record Shuttle wrote: {SHUTTLE}"),
}  # fmt: skip

CHECKED_PACKAGE = "treadle.shell"
HELPER_MODULE = "treadle.shell.state_folder"
STDLIB = frozenset(sys.stdlib_module_names)
MODULES_AS_NAMES = frozenset(ALLOWED_IMPORTS)


def dotted_of(path: Path) -> str:
    parts = list(path.relative_to(ROOT).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _is_wrapped(module: str, attr: str) -> bool:
    """Is `module.attr` a wrapped call: on the list, or any name of a banned module that is not a constant."""
    if f"{module}.{attr}" in WRAPPED:
        return True
    return module in BANNED_MODULES and not attr.isupper()


def _is_allowed_name(module: str, attr: str) -> bool:
    return attr in ALLOWED_NAMES.get(module, ()) or (attr.isupper() and module in CONSTANT_MODULES)


def _treadle_private(parts: list[str]) -> bool:
    return any(part.startswith("_") and part not in DUNDERS_ALLOWED for part in parts)


def _aliases(tree: ast.Module, module: str, problems: list[str]) -> dict[str, str]:
    """The name each import binds, at any depth, to the dotted name it stands for; imports are judged here."""
    aliases: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                _judge_module_name(alias.name, node.lineno, problems)
                if alias.asname:
                    aliases[alias.asname] = alias.name
                else:
                    aliases[alias.name.split(".")[0]] = alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                here = module.split(".")
                base = ".".join(here[: len(here) - node.level] + ([node.module] if node.module else []))
            _judge_module_name(base, node.lineno, problems)
            for alias in node.names:
                full = f"{base}.{alias.name}"
                line = f"line {node.lineno}:"
                if alias.name == "*":
                    problems.append(f"{line} imports * from {base}; name what is used")
                    continue
                if base.split(".")[0] == "treadle":
                    if _treadle_private(full.split(".")):
                        problems.append(f"{line} imports {full}; a name that starts with _ is private to its module")
                    if alias.name in STDLIB or alias.name == "Path":
                        problems.append(f"{line} imports {alias.name} from {base}, which is a module that {base} imported itself")
                elif base in ALLOWED_IMPORTS:
                    if _is_wrapped(base, alias.name):
                        problems.append(f"{line} imports {full} by name; use it as {base}.{alias.name} so the check sees each call")
                    elif not _is_allowed_name(base, alias.name):
                        problems.append(f"{line} imports {full}, which is not on the allow-list of names of {base}")
                aliases[alias.asname or alias.name] = full
    return aliases


def _judge_module_name(name: str, line: int, problems: list[str]) -> None:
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
    _judge_structure(tree, aliases, problems)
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
        elif isinstance(node, ast.MatchClass) and node.kwd_attrs:
            problems.append(f"{line} a class pattern with keywords ({', '.join(node.kwd_attrs)}) reads each as an attribute; match by position or test the value")
        elif isinstance(node, ast.arg) and node.arg in BANNED_DYNAMIC_BUILTINS | BANNED_CALL_BUILTINS:
            problems.append(f"{line} takes a parameter named {node.arg}; it hides a built-in the check judges")
    return problems, found


def _binding_names(node: ast.AST) -> list[str]:
    """The names a node binds, other than as a plain `Name` in a store context."""
    if isinstance(node, ast.ExceptHandler):
        return [node.name] if node.name else []
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.alias):
        return [(node.asname or node.name).split(".")[0]]
    if isinstance(node, (ast.MatchAs, ast.MatchStar)):
        return [node.name] if node.name else []
    if isinstance(node, ast.MatchMapping):
        return [node.rest] if node.rest else []
    if isinstance(node, (ast.Global, ast.Nonlocal)):
        return list(node.names)
    return []


def _judge_structure(tree: ast.Module, aliases: dict[str, str], problems: list[str]) -> None:
    """`self` and `cls` mean a method's first parameter and nothing else; a class has no outside base.

    So a private attribute read on `self` or `cls` is always a class's own state, and a class cannot inherit what
    the check cannot see (`class P(Path)` has `Path`'s private disk methods on `self`).
    """
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    local_classes = {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    for node in ast.walk(tree):
        line = f"line {getattr(node, 'lineno', 0)}:"
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if node.id in OWN_NAMES:
                problems.append(f"{line} rebinds {node.id}; it is only a method's first parameter")
            if node.id in local_classes:
                problems.append(f"{line} rebinds the class name {node.id}")
        for name in _binding_names(node):
            if name in OWN_NAMES:
                problems.append(f"{line} binds {name} other than as a parameter")
            elif name in local_classes and not isinstance(node, ast.ClassDef):
                problems.append(f"{line} rebinds the class name {name}")
        if isinstance(node, ast.arg) and node.arg in OWN_NAMES:
            owner = parents.get(parents.get(node))  # an `arg`'s parent is the `arguments`, whose parent is the function
            first = None
            if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                positional = [*owner.args.posonlyargs, *owner.args.args]
                first = positional[0] if positional else None
            in_class = isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)) and isinstance(parents.get(owner), ast.ClassDef)
            if not (in_class and first is node):
                problems.append(f"{line} {node.arg} is a parameter other than the first of a method; it is refused so that self and cls mean one thing")
        if isinstance(node, ast.ClassDef):
            _judge_bases(node, aliases, local_classes, problems, line)


def _judge_bases(node: ast.ClassDef, aliases: dict[str, str], local_classes: set[str], problems: list[str], line: str) -> None:
    if node.keywords:
        problems.append(f"{line} class {node.name} has class keywords (a metaclass or more); they are refused")
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id not in aliases:
            builtin = getattr(builtins, base.id, None)
            if base.id == "object" or (isinstance(builtin, type) and issubclass(builtin, BaseException)) or base.id in local_classes:
                continue
            problems.append(f"{line} class {node.name} has the base {base.id}, which is not a built-in exception, object or a class of this module")
            continue
        resolved = _resolve(base, aliases) if isinstance(base, (ast.Name, ast.Attribute)) else None
        if resolved is None:
            problems.append(f"{line} class {node.name} has a base the check cannot resolve; it is refused")
        elif resolved in ALLOWED_BASES:
            continue
        elif resolved.split(".")[0] == "treadle" and resolved.rsplit(".", 1)[1] != "Path" and not any(
            segment in STDLIB for segment in resolved.split(".")[1:]
        ):
            continue
        else:
            problems.append(f"{line} class {node.name} has the base {resolved}, which is not on the list of bases (ALLOWED_BASES)")


def _judge_name(node, aliases, parents, enclosing, found, problems, line) -> None:
    name = node.id
    parent = parents.get(node)
    onward = isinstance(parent, ast.Attribute) and parent.value is node
    if name in aliases:
        target = aliases[name]
        if target in MODULES_AS_NAMES and not onward:
            problems.append(f"{line} uses the module {target} as a value; use only {name}.name")
        elif name.startswith("_") and target.startswith("treadle."):
            problems.append(f"{line} uses {name}, a private name of a Treadle module")
        return
    if name in BANNED_DYNAMIC_BUILTINS:
        problems.append(f"{line} uses {name}, which reads a name or runs text")
    elif name in BANNED_CALL_BUILTINS:
        found[(enclosing(node), name)] += 1
    elif name.startswith("__") and name not in DUNDERS_ALLOWED:
        problems.append(f"{line} mentions {name}; a name that starts with __ is refused")


def _judge_method_name(attr, node, enclosing, found, problems, line, own=False) -> None:
    """The rules for an attribute read on any receiver, or a keyword of a class pattern, which reads one.

    `own` is a read on `self` or `cls`: a class's own private state.
    """
    if attr.startswith("__") and attr not in DUNDERS_ALLOWED:
        problems.append(f"{line} uses .{attr}; an attribute that starts with __ is refused")
    elif attr.startswith("_") and not attr.startswith("__") and not own:
        found[(enclosing(node), "." + attr)] += 1  # a private attribute of another object: listed, with a reason
    elif attr in DOOR_ATTRIBUTES:
        problems.append(f"{line} uses .{attr}, which hands out a module")
    elif attr in BANNED_METHODS:
        found[(enclosing(node), "." + attr)] += 1


def _judge_attribute(node, aliases, parents, enclosing, found, problems, line) -> None:
    attr = node.attr
    base = _resolve(node.value, aliases)
    resolved = None if base is None else f"{base}.{attr}"
    if resolved is not None:
        segments = resolved.split(".")
        if segments[0] == "treadle":
            if any(segment in STDLIB for segment in segments[1:]):
                problems.append(f"{line} reaches {resolved}, a standard library module a Treadle module imported itself")
            if _treadle_private(segments):
                problems.append(f"{line} reaches {resolved}; a name that starts with _ is private to its module")
            # no return: a method read off a name a Treadle module imported (`state_folder.Path.unlink`) is judged too
        elif base in MODULES_AS_NAMES:  # the first name read off an allowed module
            if _is_wrapped(base, attr):
                found[(enclosing(node), resolved)] += 1
            elif not _is_allowed_name(base, attr):
                problems.append(f"{line} uses {resolved}, which is not on the allow-list of names of {base}")
            return
    own = isinstance(node.value, ast.Name) and node.value.id in OWN_NAMES  # bound only as a method's first parameter
    _judge_method_name(attr, node, enclosing, found, problems, line, own)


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


class TheRoutesAroundTheListsAreClosed(unittest.TestCase):
    """One planted module for each route found by review; each must fail for the reason named."""

    def problems(self, source: str) -> list[str]:
        return judge_module(source, "treadle.shell.planted")

    def assertFailsWith(self, source: str, text: str) -> None:
        problems = self.problems(source)
        self.assertTrue(any(text in problem for problem in problems), (text, problems))

    def test_a_module_reached_as_an_attribute_of_an_allowed_module(self):
        for source, name in (
            ("import os\n\ndef f(p):\n    os.path.os.remove(p)\n", "os.path.os"),
            ("import os\n\ndef f(p, q):\n    os.path.os.replace(p, q)\n", "os.path.os"),
            ("import os\n\ndef f(p, q):\n    os.path.os.symlink(p, q)\n", "os.path.os"),
            ("import pathlib\n\ndef f(p):\n    pathlib.os.remove(p)\n", "pathlib.os"),
            ("import subprocess\n\ndef f(p, q):\n    subprocess.os.link(p, q)\n", "subprocess.os"),
            ("import contextlib\n\ndef f(p):\n    contextlib.os.remove(p)\n", "contextlib.os"),
            ("import os\n\ndef f(p):\n    os.sys.modules['os'].remove(p)\n", "os.sys"),
            ("import dataclasses\n\ndef f(p):\n    dataclasses.sys.modules['os'].remove(p)\n", "dataclasses.sys"),
            ("import shutil\n\ndef f(p):\n    shutil.os.remove(p)\n", "call(s) of shutil.os"),
        ):
            with self.subTest(source):
                self.assertFailsWith(source, name)

    def test_a_module_imported_by_name_from_an_allowed_module(self):
        for source, name in (
            ("from pathlib import os as o\n\ndef f(p):\n    o.remove(p)\n", "pathlib.os"),
            ("from subprocess import os\n\ndef f(p):\n    os.removedirs(p)\n", "subprocess.os"),
            ("from os import sys as s\n\ndef f(p):\n    s.modules['os'].remove(p)\n", "os.sys"),
            ("from os import system\n", "os.system"),
            ("from pathlib import PurePath\n", "pathlib.PurePath"),
        ):
            with self.subTest(source):
                self.assertFailsWith(source, name)

    def test_every_class_pattern_keyword_is_refused_whatever_its_name(self):
        for name in ("mkdir", "replace", "rename", "_delete", "os", "__class__", "anything", "x"):
            with self.subTest(name):
                source = f"from pathlib import Path\n\ndef f(p):\n    match Path(p):\n        case Path({name}=k):\n            k()\n"
                self.assertFailsWith(source, "class pattern with keywords")
        self.assertEqual(self.problems("def f(p):\n    match p:\n        case (a, b):\n            return a\n        case {'k': v}:\n            return v\n"), [])

    def test_os_functions_nobody_listed_fail(self):
        for name in ("lockf", "setxattr", "removexattr", "system", "posix_spawn", "posix_fallocate", "writev",
                     "copy_file_range", "popen", "execv", "getcwd"):
            with self.subTest(name):
                self.assertFailsWith(f"import os\n\ndef f(p):\n    os.{name}(p)\n", f"os.{name}, which is not on the allow-list")

    def test_a_path_method_added_in_newer_pythons_is_a_call(self):
        for method in ("move", "copy", "copy_into", "move_into", "is_junction", "is_socket", "is_fifo", "owner", "group", "walk"):
            with self.subTest(method):
                self.assertFailsWith(f"from pathlib import Path\n\ndef f(p, q):\n    Path(p).{method}(q)\n", f"call(s) of .{method}")

    def test_a_module_handed_out_by_an_object_fails(self):
        self.assertFailsWith("def f(p):\n    return p.parser.os\n", "hands out a module")
        self.assertFailsWith("def f(p):\n    return p.os\n", "hands out a module")

    def test_a_private_name_of_a_treadle_module_is_refused(self):
        self.assertFailsWith("from treadle.shell import state_folder\n\ndef f(fd):\n    state_folder._open_below(fd, '..', True)\n", "private")
        self.assertFailsWith("from treadle.shell.state_folder import _remove_entry\n", "starts with _")
        self.assertFailsWith("from treadle.shell.state_folder import _remove_entry as r\n\ndef f():\n    r(1, 'x', (1, 1))\n", "starts with _")
        self.assertFailsWith("import treadle.shell.place as p\n\ndef f():\n    p._git('x')\n", "private")
        self.assertEqual(self.problems("from treadle.shell import state_folder\n\ndef f(p):\n    return state_folder.real_path(p)\n"), [])

    def test_a_method_read_off_a_name_a_treadle_module_imported_is_judged(self):
        for source in ("from treadle.shell import state_folder\n\ndef f(p):\n    state_folder.Path.unlink(p)\n",
                       "from treadle.shell import shuttle\n\ndef f(p):\n    shuttle.Path.mkdir(p)\n",
                       "import treadle.shell.place as pl\n\ndef f(p):\n    pl.Path(p).unlink()\n"):
            with self.subTest(source):
                self.assertTrue(any("call(s) of ." in p for p in self.problems(source)), source)

    def test_a_private_attribute_of_another_object_is_listed_not_free(self):
        for source in ("from pathlib import Path\n\ndef f(p):\n    Path(p)._delete()\n",
                       "from pathlib import Path\n\ndef f(p, q):\n    Path(q)._copy_from(Path(p))\n",
                       ):
            with self.subTest(source):
                self.assertFailsWith(source, "call(s) of ._")
        self.assertEqual(self.problems("class C:\n    def f(self):\n        return self._x\n    @classmethod\n    def g(cls):\n        return cls._y\n"), [])

    def test_every_use_of_replace_is_counted_whatever_its_shape(self):
        for source in ("from pathlib import Path\n\ndef f(p, q):\n    Path(p).replace(target=q)\n",
                       "from pathlib import Path\n\ndef f(p, q):\n    Path(p).replace(*[q])\n",
                       "from pathlib import Path\n\ndef f(p, q):\n    rep = Path.replace\n    rep(Path(p), q)\n",
                       "from pathlib import Path\n\ndef f(p, q):\n    Path.replace(Path(p), q)\n",
                       "from treadle.shell import state_folder\n\ndef f(p, q):\n    state_folder.Path.replace(state_folder.Path(p), q)\n",
                       "def f(p, q):\n    p.replace(q)\n",
                       "def f(s):\n    return s.replace('a', 'b')\n",
                       "def f(s):\n    return s.replace('a', 'b', 1)\n"):
            with self.subTest(source):
                self.assertFailsWith(source, "call(s) of .replace")

    def test_a_listed_replace_passes_as_any_listed_call_does(self):
        key = ("treadle.shell.planted", "f", ".replace")
        self.addCleanup(ALLOWED_CALLS.pop, key, None)
        ALLOWED_CALLS[key] = (1, "a planted reason: a string, not a path")
        self.assertEqual(self.problems("def f(s):\n    return s.replace('a', 'b')\n"), [])

    def test_self_and_cls_are_trusted_only_as_the_first_parameter_of_a_method(self):
        for source in (
            "from pathlib import Path\n\nclass P(Path):\n    def gone(self):\n        self._delete()\n",
            "from pathlib import Path\n\ndef f(p):\n    self = Path(p)\n    self._delete()\n",
            "def f(self):\n    self._delete()\n",
            "from pathlib import Path\n\ndef f(p):\n    (lambda self: self._delete())(Path(p))\n",
            "from pathlib import Path\n\ndef f(p):\n    for cls in [Path(p)]:\n        cls._delete()\n",
            "from pathlib import Path\n\ndef f(p):\n    with Path(p) as self:\n        self._delete()\n",
            "from pathlib import Path\n\ndef f(p):\n    try:\n        pass\n    except Exception as self:\n        pass\n",
            "from pathlib import Path\n\ndef f(p):\n    if (self := Path(p)):\n        self._delete()\n",
            "from pathlib import Path\n\ndef f(p):\n    return [self._delete() for self in [Path(p)]]\n",
            "class C:\n    def m(x, self):\n        return self._y\n",
            "class C:\n    def m(*self):\n        return 1\n",
            "class C:\n    def m(this, *, self=None):\n        return 1\n",
            "class C:\n    def m(self):\n        def inner(self):\n            return self._y\n        return inner\n",
            "class C:\n    def m(self):\n        self = 1\n",
            "class C:\n    def m(self):\n        import os as self\n",
            "class C:\n    def m(self):\n        def self(): pass\n",
            "class C:\n    def m(self):\n        match 1:\n            case x as self:\n                pass\n",
            "def f(p):\n    global self\n",
        ):
            with self.subTest(source):
                self.assertTrue(self.problems(source), source)

    def test_a_class_with_only_its_own_state_still_passes(self):
        source = ("class E(Exception):\n    def __init__(self, m):\n        super().__init__(m)\n        self._m = m\n"
                  "    @classmethod\n    def make(cls):\n        return cls._k\n"
                  "class F(E):\n    def go(self):\n        return self._m\n")
        self.assertEqual(self.problems(source), [])

    def test_a_class_with_a_base_from_outside_is_refused(self):
        for base, imports in (
            ("Path", "from pathlib import Path\n"),
            ("pathlib.Path", "import pathlib\n"),
            ("pathlib.PurePath", "import pathlib\n"),
            ("os.PathLike", "import os\n"),
            ("io.IOBase", ""),
            ("shutil.Error", "import shutil\n"),
            ("tempfile.TemporaryDirectory", "import tempfile\n"),
            ("subprocess.Popen", "import subprocess\n"),
            ("json.JSONDecodeError", "import json\n"),
            ("state_folder.Path", "from treadle.shell import state_folder\n"),
            ("Path[str]", "from pathlib import Path\n"),
            ("make_base()", ""),
            ("dict", ""),
            ("list", ""),
            ("Unknown", ""),
        ):
            with self.subTest(base):
                source = f"{imports}\nclass P({base}):\n    def m(self):\n        return 1\n"
                self.assertTrue(any("base" in p for p in self.problems(source)), (base, self.problems(source)))

    def test_a_class_name_cannot_be_rebound_to_something_else(self):
        self.assertTrue(self.problems("from pathlib import Path\n\nclass A(Exception):\n    pass\n\nA = Path\n\nclass B(A):\n    def m(self):\n        self._delete()\n"))

    def test_a_metaclass_or_class_keyword_is_refused(self):
        self.assertTrue(self.problems("class A(metaclass=type):\n    pass\n"))

    def test_the_bases_that_are_allowed(self):
        source = ("from typing import Any\nimport typing\nfrom treadle.shell.ledger import LedgerError\n\n"
                  "class Local(Exception):\n    pass\n\nclass Child(LedgerError, Local):\n    pass\n\n"
                  "class Rec(typing.NamedTuple):\n    a: int\n\nclass Plain(object):\n    pass\n\nclass Err(ValueError):\n    pass\n")
        self.assertEqual(self.problems(source), [])

    def test_the_names_that_are_allowed_are_used_and_exact(self):
        self.assertEqual(self.problems("import os\nimport os.path\n\ndef f(a):\n    return os.path.join(a, os.environ['X']), os.O_RDWR, os.getpid()\n"), [])
        self.assertEqual(self.problems("import signal\nimport subprocess\n\ndef f():\n    return signal.SIGTERM, subprocess.PIPE, subprocess.Popen\n"), [])
        self.assertFailsWith("import signal\n\ndef f(p):\n    signal.pthread_kill(p, 1)\n", "signal.pthread_kill")


class TheShellLeavesTheStateFolderToTheHelper(unittest.TestCase):
    def test_every_allowed_call_has_a_reason_and_a_real_module(self):
        modules = {dotted_of(path) for path in shell_modules()}
        for (module, function, call), (count, reason) in ALLOWED_CALLS.items():
            with self.subTest((module, function, call)):
                self.assertIn(module, modules)
                self.assertGreater(count, 0)
                self.assertGreater(len(reason.split()), 3, "give the reason this path is not under the state folder")

    def test_every_allowed_module_has_a_name_list_and_a_reason(self):
        self.assertEqual(set(ALLOWED_IMPORTS), set(ALLOWED_NAMES))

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
