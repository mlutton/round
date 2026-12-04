"""What Treadle decides about Shuttle: requests built from values, records judged from bytes.

Plain functions on values. Nothing here touches disk, starts a process, sends a signal, reads
the clock or the environment; the shell (`treadle.shell.shuttle`) does those and hands the core
what it saw. A path is carried as text.

It accepts one record version (`ACCEPTED_RECORD_VERSION`) and one input version
(`ACCEPTED_INPUT_VERSION`), and refuses any other record version before it reads a field of the
record other than the version itself. The versions are those of Shuttle's published contract; a
copy of it, with the commit it came from, is under tests/data/shuttle-contract.

A kind that expects a statement is sent the shape of that statement (`Call.statement_shape`).
Shuttle judges the shape; this module only refuses to send one where Shuttle would refuse the
request for having it or lacking it. The record carries the shape's hash, and a record that
carries another than that of the shape sent is not of this call's request.

The two steps of reading a record: `judge_record` takes the record's bytes and returns what the
record says plus the kept files it names (`Plan`); the shell reads each of those files once, into
a `Reading`; `finish` judges those readings against the record's hashes and returns the `Result`.
A record that is not JSON, one of an unknown version, a record of the right version that is not
the shape this module reads, and a kept file whose hash is not the record's are each raised as
`RecordRefused`, as is a record of another shape than the one sent; its `kind` says which.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field

ACCEPTED_RECORD_VERSION = 13
ACCEPTED_INPUT_VERSION = 2

# The longest Treadle waits for one call to Shuttle, from start to return, is the call's own time
# limit plus this margin for Shuttle's start and stop. The run's limit itself is Shuttle's to
# enforce; the cap only stops Treadle waiting for ever on a Shuttle that does not return. Past the
# cap Treadle asks Shuttle to stop (Shuttle handles that: it ends the run, removes its run area
# and writes its record) and waits STOP_GRACE_SECONDS for it to end before it forces it.
CALL_MARGIN_SECONDS = 60
STOP_GRACE_SECONDS = 30
RECORD_CAP = 16_000_000  # bytes of a record that are read
OUTPUT_CAP = 4000  # characters kept of a run's standard output and standard error
TAIL_BYTES = 4 * OUTPUT_CAP  # a character is at most four bytes of UTF-8
STATEMENT_CAP = 1_000_000  # bytes of a kept statement that are read

# Treadle's three purposes and the Shuttle kind each is run as.
KIND_FOR_PURPOSE = {"command": "plain", "role": "statement_in_closing_call", "judge": "statement_in_notice"}
# The purposes whose kind expects a statement.
STATEMENT_PURPOSES = ("role", "judge")

# Shuttle's characters and length for a request id, and a first character that is a letter or digit.
REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")

# Why a record was refused.
NOT_JSON = "not_json"  # the record, or the kept statement, is not JSON (or is nested too deeply)
RECORD_MISSING = "record_missing"  # the record file is not there or cannot be read
MALFORMED = "malformed"  # the accepted version, but a field the module reads is missing or of the wrong type
UNKNOWN_VERSION = "unknown_version"
HASH_MISMATCH = "hash_mismatch"
KEPT_FILE_UNUSABLE = "kept_file_unusable"  # missing, not a plain file, no hash in the record, or too large
SHAPE_MISMATCH = "shape_mismatch"  # the record's statement shape is not the one sent


class RecordRefused(Exception):
    """A Shuttle record, or a file it keeps, was not used. `kind` says why."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass(frozen=True)
class Reference:
    """A file handed to the executor, with the hash and size Treadle computed."""

    name: str
    path: str
    sha256: str
    size: int


@dataclass(frozen=True)
class Call:
    """What Treadle wants run. Every path is text."""

    request_id: str
    purpose: str  # command | role | judge
    thread: str
    round: int
    place: str
    argv: list[str]  # the program and its arguments (the command driver)
    time_limit_seconds: float
    changes_to_place: bool
    records: str
    instruction: str | None = None
    references: tuple[Reference, ...] = ()
    visible: tuple[str, ...] = ()
    statement_path: str | None = None  # where Shuttle copies the kept statement
    statement_shape: dict | None = None  # the fields the statement must hold, as Shuttle's contract writes them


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
    record_path: str | None = None
    record_sha256: str | None = None
    reference_hashes: dict | None = None  # name -> sha256, as Shuttle saw the reference files
    statement_state: str | None = None
    statement_path: str | None = None
    statement_sha256: str | None = None
    statement_shape_hash: str | None = None  # of the shape Shuttle was given
    standard_output_path: str | None = None
    standard_output_sha256: str | None = None
    standard_error_path: str | None = None
    standard_error_sha256: str | None = None
    statement: dict | None = None  # parsed from the kept copy, only after its hash matched the record
    output_tail: str = ""
    stopped_by_cap: bool = False  # Treadle stopped Shuttle at the cap; the record, if any, is what Shuttle left


@dataclass(frozen=True)
class Wanted:
    """A kept file the record names. The shell reads it once into a `Reading` and hands it back."""

    role: str  # "standard error", "standard output" or "statement"
    path: str
    sha256: str
    keep: int | None = None  # keep only this many bytes from the end
    limit: int | None = None  # refuse a file longer than this


@dataclass
class Plan:
    """What a record says (`result`, kept files not yet judged) and the kept files it names."""

    result: Result
    wanted: tuple[Wanted, ...] = field(default_factory=tuple)


NOT_A_PLAIN_FILE = "not_a_plain_file"


@dataclass(frozen=True)
class Unreadable:
    """The shell could not read a kept file as a plain file: `NOT_A_PLAIN_FILE`, or the name of the error it met."""

    problem: str

    @property
    def reason(self) -> str:
        if self.problem == NOT_A_PLAIN_FILE:
            return "is not a plain file"
        return f"could not be read: {self.problem}"


class Reading:
    """What was read of one kept file, block by block: its hash, the bytes kept, whether it was too long."""

    def __init__(self, keep: int | None = None, limit: int | None = None):
        self._keep, self._limit = keep, limit
        self._digest = hashlib.sha256()
        self._kept = b""
        self._size = 0
        self.too_large = False

    def add(self, block: bytes) -> bool:
        """Take the next block. False says the file is over its limit and reading may stop."""
        self._size += len(block)
        if self._limit is not None and self._size > self._limit:
            self.too_large = True
            return False
        self._digest.update(block)
        self._kept = (self._kept + block)[-self._keep :] if self._keep is not None else self._kept + block
        return True

    @property
    def sha256(self) -> str:
        return self._digest.hexdigest()

    @property
    def kept(self) -> bytes:
        return self._kept


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return sha256_bytes(text.encode("utf-8"))


def make_reference(name: str, path: str, data: bytes) -> Reference:
    return Reference(name, path, sha256_bytes(data), len(data))


# ---- requests ----


def shape_hash(shape: dict) -> str:
    """The hash of a statement shape, by the rule in Shuttle's contract: the SHA-256 of its canonical
    form (keys sorted, no space, text outside ASCII written as it is) encoded as UTF-8. A shape
    holds only text, lists and objects, for which this is RFC 8785. Raises ValueError for a text
    that cannot be written as UTF-8."""
    return sha256_text(json.dumps(shape, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def _refuse_wrong_parts(call: Call) -> None:
    """Refuse a call whose kind Shuttle would refuse for a part it lacks or must not carry."""
    parts = (
        ("a statement shape", call.statement_shape),
        ("a statement path", call.statement_path),
    )
    if call.purpose in STATEMENT_PURPOSES:
        for what, value in (*parts, ("an instruction", call.instruction)):
            if value is None:
                raise ValueError(f"a {call.purpose} call needs {what}")
    else:
        for what, value in parts:
            if value is not None:
                raise ValueError(f"a {call.purpose} call takes no {what.removeprefix('a ')}")


def build_document(call: Call) -> dict:
    """The Shuttle input document for one call. Refuses (ValueError) a purpose or request id it cannot
    send, a role or judge call without an instruction, a statement path or a statement shape, and a
    command call with a statement path or shape."""
    if call.purpose not in KIND_FOR_PURPOSE:
        raise ValueError(f"unknown purpose {call.purpose!r}; the purposes are {sorted(KIND_FOR_PURPOSE)}")
    if not REQUEST_ID.fullmatch(call.request_id):
        raise ValueError(f"request id {call.request_id!r} is not a plain name")
    _refuse_wrong_parts(call)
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
            {"name": r.name, "path": str(r.path), "hash": r.sha256, "size": r.size, "hash_source": "caller"}
            for r in call.references
        ]
    if call.visible:
        document["reach"] = {"visible": [str(p) for p in call.visible]}
    if call.statement_path is not None:
        document["statement_location"] = str(call.statement_path)
    if call.statement_shape is not None:
        document["statement_shape"] = call.statement_shape
    return document


def document_text(document: dict) -> str:
    return json.dumps(document, indent=2) + "\n"


def record_name(request_id: str) -> str:
    """The file name Shuttle gives the outcome record of a request."""
    return f"{request_id}.outcome.json"


def cap_seconds(time_limit_seconds: float, given: float | None = None) -> float:
    """How long Treadle waits for one call: the one given, else the call's limit plus the margin."""
    return given if given is not None else time_limit_seconds + CALL_MARGIN_SECONDS


def refuse_reused_request(request_id: str, record_is_there: bool) -> None:
    """A request id is used once: a record already there would be taken for the new call's."""
    if record_is_there:
        raise ValueError(f"a record for request {request_id!r} is already there; a request id is used once")


def no_record(record_is_there: bool, capped: bool, cap: float, standard_error: str) -> Result | None:
    """The result of a call that left no record, or None when there is a record to read.

    Stopped at the cap, or ended with its first line of complaint."""
    if record_is_there:
        return None
    if capped:
        return Result(ending="no_record", stopped_by_cap=True, reason_text=f"Shuttle did not return within {cap:g} seconds and left no record")
    line = standard_error.strip().splitlines()[0] if standard_error.strip() else "no output"
    return Result(ending="no_record", reason_text=line[:300])


def record_unreadable(error_name: str) -> RecordRefused:
    return RecordRefused(RECORD_MISSING, f"the record could not be read: {error_name}")


# ---- records ----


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
    if not isinstance(value, types) or (isinstance(value, bool) and bool not in types):
        raise RecordRefused(MALFORMED, f"the field {where}.{name} is not of the expected type")
    return value


def _group(receipt: dict, name: str) -> dict:
    group = receipt.get(name)
    if not isinstance(group, dict):
        raise RecordRefused(MALFORMED, f"the record has no {name} part")
    return group


def _kept(group: dict, name: str, where: str) -> tuple[str | None, str | None]:
    kept = _pair(group, name, (dict,), where)
    if kept is None:
        return None, None
    if not isinstance(kept.get("kept_at"), str) or not isinstance(kept.get("hash"), str):
        raise RecordRefused(MALFORMED, f"the field {where}.{name} does not name a kept file and its hash")
    return kept["kept_at"], kept["hash"]


def _refuse_other_shape(result: Result, sent: Call) -> None:
    """Refuse a record whose statement shape is not the one `sent` carried.

    A record with no hash is one of a run that never launched, and is taken; but a statement of the
    right shape with no hash does not say which shape it fitted, and is refused."""
    expected = None if sent.statement_shape is None else shape_hash(sent.statement_shape)
    if result.statement_shape_hash is None:
        if result.statement_state == "right_shape":
            raise RecordRefused(SHAPE_MISMATCH, "the record has a statement of the right shape but no hash of that shape")
    elif result.statement_shape_hash != expected:
        raise RecordRefused(SHAPE_MISMATCH, "the record's statement shape is not the one sent")


def judge_record(data: bytes, record_path: str | None = None, sent: Call | None = None) -> Plan:
    """Judge a record's bytes: its shape and version, never a kept file.

    Raises `RecordRefused` for a record that is too large or not JSON, one whose version is not
    the accepted one (refused before any other field is read), and one of the accepted version
    that lacks a field this module reads or has one of the wrong type; and, when `sent` is the call
    the record answers, one whose statement shape is not that call's. Returns what the record says
    and the kept files to read and judge (`finish`).
    """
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
        record_path=record_path,
        record_sha256=sha256_bytes(data),
        reference_hashes=_pair(execution, "reference_hashes", (dict,), "execution"),
        statement_state=_pair(executor, "statement_state", (str,), "executor"),
        statement_shape_hash=_pair(executor, "statement_shape_hash", (str,), "executor"),
    )
    if sent is not None:
        _refuse_other_shape(result, sent)
    result.standard_output_path, result.standard_output_sha256 = _kept(execution, "standard_output_kept", "execution")
    result.standard_error_path, result.standard_error_sha256 = _kept(execution, "standard_error_kept", "execution")
    wanted = []
    for role, path, sha in (
        ("standard error", result.standard_error_path, result.standard_error_sha256),
        ("standard output", result.standard_output_path, result.standard_output_sha256),
    ):
        if path is not None:
            wanted.append(Wanted(role, path, sha, keep=TAIL_BYTES))
    location = _pair(executor, "statement_location", (str,), "executor")
    result.statement_sha256 = _pair(executor, "statement_hash", (str,), "executor")
    if result.statement_state == "right_shape":
        if location is None or result.statement_sha256 is None:
            raise RecordRefused(MALFORMED, "the record has a statement of the right shape but not where it is kept, or its hash")
        result.statement_path = location
        wanted.append(Wanted("statement", location, result.statement_sha256, limit=STATEMENT_CAP))
    return Plan(result, tuple(wanted))


def _judged(want: Wanted, reading: "Reading | Unreadable") -> bytes:
    """The bytes kept of one file, once the file is shown to be the one the record names."""
    if not want.sha256:
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the record gives no hash for the kept {want.role}")
    if isinstance(reading, Unreadable):
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {want.role} {reading.reason}")
    if reading.too_large:
        raise RecordRefused(KEPT_FILE_UNUSABLE, f"the kept {want.role} is too large")
    if reading.sha256 != want.sha256:
        raise RecordRefused(HASH_MISMATCH, f"the kept {want.role}'s hash is not the record's")
    return reading.kept


def finish(plan: Plan, readings: "dict[str, Reading | Unreadable]", capped: bool = False) -> Result:
    """Judge each kept file against the record's hash and return the result.

    `readings` holds one entry per `Wanted`, by role. Raises `RecordRefused` for a file that was not
    readable, is too large, or whose hash is not the record's; a kept statement that is not JSON
    or not an object is refused too. Nothing of a file is used before its hash is shown to match.
    """
    result = plan.result
    tails = []
    for want in plan.wanted:
        kept = _judged(want, readings[want.role])
        if want.role == "statement":
            statement = _json(kept, "kept statement")
            if not isinstance(statement, dict):
                raise RecordRefused(MALFORMED, "the kept statement is not an object")
            result.statement = statement
        else:
            tails.append(kept.decode("utf-8", errors="replace")[-OUTPUT_CAP:])
    result.output_tail = "".join(tails)[-OUTPUT_CAP:]
    result.stopped_by_cap = capped
    return result
