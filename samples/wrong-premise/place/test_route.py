import unittest

from route import route


class RouteCases(unittest.TestCase):
    def test_default(self):
        self.assertEqual(route(""), "central")

    def test_explicit(self):
        self.assertEqual(route("north"), "north")
