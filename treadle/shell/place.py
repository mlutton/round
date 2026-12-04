"""Working clones and places on disk: the effects of the decisions in `treadle.core.place`.

This module resolves paths, runs git (isolated from the caller's global config and hooks), makes and removes folders, and reports. It decides nothing the core could decide.
Removal never leaves the state folder's `places/` folder and never follows a link: a link is
unlinked as itself, and a real folder is removed with `shutil.rmtree`, which does not follow a
link inside it.
"""

import os
import shutil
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
    places = _folder(state, core.PLACES)
    _ok(core.check_place_id(place_id))
    folder = places / place_id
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
        fixture = items / source.fixture
        if _kind(fixture) != "folder":
            raise PlaceError(core._refuse(core.FORM, "fixture_not_a_folder", f"fixture is not a folder: {fixture}"))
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
    place = _folder(state, core.PLACES) / place_id
    args = _ok(core.fetch_closing_args(str(place), run_id, closing))
    _git(clone, *args)
    reference = _ok(core.run_reference(run_id))
    _ok(core.check_head(_git(clone, "rev-parse", "--verify", f"{reference}^{{commit}}"), closing))
    return reference


def next_place(state: Path, repository: str, place_id: str, closing: str) -> Path:
    """The place for the next run: init and a fetch of the closing commit, from the clone."""
    state = _real(state)
    clone = ensure_clone(state, repository)
    if not has_commit(clone, closing):
        raise PlaceError(core._refuse(core.MISMATCH, "closing_commit_missing", f"the clone does not hold {closing}"))
    return make_place(state, clone, place_id, closing)


# Removal


def remove_place(state: Path, place_id: str) -> None:
    """Remove one place. It stays inside `places/`, and a link is unlinked, never followed."""
    places = _folder(_real(state), core.PLACES)
    places_real = os.path.realpath(places)
    entry = Path(places_real) / str(place_id)
    plan = _ok(core.plan_removal(places_real, place_id, os.path.realpath(entry.parent), _kind(entry)))
    _carry_out(entry, plan)


def _carry_out(entry: Path, plan: core.Removal) -> None:
    if plan.action == "tree":
        shutil.rmtree(entry)  # does not follow a link inside; refuses a link at the top
    else:
        os.unlink(entry)


def sweep(state: Path, keep: Collection[str] = ()) -> core.Sweep:
    """Remove the places an abandoned pick left: every entry not named in `keep`.

    The caller names what is alive. Returns the core's plan: what was removed and what was left.
    """
    places = _folder(_real(state), core.PLACES)
    places_real = os.path.realpath(places)
    root = Path(places_real)
    entries = [(entry.name, _kind(entry)) for entry in root.iterdir()]
    plan = core.plan_sweep(places_real, entries, keep)
    for removal in plan.remove:
        _carry_out(root / removal.name, removal)
    return plan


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
    from treadle import schema

    item, problem = schema.load_document(item_file.read_bytes())
    if problem is None:
        problem = "\n".join(schema.judge(item, schema.load_schema("item")))
    if problem:
        raise ValueError(problem)
    return make_fixture_place(item_file.parent / item["place"]["fixture"], folder)
