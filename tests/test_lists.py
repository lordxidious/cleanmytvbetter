import os
import unittest

from app.cytb import lists

EX = os.path.join(os.path.dirname(__file__), "fixtures", "examples")


class Parse(unittest.TestCase):
    def test_comments_blank_and_trailing_notes_dropped(self):
        self.assertEqual(lists.parse("# head\n\ncom.a.b   # note\n  com.c.d\ncom.a.b\n"), ["com.a.b", "com.c.d"])

    def test_bom_stripped(self):
        self.assertEqual(lists.parse("﻿com.a.b\n"), ["com.a.b"])

    def test_bad_name_refused(self):
        with self.assertRaises(lists.ListError):
            lists.parse("com.a.b\nrm -rf /\n")

    def test_empty_list_refused(self):
        with self.assertRaises(lists.ListError):
            lists.parse("# only comments\n\n")

    def test_real_list_parses(self):
        with open(os.path.join(EX, "acer-ar3-r3", "debloat.txt"), encoding="utf-8") as f:
            pkgs = lists.parse(f.read())
        self.assertIn("com.google.android.feedback", pkgs)
        self.assertTrue(all(lists.PKG_RE.match(p) for p in pkgs))


class Find(unittest.TestCase):
    def test_model_in_folder_name(self):
        hit = lists.find(EX, "AFTDEC012E")
        self.assertEqual(hit[0], "amazon-fire-tv-aftdec012e")

    def test_unknown_model(self):
        self.assertIsNone(lists.find(EX, "ZZ-NOPE-9000"))

    def test_short_model_never_matches(self):
        self.assertIsNone(lists.find(EX, "R3"))
        self.assertIsNone(lists.find(EX, ""))


if __name__ == "__main__":
    unittest.main()
