"""`checks/all.sh` on a copy of the repository in a temporary folder: a stage that runs no tests
fails with its name (unittest of Python 3.11 exits 0 after running nothing), and an argument is
refused. The copy holds only the package, the tests and the script, so it is small."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class CheckCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.copy = Path(self.tmp.name) / "copy"
        self.copy.mkdir()
        ignore = shutil.ignore_patterns("__pycache__")
        for name in ("treadle", "tests", "checks"):
            shutil.copytree(ROOT / name, self.copy / name, ignore=ignore)
        # The copy must not hold this file: a stage that ran the whole suite there would run it again.
        (self.copy / "tests" / "by_value" / Path(__file__).name).unlink()

    def run_check(self, *args):
        env = {"PATH": os.environ["PATH"], "PYTHON": sys.executable}
        return subprocess.run(
            [str(self.copy / "checks" / "all.sh"), *args], cwd=self.copy, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    def test_a_core_check_file_that_is_not_found_fails_the_core_stage(self):
        tests = self.copy / "tests" / "by_value"
        (tests / "test_the_core_has_no_effects.py").rename(tests / "the_core_has_no_effects.py")
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("core: failed", done.stdout)
        self.assertIn("check: failed: core", done.stdout)

    def test_an_argument_is_refused_with_exit_3(self):
        done = self.run_check("--fix")
        self.assertEqual(done.returncode, 3)
        self.assertIn("usage", done.stdout)


if __name__ == "__main__":
    unittest.main()
