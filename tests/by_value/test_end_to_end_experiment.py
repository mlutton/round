"""The end-to-end experiment's tests. No Shuttle is needed: a stand-in for Shuttle runs the real
stand-in scripts and keeps the places the way Shuttle does (a closing commit under a freeze
reference), so the flow, the places, the outcome and the linked item are really made."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "experiments/2026-12-03-end-to-end-on-a-stand-in"
sys.path.insert(0, str(FOLDER))
sys.path.insert(0, str(ROOT))

import pick  # noqa: E402
import shuttle_link  # noqa: E402
from treadle.core import ledger as ledger_core  # noqa: E402
from treadle.shell import schema  # noqa: E402

SAMPLE = json.loads((FOLDER / "sample/item.json").read_text())


def freeze(place: Path, request_id: str) -> tuple[str, str]:
    """Make the closing commit the way Shuttle does: every file as it is, parent the opening commit."""
    env = pick._git_env()
    before = pick._git(place, "rev-parse", "HEAD")
    with tempfile.TemporaryDirectory() as folder:
        env["GIT_INDEX_FILE"] = os.path.join(folder, "index")
        run = lambda *a: subprocess.run(["git", *a], cwd=place, env=env, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()
        run("add", "--force", "--all")
        tree = run("write-tree")
        if tree == run("rev-parse", f"{before}^{{tree}}"):
            return before, before
        after = run("commit-tree", tree, "-p", before, "-m", f"closing {request_id}")
        run("update-ref", pick.FREEZE + request_id, after)
    return before, after


class StandInForShuttle:
    """Runs a call's program in its place, with the instruction and a notice on standard input."""

    def __init__(self):
        self.calls = []

    def __call__(self, call: shuttle_link.Call) -> shuttle_link.Result:
        self.calls.append(call)
        if not Path(call.argv[0]).exists():
            return shuttle_link.Result(ending="could_not_start", reason="tool_not_installed")
        text = ""
        if call.instruction is not None:
            text = call.instruction + f"\n\nWrite your statement as one JSON file at this exact path: {call.statement_path}\n"
        done = subprocess.run(call.argv, cwd=call.place, env=ledger_core.git_environment(os.environ, os.devnull), input=text, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        result = shuttle_link.Result(ending="ended_by_itself", exit_code=done.returncode, output_tail=done.stderr + done.stdout)
        result.commit_before, result.commit_after = freeze(call.place, call.request_id)
        result.reference_hashes = {r.name: r.sha256 for r in call.references} or None
        if call.statement_path is not None and call.statement_path.exists():
            result.statement = json.loads(call.statement_path.read_text())
            result.statement_state = "right_shape"
            result.statement_path = call.statement_path
            result.statement_sha256 = hashlib.sha256(call.statement_path.read_bytes()).hexdigest()
        return result


class Case(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name).resolve()
        shutil.copytree(FOLDER / "sample/place", self.root / "item/place")
        self.item = copy.deepcopy(SAMPLE)
        python = sys.executable
        for fact in self.item["starting_facts"]:
            fact["command"][0] = python
        self.item["starting_facts"][1]["command"] = [
            python, "-c", "import os, sys; sys.exit(0 if os.path.isfile('slug.py') else 1)"
        ]
        for step in self.item["steps"]:
            if step["command"]:
                step["command"][0] = python
        for check in self.item["checks"]:
            check["command"][0] = python
        self.item_file = self.root / "item/item.json"

    def write_item(self, item=None):
        self.item_file.write_text(json.dumps(item or self.item))

    def pick(self, steer="pass", launch=None):
        self.write_item()
        out = self.root / "out"
        out.mkdir(exist_ok=True)
        self.launch = launch or StandInForShuttle()
        run = pick.Pick(self.item_file, out, self.launch, steer, "t" * 40, "s" * 40)
        return run.go(), out


class FlowTests(Case):
    def test_pass_runs_everything_in_order_and_ends_with_a_pass(self):
        outcome, out = self.pick("pass")
        self.assertEqual(outcome["ending"], "pass")
        self.assertEqual(
            [(r["phase"], r["by"]) for r in outcome["runs"]],
            [("fact", "command"), ("fact", "command"), ("step", "command"), ("step", "role"),
             ("check", "command"), ("check", "command"), ("judge", "role")],
        )
        self.assertEqual(outcome["judge"]["verdict"], "pass")
        self.assertEqual([c["met"] for c in outcome["checks"]], [True, True])
        self.assertIsNone(outcome["linked_item"])
        self.assertEqual(schema.judge(outcome, pick.OUTCOME_SHAPE), [])
        self.assertEqual(json.loads((out / "outcome.json").read_text()), outcome)

    def test_every_run_has_its_own_place_made_from_the_previous_closing_commit(self):
        outcome, out = self.pick("pass")
        places = [r["observed"]["place"] for r in outcome["runs"]]
        self.assertEqual(len(set(places)), len(places))
        for earlier, later in zip(outcome["runs"], outcome["runs"][1:]):
            self.assertEqual(later["observed"]["place_made_from"], earlier["observed"]["commit_after"])
            self.assertTrue(later["observed"]["continues_previous_run"])
        sources = [r["observed"]["place_source"] for r in outcome["runs"]]
        self.assertIn("refs/shuttle/freeze/slugify-r04 of the previous place", sources)
        self.assertEqual(sources[0], "the item's fixture")
        # no place was reset: each is a clone with the closing commit as its head
        for run in outcome["runs"][1:]:
            place = out / run["observed"]["place"]
            self.assertEqual(pick._git(place, "rev-parse", "HEAD"), run["observed"]["place_made_from"])

    def test_fix_ends_the_pick_and_writes_a_linked_item(self):
        outcome, out = self.pick("fix")
        self.assertEqual(outcome["ending"], "fix")
        self.assertEqual(len(outcome["runs"]), 7)  # no run goes round again
        self.assertEqual([c["met"] for c in outcome["checks"]], [False, True])
        self.assertEqual(outcome["judge"]["verdict"], "fix")
        linked = outcome["linked_item"]
        data = (out / linked["file"]["path"]).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), linked["file"]["sha256"])
        item = json.loads(data)
        self.assertEqual(pick.item_problems(item), [])
        self.assertEqual(item["parent"]["item"], "slugify")
        self.assertEqual(item["parent"]["link"], "fix")
        self.assertEqual(item["sequence"], 2)
        self.assertEqual(item["place"]["carried_from"]["closing_commit"], outcome["runs"][-1]["observed"]["commit_after"])

    def test_the_builder_claims_done_and_the_observation_says_otherwise(self):
        outcome, _ = self.pick("fix")
        builder = outcome["runs"][3]
        self.assertEqual(builder["claimed"]["claim"], "done")
        failed = [r for r in outcome["runs"] if r["phase"] == "check" and r["observed"]["exit_code"] != 0]
        self.assertEqual(len(failed), 1)
        self.assertNotIn("exit_code", builder["claimed"])

    def test_a_pass_verdict_does_not_hide_a_failed_check(self):
        real = StandInForShuttle()

        def launch(call):
            result = real(call)
            if call.purpose == "judge":
                result.statement = dict(result.statement, summary="VERDICT: pass\nlooks fine")
            return result

        outcome, _ = self.pick("fix", launch)
        self.assertEqual(outcome["ending"], "pass")  # the verdict decides the ending
        self.assertEqual([c["met"] for c in outcome["checks"]], [False, True])  # the checks stay as observed
        self.assertIsNone(outcome["linked_item"])

    def test_the_instruction_hash_and_the_cabinet_hashes_are_recorded(self):
        outcome, _ = self.pick("pass")
        for call in self.launch.calls:
            run = next(r for r in outcome["runs"] if r["request_id"] == call.request_id)
            if call.instruction is None:
                self.assertIsNone(run["sent"]["instruction_sha256"])
                continue
            self.assertEqual(run["sent"]["instruction_sha256"], hashlib.sha256(call.instruction.encode()).hexdigest())
            self.assertEqual(
                {r["file"]: r["sha256"] for r in run["sent"]["references"]},
                {r.path.relative_to(pick.CABINET).as_posix(): hashlib.sha256(r.path.read_bytes()).hexdigest() for r in call.references},
            )
            self.assertTrue(run["observed"]["reference_hashes_match"])
        judge = outcome["runs"][-1]
        self.assertEqual(len(judge["sent"]["references"]), 3)
        self.assertEqual(outcome["attempt"]["routing_sha256"], hashlib.sha256((pick.CABINET / "routing.json").read_bytes()).hexdigest())

    def test_the_judge_instruction_holds_the_check_results_and_the_builders_does_not(self):
        self.pick("fix")
        judge_call = self.launch.calls[-1]
        self.assertIn("- run the tests: exit code 1", judge_call.instruction)
        self.assertIn("- no stub is left: exit code 0", judge_call.instruction)
        builder_call = next(c for c in self.launch.calls if c.purpose == "role")
        self.assertNotIn("exit code", builder_call.instruction)
        self.assertFalse(judge_call.changes_to_place)
        self.assertEqual(judge_call.purpose, "judge")

    def test_a_refused_build_is_in_the_outcome_and_no_judge_runs(self):
        outcome, _ = self.pick("cannot-start")
        self.assertEqual(outcome["ending"], "refused")
        self.assertEqual(outcome["stopped_at"], "slugify-r04")
        self.assertIsNone(outcome["judge"])
        self.assertEqual(outcome["checks"], [])
        self.assertEqual(outcome["runs"][-1]["observed"]["ending"], "could_not_start")
        self.assertEqual(len(self.launch.calls), 4)
        self.assertEqual(schema.judge(outcome, pick.OUTCOME_SHAPE), [])

    def test_a_starting_fact_that_is_not_met_ends_the_pick_before_any_step(self):
        self.item["starting_facts"][0]["expect"]["exit_code"] = 0
        outcome, _ = self.pick("pass")
        self.assertEqual(outcome["ending"], "facts_not_met")
        self.assertEqual(len(outcome["runs"]), 1)
        self.assertEqual(outcome["runs"][0]["reading"], {"expected": "exit code 0", "met": False})

    def test_a_step_that_exits_non_zero_stops_the_pick(self):
        self.item["steps"][0]["command"] = [sys.executable, "-c", "raise SystemExit(4)"]
        outcome, _ = self.pick("pass")
        self.assertEqual((outcome["ending"], outcome["stopped_at"]), ("stopped", "slugify-r03"))
        self.assertEqual(len(outcome["runs"]), 3)

    def test_a_record_with_another_version_ends_the_pick_without_a_judge(self):
        def launch(call):
            if call.purpose == "role":
                raise shuttle_link.RecordVersionRefused("record version 11")
            return StandInForShuttle()(call)

        outcome, _ = self.pick("pass", launch)
        self.assertEqual(outcome["ending"], "record_refused")
        self.assertIsNone(outcome["judge"])

    def test_no_record_at_all_is_a_refusal(self):
        outcome, _ = self.pick("pass", lambda call: shuttle_link.Result(ending="no_record", reason_text="x"))
        self.assertEqual((outcome["ending"], outcome["stopped_at"]), ("refused", "slugify-r01"))

    def test_an_item_carried_from_an_outcome_is_not_run(self):
        self.item["place"] = {"fixture": None, "carried_from": {"item": "a", "closing_commit": "a" * 40, "place": "places/r07"}}
        self.write_item()
        with self.assertRaises(pick.Unsupported):
            pick.Pick(self.item_file, self.root / "out", None, "pass", "t", "s")


class VerdictTests(unittest.TestCase):
    def test_the_verdict_is_the_first_line_of_the_summary_and_nothing_else(self):
        def verdict(summary, reasons=()):
            return shuttle_link.judged({"summary": summary, "not_done_as_asked": list(reasons)}, "x")["verdict"]

        self.assertEqual(verdict("VERDICT: pass\nfine"), "pass")
        self.assertEqual(verdict("VERDICT: fix\nbad", ["a"]), "fix")
        self.assertEqual(verdict("verdict: pass"), "none")
        self.assertEqual(verdict("All good.\nVERDICT: pass"), "none")
        self.assertEqual(verdict("VERDICT: pass, mostly"), "none")
        self.assertEqual(shuttle_link.judged(None, "x")["verdict"], "none")
        self.assertEqual(shuttle_link.judged({"summary": 3}, "x")["verdict"], "none")


class ItemShapeTests(unittest.TestCase):
    def test_the_sample_fits(self):
        self.assertEqual(pick.item_problems(SAMPLE), [])

    def problems(self, change):
        item = copy.deepcopy(SAMPLE)
        change(item)
        return pick.item_problems(item)

    def test_what_the_shape_language_cannot_say_is_checked_in_code(self):
        self.assertTrue(self.problems(lambda i: i["steps"][1].update(command=["/bin/true"])))
        self.assertTrue(self.problems(lambda i: i["steps"][0].update(role="builder")))
        self.assertTrue(self.problems(lambda i: i["steps"][1].update(role=None)))
        self.assertTrue(self.problems(lambda i: i["place"].update(fixture=None)))
        self.assertTrue(self.problems(lambda i: i["place"].update(
            carried_from={"item": "a", "closing_commit": "a" * 40, "place": "p"})))

    def test_a_step_must_name_neither_a_vendor_nor_a_model(self):
        self.assertTrue(self.problems(lambda i: i["steps"][1].update(model="x")))
        self.assertTrue(self.problems(lambda i: i["steps"][1].update(by="vendor")))


class LinkTests(unittest.TestCase):
    def record(self, version):
        pair = lambda value: {"state": "value", "value": value}
        return {
            "header": {"record_version": version},
            "receipt": {
                "ending": {"ending": pair("ended_by_itself"), "reason": {"state": "none", "value": None}},
                "execution": {"exit_code": pair(0), "fingerprint_before": pair("a" * 40), "fingerprint_after": pair("b" * 40),
                              "files_added": pair(1), "signal": {"state": "cannot tell", "value": None}},
                "executor": {"statement_state": pair("none")},
            },
        }

    def test_only_version_12_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "r.outcome.json"
            for version in (11, 13, "12", None, True):
                path.write_text(json.dumps(self.record(version)))
                with self.assertRaises(shuttle_link.RecordVersionRefused):
                    shuttle_link.read_record(path)
            path.write_text(json.dumps(self.record(12)))
            result = shuttle_link.read_record(path)
            self.assertEqual((result.ending, result.exit_code, result.commit_after), ("ended_by_itself", 0, "b" * 40))
            self.assertIsNone(result.reason)

    def test_a_version_is_refused_before_any_other_field_is_read(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "r.outcome.json"
            path.write_text(json.dumps({"header": {"record_version": 11}, "receipt": 5}))
            with self.assertRaises(shuttle_link.RecordVersionRefused):
                shuttle_link.read_record(path)

    def call(self, **more):
        base = dict(request_id="a-1", purpose="command", thread="t", round=1, place=Path("/p"), argv=["/bin/x", "y"],
                    time_limit_seconds=5, changes_to_place=False, records=Path("/r"))
        base.update(more)
        return shuttle_link.Call(**base)

    def test_the_documents_for_the_three_purposes(self):
        plain = shuttle_link.build_document(self.call())
        self.assertEqual(plain["kind"], "plain")
        self.assertEqual(plain["changes_to_place"], "not")
        self.assertNotIn("instruction", plain)
        self.assertNotIn("statement_location", plain)
        self.assertEqual(plain["executor"], {"name": "command", "settings": {"command": "/bin/x", "arguments": ["y"]}})
        ref = shuttle_link.Reference("n", Path("/c/f.md"), "0" * 64, 3)
        built = shuttle_link.build_document(self.call(
            purpose="role", changes_to_place=True, instruction="do it", references=(ref,),
            visible=(Path("/s"),), statement_path=Path("/st.json")))
        self.assertEqual(built["kind"], "build")
        self.assertEqual(built["instruction_hash"], hashlib.sha256(b"do it").hexdigest())
        self.assertEqual(built["references"][0]["hash_source"], "caller")
        self.assertEqual(built["reach"], {"visible": ["/s"]})
        self.assertEqual(shuttle_link.build_document(self.call(purpose="judge", instruction="x"))["kind"], "judge")

    def test_a_shuttle_call_that_does_not_return_is_a_run_with_no_record(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as folder:
            call = self.call(records=Path(folder), place=Path(folder))
            with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
                result = shuttle_link.run(call, Path(folder), Path(folder) / "docs")
            self.assertEqual(result.ending, "no_record")

    def test_only_the_link_names_shuttle_fields(self):
        for name in ("pick.py", "run_item.py"):
            text = (FOLDER / name).read_text()
            for word in ("hash_source", "records_location", "fingerprint_", "statement_location", "record_version\"", "not_done_as_asked", "[\"summary\"]"):
                self.assertNotIn(word, text, f"{name} names {word}")


class StandInScriptTests(unittest.TestCase):
    def run_script(self, name, stdin, cwd, *args):
        return subprocess.run([str(FOLDER / "stand_in" / name), *args], input=stdin, text=True, cwd=cwd,
                              env=ledger_core.git_environment(os.environ, os.devnull),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_the_judge_script_reads_exit_codes_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "statement.json"
            text = f"- run the tests: exit code 1\n- other: exit code 0\n\nat this exact path: {target}\n"
            done = self.run_script("judge.py", text, folder)
            self.assertEqual(done.returncode, 0, done.stderr)
            statement = json.loads(target.read_text())
            self.assertTrue(statement["summary"].startswith("VERDICT: fix\n"))
            self.assertEqual(os.listdir(folder), ["statement.json"])

    def test_the_judge_script_with_no_check_results_says_fix(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "s.json"
            self.run_script("judge.py", f"at this exact path: {target}\n", folder)
            self.assertTrue(json.loads(target.read_text())["summary"].startswith("VERDICT: fix"))

    def test_the_builder_script_writes_the_statement_and_a_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "s.json"
            done = self.run_script("builder.py", f"at this exact path: {target}\n", folder, "fix")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("slugify", (Path(folder) / "slug.py").read_text())
            self.assertEqual(json.loads(target.read_text())["claim"], "done")

    def test_a_script_with_no_statement_path_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_script("builder.py", "nothing\n", folder, "pass").returncode, 3)
            self.assertEqual(self.run_script("judge.py", "nothing\n", folder).returncode, 3)


class PlaceTests(unittest.TestCase):
    def test_a_next_place_must_be_the_closing_commit_named(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first = root / "a"
            base = pick.first_place(FOLDER / "sample/place", first)
            self.assertEqual(base, pick.first_place(FOLDER / "sample/place", root / "same"))  # the same files, the same commit
            (first / "new.txt").write_text("x")
            _, after = freeze(first, "q-1")
            made = pick.next_place(first, pick.FREEZE + "q-1", after, root / "b")
            self.assertEqual(made, after)
            with self.assertRaises(ValueError):
                pick.next_place(first, pick.FREEZE + "q-1", "f" * 40, root / "c")
            with self.assertRaises(FileExistsError):
                pick.next_place(first, pick.FREEZE + "q-1", after, root / "b")


if __name__ == "__main__":
    unittest.main()
