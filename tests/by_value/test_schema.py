"""The parser judged by value: documents in, problems out, as tables."""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from treadle import schema

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "tests" / "data"
ITEM = json.loads((DATA / "item-minimal.json").read_text())
OUTCOME = json.loads((DATA / "outcome-minimal.json").read_text())

FACT = {"name": "f", "command": ["/usr/bin/true"], "expect": {"exit_code": 0, "stdout": None}}
CASE = {"name": "c", "given": "g", "when": "w", "then": "t", "test": "tt"}
CHECK = {"name": "k", "command": ["/usr/bin/true", "{support}"]}
OUTSIDE = {"what": "w", "repository": None}
PARENT = {"item": "a", "link": "fix", "reason": "r"}


def fuller_item() -> dict:
    item = copy.deepcopy(ITEM)
    item["parent"] = copy.deepcopy(PARENT)
    item["place"]["support"] = "support"
    item["starting_facts"] = [copy.deepcopy(FACT)]
    item["cases"] = [copy.deepcopy(CASE)]
    item["checks"] = [copy.deepcopy(CHECK)]
    item["outside"] = [copy.deepcopy(OUTSIDE)]
    item["inherits_checks_from"] = ["a"]
    return item


def put(document: dict, path: list, value) -> dict:
    """A copy of the document with the value set at the path; the marker DELETE removes it."""
    out = copy.deepcopy(document)
    node = out
    for key in path[:-1]:
        node = node[key]
    if value is DELETE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return out


DELETE = object()


def problems(name: str, document) -> list[str]:
    return schema.judge(document, schema.load_schema(name))


class Accepted(unittest.TestCase):
    def test_minimal_documents(self):
        for name, document in (("item", ITEM), ("outcome", OUTCOME), ("item", fuller_item())):
            with self.subTest(name=name):
                self.assertEqual(problems(name, document), [])

    def test_accepted_variations(self):
        table = [
            ("fix link", put(fuller_item(), ["parent", "link"], "fix")),
            ("re-run link", put(fuller_item(), ["parent", "link"], "re-run")),
            ("reshape link", put(fuller_item(), ["parent", "link"], "reshape")),
            ("empty stdout is compared", put(fuller_item(), ["starting_facts", 0, "expect", "stdout"], "")),
            ("other step with a note", put(put(ITEM, ["steps", 0, "by"], "other"), ["steps", 0, "note"], "needs the host")),
            ("fractional time limit", put(ITEM, ["steps", 0, "time_limit_seconds"], 0.5)),
            ("id of 40 characters", put(ITEM, ["id"], "a" * 40)),
        ]
        for label, document in table:
            with self.subTest(label=label):
                self.assertEqual(problems("item", document), [])


class ItemRejected(unittest.TestCase):
    def test_each_required_field_missing(self):
        for field in ITEM:
            with self.subTest(field=field):
                self.assertEqual(problems("item", put(ITEM, [field], DELETE)), [f"{field} is missing"])

    def test_nested_fields_missing(self):
        item = fuller_item()
        paths = [
            ["parent", "item"], ["parent", "link"], ["parent", "reason"],
            ["place", "fixture"], ["place", "support"], ["place", "base_commit"],
            ["starting_facts", 0, "name"], ["starting_facts", 0, "command"], ["starting_facts", 0, "expect"],
            ["starting_facts", 0, "expect", "exit_code"], ["starting_facts", 0, "expect", "stdout"],
            ["steps", 0, "name"], ["steps", 0, "command"], ["steps", 0, "mark"],
            ["steps", 0, "time_limit_seconds"], ["steps", 0, "by"], ["steps", 0, "note"],
            ["cases", 0, "name"], ["cases", 0, "given"], ["cases", 0, "when"], ["cases", 0, "then"], ["cases", 0, "test"],
            ["checks", 0, "name"], ["checks", 0, "command"],
            ["outside", 0, "what"], ["outside", 0, "repository"],
        ]
        for path in paths:
            with self.subTest(path=path):
                found = problems("item", put(item, path, DELETE))
                self.assertEqual(len(found), 1)
                self.assertIn("is missing", found[0])
                self.assertIn(path[-1], found[0])

    def test_wrong_values(self):
        item = fuller_item()
        table = [
            ("schema", ["schema"], "item/1"),
            ("schema as outcome", ["schema"], "outcome/0"),
            ("id empty", ["id"], ""),
            ("id too long", ["id"], "a" * 41),
            ("id capital", ["id"], "Abc"),
            ("id underscore", ["id"], "a_b"),
            ("id number", ["id"], 5),
            ("request blank", ["request"], "  "),
            ("request number", ["request"], 7),
            ("sequence zero", ["sequence"], 0),
            ("sequence float", ["sequence"], 1.5),
            ("sequence bool", ["sequence"], True),
            ("sequence text", ["sequence"], "1"),
            ("parent text", ["parent"], "a"),
            ("parent link other", ["parent", "link"], "other"),
            ("parent item bad id", ["parent", "item"], "A"),
            ("parent reason empty", ["parent", "reason"], ""),
            ("ask empty", ["ask"], ""),
            ("fixture absolute", ["place", "fixture"], "/fixture"),
            ("fixture empty", ["place", "fixture"], ""),
            ("support absolute", ["place", "support"], "/support"),
            ("base_commit short", ["place", "base_commit"], "abc"),
            ("base_commit upper", ["place", "base_commit"], "0123456789ABCDEF0123456789ABCDEF01234567"),
            ("fact command empty", ["starting_facts", 0, "command"], []),
            ("fact command relative", ["starting_facts", 0, "command"], ["true"]),
            ("fact command not text", ["starting_facts", 0, "command"], ["/usr/bin/true", 1]),
            ("fact exit code text", ["starting_facts", 0, "expect", "exit_code"], "0"),
            ("fact stdout number", ["starting_facts", 0, "expect", "stdout"], 3),
            ("starting_facts not list", ["starting_facts"], {}),
            ("steps empty", ["steps"], []),
            ("step mark", ["steps", 0, "mark"], "manual"),
            ("step time zero", ["steps", 0, "time_limit_seconds"], 0),
            ("step time negative", ["steps", 0, "time_limit_seconds"], -3),
            ("step time bool", ["steps", 0, "time_limit_seconds"], True),
            ("step by", ["steps", 0, "by"], "someone"),
            ("step note number", ["steps", 0, "note"], 1),
            ("step command relative", ["steps", 0, "command"], ["echo"]),
            ("case field blank", ["cases", 0, "then"], ""),
            ("check command empty", ["checks", 0, "command"], []),
            ("check command relative", ["checks", 0, "command"], ["true"]),
            ("outside repository number", ["outside", 0, "repository"], 1),
            ("inherits bad id", ["inherits_checks_from"], ["A"]),
            ("inherits not list", ["inherits_checks_from"], "a"),
            ("additional_context null", ["additional_context"], None),
        ]
        for label, path, value in table:
            with self.subTest(label=label):
                found = problems("item", put(item, path, value))
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(path[0]), found)

    def test_other_step_needs_a_note(self):
        document = put(put(ITEM, ["steps", 0, "by"], "other"), ["steps", 0, "note"], "")
        self.assertEqual(
            problems("item", document),
            ["steps[0].note must be text that is not blank when by is other"],
        )

    def test_extra_fields_named(self):
        table = [
            ("top", put(ITEM, ["extra"], 1), "extra is not a field of it"),
            ("place", put(ITEM, ["place", "extra"], 1), "place.extra is not a field of it"),
            ("step", put(ITEM, ["steps", 0, "extra"], 1), "steps[0].extra is not a field of it"),
        ]
        for label, document, line in table:
            with self.subTest(label=label):
                self.assertEqual(problems("item", document), [line])

    def test_not_an_object(self):
        for document in ([], "item", 3, None):
            with self.subTest(document=document):
                self.assertEqual(problems("item", document), ["the document must be an object"])

    def test_every_problem_listed(self):
        document = put(put(ITEM, ["sequence"], 0), ["ask"], "")
        self.assertEqual(len(problems("item", document)), 2)


class OutcomeRejected(unittest.TestCase):
    def test_each_required_field_missing(self):
        for field in OUTCOME:
            with self.subTest(field=field):
                self.assertEqual(problems("outcome", put(OUTCOME, [field], DELETE)), [f"{field} is missing"])

    def test_nested_fields_missing(self):
        paths = [
            ["attempt", "folder"], ["attempt", "started"], ["attempt", "ended"],
            ["attempt", "treadle_commit"], ["attempt", "shuttle_commit"],
            ["observed", "check"], ["observed", "runs"], ["observed", "not_run"],
            ["observed", "between_runs"], ["observed", "shuttle_fields"],
            ["observed", "check", "answer"], ["observed", "check", "reasons"],
            ["observed", "shuttle_fields", "set"], ["observed", "shuttle_fields", "read"],
            ["judged", "by"], ["judged", "result"], ["judged", "reasons"],
        ] + [["observed", "runs", 0, name] for name in OUTCOME["observed"]["runs"][0]]
        for path in paths:
            with self.subTest(path=path):
                found = problems("outcome", put(OUTCOME, path, DELETE))
                self.assertEqual(len(found), 1, found)
                self.assertIn(f"{path[-1]} is missing", found[0])

    def test_wrong_values(self):
        table = [
            ("schema", ["schema"], "outcome/1"),
            ("item not object", ["item"], "x"),
            ("item_sha256 short", ["item_sha256"], "abc"),
            ("started not UTC", ["attempt", "started"], "2026-01-02T03:04:05+01:00"),
            ("started no time", ["attempt", "started"], "2026-01-02"),
            ("treadle_commit short", ["attempt", "treadle_commit"], "abc"),
            ("shuttle_commit upper", ["attempt", "shuttle_commit"], "A" * 40),
            ("ending", ["ending"], "done"),
            ("answer", ["observed", "check", "answer"], "maybe"),
            ("reasons item", ["observed", "check", "reasons"], ["x"]),
            ("run role", ["observed", "runs", 0, "role"], "other"),
            ("run mark", ["observed", "runs", 0, "mark"], "manual"),
            ("record sha", ["observed", "runs", 0, "request_record", "sha256"], "abc"),
            ("record path", ["observed", "runs", 0, "outcome_record"], {"path": "p"}),
            ("exit_code text", ["observed", "runs", 0, "exit_code"], "0"),
            ("executor_seconds text", ["observed", "runs", 0, "executor_seconds"], "1"),
            ("whole_seconds negative", ["observed", "runs", 0, "whole_seconds"], -1),
            ("files_written not text", ["observed", "runs", 0, "files_written"], [1]),
            ("not_run by", ["observed", "not_run"], [{"name": "n", "by": "executor", "note": "x"}]),
            ("between same text", ["observed", "between_runs"], [{"after": "a", "before": "b", "same": "yes", "files": []}]),
            ("shuttle_fields set", ["observed", "shuttle_fields", "set"], "x"),
            ("judged result", ["judged", "result"], "good"),
            ("judged by blank", ["judged", "by"], ""),
            ("judged reasons", ["judged", "reasons"], "x"),
        ]
        for label, path, value in table:
            with self.subTest(label=label):
                found = problems("outcome", put(OUTCOME, path, value))
                self.assertGreaterEqual(len(found), 1)
                self.assertTrue(found[0].startswith(path[0]), found)

    def test_accepted_values(self):
        table = [
            ("exit_code null", ["observed", "runs", 0, "exit_code"], None),
            ("seconds null", ["observed", "runs", 0, "executor_seconds"], None),
            ("each result", ["judged", "result"], "no_verdict"),
            ("time with fraction", ["attempt", "ended"], "2026-01-02T03:04:35.250Z"),
            ("refused", ["observed", "check", "answer"], "refused"),
        ]
        for label, path, value in table:
            with self.subTest(label=label):
                self.assertEqual(problems("outcome", put(OUTCOME, path, value)), [])
        for result in ("pass", "fix", "reshape", "assumed", "no_verdict", None):
            with self.subTest(result=result):
                self.assertEqual(problems("outcome", put(OUTCOME, ["judged", "result"], result)), [])
        for ending in ("ran_all_steps", "stopped_at_step", "refused_by_check", "shuttle_failed"):
            with self.subTest(ending=ending):
                self.assertEqual(problems("outcome", put(OUTCOME, ["ending"], ending)), [])

    def test_extra_field(self):
        self.assertEqual(problems("outcome", put(OUTCOME, ["extra"], 1)), ["extra is not a field of it"])


class ExactlyOneOf(unittest.TestCase):
    TEXT = {"kind": "text", "nullable": True}
    SHAPE = {
        "fields": [
            {"name": "fixture", **TEXT},
            {"name": "repository", **TEXT},
            {"name": "earlier", **TEXT},
            {"name": "other", "kind": "integer"},
        ],
        "rules": [{"exactly_one_of": ["fixture", "repository", "earlier"]}],
    }
    NAMED = "exactly one of fixture, repository, earlier must be set"

    def judge(self, **fields) -> list[str]:
        base = {"fixture": None, "repository": None, "earlier": None, "other": 1}
        return schema.judge({**base, **fields}, self.SHAPE)

    def test_by_value(self):
        table = [
            ({"fixture": "f"}, []),
            ({"repository": "r"}, []),
            ({"earlier": "e"}, []),
            ({}, [f"{self.NAMED}, and none is"]),
            ({"fixture": "f", "repository": "r"}, [f"{self.NAMED}, and fixture, repository are all set"]),
            ({"fixture": "f", "repository": "r", "earlier": "e"}, [f"{self.NAMED}, and fixture, repository, earlier are all set"]),
            ({"repository": "r", "earlier": "e"}, [f"{self.NAMED}, and repository, earlier are all set"]),
        ]
        for fields, expected in table:
            with self.subTest(fields=fields):
                self.assertEqual(self.judge(**fields), expected)

    def test_a_set_field_is_still_judged_by_its_own_kind(self):
        self.assertEqual(self.judge(fixture=3), ["fixture must be text"])
        self.assertEqual(self.judge(fixture=""), ["fixture must be text that is not blank"])

    def test_an_absent_field_counts_as_not_set_and_is_reported_once(self):
        document = {"fixture": "f", "earlier": None, "other": 1}
        self.assertEqual(schema.judge(document, self.SHAPE), ["repository is missing"])
        document = {"fixture": None, "earlier": None, "other": 1}
        self.assertEqual(
            schema.judge(document, self.SHAPE), ["repository is missing", f"{self.NAMED}, and none is"]
        )

    def test_inside_a_nested_object_the_problem_names_the_path(self):
        shape = {"fields": [{"name": "place", "kind": "object", "fields": self.SHAPE["fields"][:3], "rules": [{"exactly_one_of": ["fixture", "repository", "earlier"]}]}]}
        document = {"place": {"fixture": "f", "repository": "r", "earlier": None}}
        self.assertEqual(
            schema.judge(document, shape),
            ["exactly one of place.fixture, place.repository, place.earlier must be set, and place.fixture, place.repository are all set"],
        )

    def test_a_faulty_shape_raises(self):
        table = [(["fixture"], "needs two or more"), (["fixture", "nope"], "'nope'"), ([], "needs two or more")]
        for listed, said in table:
            with self.subTest(listed=listed):
                shape = {**self.SHAPE, "rules": [{"exactly_one_of": listed}]}
                with self.assertRaisesRegex(ValueError, said):
                    schema.judge({"fixture": None, "repository": None, "earlier": None, "other": 1}, shape)

    def test_the_other_rule_still_works_beside_it(self):
        shape = {
            "fields": [{"name": "k", "kind": "word", "words": ["a", "b"]}, {"name": "n", **self.TEXT}, {"name": "m", **self.TEXT}],
            "rules": [{"when": {"field": "k", "is": "a"}, "require_not_blank": "n"}, {"exactly_one_of": ["n", "m"]}],
        }
        self.assertEqual(schema.judge({"k": "a", "n": None, "m": "x"}, shape), ["n must be text that is not blank when k is a"])


class ReadingDocuments(unittest.TestCase):
    def test_load_document(self):
        table = [
            (b'{"a": 1}', True),
            (b"{", False),
            (b"", False),
            (b'{"a": 1, "a": 2}', False),
            (b'{"a": NaN}', False),
            (b'{"a": Infinity}', False),
            (b"\xff\xfe", False),
        ]
        for data, readable in table:
            with self.subTest(data=data):
                value, why = schema.load_document(data)
                self.assertEqual(why is None, readable)


class Command(unittest.TestCase):
    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "treadle", *args],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.json"
            bad.write_text("{")
            wrong = Path(folder) / "wrong.json"
            wrong.write_text(json.dumps(put(put(ITEM, ["extra"], 1), ["sequence"], 0)))
            table = [
                (("item", str(DATA / "item-minimal.json")), 0, "valid\n"),
                (("outcome", str(DATA / "outcome-minimal.json")), 0, "valid\n"),
                (("item", str(wrong)), 1, "extra is not a field of it\nsequence must be a whole number of 1 or more\n"),
                (("item", str(bad)), 2, ""),
                (("item", str(Path(folder) / "missing.json")), 2, ""),
                (("item", str(DATA / "outcome-minimal.json")), 1, None),
            ]
            for args, code, out in table:
                with self.subTest(args=args[:1] + args[1:][-1:]):
                    done = self.run_cli("validate", *args)
                    self.assertEqual(done.returncode, code, done.stderr)
                    if out is not None:
                        self.assertEqual(done.stdout, out)

    def test_usage(self):
        for args in ([], ["validate"], ["validate", "thing", "x"], ["check", "item", "x"]):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args).returncode, 2)


if __name__ == "__main__":
    unittest.main()
