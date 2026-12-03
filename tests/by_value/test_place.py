import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class PlaceTests(unittest.TestCase):
    def test_places_have_same_commit_and_keep_modes(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            fixture = root / "fixture"
            fixture.mkdir()
            executable = fixture / "run"
            executable.write_text("#!/bin/sh\n")
            executable.chmod(0o755)
            (fixture / ".gitignore").write_text("run\n")
            item = json.loads((ROOT / "tests/data/item-minimal.json").read_text())
            item_file = root / "item.json"
            item_file.write_text(json.dumps(item))

            # Environment overrides from a caller must not change the base commit.
            env = dict(os.environ, GIT_DIR=str(root / "unrelated.git"), GIT_AUTHOR_NAME="caller")
            args = [sys.executable, "-m", "treadle", "place", str(item_file)]
            first, second = root / "first", root / "second"
            results = [
                subprocess.run(
                    [*args, str(folder)], cwd=ROOT, env=env, check=True,
                    capture_output=True, text=True,
                ).stdout.strip()
                for folder in (first, second)
            ]
            self.assertRegex(results[0], r"^[a-f0-9]{40}$")
            self.assertEqual(results[0], results[1])
            self.assertEqual((first / "run").stat().st_mode & 0o777, 0o755)
            entry = subprocess.check_output(
                ["git", "-C", str(first), "ls-tree", "HEAD", "run"], text=True,
            )
            self.assertTrue(entry.startswith("100755 blob "), entry)
