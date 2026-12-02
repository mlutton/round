import unittest
from pathlib import Path

from capacity import controller_mode


class CapacityTests(unittest.TestCase):
    def test_unknown(self):
        self.assertEqual(controller_mode("tmpfs\n"), "unknown")


class ControllerModeCases(unittest.TestCase):
    def test_unified_host_capture(self):
        capture = Path(__file__).with_name("host-filesystem.txt")
        self.assertEqual(controller_mode(capture.read_text()), "unified")

    def test_legacy(self):
        self.assertEqual(controller_mode("cgroupfs\n"), "legacy")
