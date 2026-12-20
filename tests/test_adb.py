"""adb.py: the runner, the Adb wrapper and its output parsing. subprocess is always patched: no real adb starts."""
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from hypothesis import HealthCheck, assume, given, settings, strategies as st

from app.cytb import adb as adbmod
from app.cytb.adb import Adb

PNG = b"\x89PNG\r\n\x1a\n" + b"rest"


class Proc:
    def __init__(self, rc=0, stdout=b"", stderr=b""):
        self.returncode, self.stdout, self.stderr = rc, stdout, stderr


class Rec:
    """A runner that records each call and answers from a queue (or one fixed answer)."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers) or [(0, "")], []

    def __call__(self, args, timeout=None):
        self.calls.append((list(args), timeout))
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


class Home(unittest.TestCase):
    def test_folder_of_the_exe(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(adbmod.home(os.path.join(d, "adb.exe")), d)

    def test_relative_exe_uses_working_folder(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.getcwd()
            os.chdir(d)
            try:
                self.assertEqual(adbmod.home("adb"), os.path.abspath(d))
            finally:
                os.chdir(old)

    def test_missing_folder_is_none(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(adbmod.home(os.path.join(d, "gone", "adb.exe")))

    def test_empty_and_none(self):
        self.assertIsNone(adbmod.home(None))
        self.assertIsNone(adbmod.home(""))

    def test_empty_never_picks_a_folder_in_working_dir(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("XXXX", "xxxx"):
                os.mkdir(os.path.join(d, name))
            old = os.getcwd()
            os.chdir(d)
            try:
                self.assertIsNone(adbmod.home(""))
            finally:
                os.chdir(old)


class DefaultRunner(unittest.TestCase):
    def run_with(self, args, proc=None, side_effect=None, **kw):
        with mock.patch.object(adbmod.subprocess, "run", return_value=proc, side_effect=side_effect) as run, \
                mock.patch.object(adbmod.trace, "command") as cmd:
            out = adbmod.default_runner(args, **kw)
        return out, run, cmd

    def test_passes_args_folder_and_timeout(self):
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "adb.exe")
            _, run, _ = self.run_with([exe, "devices"], Proc(), timeout=7)
        run.assert_called_once_with([exe, "devices"], cwd=d, capture_output=True, timeout=7, creationflags=0)

    def test_default_timeout_is_60(self):
        _, run, _ = self.run_with(["adb", "devices"], Proc())
        self.assertEqual(run.call_args.kwargs["timeout"], 60)

    def test_no_window_flag_used_when_present(self):
        with mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            _, run, _ = self.run_with(["adb", "x"], Proc())
        self.assertEqual(run.call_args.kwargs["creationflags"], 0x08000000)

    def test_no_flag_attribute_means_zero(self):
        saved = subprocess.__dict__.pop("CREATE_NO_WINDOW", None)
        try:
            _, run, _ = self.run_with(["adb", "x"], Proc())
        finally:
            if saved is not None:
                subprocess.CREATE_NO_WINDOW = saved
        self.assertEqual(run.call_args.kwargs["creationflags"], 0)

    def test_os_error(self):
        out, _, cmd = self.run_with(["adb", "x"], side_effect=OSError("no adb"))
        self.assertEqual(out, (1, "no adb"))
        cmd.assert_not_called()

    def test_timeout(self):
        e = subprocess.TimeoutExpired(["adb"], 5)
        out, _, _ = self.run_with(["adb", "x"], side_effect=e)
        self.assertEqual(out, (1, str(e)))

    def test_joins_stdout_and_stderr_and_drops_cr(self):
        out, _, cmd = self.run_with(["adb", "x"], Proc(3, b"a\r\nb", b"\r\nerr"))
        self.assertEqual(out, (3, "a\nb\nerr"))
        cmd.assert_called_once_with(["adb", "x"], 3, "a\nb\nerr")

    def test_none_streams(self):
        out, _, _ = self.run_with(["adb", "x"], Proc(0, None, None))
        self.assertEqual(out, (0, ""))

    def test_only_stdout_or_only_stderr(self):
        self.assertEqual(self.run_with(["adb"], Proc(0, b"o", None))[0], (0, "o"))
        self.assertEqual(self.run_with(["adb"], Proc(0, None, b"e"))[0], (0, "e"))

    def test_bad_utf8_replaced(self):
        out, _, _ = self.run_with(["adb", "x"], Proc(0, b"a\xffb"))
        self.assertEqual(out[1], "a\ufffdb")

    def test_utf8_decoded(self):
        out, _, _ = self.run_with(["adb", "x"], Proc(0, "é".encode("utf-8")))
        self.assertEqual(out[1], "é")

    def test_decodes_as_utf8_by_name(self):
        seen = []

        class Out(bytes):
            def __add__(self, other):
                return Out(bytes(self) + bytes(other))

            def decode(self, *a):
                seen.append(a)
                return bytes(self).decode(*a)
        self.run_with(["adb", "x"], Proc(0, Out(b"ok"), Out(b"")))
        self.assertEqual(seen, [("utf-8", "replace")])

    def test_screenshot_bytes_not_traced(self):
        _, _, cmd = self.run_with(["adb", "exec-out", "screencap", "-p"], Proc())
        cmd.assert_not_called()

    def test_short_args_ending_in_p_traced(self):
        _, _, cmd = self.run_with(["adb", "shell", "-p"], Proc())
        cmd.assert_called_once()

    def test_long_args_not_ending_in_p_traced(self):
        _, _, cmd = self.run_with(["adb", "exec-out", "screencap", "-q"], Proc())
        cmd.assert_called_once()

    def test_five_args_ending_in_p_not_traced(self):
        _, _, cmd = self.run_with(["adb", "-s", "t", "screencap", "-p"], Proc())
        cmd.assert_not_called()


class Wrapper(unittest.TestCase):
    def test_args_without_target(self):
        self.assertEqual(Adb("adb")._args("a", "b"), ["adb", "a", "b"])

    def test_args_with_target(self):
        self.assertEqual(Adb("adb", "1.2.3.4:5555")._args("a"), ["adb", "-s", "1.2.3.4:5555", "a"])

    def test_empty_target_ignored(self):
        self.assertEqual(Adb("adb", "")._args("a"), ["adb", "a"])

    def test_default_runner_is_used(self):
        self.assertIs(Adb("adb").runner, adbmod.default_runner)
        self.assertIsNone(Adb("adb").target)

    def test_run_default_timeout(self):
        r = Rec()
        Adb("adb", runner=r).run("x")
        self.assertEqual(r.calls, [(["adb", "x"], 60)])

    def test_run_returns_runner_answer(self):
        self.assertEqual(Adb("adb", runner=Rec((4, "out"))).run("x", timeout=3), (4, "out"))

    def test_shell(self):
        r = Rec((0, "hi"))
        self.assertEqual(Adb("adb", "t", runner=r).shell("ls"), (0, "hi"))
        self.assertEqual(r.calls, [(["adb", "-s", "t", "shell", "ls"], 60)])

    def test_shell_timeout(self):
        r = Rec()
        Adb("adb", runner=r).shell("ls", timeout=4)
        self.assertEqual(r.calls[0][1], 4)


class Connect(unittest.TestCase):
    def call(self, rc, out):
        r = Rec((rc, out))
        ok = Adb("adb", "ignored", runner=r).connect("1.2.3.4:5555")
        self.assertEqual(r.calls, [(["adb", "connect", "1.2.3.4:5555"], 20)])
        return ok

    def test_connected(self):
        self.assertTrue(self.call(0, "connected to 1.2.3.4:5555"))

    def test_already_connected(self):
        self.assertTrue(self.call(0, "already connected to 1.2.3.4:5555"))

    def test_bad_rc(self):
        self.assertFalse(self.call(1, "connected to x"))

    def test_cannot(self):
        self.assertFalse(self.call(0, "cannot connect to x: connected"))

    def test_failed(self):
        self.assertFalse(self.call(0, "failed to authenticate; connected"))

    def test_no_word(self):
        self.assertFalse(self.call(0, "unable"))


class Pair(unittest.TestCase):
    def call(self, rc, out):
        r = Rec((rc, out))
        ok = Adb("adb", runner=r).pair("1.2.3.4:37001", "123456")
        self.assertEqual(r.calls, [(["adb", "pair", "1.2.3.4:37001", "123456"], 30)])
        return ok

    def test_paired(self):
        self.assertTrue(self.call(0, "Successfully paired to 1.2.3.4:37001"))

    def test_bad_rc(self):
        self.assertFalse(self.call(1, "Successfully paired"))

    def test_wrong_code(self):
        self.assertFalse(self.call(0, "Failed: Wrong password"))


class StateAndProps(unittest.TestCase):
    def test_state(self):
        r = Rec((0, " device\n"))
        self.assertEqual(Adb("adb", runner=r).state(), "device")
        self.assertEqual(r.calls, [(["adb", "get-state"], 10)])

    def test_state_error(self):
        self.assertEqual(Adb("adb", runner=Rec((1, "error: no device"))).state(), "")

    def test_getprop(self):
        r = Rec((0, " AFTDEC012E \n"))
        self.assertEqual(Adb("adb", runner=r).getprop("ro.product.model"), "AFTDEC012E")
        self.assertEqual(r.calls, [(["adb", "shell", "getprop ro.product.model"], 10)])

    def test_getprop_error(self):
        self.assertEqual(Adb("adb", runner=Rec((1, "x"))).getprop("a"), "")


class Packages(unittest.TestCase):
    def test_commands(self):
        for flag, cmd in (("", "pm list packages --user 0"), ("-e", "pm list packages -e --user 0"),
                          ("-d", "pm list packages -d --user 0")):
            r = Rec((0, ""))
            Adb("adb", runner=r).packages(flag)
            self.assertEqual(r.calls, [(["adb", "shell", cmd], 60)])

    def test_default_flag_is_all(self):
        r = Rec((0, ""))
        Adb("adb", runner=r).packages()
        self.assertEqual(r.calls[0][0][2], "pm list packages --user 0")

    def test_parses_names(self):
        out = "package:a.b.c\n  package:d.e.f  \nnot:g.h\npackage:x.y uid:1000\njunk\n"
        self.assertEqual(Adb("adb", runner=Rec((0, out))).packages(), ["a.b.c", "d.e.f", "x.y"])

    def test_error_is_none(self):
        self.assertIsNone(Adb("adb", runner=Rec((1, "package:a.b"))).packages())

    def test_empty(self):
        self.assertEqual(Adb("adb", runner=Rec((0, ""))).packages(), [])

    @settings(derandomize=True, deadline=None, suppress_health_check=[HealthCheck.differing_executors], max_examples=200)
    @given(st.lists(st.tuples(st.sampled_from(["package:", "", "pkg:", " package:", "Package:"]),
                              st.text(alphabet="abc.:_ \t=1", max_size=12)), max_size=10))
    def test_fuzz_parse(self, lines):
        out = "\n".join(a + b for a, b in lines)
        lines = [l.strip() for l in out.splitlines()]
        assume(not any(l.startswith("package:") and not l[8:].split() for l in lines))   # see the skipped bug test
        want = [l[8:].split()[0] for l in lines if l.startswith("package:")]
        self.assertEqual(Adb("adb", runner=Rec((0, out))).packages(), want)

    def test_bare_package_line(self):
        self.assertEqual(Adb("adb", runner=Rec((0, "package:a.b\npackage:\n"))).packages(), ["a.b"])


class Toggle(unittest.TestCase):
    def test_disable(self):
        r = Rec((0, " Package a.b new state: disabled-user \n"))
        self.assertEqual(Adb("adb", runner=r).disable("a.b"), (True, "Package a.b new state: disabled-user"))
        self.assertEqual(r.calls, [(["adb", "shell", "pm disable-user --user 0 a.b"], 60)])

    def test_disable_bad_rc(self):
        self.assertEqual(Adb("adb", runner=Rec((1, "disabled-user"))).disable("a.b"), (False, "disabled-user"))

    def test_disable_no_word(self):
        self.assertEqual(Adb("adb", runner=Rec((0, "error"))).disable("a.b")[0], False)

    def test_enable(self):
        r = Rec((0, "Package a.b new state: enabled\n"))
        self.assertEqual(Adb("adb", runner=r).enable("a.b"), (True, "Package a.b new state: enabled"))
        self.assertEqual(r.calls, [(["adb", "shell", "pm enable a.b"], 60)])

    def test_enable_bad_rc(self):
        self.assertEqual(Adb("adb", runner=Rec((1, " enabled "))).enable("a.b"), (False, "enabled"))

    def test_enable_no_word(self):
        self.assertFalse(Adb("adb", runner=Rec((0, "nope"))).enable("a.b")[0])


class Key(unittest.TestCase):
    def test_key(self):
        r = Rec((0, ""))
        self.assertIs(Adb("adb", runner=r).key("26"), True)
        self.assertEqual(r.calls, [(["adb", "shell", "input keyevent 26"], 10)])

    def test_key_failed(self):
        self.assertIs(Adb("adb", runner=Rec((1, ""))).key(3), False)

    def test_bad_code_refused(self):
        with self.assertRaises(ValueError):
            Adb("adb", runner=Rec()).key("3; rm")


class Screencap(unittest.TestCase):
    def cap(self, proc=None, side_effect=None, exe="adb", target="t"):
        with mock.patch.object(adbmod.subprocess, "run", return_value=proc, side_effect=side_effect) as run:
            out = Adb(exe, target).screencap()
        return out, run

    def test_png(self):
        with tempfile.TemporaryDirectory() as d:
            exe = os.path.join(d, "adb.exe")
            out, run = self.cap(Proc(0, PNG), exe=exe)
        self.assertEqual(out, PNG)
        run.assert_called_once_with([exe, "-s", "t", "exec-out", "screencap", "-p"], cwd=d, capture_output=True,
                                    timeout=15, creationflags=0)

    def test_no_window_flag(self):
        with mock.patch.object(subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            _, run = self.cap(Proc(0, PNG))
        self.assertEqual(run.call_args.kwargs["creationflags"], 0x08000000)

    def test_bad_rc(self):
        self.assertIsNone(self.cap(Proc(1, PNG))[0])

    def test_not_png(self):
        self.assertIsNone(self.cap(Proc(0, b"\x89PNG\r\n\x1a_more"))[0])

    def test_os_error(self):
        self.assertIsNone(self.cap(side_effect=OSError("x"))[0])

    def test_timeout(self):
        self.assertIsNone(self.cap(side_effect=subprocess.TimeoutExpired(["adb"], 15))[0])


class Install(unittest.TestCase):
    def test_success(self):
        r = Rec((0, "Performing Streamed Install\nSuccess\n"))
        self.assertEqual(Adb("adb", runner=r).install("C:/a.apk"), (True, "Performing Streamed Install\nSuccess"))
        self.assertEqual(r.calls, [(["adb", "install", "-r", "C:/a.apk"], 300)])

    def test_bad_rc(self):
        self.assertEqual(Adb("adb", runner=Rec((1, "Success"))).install("a.apk"), (False, "Success"))

    def test_failure_text(self):
        self.assertFalse(Adb("adb", runner=Rec((0, "Failure [INSTALL_FAILED]"))).install("a.apk")[0])


if __name__ == "__main__":
    unittest.main()
