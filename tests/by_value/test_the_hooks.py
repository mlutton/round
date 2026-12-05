"""The commit hooks in `.githooks/`, run by real `git commit` in a temporary repository.

The private-text scan is a stand-in script that fails when its input holds a marker word. The
hooks find it through the git config key `treadle.privateScan`, as in real use. Global and system
git configuration are switched off and identities are explicit, so nothing depends on the machine.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOOKS = ROOT / ".githooks"
MARKER = "FORBIDDENWORD"
NOREPLY = "1+someone@users.noreply.github.com"
STAND_IN = f"""#!/bin/sh
# stand-in scan: reads standard input ("-") and fails when it holds the marker word
if grep -q {MARKER}; then
    echo "stand-in scan: hit" >&2
    exit 1
fi
exit 0
"""


class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        self.scan = base / "scan.sh"
        self.scan.write_text(STAND_IN)
        self.scan.chmod(0o755)
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(base),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        self.git("init", "-q")
        self.git("config", "user.name", "Someone")
        self.git("config", "user.email", NOREPLY)
        self.git("config", "core.hooksPath", str(HOOKS))
        self.git("config", "treadle.privateScan", str(self.scan))

    def git(self, *args, env=None, check=True):
        full = dict(self.env, **(env or {}))
        done = subprocess.run(
            ["git", *args], cwd=self.repo, env=full, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if check and done.returncode != 0:
            raise AssertionError(f"git {args} failed: {done.stdout}")
        return done

    def write(self, name, text):
        (self.repo / name).write_text(text)

    def commit(self, message="a change", env=None):
        return self.git("commit", "-q", "-m", message, env=env, check=False)

    def test_a_clean_commit_passes(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        self.assertEqual(self.commit().returncode, 0)

    def test_a_user_email_that_is_not_noreply_is_refused(self):
        self.git("config", "user.email", "someone@example.com")
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = self.commit()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no-reply", done.stdout)

    def test_an_author_override_to_another_address_is_refused(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = self.commit(env={"GIT_AUTHOR_EMAIL": "other@users.noreply.github.com"})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("AUTHOR", done.stdout)

    def test_a_committer_override_to_another_address_is_refused(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = self.commit(env={"GIT_COMMITTER_EMAIL": "other@example.com"})
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("COMMITTER", done.stdout)

    def test_a_staged_marker_is_refused_though_the_working_copy_is_clean(self):
        self.write("a.txt", f"{MARKER}\n")
        self.git("add", "a.txt")
        self.write("a.txt", "fine\n")
        done = self.commit()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("a.txt", done.stdout)

    def test_a_clean_staged_file_passes_though_the_working_copy_has_the_marker(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        self.write("a.txt", f"{MARKER}\n")
        self.assertEqual(self.commit().returncode, 0)

    def test_a_deleted_file_is_not_scanned(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        self.assertEqual(self.commit().returncode, 0)
        self.git("rm", "-q", "a.txt")
        self.assertEqual(self.commit("remove it").returncode, 0)

    def staged_marker_named(self, name):
        self.write("x.txt", "fine\n")
        self.write(name, f"{MARKER}\n")
        self.git("add", "--", "x.txt", name)

    def assert_refused_for_name(self, name):
        self.staged_marker_named(name)
        done = self.commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_a_name_with_a_double_quote_is_scanned(self):
        self.assert_refused_for_name('q"uote.txt')

    def test_a_name_with_a_backslash_is_scanned(self):
        self.assert_refused_for_name("back\\slash.txt")

    def test_a_name_with_a_tab_is_scanned(self):
        self.assert_refused_for_name("tab\tname.txt")

    def test_a_name_with_a_newline_is_scanned(self):
        self.assert_refused_for_name("new\nline.txt")

    def test_a_name_with_glob_characters_beside_a_clean_file_is_scanned(self):
        self.assert_refused_for_name("[x].txt")

    def test_a_name_that_reads_as_a_stage_of_another_file_is_scanned(self):
        self.write("x", "fine\n")
        self.git("add", "x")
        self.assertEqual(self.commit().returncode, 0)
        self.write("0:x", f"{MARKER}\n")
        self.git("add", "--", "0:x")
        done = self.commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_a_clean_file_named_like_a_stage_passes(self):
        self.write("x", "fine\n")
        self.write("1:x", "fine\n")
        self.git("add", "--", "x", "1:x")
        done = self.commit()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_renamed_file_with_a_marker_is_refused(self):
        self.write("a.txt", "fine fine fine fine\nmore text here\n")
        self.git("add", "a.txt")
        self.assertEqual(self.commit().returncode, 0)
        self.git("mv", "a.txt", "b.txt")
        self.write("b.txt", f"fine fine fine fine\nmore text here\n{MARKER}\n")
        self.git("add", "b.txt")
        self.assertNotEqual(self.commit().returncode, 0)

    def run_pre_commit(self):
        return subprocess.run(
            [str(HOOKS / "pre-commit")], cwd=self.repo, env=dict(self.env), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    def test_a_staged_file_that_cannot_be_read_is_refused(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        blob = self.git("rev-parse", ":a.txt").stdout.strip()
        (self.repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("cannot read", done.stdout)

    def test_a_symlink_replaced_by_a_file_with_the_marker_is_refused(self):
        os.symlink("elsewhere", self.repo / "l")
        self.git("add", "l")
        self.assertEqual(self.commit().returncode, 0)
        (self.repo / "l").unlink()
        self.write("l", f"{MARKER}\n")
        self.git("add", "l")
        self.assertNotEqual(self.run_pre_commit().returncode, 0)

    def test_a_file_replaced_by_a_symlink_whose_target_has_the_marker_is_refused(self):
        self.write("l", "fine\n")
        self.git("add", "l")
        self.assertEqual(self.commit().returncode, 0)
        (self.repo / "l").unlink()
        os.symlink(MARKER, self.repo / "l")
        self.git("add", "l")
        self.assertNotEqual(self.run_pre_commit().returncode, 0)

    def test_a_staged_submodule_is_refused_and_the_message_says_why(self):
        self.git("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",sub")
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("submodule is not scanned", done.stdout)

    def test_a_submodule_that_configuration_says_to_ignore_is_still_refused(self):
        self.git("config", "diff.ignoreSubmodules", "all")
        self.git("update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",sub")
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("submodule is not scanned", done.stdout)

    def test_configuration_for_relative_paths_leaves_no_entry_out(self):
        (self.repo / "sub").mkdir()
        self.write("a.txt", f"{MARKER}\n")
        self.git("add", "a.txt")
        self.git("config", "diff.relative", "true")
        done = subprocess.run(
            [str(HOOKS / "pre-commit")], cwd=self.repo / "sub", env=dict(self.env), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_a_replace_ref_does_not_change_what_is_scanned(self):
        self.write("clean.txt", "fine\n")
        clean = self.git("hash-object", "-w", "clean.txt").stdout.strip()
        self.write("a.txt", f"{MARKER}\n")
        self.git("add", "a.txt")
        self.git("replace", self.git("rev-parse", ":a.txt").stdout.strip(), clean)
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)

    def test_a_replaced_head_commit_does_not_hide_a_staged_file(self):
        self.write("base.txt", "base\n")
        self.git("add", "base.txt")
        self.assertEqual(self.commit("base").returncode, 0)
        self.write("a.txt", f"{MARKER}\n")
        self.git("add", "a.txt")
        tree = self.git("write-tree").stdout.strip()
        stand_in = self.git("commit-tree", tree, "-m", "stand in").stdout.strip()
        self.git("replace", "HEAD", stand_in)
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("a.txt", done.stdout)

    def test_a_staged_tag_id_is_refused_though_the_blob_it_points_at_is_clean(self):
        self.write("clean.txt", "fine\n")
        blob = self.git("hash-object", "-w", "clean.txt").stdout.strip()
        self.git("tag", "-a", "-m", MARKER, "t", blob)
        tag = self.git("rev-parse", "refs/tags/t").stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", f"100644,{tag},a.txt")
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("not a blob", done.stdout)

    def test_an_unmerged_entry_is_refused_with_its_status_and_name(self):
        self.write("a.txt", "fine\n")
        blob = self.git("hash-object", "-w", "a.txt").stdout.strip()
        stages = "".join(f"100644 {blob} {stage}\ta.txt\n" for stage in (1, 2, 3))
        subprocess.run(
            ["git", "update-index", "--index-info"], cwd=self.repo, env=dict(self.env),
            input=stages, text=True, check=True,
        )
        done = self.run_pre_commit()
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("'U'", done.stdout)
        self.assertIn("a.txt", done.stdout)

    def test_a_binary_staged_file_is_refused_by_a_scan_that_refuses_it(self):
        self.scan.write_text("#!/bin/sh\ncat >/dev/null\nexit 3\n")
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        self.assertNotEqual(self.commit().returncode, 0)

    def test_pre_commit_alone_refuses_with_the_key_unset(self):
        self.git("config", "--unset", "treadle.privateScan")
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = subprocess.run(
            [str(HOOKS / "pre-commit")], cwd=self.repo, env=dict(self.env), text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("treadle.privateScan", done.stdout)

    def side_branch_with(self, text):
        """Commit a.txt on a side branch (hooks off), then a different file on main."""
        self.write("base.txt", "base\n")
        self.git("add", "base.txt")
        self.assertEqual(self.commit("base").returncode, 0)
        self.git("checkout", "-q", "-b", "side")
        self.write("a.txt", text)
        self.git("add", "a.txt")
        self.git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "side")
        self.git("checkout", "-q", "-")
        self.write("b.txt", "main\n")
        self.git("add", "b.txt")
        self.assertEqual(self.commit("main").returncode, 0)

    def test_a_merge_bringing_in_a_marker_is_refused(self):
        self.side_branch_with(f"{MARKER}\n")
        done = self.git("merge", "--no-edit", "side", check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("a.txt", done.stdout)

    def test_a_merge_with_a_clean_file_passes(self):
        self.side_branch_with("fine\n")
        self.assertEqual(self.git("merge", "--no-edit", "side", check=False).returncode, 0)

    def test_a_merge_with_a_user_email_that_is_not_noreply_is_refused(self):
        self.side_branch_with("fine\n")
        self.git("config", "user.email", "someone@example.com")
        done = self.git("merge", "--no-edit", "side", check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("no-reply", done.stdout)

    def test_a_marker_in_the_message_is_refused(self):
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = self.commit(f"a change {MARKER}")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("message", done.stdout)

    def test_an_unset_key_is_refused(self):
        self.git("config", "--unset", "treadle.privateScan")
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = self.commit()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("treadle.privateScan", done.stdout)

    def test_a_key_naming_a_missing_file_is_refused(self):
        self.git("config", "treadle.privateScan", str(self.scan) + ".missing")
        self.write("a.txt", "fine\n")
        self.git("add", "a.txt")
        done = self.commit()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("treadle.privateScan", done.stdout)

    def test_the_message_hook_alone_refuses_with_the_key_unset(self):
        self.git("config", "--unset", "treadle.privateScan")
        message = self.repo / "msg"
        message.write_text("fine\n")
        done = subprocess.run(
            [str(HOOKS / "commit-msg"), str(message)], cwd=self.repo,
            env=dict(self.env), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("treadle.privateScan", done.stdout)


if __name__ == "__main__":
    unittest.main()
