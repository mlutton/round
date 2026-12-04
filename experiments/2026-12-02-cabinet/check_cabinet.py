"""Build input documents that name a cabinet of role and model folders in each way a document
could, and run Shuttle's check on each.

Usage: SHUTTLE_CHECKOUT=<folder holding a Shuttle checkout> \
    python3 experiments/2026-12-02-cabinet/check_cabinet.py <output folder>

The output folder must not exist. No executor is started: Shuttle's check form starts none. It does
start the commands of a document's `gates`, so the two gate variants run /usr/bin/true and
/usr/bin/false, and nothing else is run. Every document uses the `command` driver. Exit 2: wrong
arguments, an output folder that already exists, or no Shuttle package in the folder named. Exit 1:
some check could not run, a timeout included (the table is then headed as not a result). Exit 0:
every check ran, whatever it answered; a refusal is a result.
"""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CABINET = HERE / "cabinet"
sys.path.insert(0, str(ROOT))

from treadle.shell.place import make_place_from_item as make_place  # noqa: E402

PLACE_ITEM = "samples/clean/item.json"  # only its fixture is used, to make a place

FORMAT_VERSION = 1
TIME_LIMIT_SECONDS = 60
PROGRAM = "/usr/bin/python3"
INSTRUCTION = "Read the files you were given, then end with a short report."
CHECK_TIMEOUT_SECONDS = 120
HASH_SOURCE = "computed by the experiment script"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cabinet_files(cabinet: Path) -> list[tuple[str, Path]]:
    """Every file under roles/ and models/ as (path relative to the cabinet, absolute path),
    in sorted order."""
    found = []
    for layer in ("roles", "models"):
        for path in sorted((cabinet / layer).rglob("*")):
            if path.is_file():
                found.append((path.relative_to(cabinet).as_posix(), path.resolve()))
    return found


def reference(name: str, path: Path | str) -> dict:
    """A `references` entry for a file, with the file's own hash and size."""
    data = Path(path).read_bytes()
    return {
        "name": name,
        "path": str(path),
        "hash": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "hash_source": HASH_SOURCE,
    }


def flat_name(relative: str) -> str:
    """builder-role.md from roles/builder/role.md: no slash in the name."""
    parts = relative.split("/")
    return f"{parts[1]}-{parts[2]}"


def base_document(request_id: str, place: Path, records: Path) -> dict:
    """The plain-command document every variant starts from; each variant adds or changes."""
    return {
        "format_version": FORMAT_VERSION,
        "request_id": request_id,
        "records_location": str(records),
        "thread": "cabinet",
        "round": 1,
        "kind": "plain",
        "time_limit_seconds": TIME_LIMIT_SECONDS,
        "place": str(place),
        "executor": {
            "name": "command",
            "settings": {"command": PROGRAM, "arguments": ["-B", "-c", "pass"]},
        },
        "changes_to_place": "not",
    }


GATE_LIMIT_SECONDS = 10


def gate(name: str, command: str) -> dict:
    """A `gates` entry that runs a harmless program on the machine and nothing else."""
    return {"name": name, "command": command, "arguments": [], "limit_seconds": GATE_LIMIT_SECONDS}


def build_variants(
    cabinet: Path, place: Path, records: Path, statements: Path, shuttle: Path
) -> list[dict]:
    """Every variant: {name, group, role, note, document}. `role` is "variant", "control" or
    "change" (a variant added to show what change makes Shuttle accept). `shuttle` is the folder
    the check is run from: a relative path is read from there."""
    files = cabinet_files(cabinet)
    refs = [reference(flat_name(rel), path) for rel, path in files]
    path_refs = [reference(rel, path) for rel, path in files]
    roles_folder = (cabinet / "roles" / "builder").resolve()
    models_folder = (cabinet / "models" / "example").resolve()
    one_file = files[0][1]
    other_file = files[1][1]
    out = []

    def add(name, group, role, note, **changes):
        document = dict(base_document(f"cabinet-{name}", place, records), **changes)
        out.append(
            {"name": name, "group": group, "role": role, "note": note, "document": document}
        )

    add("a-all-files", "a", "variant", "every file of both folders, one reference each",
        references=refs)
    add("a-all-files-reversed", "a", "variant",
        "the same references, models first and in reverse order", references=list(reversed(refs)))
    add("a-slash-names", "a", "variant",
        "the same files, named by their path in the cabinet (roles/builder/role.md)",
        references=path_refs)
    add("a-no-hash-source", "a", "variant", "a reference with no hash_source",
        references=[{k: v for k, v in refs[0].items() if k != "hash_source"}])
    add("a-relative-path-not-from-shuttle-folder", "a", "variant",
        "a reference whose path is relative to the repository, so it names nothing from the "
        "folder Shuttle is run from",
        references=[dict(refs[0], path=f"{cabinet.name}/{files[0][0]}")])
    add("a-relative-path-from-shuttle-folder", "a", "variant",
        "a reference whose path is relative and does resolve from the folder Shuttle is run from "
        "(right hash and size)",
        references=[dict(refs[0], path=os.path.relpath(files[0][1], shuttle))])
    add("a-missing-file", "a", "variant", "a reference to a file that is not there",
        references=[dict(refs[0], path=str(cabinet / "roles" / "builder" / "nothing.md"))])
    add("b-reach-both-folders", "b", "variant", "both folders listed in reach.visible",
        reach={"visible": [str(roles_folder), str(models_folder)]})
    add("b-reach-cabinet-root", "b", "variant", "the whole cabinet listed in reach.visible",
        reach={"visible": [str(cabinet.resolve())]})
    add("b-reach-relative", "b", "variant", "a folder given by a relative path in reach.visible",
        reach={"visible": ["cabinet/roles/builder"]})
    add("b-reach-missing", "b", "variant", "a folder that is not there in reach.visible",
        reach={"visible": [str(cabinet / "roles" / "nobody")]})
    add("b-reach-a-file", "b", "variant", "a file, not a folder, in reach.visible",
        reach={"visible": [str(one_file)]})
    add("b-reach-with-hash", "b", "variant", "reach with a hash next to visible",
        reach={"visible": [str(roles_folder)], "hash": "0" * 64})
    add("c-folder-as-reference", "c", "variant",
        "a folder where a reference expects a file (hash and size are stand-ins)",
        references=[{
            "name": "builder", "path": str(roles_folder), "hash": sha256_text(""),
            "size": 0, "hash_source": HASH_SOURCE,
        }])
    add("c-files-instead", "c", "change",
        "the change that makes it accepted: name each file (the same as a-all-files)",
        references=refs)
    add("d-wrong-hash", "d", "control", "a reference whose stated hash is not the file's",
        references=[dict(refs[0], hash=sha256_text("not this file"))])
    add("d-wrong-size", "d", "control", "a reference whose stated size is not the file's",
        references=[dict(refs[0], size=refs[0]["size"] + 1)])
    add("e-folder-field", "e", "control",
        "a top-level field naming a folder and a hash of the folder",
        cabinet={"role": "roles/builder", "role_hash": sha256_text("folder")})
    add("e-folder-in-reference", "e", "control",
        "a reference entry with an extra field marking it a folder",
        references=[dict(refs[0], folder=True)])
    add("e-top-level-hash", "e", "control", "a top-level cabinet_hash field",
        cabinet_hash=sha256_text("folder"))
    instruction = {"instruction": INSTRUCTION, "instruction_hash": sha256_text(INSTRUCTION)}
    for kind in ("plain", "build", "judge"):
        changes = dict(instruction, kind=kind, references=refs)
        if kind != "plain":
            changes["statement_location"] = str(statements / f"{kind}.statement")
        add(f"f-{kind}", "f", "variant",
            f"both layers, an instruction and its hash, kind {kind}"
            + ("" if kind == "plain" else ", with a statement location"), **changes)
    add("f-build-no-statement-location", "f", "variant",
        "kind build with no statement location", **dict(instruction, kind="build", references=refs))
    add("f-plain-statement-location", "f", "variant", "kind plain with a statement location",
        **dict(instruction, references=refs, statement_location=str(statements / "x.statement")))
    add("f-instruction-no-hash", "f", "variant", "an instruction with no hash",
        instruction=INSTRUCTION, references=refs)
    add("f-instruction-wrong-hash", "f", "control", "an instruction with the wrong hash",
        instruction=INSTRUCTION, instruction_hash=sha256_text("other"), references=refs)
    add("f-no-instruction", "f", "variant", "both layers and no instruction (kind plain)",
        references=refs)
    for kind in ("build", "judge"):
        add(f"f-{kind}-no-instruction", "f", "variant",
            f"kind {kind} with a statement location and no instruction and no hash",
            kind=kind, references=refs, statement_location=str(statements / f"{kind}.statement"))
    add("g-same-file-two-names", "g", "variant", "one file listed under two names",
        references=[reference("role-a", one_file), reference("role-b", one_file)])
    add("g-two-files-one-name", "g", "variant",
        "two different files listed under one name, each with its own right hash",
        references=[reference("role", one_file), reference("role", other_file)])
    add("g-same-reference-twice", "g", "variant", "one reference listed twice, whole",
        references=[reference("role", one_file), reference("role", one_file)])
    add("g-two-files-one-name-reversed", "g", "variant",
        "the same two files under one name, in the other order",
        references=[reference("role", other_file), reference("role", one_file)])
    add("h-gate-says-yes", "h", "variant",
        "a gates entry running /usr/bin/true (exit 0), both layers as references",
        references=refs, gates=[gate("yes", "/usr/bin/true")])
    add("h-gate-says-no", "h", "variant",
        "a gates entry running /usr/bin/false (exit 1), both layers as references",
        references=refs, gates=[gate("no", "/usr/bin/false")])
    return out


def parse_check_output(text: str) -> dict:
    """Read the answer from the check form's output."""
    answer = {"accepted": False, "reason": None, "text": None, "ran": False, "output": text.strip()}
    for line in text.splitlines():
        if line.startswith("check: no refusal found"):
            answer["accepted"] = True
            answer["ran"] = True
        elif line.startswith("check: refused: "):
            answer["reason"] = line[len("check: refused: "):].strip()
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
    try:
        done = subprocess.run(
            [sys.executable, "-m", "shuttle", "check", str(document_file)],
            cwd=shuttle,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=CHECK_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return {
            "accepted": False, "reason": None, "text": None, "ran": False, "output": "",
            "exit_code": None, "could_not_run": "timed out",
        }
    answer = parse_check_output(done.stdout)
    answer["exit_code"] = done.returncode
    if not answer["ran"]:
        first = answer["output"].splitlines()[0] if answer["output"] else "no output"
        answer["could_not_run"] = first
    return answer


def tidy(text: str, cabinet: Path = CABINET) -> str:
    """Shuttle's words with the folder holding the cabinet written as <cabinet>, so a results
    file names no path of the machine it was made on."""
    return text.replace(str(cabinet.resolve()), "<cabinet>")


def answer_text(row: dict) -> str:
    if row.get("could_not_run") is not None:
        return f"check could not run: {tidy(row['could_not_run'])}"
    if row["accepted"]:
        return "accepted"
    return f"refused: {row['reason']} ({tidy(row['text'] or '')})"


def table(rows: list[dict]) -> str:
    lines = ["| variant | what the document does | answer |", "|---|---|---|"]
    for row in rows:
        label = {"variant": "", "control": " (control)", "change": " (change)"}[row["role"]]
        lines.append(f"| {row['name']}{label} | {row['note']} | {answer_text(row)} |")
    return "\n".join(lines)


NOT_A_RESULT = (
    "NOT A RESULT: at least one check could not run, so this table says nothing "
    "about what Shuttle accepts."
)


def holds_shuttle(folder: Path) -> bool:
    return (folder / "shuttle" / "__main__.py").is_file()


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_cabinet.py <output folder>", file=sys.stderr)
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
    for name in ("records", "documents", "statements"):
        (out / name).mkdir()
    place = out / "place"
    make_place(ROOT / PLACE_ITEM, place)

    rows = []
    for variant in build_variants(CABINET, place, out / "records", out / "statements", shuttle):
        document_file = out / "documents" / f"{variant['name']}.json"
        document_file.write_text(json.dumps(variant["document"], indent=2) + "\n")
        answer = run_check(shuttle, document_file)
        rows.append({
            "name": variant["name"], "group": variant["group"], "role": variant["role"],
            "note": variant["note"], "could_not_run": answer.get("could_not_run"),
            "accepted": answer["accepted"], "reason": answer["reason"], "text": answer["text"],
            "exit_code": answer["exit_code"], "output": answer["output"],
        })

    (out / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    failed = [row for row in rows if row["could_not_run"] is not None]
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
