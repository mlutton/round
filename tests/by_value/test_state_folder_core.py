"""What Treadle decides about work under its state folder, tested on values: no folder made, no process started."""

import stat
import unittest

from treadle.core import state_folder as core


class NameTests(unittest.TestCase):
    def test_a_plain_name_passes(self):
        for name in ("a", "places", "repo%3Asomeone%2Fproject%2312.lock", "x.git", "-odd", "a b"):
            self.assertIsNone(core.check_name(name), name)

    def test_a_name_that_is_not_one_plain_component_is_refused(self):
        for name in ("", ".", "..", "a/b", "/a", "a/", "a\0b", "x" * 256, None, 7, b"a"):
            refusal = core.check_name(name)
            self.assertIsInstance(refusal, core.Refusal, repr(name))
            self.assertEqual((refusal.kind, refusal.code), ("unsafe", "bad_name"))

    def test_the_longest_name_is_counted_in_bytes(self):
        self.assertIsNone(core.check_name("x" * 255))
        self.assertIsNotNone(core.check_name("é" * 128))  # 256 bytes

    def test_a_refusal_is_one_line(self):
        self.assertNotIn("\n", core.check_name("a\nb/c").message)
        self.assertNotIn("\n", core.parts_of("../a\nb").message)


class PathTests(unittest.TestCase):
    def test_a_relative_path_is_its_names(self):
        self.assertEqual(core.parts_of("clones/repo/acme/widget.git"), ("clones", "repo", "acme", "widget.git"))
        self.assertEqual(core.parts_of("a"), ("a",))

    def test_a_path_that_leaves_the_folder_is_refused(self):
        for path in ("..", "../x", "a/../b", "a/..", "/etc", "/", "a/../../b"):
            refusal = core.parts_of(path)
            self.assertIsInstance(refusal, core.Refusal, path)
            self.assertEqual(refusal.kind, "unsafe", path)
            self.assertEqual(refusal.code, "leaves_folder" if path.startswith("/") or ".." in path.split("/") else "bad_name", path)

    def test_an_empty_or_dotted_part_is_refused(self):
        for path in ("", "a//b", "./a", "a/./b", "a/", None, 3):
            self.assertIsInstance(core.parts_of(path), core.Refusal, repr(path))


class KindTests(unittest.TestCase):
    def test_a_mode_gives_what_the_entry_is(self):
        self.assertEqual(core.kind_of_mode(stat.S_IFDIR | 0o755), "folder")
        self.assertEqual(core.kind_of_mode(stat.S_IFLNK | 0o777), "link")
        for mode in (stat.S_IFREG | 0o644, stat.S_IFIFO, stat.S_IFSOCK, stat.S_IFCHR):
            self.assertEqual(core.kind_of_mode(mode), "other")

    def test_a_missing_folder_is_made_a_real_one_used_and_the_rest_refused(self):
        self.assertEqual(core.plan_child("missing", "/s/clones"), "make")
        self.assertEqual(core.plan_child("folder", "/s/clones"), "use")
        for kind in ("link", "other"):
            refusal = core.plan_child(kind, "/s/clones")
            self.assertEqual((refusal.kind, refusal.code), ("unsafe", "not_a_folder"))
            self.assertIn(kind, refusal.message)

    def test_opening_says_the_real_cause(self):
        for name in ("ELOOP", "ENOTDIR"):
            self.assertEqual(core.open_failure("/s/x", name, "x").code, "not_a_folder")
        refusal = core.open_failure("/s/x", "EACCES", "Permission denied")
        self.assertEqual((refusal.kind, refusal.code), ("failed", "cannot_open"))
        self.assertIn("Permission denied", refusal.message)
        self.assertEqual(core.open_failure("/s/x", None, "x").code, "cannot_open")

    def test_a_failure_names_the_thing_and_the_why(self):
        refusal = core.failure("not_removed", "p1", "removed", "boom")
        self.assertEqual((refusal.kind, refusal.code, refusal.message), ("failed", "not_removed", "p1 could not be removed: boom"))


class LockTests(unittest.TestCase):
    def test_only_the_errors_that_mean_held_mean_held(self):
        for name in ("EWOULDBLOCK", "EAGAIN", "EACCES"):
            self.assertTrue(core.lock_is_held(name), name)
        for name in ("EIO", "ENOLCK", "EBADF", None, ""):
            self.assertFalse(core.lock_is_held(name), name)


class RemovalTests(unittest.TestCase):
    def test_a_folder_is_a_tree_and_a_link_or_file_is_unlinked(self):
        self.assertEqual(core.plan_removal("a", "folder"), core.Removal("a", "tree"))
        self.assertEqual(core.plan_removal("a", "link"), core.Removal("a", "unlink"))
        self.assertEqual(core.plan_removal("a", "other"), core.Removal("a", "unlink"))

    def test_removal_takes_only_a_checked_name_that_is_there(self):
        for name in ("", "..", "a/b", None):
            self.assertIsInstance(core.plan_removal(name, "folder"), core.Refusal, repr(name))
        self.assertEqual(core.plan_removal("a", "missing").code, "not_there")

    def test_an_entry_that_is_not_a_folder_is_unlinked_whatever_its_device(self):
        for kind in ("link", "other"):
            self.assertEqual(core.plan_entry(kind, 8, 7, None, None), "unlink")

    def test_a_folder_is_entered_only_on_the_same_device_and_mount(self):
        self.assertEqual(core.plan_entry("folder", 7, 7, 30, 30), "descend")
        self.assertEqual(core.plan_entry("folder", 8, 7, 30, 30).code, "other_device")
        self.assertEqual(core.plan_entry("folder", 7, 7, 31, 30).code, "other_mount")  # a bind mount has the same device
        self.assertEqual(core.plan_entry("folder", 7, 7, None, 30).code, "mount_unknown")
        self.assertEqual(core.plan_entry("folder", 7, 7, 30, None).code, "mount_unknown")

    def test_the_mount_id_is_read_from_fdinfo_text(self):
        self.assertEqual(core.parse_mount_id("pos:\t0\nflags:\t0\nmnt_id:\t42\nino:\t5\n"), 42)
        for text in ("", "mnt_id:\tx\n", "pos:\t0\n", "mnt_id:\t\n"):
            self.assertIsNone(core.parse_mount_id(text), text)

    def test_the_entry_opened_must_be_the_one_looked_at(self):
        self.assertIsNone(core.check_same_entry((1, 2), (1, 2), "p"))
        for now in ((1, 3), (2, 2)):
            refusal = core.check_same_entry((1, 2), now, "p")
            self.assertEqual((refusal.kind, refusal.code), ("unsafe", "swapped"))

    def test_a_folder_without_the_owners_full_access_is_made_writable_and_no_other_bit_is_lost(self):
        self.assertIsNone(core.needs_owner_access(stat.S_IFDIR | 0o755))
        self.assertEqual(core.needs_owner_access(stat.S_IFDIR | 0o500), 0o700)
        self.assertEqual(core.needs_owner_access(stat.S_IFDIR | 0o000), 0o700)
        self.assertEqual(core.needs_owner_access(stat.S_IFDIR | 0o154), 0o754)
        self.assertEqual(core.needs_owner_access(stat.S_IFDIR | 0o1500), 0o1700)  # the sticky bit stays


class ScratchTests(unittest.TestCase):
    def test_a_scratch_name_is_a_checked_prefix_and_a_token(self):
        self.assertEqual(core.scratch_name("index-", "0123456789ab"), "index-0123456789ab")

    def test_anything_else_is_refused(self):
        for prefix, token in (("", "0123456789ab"), ("../", "0123456789ab"), ("Index-", "0123456789ab"),
                              ("a/b", "0123456789ab"), ("index-", "xyz"), ("index-", "0123456789abc"), ("index-", "../../..")):
            self.assertIsInstance(core.scratch_name(prefix, token), core.Refusal, (prefix, token))


if __name__ == "__main__":
    unittest.main()
