"""The weekly check: a Windows Task Scheduler task that opens the app with --weekly-check, which turns off again
anything a saved TV turned back on and shows a Windows notification when it did.

schtasks options follow Microsoft's schtasks create page: /sc WEEKLY with /d MON..SUN, /st in 24-hour HH:mm,
/it to run only while the user is signed in (the notification needs their desktop), /f to replace the old task."""
import os
import subprocess
import sys

from . import engine, paths, prefs, tools_setup
from .adb import Adb

TASK = "CleanYourTVBetter Weekly Check"
DAYS = {"Sunday": "SUN", "Monday": "MON", "Tuesday": "TUE", "Wednesday": "WED", "Thursday": "THU",
        "Friday": "FRI", "Saturday": "SAT"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def app_command():
    """What the task starts: the exe when built, else Python with the app's script."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    py = sys.executable
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    return [pyw if os.path.isfile(pyw) else py, os.path.join(paths.program_dir(), "CleanYourTVBetter.py")]


def task_run():
    """The /tr value: each part in quotes, so a path with spaces stays one part."""
    return " ".join('"%s"' % p for p in app_command()) + " --weekly-check"


def schtasks_args(s):
    """The schtasks command for these settings: create the weekly task, or delete it when the check is off."""
    if not s.get("weekly_check"):
        return ["schtasks", "/Delete", "/TN", TASK, "/F"]
    day = DAYS.get(s.get("check_day"), "SUN")
    time_ = s.get("check_time") if s.get("check_time") in ("09:00", "21:00") else "09:00"
    return ["schtasks", "/Create", "/TN", TASK, "/TR", task_run(), "/SC", "WEEKLY", "/D", day, "/ST", time_, "/IT", "/F"]


def apply(s, runner=subprocess.run):
    """Make Windows' task match the settings. Returns "" or why it could not."""
    if sys.platform != "win32":
        return "The Weekly Check Runs On Windows Only"
    args = schtasks_args(s)
    args[0] = os.environ.get("CYTB_SCHTASKS") or args[0]     # the e2e tests' stand-in
    try:
        r = runner(args, capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if r.returncode != 0 and args[1] == "/Create":
        return (r.stderr or r.stdout or "Task Scheduler Refused The Task").strip()
    return ""


def check_all(progress=lambda serial, status: None):
    """Every saved TV: turn off again what came back. Returns {serial: number that came back, or -1 if unreachable}."""
    exe = tools_setup.adb_path()
    result = {}
    for d in prefs.devices():
        serial = d.get("serial", "")
        adb = Adb(exe, serial)
        if not exe or not adb.connect(serial) or adb.state() != "device":
            result[serial] = -1
            prefs.set_device_status(serial, "Not Reachable")
            progress(serial, "Not Reachable")
            continue
        rec = engine.Record(paths.sub("records"), serial)
        on = set(adb.packages("-e") or [])
        back = engine.came_back(rec, on)
        if back:
            engine.clean(adb, back, rec)
        result[serial] = len(back)
        status = "All Still Off" if not back else "%d Came Back · Turned Off Again" % len(back)
        prefs.set_device_status(serial, status)
        progress(serial, status)
    return result


def notify(title, text, runner=subprocess.run):
    """A Windows notification (the toast API from PowerShell), or a message box if that fails."""
    if sys.platform != "win32":
        return False
    t, b = title.replace("'", "''"), text.replace("'", "''")
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
          "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
          "$n = $x.GetElementsByTagName('text'); $n.Item(0).AppendChild($x.CreateTextNode('%s')) > $null;"
          "$n.Item(1).AppendChild($x.CreateTextNode('%s')) > $null;"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
          "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show("
          "[Windows.UI.Notifications.ToastNotification]::new($x))") % (t, b)
    try:
        r = runner(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps], capture_output=True,
                   timeout=30, creationflags=NO_WINDOW)
        if r.returncode == 0:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
        return True
    except Exception:  # noqa: BLE001
        return False


def weekly_run():
    """What the scheduled task runs (CleanYourTVBetter --weekly-check)."""
    res = check_all()
    back = sum(n for n in res.values() if n > 0)
    if back and prefs.settings().get("notify"):
        notify("CleanYourTVBetter", "%d app%s came back on your TV and %s turned off again."
               % (back, "" if back == 1 else "s", "was" if back == 1 else "were"))
    return res
