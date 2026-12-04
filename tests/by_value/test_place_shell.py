"""Clones and places on real disk, with git. No Shuttle and no network: a closing commit is made
the way Shuttle does, by hand in a place."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from treadle.core import ledger as ledger_core
from treadle.core import place as core
from treadle.shell import place

ROOT = Path(__file__).resolve().parents[2]
REPO = "repo:acme/widget"


def git(folder, *args, env=None):
    full = ledger_core.git_environment(os.environ, os.devnull)
    full.update(env or {})
    return subprocess.run(
        ["git", *ledger_core.GIT_OPTIONS, *args], cwd=folder, env=full, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ).stdout.strip()


def close(folder, name, text, ref=True):
    """Make a closing commit in a place the way Shuttle does: the files as they are, child of HEAD."""
    (Path(folder) / name).write_text(text)
    before = git(folder, "rev-parse", "HEAD")
    git(folder, "add", "--force", "--all")
    tree = git(folder, "write-tree")
    after = git(folder, "commit-tree", tree, "-p", before, "-m", "closing")
    if ref:
        git(folder, "update-ref", "refs/shuttle/freeze/" + name, after)
    return after


class Base(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.items = self.root / "items"
        (self.items / "fx").mkdir(parents=True)
        (self.items / "fx" / "hello.txt").write_text("hello\n")
        run = self.items / "fx" / "run"
        run.write_text("#!/bin/sh\n")
        run.chmod(0o755)

    def first(self, place_id="p1"):
        return place.first_place(self.state, place_id, {"fixture": "fx"}, self.items)


class FirstPlaceTests(Base):
    def test_a_fixture_gives_a_clone_of_its_own_and_a_place(self):
        folder, commit = self.first()
        self.assertEqual(folder, self.state / "places" / "p1")
        self.assertEqual(git(folder, "rev-parse", "HEAD"), commit)
        self.assertEqual((folder / "hello.txt").read_text(), "hello\n")
        self.assertEqual((folder / "run").stat().st_mode & 0o777, 0o755)
        clone = self.state / "clones" / "fixture" / "fx.git"
        self.assertEqual(git(clone, "rev-parse", f"{core.START_REFERENCE}{commit}"), commit)

    def test_the_same_files_give_the_same_commit(self):
        _, one = self.first("p1")
        _, two = self.first("p2")
        self.assertEqual(one, two)

    def test_a_place_shows_no_reference_and_no_other_commit(self):
        folder, commit = self.first()
        self.assertEqual(git(folder, "for-each-ref"), "")
        self.assertEqual(git(folder, "rev-list", "--all"), commit)

    def test_a_repository_commit_is_fetched_into_its_clone(self):
        upstream = self.root / "upstream"
        upstream.mkdir()
        git(upstream, *core.init_args())
        (upstream / "a.txt").write_text("a\n")
        git(upstream, "add", "-A")
        git(upstream, "commit", "-q", "-m", "one")
        start = git(upstream, "rev-parse", "HEAD")
        folder, commit = place.first_place(
            self.state, "p1", {"repository": {"name": REPO, "commit": start}}, self.items, remote=str(upstream)
        )
        self.assertEqual(commit, start)
        self.assertEqual((folder / "a.txt").read_text(), "a\n")
        self.assertEqual(git(folder, "for-each-ref"), "")

    def test_a_place_id_is_never_reused(self):
        self.first("p1")
        with self.assertRaises(FileExistsError):
            self.first("p1")

    def test_a_bad_fixture_is_refused(self):
        with self.assertRaises(place.PlaceError):
            place.first_place(self.state, "p1", {"fixture": "nothing"}, self.items)


class NextPlaceTests(Base):
    def next_after(self, change, ref):
        folder, base = self.first()
        closing = close(folder, "out.txt", "changed\n", ref) if change else base
        reference = place.keep_closing(self.state, "fixture:fx", "p1", "run-1", closing)
        clone = self.state / "clones" / "fixture" / "fx.git"
        self.assertEqual(git(clone, "rev-parse", reference), closing)
        again = place.next_place(self.state, "fixture:fx", "p2", closing)
        self.assertEqual(git(again, "rev-parse", "HEAD"), closing)
        return again, closing, base

    def test_a_run_that_changed_nothing_gives_the_next_place(self):
        again, closing, base = self.next_after(False, False)
        self.assertEqual(closing, base)
        self.assertEqual((again / "hello.txt").read_text(), "hello\n")

    def test_a_run_that_changed_something_gives_the_next_place(self):
        again, closing, base = self.next_after(True, True)
        self.assertNotEqual(closing, base)
        self.assertEqual((again / "out.txt").read_text(), "changed\n")

    def test_the_closing_commit_needs_no_reference_in_the_place(self):
        again, closing, _ = self.next_after(True, False)
        self.assertEqual((again / "out.txt").read_text(), "changed\n")

    def test_the_next_place_shows_nothing_of_another_attempt(self):
        folder, base = self.first("p1")
        other, _ = self.first("p2")
        mine = close(folder, "out.txt", "mine\n")
        theirs = close(other, "out.txt", "theirs\n")
        place.keep_closing(self.state, "fixture:fx", "p1", "run-1", mine)
        place.keep_closing(self.state, "fixture:fx", "p2", "run-2", theirs)
        again = place.next_place(self.state, "fixture:fx", "p3", mine)
        self.assertEqual(git(again, "for-each-ref"), "")
        self.assertEqual(git(again, "rev-list", "--all").split(), [mine, base])
        self.assertEqual(git(again, "rev-list", "HEAD").split(), [mine, base])
        probe = subprocess.run(["git", "-C", str(again), "cat-file", "-e", theirs], capture_output=True)
        self.assertNotEqual(probe.returncode, 0)

    def test_the_guard_fires_when_the_record_names_a_commit_the_place_lacks(self):
        folder, _ = self.first()
        close(folder, "out.txt", "changed\n")
        with self.assertRaises(place.PlaceError) as caught:
            place.keep_closing(self.state, "fixture:fx", "p1", "run-1", "c" * 40)
        self.assertEqual(caught.exception.refusal.kind, "failed")
        clone = self.state / "clones" / "fixture" / "fx.git"
        self.assertEqual(git(clone, "for-each-ref", "refs/treadle/run"), "")

    def test_the_guard_fires_when_the_reference_does_not_lead_to_the_closing_commit(self):
        folder, base = self.first()
        closing = close(folder, "out.txt", "changed\n")
        place.keep_closing(self.state, "fixture:fx", "p1", "run-1", closing)
        # the same run id and another commit: git refuses to move the reference
        later = close(folder, "more.txt", "more\n")
        with self.assertRaises(place.PlaceError):
            place.keep_closing(self.state, "fixture:fx", "p1", "run-1", later)
        clone = self.state / "clones" / "fixture" / "fx.git"
        self.assertEqual(git(clone, "rev-parse", "refs/treadle/run/run-1"), closing)

    def test_an_unknown_closing_commit_gives_no_place(self):
        self.first()
        with self.assertRaises(place.PlaceError):
            place.next_place(self.state, "fixture:fx", "p2", "d" * 40)
        self.assertFalse((self.state / "places" / "p2").exists())


class ReadBackGuardTests(Base):
    def test_the_read_back_refuses_a_reference_that_leads_elsewhere(self):
        from unittest import mock

        folder, _ = self.first()
        closing = close(folder, "out.txt", "changed\n")
        real = place._git

        def lying(cwd, *args, **kwargs):
            out = real(cwd, *args, **kwargs)
            return "e" * 40 if args[0] == "rev-parse" else out

        with mock.patch.object(place, "_git", lying):
            with self.assertRaises(place.PlaceError) as caught:
                place.keep_closing(self.state, "fixture:fx", "p1", "run-1", closing)
        self.assertEqual(caught.exception.refusal.code, "head_is_not_closing_commit")


class RelativePathTests(Base):
    def test_a_relative_state_and_items_folder_work(self):
        here = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, here)
        folder, commit = place.first_place(Path("state"), "r1", {"fixture": "fx"}, Path("items"))
        close(folder, "out.txt", "x\n")
        closing = git(folder, "rev-parse", "HEAD") if False else commit
        place.keep_closing(Path("state"), "fixture:fx", "r1", "run-1", closing)
        again = place.next_place(Path("state"), "fixture:fx", "r2", closing)
        self.assertEqual(git(again, "rev-parse", "HEAD"), closing)

    def test_the_fixture_clone_keeps_no_scratch_index(self):
        self.first()
        clone = self.state / "clones" / "fixture" / "fx.git"
        self.assertEqual([n for n in os.listdir(clone) if n.startswith("index") or n == "treadle-index"], [])


class RemovalTests(Base):
    def test_the_finished_place_is_deleted(self):
        folder, _ = self.first()
        place.remove_place(self.state, "p1")
        self.assertFalse(os.path.lexists(folder))

    def test_a_link_planted_as_a_place_is_unlinked_not_followed(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n")
        (self.state / "places").mkdir()
        os.symlink(outside, self.state / "places" / "evil")
        place.remove_place(self.state, "evil")
        self.assertFalse(os.path.lexists(self.state / "places" / "evil"))
        self.assertEqual((outside / "keep.txt").read_text(), "keep\n")

    def test_a_link_inside_a_place_is_not_followed(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n")
        folder, _ = self.first()
        os.symlink(outside, folder / "trap")
        place.remove_place(self.state, "p1")
        self.assertFalse(os.path.lexists(folder))
        self.assertEqual((outside / "keep.txt").read_text(), "keep\n")

    def test_the_sweep_does_not_follow_links_and_keeps_the_alive(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep\n")
        self.first("old-1")
        self.first("alive")
        os.symlink(outside, self.state / "places" / "evil")
        os.symlink(outside / "keep.txt", self.state / "places" / "evil-file")
        plan = place.sweep(self.state, keep={"alive"})
        self.assertEqual(sorted(r.name for r in plan.remove), ["evil", "evil-file", "old-1"])
        self.assertEqual(sorted(os.listdir(self.state / "places")), ["alive"])
        self.assertEqual((outside / "keep.txt").read_text(), "keep\n")

    def test_the_sweep_leaves_a_name_that_is_not_ours(self):
        self.first("old-1")
        (self.state / "places" / "Not Ours").mkdir()
        plan = place.sweep(self.state)
        self.assertEqual(plan.left, ("Not Ours",))
        self.assertTrue((self.state / "places" / "Not Ours").is_dir())

    def test_a_places_folder_that_is_a_link_is_refused(self):
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "victim").mkdir()
        os.symlink(outside, self.state / "places")
        with self.assertRaises(place.PlaceError):
            place.sweep(self.state)
        with self.assertRaises(place.PlaceError):
            place.remove_place(self.state, "victim")
        self.assertTrue((outside / "victim").is_dir())

    def test_a_name_that_climbs_out_is_refused(self):
        self.first()
        outside = self.root / "outside"
        outside.mkdir()
        for name in ("..", "../outside", "p1/x"):
            with self.assertRaises(place.PlaceError):
                place.remove_place(self.state, name)
        self.assertTrue(outside.is_dir())


class CommandTests(Base):
    def test_the_place_command_still_makes_a_place_with_a_base_commit(self):
        item = self.root / "item.json"
        item.write_text((ROOT / "tests/data/item-minimal.json").read_text())
        (self.root / "fixture").mkdir()
        (self.root / "fixture" / "run").write_text("#!/bin/sh\n")
        (self.root / "fixture" / "run").chmod(0o755)
        results = [
            subprocess.run(
                [sys.executable, "-m", "treadle", "place", str(item), str(self.root / name)],
                cwd=ROOT, env=dict(os.environ, GIT_DIR=str(self.root / "unrelated.git"), GIT_AUTHOR_NAME="caller"),
                check=True, capture_output=True, text=True,
            ).stdout.strip()
            for name in ("one", "two")
        ]
        self.assertRegex(results[0], r"^[a-f0-9]{40}$")
        self.assertEqual(results[0], results[1])
        self.assertEqual((self.root / "one" / "run").stat().st_mode & 0o777, 0o755)
        self.assertEqual(git(self.root / "one", "for-each-ref"), "")


if __name__ == "__main__":
    unittest.main()
