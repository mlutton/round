"""Tests of treadle.shell.shuttle: the effects, on real disk and with processes.

The decisions are tested by value in test_core_shuttle.py. Here: a record and its kept files read
from a real folder (a link, a pipe, a file swapped after it was opened), and `run` against a
stand-in `shuttle` package that hands back one of the saved records (see the core tests for how
those were made), including the stop at the cap. One test, skipped unless SHUTTLE_CHECKOUT names a
Shuttle checkout, runs a plain command through the real one, and one stops a real run at the cap.
"""

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "tests/data/shuttle"
sys.path.insert(0, str(ROOT))

from treadle.core import shuttle as core  # noqa: E402
from treadle.shell import shuttle as shell  # noqa: E402


def copy_set(name: str, into: Path) -> Path:
    """Copy one saved set into `into`, with the records folder put back. Returns the outcome record."""
    into.mkdir(parents=True, exist_ok=True)
    record = None
    for source in sorted((DATA / name).iterdir()):
        target = into / source.name
        if source.name.endswith(".outcome.json"):
            target.write_text(source.read_text().replace("{records}", str(into)))
            record = target
        else:
            shutil.copy(source, target)
    return record


class TempCase(unittest.TestCase):
    def setUp(self):
        self._scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self._scratch.cleanup)
        self.root = Path(self._scratch.name)

    def refused(self, kind: str, record: Path):
        with self.assertRaises(core.RecordRefused) as caught:
            shell.read_record(record)
        self.assertEqual(caught.exception.kind, kind)


class ReadFromDisk(TempCase):
    def test_a_record_and_its_kept_files(self):
        result = shell.read_record(copy_set("build-done", self.root))
        self.assertEqual((result.ending, result.statement["claim"]), ("ended_by_itself", "done"))
        self.assertEqual(result.record_sha256, hashlib.sha256((self.root / "slugify-r04.outcome.json").read_bytes()).hexdigest())
        self.assertEqual(result.record_path, str(self.root / "slugify-r04.outcome.json"))
        self.assertEqual(shell.read_record(copy_set("plain-exit-3", self.root / "b")).output_tail, "err-text\nout-text\n")

    def test_record_file_missing(self):
        self.refused(core.RECORD_MISSING, self.root / "nothing.outcome.json")

    def test_kept_file_changed_on_disk(self):
        record = copy_set("build-done", self.root)
        (self.root / "slugify-r04.statement.kept").write_text('{"claim": "done"}')
        self.refused(core.HASH_MISMATCH, record)

    def test_kept_file_missing_on_disk(self):
        record = copy_set("build-done", self.root)
        (self.root / "slugify-r04.statement.kept").unlink()
        self.refused(core.KEPT_FILE_UNUSABLE, record)

    def test_kept_file_that_is_a_link(self):
        record = copy_set("build-done", self.root)
        kept = self.root / "slugify-r04.statement.kept"
        real = self.root / "elsewhere"
        shutil.move(kept, real)
        kept.symlink_to(real)
        self.refused(core.KEPT_FILE_UNUSABLE, record)

    def test_kept_file_that_is_a_pipe_does_not_block(self):
        record = copy_set("plain-exit-3", self.root)
        kept = self.root / "plain-r01.standard-output.kept"
        kept.unlink()
        os.mkfifo(kept)
        self.refused(core.KEPT_FILE_UNUSABLE, record)

    def test_a_file_is_read_once_and_the_bytes_hashed_are_the_bytes_used(self):
        record = copy_set("plain-exit-3", self.root)
        output = self.root / "plain-r01.standard-output.kept"
        real_open = os.open
        swapped_after_open = []

        def open_then_replace(path, flags, *more):
            descriptor = real_open(path, flags, *more)
            if Path(path) == output and not swapped_after_open:
                swapped = self.root / "swapped"
                swapped.write_text("swapped after the check\n")
                os.replace(swapped, output)
                swapped_after_open.append(True)
            return descriptor

        with mock.patch.object(os, "open", open_then_replace):
            result = shell.read_record(record)
        self.assertEqual(swapped_after_open, [True])
        self.assertEqual(result.output_tail, "err-text\nout-text\n")

    def test_a_kept_file_over_its_limit_is_not_read_to_the_end(self):
        big = self.root / "big"
        big.write_bytes(b"x" * 100000)
        reading = shell.read_kept(str(big), limit=10)
        self.assertTrue(reading.too_large)

    def test_make_reference_reads_the_file(self):
        file = self.root / "role.md"
        file.write_text("the role\n")
        reference = shell.make_reference("role", file)
        self.assertEqual((reference.sha256, reference.size, reference.path), (hashlib.sha256(b"the role\n").hexdigest(), 9, str(file)))


def a_call(root: Path, purpose: str = "command", **more) -> core.Call:
    fields = dict(
        request_id="item-r01",
        purpose=purpose,
        thread="item",
        round=1,
        place=root / "place",
        argv=["/usr/bin/tool", "one", "two"],
        time_limit_seconds=30,
        changes_to_place=False,
        records=root / "records",
    )
    fields.update(more)
    return core.Call(**fields)


# A stand-in `shuttle` package: `python3 -m shuttle run <document>` reads the document and either
# copies one of the saved sets into its records folder or does what the case says.
FAKE = '''
import json, os, shutil, signal, sys, time
from pathlib import Path

document = json.loads(Path(sys.argv[2]).read_text())
case = {case!r}
records = Path(document["records_location"])
source = Path({source!r})


def write_record():
    for file in source.iterdir():
        target = records / file.name.replace({old!r}, document["request_id"])
        if file.name.endswith(".outcome.json"):
            target.write_text(file.read_text().replace("{{records}}", str(records)).replace({old!r}, document["request_id"]))
        else:
            shutil.copy(file, target)


if case == "sleep":
    Path({marker!r}).write_text(str(os.getpid()))
    time.sleep(60)
if case == "term-writes-record":
    def on_term(number, frame):
        write_record()
        Path({marker!r}).with_suffix(".stopped").write_text("asked to stop")
        sys.exit(0)
    signal.signal(signal.SIGTERM, on_term)
    Path({marker!r}).write_text(str(os.getpid()))
    time.sleep(60)
if case == "ignores-term":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    Path({marker!r}).write_text(str(os.getpid()))
    time.sleep(60)
if case == "refuse":
    print("shuttle: refused for a reason\\nmore", file=sys.stderr)
    sys.exit(2)
write_record()
if case == "copy-then-tamper":
    (records / (document["request_id"] + ".statement.kept")).write_text("{{}}")
Path({seen!r}).write_text(json.dumps(document))
'''


class Running(TempCase):
    def fake(self, case: str, saved: str | None = None, old: str = "") -> Path:
        shuttle_folder = self.root / "checkout"
        (shuttle_folder / "shuttle").mkdir(parents=True)
        (shuttle_folder / "shuttle/__init__.py").write_text("")
        (shuttle_folder / "shuttle/__main__.py").write_text(
            FAKE.format(
                case=case,
                marker=str(self.root / "pid"),
                source=str(DATA / saved) if saved else "",
                old=old,
                seen=str(self.root / "seen.json"),
            )
        )
        (self.root / "records").mkdir(exist_ok=True)
        return shuttle_folder

    def test_run_sends_the_document_and_reads_the_record(self):
        checkout = self.fake("copy", "plain-exit-3", "plain-r01")
        result = shell.run(a_call(self.root), checkout, self.root / "documents")
        self.assertEqual((result.ending, result.exit_code), ("ended_by_itself", 3))
        self.assertEqual(result.output_tail, "err-text\nout-text\n")
        seen = json.loads((self.root / "seen.json").read_text())
        self.assertEqual(seen, json.loads((self.root / "documents/item-r01.json").read_text()))
        self.assertEqual(seen, core.build_document(a_call(self.root)))

    def test_run_raises_a_refused_record(self):
        checkout = self.fake("copy-then-tamper", "build-done", "slugify-r04")
        with self.assertRaises(core.RecordRefused) as caught:
            shell.run(a_call(self.root, "role"), checkout, self.root / "documents")
        self.assertEqual(caught.exception.kind, core.HASH_MISMATCH)

    def test_no_record_when_shuttle_refuses(self):
        result = shell.run(a_call(self.root), self.fake("refuse"), self.root / "documents")
        self.assertEqual(result.ending, "no_record")
        self.assertEqual(result.reason_text, "shuttle: refused for a reason")

    def gone(self, pid: int) -> bool:
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.1)
        return False

    def test_the_cap_stops_a_call_that_does_not_return(self):
        checkout = self.fake("sleep")
        started = time.monotonic()
        result = shell.run(a_call(self.root), checkout, self.root / "documents", cap_seconds=3)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((result.ending, result.stopped_by_cap), ("no_record", True))
        self.assertIn("did not return within 3 seconds", result.reason_text)
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))

    def test_past_the_cap_shuttle_is_asked_to_stop_and_its_record_is_read(self):
        checkout = self.fake("term-writes-record", "plain-exit-3", "plain-r01")
        result = shell.run(a_call(self.root), checkout, self.root / "documents", cap_seconds=3)
        self.assertTrue((self.root / "pid.stopped").exists())
        self.assertEqual((result.ending, result.exit_code, result.stopped_by_cap), ("ended_by_itself", 3, True))

    def test_shuttle_that_ignores_the_request_is_forced_after_the_grace(self):
        checkout = self.fake("ignores-term")
        started = time.monotonic()
        result = shell.run(a_call(self.root), checkout, self.root / "documents", cap_seconds=3, grace_seconds=1)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((result.ending, result.stopped_by_cap), ("no_record", True))
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))

    def test_the_cap_follows_the_calls_own_limit(self):
        checkout = self.fake("sleep")
        started = time.monotonic()
        with mock.patch.object(core, "CALL_MARGIN_SECONDS", 1):
            result = shell.run(a_call(self.root, time_limit_seconds=2), checkout, self.root / "documents")
        self.assertTrue(2.5 < time.monotonic() - started < 20)
        self.assertIn("did not return within 3 seconds", result.reason_text)

    @unittest.skipUnless(os.environ.get("SHUTTLE_CHECKOUT"), "SHUTTLE_CHECKOUT is not set")
    def test_a_plain_command_through_the_real_shuttle(self):
        self.real_place()
        call = a_call(self.root, argv=["/usr/bin/sh", "-c", "echo out; exit 3"], time_limit_seconds=30)
        result = shell.run(call, Path(os.environ["SHUTTLE_CHECKOUT"]), self.root / "documents")
        self.assertEqual((result.ending, result.exit_code, result.output_tail), ("ended_by_itself", 3, "out\n"))

    @unittest.skipUnless(os.environ.get("SHUTTLE_CHECKOUT"), "SHUTTLE_CHECKOUT is not set")
    def test_a_capped_run_through_the_real_shuttle_leaves_a_record_and_no_run_area(self):
        self.real_place()
        temporary = self.root / "tmp"
        temporary.mkdir()
        call = a_call(self.root, argv=["/usr/bin/sleep", "90"], time_limit_seconds=60)
        with mock.patch.dict(os.environ, {"TMPDIR": str(temporary)}):
            result = shell.run(call, Path(os.environ["SHUTTLE_CHECKOUT"]), self.root / "documents", cap_seconds=5)
        self.assertTrue(result.stopped_by_cap)
        self.assertNotEqual(result.ending, "no_record")
        self.assertTrue((self.root / "records/item-r01.outcome.json").is_file())
        self.assertEqual([p.name for p in temporary.glob("shuttle-run-area-*")], [])

    def real_place(self) -> None:
        import subprocess

        place = self.root / "place"
        place.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@invalid")
        (place / "a.txt").write_text("hi\n")
        for args in (["init", "-q", "."], ["add", "-A"], ["commit", "-qm", "base"]):
            subprocess.run(["git", *args], cwd=place, env=env, check=True)
        (self.root / "records").mkdir()

    @unittest.skipUnless(os.environ.get("SHUTTLE_CHECKOUT"), "SHUTTLE_CHECKOUT is not set")
    def test_a_plain_command_through_the_real_shuttle(self):
        self.real_place()
        call = a_call(self.root, argv=["/usr/bin/sh", "-c", "echo out; exit 3"], time_limit_seconds=30)
        result = shell.run(call, Path(os.environ["SHUTTLE_CHECKOUT"]), self.root / "documents")
        self.assertEqual((result.ending, result.exit_code, result.output_tail), ("ended_by_itself", 3, "out\n"))

    @unittest.skipUnless(os.environ.get("SHUTTLE_CHECKOUT"), "SHUTTLE_CHECKOUT is not set")
    def test_a_capped_run_through_the_real_shuttle_leaves_a_record_and_no_run_area(self):
        self.real_place()
        temporary = self.root / "tmp"
        temporary.mkdir()
        call = a_call(self.root, argv=["/usr/bin/sleep", "90"], time_limit_seconds=60)
        with mock.patch.dict(os.environ, {"TMPDIR": str(temporary)}):
            result = shell.run(call, Path(os.environ["SHUTTLE_CHECKOUT"]), self.root / "documents", cap_seconds=5)
        self.assertTrue(result.stopped_by_cap)
        self.assertNotEqual(result.ending, "no_record")
        self.assertTrue((self.root / "records/item-r01.outcome.json").is_file())
        self.assertEqual([p.name for p in temporary.glob("shuttle-run-area-*")], [])


class OnlyThisModuleTalksToShuttle(unittest.TestCase):
    WORDS = re.compile(
        r"format_version|record_version|records_location|fingerprint_|statement_hash|statement_location"
        r"|standard_output_kept|ended_by_itself|could_not_start|\"-m\", \"shuttle\"|refs/shuttle|\.outcome\.json"
    )

    def test_no_other_module_names_a_shuttle_field_or_starts_it(self):
        ours = {ROOT / "treadle/core/shuttle.py", ROOT / "treadle/shell/shuttle.py"}
        for path in sorted((ROOT / "treadle").rglob("*.py")):
            if path not in ours:
                self.assertIsNone(self.WORDS.search(path.read_text()), str(path.relative_to(ROOT)))


if __name__ == "__main__":
    unittest.main()
