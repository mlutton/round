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
