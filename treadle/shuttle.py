"""The one module that builds Shuttle requests and reads Shuttle records.

Nothing else in Treadle starts Shuttle, names one of its input fields or reads one of its
record fields. It accepts one record version (`ACCEPTED_RECORD_VERSION`) and one input version
(`ACCEPTED_INPUT_VERSION`), and refuses any other record version before it reads a field of the
record other than the version itself.

A `Call` says what Treadle wants run, in Treadle's words. `run` turns it into a Shuttle input
document, starts `python3 -m shuttle run` under a cap of its own (`CALL_CAP_SECONDS`, apart from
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
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ACCEPTED_RECORD_VERSION = 12
ACCEPTED_INPUT_VERSION = 1

# The longest Treadle waits for one call to Shuttle, from start to return. It is not the run's
# limit (`Call.time_limit_seconds`, which Shuttle enforces on the run); it only stops Treadle
# waiting for ever on a Shuttle that does not return.
CALL_CAP_SECONDS = 180
OUTPUT_CAP = 4000  # characters kept of a run's standard output and standard error
STATEMENT_CAP = 1_000_000  # bytes of a kept statement that are read

# Treadle's three purposes and the Shuttle kind each is run as.
KIND_FOR_PURPOSE = {"command": "plain", "role": "build", "judge": "judge"}

REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# Why a record was refused.
NOT_JSON = "not_json"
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


def _pair(group: object, name: str):
    """The value of one receipt field when its state is `value`, otherwise None."""
    if not isinstance(group, dict):
        return None
    pair = group.get(name)
    if isinstance(pair, dict) and pair.get("state") == "value":
        return pair.get("value")
    return None


def _kept(group: object, name: str) -> tuple[Path | None, str | None]:
    kept = _pair(group, name)
    if isinstance(kept, dict) and isinstance(kept.get("kept_at"), str):
        return Path(kept["kept_at"]), kept.get("hash")
    return None, None


def _check_kept(path: Path, expected: object, what: str) -> None:
    """Refuse a kept file that is not a plain file whose sha256 is the one the record gives."""
    if not isinstance(expected, str) or not expected:
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the record gives no hash for the kept {what}")
    if path.is_symlink() or not path.is_file():
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {what} is not a plain file")
    try:
        actual = sha256_file(path)
    except OSError as error:
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {what} could not be read: {type(error).__name__}") from error
    if actual != expected:
        raise RecordRefused(HASH_MISMATCH, f"the kept {what}'s hash is not the record's")


def _tail(path: Path) -> str:
    with path.open("rb") as handle:
        handle.seek(0, os.SEEK_END)
        handle.seek(max(0, handle.tell() - 4 * OUTPUT_CAP))
        data = handle.read()
    return data.decode("utf-8", errors="replace")[-OUTPUT_CAP:]


def read_record(path: Path) -> Result:
    """Read one outcome record and check every file it keeps against the record's hash.

    Raises `RecordRefused` for a record that is not JSON, one whose version is not the accepted
    one (refused before any other field is read), and a kept file that is missing or whose hash
    differs from the record's. No kept file is read before it has been checked.
    """
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as error:
        raise RecordRefused(NOT_JSON, f"the record is not valid JSON: {type(error).__name__}") from error
    header = record.get("header") if isinstance(record, dict) else None
    version = header.get("record_version") if isinstance(header, dict) else None
    if type(version) is not int or version != ACCEPTED_RECORD_VERSION:
        raise RecordRefused(UNKNOWN_VERSION, f"record version {version!r}; this module reads {ACCEPTED_RECORD_VERSION}")
    receipt = record.get("receipt")
    if not isinstance(receipt, dict):
        raise RecordRefused(NOT_JSON, "the record has no receipt object")
    ending, execution, executor = receipt.get("ending"), receipt.get("execution"), receipt.get("executor")
    result = Result(
        ending=_pair(ending, "ending") or "unreadable",
        reason=_pair(ending, "reason"),
        reason_text=_pair(ending, "reason_text"),
        exit_code=_pair(execution, "exit_code"),
        commit_before=_pair(execution, "fingerprint_before"),
        commit_after=_pair(execution, "fingerprint_after"),
        changed_nothing=_pair(execution, "changed_nothing"),
        files_added=_pair(execution, "files_added"),
        files_changed=_pair(execution, "files_changed"),
        files_deleted=_pair(execution, "files_deleted"),
        record_path=path,
        record_sha256=sha256_file(path),
        reference_hashes=_pair(execution, "reference_hashes"),
        statement_state=_pair(executor, "statement_state"),
    )
    result.standard_output_path, result.standard_output_sha256 = _kept(execution, "standard_output_kept")
    result.standard_error_path, result.standard_error_sha256 = _kept(execution, "standard_error_kept")
    tails = []
    for name, kept_path, kept_hash in (
        ("standard error", result.standard_error_path, result.standard_error_sha256),
        ("standard output", result.standard_output_path, result.standard_output_sha256),
    ):
        if kept_path is not None:
            _check_kept(kept_path, kept_hash, name)
            tails.append(_tail(kept_path))
    result.output_tail = "".join(tails)[-OUTPUT_CAP:]
    location = _pair(executor, "statement_location")
    result.statement_sha256 = _pair(executor, "statement_hash")
    if result.statement_state == "right_shape" and isinstance(location, str):
        result.statement_path = Path(location)
        _check_kept(result.statement_path, result.statement_sha256, "statement")
        with result.statement_path.open("rb") as handle:
            data = handle.read(STATEMENT_CAP + 1)
        if len(data) > STATEMENT_CAP:
            raise RecordRefused(KEPT_FILE_UNUSABLE, "the kept statement is too large")
        if hashlib.sha256(data).hexdigest() != result.statement_sha256:
            raise RecordRefused(HASH_MISMATCH, "the kept statement's hash is not the record's")
        try:
            result.statement = json.loads(data.decode("utf-8"))
        except ValueError:
            raise RecordRefused(NOT_JSON, "the kept statement is not valid JSON")
    return result


def run(call: Call, shuttle: Path, documents: Path, cap_seconds: float = CALL_CAP_SECONDS) -> Result:
    """Start Shuttle on one call and read the record it left.

    Waits at most `cap_seconds` for Shuttle to return; past that it stops the process it started
    (its whole process group) and returns `no_record`. A record Shuttle left is read with
    `read_record`, which can raise `RecordRefused`.
    """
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
    try:
        _, stderr = process.communicate(timeout=cap_seconds)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        return Result(ending="no_record", reason_text=f"Shuttle did not return within {cap_seconds:g} seconds")
    if not record.is_file():
        line = stderr.strip().splitlines()[0] if stderr.strip() else "no output"
        return Result(ending="no_record", reason_text=line[:300])
    return read_record(record)
