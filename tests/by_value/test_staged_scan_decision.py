"""What `.githooks/staged_scan.py` does with one staged entry, tested by value.

The table names every status `git diff --raw` can print against every mode, so what is let
through is written down here and anything else is refused. No process is started and no
repository is made.
"""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("staged_scan", ROOT / ".githooks" / "staged_scan.py")
staged_scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(staged_scan)

SCAN, LET, NO = staged_scan.SCAN, staged_scan.LET_THROUGH, staged_scan.REFUSE
ZERO = "0" * 40
BLOB = "1" * 40

MODES = ("100644", "100755", "120000", "160000", "000000")  # file, executable, symlink, gitlink, none
#          file  exec  link  gitlink none
TABLE = {
    "A": (SCAN, SCAN, SCAN, NO, NO),
    "C75": (SCAN, SCAN, SCAN, NO, NO),
    "D": (NO, NO, NO, NO, LET),
    "M": (SCAN, SCAN, SCAN, NO, NO),
    "R100": (SCAN, SCAN, SCAN, NO, NO),
    "T": (SCAN, SCAN, SCAN, NO, NO),
    "U": (NO, NO, NO, NO, NO),
    "X": (NO, NO, NO, NO, NO),
    "B": (NO, NO, NO, NO, NO),
}


def entry(status, new_mode, new_id=None):
    if new_id is None:
        new_id = ZERO if new_mode == "000000" else BLOB
    return staged_scan.Entry(status, "100644", new_mode, BLOB, new_id, b"a.txt")


class WhatToDo(unittest.TestCase):
    def test_every_status_with_every_mode(self):
        for status, answers in TABLE.items():
            for mode, answer in zip(MODES, answers, strict=True):
                with self.subTest(status=status, mode=mode):
                    self.assertEqual(staged_scan.what_to_do(entry(status, mode))[0], answer)

    def test_an_unknown_status_letter_is_refused_and_named(self):
        for status in ("Z", "a", "", "M?"):
            for mode in MODES:
                with self.subTest(status=status, mode=mode):
                    action, why = staged_scan.what_to_do(entry(status, mode))
                    self.assertEqual(action, NO)
                    self.assertIn(repr(status), why)

    def test_an_unknown_mode_is_refused_and_named(self):
        action, why = staged_scan.what_to_do(entry("M", "100664"))
        self.assertEqual(action, NO)
        self.assertIn("100664", why)
        self.assertIn("'M'", why)

    def test_a_submodule_refusal_says_why(self):
        self.assertIn("submodule is not scanned", staged_scan.what_to_do(entry("A", "160000"))[1])

    def test_content_without_a_blob_id_is_refused(self):
        self.assertEqual(staged_scan.what_to_do(entry("M", "100644", ZERO))[0], NO)

    def test_a_deletion_that_carries_a_blob_id_is_refused(self):
        self.assertEqual(staged_scan.what_to_do(entry("D", "000000", BLOB))[0], NO)


class WhyNotABlob(unittest.TestCase):
    def test_only_a_blob_passes_and_any_other_type_is_named(self):
        self.assertEqual(staged_scan.why_not_a_blob("blob"), "")
        for kind in ("tag", "commit", "tree", ""):
            with self.subTest(kind=kind):
                self.assertIn(f"is a {kind}, not a blob", staged_scan.why_not_a_blob(kind))


def line(status, new_mode="100644"):
    return f":100644 {new_mode} {BLOB} {BLOB} {status}".encode()


class StagedEntries(unittest.TestCase):
    def test_no_output_is_no_entry(self):
        self.assertEqual(staged_scan.staged_entries(b""), [])

    def test_every_entry_is_read_with_the_new_path_of_a_rename_or_copy(self):
        raw = b"\0".join([line("R90"), b"old", b"new", line("C75"), b"from", b"to", line("M"), b"m", b""])
        found = staged_scan.staged_entries(raw)
        self.assertEqual([(e.status, e.path) for e in found], [("R90", b"new"), ("C75", b"to"), ("M", b"m")])
        self.assertEqual((found[0].old_mode, found[0].new_mode), ("100644", "100644"))

    def test_output_not_wholly_understood_is_an_error(self):
        for raw in (
            line("M") + b"\0a",  # no final NUL
            line("M") + b"\0",  # no path
            line("R90") + b"\0old\0",  # no new path
            line("M") + b"\0a\0stray\0",
            b"stray\0",
            b":100644 100644 M\0a\0",
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError):
                    staged_scan.staged_entries(raw)


if __name__ == "__main__":
    unittest.main()
