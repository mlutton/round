"""One pick: take one item from its starting facts to an outcome, with no vendor model.

In order: the starting facts (command runs), each step (a command, or a role's work), the item's
checks (command runs by Treadle), then the judge, which Treadle always runs. Every run has its
own fresh place, made from the closing commit the previous run left in the previous run's own
repository; no place is reused or reset. A fix verdict ends the pick: the outcome is written, and
so is a new item linked to this one with the link `fix`.

This module holds no Shuttle field name: it talks to Shuttle only through `shuttle_link`.
"""

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

import shuttle_link  # noqa: E402
from treadle.shell import schema  # noqa: E402

CABINET = HERE / "cabinet"
STAND_IN = HERE / "stand_in"
ITEM_SHAPE = json.loads((HERE / "item_shape.json").read_text(encoding="utf-8"))
OUTCOME_SHAPE = json.loads((HERE / "outcome_shape.json").read_text(encoding="utf-8"))

FACT_TIME_LIMIT_SECONDS = 60
CHECK_TIME_LIMIT_SECONDS = 120
STEERS = ("pass", "fix", "cannot-start")
FREEZE = "refs/shuttle/freeze/"


class Unsupported(Exception):
    """The item asks for something this prototype does not do."""


# ---- items ----


def item_problems(item: object) -> list[str]:
    """Every problem of an item: its shape, then what the shape language cannot say."""
    problems = schema.judge(item, ITEM_SHAPE)
    if problems:
        return problems
    for number, step in enumerate(item["steps"]):
        where = f"steps[{number}]"
        if step["by"] == "command" and (step["command"] is None or step["role"] is not None):
            problems.append(f"{where}: by command needs a command and no role")
        if step["by"] == "role" and step["command"] is not None:
            problems.append(f"{where}: by role needs no command")
    place = item["place"]
    if (place["fixture"] is None) == (place["carried_from"] is None):
        problems.append("place: give exactly one of fixture and carried_from")
    return problems


def load_item(item_file: Path) -> tuple[dict, str]:
    data = item_file.read_bytes()
    item, problem = schema.load_document(data)
    problems = [problem] if problem else item_problems(item)
    if problems:
        raise ValueError("; ".join(problems))
    return item, shuttle_link.sha256_text(data.decode("utf-8"))


# ---- places ----


def _git_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ATTR_NOSYSTEM="1",
        GIT_AUTHOR_NAME="treadle",
        GIT_AUTHOR_EMAIL="treadle@invalid",
        GIT_AUTHOR_DATE="2000-01-01T00:00:00Z",
        GIT_COMMITTER_NAME="treadle",
        GIT_COMMITTER_EMAIL="treadle@invalid",
        GIT_COMMITTER_DATE="2000-01-01T00:00:00Z",
    )
    return env


def _git(folder: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=folder,
        env=_git_env(),
        check=True,
        stdout=subprocess.PIPE,
        text=True,
    ).stdout.strip()


def first_place(fixture: Path, folder: Path) -> str:
    """Copy the fixture into a new folder, make it a one-commit repository, return the commit.

    treadle.shell.place.make_place_from_item does the same but reads an item/0 file; this item's shape differs.
    """
    if os.path.lexists(folder):
        raise FileExistsError(f"place already exists: {folder}")
    folder.mkdir(parents=True)
    shutil.copytree(fixture, folder, symlinks=True, dirs_exist_ok=True)
    _git(folder, "init", "--quiet", "--template=", "--object-format=sha1", "--initial-branch=main")
    _git(folder, "-c", "core.fileMode=true", "add", "--force", "--all")
    _git(folder, "commit", "--quiet", "--allow-empty", "-m", "base")
    return _git(folder, "rev-parse", "HEAD")


def next_place(previous: Path, ref: str, closing: str, folder: Path) -> str:
    """A new place made from `ref` in the previous place's repository; no reset, no reuse.

    `ref` is the freeze reference Shuttle left for the previous request. The fetched commit must be
    the closing commit the record named.
    """
    if os.path.lexists(folder):
        raise FileExistsError(f"place already exists: {folder}")
    folder.mkdir(parents=True)
    _git(folder, "init", "--quiet", "--template=", "--object-format=sha1", "--initial-branch=main")
    _git(folder, "fetch", "--quiet", str(previous), ref)
    _git(folder, "checkout", "--quiet", "-B", "main", "FETCH_HEAD")
    head = _git(folder, "rev-parse", "HEAD")
    if head != closing:
        raise ValueError(f"the place made from {ref} is at {head}, not the closing commit {closing}")
    return head


# ---- the cabinet ----


def load_routing() -> dict:
    return json.loads((CABINET / "routing.json").read_text(encoding="utf-8"))


def cabinet_files(role: str, model: str) -> list[Path]:
    """The role's and the model's files, in a fixed order."""
    found = []
    for folder in (CABINET / "roles" / role, CABINET / "models" / model):
        if not folder.is_dir():
            raise ValueError(f"the cabinet has no folder {folder.relative_to(CABINET)}")
        found += sorted(p for p in folder.rglob("*") if p.is_file())
    return found


def references_for(role: str, model: str) -> tuple[shuttle_link.Reference, ...]:
    refs = []
    for path in cabinet_files(role, model):
        name = path.relative_to(CABINET).with_suffix("").as_posix().replace("/", "-")
        refs.append(shuttle_link.make_reference(name, path))
    return tuple(refs)


def route(role: str, routing: dict, steer: str) -> tuple[dict, list[str]]:
    """The routing entry for a role and its argv with the placeholders filled in."""
    entry = routing["roles"].get(role)
    if entry is None:
        raise ValueError(f"the routing file has no role {role!r}")
    fill = {"{stand_in}": str(STAND_IN), "{steer}": steer}

    def filled(text: str) -> str:
        for key, value in fill.items():
            text = text.replace(key, value)
        return text

    argv = [filled(entry["program"]), *(filled(a) for a in entry["arguments"])]
    if steer == "cannot-start" and role == "builder":
        argv[0] += ".missing"  # a program that is not there: Shuttle cannot start the run
    return entry, argv


# ---- instructions ----


def _cases(item: dict) -> list[str]:
    return [
        f"- {c['name']}: given {c['given']} When {c['when']} Then {c['then']} (test: {c['test']})"
        for c in item["cases"]
    ]


def _outside(item: dict) -> list[str]:
    return [
        f"- {o['what']}" + (f" (in {o['repository']})" if o["repository"] else "")
        for o in item["outside"]
    ] or ["- nothing is named"]


def builder_instruction(item: dict) -> str:
    lines = [
        "Task: change the code in this folder.",
        "",
        f"Ask: {item['ask']}",
        "",
        "Done means:",
        *_cases(item),
        "",
        "Outside your work:",
        *_outside(item),
        "",
        "The role file and the model file are provided as references. Read them first.",
    ]
    return "\n".join(lines) + "\n"


def judge_instruction(item: dict, checks: list[dict]) -> str:
    lines = [
        "Task: judge whether the work in this folder meets the ask. Change nothing.",
        "",
        f"Ask: {item['ask']}",
        "",
        "The work is done when:",
        *_cases(item),
        "",
        "Outside the work:",
        *_outside(item),
        "",
        "The caller ran these checks in this folder after the work. They are observed facts, not claims:",
    ]
    for check in checks:
        lines.append(f"- {check['name']}: exit code {check['exit_code']}")
        for line in check["output_tail"].strip().splitlines()[-8:]:
            lines.append(f"    | {line}")
    lines += [
        "",
        *shuttle_link.VERDICT_ASK,
        "",
        "The role file and the model file are provided as references. Read them first.",
    ]
    return "\n".join(lines) + "\n"


# ---- the pick ----


def _relative(path: Path | None, out: Path) -> str | None:
    return None if path is None else str(path.resolve().relative_to(out.resolve()))


def _file(path: Path | None, sha256: str | None, out: Path) -> dict | None:
    if path is None or sha256 is None:
        return None
    return {"path": _relative(path, out), "sha256": sha256}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Pick:
    """The state of one pick."""

    def __init__(self, item_file, out, launch, steer, treadle_commit, shuttle_commit, now=_now):
        if steer not in STEERS:
            raise ValueError(f"steer must be one of {STEERS}")
        self.item_file, self.out, self.launch, self.steer = Path(item_file).resolve(), Path(out).resolve(), launch, steer
        self.item, self.item_sha = load_item(self.item_file)
        if self.item["place"]["fixture"] is None:
            raise Unsupported("an item carried from an earlier outcome is not run by this prototype")
        self.routing = load_routing()
        self.routing_sha = shuttle_link.sha256_file(CABINET / "routing.json")
        self.commits = (treadle_commit, shuttle_commit)
        self.now = now
        self.runs: list[dict] = []
        self.previous: dict | None = None  # {place, request_id, result}
        self.ending: str | None = None
        self.stopped_at: str | None = None

    # -- one run --

    def _place(self, number: int) -> tuple[Path, str, str]:
        folder = self.out / "places" / f"r{number:02d}"
        if self.previous is None:
            fixture = (self.item_file.parent / self.item["place"]["fixture"]).resolve()
            return folder, first_place(fixture, folder), "the item's fixture"
        before, after = self.previous["result"].commit_before, self.previous["result"].commit_after
        ref = FREEZE + self.previous["request_id"] if after != before else "HEAD"
        source = f"{ref} of the previous place" if ref != "HEAD" else "the head of the previous place"
        return folder, next_place(self.previous["place"], ref, after, folder), source

    def run(self, phase, name, argv, limit, changes, *, role=None, instruction=None, references=(), routed=None):
        number = len(self.runs) + 1
        request_id = f"{self.item['id']}-r{number:02d}"
        place, made_from, source = self._place(number)
        records = self.out / "records"
        call = shuttle_link.Call(
            request_id=request_id,
            purpose="judge" if phase == "judge" else ("role" if role else "command"),
            thread=self.item["request"],
            round=self.item["sequence"],
            place=place,
            argv=argv,
            time_limit_seconds=limit,
            changes_to_place=changes,
            records=records,
            instruction=instruction,
            references=tuple(references),
            visible=(STAND_IN,) if role else (),
            statement_path=(self.out / "statements" / f"{request_id}.json") if instruction else None,
        )
        records.mkdir(exist_ok=True)
        if call.statement_path:
            call.statement_path.parent.mkdir(exist_ok=True)
        try:
            result = self.launch(call)
        except shuttle_link.RecordVersionRefused as error:
            result = shuttle_link.Result(ending="record_refused", reason_text=str(error))
        previous_after = self.previous["result"].commit_after if self.previous else None
        entry = {
            "name": name,
            "phase": phase,
            "by": "role" if role else "command",
            "role": role,
            "request_id": request_id,
            "sent": {
                "instruction_sha256": shuttle_link.sha256_text(instruction) if instruction is not None else None,
                "references": [
                    {
                        "name": r.name,
                        "file": r.path.relative_to(CABINET).as_posix(),
                        "sha256": r.sha256,
                        "size": r.size,
                    }
                    for r in references
                ],
                "routed_to": routed,
            },
            "observed": {
                "place": _relative(place, self.out),
                "place_made_from": made_from,
                "place_source": source,
                "ending": result.ending,
                "reason": result.reason,
                "reason_text": result.reason_text,
                "exit_code": result.exit_code,
                "commit_before": result.commit_before,
                "commit_after": result.commit_after,
                "continues_previous_run": (
                    None if previous_after is None or result.commit_before is None
                    else result.commit_before == previous_after
                ),
                "reference_hashes_match": (
                    {r.name: r.sha256 for r in references} == result.reference_hashes if references else None
                ),
                "files_added": result.files_added,
                "files_changed": result.files_changed,
                "files_deleted": result.files_deleted,
                "record": _file(result.record_path, result.record_sha256, self.out),
                "statement_state": result.statement_state,
                "statement_file": _file(result.statement_path, result.statement_sha256, self.out),
                "standard_output": _file(result.standard_output_path, result.standard_output_sha256, self.out),
                "standard_error": _file(result.standard_error_path, result.standard_error_sha256, self.out),
            },
            "claimed": result.statement,
            "reading": None,
        }
        self.runs.append(entry)
        self.previous = {"place": place, "request_id": request_id, "result": result}
        return entry, result

    def _ran_to_its_end(self, entry, result) -> bool:
        """False, and the pick's ending set, when the run did not end by itself."""
        if result.ending == "record_refused":
            self._stop("record_refused", entry)
        elif result.ending in ("could_not_start", "no_record"):
            self._stop("refused", entry)
        elif result.ending != "ended_by_itself":
            self._stop("stopped", entry)
        else:
            return True
        return False

    def _stop(self, ending, entry):
        self.ending, self.stopped_at = ending, entry["request_id"]

    # -- the parts --

    def facts(self) -> bool:
        for fact in self.item["starting_facts"]:
            entry, result = self.run("fact", fact["name"], fact["command"], FACT_TIME_LIMIT_SECONDS, False)
            if not self._ran_to_its_end(entry, result):
                return False
            want = fact["expect"]
            met = result.exit_code == want["exit_code"]
            expected = f"exit code {want['exit_code']}"
            if want["stdout"] is not None:
                expected += " and the given standard output"
                met = met and _read(result.standard_output_path) == want["stdout"]
            entry["reading"] = {"expected": expected, "met": met}
            if not met:
                self._stop("facts_not_met", entry)
                return False
        return True

    def steps(self) -> bool:
        for step in self.item["steps"]:
            limit = step["time_limit_seconds"]
            if step["by"] == "command":
                entry, result = self.run("step", step["name"], step["command"], limit, True)
            else:
                role = step["role"]
                spec, argv = route(role, self.routing, self.steer)
                entry, result = self.run(
                    "step", step["name"], argv, limit, True,
                    role=role,
                    instruction=builder_instruction(self.item),
                    references=references_for(role, spec["model"]),
                    routed={k: spec[k] for k in ("vendor", "model", "effort")},
                )
            if not self._ran_to_its_end(entry, result):
                return False
            if result.exit_code != 0:
                self._stop("stopped", entry)
                return False
        return True

    def checks(self) -> list[dict] | None:
        done = []
        for check in self.item["checks"]:
            entry, result = self.run("check", check["name"], check["command"], CHECK_TIME_LIMIT_SECONDS, False)
            if not self._ran_to_its_end(entry, result):
                return None
            met = result.exit_code == 0
            entry["reading"] = {"expected": "exit code 0", "met": met}
            done.append(
                {"name": check["name"], "request_id": entry["request_id"], "exit_code": result.exit_code,
                 "met": met, "output_tail": result.output_tail}
            )
        return done

    def judge(self, checks: list[dict]) -> dict | None:
        spec, argv = route("judge", self.routing, self.steer)
        entry, result = self.run(
            "judge", "judge", argv, spec["time_limit_seconds"], False,
            role="judge",
            instruction=judge_instruction(self.item, checks),
            references=references_for("judge", spec["model"]),
            routed={k: spec[k] for k in ("vendor", "model", "effort")},
        )
        if not self._ran_to_its_end(entry, result):
            return None
        if result.exit_code != 0:
            self._stop("stopped", entry)
            return None
        return shuttle_link.judged(entry["claimed"], entry["request_id"])

    # -- the end --

    def go(self) -> dict:
        started = self.now()
        checks, judge, linked = [], None, None
        if self.facts() and self.steps():
            done = self.checks()
            if done is not None:
                checks = done
                judge = self.judge(done)
                if judge is not None:
                    self.ending = {"pass": "pass", "fix": "fix", "none": "no_verdict"}[judge["verdict"]]
        if self.ending == "fix":
            linked = self.write_fix_item(judge)
        outcome = {
            "schema": "outcome/e2e-0",
            "item_id": self.item["id"],
            "item_sha256": self.item_sha,
            "ending": self.ending,
            "stopped_at": self.stopped_at,
            "attempt": {
                "started": started,
                "ended": self.now(),
                "treadle_commit": self.commits[0],
                "shuttle_commit": self.commits[1],
                "record_version_accepted": shuttle_link.ACCEPTED_RECORD_VERSION,
                "routing_sha256": self.routing_sha,
            },
            "runs": self.runs,
            "checks": [{k: c[k] for k in ("name", "request_id", "exit_code", "met")} for c in checks],
            "judge": judge,
            "linked_item": linked,
        }
        problems = schema.judge(outcome, OUTCOME_SHAPE)
        if problems:
            raise AssertionError("the outcome does not fit its shape: " + "; ".join(problems))
        (self.out / "outcome.json").write_text(json.dumps(outcome, indent=2) + "\n", encoding="utf-8")
        return outcome

    def write_fix_item(self, judge: dict) -> dict:
        item = self.item
        last = self.previous["result"].commit_after
        new_id = f"{item['id']}-fix"[:40]
        reasons = judge["reasons"]
        new = {
            "schema": item["schema"],
            "id": new_id,
            "request": item["request"],
            "sequence": item["sequence"] + 1,
            "parent": {
                "item": item["id"],
                "link": "fix",
                "reason": "The judge's verdict was fix; its reasons are the judge's claim, in the outcome.",
            },
            "ask": item["ask"]
            + "\n\nAn earlier attempt did not meet the ask. The judge said:\n"
            + "\n".join(f"- {r}" for r in reasons),
            "place": {
                "fixture": None,
                "carried_from": {
                    "item": item["id"],
                    "closing_commit": last,
                    "place": _relative(self.previous["place"], self.out),
                },
            },
            "starting_facts": [],
            "steps": [s for s in item["steps"] if s["by"] == "role"],
            "cases": item["cases"],
            "checks": item["checks"],
            "outside": item["outside"],
            "additional_context": "",
        }
        # The new item names the place the work stands in, not the outcome: the outcome holds this
        # item's hash, so this item cannot also hold the outcome's.
        problems = item_problems(new)
        if problems:
            raise AssertionError("the linked item does not fit its shape: " + "; ".join(problems))
        file = self.out / f"{new_id}.json"
        data = json.dumps(new, indent=2) + "\n"
        file.write_text(data, encoding="utf-8")
        return {"id": new_id, "link": "fix", "file": {"path": file.name, "sha256": shuttle_link.sha256_text(data)}}


def _read(path: Path | None) -> str | None:
    try:
        return path.read_text(encoding="utf-8") if path else None
    except OSError:
        return None
