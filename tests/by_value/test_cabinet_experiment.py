import contextlib
import hashlib
import importlib.util
import io
import os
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
        for relative, text in (
            ("roles/builder/a.md", "alpha\n"),
            ("roles/builder/b.md", "bravo bravo\n"),
            ("models/example/c.md", "charlie\n"),
        ):
            path = self.cabinet / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)

    def variants(self):
        found = check_cabinet.build_variants(
            self.cabinet, Path("/p"), Path("/r"), Path("/s")
        )
        return {v["name"]: v for v in found}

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

    def test_a_relative_path_reference(self):
        references = self.variants()["a-relative-path"]["document"]["references"]
        self.assertEqual(references[0]["path"], "cabinet/roles/builder/a.md")
        self.assertEqual(references[0]["hash"], sha(b"alpha\n"))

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
        found = check_cabinet.build_variants(self.cabinet, Path("/p"), Path("/r"), Path("/s"))
        names = [v["name"] for v in found]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({v["group"] for v in found}, set("abcdefg"))
        ids = [v["document"]["request_id"] for v in found]
        self.assertEqual(len(ids), len(set(ids)))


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
