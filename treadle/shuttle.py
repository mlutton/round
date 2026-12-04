"""The one module that builds Shuttle requests and reads Shuttle records.

Nothing else in Treadle starts Shuttle, names one of its input fields or reads one of its
record fields. It accepts one record version (`ACCEPTED_RECORD_VERSION`) and one input version
(`ACCEPTED_INPUT_VERSION`), and refuses any other record version before it reads a field of the
record other than the version itself.

A `Call` says what Treadle wants run, in Treadle's words. `run` turns it into a Shuttle input
document, starts `python3 -m shuttle run` under a cap of its own (the call's limit plus `CALL_MARGIN_SECONDS`, apart from
the run's own time limit), and returns a `Result` holding what Shuttle observed (the receipt)
apart from what the executor claimed (its statement). Only the command driver is used: no vendor
model is ever started.

A record that is not valid JSON, one of an unknown version, and a kept file whose hash is not
the record's are each raised as `RecordRefused`; its `kind` says which.
"""

import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ACCEPTED_RECORD_VERSION = 12
ACCEPTED_INPUT_VERSION = 1

# The longest Treadle waits for one call to Shuttle, from start to return, is the call's own time
# limit plus this margin for Shuttle's start and stop. The run's limit itself is Shuttle's to
# enforce (`Call.time_limit_seconds`); the cap only stops Treadle waiting for ever on a Shuttle that
# does not return. Past the cap Treadle asks Shuttle to stop (SIGTERM, which Shuttle handles: it
# ends the run, removes its run area and writes its record) and waits this long for it to end
# before it forces it.
CALL_MARGIN_SECONDS = 60
STOP_GRACE_SECONDS = 30
RECORD_CAP = 16_000_000  # bytes of a record that are read
OUTPUT_CAP = 4000  # characters kept of a run's standard output and standard error
STATEMENT_CAP = 1_000_000  # bytes of a kept statement that are read

# Treadle's three purposes and the Shuttle kind each is run as.
KIND_FOR_PURPOSE = {"command": "plain", "role": "build", "judge": "judge"}

REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# Why a record was refused.
NOT_JSON = "not_json"  # the record, or the kept statement, is not JSON (or is nested too deeply)
RECORD_MISSING = "record_missing"  # the record file is not there or cannot be read
MALFORMED = "malformed"  # version 12, but a field the module reads is missing or of the wrong type
UNKNOWN_VERSION = "unknown_version"
HASH_MISMATCH = "hash_mismatch"
KEPT_FILE_UNUSABLE = "kept_file_unusable"  # missing, not a plain file, no hash in the record, or too large


class RecordRefused(Exception):
    """A Shuttle record, or a file it keeps, was not used. `kind` says why."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Reference:
    """A file handed to the executor, with the hash and size Treadle computed."""

    name: str
    path: Path
    sha256: str
    size: int


@dataclass(frozen=True)
class Call:
    request_id: str
    purpose: str  # command | role | judge
    thread: str
    round: int
    place: Path
    argv: list[str]  # the program and its arguments (the command driver)
    time_limit_seconds: float
    changes_to_place: bool
    records: Path
    instruction: str | None = None
    references: tuple[Reference, ...] = ()
    visible: tuple[Path, ...] = ()
    statement_path: Path | None = None  # where Shuttle copies the kept statement


@dataclass
class Result:
    """What came back. Observed fields come from the record; `statement` is the executor's claim."""

    ending: str  # Shuttle's ending word, or "no_record"
    reason: str | None = None
    reason_text: str | None = None
    exit_code: int | None = None
    commit_before: str | None = None
    commit_after: str | None = None
    changed_nothing: bool | None = None
    files_added: int | None = None
    files_changed: int | None = None
    files_deleted: int | None = None
    record_path: Path | None = None
    record_sha256: str | None = None
    reference_hashes: dict | None = None  # name -> sha256, as Shuttle saw the reference files
    statement_state: str | None = None
    statement_path: Path | None = None
    statement_sha256: str | None = None
    standard_output_path: Path | None = None
    standard_output_sha256: str | None = None
    standard_error_path: Path | None = None
    standard_error_sha256: str | None = None
    statement: dict | None = None  # parsed from the kept copy, only after its hash matched the record
    output_tail: str = ""
    stopped_by_cap: bool = False  # Treadle stopped Shuttle at the cap; the record, if any, is what Shuttle left


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 16), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_reference(name: str, path: Path) -> Reference:
    data = path.read_bytes()
    return Reference(name, path, hashlib.sha256(data).hexdigest(), len(data))


def build_document(call: Call) -> dict:
    """The Shuttle input document for one call."""
    if call.purpose not in KIND_FOR_PURPOSE:
        raise ValueError(f"unknown purpose {call.purpose!r}; the purposes are {sorted(KIND_FOR_PURPOSE)}")
    if not REQUEST_ID.fullmatch(call.request_id):
        raise ValueError(f"request id {call.request_id!r} is not a plain name")
    document = {
        "format_version": ACCEPTED_INPUT_VERSION,
        "request_id": call.request_id,
        "records_location": str(call.records),
        "thread": call.thread,
        "round": call.round,
        "kind": KIND_FOR_PURPOSE[call.purpose],
        "time_limit_seconds": call.time_limit_seconds,
        "place": str(call.place),
        "executor": {
            "name": "command",
            "settings": {"command": call.argv[0], "arguments": list(call.argv[1:])},
        },
        "changes_to_place": "allowed" if call.changes_to_place else "not",
    }
    if call.instruction is not None:
        document["instruction"] = call.instruction
        document["instruction_hash"] = sha256_text(call.instruction)
    if call.references:
        document["references"] = [
            {
                "name": r.name,
                "path": str(r.path),
                "hash": r.sha256,
                "size": r.size,
                "hash_source": "caller",
            }
            for r in call.references
        ]
    if call.visible:
        document["reach"] = {"visible": [str(p) for p in call.visible]}
    if call.statement_path is not None:
        document["statement_location"] = str(call.statement_path)
    return document


def _json(data: bytes, what: str):
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise RecordRefused(NOT_JSON, f"the {what} is not valid JSON: {type(error).__name__}") from error


def _pair(group: dict, name: str, types: tuple, where: str):
    """The value of one receipt field when its state is `value`, otherwise None.

    The field must be there, in Shuttle's `{state, value}` form, and a value must be of one of
    `types` (a bool is never taken for a number); anything else is `MALFORMED`.
    """
    pair = group.get(name)
    if not isinstance(pair, dict) or not isinstance(pair.get("state"), str) or "value" not in pair:
        raise RecordRefused(MALFORMED, f"the record has no field {where}.{name}")
    if pair["state"] != "value":
        return None
    value = pair["value"]
    if isinstance(value, bool) and bool not in types or not isinstance(value, types):
        raise RecordRefused(MALFORMED, f"the field {where}.{name} is not of the expected type")
    return value


def _group(receipt: dict, name: str) -> dict:
    group = receipt.get(name)
    if not isinstance(group, dict):
        raise RecordRefused(MALFORMED, f"the record has no {name} part")
    return group


def _kept(group: dict, name: str, where: str) -> tuple[Path | None, str | None]:
    kept = _pair(group, name, (dict,), where)
    if kept is None:
        return None, None
    if not isinstance(kept.get("kept_at"), str) or not isinstance(kept.get("hash"), str):
        raise RecordRefused(MALFORMED, f"the field {where}.{name} does not name a kept file and its hash")
    return Path(kept["kept_at"]), kept["hash"]


def _read_kept(path: Path, expected: str, what: str, keep: int | None = None, limit: int | None = None) -> bytes:
    """Read a kept file once, and return what was read after checking its sha256 against `expected`.

    The file must be a plain file (not a link). It is read in blocks and hashed as it is read.
    With `limit`, a file longer than that is refused before the rest is read, and all of it is
    returned; with `keep`, only the last `keep` bytes are returned.
    """
    if not expected:
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the record gives no hash for the kept {what}")
    digest, kept, size = hashlib.sha256(), b"", 0
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {what} is not a plain file")
            for block in iter(lambda: handle.read(1 << 16), b""):
                size += len(block)
                if limit is not None and size > limit:
                    raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {what} is too large")
                digest.update(block)
                kept = (kept + block)[-keep:] if keep is not None else kept + block
    except OSError as error:
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {what} could not be read: {type(error).__name__}") from error
    if digest.hexdigest() != expected:
        raise RecordRefused(HASH_MISMATCH, f"the kept {what}'s hash is not the record's")
    return kept


def read_record(path: Path) -> Result:
    """Read one outcome record and check every file it keeps against the record's hash.

    Raises `RecordRefused` for a record that is missing (`record_missing`) or not JSON
    (`not_json`); one whose version is not the accepted one (`unknown_version`, refused before any
    other field is read); one of the accepted version that lacks a field this module reads or has
    one of the wrong type (`malformed`); and a kept file that is missing, not a plain file or too
    large (`kept_file_unusable`) or whose hash differs from the record's (`hash_mismatch`). Each
    file is read once, and the bytes hashed are the bytes used. No kept file is read before the
    version has been accepted.
    """
    try:
        with path.open("rb") as handle:
            data = handle.read(RECORD_CAP + 1)
    except OSError as error:
        raise RecordRefused(RECORD_MISSING, f"the record could not be read: {type(error).__name__}") from error
    if len(data) > RECORD_CAP:
        raise RecordRefused(MALFORMED, "the record is too large")
    record = _json(data, "record")
    header = record.get("header") if isinstance(record, dict) else None
    version = header.get("record_version") if isinstance(header, dict) else None
    if type(version) is not int or version != ACCEPTED_RECORD_VERSION:
        raise RecordRefused(UNKNOWN_VERSION, f"record version {version!r}; this module reads {ACCEPTED_RECORD_VERSION}")
    receipt = record.get("receipt")
    if not isinstance(receipt, dict):
        raise RecordRefused(MALFORMED, "the record has no receipt object")
    ending, execution, executor = _group(receipt, "ending"), _group(receipt, "execution"), _group(receipt, "executor")
    ending_word = _pair(ending, "ending", (str,), "ending")
    if ending_word is None:
        raise RecordRefused(MALFORMED, "the record gives no ending")
    result = Result(
        ending=ending_word,
        reason=_pair(ending, "reason", (str,), "ending"),
        reason_text=_pair(ending, "reason_text", (str,), "ending"),
        exit_code=_pair(execution, "exit_code", (int,), "execution"),
        commit_before=_pair(execution, "fingerprint_before", (str,), "execution"),
        commit_after=_pair(execution, "fingerprint_after", (str,), "execution"),
        changed_nothing=_pair(execution, "changed_nothing", (bool,), "execution"),
        files_added=_pair(execution, "files_added", (int,), "execution"),
        files_changed=_pair(execution, "files_changed", (int,), "execution"),
        files_deleted=_pair(execution, "files_deleted", (int,), "execution"),
        record_path=path,
        record_sha256=hashlib.sha256(data).hexdigest(),
        reference_hashes=_pair(execution, "reference_hashes", (dict,), "execution"),
        statement_state=_pair(executor, "statement_state", (str,), "executor"),
    )
    result.standard_output_path, result.standard_output_sha256 = _kept(execution, "standard_output_kept", "execution")
    result.standard_error_path, result.standard_error_sha256 = _kept(execution, "standard_error_kept", "execution")
    tails = []
    for name, kept_path, kept_hash in (
        ("standard error", result.standard_error_path, result.standard_error_sha256),
        ("standard output", result.standard_output_path, result.standard_output_sha256),
    ):
        if kept_path is not None:
            tails.append(_read_kept(kept_path, kept_hash, name, keep=4 * OUTPUT_CAP).decode("utf-8", errors="replace")[-OUTPUT_CAP:])
    result.output_tail = "".join(tails)[-OUTPUT_CAP:]
    location = _pair(executor, "statement_location", (str,), "executor")
    result.statement_sha256 = _pair(executor, "statement_hash", (str,), "executor")
    if result.statement_state == "right_shape":
        if location is None or result.statement_sha256 is None:
            raise RecordRefused(MALFORMED, "the record has a statement of the right shape but not where it is kept, or its hash")
        result.statement_path = Path(location)
        statement = _json(_read_kept(result.statement_path, result.statement_sha256, "statement", limit=STATEMENT_CAP), "kept statement")
        if not isinstance(statement, dict):
            raise RecordRefused(MALFORMED, "the kept statement is not an object")
        result.statement = statement
    return result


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


def run(call: Call, shuttle: Path, documents: Path, cap_seconds: float | None = None, grace_seconds: float = STOP_GRACE_SECONDS) -> Result:
    """Start Shuttle on one call and read the record it left.

    Waits at most `cap_seconds` for Shuttle to return (by default the call's time limit plus
    `CALL_MARGIN_SECONDS`). Past that it stops the process it started, SIGTERM first and SIGKILL
    after `grace_seconds`, and reads the record Shuttle wrote if it wrote one (`stopped_by_cap` is
    then true); with none it returns `no_record`. A record is read with `read_record`, which can
    raise `RecordRefused`.
    """
    if cap_seconds is None:
        cap_seconds = call.time_limit_seconds + CALL_MARGIN_SECONDS
    document = build_document(call)
    record = call.records / f"{call.request_id}.outcome.json"
    if os.path.lexists(record):
        raise ValueError(f"a record for request {call.request_id!r} is already there; a request id is used once")
    documents.mkdir(parents=True, exist_ok=True)
    document_file = documents / f"{call.request_id}.json"
    document_file.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    process = subprocess.Popen(
        [sys.executable, "-m", "shuttle", "run", str(document_file)],
        cwd=shuttle,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    capped = False
    try:
        _, stderr = process.communicate(timeout=cap_seconds)
    except subprocess.TimeoutExpired:
        capped = True
        stderr = _stop(process, grace_seconds)
    finally:
        if process.poll() is None:  # Treadle is itself being interrupted: do not leave Shuttle behind
            _stop(process, grace_seconds)
    if not record.is_file():
        if capped:
            return Result(ending="no_record", stopped_by_cap=True, reason_text=f"Shuttle did not return within {cap_seconds:g} seconds and left no record")
        line = stderr.strip().splitlines()[0] if stderr.strip() else "no output"
        return Result(ending="no_record", reason_text=line[:300])
    result = read_record(record)
    result.stopped_by_cap = capped
    return result
