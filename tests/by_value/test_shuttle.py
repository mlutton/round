"""Tests of treadle.shuttle against real version-12 records.

The records under tests/data/shuttle were left by Shuttle's command driver, run with Shuttle's
`main` of 2026-12-03 (record version 12): a plain command that ends with exit code 0, a plain
command that ends with exit code 3 and writes to both output streams, a build run that changed one
file and kept a statement, a build run whose program was not found, and a judge run that kept a
statement. They are saved as Shuttle wrote them, with three substitutions so no path or host name
of the machine that made them is kept: the folder the records were written to is `{records}`, the
host name is `example-host`, and the program path in one reason text is `{program}`. The tests
copy a set into a fresh folder and put that folder back in place of `{records}`; the kept files
(output, statement) are byte for byte what Shuttle kept, so every hash in a record still holds.

No Shuttle is needed: `run` is tested against a stand-in `shuttle` package that hands back one of
the saved records. One test, skipped unless SHUTTLE_CHECKOUT names a Shuttle checkout, runs a plain
command through the real one.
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

from treadle import shuttle  # noqa: E402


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
        with self.assertRaises(shuttle.RecordRefused) as caught:
            shuttle.read_record(record)
        self.assertEqual(caught.exception.kind, kind)


class ReadRealRecords(TempCase):
    def test_plain_exit_0(self):
        result = shuttle.read_record(copy_set("plain-exit-0", self.root))
        self.assertEqual((result.ending, result.exit_code, result.changed_nothing), ("ended_by_itself", 0, True))
        self.assertEqual(result.commit_before, result.commit_after)
        self.assertRegex(result.commit_after, r"^[0-9a-f]{40}$")
        self.assertIsNone(result.statement)
        self.assertEqual(result.output_tail, "")
        self.assertEqual(result.record_sha256, shuttle.sha256_file(result.record_path))

    def test_plain_exit_3_keeps_both_streams(self):
        result = shuttle.read_record(copy_set("plain-exit-3", self.root))
        self.assertEqual((result.ending, result.exit_code), ("ended_by_itself", 3))
        self.assertEqual(result.output_tail, "err-text\nout-text\n")

    def test_build_done_has_the_statement_and_the_change(self):
        result = shuttle.read_record(copy_set("build-done", self.root))
        self.assertEqual((result.ending, result.exit_code, result.changed_nothing), ("ended_by_itself", 0, False))
        self.assertNotEqual(result.commit_before, result.commit_after)
        self.assertEqual((result.files_added, result.files_changed, result.files_deleted), (0, 1, 0))
        self.assertEqual(result.statement_state, "right_shape")
        self.assertEqual(result.statement["claim"], "done")
        self.assertEqual(set(result.reference_hashes), {"roles-builder-how-to-hand-back", "roles-builder-what-a-builder-does", "models-stand-in-wording"})
        self.assertEqual(result.statement_sha256, shuttle.sha256_file(result.statement_path))

    def test_build_that_could_not_start(self):
        result = shuttle.read_record(copy_set("build-could-not-start", self.root))
        self.assertEqual((result.ending, result.reason, result.exit_code), ("could_not_start", "tool_not_installed", None))
        self.assertIsNone(result.commit_after)
        self.assertIsNone(result.statement)

    def test_judge_done_has_the_statement(self):
        result = shuttle.read_record(copy_set("judge-done", self.root))
        self.assertEqual(result.ending, "ended_by_itself")
        self.assertTrue(result.statement["summary"].startswith("VERDICT: "))
        self.assertIsInstance(result.statement["not_done_as_asked"], list)


class Refusals(TempCase):
    def edit(self, name: str, change) -> Path:
        record = copy_set(name, self.root)
        data = json.loads(record.read_text())
        change(data)
        record.write_text(json.dumps(data))
        return record

    def test_not_json(self):
        record = copy_set("plain-exit-0", self.root)
        for text in ("", "{", "not json at all", "\xff"):
            record.write_text(text)
            self.refused(shuttle.NOT_JSON, record)

    def test_json_that_is_not_a_record_has_no_version(self):
        record = copy_set("plain-exit-0", self.root)
        for text in ("[]", "12", "null", '{"header": []}', "{}"):
            record.write_text(text)
            self.refused(shuttle.UNKNOWN_VERSION, record)

    def test_unknown_versions(self):
        for version in (0, 1, 11, 13, "12", 12.0, True, None, [12]):
            record = self.edit("plain-exit-0", lambda d, v=version: d["header"].update(record_version=v))
            self.refused(shuttle.UNKNOWN_VERSION, record)

    def test_version_is_refused_before_any_other_field_is_read(self):
        def change(data):
            data["header"]["record_version"] = 13
            data["receipt"] = "this is not a receipt"

        self.refused(shuttle.UNKNOWN_VERSION, self.edit("build-done", change))

    def test_version_is_refused_before_kept_files_are_looked_at(self):
        record = self.edit("build-done", lambda d: d["header"].update(record_version=13))
        for kept in self.root.glob("*.kept"):
            kept.unlink()
        self.refused(shuttle.UNKNOWN_VERSION, record)

    def test_receipt_that_is_not_an_object(self):
        for receipt in ("text", [], None, 3):
            record = self.edit("plain-exit-0", lambda d, r=receipt: d.update(receipt=r))
            self.refused(shuttle.MALFORMED, record)

    def test_record_file_missing(self):
        self.refused(shuttle.RECORD_MISSING, self.root / "nothing.outcome.json")

    def test_version_12_without_the_parts_the_module_reads(self):
        record = copy_set("plain-exit-0", self.root)
        header = {"record_version": 12}
        for data in ({"header": header}, {"header": header, "receipt": {}}, {"header": header, "receipt": {"ending": {}, "execution": {}, "executor": {}}}):
            record.write_text(json.dumps(data))
            self.refused(shuttle.MALFORMED, record)

    def test_no_ending_word(self):
        for pair in ({"state": "none", "value": None}, {"state": "value", "value": {"x": 1}}, {"state": "value", "value": 5}):
            record = self.edit("plain-exit-0", lambda d, p=pair: d["receipt"]["ending"].update(ending=p))
            self.refused(shuttle.MALFORMED, record)

    def test_a_field_of_the_wrong_type(self):
        changes = (
            ("execution", "exit_code", "3"),
            ("execution", "exit_code", True),
            ("execution", "changed_nothing", 1),
            ("execution", "fingerprint_after", 7),
            ("execution", "reference_hashes", ["x"]),
            ("ending", "reason_text", {"a": 1}),
        )
        for part, name, value in changes:
            record = self.edit("plain-exit-0", lambda d, a=(part, name, value): d["receipt"][a[0]].update({a[1]: {"state": "value", "value": a[2]}}))
            self.refused(shuttle.MALFORMED, record)

    def test_a_field_that_is_missing(self):
        record = self.edit("plain-exit-0", lambda d: d["receipt"]["execution"].pop("exit_code"))
        self.refused(shuttle.MALFORMED, record)

    def test_kept_file_named_without_its_hash(self):
        record = self.edit("plain-exit-3", lambda d: d["receipt"]["execution"]["standard_output_kept"]["value"].pop("hash"))
        self.refused(shuttle.MALFORMED, record)

    def test_statement_of_the_right_shape_without_a_place(self):
        record = self.edit("build-done", lambda d: d["receipt"]["executor"].update(statement_location={"state": "none", "value": None}))
        self.refused(shuttle.MALFORMED, record)

    def test_a_statement_that_is_not_an_object(self):
        record = copy_set("build-done", self.root)
        self.rehash_statement(record, "[1, 2]")
        self.refused(shuttle.MALFORMED, record)

    def rehash_statement(self, record: Path, text: str) -> None:
        kept = self.root / "slugify-r04.statement.kept"
        kept.write_text(text)
        data = json.loads(record.read_text())
        data["receipt"]["executor"]["statement_hash"]["value"] = shuttle.sha256_file(kept)
        record.write_text(json.dumps(data))

    def test_a_deeply_nested_record(self):
        record = copy_set("plain-exit-0", self.root)
        record.write_text("[" * 100000)
        self.refused(shuttle.NOT_JSON, record)

    def test_a_deeply_nested_statement(self):
        record = copy_set("build-done", self.root)
        self.rehash_statement(record, "[" * 100000)
        self.refused(shuttle.NOT_JSON, record)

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
            result = shuttle.read_record(record)
        self.assertEqual(swapped_after_open, [True])
        self.assertEqual(result.output_tail, "err-text\nout-text\n")
        data = record.read_bytes()
        self.assertEqual(result.record_sha256, hashlib.sha256(data).hexdigest())

    def test_statement_hash_mismatch(self):
        record = copy_set("build-done", self.root)
        (self.root / "slugify-r04.statement.kept").write_text('{"claim": "done"}')
        self.refused(shuttle.HASH_MISMATCH, record)

    def test_standard_output_hash_mismatch(self):
        record = copy_set("plain-exit-3", self.root)
        (self.root / "plain-r01.standard-output.kept").write_text("changed\n")
        self.refused(shuttle.HASH_MISMATCH, record)

    def test_standard_error_hash_mismatch(self):
        record = copy_set("plain-exit-3", self.root)
        with (self.root / "plain-r01.standard-error.kept").open("a") as handle:
            handle.write("more")
        self.refused(shuttle.HASH_MISMATCH, record)

    def test_kept_file_missing(self):
        record = copy_set("build-done", self.root)
        (self.root / "slugify-r04.statement.kept").unlink()
        self.refused(shuttle.KEPT_FILE_UNUSABLE, record)

    def test_kept_output_missing(self):
        record = copy_set("plain-exit-0", self.root)
        (self.root / "slugify-r02.standard-output.kept").unlink()
        self.refused(shuttle.KEPT_FILE_UNUSABLE, record)

    def test_kept_file_that_is_a_link(self):
        record = copy_set("build-done", self.root)
        kept = self.root / "slugify-r04.statement.kept"
        real = self.root / "elsewhere"
        shutil.move(kept, real)
        kept.symlink_to(real)
        self.refused(shuttle.KEPT_FILE_UNUSABLE, record)

    def test_record_gives_no_hash(self):
        def change(data):
            data["receipt"]["executor"]["statement_hash"] = {"state": "none", "value": None}

        self.refused(shuttle.MALFORMED, self.edit("build-done", change))

    def test_statement_too_large(self):
        record = copy_set("build-done", self.root)
        with mock.patch.object(shuttle, "STATEMENT_CAP", 10):
            self.refused(shuttle.KEPT_FILE_UNUSABLE, record)

    def test_statement_that_matches_but_is_not_json(self):
        record = copy_set("build-done", self.root)
        self.rehash_statement(record, "not json")
        self.refused(shuttle.NOT_JSON, record)


def a_call(root: Path, purpose: str = "command", **more) -> shuttle.Call:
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
    return shuttle.Call(**fields)


class Requests(TempCase):
    def test_the_accepted_versions_are_stated(self):
        self.assertEqual(shuttle.ACCEPTED_RECORD_VERSION, 12)
        self.assertEqual(shuttle.ACCEPTED_INPUT_VERSION, 1)
        self.assertEqual(shuttle.build_document(a_call(self.root))["format_version"], 1)

    def test_the_three_kinds(self):
        kinds = {p: shuttle.build_document(a_call(self.root, p))["kind"] for p in ("command", "role", "judge")}
        self.assertEqual(kinds, {"command": "plain", "role": "build", "judge": "judge"})

    def test_a_command_request(self):
        document = shuttle.build_document(a_call(self.root))
        self.assertEqual(document["executor"], {"name": "command", "settings": {"command": "/usr/bin/tool", "arguments": ["one", "two"]}})
        self.assertEqual(document["changes_to_place"], "not")
        self.assertEqual(document["place"], str(self.root / "place"))
        self.assertEqual(document["records_location"], str(self.root / "records"))
        self.assertEqual((document["request_id"], document["thread"], document["round"]), ("item-r01", "item", 1))
        for absent in ("instruction", "references", "reach", "statement_location"):
            self.assertNotIn(absent, document)

    def test_a_role_request_carries_instruction_references_reach_and_statement_place(self):
        reference_file = self.root / "role.md"
        reference_file.write_text("the role\n")
        call = a_call(
            self.root,
            "role",
            changes_to_place=True,
            instruction="do the work",
            references=(shuttle.make_reference("role", reference_file),),
            visible=(self.root / "seen",),
            statement_path=self.root / "statement.json",
        )
        document = shuttle.build_document(call)
        self.assertEqual(document["changes_to_place"], "allowed")
        self.assertEqual(document["instruction_hash"], shuttle.sha256_text("do the work"))
        self.assertEqual(
            document["references"],
            [{"name": "role", "path": str(reference_file), "hash": shuttle.sha256_file(reference_file), "size": 9, "hash_source": "caller"}],
        )
        self.assertEqual(document["reach"], {"visible": [str(self.root / "seen")]})
        self.assertEqual(document["statement_location"], str(self.root / "statement.json"))

    def test_unknown_purpose_is_refused(self):
        with self.assertRaises(ValueError):
            shuttle.build_document(a_call(self.root, "codex"))

    def test_request_id_must_be_a_plain_name(self):
        for bad in ("", "../x", "a/b", ".hidden", "a b", "-x"):
            with self.assertRaises(ValueError, msg=bad):
                shuttle.build_document(a_call(self.root, request_id=bad))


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
        result = shuttle.run(a_call(self.root), checkout, self.root / "documents")
        self.assertEqual((result.ending, result.exit_code), ("ended_by_itself", 3))
        self.assertEqual(result.output_tail, "err-text\nout-text\n")
        seen = json.loads((self.root / "seen.json").read_text())
        self.assertEqual(seen, json.loads((self.root / "documents/item-r01.json").read_text()))
        self.assertEqual(seen, shuttle.build_document(a_call(self.root)))

    def test_run_raises_a_refused_record(self):
        checkout = self.fake("copy", "build-done", "slugify-r04")
        original = shuttle.read_record

        def tamper(path):
            (path.parent / "item-r01.statement.kept").write_text("{}")
            return original(path)

        with mock.patch.object(shuttle, "read_record", tamper):
            with self.assertRaises(shuttle.RecordRefused) as caught:
                shuttle.run(a_call(self.root, "role"), checkout, self.root / "documents")
        self.assertEqual(caught.exception.kind, shuttle.HASH_MISMATCH)

    def test_a_record_already_there_is_not_taken_for_the_new_one(self):
        checkout = self.fake("refuse")
        (self.root / "records/item-r01.outcome.json").write_text("{}")
        with self.assertRaises(ValueError):
            shuttle.run(a_call(self.root), checkout, self.root / "documents")

    def test_no_record_when_shuttle_refuses(self):
        result = shuttle.run(a_call(self.root), self.fake("refuse"), self.root / "documents")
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
        result = shuttle.run(a_call(self.root), checkout, self.root / "documents", cap_seconds=3)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((result.ending, result.stopped_by_cap), ("no_record", True))
        self.assertIn("did not return within 3 seconds", result.reason_text)
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))

    def test_past_the_cap_shuttle_is_asked_to_stop_and_its_record_is_read(self):
        checkout = self.fake("term-writes-record", "plain-exit-3", "plain-r01")
        result = shuttle.run(a_call(self.root), checkout, self.root / "documents", cap_seconds=3)
        self.assertTrue((self.root / "pid.stopped").exists())
        self.assertEqual((result.ending, result.exit_code, result.stopped_by_cap), ("ended_by_itself", 3, True))

    def test_shuttle_that_ignores_the_request_is_forced_after_the_grace(self):
        checkout = self.fake("ignores-term")
        started = time.monotonic()
        result = shuttle.run(a_call(self.root), checkout, self.root / "documents", cap_seconds=3, grace_seconds=1)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual((result.ending, result.stopped_by_cap), ("no_record", True))
        self.assertTrue(self.gone(int((self.root / "pid").read_text())))

    def test_the_cap_follows_the_calls_own_limit(self):
        checkout = self.fake("sleep")
        started = time.monotonic()
        with mock.patch.object(shuttle, "CALL_MARGIN_SECONDS", 1):
            result = shuttle.run(a_call(self.root, time_limit_seconds=2), checkout, self.root / "documents")
        self.assertTrue(2.5 < time.monotonic() - started < 20)
        self.assertIn("did not return within 3 seconds", result.reason_text)

    def test_the_cap_is_apart_from_the_runs_own_limit(self):
        document = shuttle.build_document(a_call(self.root, time_limit_seconds=5))
        self.assertEqual(document["time_limit_seconds"], 5)
        self.assertNotIn("cap", json.dumps(document))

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
        result = shuttle.run(call, Path(os.environ["SHUTTLE_CHECKOUT"]), self.root / "documents")
        self.assertEqual((result.ending, result.exit_code, result.output_tail), ("ended_by_itself", 3, "out\n"))

    @unittest.skipUnless(os.environ.get("SHUTTLE_CHECKOUT"), "SHUTTLE_CHECKOUT is not set")
    def test_a_capped_run_through_the_real_shuttle_leaves_a_record_and_no_run_area(self):
        self.real_place()
        temporary = self.root / "tmp"
        temporary.mkdir()
        call = a_call(self.root, argv=["/usr/bin/sleep", "90"], time_limit_seconds=60)
        with mock.patch.dict(os.environ, {"TMPDIR": str(temporary)}):
            result = shuttle.run(call, Path(os.environ["SHUTTLE_CHECKOUT"]), self.root / "documents", cap_seconds=5)
        self.assertTrue(result.stopped_by_cap)
        self.assertNotEqual(result.ending, "no_record")
        self.assertTrue((self.root / "records/item-r01.outcome.json").is_file())
        self.assertEqual([p.name for p in temporary.glob("shuttle-run-area-*")], [])


class OnlyThisModuleTalksToShuttle(unittest.TestCase):
    WORDS = re.compile(
        r"format_version|record_version|records_location|fingerprint_|statement_hash|statement_location"
        r"|standard_output_kept|ended_by_itself|could_not_start|\"-m\", \"shuttle\"|refs/shuttle|\.outcome\.json"
    )

    def test_no_other_module_names_a_shuttle_field(self):
        for path in sorted((ROOT / "treadle").glob("*.py")):
            if path.name == "shuttle.py":
                continue
            self.assertIsNone(self.WORDS.search(path.read_text()), path.name)


if __name__ == "__main__":
    unittest.main()
