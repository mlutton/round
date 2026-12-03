import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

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
        changed["fields"][3]["fields"].append({"name": "later", "kind": "text", "about": "x"})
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


class ScrubTests(unittest.TestCase):
    def test_values_are_scrubbed_and_states_without_value_are_none(self):
        scrub = run_receipts.Scrubber([("/some/place", "<place>")])
        self.assertEqual(scrub.value("x.y", "none", None), None)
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


if __name__ == "__main__":
    unittest.main()
