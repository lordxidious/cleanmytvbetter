"""The one place that knows how to build CleanYourTVBetter with PyInstaller, on the system it runs on.
The builder (build.bat, build.sh, build.command) calls this script.

  Windows: dist/CleanYourTVBetter <version>.exe    one file
  macOS:   dist/CleanYourTVBetter <version>.app    an app bundle
  Linux:   dist/CleanYourTVBetter <version>        one file

  python tools/build.py                       build for this system
  python tools/build.py --dry-run             print the PyInstaller command and run nothing
  python tools/build.py --print-name          print the app name (without extension) and exit
  python tools/build.py --platform macos ...  with --dry-run: the command another system would run

Standard library only. PyInstaller itself must already be installed to build."""
import argparse
import os
import re
import subprocess
import sys

PLATFORMS = ("windows", "macos", "linux")
NAME = "CleanYourTVBetter"


def host_platform():
    return "windows" if sys.platform == "win32" else "macos" if sys.platform == "darwin" else "linux"


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = "app"                                              # the program: CleanYourTVBetter.py, cytb, ui
SRC = os.path.join(APP, "CleanYourTVBetter.py")
VERSION_FILE = os.path.join(APP, "cytb", "version.py")    # where APP_VERSION is set
ICON = os.path.join(APP, "assets", "icon.ico")
# The build tool is installed next to the requirements; this is the only copy of its version.
PYINSTALLER_SPEC = "pyinstaller==6.22.3"

# Files the app reads at run time, relative to the repo folder, packed at the same relative folder. paths.resource()
# and the server look for them under sys._MEIPASS. Without any of them the app is broken, so the build stops.
LAUNCHER_APK = os.path.join("platforms", "android", "cleanyourtv-launcher.apk")
LIVE_SERVER = os.path.join("platforms", "android", "scrcpy-server-v3.3.4")   # scrcpy's server, committed prebuilt
LICENSE_DIR = "licenses"
EXCLUDE = ["cryptography", "setuptools", "pkg_resources"]
DATA_FILES = [os.path.join(APP, "ui", "dashboard.html"), LAUNCHER_APK, LIVE_SERVER, "LICENSE"]


def license_files(root=ROOT):
    folder = os.path.join(root, LICENSE_DIR)
    if not os.path.isdir(folder):
        return []
    return sorted(os.path.join(LICENSE_DIR, n) for n in os.listdir(folder) if n.endswith(".txt"))


def get_version(path):
    """APP_VERSION from cytb/version.py, read with a regex so the file is not imported. Only the assignment at the
    start of a line counts, so a commented-out copy cannot shadow it."""
    with open(path, encoding="utf-8") as f:
        m = re.search(r'^APP_VERSION = "([0-9A-Za-z.]+)"', f.read(), re.M)
    if not m:
        raise SystemExit("APP_VERSION was not found in " + path)
    return m.group(1)


def packed_at(path):
    """where a data file lands inside the app: ui/ for the page, its own folder for the rest"""
    rel = os.path.relpath(path, APP) if path.startswith(APP + os.sep) else path
    return os.path.dirname(rel) or "."


def build_command(version, data, with_icon, platform="windows"):
    """Windows: one windowed exe. macOS: a windowed .app. Linux: one file."""
    sep = ";" if platform == "windows" else ":"
    if platform == "windows":
        cmd = [sys.executable, "-m", "PyInstaller", "--noconsole", "--onefile"]
    elif platform == "macos":
        cmd = [sys.executable, "-m", "PyInstaller", "--windowed", "--onedir"]
    else:
        cmd = [sys.executable, "-m", "PyInstaller", "--onefile"]
    cmd += ["--noconfirm", "--clean", "--name", "%s %s" % (NAME, version), "--paths", APP]
    # Not used by the app, only reached through other packages, and the cause of build warnings:
    # cryptography only for pywebview's SSL mode, which the app does not use (python3t.dll warning);
    # setuptools only for cffi's compile-time helpers, never for the runtime loading clr_loader does
    # (the importlib_resources.trees warning comes from setuptools' vendored copy).
    for mod in EXCLUDE:
        cmd += ["--exclude-module", mod]
    if with_icon and platform != "linux":
        cmd += ["--icon", ICON]
    for path in data:
        cmd += ["--add-data", path + sep + packed_at(path)]
    cmd += [SRC]
    return cmd


def main(argv=None, root=ROOT, platform=None):
    ap = argparse.ArgumentParser(description="Build the CleanYourTVBetter app.")
    ap.add_argument("--dry-run", action="store_true", help="print the PyInstaller command and do not run it")
    ap.add_argument("--print-name", action="store_true", help="print the app name without extension and exit")
    ap.add_argument("--platform", choices=PLATFORMS, default=None, help="with --dry-run: show another system's command")
    args = ap.parse_args(argv)
    platform = args.platform or platform or host_platform()
    if args.platform and args.platform != host_platform() and not (args.dry_run or args.print_name):
        print("  PyInstaller builds only for the system it runs on; %s builds are made on %s." % (platform, platform))
        return 1

    version = get_version(os.path.join(root, VERSION_FILE))
    if args.print_name:
        print("%s %s" % (NAME, version))
        return 0

    data = DATA_FILES + license_files(root)
    missing = [p for p in DATA_FILES if not os.path.isfile(os.path.join(root, p))]
    if not license_files(root):
        missing.append(os.path.join(LICENSE_DIR, "*.txt"))
    for p in missing:
        print("  [missing] " + p)
    if LAUNCHER_APK in missing:
        print("  The launcher APK is made by [2] BUILD LAUNCHER APK in the builder.")
    if missing:
        print("  Required file(s) listed above: without them the app is incomplete, so the build stops.")
        return 1
    has_icon = os.path.exists(os.path.join(root, ICON))
    cmd = build_command(version, data, has_icon, platform)
    print(subprocess.list2cmdline(cmd))
    if args.dry_run:
        return 0
    return subprocess.call(cmd, cwd=root)


if __name__ == "__main__":
    sys.exit(main())
