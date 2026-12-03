import contextlib
import importlib.util
import io
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "experiments/2026-12-02-shuttle-documents/check_documents.py"

spec = importlib.util.spec_from_file_location("check_documents", SCRIPT)
check_documents = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_documents)


class BuildDocumentsTests(unittest.TestCase):
    def build(self, relative):
        item_file = ROOT / relative
        item, problem = check_documents.schema.load_document(item_file.read_bytes())
        self.assertIsNone(problem)
        return check_documents.build_documents(item, item_file, Path("/p"), Path("/r"))

    def test_clean_sample_documents(self):
        entries = self.build("samples/clean/item.json")
        self.assertEqual(
            [(e["name"], e["document"] is None) for e in entries],
            [
                ("fact-1", False),
                ("fact-2", False),
                ("step-1", False),
                ("step-2", True),  # by "other": never handed to Shuttle
                ("check-1", False),
            ],
        )
        fact, step = entries[0]["document"], entries[2]["document"]
        self.assertEqual(fact["changes_to_place"], "not")
        self.assertEqual(step["changes_to_place"], "allowed")
        self.assertEqual(step["time_limit_seconds"], 60)
        self.assertEqual(fact["request_id"], "controller-mode-fact-1")
        self.assertEqual(fact["thread"], "capacity-mode")
        self.assertEqual(fact["executor"]["name"], "command")
        self.assertEqual(fact["executor"]["settings"]["command"], "/usr/bin/python3")
        support = str((ROOT / "samples/clean/support").resolve())
        self.assertEqual(fact["reach"], {"visible": [support]})
        self.assertEqual(step["executor"]["settings"]["arguments"], [f"{support}/apply.py"])

    def test_whole_documents_for_a_sample(self):
        entries = self.build("samples/clean/item.json")
        support = str((ROOT / "samples/clean/support").resolve())

        def expected(request_id, limit, arguments, changes, program="/usr/bin/python3"):
            return {
                "format_version": 1,
                "request_id": request_id,
                "records_location": "/r",
                "thread": "capacity-mode",
                "round": 1,
                "kind": "plain",
                "time_limit_seconds": limit,
                "place": "/p",
                "executor": {
                    "name": "command",
                    "settings": {"command": program, "arguments": arguments},
                },
                "changes_to_place": changes,
                "reach": {"visible": [support]},
            }

        by_name = {e["name"]: e["document"] for e in entries}
        self.assertEqual(
            by_name["fact-1"],
            expected(
                "controller-mode-fact-1",
                60,
                ["-B", "-m", "unittest", "test_capacity.CapacityTests"],
                "not",
            ),
        )
        self.assertEqual(
            by_name["step-1"],
            expected("controller-mode-step-1", 60, [f"{support}/apply.py"], "allowed"),
        )
        self.assertEqual(
            by_name["check-1"],
            expected("controller-mode-check-1", 120, ["-B", "-m", "unittest"], "allowed"),
        )

    def test_controls_differ_from_the_base_in_one_way(self):
        entries = self.build("samples/clean/item.json")
        base = entries[0]["document"]
        controls = {c["name"]: c["document"] for c in check_documents.build_controls(entries)}
        self.assertEqual(
            set(controls), {"control-unknown-field", "control-no-place"}
        )
        self.assertEqual(controls["control-unknown-field"], dict(base, vendor="none"))
        self.assertEqual(
            controls["control-no-place"],
            {name: value for name, value in base.items() if name != "place"},
        )

    def test_no_reach_without_support(self):
        item = {
            "id": "x",
            "request": "r",
            "sequence": 2,
            "place": {"support": None},
        }
        document = check_documents.build_document(
            item, Path("/i/item.json"), Path("/p"), Path("/r"), "x-a", ["/bin/true"], 5, "not"
        )
        self.assertNotIn("reach", document)
        self.assertEqual(document["round"], 2)


class ParseTests(unittest.TestCase):
    def test_accepted(self):
        text = "id\ncheck: no refusal found\ncheck: passing is not a promise\n"
        self.assertTrue(check_documents.parse_check_output(text)["accepted"])

    def test_refused(self):
        line = '{"receipt": {"ending": {"reason_text": {"state": "value", "value": "why"}}}}'
        answer = check_documents.parse_check_output(f"id\n{line}\ncheck: refused: place_missing\n")
        self.assertFalse(answer["accepted"])
        self.assertEqual(answer["reason"], "place_missing")
        self.assertEqual(answer["text"], "why")


class CouldNotRunTests(unittest.TestCase):
    def test_output_with_no_answer_line_is_not_a_refusal(self):
        answer = check_documents.parse_check_output("/usr/bin/python3: No module named shuttle\n")
        self.assertFalse(answer["ran"])
        self.assertFalse(answer["accepted"])

    def test_answer_lines_count_as_ran(self):
        self.assertTrue(check_documents.parse_check_output("check: no refusal found\n")["ran"])
        self.assertTrue(check_documents.parse_check_output("check: refused: x\n")["ran"])

    def test_run_check_in_a_folder_with_no_shuttle(self):
        with tempfile.TemporaryDirectory() as folder:
            document = Path(folder) / "d.json"
            document.write_text("{}")
            answer = check_documents.run_check(Path(folder), document)
        self.assertIn("No module named shuttle", answer["could_not_run"])
        self.assertFalse(answer["accepted"])
        self.assertIsNone(answer["reason"])

    def run_main(self, shuttle_folder, out):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"SHUTTLE_CHECKOUT": str(shuttle_folder)}):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = check_documents.main(["check_documents.py", str(out)])
        return code, err.getvalue()

    def test_folder_without_a_shuttle_package_exits_2_before_building(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            code, message = self.run_main(folder, out)
            self.assertEqual(code, 2)
            self.assertIn("no Shuttle package", message)
            self.assertFalse(out.exists())

    def test_a_run_where_checks_could_not_run_exits_1_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "fake" / "shuttle"
            package.mkdir(parents=True)
            (package / "__main__.py").write_text("")
            out = Path(folder) / "out"
            stand_in = {
                "accepted": False,
                "reason": None,
                "text": None,
                "output": "boom",
                "exit_code": 1,
                "could_not_run": "boom",
            }
            with mock.patch.object(check_documents, "run_check", return_value=stand_in):
                code, _ = self.run_main(package.parent, out)
            self.assertEqual(code, 1)
            results = (out / "results.md").read_text()
            self.assertTrue(results.startswith(check_documents.NOT_A_RESULT))
            self.assertIn("check could not run: boom", results)
            self.assertNotIn("refused: None", results)


if __name__ == "__main__":
    unittest.main()
