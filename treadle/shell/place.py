"""Working clones and places on disk: the effects of the decisions in `treadle.core.place`.

This module resolves paths, runs git (isolated from the caller's global config and hooks), makes and removes folders, and reports. It decides nothing the core could decide.
Removal works on one open descriptor of the `places/` folder, opened without following a link;
every look, unlink and removal is relative to it, so it cannot leave that folder even if the
folder's path is swapped meanwhile. A link is unlinked as itself, never followed, and a folder
on another device or another mount (a bind mount has the same device, so the mount id is
compared too) is never entered. A folder is pinned before it is emptied; if something renames
it out of the place after that, it is still emptied (and made writable) where it now is, since
the work follows the pinned folder, never a path. It then holds only what was in the place when
it was pinned, and no link is followed.
"""

import errno
import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from treadle.core import place as core


class PlaceError(Exception):
    """A decision refused, or an effect failed. `refusal` is the core's own account of why."""

    def __init__(self, refusal: core.Refusal):
        super().__init__(refusal.message)
        self.refusal = refusal


def _ok(result):
    if isinstance(result, core.Refusal):
        raise PlaceError(result)
    return result


def _git(cwd: str | Path, *args: str, extra: Mapping[str, str] | None = None) -> str:
    """The one place git is run. The caller's GIT_ variables, global config and hooks are dropped."""
    env = core.git_environment(os.environ, os.devnull)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.update(extra or {})
    try:
        done = subprocess.run(
            ["git", *core.GIT_OPTIONS, *args],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except OSError as error:  # git is not there, or cwd is
        raise PlaceError(core.git_failure(args[0], str(error))) from error
    if done.returncode != 0:
        raise PlaceError(core.git_failure(args[0], done.stderr))
    return done.stdout.strip()


def _git_succeeds(cwd: str | Path, *args: str) -> bool:
    try:
        _git(cwd, *args)
    except PlaceError:
        return False
    return True


def _kind(path: Path) -> str:
    """What is at a path, without following a link: missing, folder, link or other."""
    if path.is_symlink():
        return "link"
    if not os.path.lexists(path):
        return "missing"
    return "folder" if path.is_dir() else "other"


def _real(path: Path) -> Path:
    """A path made absolute once at entry: git runs in other folders, so a relative path would mislead it."""
    return Path(os.path.realpath(path))


def _folder(state: Path, name: str) -> Path:
    """The state folder's own `clones` or `places` folder, made if missing, and never a link."""
    path = state / name
    kind = _kind(path)
    if kind == "missing":
        path.mkdir(exist_ok=True)  # another process may have made it first
    elif kind != "folder":
        raise PlaceError(core._refuse(core.UNSAFE, "not_a_folder", f"{path} must be a real folder, not a {kind}"))
    return path


# Working clones


def ensure_clone(state: Path, repository: str) -> Path:
    """The bare working clone for a repository form, made empty if it is new."""
    relative = _ok(core.clone_folder(repository))
    state = _real(state)
    path = state
    for part in relative.split("/")[:-1]:
        path = _folder(path, part)
    clone = path / relative.rsplit("/", 1)[1]
    kind = _kind(clone)
    if kind == "missing":
        clone.mkdir(exist_ok=True)
        _git(clone, *core.init_clone_args())  # safe to repeat if another process got here too
    elif kind != "folder":
        raise PlaceError(core._refuse(core.UNSAFE, "not_a_folder", f"{clone} must be a real folder, not a {kind}"))
    return clone


def has_commit(clone: Path, commit: str) -> bool:
    _ok(core.check_commit(commit))
    try:
        _git(clone, "cat-file", "-e", f"{commit}^{{commit}}")
    except PlaceError:
        return False
    return True


def snapshot_fixture(clone: Path, fixture: Path) -> str:
    """Commit a fixture folder's files into its clone, with fixed dates, and return the commit.

    The same files always give the same commit. The commit is kept under a reference named by
    its own id. The fixture is read in place, never changed.
    """
    fixture = _real(fixture)
    scratch = Path(tempfile.mkdtemp(prefix="index-", dir=clone))  # its own name: runs do not share an index
    index = scratch / "index"
    env = {
        **core.FIXTURE_ENVIRONMENT,
        "GIT_INDEX_FILE": str(index),
        "GIT_WORK_TREE": str(fixture),
    }
    try:
        _git(clone, "-c", "core.bare=false", "add", "--force", "--all", extra=env)
        tree = _git(clone, "write-tree", extra=env)
        commit = _git(clone, "commit-tree", tree, "-m", core.FIXTURE_MESSAGE, extra=env)
    finally:
        if os.path.lexists(index):
            os.remove(index)
        os.rmdir(scratch)
    _git(clone, "update-ref", _ok(core.start_reference(commit)), commit)
    return commit


# Places


def make_place(state: Path, clone: Path, place_id: str, commit: str) -> Path:
    """A fresh place: init, then fetch the one commit from the clone, then check it out.

    The place shows no reference, and no commit that is not an ancestor of this one.
    """
    state, clone = _real(state), _real(clone)
    _ok(core.check_place_id(place_id))
    os.close(_open_places(state))  # made if missing, never a link
    folder = state / core.PLACES / place_id
    commands = _ok(core.place_commands(str(clone), commit))
    folder.mkdir()  # fails if the place exists: a place is never reused
    try:
        for command in commands:
            _git(folder, *command)
        _git(folder, *core.checkout_args(commit))
        _ok(core.check_head(_git(folder, "rev-parse", "HEAD"), commit))
    except BaseException:
        try:
            remove_place(state, place_id)
        except (PlaceError, OSError):
            pass  # the first failure is the one to report
        raise
    return folder


def first_place(state: Path, place_id: str, place: Mapping, items: Path, outcome_repository: str | None = None, remote: str | None = None) -> tuple[Path, str]:
    """The first place of a run, from an item's `place`. Returns the place and its commit.

    A fixture is read from `items / path` and committed into its own clone. A repository's
    commit is fetched into its clone from `remote` (the repository's own remote when not given)
    if the clone does not hold it. An earlier outcome's closing commit must already be in the clone.
    """
    state, items = _real(state), _real(items)
    source = _ok(core.source_of(place, outcome_repository))
    clone = ensure_clone(state, source.repository)
    if source.fixture is not None:
        fixture = items
        for segment in source.fixture.split("/"):  # a link at any segment is refused, not only the last
            fixture = fixture / segment
            if _kind(fixture) != "folder":
                raise PlaceError(core._refuse(core.FORM, "fixture_not_a_folder", f"fixture is not a plain folder (a link or missing): {fixture}"))
        commit = snapshot_fixture(clone, fixture)
    else:
        commit = source.commit
        if not has_commit(clone, commit):
            if "outcome" in place and place["outcome"] is not None:
                raise PlaceError(core._refuse(core.MISMATCH, "closing_commit_missing", f"the clone does not hold {commit}"))
            _git(clone, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--", remote or _ok(core.remote_for(source.repository)), f"{commit}:{_ok(core.start_reference(commit))}")
            _ok(core.check_head(_git(clone, "rev-parse", "--verify", f"{core.START_REFERENCE}{commit}^{{commit}}"), commit))
    return make_place(state, clone, place_id, commit), commit


def keep_closing(state: Path, repository: str, place_id: str, run_id: str, closing: str) -> str:
    """After a run: fetch the closing commit the record names into the clone under Treadle's own reference.

    It is fetched by its id, from the place, whether or not Shuttle left a reference there. The
    reference is then read back and must lead to that commit; if not, nothing goes on. Returns the
    reference's name.
    """
    state = _real(state)
    clone = ensure_clone(state, repository)
    _ok(core.check_place_id(place_id))
    os.close(_open_places(state))  # places must be a real folder, not a link
    place = state / core.PLACES / place_id
    args = _ok(core.fetch_closing_args(str(place), run_id, closing))
    reference = _ok(core.run_reference(run_id))
    existing = _git(clone, "for-each-ref", "--format=%(objectname)", reference) or None
    _ok(core.check_reference_unused(existing, closing, reference))
    _git(clone, *args)
    try:
        _ok(core.check_head(_git(clone, "rev-parse", "--verify", f"{reference}^{{commit}}"), closing))
    except PlaceError:
        if existing is None:  # the reference was made by this keep; one that was already there stays
            _git_succeeds(clone, "update-ref", "-d", reference)
        raise
    return reference


def next_place(state: Path, repository: str, place_id: str, closing: str) -> Path:
    """The place for the next run: init and a fetch of the closing commit, from the clone."""
    state = _real(state)
    clone = ensure_clone(state, repository)
    if not has_commit(clone, closing):
        raise PlaceError(core._refuse(core.MISMATCH, "closing_commit_missing", f"the clone does not hold {closing}"))
    return make_place(state, clone, place_id, closing)


# Removal


def _open_places(state: Path) -> int:
    """Open the state folder's `places/` folder (made if missing) without following a link; return its descriptor."""
    path = str(state / core.PLACES)
    try:
        state_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                os.mkdir(core.PLACES, dir_fd=state_fd)
            except FileExistsError:
                pass
            return os.open(core.PLACES, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=state_fd)
        finally:
            os.close(state_fd)
    except OSError as error:
        raise PlaceError(core.open_failure(path, errno.errorcode.get(error.errno or 0), error.strerror or str(error))) from error


def _kind_of(mode: int) -> str:
    return "folder" if stat.S_ISDIR(mode) else "link" if stat.S_ISLNK(mode) else "other"


def _mount_id(fd: int) -> int | None:
    """The mount a descriptor's file is on, from /proc; None if it cannot be read."""
    try:
        with open(f"/proc/self/fdinfo/{fd}", encoding="utf-8") as handle:
            return core.parse_mount_id(handle.read())
    except OSError:
        return None


def _remove_entry(parent_fd: int, name: str, root: tuple[int, int | None]) -> None:
    """Remove one entry relative to an open folder. Never follows a link; never enters another device or mount."""
    seen = os.lstat(name, dir_fd=parent_fd)
    kind = _kind_of(seen.st_mode)
    if kind != "folder" and _ok(core.plan_entry(kind, seen.st_dev, root[0], None, root[1])) == "unlink":
        os.unlink(name, dir_fd=parent_fd)  # a link or file is removed as itself
        return
    pin = os.open(name, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)  # opens whatever its mode
    try:
        now = os.fstat(pin)
        if (now.st_dev, now.st_ino) != (seen.st_dev, seen.st_ino):
            raise PlaceError(core._refuse(core.UNSAFE, "swapped", f"{name} changed while it was being removed"))
        _ok(core.plan_entry("folder", now.st_dev, root[0], _mount_id(pin), root[1]))
        if now.st_mode & 0o700 != 0o700:
            os.chmod(f"/proc/self/fd/{pin}", now.st_mode | 0o700)  # a read-only folder: made writable through the pinned folder
        fd = os.open(f"/proc/self/fd/{pin}", os.O_RDONLY | os.O_DIRECTORY)
    finally:
        os.close(pin)
    try:
        for child in os.listdir(fd):
            _remove_entry(fd, child, root)
    finally:
        os.close(fd)
    os.rmdir(name, dir_fd=parent_fd)


def _remove_in(places_fd: int, name: str) -> None:
    """Remove one named entry of the open places folder; any failure is a PlaceError."""
    _ok(core.check_place_id(name))
    try:
        kind = "missing"
        try:
            kind = _kind_of(os.lstat(name, dir_fd=places_fd).st_mode)
        except FileNotFoundError:
            pass
        _ok(core.plan_removal(name, kind))
        _remove_entry(places_fd, name, (os.fstat(places_fd).st_dev, _mount_id(places_fd)))
    except (OSError, RecursionError) as error:
        raise PlaceError(core._refuse(core.FAILED, "not_removed", f"{name} could not be removed: {error}")) from error


def remove_place(state: Path, place_id: str) -> None:
    """Remove one place. It stays inside `places/`, and a link is unlinked, never followed."""
    places_fd = _open_places(_real(state))
    try:
        _remove_in(places_fd, place_id)
    finally:
        os.close(places_fd)


@dataclass(frozen=True)
class SweepReport:
    removed: tuple[str, ...]
    left: tuple[str, ...]  # kept alive, or not a name Treadle gives a place
    failed: tuple[tuple[str, str], ...]  # (name, why): one stuck place does not stop the others


def sweep(state: Path, keep: Collection[str]) -> SweepReport:
    """Remove every place not named in `keep`. The caller passes every live place, of every line of work.

    Which places belong to which pick is the run ticket's to tie; this removes what it is not told to keep.
    """
    places_fd = _open_places(_real(state))
    try:
        entries = [(name, _kind_of(os.lstat(name, dir_fd=places_fd).st_mode)) for name in os.listdir(places_fd)]
        plan = core.plan_sweep(entries, keep)
        removed, failed = [], []
        for removal in plan.remove:
            try:
                _remove_in(places_fd, removal.name)
                removed.append(removal.name)
            except PlaceError as error:
                failed.append((removal.name, error.refusal.message))
        return SweepReport(tuple(removed), plan.left, tuple(failed))
    finally:
        os.close(places_fd)


# The first command: a place from an item's fixture


def make_fixture_place(fixture: Path, folder: Path) -> str:
    """Make a place at `folder` from a fixture folder and return its base commit (the `place` command)."""
    if os.path.lexists(folder):
        raise FileExistsError(f"place already exists: {folder}")
    fixture = fixture.resolve()
    if not fixture.is_dir():
        raise ValueError(f"fixture is not a folder: {fixture}")
    if folder.resolve().is_relative_to(fixture):
        raise ValueError("place must be outside the fixture")
    with tempfile.TemporaryDirectory() as scratch:
        clone = Path(scratch) / "clone.git"
        clone.mkdir()
        _git(clone, *core.init_clone_args())
        commit = snapshot_fixture(clone, fixture)
        folder.mkdir()
        try:
            for command in _ok(core.place_commands(str(clone), commit)):
                _git(folder, *command)
            _git(folder, *core.checkout_args(commit))
        except BaseException:
            shutil.rmtree(folder)
            raise
    return commit


def make_place_from_item(item_file: Path, folder: Path) -> str:
    """The `place` command: read an item/0 file, make its fixture's place, return the base commit."""
    from treadle.shell import schema

    item, problem = schema.load_document(item_file.read_bytes())
    if problem is None:
        problem = "\n".join(schema.judge(item, schema.load_schema("item")))
    if problem:
        raise ValueError(problem)
    return make_fixture_place(item_file.parent / item["place"]["fixture"], folder)
