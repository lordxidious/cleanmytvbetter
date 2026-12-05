import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import builder  # noqa: E402


def machine(**over):
    s = {"os": "WINDOWS 11", "sys": "Windows", "arch": "X64", "python": "3.15.2", "version": "1.0.0", "git": True,
         "java": 17, "jdk": True, "sdk": "C:\\Sdk", "apk": True}
    s.update(over)
    return s


class Menu(unittest.TestCase):
    def test_every_line_is_the_same_width(self):
        for s in (machine(), machine(apk=False, java=0, git=False, python="3.12.1")):
            lines = builder.render(s, last="FAILED · A VERY LONG REASON " * 6)
            self.assertEqual(len({len(l) for l in lines}), 1)

    def test_build_waits_for_the_launcher(self):
        self.assertFalse(builder.available(machine(apk=False), "1"))
        self.assertTrue(builder.available(machine(), "1"))

    def test_launcher_needs_a_full_jdk_and_git(self):
        self.assertFalse(builder.available(machine(jdk=False), "2"))
        self.assertFalse(builder.available(machine(java=11), "2"))
        self.assertFalse(builder.available(machine(git=False), "2"))
        self.assertTrue(builder.available(machine(), "2"))

    def test_old_python_blocks_build_run_and_tests(self):
        for key in ("1", "3", "4"):
            self.assertFalse(builder.available(machine(python="3.13.5"), key))
        self.assertTrue(builder.available(machine(python="3.13.5"), "5"))


class Parts(unittest.TestCase):
    def test_sdk_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(builder.sdk_missing(d), builder.ANDROID_PACKAGES)
            os.makedirs(os.path.join(d, "platforms", "android-34"))
            open(os.path.join(d, "platforms", "android-34", "android.jar"), "w").close()
            os.makedirs(os.path.join(d, "build-tools", "34.0.0"))
            self.assertEqual(builder.sdk_missing(d), [])

    def test_zip_cannot_write_outside_its_folder(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("../evil.txt", "x")
        with tempfile.TemporaryDirectory() as d, zipfile.ZipFile(buf) as z:
            with self.assertRaises(ValueError):
                builder.safe_extract(z, os.path.join(d, "out"))
            self.assertFalse(os.path.exists(os.path.join(d, "evil.txt")))

    def test_launcher_commit_is_pinned(self):
        self.assertRegex(builder.LAUNCHER_COMMIT, r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()


class Excludes(unittest.TestCase):
    def test_unused_packages_left_out(self):
        import importlib
        b = importlib.import_module("build")
        cmd = b.build_command("1.0.2", [], False)
        for mod in ("cryptography", "setuptools", "pkg_resources"):
            self.assertIn(mod, [cmd[i + 1] for i, a in enumerate(cmd) if a == "--exclude-module"])

