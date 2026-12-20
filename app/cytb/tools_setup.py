"""Installs what the app needs: Git, ADB (Google Platform-Tools), the CleanYourTV lists, and Claude Code only
when a TV has no tested list. Every download goes through fastdl with live progress."""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

from . import fastdl, paths

ADB_URL = "https://dl.google.com/android/repository/platform-tools-latest-%s.zip"
GIT_API = "https://api.github.com/repos/git-for-windows/git/releases/latest"
LISTS_REPO = "https://github.com/Gathin23/cleanyourtv"
CLAUDE_BASE = "https://downloads.claude.ai/claude-code-releases"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run(args, cwd=None, timeout=600):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def _json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "CleanYourTVBetter"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def adb_path():
    stand_in = os.environ.get("CYTB_ADB")             # the e2e tests' stand-in TV; never set by the app itself
    if stand_in and os.path.isfile(stand_in):
        return stand_in
    exe = "adb.exe" if sys.platform == "win32" else "adb"
    p = os.path.join(paths.data_dir(), "platform-tools", exe)
    return p if os.path.isfile(p) else shutil.which("adb")


def git_path():
    return shutil.which("git")


def claude_path():
    p = shutil.which("claude")
    if p:
        return p
    p = os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe" if sys.platform == "win32" else "claude")
    return p if os.path.isfile(p) else None


def lists_dir():
    return os.path.join(paths.data_dir(), "cleanyourtv")


def adb_version(exe):
    """Platform-Tools' own version (36.0.0), from the second line of adb version; the first is the protocol's."""
    rc, out = _run([exe, "version"], timeout=20)
    m = re.search(r"^Version (\d+(?:\.\d+)*)", out, re.M) if rc == 0 else None
    return m.group(1) if m else ""


def status():
    def ver(args):
        rc, out = _run(args, timeout=20)
        return out.strip().splitlines()[0] if rc == 0 and out.strip() else ""
    a, g = adb_path(), git_path()
    return {
        "adb": {"installed": bool(a), "version": adb_version(a) if a else ""},
        "git": {"installed": bool(g), "version": ver([g, "--version"]).replace("git version ", "") if g else ""},
        "lists": {"installed": os.path.isdir(os.path.join(lists_dir(), "examples")), "models": model_count()},
        "claude": {"installed": bool(claude_path())},
    }


def install_adb(progress):
    plat = {"win32": "windows", "darwin": "darwin"}.get(sys.platform, "linux")
    tmp = os.path.join(paths.sub("downloads"), "platform-tools.zip")
    fastdl.download(ADB_URL % plat, tmp, progress=progress)
    with zipfile.ZipFile(tmp) as z:
        for m in z.namelist():                       # refuse paths that would leave the folder
            if m.startswith("/") or ".." in m.replace("\\", "/").split("/"):
                raise IOError("unsafe path in the ADB zip: " + m)
        z.extractall(paths.data_dir())
    os.remove(tmp)
    if sys.platform != "win32":
        os.chmod(adb_path(), 0o755)
    return adb_path()


def install_git(progress):
    if sys.platform != "win32":
        raise RuntimeError("Install Git with your system's package manager.")
    rel = _json(GIT_API)
    asset = next((a for a in rel.get("assets", []) if a["name"].startswith("Git-") and a["name"].endswith("-64-bit.exe")), None)
    if not asset:
        raise RuntimeError("Could not find the 64-bit Git installer.")
    sha = (asset.get("digest") or "").split("sha256:")[-1] if "sha256:" in (asset.get("digest") or "") else None
    exe = os.path.join(paths.sub("downloads"), asset["name"])
    fastdl.download(asset["browser_download_url"], exe, sha256=sha, progress=progress)
    rc, out = _run([exe, "/VERYSILENT", "/NORESTART", "/NOCANCEL", "/SP-", "/SUPPRESSMSGBOXES"], timeout=900)
    os.remove(exe)
    for d in (os.environ.get("ProgramFiles", ""), os.environ.get("ProgramW6432", "")):
        cmd = os.path.join(d, "Git", "cmd")
        on_path = [os.path.normcase(os.path.normpath(e)) for e in os.environ.get("PATH", "").split(os.pathsep) if e]
        if os.path.isfile(os.path.join(cmd, "git.exe")) and os.path.normcase(os.path.normpath(cmd)) not in on_path:
            os.environ["PATH"] = os.environ.get("PATH", "") + os.pathsep + cmd
    if not git_path():
        raise RuntimeError("Git did not install (exit code %d)." % rc)
    return git_path()


def update_lists():
    """Clone the CleanYourTV repo the first time, pull it after. Returns the number of tested models."""
    g = git_path()
    if not g:
        raise RuntimeError("Git is not installed.")
    d = lists_dir()
    if os.path.isdir(os.path.join(d, ".git")):
        rc, out = _run([g, "-C", d, "pull", "--ff-only", "-q"])
    else:
        rc, out = _run([g, "clone", "--depth", "1", "-q", LISTS_REPO, d])
    if rc != 0:
        raise RuntimeError("Could not get the tested lists: " + out.strip()[-200:])
    return model_count()


def model_count():
    ex = os.path.join(lists_dir(), "examples")
    if not os.path.isdir(ex):
        return 0
    return sum(1 for n in os.listdir(ex) if os.path.isfile(os.path.join(ex, n, "debloat.txt")))


def install_claude(progress):
    """The official installer's steps (same server, same SHA-256 check, same `claude install`)."""
    plat = {"win32": "win32-x64", "darwin": "darwin-arm64"}.get(sys.platform, "linux-x64")
    if sys.platform == "win32" and os.environ.get("PROCESSOR_ARCHITECTURE") == "ARM64":
        plat = "win32-arm64"
    req = urllib.request.Request(CLAUDE_BASE + "/latest", headers={"User-Agent": "CleanYourTVBetter"})
    with urllib.request.urlopen(req, timeout=30) as r:
        version = r.read().decode().strip()
    if not version[:1].isdigit():
        raise RuntimeError("downloads.claude.ai gave an unexpected answer.")
    sha = _json("%s/%s/manifest.json" % (CLAUDE_BASE, version))["platforms"][plat]["checksum"]
    exe = os.path.join(paths.sub("downloads"), "claude-%s.exe" % version)
    fastdl.download("%s/%s/%s/claude%s" % (CLAUDE_BASE, version, plat, ".exe" if sys.platform == "win32" else ""),
                    exe, sha256=sha, progress=progress)
    if sys.platform != "win32":
        os.chmod(exe, 0o755)
    rc, out = _run([exe, "install", "latest"], timeout=600)
    os.remove(exe)
    if rc != 0:
        raise RuntimeError("Claude Code setup failed: " + out.strip()[-200:])
    return claude_path()
