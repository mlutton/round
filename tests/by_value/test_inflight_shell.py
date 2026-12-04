"""A pick in flight on real disk, with real processes for the lock."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from treadle.shell.inflight import InFlightRefused, LineHeld, LineOpen, begin_pick, line_report, try_lock
from treadle.shell.ledger import Ledger, Settings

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
            [sys.executable, "-c", CHILD, args], cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT)),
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
            [sys.executable, "-c", RACER, args], cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT)),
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

    def test_a_held_line_leaves_a_dead_pick_unmarked_until_a_pick_goes_ahead(self):
        # Refusing writes nothing: not even the abandoned line of a dead pick.
        with self.begin("a"):
            self.end("a", "ejected")
        self.begin("dead", line=OTHER).release()
        with self.assertRaises(LineHeld):
            self.begin("b")
        self.assertEqual(self.ledger.picks(), ["a", "dead"])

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
        sleeper = subprocess.Popen(["sleep", "30"])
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

    def test_a_failed_ledger_write_gives_the_lock_back(self):
        with self.assertRaises(Exception):
            self.begin("bad pick id")
        fd = try_lock(self.state, LINE)
        self.assertIsNotNone(fd)
        os.close(fd)


if __name__ == "__main__":
    unittest.main()
