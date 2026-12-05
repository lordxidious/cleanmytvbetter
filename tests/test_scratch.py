"""Tests never write to the PC's real app data: the app's data and logs folders are inside the scratch folder."""
import os
import unittest

from app.cytb import paths, trace
from tests import SCRATCH


class Scratch(unittest.TestCase):
    def test_data_folder_is_scratch(self):
        root = os.path.realpath(SCRATCH)
        self.assertTrue(os.path.realpath(paths.data_dir()).startswith(root), paths.data_dir())
        self.assertTrue(os.path.realpath(paths.sub("logs")).startswith(root))

    def test_trace_goes_to_scratch(self):
        trace.note("scratch check")
        log = os.path.join(paths.sub("logs"), "adb-trace.txt")
        self.assertTrue(os.path.realpath(log).startswith(os.path.realpath(SCRATCH)))
        with open(log, encoding="utf-8") as f:
            self.assertIn("scratch check", f.read())


if __name__ == "__main__":
    unittest.main()
