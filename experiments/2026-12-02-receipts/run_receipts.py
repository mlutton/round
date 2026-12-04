"""Run each sample item's documents through Shuttle's command driver and read the records.

Usage: SHUTTLE_CHECKOUT=<folder holding a Shuttle checkout> SHUTTLE_COMMIT=<its commit id> \
    python3 experiments/2026-12-02-receipts/run_receipts.py <output folder> <public results folder>

The output folder must not exist: it gets places, records, documents and the full raw results.
The public results folder gets results.md, results.json and mapping.json with no machine path,
host name or user name in them (a check at the end refuses to write them if one is there).

Only documents whose executor is the command driver are run: no model starts. After a fact run with changes to the place not allowed that fails the item, one control run (the same fact, changes allowed) is made.
Exit 0: every run was made. Exit 1: a run could not start on this machine (nothing after it is
run, and the results say they are not a result of the samples). Exit 2: wrong arguments.
"""

import getpass
import hashlib
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

import mapping  # noqa: E402
from treadle.shell import schema  # noqa: E402
from treadle.shell.place import make_place_from_item as make_place  # noqa: E402


def _load_documents_module():
    path = ROOT / "experiments/2026-12-02-shuttle-documents/check_documents.py"
    spec = importlib.util.spec_from_file_location("check_documents", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


documents = _load_documents_module()
SAMPLES = documents.SAMPLES

# Shuttle's endings as its README and fixed list give them; used to say which were not seen.
SHUTTLE_ENDINGS = (
    "ended_by_itself",
    "time_limit",
    "memory_limit",
    "stopped_from_outside",
    "asked_for_a_human",
    "could_not_start",
    "execution_failed",
)
HEADER_FIELDS = (
    "record_id",
    "record_type",
    "time",
    "request_id",
    "thread",
    "round",
    "parent_session",
    "asked_by",
    "kind",
    "executor_name",
    "record_version",
)
RUN_TIMEOUT_SECONDS = 180
ADOPT_STEP = "git reset (mixed) to the previous run's closing commit"
FREEZE_PATTERN = "refs/shuttle/freeze/"
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

# Reasons of a `could_not_start` ending (Shuttle's fixed list, `REASONS_BY_ENDING`) that mean
# "this machine could not start the run" and not "Shuttle refused this document or place".
# Each is treated as NOT A RESULT of the samples. The others on the list are about the document,
# the place, the records folder, a gate or a setup call, and stay ordinary refusals.
MACHINE_REASONS = (
    "launch_failed",  # the executor never started: a tool missing, no user manager, no user namespaces
    "program_not_started",  # the box was made and could not run the program
    "program_not_visible",  # the box would not show the program file, which depends on this machine's layout
    "tool_not_installed",  # the executor driver's tool is not installed here
    "no_login",  # the vendor tool has no login here
    "memory_cap_unavailable",  # this machine cannot cap memory for a user scope
    "freeze_failed",  # the opening freeze (git work in the place) failed here
    "execution_error",  # Shuttle itself broke while starting
)


# ---- reading records (no Shuttle needed) ----


def flatten_receipt(record: dict) -> list[dict]:
    """Every receipt field as {path, state, value}; a field that is not a pair is `malformed`."""
    rows = []
    receipt = record.get("receipt")
    if not isinstance(receipt, dict):
        return rows
    for group, fields in receipt.items():
        if not isinstance(fields, dict):
            rows.append({"path": group, "state": "malformed", "value": None})
            continue
        for name, pair in fields.items():
            path = f"{group}.{name}"
            if isinstance(pair, dict) and set(pair) == {"state", "value"}:
                rows.append({"path": path, "state": pair["state"], "value": pair["value"]})
            else:
                rows.append({"path": path, "state": "malformed", "value": None})
    return rows


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except (OSError, ValueError) as error:
        return None, f"{path.name}: {type(error).__name__}"


def read_records(records: Path, request_id: str) -> dict:
    """The request and outcome records for one request id, with what could not be read."""
    request, request_problem = read_json(records / f"{request_id}.request.json")
    outcome, outcome_problem = read_json(records / f"{request_id}.outcome.json")
    return {
        "request": request,
        "outcome": outcome,
        "problems": [p for p in (request_problem, outcome_problem) if p],
    }


def get(fields: list[dict], path: str):
    """(state, value) of one receipt field, or (None, None) when the receipt has no such field."""
    for field in fields:
        if field["path"] == path:
            return field["state"], field["value"]
    return None, None


def seconds_between(started, ended):
    try:
        first = datetime.fromisoformat(started)
        last = datetime.fromisoformat(ended)
    except (TypeError, ValueError):
        return None
    return (last - first).total_seconds()


# ---- scrubbing for the public results ----


class Scrubber:
    def __init__(self, pairs: list[tuple[str, str]]):
        self.pairs = sorted((p for p in pairs if p[0]), key=lambda p: -len(p[0]))
        self.forbidden = [p[0] for p in self.pairs] + ["/home", "/tmp"]

    def text(self, value: str) -> str:
        for real, name in self.pairs:
            value = value.replace(real, name)
        return value

    def value(self, path: str, state: str, value):
        if state != "value":
            return None
        if path == "execution.host":
            return "<withheld: host name>"
        if isinstance(value, dict) and "kept_at" in value:
            return {"kept_at": "<withheld: path>", "hash": value.get("hash")}
        return json.loads(self.text(json.dumps(value)))

    def leaks(self, text: str) -> list[str]:
        return [word for word in self.forbidden if word in text]


# ---- running ----


def run_shuttle(shuttle: Path, document_file: Path, env: dict) -> dict:
    done = subprocess.run(
        [sys.executable, "-m", "shuttle", "run", str(document_file)],
        cwd=shuttle,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=RUN_TIMEOUT_SECONDS,
    )
    return {"exit": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


def git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="treadle",
        GIT_AUTHOR_EMAIL="treadle@invalid",
        GIT_COMMITTER_NAME="treadle",
        GIT_COMMITTER_EMAIL="treadle@invalid",
    )
    return env


def adopt_closing_commit(place: Path, commit) -> None:
    """Mixed reset of the place's branch to `commit`; the commit comes from a receipt field."""
    if not isinstance(commit, str) or not COMMIT_ID.fullmatch(commit):
        raise ValueError("the closing commit in the receipt is not a full hexadecimal commit id")
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "reset", "--quiet", "--mixed", commit, "--"],
        cwd=place,
        env=git_env(),
        check=True,
    )


def git_out(place: Path, *args: str):
    """Standard output of one git command in the place, or None when it fails."""
    done = subprocess.run(
        ["git", *args], cwd=place, env=git_env(),
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )
    return done.stdout.strip() if done.returncode == 0 else None


def place_reads(place: Path, closing, opening) -> dict:
    """What the place itself shows after a run that changed it (read from git, not from a record)."""
    refs = (git_out(place, "for-each-ref", "--format=%(objectname)", FREEZE_PATTERN) or "").split()
    return {
        "freeze_references": len(refs),
        "a_freeze_reference_is_the_closing_commit": closing in refs,
        "branch_head_is_the_closing_commit": git_out(place, "rev-parse", "HEAD") == closing,
        "closing_commit_parent_is_the_opening_commit": git_out(place, "rev-parse", f"{closing}^") == opening,
    }


def files_digest(place: Path) -> str:
    """One hash over the working files of the place (everything but its git folder)."""
    digest = hashlib.sha256()
    for folder, names, files in os.walk(place):
        if Path(folder) == place:
            names[:] = [n for n in names if n != ".git"]
        names.sort()
        for name in sorted(files):
            path = Path(folder) / name
            digest.update(str(path.relative_to(place)).encode() + b"\0")
            if path.is_symlink():
                digest.update(b"link:" + os.readlink(path).encode())
            else:
                digest.update(path.read_bytes())
            digest.update(b"\0")
    return digest.hexdigest()


def adopt_reads(place: Path, commit: str, opening) -> dict:
    """Run the reset and report what the place shows before and after it."""
    before_files = files_digest(place)
    before_head = git_out(place, "rev-parse", "HEAD")
    branch = git_out(place, "symbolic-ref", "--short", "HEAD")
    adopt_closing_commit(place, commit)
    return {
        "branch_head_was_the_opening_commit": before_head == opening,
        "branch_head_is_the_closing_commit_after": git_out(place, "rev-parse", "HEAD") == commit,
        "closing_commit_parent_is_the_opening_commit": git_out(place, "rev-parse", f"{commit}^") == opening,
        "same_branch_after": git_out(place, "symbolic-ref", "--short", "HEAD") == branch,
        "working_files_unchanged_by_the_reset": files_digest(place) == before_files,
        "place_clean_after": place_status(place) == "",
    }


def records_for(records: Path, request_id: str) -> dict:
    """The files in the records folder for one request id, by name, with their hashes."""
    found = {}
    for path in sorted(records.glob(f"{glob_escape(request_id)}.*")):
        if path.is_file():
            found[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def glob_escape(text: str) -> str:
    return re.sub(r"([*?\[])", r"[\1]", text)


def place_status(place: Path) -> str:
    return subprocess.run(
        ["git", "status", "--short"],
        cwd=place,
        env=git_env(),
        stdout=subprocess.PIPE,
        text=True,
        check=True,
    ).stdout


def classify(done: dict, records: dict) -> str:
    """ran | refused | refused_no_record | could_not_start_here

    Of the endings `could_not_start`, a reason in MACHINE_REASONS is `could_not_start_here`.
    """
    outcome = records["outcome"]
    if outcome is None:
        if "already used" in done["stderr"]:
            return "refused_no_record"
        return "could_not_start_here"
    fields = flatten_receipt(outcome)
    ending = get(fields, "ending.ending")[1]
    reason = get(fields, "ending.reason")[1]
    if ending == "could_not_start":
        return "could_not_start_here" if reason in MACHINE_REASONS else "refused"
    return "ran"


def describe_run(sample, entry, attempt, note, done, records, scrub, files_before=None, files_after=None) -> dict:
    files_before = files_before or {}
    files_after = files_after if files_after is not None else files_before
    row = {
        "sample": sample,
        "document": entry["name"],
        "role": entry["role"],
        "attempt": attempt,
        "between_runs": note,
        "process_exit": done["exit"],
        "request_id": entry["document"]["request_id"],
        "record_written": files_after != files_before,
        "records_for_the_id_before": len(files_before),
        "records_for_the_id_after": len(files_after),
        "problems": records["problems"],
        "stderr_line": scrub.text(done["stderr"].strip().splitlines()[0]) if done["stderr"].strip() else None,
    }
    row["kind"] = classify(done, records)
    fields = flatten_receipt(records["outcome"]) if records["outcome"] else []
    row["_fields"] = fields
    row["ending"] = get(fields, "ending.ending")[1]
    row["reason"] = get(fields, "ending.reason")[1]
    reason_text = get(fields, "ending.reason_text")[1]
    row["reason_text"] = scrub.text(reason_text) if reason_text else None
    row["executor_exit"] = get(fields, "execution.exit_code")[1]
    row["executor_seconds"] = get(fields, "execution.duration_executor_seconds")[1]
    row["whole_seconds"] = seconds_between(
        get(fields, "execution.started_at")[1], get(fields, "execution.ended_at")[1]
    )
    row["fingerprint_before"] = get(fields, "execution.fingerprint_before")[1]
    row["fingerprint_after"] = get(fields, "execution.fingerprint_after")[1]
    row["files"] = {
        n: get(fields, f"execution.files_{n}")[1] for n in ("added", "changed", "deleted")
    }
    request = records["request"]
    row["input_hash_matches"] = None
    if request and isinstance(request.get("input"), str) and fields:
        digest = hashlib.sha256(request["input"].encode("utf-8")).hexdigest()
        row["input_hash_matches"] = digest == get(fields, "execution.input_hash")[1]
    return row


def run_sample(sample, relative, shuttle, out, env, scrub_maker) -> dict:
    item_file = ROOT / relative
    item, problem = schema.load_document(item_file.read_bytes())
    if problem:
        raise ValueError(problem)
    place = out / "places" / sample
    place.parent.mkdir(exist_ok=True)
    make_place(item_file, place)
    records_folder = out / "records" / sample
    records_folder.mkdir(parents=True)
    entries = documents.build_documents(item, item_file, place, records_folder)
    scrub = scrub_maker(place, records_folder)

    rows, not_run, between = [], [], []
    stop = None
    previous = None  # the last run that ran and changed the place
    last_ran = None
    for entry in entries:
        if entry["document"] is None:
            not_run.append(entry["name"])
            continue
        note = "nothing" if last_ran else "first run of the sample"
        attempt = 0
        fresh_id_used = False
        while True:
            attempt += 1
            if attempt > 4:
                raise RuntimeError("more than four tries for one document")
            document_file = out / "documents" / f"{sample}.{entry['name']}.{attempt}.json"
            document_file.write_text(json.dumps(entry["document"], indent=2) + "\n")
            request_id = entry["document"]["request_id"]
            files_before = records_for(records_folder, request_id)
            done = run_shuttle(shuttle, document_file, env)
            files_after = records_for(records_folder, request_id)
            if "already used" in done["stderr"]:
                records = {"request": None, "outcome": None, "problems": []}  # an old record is not this run's
            else:
                records = read_records(records_folder, request_id)
            row = describe_run(sample, entry, attempt, note, done, records, scrub, files_before, files_after)
            row["_raw"] = {"stdout": done["stdout"], "stderr": done["stderr"]}
            rows.append(row)
            if (row["kind"] == "ran" and row["fingerprint_after"]
                    and row["fingerprint_after"] != row["fingerprint_before"]):
                row["place_reads_after_the_run"] = place_reads(
                    place, row["fingerprint_after"], row["fingerprint_before"])
            if row["kind"] == "could_not_start_here":
                return {"sample": sample, "rows": rows, "stop": None, "between": between,
                        "not_run": not_run, "could_not_start": row["stderr_line"] or row["reason"]}
            if row["kind"] == "refused" and row["reason"] == "place_has_uncommitted_changes" and previous:
                reads = adopt_reads(place, previous["fingerprint_after"], previous["fingerprint_before"])
                note = f"{ADOPT_STEP}; same request id (place clean afterwards: {str(reads['place_clean_after']).lower()})"
                between.append({"before": entry["name"], "step": ADOPT_STEP,
                                "place_reads_around_the_step": reads})
                continue
            if row["kind"] == "refused_no_record" and not fresh_id_used:
                fresh_id_used = True
                entry["document"] = dict(entry["document"], request_id=entry["document"]["request_id"] + "-again")
                note = "a new request id (the reset was kept)"
                between.append({"before": entry["name"], "step": "new request id"})
                continue
            break
        if row["kind"] != "ran":
            stop = f"{entry['name']} was refused: {row['reason'] or row['stderr_line']}"
            break
        if last_ran is not None:
            before = row["fingerprint_before"]
            after = last_ran["fingerprint_after"] or last_ran["fingerprint_before"]
            between.append({"after": last_ran["document"], "before": entry["name"], "same": before == after})
        last_ran = row
        if row["fingerprint_after"] and row["fingerprint_after"] != row["fingerprint_before"]:
            previous = row
        if row["ending"] != "ended_by_itself":
            stop = f"{entry['name']} ended {row['ending']}"
            break
        if entry["role"] == "fact":
            number = int(entry["name"].split("-")[1])
            fact = item["starting_facts"][number - 1]
            expected = fact["expect"]["exit_code"]
            row["expected_exit"] = expected
            if row["executor_exit"] != expected:
                stop = (
                    f"starting fact {number} ({fact['name']}) exited {row['executor_exit']}; "
                    f"the item expects {expected}"
                )
                control = run_control(sample, entry, shuttle, out, env, records_folder, scrub, row)
                if control is not None:
                    rows.append(control)
                    if control["kind"] == "could_not_start_here":
                        return {"sample": sample, "rows": rows, "stop": None, "between": between,
                                "not_run": not_run, "could_not_start": control["stderr_line"] or control["reason"]}
                break
        elif entry["role"] == "step" and row["executor_exit"] != 0:
            stop = f"{entry['name']} exited {row['executor_exit']}"
            break
    return {"sample": sample, "rows": rows, "stop": stop, "between": between,
            "not_run": not_run, "could_not_start": None}


def run_control(sample, entry, shuttle, out, env, records_folder, scrub, failed_row):
    """After a fact that did not hold, the same fact once more with changes to the place allowed.

    Only for a fact run with `changes_to_place: not`. It shows whether the failure depends on that
    setting. It starts no later run, and it is not a step of the item.
    """
    document = entry["document"]
    if document.get("changes_to_place") != "not":
        return None
    control_entry = {
        "name": f"{entry['name']} (control: changes allowed)",
        "role": "control",
        "document": dict(document, request_id=document["request_id"] + "-control", changes_to_place="allowed"),
    }
    request_id = control_entry["document"]["request_id"]
    document_file = out / "documents" / f"{sample}.{entry['name']}.control.json"
    document_file.write_text(json.dumps(control_entry["document"], indent=2) + "\n")
    files_before = records_for(records_folder, request_id)
    done = run_shuttle(shuttle, document_file, env)
    files_after = records_for(records_folder, request_id)
    records = read_records(records_folder, request_id)
    row = describe_run(sample, control_entry, 1, "control: the same fact, changes to the place allowed",
                       done, records, scrub, files_before, files_after)
    row["_raw"] = {"stdout": done["stdout"], "stderr": done["stderr"]}
    row["same_executor_exit_as_the_fact_run"] = row["executor_exit"] == failed_row["executor_exit"]
    return row


# ---- the results ----


def fields_for_public(row: dict, scrub: Scrubber) -> list[str]:
    lines = []
    for field in row["_fields"]:
        value = scrub.value(field["path"], field["state"], field["value"])
        shown = json.dumps(value, sort_keys=True)
        lines.append(f"{field['path']} | {field['state']} | {shown}")
    return lines


def states_seen(all_rows: list[dict]) -> dict:
    seen: dict[str, dict] = {}
    for row in all_rows:
        for field in row["_fields"]:
            entry = seen.setdefault(field["path"], {"states": {}, "runs": 0})
            entry["states"][field["state"]] = entry["states"].get(field["state"], 0) + 1
            entry["runs"] += 1
    return seen


def build_mapping(all_rows: list[dict], outcome_schema: dict) -> dict:
    seen = states_seen(all_rows)
    total = len([r for r in all_rows if r["_fields"]])
    outcome_side = []
    for path in mapping.outcome_paths(outcome_schema):
        source, how, note = mapping.OUTCOME_MAP[path]
        outcome_side.append(
            {
                "outcome_field": path,
                "from_receipt": source if source else "nothing in the receipt",
                "how": how,
                "note": note,
                "source_states_seen": {s: seen[s]["states"] for s in source if s in seen},
            }
        )
    receipt_side = []
    for name in HEADER_FIELDS:
        path = f"header.{name}"
        receipt_side.append(
            {"receipt_field": path, "states_seen": "plain value (no state)",
             "outcome_places": mapping.outcome_places(path) or mapping.NO_PLACE}
        )
    receipt_side.append({"receipt_field": "request.input", "states_seen": "plain value (no state)",
                         "outcome_places": mapping.outcome_places("request.input") or mapping.NO_PLACE})
    for path, entry in seen.items():
        receipt_side.append(
            {
                "receipt_field": path,
                "states_seen": entry["states"],
                "in_runs": f"{entry['runs']} of {total}",
                "outcome_places": mapping.outcome_places(path) or mapping.NO_PLACE,
            }
        )
    return {"outcome_to_receipt": outcome_side, "receipt_to_outcome": receipt_side}


def run_table(results: list[dict]) -> str:
    lines = [
        "| sample | document | try | between runs before this try | how it ended | process exit | executor exit | executor seconds |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for result in results:
        for row in result["rows"]:
            if row["kind"] == "refused":
                ended = f"refused: {row['reason']}"
            elif row["kind"] == "refused_no_record":
                ended = (
                    f"refused, no record written (the records folder held {row['records_for_the_id_before']} "
                    f"files for the id before and {row['records_for_the_id_after']} after, "
                    f"{'changed' if row['record_written'] else 'unchanged'}): "
                    f"{row['stderr_line']}"
                )
            elif row["kind"] == "could_not_start_here":
                ended = f"COULD NOT START ON THIS MACHINE: {row['stderr_line'] or row['reason']}"
            else:
                ended = row["ending"]
            seconds = "" if row["executor_seconds"] is None else f"{row['executor_seconds']:.3f}"
            executor_exit = "" if row["executor_exit"] is None else row["executor_exit"]
            lines.append(
                f"| {row['sample']} | {row['document']} | {row['attempt']} | {row['between_runs']} | {ended} | "
                f"{row['process_exit']} | {executor_exit} | {seconds} |"
            )
    return "\n".join(lines)


def public_results(results: list[dict], scrub_for) -> dict:
    out = {"samples": []}
    for result in results:
        scrub = scrub_for[result["sample"]]
        runs = []
        for row in result["rows"]:
            public = {k: v for k, v in row.items() if not k.startswith("_")}
            public["fields"] = fields_for_public(row, scrub)
            runs.append(public)
        out["samples"].append(
            {
                "sample": result["sample"],
                "stopped": result["stop"],
                "not_handed_to_shuttle": result["not_run"],
                "between_runs": result["between"],
                "runs": runs,
            }
        )
    return out


def write_public(results, outcome_schema, shuttle_commit, public: Path, scrub_for, base_scrub) -> str:
    all_rows = [row for r in results for row in r["rows"]]
    mapping_data = build_mapping(all_rows, outcome_schema)
    seen_endings = sorted({r["ending"] for r in all_rows if r["ending"]})
    mapping_data["endings_not_seen"] = [
        f"{e}: read, not run" for e in SHUTTLE_ENDINGS if e not in seen_endings
    ]
    data = public_results(results, scrub_for)
    data["shuttle_commit"] = shuttle_commit
    data["endings_seen"] = seen_endings

    markdown = run_table(results) + "\n\n"
    for r in results:
        ended = r["stop"] or ("could not start on this machine" if r["could_not_start"] else "ran every document handed to Shuttle")
        extra = f" (not handed to Shuttle: {', '.join(r['not_run'])})" if r["not_run"] else ""
        markdown += f"- {r['sample']}: {ended}{extra}\n"
    if any(r.get("could_not_start") for r in results):
        markdown = (
            "NOT A RESULT of the samples: a run could not start on this machine, so nothing "
            "after it was run.\n\n" + markdown
        )
    texts = {
        "results.md": markdown,
        "results.json": json.dumps(data, indent=2) + "\n",
        "mapping.json": json.dumps(mapping_data, indent=2) + "\n",
    }
    for name, text in texts.items():
        leaks = base_scrub.leaks(text)
        if leaks:
            raise SystemExit(f"{name} would hold a machine detail ({leaks}); nothing written")
    public.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (public / name).write_text(text, encoding="utf-8")
    return markdown


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: run_receipts.py <output folder> <public results folder>", file=sys.stderr)
        return 2
    shuttle_name = os.environ.get("SHUTTLE_CHECKOUT")
    if not shuttle_name or not (Path(shuttle_name) / "shuttle" / "__main__.py").is_file():
        print("SHUTTLE_CHECKOUT must name a folder holding a Shuttle checkout", file=sys.stderr)
        return 2
    shuttle = Path(shuttle_name).resolve()
    shuttle_commit = os.environ.get("SHUTTLE_COMMIT", "")
    if len(shuttle_commit) != 40:
        print("SHUTTLE_COMMIT must hold the 40-character commit the checkout was exported from", file=sys.stderr)
        return 2
    out = Path(argv[1]).resolve()
    public = Path(argv[2]).resolve()
    if os.path.lexists(out):
        print(f"output folder already exists: {out}", file=sys.stderr)
        return 2
    out.mkdir()
    (out / "documents").mkdir()
    (out / "records").mkdir()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    tmp = os.environ.get("TMPDIR", "")

    def base_pairs(place=None, records=None):
        pairs = [
            (str(out), "<output folder>"),
            (str(shuttle), "<shuttle checkout>"),
            (str(ROOT), "<repository>"),
            (str(Path.home()), "<home>"),
            (tmp, "<tmp>"),
            (getpass.getuser(), "<user>"),
            (socket.gethostname(), "<host>"),
        ]
        if place:
            pairs += [(str(place), "<place>"), (str(records), "<records>")]
        return pairs

    scrub_for = {}

    def scrub_maker_for(sample):
        def maker(place, records):
            scrub_for[sample] = Scrubber(base_pairs(place, records))
            return scrub_for[sample]

        return maker

    results = []
    for sample, relative in SAMPLES:
        result = run_sample(sample, relative, shuttle, out, env, scrub_maker_for(sample))
        results.append(result)
        if result["could_not_start"]:
            break

    # the host name Shuttle reported also counts as a machine detail
    host_values = {
        f["value"] for r in results for row in r["rows"] for f in row["_fields"]
        if f["path"] == "execution.host" and isinstance(f["value"], str)
    }
    base_scrub = Scrubber(base_pairs() + [(h, "<host>") for h in host_values])

    raw = [{k: v for k, v in row.items()} for r in results for row in r["rows"]]
    (out / "results-raw.json").write_text(json.dumps(raw, indent=2, default=str) + "\n")
    outcome_schema = schema.load_schema("outcome")
    markdown = write_public(results, outcome_schema, shuttle_commit, public, scrub_for, base_scrub)
    print(markdown, end="")
    if any(r["could_not_start"] for r in results):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
