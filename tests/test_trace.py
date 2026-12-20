"""The adb trace log and helper logs, in a temp logs folder."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from hypothesis import given, settings, strategies as st

from app.cytb import trace


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.sub = mock.patch.object(trace.paths, "sub", return_value=self.dir)
        self.sub_mock = self.sub.start()
        self.addCleanup(self.sub.stop)
        t = mock.patch.object(trace.time, "strftime", return_value="12:34:56 ")
        self.strftime = t.start()
        self.addCleanup(t.stop)

    def log(self, name="adb-trace.txt"):
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def opened(self):
        """Records every open() the trace module makes."""
        calls = []
        real = open

        def spy(*a, **kw):
            calls.append((a, kw))
            return real(*a, **kw)

        p = mock.patch("app.cytb.trace.open", side_effect=spy, create=True)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def broken(self):
        self.sub_mock.side_effect = OSError("no folder")


class Path(Base):
    def test_in_logs_folder(self):
        self.assertEqual(trace._path("a.txt"), os.path.join(self.dir, "a.txt"))
        self.sub_mock.assert_called_with("logs")

    def test_none_when_folder_fails(self):
        self.broken()
        self.assertIsNone(trace._path("a.txt"))


class OpenLog(Base):
    def test_fresh_binary_file(self):
        with open(os.path.join(self.dir, "h.log"), "w") as f:
            f.write("old")
        f = trace.open_log("h.log")
        try:
            f.write(b"\x00new")
        finally:
            f.close()
        with open(os.path.join(self.dir, "h.log"), "rb") as f:
            self.assertEqual(f.read(), b"\x00new")

    def test_devnull_when_no_folder(self):
        self.broken()
        self.assertIs(trace.open_log("h.log"), subprocess.DEVNULL)

    def test_devnull_when_file_fails(self):
        os.mkdir(os.path.join(self.dir, "h.log"))
        self.assertIs(trace.open_log("h.log"), subprocess.DEVNULL)


class Save(Base):
    def test_writes_whole_text(self):
        trace.save("r.txt", "first")
        trace.save("r.txt", "Télé ✓\nline")
        with open(os.path.join(self.dir, "r.txt"), "rb") as f:
            self.assertEqual(f.read(), "Télé ✓\nline".encode("utf-8"))

    def test_opens_text_as_utf8(self):
        calls = self.opened()
        trace.save("r.txt", "x")
        self.assertEqual(calls, [((os.path.join(self.dir, "r.txt"), "w"), {"encoding": "utf-8"})])

    def test_no_folder_is_quiet(self):
        self.broken()
        trace.save("r.txt", "x")
        self.assertEqual(os.listdir(self.dir), [])

    def test_write_failure_is_quiet(self):
        os.mkdir(os.path.join(self.dir, "r.txt"))
        trace.save("r.txt", "x")


class Note(Base):
    def test_line_format(self):
        trace.note("hello")
        trace.note("  two  \r\n\r\n")
        self.assertEqual(self.log(), "12:34:56 hello\n12:34:56   two\n")
        self.strftime.assert_called_with("%H:%M:%S ")

    def test_not_text(self):
        trace.note(42)
        self.assertEqual(self.log(), "12:34:56 42\n")

    def test_carriage_returns_removed_inside(self):
        trace.note("a\rb")
        self.assertEqual(self.log(), "12:34:56 ab\n")

    def test_utf8(self):
        trace.note("Télé ✓")
        with open(os.path.join(self.dir, "adb-trace.txt"), "rb") as f:
            self.assertEqual(f.read(), "12:34:56 Télé ✓\n".encode("utf-8"))

    def test_appends_as_utf8(self):
        calls = self.opened()
        trace.note("x")
        self.assertEqual(calls, [((os.path.join(self.dir, "adb-trace.txt"), "a"), {"encoding": "utf-8"})])

    def test_no_folder_is_quiet(self):
        self.broken()
        trace.note("x")
        self.assertEqual(os.listdir(self.dir), [])

    def test_write_failure_is_quiet(self):
        os.mkdir(os.path.join(self.dir, "adb-trace.txt"))
        trace.note("x")

    def test_rotates_when_over_limit(self):
        with mock.patch.object(trace, "LIMIT", 10):
            with open(os.path.join(self.dir, "adb-trace.txt"), "w") as f:
                f.write("x" * 11)
            trace.note("new")
        self.assertEqual(self.log(), "12:34:56 new\n")
        self.assertEqual(self.log("adb-trace.txt.old"), "x" * 11)

    def test_keeps_at_limit(self):
        with mock.patch.object(trace, "LIMIT", 10):
            with open(os.path.join(self.dir, "adb-trace.txt"), "w") as f:
                f.write("x" * 10)
            trace.note("new")
        self.assertEqual(self.log(), "x" * 10 + "12:34:56 new\n")
        self.assertFalse(os.path.exists(os.path.join(self.dir, "adb-trace.txt.old")))

    def test_limit_is_two_megabytes(self):
        self.assertEqual(trace.LIMIT, 2 * 1024 * 1024)

    def test_fuzz_one_line_per_note(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.text(max_size=50))
        def check(text):
            p = os.path.join(self.dir, "adb-trace.txt")
            if os.path.exists(p):
                os.remove(p)
            trace.note(text)
            with open(p, encoding="utf-8", newline="") as f:
                got = f.read()
            self.assertEqual(got, "12:34:56 " + text.replace("\r", "").rstrip() + "\n")
        check()


class Command(Base):
    def test_args_after_exe_and_output(self):
        trace.command(["adb", "-s", "tv", "shell", 5], 0, " line1\nline2\n")
        self.assertEqual(self.log(), "12:34:56 -s tv shell 5 -> 0 line1 | line2\n")

    def test_long_output_cut_at_600(self):
        trace.command(["adb", "x"], 1, "a" * 601)
        self.assertEqual(self.log(), "12:34:56 x -> 1 " + "a" * 600 + " ...\n")

    def test_600_kept_whole(self):
        trace.command(["adb", "x"], 1, "b" * 600)
        self.assertEqual(self.log(), "12:34:56 x -> 1 " + "b" * 600 + "\n")

    def test_no_args_no_output(self):
        trace.command(["adb"], -1, "")
        self.assertEqual(self.log(), "12:34:56  -> -1\n")

    def test_fuzz_command_line(self):
        @settings(derandomize=True, deadline=None, max_examples=100)
        @given(st.lists(st.text(alphabet="abc -", max_size=5), max_size=4), st.integers(-3, 3),
               st.text(alphabet="xy\n ", max_size=700))
        def check(args, rc, out):
            with mock.patch.object(trace, "note") as note:
                trace.command(["adb"] + args, rc, out)
            shown = out if len(out) <= 600 else out[:600] + " ..."
            note.assert_called_once_with("%s -> %s %s" % (" ".join(args), rc, shown.strip().replace("\n", " | ")))
        check()


if __name__ == "__main__":
    unittest.main()
