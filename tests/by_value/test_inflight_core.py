"""A pick in flight, decided by value: no disk, no lock, no process."""

import ast
import unittest
from pathlib import Path

from treadle.core import inflight as core
from treadle.core.ledger import Refusal

ROOT = Path(__file__).resolve().parents[2]
LINE = "repo:someone/project#12"
OTHER = "repo:someone/project#13"


def pick(name, *states, line=LINE, at="2026-12-03T10:00:00Z"):
    """A PickView: the first line is stamped as the ledger stamps it."""
    first = {"state": states[0] if states else "started", "line": line, "started_at": at, "seq": 1}
    lines = [first]
    for n, state in enumerate(states[1:], 2):
        lines.append({"seq": n, **(state if isinstance(state, dict) else {"state": state})})
    return core.PickView(name, tuple(lines))


def ended(ending):
    return {"state": "ended", "ending": ending}


class LockNameTests(unittest.TestCase):
    def test_a_line_becomes_one_plain_file_name(self):
        name = core.lock_file_name(LINE)
        self.assertEqual(name, "repo%3Asomeone%2Fproject%2312.lock")
        self.assertNotIn("/", name)
        self.assertNotIn("#", name)

    def test_two_lines_never_share_a_name(self):
        lines = ["repo:a-b/c#1", "repo:a/b-c#1", "repo:a_b/c#1", "repo:a/b_c#1", "repo:a/b.c#1", "repo:a/b#11", "repo:a/b#1"]
        names = {core.lock_file_name(line) for line in lines}
        self.assertEqual(len(names), len(lines))

    def test_the_longest_line_still_fits_a_file_name(self):
        line = f"repo:{'a' * 100}/a{'.' * 98}b#{'9' * 10}"
        self.assertLess(len(core.lock_file_name(line).encode()), 255)

    def test_a_bad_line_is_refused_not_named(self):
        for bad in ("", "repo:a/b", "../x#1", "repo:a/b#1/../..", None, 12):
            self.assertIsInstance(core.lock_file_name(bad), Refusal, bad)


class StatusTests(unittest.TestCase):
    def status(self, held, *views, max_fixes=2):
        return core.line_status(LINE, held, list(views), max_fixes)

    def test_no_picks_and_no_lock_is_free(self):
        self.assertEqual(self.status(False), core.FREE)

    def test_a_held_lock_is_open(self):
        self.assertEqual(self.status(True, pick("p1", "started")), core.OPEN)

    def test_a_held_lock_is_open_even_when_the_ledger_shows_a_hold(self):
        self.assertEqual(self.status(True, pick("p1", "started", ended("ejected"))), core.OPEN)

    def test_ejection_and_reshape_hold_the_line(self):
        for ending in ("ejected", "reshape"):
            self.assertEqual(self.status(False, pick("p1", "started", ended(ending))), core.HELD, ending)

    def test_other_endings_leave_it_free(self):
        for ending in ("pass", "facts_not_met", "step_failed", "stopped", "refused", "record_refused"):
            self.assertEqual(self.status(False, pick("p1", "started", ended(ending))), core.FREE, ending)

    def test_a_ruling_frees_a_held_line(self):
        held = pick("p1", "started", ended("ejected"), "ruled")
        self.assertEqual(self.status(False, held), core.FREE)

    def test_a_ruling_file_frees_a_held_line(self):
        held = core.PickView("p1", pick("p1", "started", ended("ejected")).lines, rulings=1)
        self.assertEqual(self.status(False, held), core.FREE)

    def test_a_pick_abandoned_does_not_hold_the_line(self):
        self.assertEqual(self.status(False, pick("p1", "started", "running", "abandoned")), core.FREE)

    def test_a_started_pick_with_a_free_lock_is_not_open(self):
        self.assertEqual(self.status(False, pick("p1", "started", "running")), core.FREE)

    def test_fix_items_in_a_row_hold_it_at_the_limit(self):
        one = pick("p1", "started", ended("fix"), at="2026-12-03T10:00:00Z")
        two = pick("p2", "started", ended("fix"), at="2026-12-03T11:00:00Z")
        self.assertEqual(self.status(False, one), core.FREE)
        self.assertEqual(self.status(False, one, two), core.HELD)
        self.assertEqual(self.status(False, one, two, max_fixes=3), core.FREE)

    def test_a_pass_between_fixes_starts_the_count_again(self):
        views = [
            pick("p1", "started", ended("fix"), at="2026-12-03T10:00:00Z"),
            pick("p2", "started", ended("pass"), at="2026-12-03T11:00:00Z"),
            pick("p3", "started", ended("fix"), at="2026-12-03T12:00:00Z"),
        ]
        self.assertEqual(self.status(False, *views), core.FREE)

    def test_a_ruling_after_two_fixes_frees_the_line(self):
        views = [
            pick("p1", "started", ended("fix"), at="2026-12-03T10:00:00Z"),
            pick("p2", "started", ended("fix"), "ruled", at="2026-12-03T11:00:00Z"),
        ]
        self.assertEqual(self.status(False, *views), core.FREE)

    def test_the_order_is_by_start_time_not_by_name(self):
        older = pick("zzz", "started", ended("ejected"), "ruled", at="2026-12-03T10:00:00Z")
        newer = pick("aaa", "started", ended("ejected"), at="2026-12-03T11:00:00Z")
        self.assertEqual(self.status(False, newer, older), core.HELD)

    def test_another_line_does_not_count(self):
        other = pick("p1", "started", ended("ejected"), line=OTHER)
        self.assertEqual(self.status(False, other), core.FREE)


class PlanTests(unittest.TestCase):
    def plan(self, *views, taken=True, pid=4242, now="2026-12-03T12:00:00Z", **kw):
        return core.plan_pick(LINE, taken, list(views), pid, now, **kw)

    def refusal(self, result, kind):
        self.assertIsInstance(result, Refusal)
        self.assertEqual(result.kind, kind)
        self.assertNotIn("\n", result.message)

    def test_a_free_line_starts_a_pick(self):
        plan = self.plan()
        self.assertEqual(plan.abandon, ())
        self.assertEqual(plan.start, {"state": "started", "started_at": "2026-12-03T12:00:00Z", "pid": 4242})

    def test_a_second_pick_is_refused_when_the_lock_was_not_taken(self):
        self.refusal(self.plan(pick("p1", "started", "running"), taken=False), core.LINE_OPEN)

    def test_a_held_line_refuses_a_pick(self):
        self.refusal(self.plan(pick("p1", "started", ended("ejected"))), core.LINE_HELD)
        self.refusal(self.plan(pick("p1", "started", ended("reshape"))), core.LINE_HELD)

    def test_open_is_said_before_held(self):
        self.refusal(self.plan(pick("p1", "started", ended("ejected")), taken=False), core.LINE_OPEN)

    def test_a_started_pick_with_a_free_lock_is_abandoned_and_the_new_pick_goes_on(self):
        plan = self.plan(pick("p1", "started"), pick("p2", "started", "running", at="2026-12-03T11:00:00Z"))
        self.assertEqual([a.pick for a in plan.abandon], ["p1", "p2"])
        self.assertEqual(plan.abandon[1].state, {"state": "abandoned", "was": "running", "at": "2026-12-03T12:00:00Z", "by": "treadle"})
        self.assertEqual(plan.start["state"], "started")

    def test_an_ended_or_already_abandoned_pick_is_not_abandoned_again(self):
        plan = self.plan(pick("p1", "started", ended("pass")), pick("p2", "started", "abandoned"))
        self.assertEqual(plan.abandon, ())

    def test_another_lines_started_pick_is_left_alone(self):
        self.assertEqual(self.plan(pick("p1", "started", line=OTHER)).abandon, ())

    def test_a_held_line_abandons_nothing(self):
        self.refusal(self.plan(pick("p1", "started", ended("ejected")), pick("p2", "started")), core.LINE_HELD)

    def test_pid_and_time_are_shown_never_weighed(self):
        # The same plan whatever the pid is, and a pick with the pid of a live process is abandoned all the same.
        a = self.plan(pick("p1", "started"), pid=1)
        b = self.plan(pick("p1", "started"), pid=999999)
        self.assertEqual(a.abandon, b.abandon)
        stored = {**pick("p1", "started").lines[0], "pid": 1}
        self.assertEqual(len(self.plan(core.PickView("p1", (stored,))).abandon), 1)

    def test_bad_values_are_refused(self):
        self.refusal(core.plan_pick("nope", True, [], 1, "t"), "form")
        self.refusal(self.plan(pid=0), core.BAD_FACT)
        self.refusal(self.plan(pid=True), core.BAD_FACT)
        self.refusal(self.plan(now=""), core.BAD_FACT)
        self.refusal(self.plan(now="a\nb"), core.BAD_FACT)
        self.refusal(self.plan(max_fixes=0), core.BAD_FACT)


class PurityTests(unittest.TestCase):
    ALLOWED = {"collections.abc", "dataclasses", "treadle.core.ledger"}

    def test_the_core_imports_nothing_that_reaches_outside_the_process(self):
        tree = ast.parse((ROOT / "treadle" / "core" / "inflight.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module)
        self.assertLessEqual(imported, self.ALLOWED)

    def test_the_core_calls_no_open_print_or_input(self):
        tree = ast.parse((ROOT / "treadle" / "core" / "inflight.py").read_text())
        called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        self.assertFalse(called & {"open", "print", "input", "exec", "eval", "__import__"})


if __name__ == "__main__":
    unittest.main()
