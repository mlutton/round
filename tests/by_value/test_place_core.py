"""The place decisions, tested on values: no disk and no process."""

import ast
import unittest
from pathlib import Path

from treadle.core import place as core

ROOT = Path(__file__).resolve().parents[2]
A = "a" * 40
B = "b" * 40


class FormTests(unittest.TestCase):
    def test_clone_folder_per_repository_form(self):
        self.assertEqual(core.clone_folder("repo:acme/widget"), "clones/repo/acme/widget.git")
        self.assertEqual(core.clone_folder("fixture:a/b"), "clones/fixture/a/b.git")

    def test_clone_folder_refuses_other_forms(self):
        for bad in ("acme/widget", "repo:acme", "fixture:../x", "fixture:/x", "repo:a/b/c", None, 3):
            self.assertIsInstance(core.clone_folder(bad), core.Refusal, bad)

    def test_a_fixture_and_a_repository_never_share_a_clone(self):
        self.assertNotEqual(core.clone_folder("repo:fixture/x"), core.clone_folder("fixture:x"))

    def test_remote_only_for_a_repository(self):
        self.assertEqual(core.remote_for("repo:acme/widget"), "https://github.com/acme/widget.git")
        self.assertEqual(core.remote_for("fixture:x").code, "no_remote")

    def test_reference_names_come_from_checked_ids(self):
        self.assertEqual(core.run_reference("r-1"), "refs/treadle/run/r-1")
        self.assertEqual(core.start_reference(A), f"refs/treadle/start/{A}")
        for bad in ("../x", "A", "a b", "", "a/b", "x" * 81, "a\nb"):
            self.assertIsInstance(core.run_reference(bad), core.Refusal, bad)
            self.assertIsInstance(core.place_folder(bad), core.Refusal, bad)
        self.assertIsInstance(core.start_reference("abc"), core.Refusal)


class SourceTests(unittest.TestCase):
    def test_each_of_the_three_sources(self):
        self.assertEqual(core.source_of({"fixture": "f/g"}), core.Source("fixture:f/g", None, "f/g"))
        place = {"repository": {"name": "repo:o/n", "commit": A}}
        self.assertEqual(core.source_of(place), core.Source("repo:o/n", A))
        outcome = {"outcome": {"path": "p", "sha256": "0" * 64, "closing_commit": B}}
        self.assertEqual(core.source_of(outcome, "repo:o/n"), core.Source("repo:o/n", B))

    def test_exactly_one_is_required(self):
        for place in ({}, {"fixture": None}, {"fixture": "f", "repository": {"name": "repo:o/n", "commit": A}}):
            self.assertEqual(core.source_of(place).code, "bad_place", place)

    def test_an_outcome_needs_the_repository_of_its_line(self):
        outcome = {"outcome": {"closing_commit": B}}
        self.assertEqual(core.source_of(outcome).code, "no_repository")
        self.assertIsInstance(core.source_of(outcome, "nonsense"), core.Refusal)

    def test_bad_fields_are_refused(self):
        self.assertIsInstance(core.source_of({"fixture": "../x"}), core.Refusal)
        self.assertIsInstance(core.source_of({"repository": {"name": "repo:o/n", "commit": "abc"}}), core.Refusal)
        self.assertIsInstance(core.source_of({"repository": "x"}), core.Refusal)
        self.assertIsInstance(core.source_of("x"), core.Refusal)


class CommandTests(unittest.TestCase):
    def test_a_place_is_init_then_fetch_of_one_commit(self):
        commands = core.place_commands("/s/clones/x.git", A)
        self.assertEqual(commands[0][0], "init")
        self.assertIn("--template=", commands[0])
        self.assertEqual(commands[1][-2:], ("/s/clones/x.git", A))
        self.assertNotIn("clone", [c[0] for c in commands])
        self.assertNotIn("worktree", [c[0] for c in commands])

    def test_a_closing_commit_is_fetched_by_id_into_our_own_reference(self):
        args = core.fetch_closing_args("/s/places/p", "run-1", B)
        self.assertEqual(args[-2:], ("/s/places/p", f"{B}:refs/treadle/run/run-1"))

    def test_bad_commit_or_run_id_gives_no_command(self):
        self.assertIsInstance(core.place_commands("/c", "main"), core.Refusal)
        self.assertIsInstance(core.fetch_closing_args("/p", "run-1", "refs/shuttle/freeze/x"), core.Refusal)
        self.assertIsInstance(core.fetch_closing_args("/p", "../x", A), core.Refusal)

    def test_git_is_run_isolated(self):
        self.assertIn("core.hooksPath=/dev/null", core.GIT_OPTIONS)


class GuardTests(unittest.TestCase):
    def test_the_guard_passes_only_the_closing_commit(self):
        self.assertIsNone(core.check_head(A, A))

    def test_the_guard_fires_when_the_head_is_not_the_closing_commit(self):
        refusal = core.check_head(B, A)
        self.assertEqual((refusal.kind, refusal.code), ("mismatch", "head_is_not_closing_commit"))
        self.assertEqual(core.check_head(None, A).code, "head_is_not_closing_commit")


class RemovalTests(unittest.TestCase):
    def test_a_folder_is_a_tree_and_a_link_or_file_is_unlinked(self):
        self.assertEqual(core.plan_removal("a", "folder"), core.Removal("a", "tree"))
        self.assertEqual(core.plan_removal("a", "link"), core.Removal("a", "unlink"))
        self.assertEqual(core.plan_removal("a", "other"), core.Removal("a", "unlink"))

    def test_removal_takes_only_a_checked_name(self):
        for name in ("..", "a/b", "/etc", ".", "A", "", None):
            self.assertIsInstance(core.plan_removal(name, "folder"), core.Refusal, name)
        self.assertEqual(core.plan_removal("a", "missing").code, "not_there")

    def test_a_folder_on_another_device_or_mount_is_never_entered(self):
        self.assertEqual(core.plan_entry("folder", 7, 7, 30, 30), "descend")
        self.assertEqual(core.plan_entry("folder", 8, 7, 30, 30).code, "other_device")
        self.assertEqual(core.plan_entry("folder", 7, 7, 31, 30).code, "other_mount")  # a bind mount: same device
        for kind in ("link", "other"):
            self.assertEqual(core.plan_entry(kind, 8, 7, None, None), "unlink")

    def test_an_unreadable_mount_id_refuses(self):
        self.assertEqual(core.plan_entry("folder", 7, 7, None, 30).code, "mount_unknown")
        self.assertEqual(core.plan_entry("folder", 7, 7, 30, None).code, "mount_unknown")

    def test_the_mount_id_is_read_from_fdinfo_text(self):
        self.assertEqual(core.parse_mount_id("pos:\t0\nflags:\t0\nmnt_id:\t42\nino:\t5\n"), 42)
        for text in ("", "pos: 0\n", "mnt_id: x\n", "mnt_id:\n"):
            self.assertIsNone(core.parse_mount_id(text))

    def test_a_folder_that_cannot_be_opened_names_which_one(self):
        from treadle.core import state_folder

        failed = state_folder.open_failure("/s/places", "EACCES", "Permission denied")
        self.assertEqual(core.refusal_for(failed, "places").code, "cannot_open_places")
        self.assertEqual(core.refusal_for(failed, "clones").code, "cannot_open_clones")
        self.assertIn("Permission denied", core.refusal_for(failed, "places").message)
        other = state_folder.open_failure("/s/places", "ELOOP", "x")  # a link or file: the helper's own code
        self.assertEqual(core.refusal_for(other, "places"), other)

    def test_a_reused_run_id_is_refused_unless_it_leads_to_the_same_commit(self):
        ref = "refs/treadle/run/a"
        self.assertIsNone(core.check_reference_unused(None, A, ref))
        self.assertIsNone(core.check_reference_unused(A, A, ref))  # a crashed keep repeated
        self.assertEqual(core.check_reference_unused(B, A, ref).code, "run_id_reused")

    def test_sweep_removes_what_is_not_kept(self):
        plan = core.plan_sweep([("a", "folder"), ("b", "folder"), ("c", "link")], keep={"b"})
        self.assertEqual(plan.remove, (core.Removal("a", "tree"), core.Removal("c", "unlink")))
        self.assertEqual(plan.left, ("b",))

    def test_sweep_needs_keep(self):
        with self.assertRaises(TypeError):
            core.plan_sweep([("a", "folder")])

    def test_sweep_leaves_a_name_that_is_not_ours(self):
        plan = core.plan_sweep([("Odd Name", "folder"), (".hidden", "folder")], keep=())
        self.assertEqual(plan.remove, ())
        self.assertEqual(plan.left, (".hidden", "Odd Name"))


class PurityTests(unittest.TestCase):
    ALLOWED = {"re", "dataclasses", "collections.abc", "treadle.core"}

    def test_the_core_imports_nothing_that_reaches_outside_the_process(self):
        tree = ast.parse((ROOT / "treadle" / "core" / "place.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        self.assertLessEqual(imported, self.ALLOWED)

    def test_the_core_calls_no_open_print_or_input(self):
        tree = ast.parse((ROOT / "treadle" / "core" / "place.py").read_text())
        called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertFalse(called & {"open", "print", "input", "exec", "eval", "__import__"})


if __name__ == "__main__":
    unittest.main()
