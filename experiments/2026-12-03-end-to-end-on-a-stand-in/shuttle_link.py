"""The one module that builds Shuttle requests and reads Shuttle records.

Nothing else in this experiment starts Shuttle, names one of its input fields or reads one of
its record fields. It accepts one record version (`ACCEPTED_RECORD_VERSION`) and refuses any
other before it reads a field of the record other than the version itself.

A `Call` says what Treadle wants run, in Treadle's words. `run` turns it into a Shuttle input
document, starts `python3 -m shuttle run`, and returns a `Result` holding what Shuttle observed
(the receipt) apart from what the executor claimed (its statement). Only the command driver is
used: no vendor model is ever started.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

ACCEPTED_RECORD_VERSION = 12
FORMAT_VERSION = 1
RUN_TIMEOUT_SECONDS = 180
OUTPUT_CAP = 4000  # characters kept of a run's standard output and standard error

VERDICT_LINE = re.compile(r"VERDICT: (pass|fix)")

# What the caller asks of a judge, in Shuttle's statement words: the verdict line and the reasons.
VERDICT_ASK = (
    "Begin your summary with exactly one line: VERDICT: pass or VERDICT: fix.",
    "For a fix, give each thing to fix as one item of not_done_as_asked; leave it empty for a pass.",
)

# Treadle's three purposes and the Shuttle kind each is run as.
KIND_FOR_PURPOSE = {"command": "plain", "role": "build", "judge": "judge"}


class RecordVersionRefused(Exception):
    """The record's version is not the one this module reads; nothing else of it was read."""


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
    statement: dict | None = None  # parsed from the kept copy, only when its hash matches the record
    output_tail: str = ""
    problems: list[str] = field(default_factory=list)


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def make_reference(name: str, path: Path) -> Reference:
    data = path.read_bytes()
    return Reference(name, path, hashlib.sha256(data).hexdigest(), len(data))


def build_document(call: Call) -> dict:
    """The Shuttle input document for one call."""
    document = {
        "format_version": FORMAT_VERSION,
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


def _tail(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-OUTPUT_CAP:]
    except OSError:
        return ""


def read_record(path: Path) -> Result:
    """Read one outcome record. Refuses any record version but the accepted one, first."""
    record = json.loads(path.read_text(encoding="utf-8"))
    header = record.get("header") if isinstance(record, dict) else None
    version = header.get("record_version") if isinstance(header, dict) else None
    if version != ACCEPTED_RECORD_VERSION or isinstance(version, bool):
        raise RecordVersionRefused(f"record version {version!r}; this module reads {ACCEPTED_RECORD_VERSION}")
    receipt = record.get("receipt") or {}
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
    result.output_tail = (_tail(result.standard_error_path) + _tail(result.standard_output_path))[-OUTPUT_CAP:]
    location = _pair(executor, "statement_location")
    result.statement_sha256 = _pair(executor, "statement_hash")
    if result.statement_state == "right_shape" and isinstance(location, str):
        result.statement_path = Path(location)
        try:
            data = result.statement_path.read_bytes()
            if hashlib.sha256(data).hexdigest() == result.statement_sha256:
                result.statement = json.loads(data.decode("utf-8"))
            else:
                result.problems.append("the kept statement's hash is not the record's")
        except (OSError, ValueError) as error:
            result.problems.append(f"the kept statement could not be read: {type(error).__name__}")
    return result


def run(call: Call, shuttle: Path, documents: Path) -> Result:
    """Start Shuttle on one call and read the record it left."""
    documents.mkdir(parents=True, exist_ok=True)
    document_file = documents / f"{call.request_id}.json"
    document_file.write_text(json.dumps(build_document(call), indent=2) + "\n", encoding="utf-8")
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run(
            [sys.executable, "-m", "shuttle", "run", str(document_file)],
            cwd=shuttle,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=RUN_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return Result(ending="no_record", reason_text=f"Shuttle did not return within {RUN_TIMEOUT_SECONDS} seconds")
    record = call.records / f"{call.request_id}.outcome.json"
    if not record.is_file():
        line = done.stderr.strip().splitlines()[0] if done.stderr.strip() else "no output"
        return Result(ending="no_record", reason_text=line[:300])
    return read_record(record)


def judged(statement: dict | None, request_id: str) -> dict:
    """The judge's verdict, from the first line of its statement's summary. All of it is a claim.

    Shuttle's statement has no field for a verdict, so the caller asks the judge to put one on the
    first line of `summary`, exactly `VERDICT: pass` or `VERDICT: fix`. Anything else is `none`.
    The reasons are the statement's `not_done_as_asked` items.
    """
    line, reasons = "", []
    if isinstance(statement, dict):
        summary = statement.get("summary")
        line = summary.splitlines()[0] if isinstance(summary, str) and summary.strip() else ""
        raw = statement.get("not_done_as_asked")
        reasons = [r for r in raw if isinstance(r, str)] if isinstance(raw, list) else []
    found = VERDICT_LINE.fullmatch(line)
    return {
        "request_id": request_id,
        "verdict": found.group(1) if found else "none",
        "verdict_line": line,
        "reasons": reasons,
    }
