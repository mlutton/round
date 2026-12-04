"""A pick in flight: the line-of-work lock and the ledger writes that go with it.

Every decision (is this line free, open or held; what is abandoned; what lines to
write; the lock's file name) is made by treadle.core.inflight. This module opens
the lock file, takes an exclusive flock on it without waiting, reads the ledger
for the core, and carries out the plan in one ledger write.

The lock is held by the process for the whole pick: the kernel lets it go when
the process dies, SIGKILL included, which is how an abandoned pick shows. The
lock file's descriptor is closed on exec, so a command the
pick starts cannot keep a dead pick's line open; a fork that does not exec would
inherit it, so a pick must not fork without exec. The stored pid and start time
are never read back to decide anything.
"""

import errno
import fcntl
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from treadle.core import inflight as core
from treadle.core.ledger import Refusal
from treadle.shell.ledger import LedgerError, Ledger, _ok as _ledger_ok


class LineOpen(LedgerError):
    """A pick is open and alive on the line."""


class LineHeld(LedgerError):
    """The line awaits a ruling."""


class InFlightRefused(LedgerError):
    """A value given for a pick was refused, or the lock could not be set up."""


def _ok(result):
    if isinstance(result, Refusal):
        if result.kind == core.LINE_OPEN:
            raise LineOpen(result.message)
        if result.kind == core.LINE_HELD:
            raise LineHeld(result.message)
        if result.kind == core.BAD_FACT:
            raise InFlightRefused(result.message)
        _ledger_ok(result)
    return result


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open_locks_folder(state: Path) -> int:
    """The state folder's locks/ folder as a descriptor, made if missing; never a link."""
    folder = state / core.LOCKS
    try:
        folder.mkdir(exist_ok=True)
        return os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise InFlightRefused(f"the locks folder cannot be opened: {error.strerror}") from error


LOCK_ATTEMPTS = 3


def try_lock(state: Path, line: str, _after_open: Callable[[], None] | None = None) -> int | None:
    """Take the line's lock without waiting. Return its descriptor, or None if another holds it.

    After the flock the lock file at the path must still be the file locked (core.same_file); if it was
    removed or replaced in between, that lock is worthless, so try again, and refuse after LOCK_ATTEMPTS.
    _after_open is for tests: it runs between opening the file and locking it.
    """
    name = _ok(core.lock_file_name(line))
    folder_fd = _open_locks_folder(state)
    try:
        for _ in range(LOCK_ATTEMPTS):
            try:
                fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=folder_fd)
            except OSError as error:
                raise InFlightRefused(f"the lock file cannot be opened: {error.strerror}") from error
            try:
                if _after_open is not None:
                    _after_open()
                held, at_path = None, None
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as error:
                    if error.errno in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                        os.close(fd)
                        return None
                    raise InFlightRefused(f"the lock cannot be taken: {error.strerror}") from error
                held = os.fstat(fd)
                try:
                    found = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
                    at_path = (found.st_dev, found.st_ino)
                except FileNotFoundError:
                    at_path = None
            except BaseException:
                os.close(fd)
                raise
            if core.same_file((held.st_dev, held.st_ino), at_path):
                return fd
            os.close(fd)
    finally:
        os.close(folder_fd)
    raise InFlightRefused("the lock file keeps being removed or replaced; no lock was taken")


def _views(ledger: Ledger) -> list[core.PickView]:
    return [
        core.PickView(pick, order, tuple(ledger.lines(pick)), len(ledger.rulings(pick)))
        for order, pick in enumerate(ledger.pick_order())
    ]


@dataclass
class Pick:
    """A pick that has started. It holds its line's lock until released."""

    pick: str
    line: str
    abandoned: tuple[str, ...]
    _fd: int | None = field(repr=False)

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self) -> "Pick":
        return self

    def __exit__(self, *exc) -> None:
        self.release()


def begin_pick(
    ledger: Ledger,
    state: Path,
    pick: str,
    *,
    item_id: str,
    repository: str,
    ticket: str,
    item: dict,
    max_fixes: int = core.DEFAULT_MAX_FIXES,
    pid: int | None = None,
    clock: Callable[[], str] = _now,
) -> Pick:
    """Start a pick on the ticket's line of work, or raise.

    Raises LineOpen if a pick is alive on the line, LineHeld if the line awaits a
    ruling. Picks of the line that were started and never ended are written as
    abandoned, in the same ledger write that starts this one. The lock stays
    held in the returned Pick.
    """
    line = ticket  # a line of work is its item's ticket
    fd = try_lock(state, line)
    try:
        plan = _ok(
            core.plan_pick(
                line, fd is not None, _views(ledger), os.getpid() if pid is None else pid, clock(), max_fixes
            )
        )
        with ledger.write(f"start {pick}") as tx:
            for abandon in plan.abandon:
                tx.append_state(abandon.pick, abandon.state)
            tx.start_pick(
                pick, item_id=item_id, repository=repository, ticket=ticket, line=line, item=item, state=plan.start
            )
    except BaseException:
        if fd is not None:
            os.close(fd)
        raise
    return Pick(pick, line, tuple(a.pick for a in plan.abandon), fd)


def line_report(
    ledger: Ledger, state: Path, line: str, max_fixes: int = core.DEFAULT_MAX_FIXES
) -> tuple[str, tuple[str, ...]]:
    """The line's status (free, open or held) and the picks it shows as abandoned.

    Looks at the lock for an instant: a pick that starts in that instant may be
    refused once, and the caller starts it again.
    """
    fd = try_lock(state, line)
    held = fd is None
    if fd is not None:
        os.close(fd)
    views = _views(ledger)
    status = core.line_status(line, held, views, max_fixes)
    return status, tuple(v.pick for v in core.abandoned_picks(line, views, held))
