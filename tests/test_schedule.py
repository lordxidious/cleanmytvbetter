import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from hypothesis import given, settings, strategies as st

from app.cytb import schedule


class Schedule(unittest.TestCase):
    def test_weekly_task_for_the_chosen_day_and_time(self):
        with mock.patch.object(schedule, "app_command", return_value=["C:\\Program Files\\CYT\\CleanYourTVBetter 1.0.0.exe"]):
            args = schedule.schtasks_args({"weekly_check": True, "check_day": "Friday", "check_time": "21:00"})
        self.assertEqual(args[:5], ["schtasks", "/Create", "/TN", schedule.TASK, "/TR"])
        self.assertEqual(args[5], '"C:\\Program Files\\CYT\\CleanYourTVBetter 1.0.0.exe" --weekly-check')
        self.assertEqual(args[6:], ["/SC", "WEEKLY", "/D", "FRI", "/ST", "21:00", "/IT", "/F"])

    def test_turning_it_off_deletes_the_task(self):
        self.assertEqual(schedule.schtasks_args({"weekly_check": False}), ["schtasks", "/Delete", "/TN", schedule.TASK, "/F"])

    def test_odd_values_fall_back_to_sunday_morning(self):
        args = schedule.schtasks_args({"weekly_check": True, "check_day": "Caturday", "check_time": "25:99"})
        self.assertIn("SUN", args)
        self.assertIn("09:00", args)

    def test_task_run_fits_schtasks_limit(self):
        with mock.patch.object(schedule, "app_command", return_value=["C:\\Users\\Some Long Name\\AppData\\Local\\x.exe"]):
            self.assertLessEqual(len(schedule.task_run()), 262)


PS = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
      "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
      "$n = $x.GetElementsByTagName('text'); $n.Item(0).AppendChild($x.CreateTextNode('%s')) > $null;"
      "$n.Item(1).AppendChild($x.CreateTextNode('%s')) > $null;"
      "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
      "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show("
      "[Windows.UI.Notifications.ToastNotification]::new($x))")


class Result:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


class Runner:
    """Records each call and answers with a Result, or raises."""
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result or Result(), error, []

    def __call__(self, args, **kw):
        self.calls.append((list(args), kw))
        if self.error:
            raise self.error
        return self.result


def on_windows(test):
    p = mock.patch.object(schedule.sys, "platform", "win32")
    p.start()
    test.addCleanup(p.stop)


class AppCommand(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.py = os.path.join(self.dir, "python.exe")
        p = mock.patch.object(sys, "executable", self.py)
        p.start()
        self.addCleanup(p.stop)

    def test_frozen_runs_the_exe(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(schedule.app_command(), [self.py])

    def test_source_uses_pythonw_when_there(self):
        pyw = os.path.join(self.dir, "pythonw.exe")
        open(pyw, "w").close()
        with mock.patch.object(schedule.paths, "program_dir", return_value="P"):
            self.assertEqual(schedule.app_command(), [pyw, os.path.join("P", "CleanYourTVBetter.py")])

    def test_source_falls_back_to_python(self):
        with mock.patch.object(schedule.paths, "program_dir", return_value="P"):
            self.assertEqual(schedule.app_command(), [self.py, os.path.join("P", "CleanYourTVBetter.py")])

    def test_pythonw_folder_is_not_a_file(self):
        os.mkdir(os.path.join(self.dir, "pythonw.exe"))
        with mock.patch.object(schedule.paths, "program_dir", return_value="P"):
            self.assertEqual(schedule.app_command()[0], self.py)

    def test_frozen_looked_up_with_false_default(self):
        seen = []

        def spy(obj, name, *default):
            seen.append((obj, name) + default)
            return getattr(obj, name, *default)

        with mock.patch("app.cytb.schedule.getattr", side_effect=spy, create=True), \
                mock.patch.object(schedule.paths, "program_dir", return_value="P"):
            schedule.app_command()
        self.assertEqual(seen, [(sys, "frozen", False)])

    def test_not_frozen_when_false(self):
        with mock.patch.object(sys, "frozen", False, create=True), \
                mock.patch.object(schedule.paths, "program_dir", return_value="P"):
            self.assertEqual(len(schedule.app_command()), 2)

    def test_real_script_path(self):
        if hasattr(sys, "frozen"):
            self.skipTest("frozen")
        cmd = schedule.app_command()
        self.assertEqual(cmd[1], os.path.join(schedule.paths.program_dir(), "CleanYourTVBetter.py"))


class TaskRun(unittest.TestCase):
    def test_each_part_quoted(self):
        with mock.patch.object(schedule, "app_command", return_value=["C:\\a b\\py.exe", "C:\\x y\\app.py"]):
            self.assertEqual(schedule.task_run(), '"C:\\a b\\py.exe" "C:\\x y\\app.py" --weekly-check')


class Args(unittest.TestCase):
    def args(self, **s):
        with mock.patch.object(schedule, "app_command", return_value=["X"]):
            return schedule.schtasks_args(s)

    def test_every_day(self):
        for name, code in (("Sunday", "SUN"), ("Monday", "MON"), ("Tuesday", "TUE"), ("Wednesday", "WED"),
                           ("Thursday", "THU"), ("Friday", "FRI"), ("Saturday", "SAT")):
            self.assertEqual(self.args(weekly_check=True, check_day=name)[9], code)

    def test_full_create_command(self):
        self.assertEqual(self.args(weekly_check=True, check_day="Monday", check_time="09:00"),
                         ["schtasks", "/Create", "/TN", "CleanYourTVBetter Weekly Check", "/TR",
                          '"X" --weekly-check', "/SC", "WEEKLY", "/D", "MON", "/ST", "09:00", "/IT", "/F"])

    def test_missing_day_and_time(self):
        a = self.args(weekly_check=True)
        self.assertEqual((a[9], a[11]), ("SUN", "09:00"))

    def test_evening(self):
        self.assertEqual(self.args(weekly_check=True, check_time="21:00")[11], "21:00")

    def test_missing_check_deletes(self):
        self.assertEqual(self.args(), ["schtasks", "/Delete", "/TN", "CleanYourTVBetter Weekly Check", "/F"])

    def test_fuzz_always_valid(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.dictionaries(st.sampled_from(["weekly_check", "check_day", "check_time", "x"]),
                               st.one_of(st.none(), st.booleans(), st.text(max_size=10),
                                         st.sampled_from(list(schedule.DAYS) + ["09:00", "21:00"])), max_size=4))
        def check(s):
            a = self.args(**s)
            self.assertEqual(a[0], "schtasks")
            if not s.get("weekly_check"):
                self.assertEqual(a[1], "/Delete")
                return
            self.assertIn(a[9], schedule.DAYS.values())
            self.assertIn(a[11], ("09:00", "21:00"))
            self.assertEqual(a[9], schedule.DAYS.get(s.get("check_day"), "SUN"))
            self.assertEqual(a[11], s["check_time"] if s.get("check_time") in ("09:00", "21:00") else "09:00")
        check()


class Apply(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(schedule, "app_command", return_value=["X"])
        p.start()
        self.addCleanup(p.stop)
        e = mock.patch.dict(os.environ)
        e.start()
        self.addCleanup(e.stop)
        os.environ.pop("CYTB_SCHTASKS", None)

    def test_windows_only(self):
        r = Runner()
        with mock.patch.object(schedule.sys, "platform", "linux"):
            self.assertEqual(schedule.apply({"weekly_check": True}, r), "The Weekly Check Runs On Windows Only")
        self.assertEqual(r.calls, [])

    def test_runs_schtasks_quietly(self):
        on_windows(self)
        r = Runner()
        self.assertEqual(schedule.apply({"weekly_check": True}, r), "")
        (args, kw), = r.calls
        self.assertEqual(args, schedule.schtasks_args({"weekly_check": True}))
        self.assertEqual(kw, {"capture_output": True, "text": True, "timeout": 30,
                              "creationflags": schedule.NO_WINDOW})

    def test_stand_in_from_env(self):
        on_windows(self)
        os.environ["CYTB_SCHTASKS"] = "/x/fake"
        r = Runner()
        schedule.apply({"weekly_check": False}, r)
        self.assertEqual(r.calls[0][0], ["/x/fake", "/Delete", "/TN", schedule.TASK, "/F"])

    def test_empty_env_keeps_schtasks(self):
        on_windows(self)
        os.environ["CYTB_SCHTASKS"] = ""
        r = Runner()
        schedule.apply({"weekly_check": False}, r)
        self.assertEqual(r.calls[0][0][0], "schtasks")

    def test_launch_error_reported(self):
        on_windows(self)
        self.assertEqual(schedule.apply({"weekly_check": True}, Runner(error=OSError("no schtasks"))), "no schtasks")
        err = subprocess.TimeoutExpired(["schtasks"], 30)
        self.assertEqual(schedule.apply({"weekly_check": True}, Runner(error=err)), str(err))

    def test_create_refused_gives_stderr(self):
        on_windows(self)
        r = Runner(Result(1, " out ", "  ERROR: denied \n"))
        self.assertEqual(schedule.apply({"weekly_check": True}, r), "ERROR: denied")

    def test_create_refused_gives_stdout(self):
        on_windows(self)
        r = Runner(Result(1, " out \n", ""))
        self.assertEqual(schedule.apply({"weekly_check": True}, r), "out")

    def test_create_refused_without_words(self):
        on_windows(self)
        r = Runner(Result(2, "", None))
        self.assertEqual(schedule.apply({"weekly_check": True}, r), "Task Scheduler Refused The Task")

    def test_create_ok_with_output(self):
        on_windows(self)
        self.assertEqual(schedule.apply({"weekly_check": True}, Runner(Result(0, "SUCCESS", "warn"))), "")

    def test_delete_failure_is_fine(self):
        on_windows(self)
        self.assertEqual(schedule.apply({"weekly_check": False}, Runner(Result(1, "", "no such task"))), "")


class FakeAdb:
    made = []
    reach = {}

    def __init__(self, exe, serial):
        self.exe, self.serial, self.calls = exe, serial, []
        FakeAdb.made.append(self)

    def connect(self, address):
        self.calls.append(("connect", address))
        return self.reach.get(address, (False,))[0]

    def state(self):
        self.calls.append(("state",))
        return self.reach[self.serial][1]

    def packages(self, flag=""):
        self.calls.append(("packages", flag))
        return self.reach[self.serial][2]


class CheckAll(unittest.TestCase):
    def setUp(self):
        FakeAdb.made = []
        FakeAdb.reach = {}
        self.devices = []
        self.status = []
        self.back = {}
        patches = [
            mock.patch.object(schedule, "Adb", FakeAdb),
            mock.patch.object(schedule.tools_setup, "adb_path", return_value="adb.exe"),
            mock.patch.object(schedule.prefs, "devices", side_effect=lambda: self.devices),
            mock.patch.object(schedule.prefs, "set_device_status",
                              side_effect=lambda s, t: self.status.append((s, t))),
            mock.patch.object(schedule.paths, "sub", side_effect=lambda *p: "/data/" + "/".join(p)),
            mock.patch.object(schedule.engine, "Record", side_effect=lambda f, s: ("rec", f, s)),
            mock.patch.object(schedule.engine, "came_back", side_effect=lambda rec, on: self.back.get(rec[2], [])),
            mock.patch.object(schedule.engine, "clean"),
        ]
        self.mocks = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)
        self.came_back, self.clean = self.mocks[6], self.mocks[7]

    def run_check(self):
        seen = []
        res = schedule.check_all(lambda s, t: seen.append((s, t)))
        self.assertEqual(seen, self.status)
        return res

    def test_no_adb_marks_all_unreachable(self):
        self.mocks[1].return_value = ""
        self.devices = [{"serial": "a"}, {"serial": "b"}]
        FakeAdb.reach = {"a": (True, "device", []), "b": (True, "device", [])}
        self.assertEqual(self.run_check(), {"a": -1, "b": -1})
        self.assertEqual(self.status, [("a", "Not Reachable"), ("b", "Not Reachable")])
        self.assertEqual([m.calls for m in FakeAdb.made], [[], []])
        self.assertEqual([(m.exe, m.serial) for m in FakeAdb.made], [("", "a"), ("", "b")])

    def test_connect_fails(self):
        self.devices = [{"serial": "a"}]
        FakeAdb.reach = {"a": (False, "device", [])}
        self.assertEqual(self.run_check(), {"a": -1})
        self.assertEqual(FakeAdb.made[0].calls, [("connect", "a")])
        self.assertEqual(self.status, [("a", "Not Reachable")])

    def test_not_authorized(self):
        self.devices = [{"serial": "a"}]
        FakeAdb.reach = {"a": (True, "unauthorized", [])}
        self.assertEqual(self.run_check(), {"a": -1})
        self.assertEqual(FakeAdb.made[0].calls, [("connect", "a"), ("state",)])

    def test_all_still_off(self):
        self.devices = [{"serial": "a"}]
        FakeAdb.reach = {"a": (True, "device", ["p.q", "r.s"])}
        self.assertEqual(self.run_check(), {"a": 0})
        self.assertEqual(self.status, [("a", "All Still Off")])
        self.came_back.assert_called_once_with(("rec", "/data/records", "a"), {"p.q", "r.s"})
        self.clean.assert_not_called()
        self.assertEqual(FakeAdb.made[0].exe, "adb.exe")
        self.assertIn(("packages", "-e"), FakeAdb.made[0].calls)

    def test_no_package_list(self):
        self.devices = [{"serial": "a"}]
        FakeAdb.reach = {"a": (True, "device", None)}
        self.run_check()
        self.came_back.assert_called_once_with(("rec", "/data/records", "a"), set())

    def test_came_back_turned_off(self):
        self.devices = [{"serial": "a"}, {"serial": "b"}, {"serial": "c"}]
        FakeAdb.reach = {"a": (True, "device", []), "b": (True, "device", []), "c": (False, "", [])}
        self.back = {"a": ["x.y"], "b": ["1.2", "3.4"]}
        self.assertEqual(self.run_check(), {"a": 1, "b": 2, "c": -1})
        self.assertEqual(self.status, [("a", "1 Came Back · Turned Off Again"),
                                       ("b", "2 Came Back · Turned Off Again"), ("c", "Not Reachable")])
        self.assertEqual(self.clean.call_args_list, [
            mock.call(FakeAdb.made[0], ["x.y"], ("rec", "/data/records", "a")),
            mock.call(FakeAdb.made[1], ["1.2", "3.4"], ("rec", "/data/records", "b"))])

    def test_device_without_serial(self):
        self.devices = [{}]
        self.assertEqual(self.run_check(), {"": -1})
        self.assertEqual(FakeAdb.made[0].calls, [("connect", "")])

    def test_progress_is_optional(self):
        self.devices = [{"serial": "a"}]
        self.assertEqual(schedule.check_all(), {"a": -1})


class Notify(unittest.TestCase):
    def setUp(self):
        import ctypes
        self.box = mock.Mock()
        p = mock.patch.object(ctypes, "windll", mock.Mock(user32=mock.Mock(MessageBoxW=self.box)), create=True)
        p.start()
        self.addCleanup(p.stop)

    def test_windows_only(self):
        r = Runner()
        with mock.patch.object(schedule.sys, "platform", "linux"):
            self.assertIs(schedule.notify("T", "B", r), False)
        self.assertEqual(r.calls, [])
        self.box.assert_not_called()

    def test_toast_from_powershell(self):
        on_windows(self)
        r = Runner()
        self.assertIs(schedule.notify("Title", "Body", r), True)
        (args, kw), = r.calls
        self.assertEqual(args, ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                                PS % ("Title", "Body")])
        self.assertEqual(kw, {"capture_output": True, "timeout": 30, "creationflags": schedule.NO_WINDOW})
        self.box.assert_not_called()

    def test_quotes_doubled(self):
        on_windows(self)
        r = Runner()
        schedule.notify("It's", "Don't 'x'", r)
        self.assertEqual(r.calls[0][0][-1], PS % ("It''s", "Don''t ''x''"))

    def test_message_box_when_toast_fails(self):
        on_windows(self)
        self.assertIs(schedule.notify("It's", "Body's", Runner(Result(1))), True)
        self.box.assert_called_once_with(None, "Body's", "It's", 0x40)

    def test_message_box_when_powershell_missing(self):
        on_windows(self)
        for err in (OSError("none"), subprocess.TimeoutExpired("powershell", 30)):
            self.box.reset_mock()
            self.assertIs(schedule.notify("T", "B", Runner(error=err)), True)
            self.box.assert_called_once_with(None, "B", "T", 0x40)

    def test_nothing_works(self):
        on_windows(self)
        self.box.side_effect = AttributeError("no windll")
        self.assertIs(schedule.notify("T", "B", Runner(Result(1))), False)

    def test_fuzz_text_always_single_quoted(self):
        @settings(derandomize=True, deadline=None, max_examples=100)
        @given(st.text(max_size=20), st.text(max_size=20))
        def check(title, text):
            r = Runner()
            with mock.patch.object(schedule.sys, "platform", "win32"):
                schedule.notify(title, text, r)
            self.assertEqual(r.calls[0][0][-1], PS % (title.replace("'", "''"), text.replace("'", "''")))
        check()


class WeeklyRun(unittest.TestCase):
    def run_weekly(self, res, notify=True):
        with mock.patch.object(schedule, "check_all", return_value=res) as ca, \
                mock.patch.object(schedule.prefs, "settings", return_value={"notify": notify}), \
                mock.patch.object(schedule, "notify") as nt:
            self.assertIs(schedule.weekly_run(), res)
        ca.assert_called_once_with()
        return nt

    def test_many_back(self):
        nt = self.run_weekly({"a": 2, "b": -1, "c": 1, "d": 0})
        nt.assert_called_once_with("CleanYourTVBetter", "3 apps came back on your TV and were turned off again.")

    def test_one_back(self):
        nt = self.run_weekly({"a": 1, "b": -1})
        nt.assert_called_once_with("CleanYourTVBetter", "1 app came back on your TV and was turned off again.")

    def test_two_back(self):
        nt = self.run_weekly({"a": 2})
        nt.assert_called_once_with("CleanYourTVBetter", "2 apps came back on your TV and were turned off again.")

    def test_none_back(self):
        self.run_weekly({"a": 0, "b": -1, "c": -5}).assert_not_called()

    def test_notifications_off(self):
        self.run_weekly({"a": 2}, notify=False).assert_not_called()

    def test_no_devices(self):
        self.run_weekly({}).assert_not_called()
