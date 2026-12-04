import contextlib
import hashlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "experiments/2026-12-02-cabinet/check_cabinet.py"

spec = importlib.util.spec_from_file_location("check_cabinet", SCRIPT)
check_cabinet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_cabinet)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CabinetCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.cabinet = Path(self.folder.name).resolve() / "cabinet"
        self.shuttle = Path(self.folder.name).resolve() / "shuttle"
        for relative, text in (
            ("roles/builder/a.md", "alpha\n"),
            ("roles/builder/b.md", "bravo bravo\n"),
            ("models/example/c.md", "charlie\n"),
        ):
            path = self.cabinet / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def variants(self):
        return {v["name"]: v for v in self.variant_list()}

    def variant_list(self):
        return check_cabinet.build_variants(
            self.cabinet, Path("/p"), Path("/r"), Path("/s"), self.shuttle
        )

    def ref(self, name, relative, text):
        return {
            "name": name,
            "path": str(self.cabinet / relative),
            "hash": sha(text.encode()),
            "size": len(text.encode()),
            "hash_source": check_cabinet.HASH_SOURCE,
        }


class FilesTests(CabinetCase):
    def test_files_are_listed_roles_first_then_models_sorted(self):
        listed = check_cabinet.cabinet_files(self.cabinet)
        self.assertEqual(
            [relative for relative, _ in listed],
            ["roles/builder/a.md", "roles/builder/b.md", "models/example/c.md"],
        )

    def test_the_real_cabinet_has_both_folders(self):
        listed = [r for r, _ in check_cabinet.cabinet_files(check_cabinet.CABINET)]
        self.assertTrue(any(r.startswith("roles/builder/") for r in listed))
        self.assertTrue(any(r.startswith("models/example/") for r in listed))

    def test_flat_name(self):
        self.assertEqual(check_cabinet.flat_name("roles/builder/rules.md"), "builder-rules.md")


class DocumentTests(CabinetCase):
    def test_whole_document_with_every_file_as_a_reference(self):
        document = self.variants()["a-all-files"]["document"]
        self.assertEqual(
            document,
            {
                "format_version": 1,
                "request_id": "cabinet-a-all-files",
                "records_location": "/r",
                "thread": "cabinet",
                "round": 1,
                "kind": "plain",
                "time_limit_seconds": 60,
                "place": "/p",
                "executor": {
                    "name": "command",
                    "settings": {"command": "/usr/bin/python3", "arguments": ["-B", "-c", "pass"]},
                },
                "changes_to_place": "not",
                "references": [
                    self.ref("builder-a.md", "roles/builder/a.md", "alpha\n"),
                    self.ref("builder-b.md", "roles/builder/b.md", "bravo bravo\n"),
                    self.ref("example-c.md", "models/example/c.md", "charlie\n"),
                ],
            },
        )

    def test_reversed_has_the_same_references_in_the_other_order(self):
        found = self.variants()
        self.assertEqual(
            found["a-all-files-reversed"]["document"]["references"],
            list(reversed(found["a-all-files"]["document"]["references"])),
        )

    def test_reach_documents(self):
        found = self.variants()
        self.assertEqual(
            found["b-reach-both-folders"]["document"]["reach"],
            {"visible": [str(self.cabinet / "roles/builder"), str(self.cabinet / "models/example")]},
        )
        self.assertEqual(
            found["b-reach-with-hash"]["document"]["reach"],
            {"visible": [str(self.cabinet / "roles/builder")], "hash": "0" * 64},
        )
        self.assertNotIn("references", found["b-reach-both-folders"]["document"])

    def test_relative_path_references(self):
        found = self.variants()
        not_there = found["a-relative-path-not-from-shuttle-folder"]["document"]["references"]
        self.assertEqual(not_there[0]["path"], "cabinet/roles/builder/a.md")
        self.assertEqual(not_there[0]["hash"], sha(b"alpha\n"))
        there = found["a-relative-path-from-shuttle-folder"]["document"]["references"]
        self.assertEqual(there[0]["path"], "../cabinet/roles/builder/a.md")
        self.assertEqual(there[0]["hash"], sha(b"alpha\n"))
        self.assertEqual(there[0]["size"], 6)

    def test_a_folder_as_a_reference(self):
        references = self.variants()["c-folder-as-reference"]["document"]["references"]
        self.assertEqual(
            references,
            [
                {
                    "name": "builder",
                    "path": str(self.cabinet / "roles/builder"),
                    "hash": sha(b""),
                    "size": 0,
                    "hash_source": check_cabinet.HASH_SOURCE,
                }
            ],
        )

    def test_wrong_hash_and_wrong_size_change_one_value_each(self):
        found = self.variants()
        right = self.ref("builder-a.md", "roles/builder/a.md", "alpha\n")
        wrong_hash = found["d-wrong-hash"]["document"]["references"]
        wrong_size = found["d-wrong-size"]["document"]["references"]
        self.assertEqual(wrong_hash, [dict(right, hash=sha(b"not this file"))])
        self.assertEqual(wrong_size, [dict(right, size=right["size"] + 1)])
        self.assertEqual(found["d-wrong-hash"]["role"], "control")

    def test_made_up_fields_are_controls(self):
        found = self.variants()
        document = found["e-folder-field"]["document"]
        self.assertEqual(document["cabinet"], {"role": "roles/builder", "role_hash": sha(b"folder")})
        self.assertEqual(found["e-top-level-hash"]["document"]["cabinet_hash"], sha(b"folder"))
        self.assertTrue(found["e-folder-in-reference"]["document"]["references"][0]["folder"])
        for name in ("e-folder-field", "e-folder-in-reference", "e-top-level-hash"):
            self.assertEqual(found[name]["role"], "control")

    def test_instruction_documents(self):
        found = self.variants()
        text = check_cabinet.INSTRUCTION
        build = found["f-build"]["document"]
        self.assertEqual(build["kind"], "build")
        self.assertEqual(build["instruction"], text)
        self.assertEqual(build["instruction_hash"], sha(text.encode()))
        self.assertEqual(build["statement_location"], "/s/build.statement")
        self.assertNotIn("statement_location", found["f-plain"]["document"])
        self.assertNotIn("statement_location", found["f-build-no-statement-location"]["document"])
        self.assertNotIn("instruction_hash", found["f-instruction-no-hash"]["document"])
        self.assertNotEqual(
            found["f-instruction-wrong-hash"]["document"]["instruction_hash"], sha(text.encode())
        )
        self.assertNotIn("instruction", found["f-no-instruction"]["document"])

    def test_duplicate_names(self):
        found = self.variants()
        a = self.ref("role", "roles/builder/a.md", "alpha\n")
        b = self.ref("role", "roles/builder/b.md", "bravo bravo\n")
        self.assertEqual(
            found["g-same-file-two-names"]["document"]["references"],
            [dict(a, name="role-a"), dict(a, name="role-b")],
        )
        self.assertEqual(found["g-two-files-one-name"]["document"]["references"], [a, b])
        self.assertEqual(found["g-two-files-one-name-reversed"]["document"]["references"], [b, a])
        self.assertEqual(found["g-same-reference-twice"]["document"]["references"], [a, a])

    def test_variant_names_are_unique_and_every_group_is_there(self):
        found = self.variant_list()
        names = [v["name"] for v in found]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({v["group"] for v in found}, set("abcdefgh"))
        ids = [v["document"]["request_id"] for v in found]
        self.assertEqual(len(ids), len(set(ids)))


class WholeTableTests(CabinetCase):
    """Every variant's whole document, label and place in the table, written out here by hand
    and not built with the script's own helpers."""

    def expected(self):
        c = self.cabinet
        text = "Read the files you were given, then end with a short report."

        def base(name):
            return {
                "format_version": 1,
                "request_id": f"cabinet-{name}",
                "records_location": "/r",
                "thread": "cabinet",
                "round": 1,
                "kind": "plain",
                "time_limit_seconds": 60,
                "place": "/p",
                "executor": {
                    "name": "command",
                    "settings": {"command": "/usr/bin/python3", "arguments": ["-B", "-c", "pass"]},
                },
                "changes_to_place": "not",
            }

        def ref(name, relative, body, path=None):
            return {
                "name": name,
                "path": path or str(c / relative),
                "hash": sha(body.encode()),
                "size": len(body.encode()),
                "hash_source": "computed by the experiment script",
            }

        a = ("builder-a.md", "roles/builder/a.md", "alpha\n")
        b = ("builder-b.md", "roles/builder/b.md", "bravo bravo\n")
        e = ("example-c.md", "models/example/c.md", "charlie\n")
        refs = [ref(*a), ref(*b), ref(*e)]
        slash = [ref(rel, rel, body) for _, rel, body in (a, b, e)]
        role_a = ref("role", "roles/builder/a.md", "alpha\n")
        role_b = ref("role", "roles/builder/b.md", "bravo bravo\n")
        ihash = sha(text.encode())
        roles = str(c / "roles/builder")
        models = str(c / "models/example")
        statement = {"build": "/s/build.statement", "judge": "/s/judge.statement"}

        def gate(name, command):
            return {"name": name, "command": command, "arguments": [], "limit_seconds": 10}

        table = [
            ("a-all-files", "a", "variant", {"references": refs}),
            ("a-all-files-reversed", "a", "variant", {"references": refs[::-1]}),
            ("a-slash-names", "a", "variant", {"references": slash}),
            ("a-no-hash-source", "a", "variant", {"references": [
                {k: v for k, v in refs[0].items() if k != "hash_source"}]}),
            ("a-relative-path-not-from-shuttle-folder", "a", "variant", {"references": [
                ref(*a, path="cabinet/roles/builder/a.md")]}),
            ("a-relative-path-from-shuttle-folder", "a", "variant", {"references": [
                ref(*a, path="../cabinet/roles/builder/a.md")]}),
            ("a-missing-file", "a", "variant", {"references": [
                ref(*a, path=str(c / "roles/builder/nothing.md"))]}),
            ("b-reach-both-folders", "b", "variant", {"reach": {"visible": [roles, models]}}),
            ("b-reach-cabinet-root", "b", "variant", {"reach": {"visible": [str(c)]}}),
            ("b-reach-relative", "b", "variant", {"reach": {"visible": ["cabinet/roles/builder"]}}),
            ("b-reach-missing", "b", "variant", {"reach": {"visible": [str(c / "roles/nobody")]}}),
            ("b-reach-a-file", "b", "variant", {"reach": {"visible": [str(c / "roles/builder/a.md")]}}),
            ("b-reach-with-hash", "b", "variant", {"reach": {"visible": [roles], "hash": "0" * 64}}),
            ("c-folder-as-reference", "c", "variant", {"references": [{
                "name": "builder", "path": roles, "hash": sha(b""), "size": 0,
                "hash_source": "computed by the experiment script"}]}),
            ("c-files-instead", "c", "change", {"references": refs}),
            ("d-wrong-hash", "d", "control", {"references": [dict(refs[0], hash=sha(b"not this file"))]}),
            ("d-wrong-size", "d", "control", {"references": [dict(refs[0], size=7)]}),
            ("e-folder-field", "e", "control", {"cabinet": {
                "role": "roles/builder", "role_hash": sha(b"folder")}}),
            ("e-folder-in-reference", "e", "control", {"references": [dict(refs[0], folder=True)]}),
            ("e-top-level-hash", "e", "control", {"cabinet_hash": sha(b"folder")}),
            ("f-plain", "f", "variant", {
                "instruction": text, "instruction_hash": ihash, "kind": "plain", "references": refs}),
            ("f-build", "f", "variant", {
                "instruction": text, "instruction_hash": ihash, "kind": "build",
                "references": refs, "statement_location": statement["build"]}),
            ("f-judge", "f", "variant", {
                "instruction": text, "instruction_hash": ihash, "kind": "judge",
                "references": refs, "statement_location": statement["judge"]}),
            ("f-build-no-statement-location", "f", "variant", {
                "instruction": text, "instruction_hash": ihash, "kind": "build", "references": refs}),
            ("f-plain-statement-location", "f", "variant", {
                "instruction": text, "instruction_hash": ihash, "references": refs,
                "statement_location": "/s/x.statement"}),
            ("f-instruction-no-hash", "f", "variant", {"instruction": text, "references": refs}),
            ("f-instruction-wrong-hash", "f", "control", {
                "instruction": text, "instruction_hash": sha(b"other"), "references": refs}),
            ("f-no-instruction", "f", "variant", {"references": refs}),
            ("f-build-no-instruction", "f", "variant", {
                "kind": "build", "references": refs, "statement_location": statement["build"]}),
            ("f-judge-no-instruction", "f", "variant", {
                "kind": "judge", "references": refs, "statement_location": statement["judge"]}),
            ("g-same-file-two-names", "g", "variant", {"references": [
                dict(role_a, name="role-a"), dict(role_a, name="role-b")]}),
            ("g-two-files-one-name", "g", "variant", {"references": [role_a, role_b]}),
            ("g-same-reference-twice", "g", "variant", {"references": [role_a, role_a]}),
            ("g-two-files-one-name-reversed", "g", "variant", {"references": [role_b, role_a]}),
            ("h-gate-says-yes", "h", "variant", {
                "references": refs, "gates": [gate("yes", "/usr/bin/true")]}),
            ("h-gate-says-no", "h", "variant", {
                "references": refs, "gates": [gate("no", "/usr/bin/false")]}),
        ]
        return [(n, g, r, dict(base(n), **changes)) for n, g, r, changes in table]

    def test_every_variant_is_exactly_what_is_written_here(self):
        built = self.variant_list()
        expected = self.expected()
        self.assertEqual([v["name"] for v in built], [n for n, _, _, _ in expected])
        for variant, (name, group, role, document) in zip(built, expected):
            with self.subTest(name):
                self.assertEqual(variant["group"], group)
                self.assertEqual(variant["role"], role)
                self.assertEqual(variant["document"], document)

    def test_the_right_hash_controls_all_differ_from_the_files(self):
        for variant in self.variant_list():
            if variant["role"] == "control" and variant["group"] == "d":
                refs = variant["document"]["references"]
                self.assertNotEqual(refs[0], self.ref("builder-a.md", "roles/builder/a.md", "alpha\n"))


class AnswerTests(unittest.TestCase):
    def test_accepted(self):
        text = "id\ncheck: no refusal found\ncheck: passing is not a promise\n"
        answer = check_cabinet.parse_check_output(text)
        self.assertTrue(answer["accepted"])
        self.assertTrue(answer["ran"])

    def test_refused(self):
        line = '{"receipt": {"ending": {"reason_text": {"state": "value", "value": "why"}}}}'
        answer = check_cabinet.parse_check_output(f"id\n{line}\ncheck: refused: unknown_field\n")
        self.assertFalse(answer["accepted"])
        self.assertEqual(answer["reason"], "unknown_field")
        self.assertEqual(answer["text"], "why")

    def test_no_answer_line_is_not_a_refusal(self):
        answer = check_cabinet.parse_check_output("python3: No module named shuttle\n")
        self.assertFalse(answer["ran"])
        self.assertFalse(answer["accepted"])
        self.assertIsNone(answer["reason"])

    def test_tidy_names_no_machine_path(self):
        cabinet = Path("/some/where/cabinet")
        self.assertEqual(
            check_cabinet.tidy("reach.visible '/some/where/cabinet/roles/x' does not exist", cabinet),
            "reach.visible '<cabinet>/roles/x' does not exist",
        )

    def test_a_check_that_times_out_could_not_run(self):
        error = subprocess.TimeoutExpired(["x"], check_cabinet.CHECK_TIMEOUT_SECONDS)
        with mock.patch.object(check_cabinet.subprocess, "run", side_effect=error) as run:
            answer = check_cabinet.run_check(Path("/shuttle"), Path("/doc.json"))
        self.assertEqual(run.call_args.kwargs["timeout"], 120)
        self.assertEqual(answer["could_not_run"], "timed out")
        self.assertFalse(answer["accepted"])
        self.assertIsNone(answer["reason"])
        row = dict(answer, name="w", role="variant", note="k")
        self.assertEqual(
            check_cabinet.table([row]).splitlines()[-1],
            "| w | k | check could not run: timed out |",
        )

    def test_table_rows(self):
        rows = [
            {"name": "x", "role": "variant", "note": "n", "accepted": True,
             "reason": None, "text": None, "could_not_run": None},
            {"name": "y", "role": "control", "note": "m", "accepted": False,
             "reason": "unknown_field", "text": "unknown field: z", "could_not_run": None},
            {"name": "w", "role": "change", "note": "k", "accepted": False,
             "reason": None, "text": None, "could_not_run": "boom"},
        ]
        self.assertEqual(
            check_cabinet.table(rows),
            "| variant | what the document does | answer |\n"
            "|---|---|---|\n"
            "| x | n | accepted |\n"
            "| y (control) | m | refused: unknown_field (unknown field: z) |\n"
            "| w (change) | k | check could not run: boom |",
        )


class MainTests(unittest.TestCase):
    def run_main(self, shuttle_folder, out):
        err = io.StringIO()
        with mock.patch.dict(os.environ, {"SHUTTLE_CHECKOUT": str(shuttle_folder)}):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = check_cabinet.main(["check_cabinet.py", str(out)])
        return code, err.getvalue()

    def test_folder_without_shuttle_exits_2_before_building(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "out"
            code, message = self.run_main(folder, out)
            self.assertEqual(code, 2)
            self.assertIn("no Shuttle package", message)
            self.assertFalse(out.exists())

    def test_checks_that_could_not_run_exit_1_and_say_so(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "fake" / "shuttle"
            package.mkdir(parents=True)
            (package / "__main__.py").write_text("")
            out = Path(folder) / "out"
            stand_in = {
                "accepted": False, "reason": None, "text": None, "output": "boom",
                "exit_code": 1, "could_not_run": "boom", "ran": False,
            }
            with mock.patch.object(check_cabinet, "run_check", return_value=stand_in):
                code, _ = self.run_main(package.parent, out)
            self.assertEqual(code, 1)
            results = (out / "results.md").read_text()
            self.assertTrue(results.startswith(check_cabinet.NOT_A_RESULT))
            self.assertIn("check could not run: boom", results)
            self.assertNotIn("refused: None", results)

    def test_a_refusal_alone_exits_0(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder) / "fake" / "shuttle"
            package.mkdir(parents=True)
            (package / "__main__.py").write_text("")
            out = Path(folder) / "out"
            stand_in = {
                "accepted": False, "reason": "unknown_field", "text": "t", "output": "",
                "exit_code": 0, "could_not_run": None, "ran": True,
            }
            with mock.patch.object(check_cabinet, "run_check", return_value=stand_in):
                code, _ = self.run_main(package.parent, out)
            self.assertEqual(code, 0)
            self.assertFalse((out / "results.md").read_text().startswith("NOT A RESULT"))

    def test_wrong_arguments_exit_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(check_cabinet.main(["check_cabinet.py"]), 2)


if __name__ == "__main__":
    unittest.main()
