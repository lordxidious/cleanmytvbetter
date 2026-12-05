"""Shared parts of the e2e tests: a fresh data folder, the stand-in TV, the real app server, and Playwright.

Every path is found next to this file, so the tests run from any folder, drive or user name."""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
APP = os.path.join(ROOT, "app", "CleanYourTVBetter.py")
FIXTURES = os.path.join(ROOT, "tests", "fixtures", "examples")
PIDS = os.path.join(tempfile.gettempdir(), "cytb-e2e-pids.txt")      # the runner kills these at its start
STOCK_HOME = "com.google.android.tvlauncher/.MainActivity"
WIDTH, HEIGHT = 960, 680


def tv_state(model="AR3-R3", brand="Acer"):
    """A stand-in TV matching the Acer R3 tested list in tests/fixtures."""
    with open(os.path.join(FIXTURES, "acer-ar3-r3", "debloat.txt"), encoding="utf-8") as f:
        listed = [l.split()[0] for l in f if l.strip() and not l.startswith("#")]
    pk = {p: "enabled" for p in listed}
    pk.update({"com.google.android.tvlauncher": "enabled", "com.google.android.youtube.tv": "enabled",
               "com.android.tv.settings": "enabled", "com.apps.livetv": "enabled"})
    return {"state": "device", "pair_code": "123456", "home": STOCK_HOME, "launchers": [STOCK_HOME],
            "props": {"ro.product.manufacturer": brand, "ro.product.model": model, "ro.build.version.sdk": "34"},
            "packages": pk, "protected": ["com.apps.scast", "com.android.adservices.api"], "inputs": ["com.apps.livetv"],
            "memory_kb": {"com.google.android.tvlauncher": 412000}}


class App:
    """The real app server (--no-window) with its own data folder and the stand-in TV."""

    def __init__(self, state):
        self.dir = tempfile.mkdtemp(prefix="cytb-e2e-")
        self.state_path = os.path.join(self.dir, "tv.json")
        with open(self.state_path, "w", encoding="utf-8") as f:
            json.dump(state, f)
        home = os.path.join(self.dir, "home")
        lists = os.path.join(home, "CleanYourTVBetter", "cleanyourtv", "examples")
        shutil.copytree(FIXTURES, lists)
        shutil.copytree(FIXTURES, os.path.join(home, ".cleanyourtvbetter", "cleanyourtv", "examples"))
        adb = os.path.join(HERE, "fake_adb.cmd" if os.name == "nt" else "fake_adb")
        schtasks = os.path.join(HERE, "fake_schtasks.cmd" if os.name == "nt" else "fake_schtasks")
        env = dict(os.environ, CYTB_ADB=adb, CYTB_FAKE_STATE=self.state_path, CYTB_PY=sys.executable, CYTB_SCHTASKS=schtasks,
                   LOCALAPPDATA=home, HOME=home, PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen([sys.executable, APP, "--no-window"], cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)
        with open(PIDS, "a", encoding="utf-8") as f:
            f.write("%d\n" % self.proc.pid)
        self.url = ""
        t0 = time.time()
        while time.time() - t0 < 30 and not self.url:
            line = self.proc.stdout.readline()
            if line.startswith("http://127.0.0.1:"):
                self.url = line.strip()
            elif not line and self.proc.poll() is not None:
                break
        if not self.url:
            self.stop()
            raise RuntimeError("the app server did not start")

    def tv(self):
        # The stand-in TV's state, read under the same lock the stand-in writes it with (Windows cannot read a
        # file while it is being replaced).
        import fake_adb
        with fake_adb.locked(self.state_path):
            with open(self.state_path, encoding="utf-8") as f:
                return json.load(f)

    def set_tv(self, change):
        import fake_adb
        with fake_adb.locked(self.state_path):
            st = fake_adb.load(self.state_path)
            change(st)
            fake_adb.save(self.state_path, st)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        shutil.rmtree(self.dir, ignore_errors=True)


@contextlib.contextmanager
def session(state=None):
    """(app, page): the app server and a Chromium page at the window's size, both closed afterwards."""
    from playwright.sync_api import sync_playwright
    app = App(state or tv_state())
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(app.url)
            page.wait_for_selector("#p-setup.on")
            try:
                yield app, page
            finally:
                browser.close()
        if errors:
            raise AssertionError("page errors: " + "; ".join(errors))
    finally:
        app.stop()


def connect(page, ip="192.168.1.50"):
    """Setup, then Connect TV with the IP typed in, as the owner does when the scan finds nothing."""
    page.click("#n-setup")
    page.click("#b-manual")
    page.fill("#c-ip", ip)
    page.click("#b-conn")
    page.wait_for_selector("#n-connect:not([disabled])", timeout=20000)


def wait_job(page, name, timeout=120):
    """Waits until the app's task called name has finished; returns it."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = page.evaluate("call('job')")
        if j.get("name") == name and j.get("status") != "running":
            return j
        time.sleep(0.3)
    raise AssertionError("the %s task did not finish in %d s" % (name, timeout))


def text(page, sel):
    return page.inner_text(sel).strip()


def check(cond, why):
    if not cond:
        raise AssertionError(why)


def main(test):
    """Runs one test; prints RESULT <name> PASSED or FAILED · reason for the runner."""
    name = os.path.basename(sys.argv[0]).replace("_e2e.py", "")
    try:
        test()
    except Exception as e:  # noqa: BLE001 - the reason goes on the test's row
        print("RESULT %s FAILED · %s" % (name, str(e).splitlines()[0][:120] if str(e) else e.__class__.__name__), flush=True)
        return 1
    print("RESULT %s PASSED" % name, flush=True)
    return 0
