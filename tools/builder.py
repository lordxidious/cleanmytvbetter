"""CleanYourTVBetter builder (admin): one menu in the console for building, running, testing and checking this machine.

Start it with build.bat (Windows), build.command (macOS, double-click) or ./build.sh (macOS, Linux). Everything at the
top of the menu is detected from the machine each time the menu is drawn; nothing is typed in or remembered.

  python tools/builder.py            the menu
  python tools/builder.py --render   print the menu once and exit (no input)
  python tools/builder.py --json     print what was detected, as JSON, and exit

Standard library only, so it runs before anything is installed."""
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build as BUILD                                   # noqa: E402  the one build recipe (tools/build.py)

WIDTH = 72                                             # narrowest box, for an 80-column console; above this the box fills the window
DIST_DIR = os.path.join(ROOT, "dist")
WORK_DIR = os.path.join(ROOT, "build")
PY_MIN = (3, 15)
PIP_MIN = "23.2"
OLD_PYTHON = "PYTHON %d.%d OR NEWER IS NEEDED" % PY_MIN

# The CleanYourTV launcher is built from one fixed commit of its repo, so every build makes the same APK.
LAUNCHER_REPO = "https://github.com/Gathin23/cleanyourtv"
LAUNCHER_COMMIT = "4f3576552871be4485e3e093220687adbc576028"
LAUNCHER_SRC = os.path.join(WORK_DIR, "cleanyourtv")
LAUNCHER_OUT = os.path.join(ROOT, BUILD.LAUNCHER_APK)
ANDROID_PACKAGES = ["platforms;android-34", "build-tools;34.0.0"]
SDK_URL = "https://dl.google.com/android/repository/"
# Google's Android command-line tools 16111833: file, size, SHA-1 (the checksum Google publishes) and SHA-256
CMDLINE_TOOLS = {
    "Windows": ("commandlinetools-win-16111833_latest.zip", 154957218, "57d04f2d75eb8e8fffc5000a987e5de4b5a63e9d",
                "e5885e2e59038c0778a85fc19f01de7ce7c567c105553f7617b936b1e0e87b2b"),
    "Darwin-ARM64": ("commandlinetools-mac_arm64-16111833_latest.zip", 155384151, "ad03dc49bfacfd52c110b14104ea548b8a07e830",
                     "58da8f215781cc0208743e88b65ae259780c55e7eb40e50373d377cf369232d6"),
    "Darwin-X64": ("commandlinetools-mac_x86_64-16111833_latest.zip", 155582504, "112cf9618794a997ff273537d55bee02c22abffe",
                   "7e601c04e7173754b3d051a87bb4c3a8243c65a9d7bfa9356ed6499fb8953fa3"),
    "Linux": ("commandlinetools-linux-16111833_latest.zip", 181052239, "e025545c62a8e64c7559119566a569fb1dec5f60",
              "0877a1d048fe4a24efe2eff536ca4223f7adeb58648bb81909d33c446918cfa8"),
}
UNSAFE_PATH = re.compile(r'[&|<>^%!"]')            # Windows runs .bat files through cmd: no path may hold these
WINGET = {"Git": "Git.Git", "Java 17 JDK": "EclipseAdoptium.Temurin.17.JDK"}
WHERE_FROM = {"Git": "FROM GIT-SCM.COM", "Java 17 JDK": "FROM ADOPTIUM.NET (JDK 17)"}


# ---------------------------------------------------------------- text
def caps(s):
    """ALL CAPS; units keep their own case (MB, KB, GB)."""
    return str(s).upper()


class Paint:
    """ANSI colors when the console supports them (Windows 10+, macOS, Linux); plain text otherwise."""

    def __init__(self, on=None):
        if on is None:
            on = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
            if on and os.name == "nt":
                on = _enable_windows_ansi()
        self.on = on

    def __call__(self, text, code):
        return "\033[%sm%s\033[0m" % (code, text) if self.on else text

    def accent(self, t): return self(t, "1;36")
    def dim(self, t): return self(t, "2")
    def bad(self, t): return self(t, "1;31")
    def good(self, t): return self(t, "1;32")
    def warn(self, t): return self(t, "1;33")


def _enable_windows_ansi():
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if not k.GetConsoleMode(h, ctypes.byref(mode)):
            return False
        return bool(k.SetConsoleMode(h, mode.value | 0x0004))
    except Exception:
        return False


def clear(paint):
    """Start the screen again, so the menu and each screen stay in one place instead of scrolling."""
    if os.name == "nt":
        os.system("cls")
    else:
        print("\033[2J\033[H" if paint.on else "\n", end="", flush=True)


def run(cmd, timeout=8):
    """Output (stdout and stderr) of a command, or '' if it is missing, fails or takes too long."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return (r.stdout + r.stderr) if r.returncode == 0 else ""
    except Exception:
        return ""


# ---------------------------------------------------------------- detection
def detect_os():
    sysname = platform.system()
    if sysname == "Windows":
        ver = platform.version()
        build = int(ver.split(".")[-1]) if ver.split(".")[-1].isdigit() else 0
        return "WINDOWS %s" % ("11" if build >= 22000 else platform.release()), sysname
    if sysname == "Darwin":
        return "MACOS %s" % (platform.mac_ver()[0] or ""), sysname
    if sysname == "Linux":
        try:
            with open("/etc/os-release", encoding="utf-8") as f:
                m = re.search(r'^PRETTY_NAME="?([^"\n]+)', f.read(), re.M)
            if m:
                return m.group(1), sysname
        except OSError:
            pass
        return "LINUX", sysname
    return sysname.upper() or "UNKNOWN", sysname


def norm_arch(machine):
    m = (machine or "").lower()
    if m in ("amd64", "x86_64", "x64"):
        return "X64"
    if m in ("arm64", "aarch64", "armv8l"):
        return "ARM64"
    return m.upper() or "UNKNOWN"


def java_major(runner=subprocess.run):
    """The major version of the java on PATH (17, 21 ...), 0 if there is none."""
    try:
        r = runner(["java", "-version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 0
    m = re.search(r'version "(\d+)(?:\.(\d+))?', (r.stderr or "") + (r.stdout or ""))
    if not m:
        return 0
    major = int(m.group(1))
    return int(m.group(2) or 0) if major == 1 else major


def full_jdk(which=shutil.which):
    """A JRE answers java -version too, but the Android build needs the JDK's jlink."""
    return bool(which("jlink")) or bool(os.environ.get("JAVA_HOME") and os.path.isfile(
        os.path.join(os.environ["JAVA_HOME"], "bin", "jlink.exe" if os.name == "nt" else "jlink")))


def android_sdk(sysname=platform.system(), environ=os.environ, isdir=os.path.isdir):
    """The Android SDK folder: ANDROID_HOME or ANDROID_SDK_ROOT if set, else Android Studio's usual place."""
    for k in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if environ.get(k) and isdir(environ[k]):
            return environ[k]
    if sysname == "Windows":
        return os.path.join(environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Android", "Sdk")
    if sysname == "Darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Android", "sdk")
    return os.path.join(os.path.expanduser("~"), "Android", "Sdk")


def sdk_missing(sdk, exists=os.path.exists):
    """What the launcher build needs from the SDK and is not there yet."""
    need = {"platforms;android-34": ("platforms", "android-34", "android.jar"),
            "build-tools;34.0.0": ("build-tools", "34.0.0")}
    return [k for k in ANDROID_PACKAGES if not exists(os.path.join(sdk, *need[k]))]


def detect():
    os_name, sysname = detect_os()
    return {"os": os_name, "sys": sysname, "arch": norm_arch(platform.machine()), "python": platform.python_version(),
            "version": BUILD.get_version(os.path.join(ROOT, BUILD.VERSION_FILE)),
            "git": bool(shutil.which("git")), "java": java_major(), "jdk": full_jdk(), "sdk": android_sdk(sysname),
            "apk": os.path.isfile(LAUNCHER_OUT)}


# ---------------------------------------------------------------- the menu
BUILD_TARGETS = {("Windows", "X64"), ("Darwin", "ARM64"), ("Linux", "X64")}


def _vt(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def python_ok(ver):
    return _vt(ver)[:2] >= PY_MIN


def options(s):
    """(section, [(key, label, detail, reason it cannot run here or '')]) for every menu line."""
    sysname = {"Windows": "WINDOWS", "Darwin": "MACOS", "Linux": "LINUX"}.get(s["sys"], caps(s["sys"]))
    py_why = "" if python_ok(s["python"]) else OLD_PYTHON
    build_why = py_why or ("" if (s["sys"], s["arch"]) in BUILD_TARGETS else "%s %s BUILDS COME LATER" % (sysname, s["arch"]))
    if not build_why and not s["apk"]:
        build_why = "RUN [2] BUILD LAUNCHER APK FIRST"
    apk_why = ("JAVA 17 JDK IS NEEDED · SEE [5]" if s["java"] < 17 or not s["jdk"] else
               "GIT IS NEEDED · SEE [5]" if not s["git"] else "")
    return [
        ("BUILD", [
            ("1", "BUILD APP", "%s %s" % (sysname, s["arch"]), build_why),
            ("2", "BUILD LAUNCHER APK", "CLEANYOURTV LAUNCHER" + (" · BUILT" if s["apk"] else ""), apk_why)]),
        ("TEST", [
            ("3", "RUN FROM SOURCE", "", py_why),
            ("4", "RUN TESTS", "UNIT, THEN E2E", py_why)]),
        ("TOOLS", [
            ("5", "CHECK AND INSTALL REQUIREMENTS", "", ""),
            ("6", "OPEN OUTPUT FOLDER", "", ""),
            ("7", "CLEAN OLD BUILDS", "", "")]),
    ]


def available(s, key):
    for _, items in options(s):
        for k, _l, _d, why in items:
            if k == key:
                return not why
    return key == "0"


def _fit(text, width):
    text = caps(text)
    return text if len(text) <= width else text[:width - 1] + "…"


def window_cols():
    return shutil.get_terminal_size((120, 40)).columns


def render(s, paint=None, last=""):
    """The whole menu as lines. Every line is the same width; color codes do not count toward it."""
    p = paint or Paint(False)
    W = max(WIDTH, window_cols() - 4)
    top, mid, bot = "╔" + "═" * W + "╗", "╠" + "═" * W + "╣", "╚" + "═" * W + "╝"

    def row(plain, colored=None):
        plain = _fit(plain, W - 4)
        return "║   " + (colored if colored is not None else plain) + " " * (W - 3 - len(plain)) + "║"

    def kv(label, value, ok=True):
        plain = _fit("%-9s %s" % (label, value), W - 4)
        return row(plain, p.accent(plain[:9]) + (plain[9:] if ok else p.bad(plain[9:])))

    title = "CLEANYOURTVBETTER BUILDER  ·  ADMIN"
    java = ("%d%s" % (s["java"], "" if s["jdk"] else " · JRE ONLY, JDK NEEDED")) if s["java"] else "NOT FOUND"
    lines = [top, row(title, p.accent(title)), mid,
             kv("SYSTEM", "%s  ·  %s" % (s["os"], s["arch"])),
             kv("PYTHON", s["python"], python_ok(s["python"])),
             kv("GIT", "FOUND" if s["git"] else "NOT FOUND", s["git"]),
             kv("JAVA", java, s["java"] >= 17 and s["jdk"]),
             kv("LAUNCHER", "BUILT" if s["apk"] else "NOT BUILT YET", s["apk"]), mid, row("")]
    for section, items in options(s):
        head_text = caps("%s - %s" % (section, s["version"])) if section == "BUILD" else caps(section)
        lines.append(row(head_text, p.accent(head_text)))
        for k, label, detail, why in items:
            plain = _fit("%5s  %-30s %s" % ("[%s]" % k, label, why or detail), W - 4)
            lines.append(row(plain, p.dim(plain) if why else p.accent(plain[:5]) + plain[5:]))
        lines.append(row(""))
    lines.append(row("  [0]  EXIT", p.accent("  [0]") + "  EXIT"))
    lines.append(row(""))
    if last:
        lines.append(mid)
        lines.append(row(last, (p.bad if last.startswith(("FAILED", "STILL", "NOTHING INSTALLED")) else p.good)(_fit(last, W - 4))))
    lines.append(bot)
    return lines


# ---------------------------------------------------------------- shared parts of the actions
def ask_yes(question, paint):
    try:
        return input("   " + caps(question) + " (Y/N): ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def human(n):
    for unit in ("BYTES", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d %s" % (n, unit)) if unit == "BYTES" else ("%.1f %s" % (n, unit))
        n /= 1024.0


def rel_path(path):
    """path from the repo folder, or the whole path when it is on another drive (Windows cannot relate C: and E:)"""
    try:
        return os.path.relpath(path, ROOT)
    except ValueError:
        return path


def new_log(kind, version):
    os.makedirs(DIST_DIR, exist_ok=True)
    log = os.path.join(DIST_DIR, "CleanYourTVBetter %s %s-log.txt" % (version, kind))
    with open(log, "w", encoding="utf-8") as f:
        f.write("CleanYourTVBetter %s log · %s\n" % (kind, datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    return log


def log_tail(log, n=15):
    try:
        with open(log, encoding="utf-8", errors="replace") as f:
            return [l.rstrip() for l in f if l.strip()][-n:]
    except OSError:
        return []


def row_line(name, value):
    """one screen row: the name, then the value starting at the same column on every screen"""
    return "   %-26s %s" % (caps(name), value)


def fail_reason(log):
    tail = log_tail(log, 40)
    for line in reversed(tail):
        if re.search(r"error|failed|not found|cannot|could not|denied", line, re.I) and not line.startswith("==="):
            return re.sub(r"^\s*(\w+\.)*\w*(Error|Exception):\s*", "", line).strip() or line.strip()
    return tail[-1].strip() if tail else "NO OUTPUT"


def last_activity(log):
    """What a running step is doing now: Gradle's current task, else the last line of its output."""
    tail = log_tail(log, 30)
    starts = [i for i, line in enumerate(tail) if line.startswith("=== ")]
    if starts:
        tail = tail[starts[-1] + 2:]                    # skip this step's header and its command line
    for line in reversed(tail):
        if line.startswith("> Task "):
            return line[len("> Task "):].split()[0]
    for line in reversed(tail):
        if not line.startswith("==="):
            return line.strip()
    return ""


def clock(secs):
    return "%d:%02d" % (secs // 60, secs % 60)


def run_step(label, cmd, log, paint, env=None, cwd=ROOT, stdin_text=None):
    """One step: a single row that shows the time running and what the step is doing, updated in place every
    second, then its result; the full output goes to the log, and on a failure the reason is on the same row.
    True when it worked."""
    head = "   %-26s " % caps(label)
    width = max(40, window_cols() - 1 - len(head))       # never wider than the window, so the row never wraps
    t0 = time.time()
    live = sys.stdout.isatty()
    shown = 0
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        f.write("\n=== %s ===\n%s\n" % (label, subprocess.list2cmdline(cmd)))
        f.flush()
        try:
            p = subprocess.Popen(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT, env=env,
                                 stdin=subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                                 text=stdin_text is not None)
            if stdin_text is not None:
                try:
                    p.stdin.write(stdin_text)
                    p.stdin.close()
                except OSError:
                    pass
            while p.poll() is None:
                if live:
                    row = _fit("RUNNING · %s · %s" % (clock(time.time() - t0), last_activity(log)), width).rstrip(" ·")
                    print("\r" + head + paint.warn(row) + " " * max(0, shown - len(row)), end="", flush=True)
                    shown = len(row)
                time.sleep(1)
            rc = p.returncode
        except OSError as e:
            f.write("%s\n" % e)
            rc = 1
    secs = time.time() - t0
    took = ("%d MIN" % round(secs / 60)) if secs >= 90 else ("%d S" % max(1, round(secs)))
    done = ("DONE · " + took) if rc == 0 else _fit("FAILED · " + fail_reason(log), width)
    pad = " " * max(0, shown - len(done))
    print("\r" + head + (paint.good(done) if rc == 0 else paint.bad(done)) + pad, flush=True)
    return rc == 0


def remove(path):
    """Delete a file, link or folder. True if it is gone afterwards."""
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            os.remove(path)
    except OSError:
        pass
    return not os.path.lexists(path)


def _size(path):
    try:
        if os.path.islink(path) or not os.path.isdir(path):
            return os.lstat(path).st_size
    except OSError:
        return 0
    total = 0
    for d, _, fs in os.walk(path):
        for f in fs:
            try:
                total += os.lstat(os.path.join(d, f)).st_size
            except OSError:
                pass
    return total


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def pip_install(*args):
    return [sys.executable, "-m", "pip", "install"] + list(args)


def app_cmd():
    return pip_install("-r", os.path.join(ROOT, "requirements.txt"), BUILD.PYINSTALLER_SPEC)


def installed(name, spec=""):
    """True when pip has `name` installed (at the pinned version when spec has ==)."""
    try:
        from importlib import metadata
        v = metadata.version(name)
    except Exception:
        return False
    m = re.search(r"==\s*([\w.]+)", spec)
    return not m or v == m.group(1)


def pinned(req_file):
    with open(os.path.join(ROOT, req_file), encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def packages_ok(req_file):
    return all(installed(re.split(r"[<>=!~ ;\[]", s, maxsplit=1)[0], s) for s in pinned(req_file))


# ---------------------------------------------------------------- [1] the app
def built_name(sysname, version):
    return "CleanYourTVBetter %s%s" % (version, {"Windows": ".exe", "Darwin": ".app"}.get(sysname, ""))


def act_build(s, paint):
    if not python_ok(s["python"]):
        return "FAILED · %s · INSTALL IT FROM PYTHON.ORG, THEN OPEN THE BUILDER AGAIN" % OLD_PYTHON
    if not s["apk"]:
        return "FAILED · THE LAUNCHER APK IS MISSING · RUN [2] BUILD LAUNCHER APK FIRST"
    version = s["version"]
    log = new_log("build", version)
    rel = caps(rel_path(log))
    if not (packages_ok("requirements.txt") and installed("pyinstaller", BUILD.PYINSTALLER_SPEC)):
        if not ask_yes("PyInstaller and the app's packages are needed. Install them now", paint):
            return "FAILED · PYINSTALLER IS NOT INSTALLED"
        if not run_step("Packages", app_cmd(), log, paint):
            return "FAILED · PIP COULD NOT INSTALL THE BUILD TOOLS · SEE " + rel
    if not run_step("App", [sys.executable, os.path.join(ROOT, "tools", "build.py")], log, paint):
        return "FAILED · THE BUILD STOPPED · SEE " + rel
    name = built_name(s["sys"], version)
    path = os.path.join(DIST_DIR, name)
    if not os.path.exists(path):
        return "FAILED · THE BUILD ENDED BUT %s IS MISSING · SEE %s" % (caps(name), rel)
    print(row_line("Full log", rel))
    return "BUILD DONE · DIST%s%s · %s" % (os.sep, caps(name), human(_size(path)))


# ---------------------------------------------------------------- [2] the launcher APK
def cmdline_tools_key(s):
    return "Darwin-" + s["arch"] if s["sys"] == "Darwin" else s["sys"]


def download_checked(url, size, sha1, to, opener=None, sha256_=None):
    """Download url to the file `to` and check its size, SHA-1 and SHA-256; the file is removed if any is wrong."""
    import urllib.request
    h, h2, n = hashlib.sha1(), hashlib.sha256(), 0
    with (opener or urllib.request.urlopen)(url, timeout=60) as r, open(to, "wb") as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            h.update(b)
            h2.update(b)
            n += len(b)
            f.write(b)
    if n != size or h.hexdigest() != sha1 or (sha256_ is not None and h2.hexdigest() != sha256_):
        remove(to)
        raise ValueError("the download of %s did not match Google's checksum" % os.path.basename(url))


def safe_extract(z, dest):
    """Extract a zip, refusing any name that would land outside dest."""
    root = os.path.realpath(dest)
    for name in z.namelist():
        target = os.path.realpath(os.path.join(dest, name))
        if target != root and not target.startswith(root + os.sep):
            raise ValueError("unsafe path in the zip: " + name)
    z.extractall(dest)


def install_sdk(s, sdk, log, paint, quiet=False):
    """Google's command-line tools into the SDK folder, then the packages the launcher build needs. '' or why not.
    quiet: nothing printed, for the [5] screen, which shows the result on the Android SDK row itself."""
    if quiet:
        import contextlib
        with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
            return install_sdk(s, sdk, log, Paint(False))
    import zipfile
    tool = os.path.join(sdk, "cmdline-tools", "latest", "bin", "sdkmanager.bat" if s["sys"] == "Windows" else "sdkmanager")
    if not os.path.isfile(tool):
        name, size, sha1, sha2 = CMDLINE_TOOLS[cmdline_tools_key(s)]
        print("   %-26s " % caps("Android tools"), end="", flush=True)
        os.makedirs(sdk, exist_ok=True)
        os.makedirs(DIST_DIR, exist_ok=True)
        zpath = os.path.join(DIST_DIR, name)
        try:
            download_checked(SDK_URL + name, size, sha1, zpath, sha256_=sha2)
            tmp = os.path.join(sdk, "cmdline-tools", "tmp-install")
            remove(tmp)
            with zipfile.ZipFile(zpath) as z:
                safe_extract(z, tmp)
            remove(os.path.join(sdk, "cmdline-tools", "latest"))
            os.replace(os.path.join(tmp, "cmdline-tools"), os.path.join(sdk, "cmdline-tools", "latest"))
            remove(tmp)
        except Exception as e:
            print(paint.bad(_fit("FAILED · %s" % e, WIDTH - 30)))
            return "THE ANDROID COMMAND-LINE TOOLS COULD NOT BE INSTALLED: %s" % e
        finally:
            remove(zpath)
        if s["sys"] != "Windows":                       # zip files do not keep the run permission
            bindir = os.path.dirname(tool)
            for n in os.listdir(bindir):
                os.chmod(os.path.join(bindir, n), 0o755)
        print(paint.good("DONE"))
    run_step("Android SDK licenses", [tool, "--sdk_root=" + sdk, "--licenses"], log, paint, cwd=sdk, stdin_text="y\n" * 40)
    if not run_step("Android SDK", [tool, "--sdk_root=" + sdk] + ANDROID_PACKAGES, log, paint, cwd=sdk):
        return "THE ANDROID SDK COULD NOT BE INSTALLED"
    return ""


def launcher_source(log, paint):
    """The CleanYourTV repo at LAUNCHER_COMMIT in build/cleanyourtv. True when it is there."""
    git = shutil.which("git")
    head = run([git, "-C", LAUNCHER_SRC, "rev-parse", "HEAD"]).strip() if os.path.isdir(os.path.join(LAUNCHER_SRC, ".git")) else ""
    if head == LAUNCHER_COMMIT:
        print(row_line("Launcher source", paint.good("PINNED · " + LAUNCHER_COMMIT[:12].upper())))
        return True
    if not os.path.isdir(os.path.join(LAUNCHER_SRC, ".git")):
        remove(LAUNCHER_SRC)
        os.makedirs(LAUNCHER_SRC, exist_ok=True)
        if not run_step("Launcher source", [git, "init", "-q", LAUNCHER_SRC], log, paint):
            return False
        subprocess.call([git, "-C", LAUNCHER_SRC, "remote", "add", "origin", LAUNCHER_REPO],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return (run_step("Launcher download", [git, "-C", LAUNCHER_SRC, "fetch", "--depth", "1", "origin", LAUNCHER_COMMIT],
                     log, paint) and
            run_step("Launcher checkout", [git, "-C", LAUNCHER_SRC, "checkout", "-q", "--force", "--detach", "FETCH_HEAD"],
                     log, paint))


def act_launcher(s, paint):
    if s["java"] < 17 or not s["jdk"]:
        return "FAILED · A JAVA 17 JDK IS NEEDED · SEE [5] CHECK AND INSTALL REQUIREMENTS"
    if not s["git"]:
        return "FAILED · GIT IS NEEDED · SEE [5] CHECK AND INSTALL REQUIREMENTS"
    sdk = s["sdk"]
    if s["sys"] == "Windows" and UNSAFE_PATH.search(sdk + ROOT):
        return "FAILED · THE ANDROID SDK OR REPO FOLDER NAME HAS ONE OF & | < > ^ % ! \" IN IT"
    log = new_log("launcher", s["version"])
    rel = caps(rel_path(log))
    missing = sdk_missing(sdk)
    if missing:
        print(row_line("Android SDK", paint.bad("NOT INSTALLED · ABOUT 600 MB")))
        print(row_line("SDK folder", _fit(sdk, 49)))
        print(row_line("License", "GOOGLE'S ANDROID SDK LICENSE IS ACCEPTED"))
        if not ask_yes("Install the Android SDK now", paint):
            return "FAILED · THE ANDROID SDK IS NOT INSTALLED"
        why = install_sdk(s, sdk, log, paint)
        if why:
            return "FAILED · %s · SEE %s" % (why, rel)
    if not launcher_source(log, paint):
        return "FAILED · THE LAUNCHER SOURCE COULD NOT BE DOWNLOADED · SEE " + rel
    proj = os.path.join(LAUNCHER_SRC, "launcher")
    gradlew = os.path.join(proj, "gradlew.bat" if s["sys"] == "Windows" else "gradlew")
    cmd = [gradlew, "assembleRelease", "--no-daemon", "--console=plain"]
    if s["sys"] != "Windows":
        cmd = ["sh"] + cmd
    if not run_step("Launcher APK", cmd, log, paint, env=dict(os.environ, ANDROID_HOME=sdk), cwd=proj):
        return "FAILED · THE LAUNCHER BUILD STOPPED · SEE " + rel
    apk = os.path.join(proj, "app", "build", "outputs", "apk", "release", "app-release.apk")
    if not os.path.isfile(apk):
        return "FAILED · THE LAUNCHER BUILD ENDED BUT THE APK IS MISSING · SEE " + rel
    os.makedirs(os.path.dirname(LAUNCHER_OUT), exist_ok=True)
    shutil.copyfile(apk, LAUNCHER_OUT)
    print(row_line("SHA-256", sha256(LAUNCHER_OUT).upper()))
    print(row_line("Full log", rel))
    return "BUILD DONE · %s · %s" % (caps(rel_path(LAUNCHER_OUT)), human(_size(LAUNCHER_OUT)))


# ---------------------------------------------------------------- [3] run from source
def act_run(s, paint):
    if not python_ok(s["python"]):
        return "FAILED · %s · INSTALL IT FROM PYTHON.ORG, THEN OPEN THE BUILDER AGAIN" % OLD_PYTHON
    log = new_log("run", s["version"])
    rel = caps(rel_path(log))
    if not packages_ok("requirements.txt"):
        if not ask_yes("The app's Python packages are needed. Install them now", paint):
            return "FAILED · THE APP'S PACKAGES ARE NOT INSTALLED"
        if not run_step("App packages", pip_install("-r", os.path.join(ROOT, "requirements.txt")), log, paint):
            return "FAILED · PIP COULD NOT INSTALL THE APP'S PACKAGES · SEE " + rel
    print(row_line("App", "RUNNING · CLOSE ITS WINDOW TO COME BACK"), flush=True)
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        rc = subprocess.call([sys.executable, os.path.join(ROOT, "app", "CleanYourTVBetter.py")], cwd=ROOT, stdout=f,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    print(row_line("App", paint.good("CLOSED") if rc == 0 else paint.bad("FAILED · STOPPED WITH CODE %d" % rc)))
    print(row_line("Full log", rel))
    return "APP CLOSED" if rc == 0 else "FAILED · THE APP STOPPED WITH CODE %d · SEE %s" % (rc, rel)


# ---------------------------------------------------------------- [4] tests
def act_tests(s, paint):
    if not python_ok(s["python"]):
        return "FAILED · %s · INSTALL IT FROM PYTHON.ORG, THEN OPEN THE BUILDER AGAIN" % OLD_PYTHON
    if not (packages_ok("requirements-test.txt") and browser_ok()):
        return "FAILED · THE TEST PACKAGES ARE MISSING · RUN [5] CHECK AND INSTALL REQUIREMENTS"
    log = new_log("tests", s["version"])
    rel = caps(rel_path(log))
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        f.write("\n=== unit tests ===\n")
        f.flush()
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                           errors="replace")
        f.write(r.stdout)
    m = re.search(r"Ran (\d+) test", r.stdout)
    n = m.group(1) if m else "0"
    if r.returncode != 0:
        bad = re.findall(r"^(?:FAIL|ERROR): (\S+)", r.stdout, re.M)
        print(row_line("Unit tests", paint.bad(_fit("FAILED · %d OF %s · %s" % (len(bad), n, ", ".join(bad)), 49))))
        print(row_line("Full log", rel))
        return "FAILED · UNIT TESTS · SEE " + rel
    print(row_line("Unit tests", paint.good("PASSED " + n)))
    results = []
    runner = os.path.join(ROOT, "tests", "e2e", "run.py")
    p = subprocess.Popen([sys.executable, runner], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, text=True, errors="replace")
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        f.write("\n=== e2e tests ===\n")
        for line in p.stdout:
            f.write(line)
            f.flush()
            m = re.match(r"^RESULT (\S+) (PASSED|FAILED)(?: · (.*))?$", line.strip())
            if m:
                name, state, why = m.group(1), m.group(2), m.group(3) or ""
                results.append(state == "PASSED")
                label = name.replace("_", " ") + " e2e"
                print(row_line(label, paint.good("PASSED") if state == "PASSED" else paint.bad(_fit("FAILED · " + why, 49))),
                      flush=True)
    rc = p.wait()
    print(row_line("Full log", rel))
    if rc != 0 or not all(results) or not results:
        return "FAILED · %d OF %d E2E TESTS · SEE %s" % (results.count(False), len(results), rel)
    return "TESTS PASSED · UNIT %s · E2E %d" % (n, len(results))


# ---------------------------------------------------------------- [5] requirements
def browser_ok():
    """Playwright's Chromium is downloaded on its own, after the package."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            return os.path.isfile(pw.chromium.executable_path)
    except Exception:
        return False


def requirement_rows(s):
    """(name, state, ok) for everything the builder and the app need, all at once."""
    pip_v = re.search(r"pip (\d+(?:\.\d+)*)", run([sys.executable, "-m", "pip", "--version"], timeout=30))
    pip_v = pip_v.group(1) if pip_v else ""
    java = s["java"] >= 17 and s["jdk"]
    sdk_ok = not sdk_missing(s["sdk"])
    rows = [("Python", s["python"] if python_ok(s["python"]) else "%s · %s" % (s["python"], OLD_PYTHON), python_ok(s["python"])),
            ("pip", pip_v or "MISSING", bool(pip_v) and _vt(pip_v) >= _vt(PIP_MIN)),
            ("App packages", "INSTALLED" if packages_ok("requirements.txt") else "MISSING", packages_ok("requirements.txt")),
            ("PyInstaller", "INSTALLED" if installed("pyinstaller", BUILD.PYINSTALLER_SPEC) else "MISSING",
             installed("pyinstaller", BUILD.PYINSTALLER_SPEC)),
            ("Test packages", "INSTALLED" if packages_ok("requirements-test.txt") else "MISSING", packages_ok("requirements-test.txt")),
            ("Test browser", "INSTALLED" if browser_ok() else "MISSING", browser_ok()),
            ("Git", "FOUND" if s["git"] else "MISSING · " + where("Git", s), s["git"]),
            ("Java 17 JDK", ("FOUND · %d" % s["java"]) if java else "MISSING · " + where("Java 17 JDK", s), java),
            ("Android SDK", "FOUND" if sdk_ok else "MISSING · ABOUT 600 MB", sdk_ok)]
    return rows


def where(name, s):
    return "WINGET CAN INSTALL IT" if s["sys"] == "Windows" and shutil.which("winget") else WHERE_FROM[name]


def install_cmd(name, s):
    """The command that installs one missing item, or None when it must be installed by hand."""
    if name == "pip":
        return pip_install("--upgrade", "pip>=" + PIP_MIN)
    if name in ("App packages", "PyInstaller"):
        return app_cmd()
    if name == "Test packages":
        return pip_install("-r", os.path.join(ROOT, "requirements-test.txt"))
    if name == "Test browser":
        return [sys.executable, "-m", "playwright", "install", "chromium"]
    if name in WINGET and s["sys"] == "Windows" and shutil.which("winget"):
        return ["winget", "install", "--id", WINGET[name], "-e", "--accept-package-agreements", "--accept-source-agreements"]
    return None


def _req_draw(rows, shown, paint, tail=()):
    """the whole [5] screen, drawn again so each row's value changes where it is"""
    clear(paint)
    print()
    for name, state, ok in rows:
        st, good = shown.get(name, (state, ok))
        col = paint.good if good else (paint.warn if good is None else paint.bad)
        print(row_line(name, col(_fit(st, 49))), flush=True)
    for line in tail:
        print(line, flush=True)


def _quiet(cmd, log):
    """Run one install step with its output in the log only. (True, took) or (False, reason)."""
    t0 = time.time()
    with open(log, "a", encoding="utf-8", errors="replace") as f:
        f.write("\n=== %s ===\n" % subprocess.list2cmdline(cmd))
        f.flush()
        try:
            rc = subprocess.call(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        except OSError as e:
            f.write("%s\n" % e)
            rc = 1
    secs = time.time() - t0
    if rc == 0:
        return True, ("%d MIN" % round(secs / 60)) if secs >= 90 else ("%d S" % max(1, round(secs)))
    return False, fail_reason(log)


def act_requirements(s, paint):
    rows = requirement_rows(s)
    shown = {}
    _req_draw(rows, shown, paint)
    if not python_ok(s["python"]):
        return "FAILED · %s · INSTALL IT FROM PYTHON.ORG, THEN OPEN THE BUILDER AGAIN" % OLD_PYTHON
    todo = [n for n, st, ok in rows if not ok and (install_cmd(n, s) or n == "Android SDK")]
    if not todo:
        bad = [n for n, st, ok in rows if not ok]
        return "REQUIREMENTS OK" if not bad else "STILL MISSING · " + ", ".join(caps(b) for b in bad)
    question = "Install the %d missing item%s now" % (len(todo), "" if len(todo) == 1 else "s")
    if not ask_yes(question, paint):                    # the one question for everything missing
        return "NOTHING INSTALLED · STILL MISSING · " + ", ".join(caps(n) for n in todo)
    log = new_log("requirements", s["version"])
    tail = [row_line("Full log", caps(rel_path(log)))]
    done_cmds = {}
    for n in todo:
        shown[n] = ("INSTALLING", None)
        _req_draw(rows, shown, paint, tail)
        if n == "Android SDK":
            s2 = detect()                               # Java may have just been installed
            why = install_sdk(s2, s2["sdk"], log, Paint(False), quiet=True)
            shown[n] = ("DONE", True) if not why else ("FAILED · " + why, False)
        else:
            cmd = install_cmd(n, s)
            key = tuple(cmd)
            if key not in done_cmds:                    # the app packages and PyInstaller share one pip command
                done_cmds[key] = _quiet(cmd, log)
            ok, what = done_cmds[key]
            shown[n] = ("DONE · " + what, True) if ok else ("FAILED · " + what, False)
        _req_draw(rows, shown, paint, tail)
    bad = [n for n, st, ok in requirement_rows(detect()) if not ok]
    if any(n in WINGET for n in todo) and bad:
        tail.append(row_line("Note", "CLOSE AND REOPEN THE BUILDER SO A NEW GIT OR JAVA IS FOUND"))
        _req_draw(rows, shown, paint, tail)
    return "REQUIREMENTS OK" if not bad else "STILL MISSING · " + ", ".join(caps(b) for b in bad)


# ---------------------------------------------------------------- [6] [7] output folder
def open_folder(path):
    os.makedirs(path, exist_ok=True)
    if sys.platform.startswith("win"):
        os.startfile(path)                               # noqa: S606
        return True
    try:
        return subprocess.call(["open" if sys.platform == "darwin" else "xdg-open", path],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    except OSError:
        return False


def act_open(s, paint):
    if open_folder(DIST_DIR):
        return "OPENED THE OUTPUT FOLDER"
    return "FAILED · NOTHING ON THIS COMPUTER COULD OPEN " + caps(DIST_DIR)


BUILD_FILE = re.compile(r"CleanYourTVBetter \d+\.\d+\.\d+(\.exe|\.app)?$", re.I)


def act_clean(s, paint):
    """Removes everything in dist except the newest build and its logs, and the build/ work folder
    (the launcher source is downloaded again next time)."""
    items = []
    if os.path.isdir(DIST_DIR):
        items = [os.path.join(DIST_DIR, n) for n in os.listdir(DIST_DIR)]
    builds = sorted((p_ for p_ in items if BUILD_FILE.match(os.path.basename(p_))), key=lambda p_: -os.lstat(p_).st_mtime)
    newest = re.match(r"CleanYourTVBetter \d+\.\d+\.\d+", os.path.basename(builds[0])).group(0) if builds else None
    keep = {p_ for p_ in items if newest and os.path.basename(p_).startswith(newest)}
    drop = [p_ for p_ in items if p_ not in keep] + ([WORK_DIR] if os.path.isdir(WORK_DIR) else [])
    if not drop:
        return "NOTHING TO CLEAN"
    size = sum(_size(p_) for p_ in drop)
    w = min(max(len(os.path.basename(p_)) for p_ in drop), 50)
    for p_ in drop:
        print("   %-*s %s" % (w, _fit(os.path.basename(p_), w), human(_size(p_))))
    if not ask_yes("Remove these %d item%s (%s)" % (len(drop), "" if len(drop) == 1 else "s", human(size)), paint):
        return "NOTHING REMOVED"
    left = [p_ for p_ in drop if not remove(p_)]
    if left:
        return "FAILED · COULD NOT REMOVE " + ", ".join(caps(os.path.basename(p_)) for p_ in left)
    return "CLEANED · %s FREED" % human(size)


ACTIONS = {"1": act_build, "2": act_launcher, "3": act_run, "4": act_tests, "5": act_requirements, "6": act_open,
           "7": act_clean}


def menu():
    paint = Paint()
    last = ""
    while True:
        s = detect()
        clear(paint)
        print("\n".join(render(s, paint, last)))
        try:
            choice = input("   " + caps("Choose") + ": ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice == "0":
            return 0
        if choice not in ACTIONS:
            last = "FAILED · %s IS NOT ON THE MENU" % caps(choice or "NOTHING")
            continue
        if not available(s, choice):
            why = next(w for _, items in options(s) for k, _l, _d, w in items if k == choice)
            last = "FAILED · " + why
            continue
        print()
        try:
            last = ACTIONS[choice](s, paint)
        except KeyboardInterrupt:
            last = "FAILED · STOPPED"
        except Exception as e:                           # never leave the console with a traceback
            last = "FAILED · %s" % e
        try:
            input("\n   " + caps("Press Enter to go back to the menu"))
        except (EOFError, KeyboardInterrupt):
            return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # box lines on an older Windows console
    except Exception:
        pass
    if "--render" in argv:
        print("\n".join(render(detect(), Paint(False))))
        return 0
    if "--json" in argv:
        print(json.dumps(detect(), indent=2))
        return 0
    return menu()


if __name__ == "__main__":
    sys.exit(main())
