"""The ledger: the one way anything in Treadle writes or reads Treadle's record of its picks.

The ledger is a private git repository. Nothing outside this module knows that;
nothing outside it runs git on the ledger. What a pick holds is opaque JSON to
this module, apart from the identifiers it is told about, which each have one
fixed form and are checked on write.

Layout, one folder per pick:

    picks/<pick id>/item.json        the item as released, written once
    picks/<pick id>/lines.jsonl      append-only state lines; the last is current
    picks/<pick id>/outcome.json     the outcome, written once
    picks/<pick id>/ruling-<n>.json  one per ruling, each written once

Every write is one git commit, made by this module while it holds the ledger
lock (an exclusive flock on the ledger folder itself, so it makes no file). A failed write raises and puts the ledger back to its last
commit, so nothing uncommitted is left behind. Readers read the last commit,
never the folder on disk, so a half-finished write is not seen as current.
There is no retry, no background committer, and nothing here pushes.

Only pointers and hashes belong in a document. The module cannot tell source
from other text; it caps the size of a document, of a state line and of any one
text in them, so that a file of source does not fit.
"""

import fcntl
import json
import os
import re
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

LEDGER_SETTING = "TREADLE_LEDGER"
STATE_SETTING = "TREADLE_STATE"

MAX_DOCUMENT_BYTES = 512 * 1024
MAX_LINE_BYTES = 16 * 1024
MAX_TEXT_CHARS = 16 * 1024

# The fixed forms. Each is matched against the whole text.
_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
_SEGMENT = r"(?!\.\.?(?:/|$))[A-Za-z0-9._-]{1,100}"
ITEM_ID = re.compile(r"[a-z0-9-]{1,40}")
PICK_ID = re.compile(r"[a-z0-9-]{1,80}")
REPOSITORY = re.compile(rf"repo:{_NAME}/{_NAME}|fixture:{_SEGMENT}(?:/{_SEGMENT}){{0,9}}")
TICKET = re.compile(rf"repo:{_NAME}/{_NAME}#[1-9][0-9]{{0,9}}")
COMMIT = re.compile(r"[0-9a-f]{40}")

FORMS = {
    "item": (ITEM_ID, "1 to 40 characters of a-z, 0-9 and -"),
    "pick": (PICK_ID, "1 to 80 characters of a-z, 0-9 and -"),
    "repository": (
        REPOSITORY,
        "repo:<owner>/<name>, or fixture:<path relative to the items>",
    ),
    "ticket": (TICKET, "repo:<owner>/<name>#<number>"),
    "line": (TICKET, "the ticket in its form: repo:<owner>/<name>#<number>"),
    "commit": (COMMIT, "40 lower-case hex characters"),
}

MARKER_FILE = "LEDGER"
MARKER_TEXT = "treadle-ledger/1\n"

_RULING = re.compile(r"ruling-([1-9][0-9]{0,5})\.json")


class LedgerError(Exception):
    """Base of every error this module raises."""


class SettingsRefused(LedgerError):
    """A setting is missing, or names a refused location."""


class FormRefused(LedgerError):
    """A write was in a bad form."""


class WriteRefused(LedgerError):
    """A write would break a rule of the ledger (a second write of a document, for one)."""


class WriteFailed(LedgerError):
    """A write could not be committed. The ledger is back at its last commit."""


class LedgerDamaged(LedgerError):
    """The ledger holds something this module would not have written."""


def check_form(kind: str, value: object) -> str:
    """Return value if it has the named fixed form; raise FormRefused if not."""
    pattern, expects = FORMS[kind]
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise FormRefused(f"{kind} must be {expects}: {value!r}")
    return value


def check_line_of_work(ticket: str, line: str) -> None:
    """A line of work is its item's ticket; refuse a pair that differs."""
    check_form("ticket", ticket)
    check_form("line", line)
    if ticket != line:
        raise FormRefused(f"the line of work is the ticket: {line!r} is not {ticket!r}")


@dataclass(frozen=True)
class Settings:
    ledger: Path
    state: Path

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        environ = os.environ if environ is None else environ
        paths = []
        for name in (LEDGER_SETTING, STATE_SETTING):
            value = environ.get(name, "")
            if not value.strip():
                raise SettingsRefused(f"setting {name} is not set; Treadle will not go on without it")
            paths.append(Path(value))
        return cls(ledger=paths[0], state=paths[1])


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def _under_a_repository(path: Path) -> Path | None:
    for parent in path.parents:
        if os.path.lexists(parent / ".git"):
            return parent
    return None


def check_locations(
    settings: Settings,
    worked_on: Iterable[Path] = (),
    checkout: Path | None = None,
) -> tuple[Path, Path]:
    """Return the real paths of the ledger and state folder, or raise SettingsRefused.

    Each is refused inside any worked-on repository, inside Treadle's checkout,
    inside any other git working folder, and inside the other (or the same).
    The state folder must exist; the ledger's parent must.
    """
    if checkout is None:
        checkout = Path(__file__).resolve().parents[1]
    forbidden = [("Treadle's checkout", Path(os.path.realpath(checkout)))]
    forbidden += [("the worked-on repository", Path(os.path.realpath(p))) for p in worked_on]

    named = {"ledger": settings.ledger, "state folder": settings.state}
    real: dict[str, Path] = {}
    for what, path in named.items():
        if not path.is_absolute():
            raise SettingsRefused(f"the {what} must be an absolute path: {path}")
        real[what] = Path(os.path.realpath(path))

    if not real["state folder"].is_dir():
        raise SettingsRefused(f"the state folder is not a folder: {settings.state}")
    if not real["ledger"].parent.is_dir():
        raise SettingsRefused(f"the ledger's parent is not a folder: {settings.ledger}")

    for what, path in real.items():
        for owner, folder in forbidden:
            if _inside(path, folder):
                raise SettingsRefused(f"the {what} is inside {owner}: {named[what]}")
        holder = _under_a_repository(path)
        if what == "state folder" and os.path.lexists(path / ".git"):
            holder = path
        if holder is not None:
            raise SettingsRefused(f"the {what} is inside a git working folder: {named[what]}")
    ledger, state = real["ledger"], real["state folder"]
    if _inside(ledger, state):
        raise SettingsRefused("the ledger is inside the state folder")
    if _inside(state, ledger):
        raise SettingsRefused("the state folder is inside the ledger")
    return ledger, state


def _git_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ATTR_NOSYSTEM="1",
        GIT_AUTHOR_NAME="treadle",
        GIT_AUTHOR_EMAIL="treadle@invalid",
        GIT_COMMITTER_NAME="treadle",
        GIT_COMMITTER_EMAIL="treadle@invalid",
    )
    return env


def _split_lines(text: str) -> list[str]:
    """The lines of a lines file. Only a newline ends one; str.splitlines also splits on U+2028 and others."""
    return text.split("\n")[:-1] if text.endswith("\n") else text.split("\n") if text else []


def _dump(value: object, *, indent: int | None) -> str:
    try:
        text = json.dumps(value, sort_keys=True, indent=indent, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise FormRefused(f"not JSON: {error}") from error
    return text


def _check_texts(value: object) -> None:
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            if len(item) > MAX_TEXT_CHARS:
                raise FormRefused(f"a text of {len(item)} characters is over the limit of {MAX_TEXT_CHARS}")
        elif isinstance(item, dict):
            for key, child in item.items():
                stack.append(key)
                stack.append(child)
        elif isinstance(item, list):
            stack.extend(item)


def _document_text(document: object) -> str:
    if not isinstance(document, dict):
        raise FormRefused("a document must be a JSON object")
    _check_texts(document)
    text = _dump(document, indent=2) + "\n"
    if len(text.encode()) > MAX_DOCUMENT_BYTES:
        raise FormRefused(f"a document is over {MAX_DOCUMENT_BYTES} bytes")
    return text


def _line_text(state: object) -> str:
    if not isinstance(state, dict):
        raise FormRefused("a state line must be a JSON object")
    if "seq" in state:
        raise FormRefused("a state line may not carry seq; the ledger numbers lines")
    commits = state.get("commits", [])
    if not isinstance(commits, list):
        raise FormRefused("commits must be a list of commit ids")
    for commit in commits:
        check_form("commit", commit)
    _check_texts(state)
    return _dump(state, indent=None)


class Ledger:
    """An open ledger. Make one with Ledger.open."""

    def __init__(self, path: Path):
        self.path = path

    @classmethod
    def open(
        cls,
        settings: Settings,
        worked_on: Iterable[Path] = (),
        checkout: Path | None = None,
    ) -> "Ledger":
        """Check the settings and open the ledger, making it if its folder is new or empty.

        An existing folder is accepted only if this module made it: its first
        commit holds the marker file. Any other repository or folder is refused,
        so a wrong setting can never reach into somebody else's work.
        """
        path, _state = check_locations(settings, worked_on, checkout)
        ledger = cls(path)
        path.mkdir(exist_ok=True)
        with ledger._locked():  # a lock on the folder itself: it makes no file in a folder we may refuse
            git_folder = path / ".git"
            if os.path.lexists(git_folder):
                if git_folder.is_symlink() or not git_folder.is_dir():
                    raise SettingsRefused(f"the ledger's .git is not a folder: {settings.ledger}")
            else:
                if any(path.iterdir()):
                    raise SettingsRefused(f"the ledger folder is not empty and is not a ledger: {settings.ledger}")
                ledger._git("init", "--quiet", "--template=", "--object-format=sha1", "--initial-branch=main")
            try:
                ledger._git("rev-parse", "--verify", "--quiet", "HEAD")
            except WriteFailed:
                # No commit yet, which is also what a first open that died looks like:
                # only our own files may be here.
                if {p.name for p in path.iterdir()} - {".git", MARKER_FILE}:
                    raise SettingsRefused(
                        f"the ledger folder holds a repository with no commit and other files: {settings.ledger}"
                    ) from None
                (path / MARKER_FILE).write_text(MARKER_TEXT, encoding="utf-8")
                ledger._git("add", "--", MARKER_FILE)
                ledger._git("commit", "--quiet", "--allow-empty", "-m", "ledger", "--", MARKER_FILE)
            if ledger._show(MARKER_FILE) != MARKER_TEXT:
                raise SettingsRefused(
                    f"the folder is a git repository that this module did not make: {settings.ledger}"
                )
        return ledger

    # Git. The only place this module, and so Treadle, runs git on the ledger.

    def _git(self, *args: str) -> str:
        completed = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
            cwd=self.path,
            env=_git_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if completed.returncode != 0:
            raise WriteFailed(f"git {args[0]} failed: {completed.stderr.strip()}")
        return completed.stdout

    def _commit(self, message: str) -> None:
        self._git("add", "--all", "--", "picks")
        self._git("commit", "--quiet", "--allow-empty", "-m", message)

    def _restore(self) -> None:
        """Put picks/ back to the last commit: drop edits and files that were never committed.

        Touches only picks/, never anything else in the folder, and never follows
        a link: a picks that is a link, on disk or in the last commit, is refused first.
        """
        picks = self.path / "picks"
        if picks.is_symlink():
            raise LedgerDamaged("picks is a link")
        committed = self._git("ls-tree", "HEAD", "--", "picks")
        if committed and not committed.startswith("040000 tree"):
            raise LedgerDamaged("picks is not a folder in the last commit")
        if picks.exists() and not picks.is_dir():
            raise LedgerDamaged("picks is not a folder")
        real_picks = Path(os.path.realpath(picks))
        self._git("reset", "--quiet")  # the index only; the folder's files are not touched
        if committed:
            self._git("restore", "--source=HEAD", "--worktree", "--", "picks")
        for name in self._git("ls-files", "--others", "-z", "--", "picks").split("\0"):
            if not name:
                continue
            target = self.path / name
            parent = Path(os.path.realpath(target.parent))
            if parent != real_picks and real_picks not in parent.parents:
                raise LedgerDamaged(f"{name} is reached through a link")
            target.unlink()
        if picks.is_dir():
            for folder, _dirs, _files in os.walk(picks, topdown=False, followlinks=False):
                if Path(folder) == picks:
                    continue
                try:
                    os.rmdir(folder)
                except OSError:
                    pass
        picks.mkdir(exist_ok=True)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    # Reads: always from the last commit.

    def _show(self, relative: str) -> str | None:
        """The text of a file at the last commit; None only if the commit has no such file."""
        if not self._git("ls-tree", "--name-only", "-z", "HEAD", "--", relative):
            return None
        return self._git("show", f"HEAD:{relative}")

    def _names(self, prefix: str) -> list[str]:
        out = self._git("ls-tree", "--name-only", "-z", "HEAD", "--", f"{prefix}/")
        return [name.rsplit("/", 1)[-1] for name in out.split("\0") if name]

    def picks(self) -> list[str]:
        return sorted(self._names("picks"))

    def _document(self, pick: str, name: str) -> dict | None:
        check_form("pick", pick)
        text = self._show(f"picks/{pick}/{name}")
        if text is None:
            return None
        try:
            document = json.loads(text)
        except json.JSONDecodeError as error:
            raise LedgerDamaged(f"picks/{pick}/{name} is not JSON") from error
        if not isinstance(document, dict):
            raise LedgerDamaged(f"picks/{pick}/{name} is not a JSON object")
        return document

    def item(self, pick: str) -> dict | None:
        return self._document(pick, "item.json")

    def outcome(self, pick: str) -> dict | None:
        return self._document(pick, "outcome.json")

    def rulings(self, pick: str) -> list[dict]:
        check_form("pick", pick)
        numbers = sorted(
            int(m.group(1)) for n in self._names(f"picks/{pick}") if (m := _RULING.fullmatch(n))
        )
        return [self._document(pick, f"ruling-{n}.json") for n in numbers]

    def lines(self, pick: str) -> list[dict]:
        check_form("pick", pick)
        text = self._show(f"picks/{pick}/lines.jsonl") or ""
        try:
            lines = [json.loads(line) for line in _split_lines(text)]
        except json.JSONDecodeError as error:
            raise LedgerDamaged(f"picks/{pick}/lines.jsonl holds a line that is not JSON") from error
        if not all(isinstance(line, dict) for line in lines):
            raise LedgerDamaged(f"picks/{pick}/lines.jsonl holds a line that is not an object")
        return lines

    def state(self, pick: str) -> dict | None:
        """The pick's current state: its last line, or None if it has none."""
        lines = self.lines(pick)
        return lines[-1] if lines else None

    def pick_for_commit(self, commit: str) -> str | None:
        """The pick that produced a commit: the one whose state lines list it under commits.

        None if no pick does. Two picks claiming one commit is a damaged ledger.
        """
        check_form("commit", commit)
        found = [
            pick
            for pick in self.picks()
            if any(commit in line.get("commits", []) for line in self.lines(pick))
        ]
        if len(found) > 1:
            raise LedgerDamaged(f"commit {commit} is claimed by more than one pick: {found}")
        return found[0] if found else None

    # Writes: one commit each.

    @contextmanager
    def write(self, message: str) -> Iterator["Write"]:
        """Open one write. What is staged inside is committed together when the block ends.

        An error inside the block, or a failed commit, puts the ledger back to
        its last commit and raises.
        """
        if not message or "\n" in message or len(message) > 200:
            raise FormRefused("a commit message is one line of 1 to 200 characters")
        with self._locked():
            self._restore()  # leftovers of a process that died mid-write
            try:
                tx = Write(self)
                try:
                    yield tx
                finally:
                    tx._open = False
                self._commit(message)
            except BaseException as error:
                try:
                    self._restore()
                except Exception as restore_error:
                    # Readers read the last commit, so the files left on disk are not
                    # current; the next write clears them.
                    raise WriteFailed(
                        f"write failed ({error}) and the folder could not be cleared: {restore_error}"
                    ) from error
                if isinstance(error, LedgerError) or not isinstance(error, Exception):
                    raise
                raise WriteFailed(f"write failed: {error}") from error


class Write:
    """The changes of one write. Use only inside Ledger.write."""

    def __init__(self, ledger: Ledger):
        self._ledger = ledger
        self._open = True

    def _folder(self, pick: str, *, make: bool) -> Path:
        if not self._open:
            raise WriteRefused("this write is over")
        check_form("pick", pick)
        folder = self._ledger.path / "picks" / pick
        if os.path.lexists(folder) and (folder.is_symlink() or not folder.is_dir()):
            raise LedgerDamaged(f"picks/{pick} is not a folder")
        if make:
            folder.mkdir(parents=True, exist_ok=True)
        elif not folder.is_dir():
            raise WriteRefused(f"no such pick: {pick}")
        return folder

    def _once(self, pick: str, name: str, document: object, *, make: bool) -> None:
        text = _document_text(document)
        folder = self._folder(pick, make=make)
        target = folder / name
        if os.path.lexists(target):
            raise WriteRefused(f"picks/{pick}/{name} is written once and already exists")
        with open(target, "x", encoding="utf-8") as handle:
            handle.write(text)

    def start_pick(
        self,
        pick: str,
        *,
        item_id: str,
        repository: str,
        ticket: str,
        line: str,
        item: dict,
        state: dict,
    ) -> None:
        """Make a pick's folder with its item and its first state line.

        The identifiers are checked against their forms; the line of work must be
        the ticket. The item and the state are opaque JSON. The first line is
        stamped with the four identifiers so the folder says what it is.
        """
        check_form("pick", pick)
        check_form("item", item_id)
        check_form("repository", repository)
        check_line_of_work(ticket, line)
        if not isinstance(state, dict):
            raise FormRefused("a state line must be a JSON object")
        stamped = {**state, "item": item_id, "repository": repository, "ticket": ticket, "line": line}
        if os.path.lexists(self._ledger.path / "picks" / pick):
            raise WriteRefused(f"pick already exists: {pick}")
        self._once(pick, "item.json", item, make=True)
        self.append_state(pick, stamped)

    def append_state(self, pick: str, state: dict) -> None:
        """Append one line to the pick's state lines. The last line is the current state."""
        _line_text(state)
        path = self._folder(pick, make=False) / "lines.jsonl"
        if path.is_symlink():
            raise LedgerDamaged(f"picks/{pick}/lines.jsonl is a link")
        # Under the lock the folder is exactly the last commit plus this write's own edits.
        count = len(_split_lines(path.read_text(encoding="utf-8"))) if path.exists() else 0
        line = _dump({**state, "seq": count + 1}, indent=None)
        if "\n" in line:
            raise FormRefused("a state line may not hold a raw newline")
        if len(line.encode()) > MAX_LINE_BYTES:
            raise FormRefused(f"a state line is over {MAX_LINE_BYTES} bytes")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def write_outcome(self, pick: str, outcome: dict) -> None:
        """Write the pick's outcome. It can be written once."""
        self._once(pick, "outcome.json", outcome, make=False)

    def write_ruling(self, pick: str, ruling: dict) -> int:
        """Write the pick's next ruling file and return its number."""
        folder = self._folder(pick, make=False)
        taken = [int(m.group(1)) for p in folder.iterdir() if (m := _RULING.fullmatch(p.name))]
        number = max(taken, default=0) + 1
        self._once(pick, f"ruling-{number}.json", ruling, make=False)
        return number
