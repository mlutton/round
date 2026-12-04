"""`checks/all.sh` on a copy of the repository in a temporary folder: a stage that runs no tests
fails with its name (whatever unittest itself exits with), an argument is
refused, each listed Python gets a pass and a missing one is never skipped. The copy holds only
the package, the tests and the script, so it is small. The last class reads the real repository:
the workflow, the version list and the stated minimum agree."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MINE = "%d.%d" % sys.version_info[:2]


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
        # The running Python need not be one the repository lists.
        self.list_versions(MINE)

    def run_check(self, *args, one_python=True, path=None):
        env = {"PATH": path or os.environ["PATH"], "PYTHON": sys.executable}
        if one_python:
            env["TREADLE_CHECK_ONE_PYTHON"] = "1"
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

    def list_versions(self, *versions):
        (self.copy / "checks" / "python-versions").write_text("".join(v + "\n" for v in versions))

    def small_suite(self, body):
        """Replace the copy's tests with the two named stage files, so a pass costs nothing."""
        tests = self.copy / "tests" / "by_value"
        shutil.rmtree(tests)
        tests.mkdir()
        for name in ("test_every_import_resolves.py", "test_the_core_has_no_effects.py"):
            (tests / name).write_text(
                "import os, unittest\n\n\nclass T(unittest.TestCase):\n"
                f"    def test_it(self):\n        {body}\n"
            )

    def stand_in(self, version):
        """A `pythonX.Y` that answers the version probe as that version, marks the tests it runs
        and otherwise is this interpreter."""
        bin_folder = Path(self.tmp.name) / "a bin"
        bin_folder.mkdir(exist_ok=True)
        script = bin_folder / f"python{version}"
        script.write_text(
            f'#!/bin/sh\nif [ "$1" = -c ]; then echo {version}; exit 0; fi\n'
            f'STAND_IN=1 exec "{sys.executable}" "$@"\n'
        )
        script.chmod(0o755)
        return f"{bin_folder}{os.pathsep}{os.environ['PATH']}"

    def test_each_other_listed_version_gets_a_pass_of_its_own(self):
        self.small_suite("pass")
        self.list_versions(MINE, "3.98", "3.99")
        self.stand_in("3.98")
        done = self.run_check(one_python=False, path=self.stand_in("3.99"))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("tests on 3.98: passed", done.stdout)
        self.assertIn("tests on 3.99: passed", done.stdout)
        self.assertNotIn(f"tests on {MINE}", done.stdout)

    def test_a_failure_only_on_the_other_version_fails_the_check(self):
        self.small_suite("self.assertNotIn('STAND_IN', os.environ)")
        self.list_versions(MINE, "3.99")
        done = self.run_check(one_python=False, path=self.stand_in("3.99"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests on 3.99", done.stdout)

    def test_a_listed_version_that_is_not_installed_stops_the_check_before_any_stage(self):
        self.list_versions(MINE, "3.99")
        done = self.run_check(one_python=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("Python 3.99 is not installed", done.stdout)
        self.assertIn("uv python install 3.99", done.stdout)
        self.assertNotIn("passed", done.stdout)

    def test_a_job_for_one_version_says_the_others_were_not_run(self):
        self.small_suite("pass")
        self.list_versions(MINE, "3.99")
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("other listed versions: not run", done.stdout)

    def test_a_blank_version_list_stops_the_check(self):
        self.list_versions("   ")
        done = self.run_check(one_python=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("missing or empty", done.stdout)

    def test_a_job_for_one_version_refuses_a_version_that_is_not_listed(self):
        self.list_versions("3.99")
        done = self.run_check()
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not list", done.stdout)


class OnePlaceNamesTheVersions(unittest.TestCase):
    def setUp(self):
        self.versions = (ROOT / "checks" / "python-versions").read_text().split()

    def test_the_workflow_takes_its_versions_from_the_file_and_names_none(self):
        workflow = (ROOT / ".github" / "workflows" / "check.yml").read_text()
        self.assertIn('open("checks/python-versions")', workflow)
        self.assertIn("python: ${{ fromJSON(needs.versions.outputs.list) }}", workflow)
        named = re.findall(r"python-version:\s*(.+)", workflow)
        self.assertEqual(named, ["${{ matrix.python }}"])
        self.assertEqual(re.findall(r"\b3\.\d+", workflow), [])

    def test_the_stated_minimum_and_the_readme_agree_with_the_file(self):
        floor = self.versions[0]
        self.assertIn(f'requires-python = ">={floor}"', (ROOT / "pyproject.toml").read_text())
        script = (ROOT / "checks" / "all.sh").read_text()
        self.assertIn(f"sys.version_info >= ({floor.replace('.', ', ')})", script)
        stated = ", ".join(self.versions[:-1]) + " and " + self.versions[-1]
        self.assertIn(stated, (ROOT / "README.md").read_text())


if __name__ == "__main__":
    unittest.main()
