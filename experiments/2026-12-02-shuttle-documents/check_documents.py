"""Build the Shuttle input documents each sample item implies and run Shuttle's check on each.

Usage: SHUTTLE_CHECKOUT=<folder holding a Shuttle checkout> \
    python3 experiments/2026-12-02-shuttle-documents/check_documents.py <output folder>

The output folder must not exist. Nothing is run: Shuttle's check form starts no executor.
Exit 2: wrong arguments or no Shuttle package in the folder named. Exit 1: some check could
not run (the table is then headed as not a result).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from treadle.shell import schema  # noqa: E402
from treadle.shell.commands import substitute_support  # noqa: E402
from treadle.shell.place import make_place_from_item as make_place  # noqa: E402

SAMPLES = [
    ("clean", "samples/clean/item.json"),
    ("unfinished", "samples/unfinished/item.json"),
    ("wrong-premise-a", "samples/wrong-premise/item-a.json"),
    ("wrong-premise-b", "samples/wrong-premise/item-b.json"),
]

# Placeholders: the item shape gives no value for these.
FORMAT_VERSION = 1
KIND = "plain"
FACT_TIME_LIMIT_SECONDS = 60
CHECK_TIME_LIMIT_SECONDS = 120


def build_document(
    item: dict,
    item_file: Path,
    place: Path,
    records: Path,
    request_id: str,
    command: list[str],
    time_limit_seconds: float,
    changes_to_place: str,
) -> dict:
    """One Shuttle input document that runs one plain command for the item."""
    support = item["place"]["support"]
    argv = substitute_support(command, item_file, support)
    document = {
        "format_version": FORMAT_VERSION,
        "request_id": request_id,
        "records_location": str(records),
        "thread": item["request"],
        "round": item["sequence"],
        "kind": KIND,
        "time_limit_seconds": time_limit_seconds,
        "place": str(place),
        "executor": {
            "name": "command",
            "settings": {"command": argv[0], "arguments": argv[1:]},
        },
        "changes_to_place": changes_to_place,
    }
    if support is not None:
        document["reach"] = {"visible": [str((item_file.parent / support).resolve())]}
    return document


def build_documents(item: dict, item_file: Path, place: Path, records: Path) -> list[dict]:
    """Every document the item implies: each fact, each step the executor does, each check.

    A step marked by "other" is never handed to Shuttle and gets an entry with no document.
    """
    entries = []

    def add(name, role, command, limit, changes):
        document = build_document(
            item, item_file, place, records, f"{item['id']}-{name}", command, limit, changes
        )
        entries.append({"name": name, "role": role, "document": document})

    for number, fact in enumerate(item["starting_facts"], 1):
        add(f"fact-{number}", "fact", fact["command"], FACT_TIME_LIMIT_SECONDS, "not")
    for number, step in enumerate(item["steps"], 1):
        if step["by"] == "other":
            entries.append({"name": f"step-{number}", "role": "step", "document": None})
        else:
            add(f"step-{number}", "step", step["command"], step["time_limit_seconds"], "allowed")
    for number, check in enumerate(item["checks"], 1):
        add(f"check-{number}", "check", check["command"], CHECK_TIME_LIMIT_SECONDS, "allowed")
    return entries


def build_controls(entries: list[dict]) -> list[dict]:
    """Two documents made to be refused, to show the script reads a refusal when there is one.

    Each starts from the first document built and breaks it in one named way.
    """
    base = entries[0]["document"]
    unknown_field = dict(base, vendor="none")
    no_place = {name: value for name, value in base.items() if name != "place"}
    return [
        {"name": "control-unknown-field", "role": "control", "document": unknown_field},
        {"name": "control-no-place", "role": "control", "document": no_place},
    ]


def parse_check_output(text: str) -> dict:
    """Read the answer from the check form's output."""
    answer = {"accepted": False, "reason": None, "text": None, "output": text.strip()}
    answer["ran"] = False
    for line in text.splitlines():
        if line.startswith("check: no refusal found"):
            answer["accepted"] = True
            answer["ran"] = True
        elif line.startswith("check: refused: "):
            answer["reason"] = line[len("check: refused: ") :].strip()
            answer["ran"] = True
        elif line.startswith("{"):
            try:
                record = json.loads(line)
            except ValueError:
                continue
            answer["text"] = find_reason_text(record)
    return answer


def find_reason_text(value):
    """The first reason_text value anywhere in a parsed record, as plain text."""
    if isinstance(value, dict):
        if "reason_text" in value:
            inner = value["reason_text"]
            if isinstance(inner, dict):
                inner = inner.get("value")
            return inner if isinstance(inner, str) else None
        for inner in value.values():
            found = find_reason_text(inner)
            if found:
                return found
    elif isinstance(value, list):
        for inner in value:
            found = find_reason_text(inner)
            if found:
                return found
    return None


def run_check(shuttle: Path, document_file: Path) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    done = subprocess.run(
        [sys.executable, "-m", "shuttle", "check", str(document_file)],
        cwd=shuttle,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=120,
    )
    answer = parse_check_output(done.stdout)
    answer["exit_code"] = done.returncode
    if not answer["ran"]:
        first = answer["output"].splitlines()[0] if answer["output"] else "no output"
        answer["could_not_run"] = first
    return answer


def table(rows: list[dict]) -> str:
    lines = ["| sample | document | answer |", "|---|---|---|"]
    for row in rows:
        answer = row["answer"]
        if answer == "not handed to Shuttle":
            text = answer
        elif row.get("could_not_run") is not None:
            text = f"check could not run: {row['could_not_run']}"
        elif row["accepted"]:
            text = "accepted"
        else:
            text = f"refused: {row['reason']} ({row['text']})"
        lines.append(f"| {row['sample']} | {row['document']} | {text} |")
    return "\n".join(lines)


NOT_A_RESULT = (
    "NOT A RESULT: at least one check could not run, so this table says nothing "
    "about what Shuttle accepts."
)


def holds_shuttle(folder: Path) -> bool:
    return (folder / "shuttle" / "__main__.py").is_file()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_documents.py <output folder>", file=sys.stderr)
        return 2
    shuttle_name = os.environ.get("SHUTTLE_CHECKOUT")
    if not shuttle_name or not Path(shuttle_name).is_dir():
        print("SHUTTLE_CHECKOUT must name a folder holding a Shuttle checkout", file=sys.stderr)
        return 2
    shuttle = Path(shuttle_name).resolve()
    if not holds_shuttle(shuttle):
        print(f"SHUTTLE_CHECKOUT names a folder with no Shuttle package: {shuttle}", file=sys.stderr)
        return 2
    out = Path(argv[1]).resolve()
    if os.path.lexists(out):
        print(f"output folder already exists: {out}", file=sys.stderr)
        return 2
    out.mkdir()
    (out / "records").mkdir()
    (out / "documents").mkdir()

    rows = []
    for sample, relative in SAMPLES:
        item_file = ROOT / relative
        item, problem = schema.load_document(item_file.read_bytes())
        if problem:
            raise ValueError(problem)
        place = out / "places" / sample
        place.parent.mkdir(exist_ok=True)
        make_place(item_file, place)
        entries = build_documents(item, item_file, place, out / "records")
        if sample == SAMPLES[0][0]:
            entries += build_controls(entries)
        for entry in entries:
            row = {"sample": sample, "document": entry["name"], "role": entry["role"]}
            if entry["document"] is None:
                row.update(answer="not handed to Shuttle", accepted=None, reason=None, text=None)
            else:
                document_file = out / "documents" / f"{sample}.{entry['name']}.json"
                document_file.write_text(json.dumps(entry["document"], indent=2) + "\n")
                answer = run_check(shuttle, document_file)
                row.update(
                    answer="checked",
                    could_not_run=answer.get("could_not_run"),
                    accepted=answer["accepted"],
                    reason=answer["reason"],
                    text=answer["text"],
                    exit_code=answer["exit_code"],
                    output=answer["output"],
                )
            rows.append(row)

    (out / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    failed = [row for row in rows if row.get("could_not_run") is not None]
    markdown = table(rows) + "\n"
    if failed:
        markdown = NOT_A_RESULT + "\n\n" + markdown
    (out / "results.md").write_text(markdown)
    print(markdown, end="")
    if failed:
        print(f"{len(failed)} check(s) could not run", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
