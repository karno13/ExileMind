import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from main import run


class QueueTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "db"

    def test_resume(self):
        self.assertEqual(run(self.path, 2), (2, 100, 74))
        self.assertEqual(run(self.path, status=True), (2, 100, 74))
        self.assertEqual(run(self.path), (100, 100, 100))

    def test_no_duplicates(self):
        self.assertEqual(run(self.path), run(self.path))

    def test_empty(self):
        self.assertEqual(run(self.path, status=True), (0, 0, None))
