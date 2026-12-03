"""Treadle's outcome version 0 set against Shuttle's receipt, as data.

OUTCOME_MAP: every leaf field of the outcome shape (see `outcome_paths`) and the receipt
field(s) it would be filled from. `source` is a list of receipt paths written
"<group>.<field>" (header and request fields are written "header.<field>" and "request.input");
an empty list means nothing in the receipt. `how` is one of "direct", "derived" (computed from
receipt fields, maybe with Treadle's own facts) or "none".

Receipt fields not named as a source of any outcome field have no place in the outcome.
"""

# fmt: off
OUTCOME_MAP = {
    "schema": ([], "none", "a constant Treadle writes"),
    "item": ([], "none", "the request record's input holds the Shuttle document, not the item"),
    "item_sha256": ([], "none", "the receipt's input_hash is over the Shuttle document, not the item file"),
    "attempt.folder": ([], "none", "Treadle's own output folder"),
    "attempt.started": (["execution.started_at"], "derived", "of the first run; Treadle's own clock is the other source"),
    "attempt.ended": (["execution.ended_at"], "derived", "of the last run"),
    "attempt.treadle_commit": ([], "none", "Treadle's own"),
    "attempt.shuttle_commit": ([], "none", "execution_version is a version text, not a commit id; no receipt field holds the commit Shuttle ran from"),
    "ending": (["ending.ending", "ending.reason"], "derived", "Treadle's four words are its own decision over every run's ending and the item's expectations; the receipt has seven endings of one run"),
    "observed.check.answer": (["ending.ending"], "derived", "only if the check is a real run that ends could_not_start; the check form writes no record (read, not run)"),
    "observed.check.reasons[].code": (["ending.reason"], "direct", "one reason per run, not a list"),
    "observed.check.reasons[].detail": (["ending.reason_text"], "direct", "the text names the place by its path"),
    "observed.runs[].name": ([], "none", "the step's or check's name is the item's; the receipt has only the request id"),
    "observed.runs[].role": ([], "none", "header.kind is plain for every run; no fact, step or check role"),
    "observed.runs[].mark": ([], "none", "the item's own mark"),
    "observed.runs[].request_id": (["header.request_id"], "direct", ""),
    "observed.runs[].request_record.path": ([], "none", "the records location and the name form are Treadle's input; the receipt does not name its own path"),
    "observed.runs[].request_record.sha256": ([], "none", "no hash of either record is written; Treadle would hash the files"),
    "observed.runs[].outcome_record.path": ([], "none", "as the request record's path"),
    "observed.runs[].outcome_record.sha256": ([], "none", "as the request record's hash"),
    "observed.runs[].shuttle_ending": (["ending.ending"], "direct", ""),
    "observed.runs[].exit_code": (["execution.exit_code"], "direct", "a run that did not start has none"),
    "observed.runs[].executor_seconds": (["execution.duration_executor_seconds"], "direct", ""),
    "observed.runs[].whole_seconds": (["execution.started_at", "execution.ended_at"], "derived", "the receipt's observed_runtime is not built, in every run that started; the seconds here are the difference of started_at and ended_at"),
    "observed.runs[].fingerprint_before": (["execution.fingerprint_before"], "direct", ""),
    "observed.runs[].fingerprint_after": (["execution.fingerprint_after"], "direct", "equals fingerprint_before when the run changed nothing; none for a run that did not start"),
    "observed.runs[].files_written": (["execution.files_added", "execution.files_changed", "execution.files_deleted", "execution.files_list_kept_file"], "derived", "the receipt counts files; the list of names is not built"),
    "observed.not_run[].name": ([], "none", "a step by other is never handed to Shuttle"),
    "observed.not_run[].by": ([], "none", "as above"),
    "observed.not_run[].note": ([], "none", "as above"),
    "observed.between_runs[].after": (["header.request_id"], "derived", "the run before"),
    "observed.between_runs[].before": (["header.request_id"], "derived", "the run after"),
    "observed.between_runs[].same": (["execution.fingerprint_after", "execution.fingerprint_before"], "derived", "after of one run against before of the next; every one in the results is true; a refused run has no fingerprints, so nothing was compared across a refusal"),
    "observed.between_runs[].files": ([], "none", "the receipt gives no file names; git in the place would"),
    "observed.shuttle_fields.set": ([], "none", "Treadle's own record of the document it wrote"),
    "observed.shuttle_fields.read": ([], "none", "Treadle's own record of what it read"),
    "judged.by": ([], "none", "no judge in the receipt"),
    "judged.result": ([], "none", "as above"),
    "judged.reasons": ([], "none", "as above"),
}
# fmt: on

# Where each receipt group goes when it has no field-by-field place.
NO_PLACE = "no place in the outcome"


def outcome_paths(schema: dict) -> list[str]:
    """Every leaf field of an outcome-shaped schema, as a path; a list's items are `name[]`."""
    defs = schema.get("defs", {})
    paths: list[str] = []

    def walk(prefix: str, node: dict) -> None:
        if node.get("kind") == "ref" and defs.get(node["ref"], {}).get("kind") == "object":
            node = defs[node["ref"]]
        kind = node.get("kind")
        if kind == "object":
            for field in node["fields"]:
                walk(f"{prefix}.{field['name']}" if prefix else field["name"], field)
        elif kind == "list" and node.get("items", {}).get("kind") == "object":
            for field in node["items"]["fields"]:
                walk(f"{prefix}[].{field['name']}", field)
        else:
            paths.append(prefix)

    for field in schema["fields"]:
        walk(field["name"], field)
    return paths


def missing_from_map(schema: dict) -> list[str]:
    return [path for path in outcome_paths(schema) if path not in OUTCOME_MAP]


def not_in_schema(schema: dict) -> list[str]:
    known = set(outcome_paths(schema))
    return [path for path in OUTCOME_MAP if path not in known]


def outcome_places(receipt_path: str) -> list[str]:
    """Outcome fields that a receipt field would fill, in the outcome's order."""
    return [path for path, (source, _, _) in OUTCOME_MAP.items() if receipt_path in source]
