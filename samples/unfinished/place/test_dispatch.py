import unittest

from dispatch import DispatchQueue, send


class DispatchCases(unittest.TestCase):
    def test_urgent(self):
        queue = DispatchQueue()
        send(queue, "urgent")
        self.assertEqual(queue.pending, [1])

    def test_routine(self):
        queue = DispatchQueue()
        send(queue, "routine")
        self.assertEqual(queue.pending, [2])
