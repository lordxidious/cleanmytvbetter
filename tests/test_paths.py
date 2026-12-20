"""Where data and the app's own files are, on Windows and elsewhere, frozen or from source."""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from hypothesis import given, settings, strategies as st

from app.cytb import paths


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)

    def env(self, **values):
        p = mock.patch.dict(os.environ, values)
        p.start()
        self.addCleanup(p.stop)

    def platform(self, name):
        p = mock.patch.object(paths.sys, "platform", name)
        p.start()
        self.addCleanup(p.stop)


class DataDir(Base):
    def test_windows_uses_localappdata(self):
        self.platform("win32")
        self.env(LOCALAPPDATA=os.path.join(self.dir, "local"), HOME=os.path.join(self.dir, "home"))
        d = paths.data_dir()
        self.assertEqual(d, os.path.join(self.dir, "local", "CleanYourTVBetter"))
        self.assertTrue(os.path.isdir(d))

    def test_windows_without_localappdata_uses_home(self):
        self.platform("win32")
        self.env(HOME=self.dir)
        os.environ.pop("LOCALAPPDATA", None)
        self.assertEqual(paths.data_dir(), os.path.join(self.dir, ".cleanyourtvbetter"))

    def test_windows_empty_localappdata_uses_home(self):
        self.platform("win32")
        self.env(HOME=self.dir, LOCALAPPDATA="")
        self.assertEqual(paths.data_dir(), os.path.join(self.dir, ".cleanyourtvbetter"))

    def test_elsewhere_ignores_localappdata(self):
        for name in ("linux", "darwin"):
            self.platform(name)
            self.env(LOCALAPPDATA=os.path.join(self.dir, "local"), HOME=self.dir)
            d = paths.data_dir()
            self.assertEqual(d, os.path.join(self.dir, ".cleanyourtvbetter"))
            self.assertTrue(os.path.isdir(d))
            self.assertFalse(os.path.exists(os.path.join(self.dir, "local")))

    def test_existing_folder_is_fine(self):
        self.platform("linux")
        self.env(HOME=self.dir)
        self.assertEqual(paths.data_dir(), paths.data_dir())

    def test_folder_name_with_spaces_and_accents(self):
        self.platform("win32")
        base = os.path.join(self.dir, "Zoë Smith", "App Data")
        self.env(LOCALAPPDATA=base)
        self.assertEqual(paths.data_dir(), os.path.join(base, "CleanYourTVBetter"))
        self.assertTrue(os.path.isdir(os.path.join(base, "CleanYourTVBetter")))

    def test_makes_parent_folders(self):
        self.platform("win32")
        base = os.path.join(self.dir, "a", "b")
        self.env(LOCALAPPDATA=base)
        self.assertTrue(os.path.isdir(paths.data_dir()))


class Sub(Base):
    def test_makes_nested_folder(self):
        with mock.patch.object(paths, "data_dir", return_value=self.dir):
            p = paths.sub("logs", "x")
            self.assertEqual(p, os.path.join(self.dir, "logs", "x"))
            self.assertTrue(os.path.isdir(p))
            self.assertEqual(paths.sub("logs", "x"), p)

    def test_no_parts_is_data_dir(self):
        with mock.patch.object(paths, "data_dir", return_value=self.dir):
            self.assertEqual(paths.sub(), self.dir)


class ProgramDir(Base):
    def source(self):
        return os.path.dirname(os.path.dirname(os.path.abspath(paths.__file__)))

    def test_from_source_is_app_folder(self):
        d = paths.program_dir()
        self.assertEqual(d, self.source())
        self.assertTrue(os.path.isfile(os.path.join(d, "cytb", "paths.py")))
        self.assertTrue(os.path.isabs(d))

    def test_frozen_looked_up_with_false_default(self):
        seen = []

        def spy(obj, name, *default):
            seen.append((obj, name) + default)
            return getattr(obj, name, *default)

        with mock.patch("app.cytb.paths.getattr", side_effect=spy, create=True):
            paths.program_dir()
        self.assertEqual(seen, [(sys, "frozen", False)])

    def test_frozen_uses_unpack_folder(self):
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", self.dir, create=True):
            self.assertEqual(paths.program_dir(), self.dir)

    def test_frozen_without_unpack_folder(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            if hasattr(sys, "_MEIPASS"):
                self.skipTest("_MEIPASS is set")
            self.assertEqual(paths.program_dir(), self.source())

    def test_unpack_folder_alone_is_not_frozen(self):
        if hasattr(sys, "frozen"):
            self.skipTest("frozen is set")
        with mock.patch.object(sys, "_MEIPASS", self.dir, create=True):
            self.assertEqual(paths.program_dir(), self.source())

    def test_frozen_false_is_source(self):
        with mock.patch.object(sys, "frozen", False, create=True), \
                mock.patch.object(sys, "_MEIPASS", self.dir, create=True):
            self.assertEqual(paths.program_dir(), self.source())


class Resource(Base):
    def setUp(self):
        super().setUp()
        self.here = os.path.join(self.dir, "app")
        os.makedirs(self.here)
        p = mock.patch.object(paths, "program_dir", return_value=self.here)
        p.start()
        self.addCleanup(p.stop)

    def touch(self, *parts):
        p = os.path.join(*parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
        return p

    def test_inside_program_dir_first(self):
        mine = self.touch(self.here, "platforms", "f")
        self.touch(self.dir, "platforms", "f")
        self.assertEqual(paths.resource("platforms", "f"), mine)

    def test_repo_root_next(self):
        root = self.touch(self.dir, "platforms", "f")
        self.assertEqual(paths.resource("platforms", "f"), root)

    def test_missing_points_inside_program_dir(self):
        self.assertEqual(paths.resource("platforms", "f"), os.path.join(self.here, "platforms", "f"))

    def test_fuzz_missing_names_stay_inside(self):
        @settings(derandomize=True, deadline=None, max_examples=100)
        @given(st.lists(st.text(st.characters(whitelist_categories=("L", "N"), whitelist_characters=" -_."),
                                min_size=1, max_size=8).filter(lambda s: s not in (".", "..", "app")), min_size=1, max_size=3))
        def check(parts):
            p = paths.resource(*parts)
            self.assertEqual(p, os.path.join(self.here, *parts))
        check()


if __name__ == "__main__":
    unittest.main()
