"""The effects of calling Shuttle: write the request, start Shuttle, stop it at the cap, read its files.

Every decision is in `treadle.core.shuttle`: what a request holds, how long to wait, what a
record and the files it keeps must be, and every refusal. This module does what the core cannot,
and hands the core what it saw: it writes the request, starts `python3 -m shuttle run` (the one
place Treadle starts Shuttle), stops it past the cap, and reads each file once, without following
a link. Only the command driver is used: no vendor model is ever started.
"""

import os
import signal
import stat
import subprocess
import sys
from pathlib import Path

from treadle.core import shuttle as core
from treadle.core.shuttle import Call, Reading, RecordRefused, Reference, Result, Unreadable

BLOCK = 1 << 16


def make_reference(name: str, path: Path) -> Reference:
    return core.make_reference(name, str(path), Path(path).read_bytes())


def read_kept(path: str, keep: int | None = None, limit: int | None = None) -> Reading | Unreadable:
    """Read a file once, in blocks, and say what was read. A link, or anything but a plain file, is unreadable."""
    reading = Reading(keep, limit)
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return Unreadable(core.NOT_A_PLAIN_FILE)
            for block in iter(lambda: handle.read(BLOCK), b""):
                if not reading.add(block):
                    break
    except OSError as error:
        return Unreadable(type(error).__name__)
    return reading


def read_record(path: Path) -> Result:
    """Read one outcome record and the files it keeps; raises `RecordRefused` as the core decides."""
    return _finish(core.judge_record(_record_bytes(Path(path)), str(path)), capped=False)


def _finish(plan: core.Plan, capped: bool) -> Result:
    readings = {want.role: read_kept(want.path, want.keep, want.limit) for want in plan.wanted}
    return core.finish(plan, readings, capped)


def _stop(process: subprocess.Popen, grace_seconds: float) -> str:
    """Stop the Shuttle process Treadle started: ask first (SIGTERM, which Shuttle handles), force after the grace.

    Returns its standard error. Only the process group Treadle made for it is signalled.
    """
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        stderr = process.communicate(timeout=grace_seconds)[1]
    except subprocess.TimeoutExpired:
        stderr = None
    # Whatever of the group is left (Shuttle ended, or did not) is forced now.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return stderr if stderr is not None else process.communicate()[1]


def run(call: Call, shuttle: Path, documents: Path, cap_seconds: float | None = None, grace_seconds: float = core.STOP_GRACE_SECONDS) -> Result:
    """Start Shuttle on one call and read the record it left.

    Waits for Shuttle as long as the core says (`cap_seconds`, else the call's limit plus a
    margin). Past that it stops the process it started, SIGTERM first and SIGKILL after
    `grace_seconds`, and reads the record Shuttle wrote if it wrote one (`stopped_by_cap` is then
    true); with none it returns `no_record`. A record is judged by the core, which can raise
    `RecordRefused`.
    """
    cap = core.cap_seconds(call.time_limit_seconds, cap_seconds)
    document = core.build_document(call)
    record = Path(call.records) / core.record_name(call.request_id)
    core.refuse_reused_request(call.request_id, os.path.lexists(record))
    documents.mkdir(parents=True, exist_ok=True)
    document_file = documents / f"{call.request_id}.json"
    document_file.write_text(core.document_text(document), encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "shuttle", "run", str(document_file)],
        cwd=shuttle,
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    capped = False
    try:
        _, stderr = process.communicate(timeout=cap)
    except subprocess.TimeoutExpired:
        capped = True
        stderr = _stop(process, grace_seconds)
    finally:
        if process.poll() is None:  # Treadle is itself being interrupted: do not leave Shuttle behind
            _stop(process, grace_seconds)
    missing = core.no_record(record.is_file(), capped, cap, stderr)
    if missing is not None:
        return missing
    plan = core.judge_record(_record_bytes(record), str(record), call)
    return _finish(plan, capped)


def _record_bytes(record: Path) -> bytes:
    try:
        with record.open("rb") as handle:
            return handle.read(core.RECORD_CAP + 1)
    except OSError as error:
        raise core.record_unreadable(type(error).__name__) from error
