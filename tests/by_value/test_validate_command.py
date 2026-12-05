"""`python3 -m treadle validate`, run as a process on real files: the few tests of its effects."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from treadle.core import ledger as ledger_core

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "tests" / "data"
SAMPLE = ROOT / "samples" / "slugify" / "item.json"
ITEM = json.loads((DATA / "item-minimal.json").read_text())


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "treadle", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
        env=ledger_core.git_environment(os.environ, os.devnull),
    )


class Command(unittest.TestCase):
    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.json"
            bad.write_text("{")
            wrong = Path(folder) / "wrong.json"
            wrong.write_text(json.dumps({**ITEM, "extra": 1, "sequence": 0}))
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
                    done = run_cli("validate", *args)
                    self.assertEqual(done.returncode, code, done.stderr)
                    if out is not None:
                        self.assertEqual(done.stdout, out)

    def test_usage(self):
        for args in ([], ["validate"], ["validate", "thing", "x"], ["check", "item", "x"]):
            with self.subTest(args=args):
                self.assertEqual(run_cli(*args).returncode, 2)

    def test_it_accepts_the_sample_item(self):
        done = run_cli("validate", "item", str(SAMPLE))
        self.assertEqual((done.returncode, done.stdout), (0, "valid\n"))

    def test_it_refuses_an_overflowing_number(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "item.json"
            path.write_text(SAMPLE.read_text().replace('"time_limit_seconds": 30', '"time_limit_seconds": 1e999', 1))
            done = run_cli("validate", "item", str(path))
        self.assertEqual(done.returncode, 2)
        self.assertIn("too large", done.stderr)

    def test_it_refuses_an_old_document_that_names_the_wrong_version(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "item.json"
            path.write_text(json.dumps({**ITEM, "schema": "item/7"}))
            done = run_cli("validate", "item", str(path))
        self.assertEqual(done.returncode, 1)
        self.assertIn("schema must be exactly", done.stdout)


if __name__ == "__main__":
    unittest.main()
