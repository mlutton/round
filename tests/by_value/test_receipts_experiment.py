import copy
import getpass
import importlib.util
import json
import re
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "experiments/2026-12-02-receipts"
sys.path.insert(0, str(FOLDER))
sys.path.insert(0, str(ROOT))

import mapping  # noqa: E402

spec = importlib.util.spec_from_file_location("run_receipts", FOLDER / "run_receipts.py")
run_receipts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_receipts)

OUTCOME = json.loads((ROOT / "treadle/data/outcome.json").read_text())


def pair(state, value=None):
    return {"state": state, "value": value}


RECORD = {
    "header": {"request_id": "a-1"},
    "receipt": {
        "ending": {"ending": pair("value", "ended_by_itself"), "reason": pair("none")},
        "execution": {
            "exit_code": pair("value", 0),
            "signal": pair("cannot tell"),
            "bad": "not a pair",
            "started_at": pair("value", "2026-01-01T00:00:00.000+00:00"),
            "ended_at": pair("value", "2026-01-01T00:00:01.500+00:00"),
        },
    },
}


class MappingTests(unittest.TestCase):
    def test_every_outcome_field_is_in_the_mapping(self):
        self.assertEqual(mapping.missing_from_map(OUTCOME), [])
        self.assertEqual(mapping.not_in_schema(OUTCOME), [])

    def test_a_missing_field_is_found(self):
        changed = copy.deepcopy(OUTCOME)
        changed["fields"].append({"name": "extra", "kind": "text", "about": "x"})
        attempt = next(f for f in changed["fields"] if f["name"] == "attempt")
        attempt["fields"].append({"name": "later", "kind": "text", "about": "x"})
        self.assertEqual(mapping.missing_from_map(changed), ["attempt.later", "extra"])

    def test_a_field_gone_from_the_schema_is_found(self):
        changed = copy.deepcopy(OUTCOME)
        changed["fields"] = [f for f in changed["fields"] if f["name"] != "judged"]
        self.assertEqual(
            mapping.not_in_schema(changed), ["judged.by", "judged.result", "judged.reasons"]
        )

    def test_paths_expand_objects_lists_and_refs(self):
        paths = mapping.outcome_paths(OUTCOME)
        self.assertIn("observed.runs[].request_record.sha256", paths)
        self.assertIn("observed.check.reasons[].code", paths)
        self.assertIn("observed.shuttle_fields.read", paths)
        self.assertNotIn("observed", paths)

    def test_sources_are_receipt_shaped(self):
        for path, (source, how, _) in mapping.OUTCOME_MAP.items():
            self.assertIn(how, ("direct", "derived", "none"), path)
            self.assertEqual(how == "none", source == [], path)

    def test_receipt_field_to_outcome_places(self):
        self.assertEqual(
            mapping.outcome_places("execution.exit_code"), ["observed.runs[].exit_code"]
        )
        self.assertEqual(mapping.outcome_places("execution.host"), [])


class ReadingTests(unittest.TestCase):
    def test_flatten_keeps_state_and_value(self):
        fields = {f["path"]: f for f in run_receipts.flatten_receipt(RECORD)}
        self.assertEqual(fields["ending.ending"]["value"], "ended_by_itself")
        self.assertEqual(fields["execution.signal"]["state"], "cannot tell")
        self.assertIsNone(fields["execution.signal"]["value"])
        self.assertEqual(fields["execution.bad"]["state"], "malformed")

    def test_flatten_without_a_receipt(self):
        self.assertEqual(run_receipts.flatten_receipt({"header": {}}), [])

    def test_get_and_seconds(self):
        fields = run_receipts.flatten_receipt(RECORD)
        self.assertEqual(run_receipts.get(fields, "execution.exit_code"), ("value", 0))
        self.assertEqual(run_receipts.get(fields, "execution.nothing"), (None, None))
        self.assertEqual(
            run_receipts.seconds_between(
                run_receipts.get(fields, "execution.started_at")[1],
                run_receipts.get(fields, "execution.ended_at")[1],
            ),
            1.5,
        )
        self.assertIsNone(run_receipts.seconds_between(None, "x"))

    def test_read_records(self):
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            (folder / "a-1.outcome.json").write_text(json.dumps(RECORD))
            (folder / "a-1.request.json").write_text("{not json")
            found = run_receipts.read_records(folder, "a-1")
            self.assertEqual(found["outcome"], RECORD)
            self.assertIsNone(found["request"])
            self.assertEqual(found["problems"], ["a-1.request.json: JSONDecodeError"])

    def test_classify(self):
        refused = {"receipt": {"ending": {"ending": pair("value", "could_not_start"),
                                          "reason": pair("value", "place_missing")}}}
        launch = {"receipt": {"ending": {"ending": pair("value", "could_not_start"),
                                         "reason": pair("value", "launch_failed")}}}
        none = {"request": None, "problems": []}
        c = run_receipts.classify
        self.assertEqual(c({"stderr": ""}, dict(none, outcome=RECORD)), "ran")
        self.assertEqual(c({"stderr": ""}, dict(none, outcome=refused)), "refused")
        self.assertEqual(c({"stderr": ""}, dict(none, outcome=launch)), "could_not_start_here")
        self.assertEqual(c({"stderr": "id 'x' was already used"}, dict(none, outcome=None)),
                         "refused_no_record")
        self.assertEqual(c({"stderr": "boom"}, dict(none, outcome=None)), "could_not_start_here")

    def test_every_machine_reason_is_not_a_result_and_the_others_are_refusals(self):
        in_shuttle = {"launch_failed", "program_not_started", "program_not_visible",
                      "tool_not_installed", "no_login", "memory_cap_unavailable",
                      "freeze_failed", "execution_error"}
        self.assertEqual(set(run_receipts.MACHINE_REASONS), in_shuttle)
        for reason in run_receipts.MACHINE_REASONS:
            record = {"receipt": {"ending": {"ending": pair("value", "could_not_start"),
                                             "reason": pair("value", reason)}}}
            self.assertEqual(
                run_receipts.classify({"stderr": ""}, {"outcome": record, "request": None, "problems": []}),
                "could_not_start_here", reason)
        for reason in ("place_has_uncommitted_changes", "request_id_used", "place_missing"):
            record = {"receipt": {"ending": {"ending": pair("value", "could_not_start"),
                                             "reason": pair("value", reason)}}}
            self.assertEqual(
                run_receipts.classify({"stderr": ""}, {"outcome": record, "request": None, "problems": []}),
                "refused", reason)


class ScrubTests(unittest.TestCase):
    def test_values_are_scrubbed_and_states_without_value_are_none(self):
        scrub = run_receipts.Scrubber([("/some/place", "<place>")])
        self.assertEqual(scrub.value("x.y", "none", None), None)
        for state in ("cannot tell", "not built", "unheard of"):
            self.assertIsNone(scrub.value("x.y", state, "would leak /some/place"), state)
        self.assertEqual(scrub.value("execution.host", "value", "box"), "<withheld: host name>")
        self.assertEqual(
            scrub.value("a.b", "value", {"kept_at": "/some/place/f", "hash": "h"}),
            {"kept_at": "<withheld: path>", "hash": "h"},
        )
        self.assertEqual(scrub.value("a.c", "value", "in /some/place now"), "in <place> now")
        self.assertEqual(scrub.leaks("see /" + "tmp/x"), ["/" + "tmp"])
        self.assertEqual(scrub.leaks("clean"), [])


class CommittedResultsTests(unittest.TestCase):
    def test_committed_mapping_covers_the_outcome(self):
        data = json.loads((FOLDER / "mapping.json").read_text())
        listed = [e["outcome_field"] for e in data["outcome_to_receipt"]]
        self.assertEqual(listed, mapping.outcome_paths(OUTCOME))

    def test_committed_results_hold_no_machine_detail(self):
        for name in ("results.md", "results.json", "mapping.json"):
            text = (FOLDER / name).read_text()
            self.assertNotIn("/home", text, name)
            self.assertNotIn("/tmp", text, name)
            for word in (socket.gethostname(), getpass.getuser()):
                if word:
                    self.assertNotIn(word, text, name)


class AdoptTests(unittest.TestCase):
    def test_a_commit_that_is_not_a_full_hex_id_is_refused_before_git_runs(self):
        for bad in (None, "", "HEAD", "abc123", "A" * 40, "--hard", "a" * 39, "a" * 40 + "\n", "main -- x", 5):
            with mock.patch.object(run_receipts.subprocess, "run") as run:
                with self.assertRaises(ValueError, msg=repr(bad)):
                    run_receipts.adopt_closing_commit(Path("/nowhere"), bad)
                run.assert_not_called()

    def test_a_full_id_is_given_to_a_mixed_reset_with_the_separator_after_it(self):
        with mock.patch.object(run_receipts.subprocess, "run") as run:
            run_receipts.adopt_closing_commit(Path("/nowhere"), "a" * 40)
        command = run.call_args.args[0]
        self.assertEqual(command[-3:], ["--mixed", "a" * 40, "--"])


def refused_record(request_id):
    return {"header": {"request_id": request_id}, "receipt": {
        "ending": {"ending": pair("value", "could_not_start"),
                   "reason": pair("value", "place_has_uncommitted_changes"),
                   "reason_text": pair("value", "changed")},
        "execution": {"exit_code": pair("none")}}}


def ran_record(request_id, exit_code, before, after):
    return {"header": {"request_id": request_id}, "receipt": {
        "ending": {"ending": pair("value", "ended_by_itself"), "reason": pair("none")},
        "execution": {"exit_code": pair("value", exit_code),
                      "fingerprint_before": pair("value", before),
                      "fingerprint_after": pair("value", after),
                      "started_at": pair("value", "2026-01-01T00:00:00.000+00:00"),
                      "ended_at": pair("value", "2026-01-01T00:00:01.000+00:00")}}}


class RunSampleTests(unittest.TestCase):
    """run_sample with Shuttle stubbed: refused for changes, refused for a used id, then accepted."""

    def test_the_retries_the_reset_and_the_new_id(self):
        opening, closing = "b" * 40, "c" * 40
        seen = []

        def shuttle(_checkout, document_file, _env):
            document = json.loads(Path(document_file).read_text())
            request_id = document["request_id"]
            records = Path(document["records_location"])
            seen.append(request_id)
            used = (records / f"{request_id}.outcome.json").exists()
            if used:
                return {"exit": 1, "stdout": "", "stderr": f"shuttle: request id '{request_id}' was already used\n"}
            name = re.search(r"(fact|step|check)-\d", request_id).group(0)
            step_ran = any(i.endswith("step-1") for i in seen)
            if name == "fact-1":
                record, code = ran_record(request_id, 0, opening, opening), 0
            elif name == "fact-2":
                record, code = ran_record(request_id, 1, opening, opening), 2
            elif name == "step-1":
                record, code = ran_record(request_id, 0, opening, closing), 0
            elif not reset_calls:  # the first check, before the reset
                record, code = refused_record(request_id), 2
            else:
                record, code = ran_record(request_id, 0, closing, closing), 0
            self.assertTrue(step_ran or name != "check-1")
            (records / f"{request_id}.request.json").write_text(json.dumps({"input": "x"}))
            (records / f"{request_id}.outcome.json").write_text(json.dumps(record))
            return {"exit": code, "stdout": "", "stderr": ""}

        reset_calls = []
        reads = {"place_clean_after": True}

        def adopt(place, commit, opening_commit):
            reset_calls.append((commit, opening_commit))
            return reads

        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch)
            (out / "documents").mkdir()
            (out / "records").mkdir()
            with mock.patch.object(run_receipts, "run_shuttle", shuttle), \
                    mock.patch.object(run_receipts, "adopt_reads", adopt), \
                    mock.patch.object(run_receipts, "place_reads", lambda *a: {"freeze_references": 1}):
                result = run_receipts.run_sample(
                    "clean", "samples/clean/item.json", Path("/nowhere"), out, {},
                    lambda place, records: run_receipts.Scrubber([]))
        tries = [(r["document"], r["attempt"], r["kind"]) for r in result["rows"]]
        self.assertEqual(tries, [
            ("fact-1", 1, "ran"), ("fact-2", 1, "ran"), ("step-1", 1, "ran"),
            ("check-1", 1, "refused"), ("check-1", 2, "refused_no_record"), ("check-1", 3, "ran")])
        self.assertEqual(reset_calls, [(closing, opening)])
        ids = [r["request_id"] for r in result["rows"] if r["document"] == "check-1"]
        self.assertEqual(ids[0], ids[1])
        self.assertEqual(ids[2], ids[0] + "-again")
        again = result["rows"][4]
        self.assertFalse(again["record_written"])
        self.assertEqual((again["records_for_the_id_before"], again["records_for_the_id_after"]), (2, 2))
        self.assertTrue(result["rows"][3]["record_written"])
        self.assertEqual(result["rows"][2]["place_reads_after_the_run"], {"freeze_references": 1})
        self.assertIsNone(result["stop"])
        self.assertIn("step-2", result["not_run"])


class ControlAndPlaceTests(unittest.TestCase):
    def test_a_failed_fact_gets_one_control_with_changes_allowed(self):
        sent = []

        def shuttle(_checkout, document_file, _env):
            document = json.loads(Path(document_file).read_text())
            records = Path(document["records_location"])
            request_id = document["request_id"]
            sent.append((request_id, document["changes_to_place"]))
            code = 0 if request_id.endswith("fact-1") else 1
            record = ran_record(request_id, code, "b" * 40, "b" * 40)
            (records / f"{request_id}.request.json").write_text(json.dumps({"input": "x"}))
            (records / f"{request_id}.outcome.json").write_text(json.dumps(record))
            return {"exit": 2 if code else 0, "stdout": "", "stderr": ""}

        with tempfile.TemporaryDirectory() as scratch:
            out = Path(scratch)
            (out / "documents").mkdir()
            (out / "records").mkdir()
            with mock.patch.object(run_receipts, "run_shuttle", shuttle):
                result = run_receipts.run_sample(
                    "wrong-premise-a", "samples/wrong-premise/item-a.json", Path("/nowhere"), out, {},
                    lambda place, records: run_receipts.Scrubber([]))
        self.assertEqual([r["role"] for r in result["rows"]], ["fact", "fact", "control"])
        self.assertEqual(sent[-1][0], "depot-route-a-fact-2-control")
        self.assertEqual([c for _, c in sent], ["not", "not", "allowed"])
        self.assertTrue(result["rows"][2]["same_executor_exit_as_the_fact_run"])
        self.assertIn("exited 1", result["stop"])

    def test_the_place_is_read_from_git_around_a_reset(self):
        with tempfile.TemporaryDirectory() as scratch:
            place = Path(scratch) / "place"
            opening = run_receipts.make_place(ROOT / "samples/clean/item.json", place)
            (place / "new.txt").write_text("x")
            env = run_receipts.git_env()
            def git(*a):
                return run_receipts.subprocess.run(["git", *a], cwd=place, env=env, check=True,
                                                   stdout=run_receipts.subprocess.PIPE, text=True).stdout.strip()
            git("add", "--all")
            git("commit", "--quiet", "-m", "closing")
            closing = git("rev-parse", "HEAD")
            git("update-ref", "refs/shuttle/freeze/r1", closing)
            git("reset", "--quiet", "--mixed", opening)
            self.assertEqual(run_receipts.place_reads(place, closing, opening), {
                "freeze_references": 1, "a_freeze_reference_is_the_closing_commit": True,
                "branch_head_is_the_closing_commit": False,
                "closing_commit_parent_is_the_opening_commit": True})
            reads = run_receipts.adopt_reads(place, closing, opening)
            self.assertEqual(reads, {
                "branch_head_was_the_opening_commit": True,
                "branch_head_is_the_closing_commit_after": True,
                "closing_commit_parent_is_the_opening_commit": True,
                "same_branch_after": True,
                "working_files_unchanged_by_the_reset": True,
                "place_clean_after": True})


if __name__ == "__main__":
    unittest.main()
