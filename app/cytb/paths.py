"""Where the app keeps its data: %LOCALAPPDATA%\\CleanYourTVBetter on Windows, ~/.cleanyourtvbetter elsewhere.
Every path is built with os.path.join, so a user name with spaces or non-ASCII letters works."""
import os
import sys

APP = "CleanYourTVBetter"


def data_dir():
    base = os.environ.get("LOCALAPPDATA") if sys.platform == "win32" else None
    d = os.path.join(base, APP) if base else os.path.join(os.path.expanduser("~"), "." + APP.lower())
    os.makedirs(d, exist_ok=True)
    return d


def sub(*parts):
    p = os.path.join(data_dir(), *parts)
    os.makedirs(p, exist_ok=True)
    return p


def program_dir():
    """The folder the app's own files are in (the PyInstaller unpack folder when frozen)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource(*parts):
    """A file shipped with the app: inside the frozen bundle, or in the repo root when run from source."""
    here = program_dir()
    for base in (here, os.path.dirname(here)):
        p = os.path.join(base, *parts)
        if os.path.exists(p):
            return p
    return os.path.join(here, *parts)
