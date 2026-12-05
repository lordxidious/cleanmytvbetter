"""A log of every adb command the app sends and what the TV answers, for finding faults on a real TV:
%LOCALAPPDATA%\\CleanYourTVBetter\\logs\\adb-trace.txt (kept under 2 MB)."""
import os
import subprocess
import threading
import time

from . import paths

LIMIT = 2 * 1024 * 1024
_lock = threading.Lock()


def _path(name):
    try:
        return os.path.join(paths.sub("logs"), name)
    except OSError:
        return None


def open_log(name):
    """A fresh log file for a helper's output (binary, for subprocess), or DEVNULL if it cannot be made."""
    p = _path(name)
    try:
        return open(p, "wb") if p else subprocess.DEVNULL
    except OSError:
        return subprocess.DEVNULL


def save(name, text):
    """A whole report, in its own file in the logs folder."""
    p = _path(name)
    if p:
        try:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass


def note(text):
    p = _path("adb-trace.txt")
    if not p:
        return
    line = time.strftime("%H:%M:%S ") + str(text).replace("\r", "").rstrip() + "\n"
    with _lock:
        try:
            if os.path.exists(p) and os.path.getsize(p) > LIMIT:
                os.replace(p, p + ".old")
            with open(p, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass


def command(args, rc, out):
    shown = out if len(out) <= 600 else out[:600] + " ..."
    note("%s -> %s %s" % (" ".join(str(a) for a in args[1:]), rc, shown.strip().replace("\n", " | ")))
