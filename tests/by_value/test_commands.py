"""The {support} placeholder: the decision by value, and the shell's one step of resolving the path."""

import unittest
from pathlib import Path

from treadle.core import commands as core
from treadle.shell import commands as shell


class Decision(unittest.TestCase):
    def test_the_placeholder_is_replaced_in_arguments_only(self):
        self.assertEqual(
            core.substitute_support(["{support}", "a", "x/{support}/y"], "/s"), ["{support}", "a", "x//s/y"]
        )

    def test_no_support_leaves_a_command_without_the_placeholder_as_it_is(self):
        self.assertEqual(core.substitute_support(["run", "a"], None), ["run", "a"])

    def test_no_support_refuses_a_command_that_asks_for_it(self):
        with self.assertRaises(ValueError):
            core.substitute_support(["run", "{support}"], None)


class Shell(unittest.TestCase):
    def test_the_path_is_made_absolute_beside_the_item_file(self):
        found = shell.substitute_support(["run", "{support}"], Path("/items/one/item.json"), "../support")
        self.assertEqual(found, ["run", str(Path("/items/support").resolve())])

    def test_no_support_goes_to_the_decision(self):
        self.assertEqual(shell.substitute_support(["run"], Path("item.json"), None), ["run"])
        with self.assertRaises(ValueError):
            shell.substitute_support(["run", "{support}"], Path("item.json"), None)


if __name__ == "__main__":
    unittest.main()
