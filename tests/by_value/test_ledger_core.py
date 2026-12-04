"""The ledger's decisions, tested by value: no folder, no git, no lock, no environment."""

import json
import unittest

from treadle.core import ledger as core

TICKET = "repo:someone/project#12"
REPO = "repo:someone/project"
A, B = "a" * 40, "b" * 40
NEW = core.PickFacts("missing", frozenset(), False, "")


def pick_facts(entries=("item.json", "lines.jsonl"), lines="", link=False, folder="folder"):
    return core.PickFacts(folder, frozenset(entries), link, lines)


def refusal_of(result, kind=None, code=None):
    assert isinstance(result, core.Refusal), result
    if kind:
        assert result.kind == kind, result
    if code:
        assert result.code == code, result
    return result


def start(**overrides):
    args = dict(
        pick="pick-1", item_id="item-1", repository=REPO, ticket=TICKET, line=TICKET,
        item={"ask": "do it"}, state={"state": "started"}, facts=NEW,
    )
    args.update(overrides)
    return core.plan_start_pick(**args)


def location(**overrides):
    facts = dict(
        ledger="/data/ledger", state="/data/state", ledger_real="/data/ledger", state_real="/data/state",
        state_is_folder=True, ledger_parent_is_folder=True,
        forbidden=(("Treadle's checkout", "/code/treadle"),), git_holders=frozenset(),
    )
    facts.update(overrides)
    return core.LocationFacts(**facts)


class FormTests(unittest.TestCase):
    def test_each_form_accepts_its_own(self):
        for kind, good in [
            ("item", "fix-1"), ("pick", "p-1"), ("repository", REPO), ("repository", "fixture:cabinet/small"),
            ("ticket", TICKET), ("line", TICKET), ("commit", A),
        ]:
            self.assertIsNone(core.check_form(kind, good), (kind, good))

    def test_each_form_refuses_others(self):
        bad = {
            "item": ["", "A", "x" * 41, "a/b", "a b", 3, None],
            "pick": ["", "../x", "a/b", "A", "x" * 81, ".git"],
            "repository": [
                "someone/project", "repo:someone", "repo:a/b/c", "repo:a/b#1", "fixture:", "fixture:../up",
                "fixture:a/../b", "fixture:/abs", "fixture:a//b", "repo:a/b\n", "other:a/b",
            ],
            "ticket": ["repo:a/b", "repo:a/b#0", "repo:a/b#01", "repo:a/b#x", "a/b#1", "fixture:a#1"],
            "line": ["repo:a/b", "free", ""],
            "commit": ["abc", "A" * 40, "g" * 40, "a" * 39, "a" * 41, "a" * 40 + "\n"],
        }
        for kind, values in bad.items():
            for value in values:
                with self.subTest(kind=kind, value=value):
                    refusal_of(core.check_form(kind, value), core.FORM, f"bad_{kind}")

    def test_the_line_of_work_is_the_ticket(self):
        self.assertIsNone(core.check_line_of_work(TICKET, TICKET))
        refusal_of(core.check_line_of_work(TICKET, "repo:someone/project#13"), core.FORM, "line_not_ticket")
        refusal_of(core.check_line_of_work("ticket-1", "ticket-1"), core.FORM, "bad_ticket")
        refusal_of(core.check_line_of_work(TICKET, "free"), core.FORM, "bad_line")

    def test_a_commit_message_is_one_line(self):
        self.assertIsNone(core.check_message("start pick-1"))
        for bad in ("", "a\nb", "x" * 201, None):
            refusal_of(core.check_message(bad), core.FORM, "bad_message")


class SettingsTests(unittest.TestCase):
    def test_missing_or_blank_settings_are_refused(self):
        for environ in ({}, {"TREADLE_LEDGER": "/x"}, {"TREADLE_STATE": "/x"}, {"TREADLE_LEDGER": "  ", "TREADLE_STATE": "/x"}):
            with self.subTest(environ=environ):
                refusal_of(core.read_settings(environ), core.SETTINGS, "setting_missing")

    def test_settings_are_read(self):
        read = core.read_settings({"TREADLE_LEDGER": "/a", "TREADLE_STATE": "/b"})
        self.assertEqual((read.ledger, read.state), ("/a", "/b"))


class LocationTests(unittest.TestCase):
    def refused(self, code, **overrides):
        refusal_of(core.check_locations(location(**overrides)), core.SETTINGS, code)

    def test_a_good_pair_is_accepted(self):
        self.assertIsNone(core.check_locations(location()))

    def test_inside_the_worked_on_repository(self):
        worked = (("the worked-on repository", "/data/worked"),)
        self.refused("inside_forbidden", ledger_real="/data/worked/sub/ledger", forbidden=worked)
        self.refused("inside_forbidden", ledger_real="/data/worked", forbidden=worked)
        self.refused("inside_forbidden", state_real="/data/worked/state", forbidden=worked)

    def test_inside_treadles_checkout(self):
        self.refused("inside_forbidden", ledger_real="/code/treadle/ledger")
        self.refused("inside_forbidden", state_real="/code/treadle/state")

    def test_inside_each_other_or_the_same(self):
        self.refused("ledger_in_state", ledger_real="/data/state/ledger")
        self.refused("state_in_ledger", state_real="/data/ledger/state")
        self.refused("ledger_in_state", ledger_real="/data/state")

    def test_inside_a_git_working_folder(self):
        self.refused("inside_git_folder", git_holders=frozenset({"/data"}))
        self.refused("inside_git_folder", ledger_real="/x/other/ledger", git_holders=frozenset({"/x/other"}))

    def test_a_state_folder_that_is_itself_a_git_folder_is_refused_but_a_ledger_may_be(self):
        self.refused("inside_git_folder", git_holders=frozenset({"/data/state"}))
        self.assertIsNone(core.check_locations(location(git_holders=frozenset({"/data/ledger"}))))

    def test_relative_and_missing_places(self):
        self.refused("not_absolute", ledger="ledger")
        self.refused("not_absolute", state="state")
        self.refused("state_missing", state_is_folder=False)
        self.refused("ledger_parent_missing", ledger_parent_is_folder=False)

    def test_parents_and_candidates(self):
        self.assertEqual(core.parents("/a/b/c"), ["/a/b", "/a", "/"])
        self.assertEqual(core.parents("/"), [])
        self.assertEqual(
            core.git_candidates("/a/l", "/b/s"), frozenset({"/a", "/", "/b", "/b/s"})
        )


class PathTests(unittest.TestCase):
    def test_parents_ends_on_every_input(self):
        self.assertEqual(core.parents("a/b"), ["a"])
        self.assertEqual(core.parents("a"), [])
        self.assertEqual(core.parents(""), [])
        self.assertEqual(core.parents("/a/"), ["/"])
        self.assertEqual(core.parents("/a/b/"), ["/a", "/"])

    def test_inside_ignores_trailing_slashes_and_handles_the_root(self):
        self.refused = lambda **o: refusal_of(core.check_locations(location(**o)), core.SETTINGS)
        self.refused(forbidden=(("Treadle's checkout", "/data/"),))
        self.refused(forbidden=(("Treadle's checkout", "/"),))
        self.assertIsNone(core.check_locations(location(forbidden=(("x", "/dat"),))))

    def test_a_write_that_is_over_is_refused(self):
        self.assertIsNone(core.check_write_open(True))
        refusal_of(core.check_write_open(False), core.WRITE, "write_over")
        self.assertEqual(core.ruling_name(3), "ruling-3.json")

    def test_a_ruling_on_a_missing_pick_is_refused_before_its_text_is_read(self):
        refusal_of(core.plan_ruling("p", ["not", "an", "object"], NEW), core.WRITE, "no_such_pick")


class OpenTests(unittest.TestCase):
    M = core.MARKER_TEXT

    def test_a_new_empty_folder_is_made_into_a_ledger(self):
        self.assertEqual(
            core.plan_open("missing", [], None, False, "x"),
            core.OpenPlan(write_marker=True, init=True, commit=True),
        )

    def test_a_ledger_it_made_is_kept_as_it_is(self):
        self.assertEqual(
            core.plan_open("folder", [".git", "LEDGER", "picks"], self.M, True, "x"),
            core.OpenPlan(False, False, False),
        )

    def test_a_first_open_that_died_is_finished_only_if_it_left_its_sign(self):
        # died after the marker and before git init
        self.assertEqual(core.plan_open("missing", ["LEDGER"], self.M, False, "x"), core.OpenPlan(False, True, True))
        # died after git init and before the first commit
        self.assertEqual(core.plan_open("folder", [".git", "LEDGER"], self.M, False, "x"), core.OpenPlan(False, False, True))

    def test_a_repository_with_no_commit_that_this_module_did_not_begin_is_refused(self):
        refusal_of(core.plan_open("folder", [".git"], None, False, "x"), core.SETTINGS, "unborn_foreign")
        refusal_of(core.plan_open("folder", [".git", "LEDGER"], "other text", False, "x"), core.SETTINGS, "unborn_foreign")

    def test_other_refusals(self):
        refusal_of(core.plan_open("missing", ["file"], None, False, "x"), core.SETTINGS, "not_empty")
        refusal_of(core.plan_open("missing", ["LEDGER"], "not ours", False, "x"), core.SETTINGS, "not_empty")
        refusal_of(core.plan_open("folder", [".git", "mine.txt"], self.M, False, "x"), core.SETTINGS, "unborn_with_files")
        for kind in ("link", "other"):
            refusal_of(core.plan_open(kind, [".git"], None, False, "x"), core.SETTINGS, "git_not_folder")

    def test_only_a_folder_it_made_has_the_marker(self):
        self.assertIsNone(core.check_marker(core.MARKER_TEXT, "x"))
        for text in (None, "", "treadle-ledger/2\n", "something else"):
            refusal_of(core.check_marker(text, "x"), core.SETTINGS, "foreign_repository")


class MessageTests(unittest.TestCase):
    HOSTILE = "a\nb\r\x1b[31m\u2028c"

    def test_one_line_writes_out_what_would_split_or_hide_a_line(self):
        shown = core.one_line(self.HOSTILE)
        self.assertEqual(len(shown.splitlines()), 1)
        self.assertNotIn("\n", shown)
        self.assertEqual(shown, "a\\nb\\r\\x1b[31m\\u2028c")
        self.assertEqual(core.one_line("plain /a/b c"), "plain /a/b c")

    def assert_one_line(self, refusal):
        refusal_of(refusal)
        self.assertEqual(len(refusal.message.splitlines()), 1, refusal.message)
        self.assertTrue(refusal.message.isprintable(), refusal.message)

    def test_every_message_that_names_a_path_or_a_name_is_one_line(self):
        h = "/x/" + self.HOSTILE
        for overrides in (
            {"ledger": "rel" + self.HOSTILE}, {"state_is_folder": False, "state": h},
            {"ledger_parent_is_folder": False, "ledger": h},
            {"ledger_real": "/c/in", "forbidden": (("somewhere", "/c"),), "ledger": h},
            {"git_holders": frozenset({"/data"}), "ledger": h},
        ):
            with self.subTest(overrides=sorted(overrides)):
                self.assert_one_line(core.check_locations(location(**overrides)))
        self.assert_one_line(core.plan_open("missing", ["f"], None, False, h))
        self.assert_one_line(core.plan_open("link", [], None, False, h))
        self.assert_one_line(core.plan_open("folder", [".git", "x"], None, False, h))
        self.assert_one_line(core.plan_open("folder", [".git"], None, False, h))
        self.assert_one_line(core.check_marker("no", h))
        self.assert_one_line(core.plan_removals("/l/picks", [(h, "/elsewhere")]))
        self.assert_one_line(core.failure_message(h, h))
        self.assert_one_line(core.git_failure("add", "fatal: " + h + "\n\nAnother git process"))
        self.assert_one_line(core.check_form("item", h))


class TextTests(unittest.TestCase):
    def test_a_document_is_indented_sorted_json_with_a_newline(self):
        self.assertEqual(core.document_text({"b": 1, "a": 2}), '{\n  "a": 2,\n  "b": 1\n}\n')

    def test_a_document_in_a_bad_form_is_refused(self):
        for bad, code in (
            (["x"], "not_object"), ({"x": float("nan")}, "not_json"), ({"x": object()}, "not_json"),
            ({"source": "x" * 20000}, "text_too_long"), ({"k" * 20000: 1}, "text_too_long"),
            ({"a": ["x" * 20000]}, "text_too_long"),
        ):
            with self.subTest(code=code):
                refusal_of(core.document_text(bad), core.FORM, code)

    def test_a_document_over_the_byte_cap_is_refused(self):
        big = {str(i): "x" * 10000 for i in range(60)}
        refusal_of(core.document_text(big), core.FORM, "document_too_big")

    def test_a_state_line_is_one_numbered_line(self):
        self.assertEqual(core.line_text({"state": "x"}, 0), json.dumps({"seq": 1, "state": "x"}) + "\n")
        self.assertEqual(json.loads(core.line_text({"state": "x"}, 4))["seq"], 5)

    def test_a_state_line_in_a_bad_form_is_refused(self):
        for bad, code in (
            (["x"], "line_not_object"), ({"seq": 5}, "seq_given"), ({"commits": "nope"}, "commits_not_list"),
            ({"commits": [A, "short"]}, "bad_commit"), ({"note": "x" * 20000}, "text_too_long"),
            ({"x": float("nan")}, "not_json"),
        ):
            with self.subTest(code=code):
                refusal_of(core.line_text(bad, 0), core.FORM, code)

    def test_a_state_line_over_the_byte_cap_is_refused(self):
        big = {str(i): "x" * 4000 for i in range(5)}
        refusal_of(core.line_text(big, 0), core.FORM, "line_too_big")

    def test_a_written_line_never_holds_a_raw_newline_and_separators_do_not_split_it(self):
        for char in (" ", " ", "\u0085", "\x0b", "\x0c", "\x1c", "\r", "\n"):
            with self.subTest(char=repr(char)):
                text = core.line_text({"note": f"a{char}b"}, 0)
                self.assertEqual(text.count("\n"), 1)
                self.assertEqual(core.split_lines(text + text), [text[:-1]] * 2)
                self.assertEqual(json.loads(core.split_lines(text)[0])["note"], f"a{char}b")

    def test_split_lines_splits_on_newline_only(self):
        self.assertEqual(core.split_lines(""), [])
        self.assertEqual(core.split_lines("a\nb\n"), ["a", "b"])
        self.assertEqual(core.split_lines("a b\n"), ["a b"])
        self.assertEqual(core.split_lines("a\nb"), ["a", "b"])


class ReadingTests(unittest.TestCase):
    def test_documents(self):
        self.assertIsNone(core.parse_document("p", "item.json", None))
        self.assertEqual(core.parse_document("p", "item.json", '{"a": 1}'), {"a": 1})
        refusal_of(core.parse_document("p", "item.json", "not json"), core.DAMAGED, "not_json")
        refusal_of(core.parse_document("p", "item.json", "[1]"), core.DAMAGED, "not_object")

    def test_lines(self):
        self.assertEqual(core.parse_lines("p", None), [])
        self.assertEqual(core.parse_lines("p", '{"a": 1}\n{"a": 2}\n'), [{"a": 1}, {"a": 2}])
        refusal_of(core.parse_lines("p", "oops\n"), core.DAMAGED, "line_not_json")
        refusal_of(core.parse_lines("p", "1\n"), core.DAMAGED, "line_not_object")

    def test_listings_and_ruling_numbers(self):
        self.assertEqual(core.names_in_listing("picks/a\0picks/b\0"), ["a", "b"])
        self.assertEqual(core.ruling_numbers(["ruling-2.json", "item.json", "ruling-10.json", "ruling-0.json"]), [2, 10])

    def test_walking_back_from_a_commit(self):
        lines = {"p1": [{"commits": [A]}, {}], "p2": [{"commits": [B]}]}
        self.assertEqual(core.commit_owner(A, lines), "p1")
        self.assertEqual(core.commit_owner(B, lines), "p2")
        self.assertIsNone(core.commit_owner("c" * 40, lines))
        refusal_of(core.commit_owner("abc", lines), core.FORM, "bad_commit")
        refusal_of(core.commit_owner(A, {"p1": [{"commits": [A]}], "p2": [{"commits": [A]}]}), core.DAMAGED, "commit_claimed_twice")


class PlanTests(unittest.TestCase):
    def test_starting_a_pick_plans_a_folder_an_item_and_a_stamped_first_line(self):
        steps = start()
        self.assertEqual([type(s) for s in steps], [core.MakeFolder, core.CreateFile, core.AppendLine])
        self.assertEqual(steps[0].path, "picks/pick-1")
        self.assertEqual(steps[1].path, "picks/pick-1/item.json")
        self.assertEqual(json.loads(steps[1].text), {"ask": "do it"})
        first = json.loads(steps[2].text)
        self.assertEqual(
            first,
            {"state": "started", "item": "item-1", "repository": REPO, "ticket": TICKET, "line": TICKET, "seq": 1},
        )

    def test_starting_a_pick_in_a_bad_form_is_refused(self):
        for overrides, code in (
            ({"item_id": "Bad Id"}, "bad_item"), ({"repository": "nope"}, "bad_repository"),
            ({"pick": "../escape"}, "bad_pick"), ({"ticket": "t", "line": "t"}, "bad_ticket"),
            ({"line": "repo:someone/project#13"}, "line_not_ticket"), ({"line": "free"}, "bad_line"),
            ({"state": {"state": "x", "commits": ["nope"]}}, "bad_commit"), ({"state": {"seq": 5}}, "seq_given"),
            ({"state": "x"}, "line_not_object"), ({"item": ["x"]}, "not_object"),
            ({"item": {"x": float("nan")}}, "not_json"), ({"item": {"source": "x" * 20000}}, "text_too_long"),
            ({"state": {"note": "x" * 20000}}, "text_too_long"),
        ):
            with self.subTest(overrides=overrides):
                refusal_of(start(**overrides), core.FORM, code)

    def test_a_pick_that_exists_is_not_started_again(self):
        refusal_of(start(facts=pick_facts()), core.WRITE, "pick_exists")
        refusal_of(start(facts=pick_facts(folder="link")), core.WRITE, "pick_exists")

    def test_appending_numbers_after_the_existing_lines(self):
        facts = pick_facts(lines='{"seq":1}\n{"seq":2}\n')
        steps = core.plan_append_state("pick-1", {"state": "running"}, facts)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].path, "picks/pick-1/lines.jsonl")
        self.assertEqual(json.loads(steps[0].text)["seq"], 3)

    def test_appending_counts_a_separator_inside_a_line_as_part_of_it(self):
        facts = pick_facts(lines='{"note":"a b","seq":1}\n')
        self.assertEqual(json.loads(core.plan_append_state("p", {}, facts)[0].text)["seq"], 2)

    def test_appending_refusals(self):
        refusal_of(core.plan_append_state("p", {"state": "x"}, NEW), core.WRITE, "no_such_pick")
        refusal_of(core.plan_append_state("p", {"state": "x"}, pick_facts(folder="link")), core.DAMAGED, "pick_not_folder")
        refusal_of(core.plan_append_state("p", {"state": "x"}, pick_facts(link=True)), core.DAMAGED, "lines_is_link")
        refusal_of(core.plan_append_state("p", {"seq": 1}, pick_facts()), core.FORM, "seq_given")

    def test_a_document_is_written_once(self):
        steps = core.plan_outcome("p", {"ending": "pass"}, pick_facts())
        self.assertEqual(steps, (core.CreateFile("picks/p/outcome.json", '{\n  "ending": "pass"\n}\n'),))
        refusal_of(core.plan_outcome("p", {}, pick_facts(entries=("outcome.json",))), core.WRITE, "written_once")
        refusal_of(core.plan_outcome("p", {}, NEW), core.WRITE, "no_such_pick")
        refusal_of(core.plan_outcome("p", [], pick_facts()), core.FORM, "not_object")

    def test_rulings_are_numbered_after_the_ones_there(self):
        steps, number = core.plan_ruling("p", {"by": "x"}, pick_facts())
        self.assertEqual((number, steps[0].path), (1, "picks/p/ruling-1.json"))
        steps, number = core.plan_ruling("p", {}, pick_facts(entries=("ruling-1.json", "ruling-2.json")))
        self.assertEqual((number, steps[0].path), (3, "picks/p/ruling-3.json"))
        refusal_of(core.plan_ruling("p", {}, NEW), core.WRITE, "no_such_pick")


class RestoreTests(unittest.TestCase):
    def test_picks_that_is_a_folder_may_be_restored(self):
        self.assertIs(core.check_picks("folder", "040000 tree abc\tpicks"), True)
        self.assertIs(core.check_picks("missing", ""), False)
        self.assertIs(core.check_picks("folder", ""), False)

    def test_a_link_or_a_non_folder_is_refused_before_anything_is_removed(self):
        refusal_of(core.check_picks("link", ""), core.DAMAGED, "picks_is_link")
        refusal_of(core.check_picks("link", "040000 tree abc\tpicks"), core.DAMAGED, "picks_is_link")
        refusal_of(core.check_picks("folder", "120000 blob abc\tpicks"), core.DAMAGED, "picks_not_folder_committed")
        refusal_of(core.check_picks("folder", "160000 commit abc\tpicks"), core.DAMAGED, "picks_not_folder_committed")
        refusal_of(core.check_picks("other", ""), core.DAMAGED, "picks_not_folder")

    def test_only_files_whose_folder_is_inside_picks_are_removed(self):
        untracked = [("picks/a/x.json", "/l/picks/a"), ("picks/y", "/l/picks")]
        self.assertEqual(core.plan_removals("/l/picks", untracked), ("picks/a/x.json", "picks/y"))
        self.assertEqual(core.plan_removals("/l/picks", []), ())

    def test_a_file_reached_through_a_link_refuses_the_whole_plan(self):
        untracked = [("picks/a/x", "/l/picks/a"), ("picks/away/x", "/elsewhere")]
        refusal_of(core.plan_removals("/l/picks", untracked), core.DAMAGED, "reached_through_link")
        refusal_of(core.plan_removals("/l/picks", [("picks/n", "/l/picksy")]), core.DAMAGED, "reached_through_link")


class FailureAndGitTests(unittest.TestCase):
    def test_a_git_failure_says_the_command_and_what_git_said(self):
        refusal = refusal_of(core.git_failure("commit", "fatal: no\n"), core.FAILED, "git_failed")
        self.assertEqual(refusal.message, "git commit failed: fatal: no")

    def test_a_failure_says_what_failed_and_whether_the_folder_was_cleared(self):
        refusal_of(core.failure_message("boom"), core.FAILED, "write_failed")
        self.assertIn("boom", core.failure_message("boom").message)
        again = refusal_of(core.failure_message("boom", "still busy"), core.FAILED, "write_failed_and_not_cleared")
        self.assertIn("still busy", again.message)

    def test_git_runs_with_its_own_config_and_none_of_the_callers(self):
        env = core.git_environment(
            {"PATH": "/bin", "GIT_DIR": "/x", "GIT_AUTHOR_NAME": "caller", "GIT_INDEX_FILE": "/i", "HOME": "/h"}, "/dev/null"
        )
        self.assertEqual(env["PATH"], "/bin")
        self.assertEqual(env["HOME"], "/h")
        self.assertNotIn("GIT_DIR", env)
        self.assertNotIn("GIT_INDEX_FILE", env)
        self.assertEqual(env["GIT_AUTHOR_NAME"], "treadle")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertIn("core.hooksPath=/dev/null", core.GIT_OPTIONS)


if __name__ == "__main__":
    unittest.main()
