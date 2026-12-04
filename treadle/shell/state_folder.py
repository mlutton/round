"""The one way Treadle works under its state folder: the effects of the decisions in `treadle.core.state_folder`.

Everything Treadle opens, makes, lists, locks or removes under the state folder (`clones/`,
`places/`, `locks/`, and anything else there) goes through here, and no other shell module calls
the file-system functions this module wraps (a test reads the source to hold that).

How it is safe:

- The state folder is made absolute once, at entry (`open_state`), and opened without following a
  link. Every folder below it is opened relative to the descriptor of the one above, with
  `O_NOFOLLOW | O_DIRECTORY`, so a link or a file in the way is refused, never followed, and the
  work cannot leave the folder even if a path is swapped meanwhile.
- A name is one plain path component (`..`, `/` and empty are refused); a path is a list of names.
- A file is opened with `O_NOFOLLOW`, relative to its folder's descriptor.
- Removal works on one open descriptor: every look, unlink and removal is relative to it. A link
  is unlinked as itself, never followed; a folder on another device or another mount (a bind
  mount has the same device, so the mount id is compared too) is never entered. A folder is
  pinned before it is emptied; if something renames it out after that, it is still emptied where
  it now is, since the work follows the pinned folder, never a path.
- Git runs as a subprocess inside clones and places, in their paths. That is not done here; the
  folder it runs in is made, opened and checked here.

Every refusal is a `StateFolderError` with a `refusal` (a fixed `kind` and `code`) and a one-line
message. This module decides nothing the core could decide.
"""

import errno
import fcntl
import os
from pathlib import Path

from treadle.core import state_folder as core
from treadle.core.state_folder import Refusal  # noqa: F401  (part of what this module offers)


class StateFolderError(Exception):
    """A decision refused, or an effect failed. `refusal` is the core's own account of why."""

    def __init__(self, refusal: core.Refusal):
        super().__init__(refusal.message)
        self.refusal = refusal

    @property
    def kind(self) -> str:
        return self.refusal.kind


def _ok(result):
    if isinstance(result, core.Refusal):
        raise StateFolderError(result)
    return result


DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


# Paths that are not under a descriptor: made absolute, or only looked at


def real_path(path: str | Path) -> Path:
    """A path made absolute with every link resolved, once at entry: git runs in other folders, so a relative path would mislead it."""
    return Path(os.path.realpath(path))


def kind_of(path: str | Path) -> str:
    """What is at a path, without following a link at its end: missing, folder, link or other."""
    try:
        return core.kind_of_mode(os.lstat(path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return core.MISSING


def is_folder(path: str | Path) -> bool:
    """Is it a folder, a link to one included."""
    return os.path.isdir(path)


# Descriptors


def mount_id(fd: int) -> int | None:
    """The mount a descriptor's file is on, from /proc; None if it cannot be read."""
    try:
        with open(f"/proc/self/fdinfo/{fd}", encoding="utf-8") as handle:
            return core.parse_mount_id(handle.read())
    except OSError:
        return None


def identity(fd: int) -> tuple[int, int]:
    """The device and inode of an open file."""
    seen = os.fstat(fd)
    return seen.st_dev, seen.st_ino


def try_flock(fd: int) -> bool:
    """Take an exclusive lock on an open file without waiting. False if another holds it; any other failure raises."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
            return False
        raise StateFolderError(core.failure("cannot_lock", "the lock", "taken", error.strerror or error)) from error
    return True


# An open folder


class Folder:
    """An open folder, held by its descriptor. Every name given to it is a plain entry name."""

    def __init__(self, fd: int, path: str):
        self.fd = fd
        self.path = path  # for a subprocess's working folder and for messages; no effect here goes through it

    def __enter__(self) -> "Folder":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def place(self, name: str) -> Path:
        """The path of an entry, for a subprocess's working folder or a message."""
        _ok(core.check_name(name))
        return Path(self.path) / name

    # Opening and making

    @classmethod
    def open_at(cls, path: str | Path) -> "Folder":
        """Open a folder by an absolute path, without following a link at its end. For a folder this module made."""
        text = str(path)
        try:
            return cls(os.open(text, DIRECTORY_FLAGS), text)
        except OSError as error:
            raise StateFolderError(_open_failure(text, error)) from error

    def descend_path(self, relative: str, make: bool = True) -> "Folder":
        """The folder at a path relative to this one: a path that is absolute or goes up is refused."""
        return self.descend(*_ok(core.parts_of(relative)), make=make)

    def descend(self, *names: str, make: bool = True) -> "Folder":
        """The folder below this one by these names, each opened relative to the one above and never followed.

        A missing folder is made (another process may have made it first) unless `make` is False.
        """
        current = self
        opened: list[Folder] = []
        try:
            for name in names:
                _ok(core.check_name(name))
                path = f"{current.path}/{name}"
                try:
                    fd = _open_below(current.fd, name, make)
                except OSError as error:
                    raise StateFolderError(_open_failure(path, error)) from error
                current = Folder(fd, path)
                opened.append(current)
        except BaseException:
            for folder in opened:
                folder.close()
            raise
        for folder in opened[:-1]:
            folder.close()  # only the last is kept
        return current if opened else self._duplicate()

    def _duplicate(self) -> "Folder":
        return Folder(os.dup(self.fd), self.path)

    def kind(self, name: str) -> str:
        """What is at a name, without following a link: missing, folder, link or other."""
        _ok(core.check_name(name))
        try:
            return core.kind_of_mode(os.lstat(name, dir_fd=self.fd).st_mode)
        except FileNotFoundError:
            return core.MISSING
        except OSError as error:
            raise StateFolderError(core.failure("cannot_look", name, "looked at", error.strerror or error)) from error

    def entries(self) -> list[tuple[str, str]]:
        """Every entry of the folder as (name, kind), by name."""
        try:
            return sorted((name, self.kind(name)) for name in os.listdir(self.fd))
        except OSError as error:
            raise StateFolderError(core.failure("cannot_list", self.path, "listed", error.strerror or error)) from error

    def make(self, name: str, exist_ok: bool = False) -> bool:
        """Make a folder. True if it was made now.

        A name already there raises FileExistsError, unless exist_ok, which gives False (whatever is there).
        """
        _ok(core.check_name(name))
        try:
            os.mkdir(name, dir_fd=self.fd)
        except FileExistsError:
            if not exist_ok:
                raise  # a name that is there is not made again: how a place id is never reused
            return False
        except OSError as error:
            raise StateFolderError(core.failure("cannot_make", name, "made", error.strerror or error)) from error
        return True

    def make_child(self, name: str) -> bool:
        """Make the real folder of this name below this one if it is missing. True if it was made now.

        A link or a file of that name is refused, never followed or replaced.
        """
        plan = _ok(core.plan_child(self.kind(name), f"{self.path}/{name}"))
        if plan == "make":
            self.make(name, exist_ok=True)  # another process may have made it first
        return plan == "make"

    def make_scratch(self, prefix: str) -> str:
        """Make a new folder of its own in this one, named from `prefix` and a random token; return its name."""
        for _ in range(core.SCRATCH_ATTEMPTS):
            name = _ok(core.scratch_name(prefix, os.urandom(6).hex()))
            if self.make(name, exist_ok=True):
                return name
        raise StateFolderError(core.failure("cannot_make", prefix, "made", "every name tried was taken"))

    def open_file(self, name: str, flags: int, mode: int = 0o600) -> int:
        """Open a file of this folder without following a link, and not inherited by a command started later."""
        _ok(core.check_name(name))
        try:
            return os.open(name, flags | os.O_NOFOLLOW | os.O_CLOEXEC, mode, dir_fd=self.fd)
        except OSError as error:
            raise StateFolderError(core.failure("cannot_open", name, "opened", error.strerror or error)) from error

    def identity_of(self, name: str) -> tuple[int, int] | None:
        """The device and inode of the entry at a name (a link as itself), or None if there is none."""
        _ok(core.check_name(name))
        try:
            found = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        return found.st_dev, found.st_ino

    # Removal

    def remove(self, name: str) -> None:
        """Remove one entry of this folder. A link is unlinked, never followed; any failure is a StateFolderError."""
        _ok(core.check_name(name))
        try:
            _ok(core.plan_removal(name, self.kind(name)))
            _remove_entry(self.fd, name, (os.fstat(self.fd).st_dev, mount_id(self.fd)))
        except (OSError, RecursionError) as error:
            raise StateFolderError(core.failure("not_removed", name, "removed", error)) from error


def open_state(state: str | Path) -> Folder:
    """The state folder, made absolute once and opened without following a link at its end."""
    return Folder.open_at(real_path(state))


def _open_failure(path: str, error: OSError) -> core.Refusal:
    return core.open_failure(path, errno.errorcode.get(error.errno or 0), error.strerror or str(error))


def _open_below(parent_fd: int, name: str, make: bool) -> int:
    """Open a folder below an open one without following a link; make it first if it is missing and `make` says so."""
    if make:
        try:
            os.mkdir(name, dir_fd=parent_fd)
        except FileExistsError:
            pass
    return os.open(name, DIRECTORY_FLAGS, dir_fd=parent_fd)


def _remove_entry(parent_fd: int, name: str, root: tuple[int, int | None]) -> None:
    """Remove one entry relative to an open folder. Never follows a link; never enters another device or mount."""
    seen = os.lstat(name, dir_fd=parent_fd)
    kind = core.kind_of_mode(seen.st_mode)
    if kind != core.FOLDER and _ok(core.plan_entry(kind, seen.st_dev, root[0], None, root[1])) == "unlink":
        os.unlink(name, dir_fd=parent_fd)  # a link or file is removed as itself
        return
    pin = os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)  # opens whatever its mode
    try:
        now = os.fstat(pin)
        _ok(core.check_same_entry((seen.st_dev, seen.st_ino), (now.st_dev, now.st_ino), name))
        _ok(core.plan_entry(core.FOLDER, now.st_dev, root[0], mount_id(pin), root[1]))
        wanted = core.needs_owner_access(now.st_mode)
        if wanted is not None:
            os.chmod(f"/proc/self/fd/{pin}", wanted)  # a read-only folder: made writable through the pinned folder
        fd = os.open(f"/proc/self/fd/{pin}", os.O_RDONLY | os.O_DIRECTORY)
    finally:
        os.close(pin)
    try:
        for child in os.listdir(fd):
            _remove_entry(fd, child, root)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=parent_fd)
