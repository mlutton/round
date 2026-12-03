import importlib.util
import unittest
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


if __name__ == "__main__":
    unittest.main()
