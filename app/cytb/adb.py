"""Talks to the TV through Google's adb.exe. Every call goes through one runner so tests can stand in for it."""
import os
import subprocess

from . import trace

PKG_PREFIX = "package:"


def home(exe):
    """The folder adb runs in: its own. adb's background server keeps the folder it was started in open, so
    started from the app's folder it would stop that folder from being deleted while it runs."""
    d = os.path.dirname(os.path.abspath(exe)) if exe else ""
    return d if d and os.path.isdir(d) else None


def default_runner(args, timeout=60):
    """Run adb with args; return (exit code, text). No console window opens on Windows."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run(args, cwd=home(args[0]), capture_output=True, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    out = (p.stdout or b"") + (p.stderr or b"")
    text = out.decode("utf-8", "replace").replace("\r", "")
    if not (len(args) > 3 and args[-1] == "-p"):        # not the screenshot bytes
        trace.command(args, p.returncode, text)
    return p.returncode, text


class Adb:
    def __init__(self, exe, target=None, runner=default_runner):
        self.exe, self.target, self.runner = exe, target, runner

    def _args(self, *rest):
        a = [self.exe]
        if self.target:
            a += ["-s", self.target]
        return a + list(rest)

    def run(self, *rest, timeout=60):
        return self.runner(self._args(*rest), timeout=timeout)

    def shell(self, cmd, timeout=60):
        """(exit code, output) of one shell command on the TV."""
        return self.run("shell", cmd, timeout=timeout)

    def connect(self, address):
        rc, out = self.runner([self.exe, "connect", address], timeout=20)
        return rc == 0 and ("connected" in out) and ("cannot" not in out) and ("failed" not in out)

    def pair(self, address, code):
        rc, out = self.runner([self.exe, "pair", address, code], timeout=30)
        return rc == 0 and "Successfully paired" in out

    def state(self):
        rc, out = self.run("get-state", timeout=10)
        return out.strip() if rc == 0 else ""

    def getprop(self, name):
        rc, out = self.shell("getprop " + name, timeout=10)
        return out.strip() if rc == 0 else ""

    def packages(self, flag=""):
        """Package names for user 0. flag: "" all, "-e" enabled, "-d" disabled."""
        rc, out = self.shell(("pm list packages %s --user 0" % flag).replace("  ", " "))
        if rc != 0:
            return None
        names = []
        for line in out.splitlines():
            line = line.strip()
            if line.startswith(PKG_PREFIX):
                name = line[len(PKG_PREFIX):].split()
                if name:
                    names.append(name[0])
        return names

    def disable(self, pkg):
        """(ok, output) for pm disable-user. ok means the TV answered that the package is now disabled."""
        rc, out = self.shell("pm disable-user --user 0 " + pkg)
        return rc == 0 and "disabled-user" in out, out.strip()

    def enable(self, pkg):
        rc, out = self.shell("pm enable " + pkg)
        return rc == 0 and "enabled" in out, out.strip()

    def key(self, code):
        return self.shell("input keyevent %d" % int(code), timeout=10)[0] == 0

    def screencap(self):
        """PNG bytes of the TV screen, or None."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            p = subprocess.run(self._args("exec-out", "screencap", "-p"), cwd=home(self.exe), capture_output=True, timeout=15,
                               creationflags=flags)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return p.stdout if p.returncode == 0 and p.stdout[:8] == b"\x89PNG\r\n\x1a\n" else None

    def install(self, apk_path):
        rc, out = self.run("install", "-r", apk_path, timeout=300)
        return rc == 0 and "Success" in out, out.strip()
