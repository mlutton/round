import unittest

from slug import slugify


class SlugTests(unittest.TestCase):
    def test_words(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_collapse(self):
        self.assertEqual(slugify("a  --  b"), "a-b")

    def test_trim(self):
        self.assertEqual(slugify("  Hi!  "), "hi")


if __name__ == "__main__":
    unittest.main()
