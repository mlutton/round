"""A pick in flight on real disk, with real processes for the lock."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from treadle.core import ledger as ledger_core
from treadle.shell.inflight import InFlightRefused, LineHeld, LineOpen, begin_pick, line_report, try_lock
from treadle.shell.ledger import Ledger, Settings


def git(folder, *args):
    return subprocess.run(["git", *args], cwd=folder, env=ledger_core.git_environment(os.environ, os.devnull), check=True, capture_output=True, text=True).stdout.strip()

ROOT = Path(__file__).resolve().parents[2]
REPO = "repo:someone/project"
LINE = "repo:someone/project#12"
OTHER = "repo:someone/project#13"

# The first process: opens the ledger, begins a pick, says so, then waits until its input closes.
CHILD = """
import json, sys
from pathlib import Path
from treadle.shell.inflight import begin_pick
from treadle.shell.ledger import Ledger, Settings
a = json.loads(sys.argv[1])
ledger = Ledger.open(Settings(Path(a["ledger"]), Path(a["state"])), checkout=Path(a["checkout"]), git_ceiling=Path(a["root"]))
pick = begin_pick(ledger, Path(a["state"]), a["pick"], item_id="item-1", repository=a["repo"], ticket=a["line"], item={"ask": "x"})
print("started", flush=True)
sys.stdin.read()
"""

# The same, but says "open" if the line was refused. Either way it waits, so a winner keeps its lock.
RACER = CHILD.replace("pick = begin_pick(", "try:\n    pick = begin_pick(").replace(
    'item={"ask": "x"})\nprint("started", flush=True)',
    'item={"ask": "x"})\n    print("started", flush=True)\nexcept LineOpen:\n    print("open", flush=True)',
).replace("from treadle.shell.inflight import begin_pick", "from treadle.shell.inflight import begin_pick, LineOpen")


class Base(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.state = self.root / "state"
        self.state.mkdir()
        self.checkout = self.root / "checkout"
        self.checkout.mkdir()
        self.ledger = Ledger.open(
            Settings(self.root / "ledger", self.state), checkout=self.checkout, git_ceiling=self.root
        )
        self.children = []
        self.addCleanup(self._stop_children)

    def _stop_children(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait()
            for stream in (child.stdin, child.stdout, child.stderr):
                if stream:
                    stream.close()

    def spawn(self, pick, line=LINE):
        args = json.dumps(
            dict(ledger=str(self.root / "ledger"), state=str(self.state), checkout=str(self.checkout),
                 root=str(self.root), pick=pick, repo=REPO, line=line)
        )
        child = subprocess.Popen(
            [sys.executable, "-c", CHILD, args], cwd=ROOT, env={**ledger_core.git_environment(os.environ, os.devnull), "PYTHONPATH": str(ROOT)},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.children.append(child)
        line_read = child.stdout.readline()
        self.assertEqual(line_read.strip(), "started", child.stderr.read() if child.poll() is not None else "")
        return child

    def begin(self, pick, line=LINE, **kw):
        return begin_pick(self.ledger, self.state, pick, item_id="item-1", repository=REPO, ticket=line, item={"ask": "x"}, **kw)

    def end(self, pick, ending):
        with self.ledger.write(f"end {pick}") as tx:
            tx.append_state(pick, {"state": "ended", "ending": ending})


class TwoProcessTests(Base):
    def test_a_second_pick_is_refused_while_the_first_is_alive(self):
        child = self.spawn("first")
        with self.assertRaises(LineOpen):
            self.begin("second")
        self.assertEqual(line_report(self.ledger, self.state, LINE), ("open", ()))
        self.assertEqual(self.ledger.picks(), ["first"])  # the refused pick wrote nothing
        child.stdin.close()
        child.wait()

    def test_a_first_pick_killed_outright_is_abandoned_and_the_new_pick_allowed(self):
        child = self.spawn("first")
        child.send_signal(signal.SIGKILL)
        child.wait()
        self.assertEqual(self.ledger.state("first")["state"], "started")  # the ledger alone cannot tell
        self.assertEqual(line_report(self.ledger, self.state, LINE), ("free", ("first",)))
        with self.begin("second") as pick:
            self.assertEqual(pick.abandoned, ("first",))
            states = [line["state"] for line in self.ledger.lines("first")]
            self.assertEqual(states, ["started", "abandoned"])
            self.assertEqual(self.ledger.lines("first")[-1]["was"], "started")
            self.assertEqual(self.ledger.state("second")["state"], "started")
            self.assertEqual(line_report(self.ledger, self.state, LINE), ("open", ()))

    def test_the_lock_goes_when_the_process_ends_in_the_ordinary_way_too(self):
        child = self.spawn("first")
        child.stdin.close()
        child.wait()
        self.assertEqual(line_report(self.ledger, self.state, LINE)[0], "free")

    def test_the_stored_pid_decides_nothing(self):
        child = self.spawn("first")
        child.send_signal(signal.SIGKILL)
        child.wait()
        # Whatever the stored pid, even one of a live process (this one), the dead pick is abandoned.
        with self.ledger.write("pid of a live process") as tx:
            tx.append_state("first", {"state": "running", "pid": os.getpid()})
        with self.begin("second") as pick:
            self.assertEqual(pick.abandoned, ("first",))

    def test_a_pick_on_another_line_is_not_refused(self):
        child = self.spawn("first")
        with self.begin("other", line=OTHER) as pick:
            self.assertEqual(pick.abandoned, ())
        child.stdin.close()
        child.wait()

    def test_two_processes_racing_one_line_leave_exactly_one_pick(self):
        racers = [self._race(f"racer-{n}") for n in range(2)]
        said = sorted(r.stdout.readline().strip() for r in racers)  # each holds on until its input closes
        self.assertEqual(said, ["open", "started"])
        self.assertEqual(len(self.ledger.picks()), 1)
        for racer in racers:
            racer.stdin.close()
            racer.wait()

    def _race(self, pick):
        args = json.dumps(
            dict(ledger=str(self.root / "ledger"), state=str(self.state), checkout=str(self.checkout),
                 root=str(self.root), pick=pick, repo=REPO, line=LINE)
        )
        child = subprocess.Popen(
            [sys.executable, "-c", RACER, args], cwd=ROOT, env={**ledger_core.git_environment(os.environ, os.devnull), "PYTHONPATH": str(ROOT)},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.children.append(child)
        return child


class HeldTests(Base):
    def test_a_held_line_refuses_a_pick_until_ruled(self):
        with self.begin("first"):
            self.end("first", "ejected")
        self.assertEqual(line_report(self.ledger, self.state, LINE), ("held", ()))
        with self.assertRaises(LineHeld):
            self.begin("second")
        self.assertEqual(self.ledger.picks(), ["first"])
        with self.ledger.write("ruling") as tx:
            tx.write_ruling("first", {"decision": "accept"})
        self.assertEqual(line_report(self.ledger, self.state, LINE)[0], "free")
        self.begin("second").release()

    def test_a_reshape_holds_the_line(self):
        with self.begin("first"):
            self.end("first", "reshape")
        with self.assertRaises(LineHeld):
            self.begin("second")

    def test_a_held_line_leaves_a_dead_pick_on_it_unmarked(self):
        # Refusing writes nothing: not even the abandoned line of a dead pick on the held line itself.
        with self.begin("a"):
            self.end("a", "ejected")
        with self.ledger.write("a dead pick, put on the held line directly") as tx:
            tx.start_pick(
                "dead", item_id="item-1", repository=REPO, ticket=LINE, line=LINE,
                item={"ask": "x"}, state={"state": "started", "started_at": "t", "pid": 1},
            )
        self.assertEqual(line_report(self.ledger, self.state, LINE), ("held", ("dead",)))
        before = int(git(self.ledger.path, "rev-list", "--count", "HEAD"))
        with self.assertRaises(LineHeld):
            self.begin("b")
        self.assertEqual(self.ledger.picks(), ["a", "dead"])
        self.assertEqual([x["state"] for x in self.ledger.lines("dead")], ["started"])
        self.assertEqual(int(git(self.ledger.path, "rev-list", "--count", "HEAD")), before)

    def test_in_one_second_an_ejection_is_not_forgotten_whatever_the_ids(self):
        fixed = lambda: "2026-12-03T10:00:00Z"
        with self.begin("bb", clock=fixed):
            self.end("bb", "pass")
        with self.begin("aa", clock=fixed):
            self.end("aa", "ejected")
        self.assertEqual(self.ledger.pick_order(), ["bb", "aa"])
        self.assertEqual(line_report(self.ledger, self.state, LINE), ("held", ()))
        with self.assertRaises(LineHeld):
            self.begin("cc", clock=fixed)

    def test_a_pick_folder_moved_by_hand_is_not_lost_from_the_order(self):
        with self.begin("old"):
            self.end("old", "ejected")
        git(self.ledger.path, "mv", "picks/old", "picks/moved")
        git(self.ledger.path, "-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-q", "-m", "move")
        self.assertEqual(self.ledger.pick_order(), ["moved"])
        self.assertEqual(line_report(self.ledger, self.state, LINE)[0], "held")

    def test_in_one_second_fix_counts_follow_the_ledger_order(self):
        fixed = lambda: "2026-12-03T10:00:00Z"
        for name, ending in (("zz", "fix"), ("mm", "pass"), ("aa", "fix")):
            with self.begin(name, clock=fixed):
                self.end(name, ending)
        self.assertEqual(line_report(self.ledger, self.state, LINE)[0], "free")
        with self.begin("bb", clock=fixed):
            self.end("bb", "fix")
        self.assertEqual(line_report(self.ledger, self.state, LINE)[0], "held")

    def test_the_second_fix_in_a_row_holds_the_line(self):
        for name in ("one", "two"):
            with self.begin(name):
                self.end(name, "fix")
        with self.assertRaises(LineHeld):
            self.begin("three")
        self.begin("three", max_fixes=3).release()


class LockTests(Base):
    def test_the_lock_file_is_in_locks_under_a_safe_name_and_is_not_inherited(self):
        pick = self.begin("first")
        files = sorted(p.name for p in (self.state / "locks").iterdir())
        self.assertEqual(files, ["repo%3Asomeone%2Fproject%2312.lock"])
        # A command the pick starts does not keep the lock when the pick ends.
        sleeper = subprocess.Popen(["sleep", "30"], env=ledger_core.git_environment(os.environ, os.devnull))
        try:
            pick.release()
            fd = try_lock(self.state, LINE)
            self.assertIsNotNone(fd)
            os.close(fd)
        finally:
            sleeper.kill()
            sleeper.wait()

    def test_a_bad_line_is_refused_before_any_file_is_made(self):
        with self.assertRaises(Exception):
            try_lock(self.state, "../../escape#1")
        self.assertFalse((self.state / "locks").exists())

    def test_a_link_in_place_of_the_locks_folder_is_not_followed(self):
        (self.root / "elsewhere").mkdir()
        (self.state / "locks").symlink_to(self.root / "elsewhere")
        with self.assertRaises(InFlightRefused):
            try_lock(self.state, LINE)
        self.assertEqual(list((self.root / "elsewhere").iterdir()), [])

    def test_a_lock_file_removed_between_open_and_lock_is_not_a_lock(self):
        path = self.state / "locks" / "repo%3Asomeone%2Fproject%2312.lock"
        calls = []

        def remove_once():
            calls.append(1)
            if len(calls) == 1:
                path.unlink()

        fd = try_lock(self.state, LINE, _after_open=remove_once)
        self.assertEqual(len(calls), 2)  # tried again
        held, found = os.fstat(fd), os.stat(path)
        self.assertEqual((held.st_dev, held.st_ino), (found.st_dev, found.st_ino))
        self.assertIsNone(try_lock(self.state, LINE))  # the lock really is held on the file at the path
        os.close(fd)

    def test_a_lock_file_replaced_between_open_and_lock_is_not_a_lock(self):
        path = self.state / "locks" / "repo%3Asomeone%2Fproject%2312.lock"
        calls = []

        def replace_once():
            calls.append(1)
            if len(calls) == 1:
                path.unlink()
                path.write_text("a stale file")

        fd = try_lock(self.state, LINE, _after_open=replace_once)
        self.assertEqual(len(calls), 2)
        self.assertEqual(os.fstat(fd).st_ino, os.stat(path).st_ino)
        os.close(fd)

    def test_a_lock_file_that_keeps_changing_is_refused(self):
        path = self.state / "locks" / "repo%3Asomeone%2Fproject%2312.lock"
        calls = []

        def always():
            calls.append(1)
            path.unlink(missing_ok=True)

        with self.assertRaises(InFlightRefused):
            try_lock(self.state, LINE, _after_open=always)
        self.assertEqual(len(calls), 3)
        fd = try_lock(self.state, LINE)  # nothing was left held
        self.assertIsNotNone(fd)
        os.close(fd)

    def test_a_failed_ledger_write_gives_the_lock_back(self):
        with self.assertRaises(Exception):
            self.begin("bad pick id")
        fd = try_lock(self.state, LINE)
        self.assertIsNotNone(fd)
        os.close(fd)


if __name__ == "__main__":
    unittest.main()
