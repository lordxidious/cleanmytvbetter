"""Everything the page can ask for. Each public method takes a dict and returns a JSON-safe value."""
import base64
import os
import re
import sys
import time
import urllib.request
import json

from . import ai, cec, engine, guards, launcher, lists, paths, prefs, scan, schedule, tools_setup
from .adb import Adb
from .jobs import Jobs
from .live import LIVE
from . import trace
from .version import APP_VERSION

REPO_URL = "https://github.com/lordxidious/cleanmytvbetter"
REPO_API = "https://api.github.com/repos/lordxidious/cleanmytvbetter/releases/latest"
FIRE_BRANDS = ("amazon",)


class Api:
    def __init__(self):
        self.jobs = Jobs()
        self.target = ""
        self.tv = {}
        self.plan_cache = None

    # ---------- helpers ----------
    def _adb(self, target=None):
        exe = tools_setup.adb_path()
        if not exe:
            raise RuntimeError("ADB Is Not Installed")
        return Adb(exe, target if target is not None else self.target)

    @staticmethod
    def _progress(job, key):
        def cb(done, total, speed):
            job.progress[key] = {"done": done, "total": total, "speed": speed}
        return cb

    # ---------- app ----------
    def info(self, _):
        return {"version": APP_VERSION, "settings": prefs.settings(), "profiles": prefs.profiles()}

    def job(self, _):
        return self.jobs.state()

    # ---------- setup ----------
    def setup_status(self, _):
        return tools_setup.status()

    def setup_install(self, a):
        what = a.get("what")

        def run(job):
            if what == "git":
                return tools_setup.install_git(self._progress(job, "git"))
            if what == "adb":
                return tools_setup.install_adb(self._progress(job, "adb"))
            if what == "lists":
                return tools_setup.update_lists()
            if what == "claude":
                return tools_setup.install_claude(self._progress(job, "claude"))
            raise ValueError("unknown tool")
        self.jobs.start("install-" + str(what), run)
        return True

    def refresh_lists(self, _):
        """Update Automatically: pull new tested lists when the app opens, beside any task the user starts."""
        import threading

        def run():
            try:
                tools_setup.update_lists()
            except Exception:  # noqa: BLE001 - the lists already there stay in use
                pass
        threading.Thread(target=run, daemon=True).start()
        return True

    # ---------- connect ----------
    def scan(self, _):
        def run(job):
            nets, found = scan.find_all(tools_setup.adb_path())
            return {"ip": nets[0] if nets else "", "nets": nets, "found": found}
        self.jobs.start("scan", run)
        return True

    def connect(self, a):
        ip = str(a.get("ip", "")).strip()
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}(:\d{1,5})?", ip):
            raise ValueError("Not An IP Address")
        target = ip if ":" in ip else ip + ":5555"
        self._adb("").connect(target)
        if target != self.target:
            self.tv = {}                 # another TV: read its details again
        self.target = target
        return {"target": target, "state": self._adb().state()}

    def pair(self, a):
        addr, code = str(a.get("address", "")), str(a.get("code", ""))
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}:\d{1,5}", addr) or not re.fullmatch(r"\d{6}", code):
            raise ValueError("Enter The Address With Its Port And The 6-Digit Code")
        return {"paired": self._adb("").pair(addr, code)}

    def tv_state(self, _):
        st = self._adb().state() if self.target else ""
        if st == "device" and not self.tv:
            adb = self._adb()
            brand = adb.getprop("ro.product.manufacturer")
            self.tv = {"brand": brand, "model": adb.getprop("ro.product.model"),
                       "sdk": adb.getprop("ro.build.version.sdk"), "target": self.target,
                       "fire": brand.lower() in FIRE_BRANDS,
                       # A streaming box (HDMI playback device) has fixed volume: the TV's volume goes over HDMI-CEC.
                       # Older Android: ro.hdmi.device_type=4. Android 12 and newer: ro.hdmi.cec_device_types=playback_device.
                       "box": "4" in adb.getprop("ro.hdmi.device_type").replace(" ", "").split(",")
                              or "playback_device" in adb.getprop("ro.hdmi.cec_device_types").replace(" ", "").split(",")}
        return {"state": st, "tv": self.tv}

    # ---------- options and review ----------
    def plan(self, a):
        """The tested list for the connected TV, filtered by the options, or no list (AI helper)."""
        opts = a.get("options") or prefs.settings()["options"]
        hit = lists.find(os.path.join(tools_setup.lists_dir(), "examples"), self.tv.get("model", ""))
        if not hit:
            self.plan_cache = {"list": None, "apps": []}
            return self.plan_cache
        with open(hit[2], encoding="utf-8") as f:
            text = f.read()
        notes = lists.notes(text)
        apps = []
        for p in lists.parse(text):
            cat = lists.category(p, notes.get(p, ""))
            on = {"ads": opts.get("ads"), "telemetry": opts.get("telemetry"),
                  "preinstalled": opts.get("preinstalled")}[cat]
            apps.append({"pkg": p, "note": notes.get(p, ""), "category": cat, "selected": bool(on)})
        self.plan_cache = {"list": hit[0], "tv": hit[1], "apps": apps}
        return self.plan_cache

    # ---------- clean ----------
    def clean(self, a):
        pkgs = [p for p in a.get("pkgs", []) if lists.PKG_RE.match(p)]
        opts = a.get("options") or prefs.settings()["options"]
        adb = self._adb()
        rec = engine.Record(paths.sub("records"), self.target)
        home_before = launcher.current_home(adb).split("/")[0]

        def run(job):
            job.result = {"mem_before": launcher.home_memory_kb(adb, home_before) if home_before else 0}
            if opts.get("launcher") == "cleanyourtv" and not self.tv.get("fire"):
                apk = paths.resource("platforms", "android", "cleanyourtv-launcher.apk")
                ok, why = launcher.install_cyt(adb, apk) if os.path.isfile(apk) else (False, "Launcher Not Bundled")
                job.item(launcher.CYT_PKG, "on" if ok else "failed", why or "New Home Screen")
            elif opts.get("launcher") in launcher.PLAY and not self.tv.get("fire"):
                launcher.open_play_store(adb, opts["launcher"])
                job.item(opts["launcher"], "on", "Opened In Google Play On The TV")
            safe, held = guards.plan(pkgs, adb.shell)
            for p, why in held:
                job.item(p, "kept", why)
            res = engine.clean(adb, safe, rec, lambda p, s, d: job.item(p, s, d))
            if opts.get("adguard_dns"):
                job.item("AdGuard Private DNS", "on" if launcher.set_adguard(adb) else "failed", "")
            home_after = launcher.current_home(adb).split("/")[0]
            time.sleep(2)
            job.result.update({"mem_after": launcher.home_memory_kb(adb, home_after) if home_after else 0,
                               "off": sum(1 for s, _ in res.values() if s == "off"),
                               "failed": [p for p, (s, _) in res.items() if s == "failed"],
                               "kept": [p for p, _ in held], "backup": len(rec.states)})
            prefs.remember_device(self.target, self.tv.get("brand", ""), self.tv.get("model", ""),
                                  self.target.split(":")[0])
            return job.result
        self.jobs.start("clean", run)
        return True

    def restore(self, a):
        only = set(a["only"]) if a.get("only") else None
        adb = self._adb()
        rec = engine.Record(paths.sub("records"), self.target)
        self.jobs.start("restore", lambda job: engine.restore(adb, rec, only, lambda p, s, d: job.item(p, s, d)))
        return True

    # ---------- AI helper ----------
    def ai_clean(self, a):
        s = prefs.settings()
        helper = s.get("ai_helper", "claude")
        cwd = tools_setup.lists_dir()
        env = dict(os.environ)
        env["PATH"] = os.path.dirname(tools_setup.adb_path()) + os.pathsep + env.get("PATH", "")
        prompt = ai.prompt_for(self.tv.get("brand", ""), self.tv.get("model", ""), self.target,
                               set(guards.KNOWN_LAUNCHERS))

        def run(job):
            if helper == "claude" and not tools_setup.claude_path():
                tools_setup.install_claude(self._progress(job, "claude"))
            rc = ai.run(helper, prompt, cwd, job.log.append, s.get("local_model", ""), env)
            return {"exit": rc}
        self.jobs.start("ai", run)
        return True

    # ---------- app manager ----------
    def apps(self, _):
        adb = self._adb()
        allp, on = adb.packages() or [], set(adb.packages("-e") or [])
        rec = engine.Record(paths.sub("records"), self.target)
        return [{"pkg": p, "on": p in on, "by_you": p in rec.off and p not in on}
                for p in sorted(allp)]

    def app_toggle(self, a):
        p, want = a.get("pkg", ""), bool(a.get("on"))
        if not lists.PKG_RE.match(p):
            raise ValueError("Not A Package Name")
        adb = self._adb()
        rec = engine.Record(paths.sub("records"), self.target)
        if not want:
            safe, held = guards.plan([p], adb.shell)
            if held:
                return {"ok": False, "detail": held[0][1]}
            rec.add([p], set(adb.packages("-e") or []), set(adb.packages() or []))
            rec.save()
        ok, out = adb.enable(p) if want else adb.disable(p)
        if ok:
            (rec.off.discard if want else rec.off.add)(p)
            rec.save()
        return {"ok": ok, "detail": "" if ok else engine._reason(out)}

    # ---------- remote ----------
    KEYS = {"up": 19, "down": 20, "left": 21, "right": 22, "ok": 23, "back": 4, "home": 3, "play": 85,
            "power": 26, "delete": 67}
    VOLUME = {"volup": 1, "voldown": -1}
    LEVEL_RE = re.compile(r"volume is (\d+) in range \[(\d+)\.\.(\d+)\]")

    def _volume(self, adb, args):
        """The TV's media volume, through the media session service (Android 10 and newer has cmd media_session;
        older systems have the media command). (ok, output)."""
        for cmd in ("cmd media_session volume", "media volume"):
            rc, out = adb.shell("%s %s" % (cmd, args), timeout=10)
            if rc == 0 and "Unknown" not in out and "not found" not in out and "inaccessible" not in out:
                return True, out
        return False, ""

    def _cec_volume(self, adb):
        """On a box, turn on sending volume to the TV over HDMI-CEC (once per connection), so the app's volume keys
        reach the TV whatever the remote is set to. Older Android: the global setting; Android 12+: the CEC setting."""
        if self.tv.get("cec_volume"):
            return
        adb.shell("settings put global hdmi_control_volume_control_enabled 1", timeout=10)
        adb.shell("cmd hdmi_control cec_setting set volume_control_enabled 1", timeout=10)
        self.tv["cec_volume"] = True
        # The box's own HDMI-CEC report: whether it sees the TV over CEC, which TV, and how volume is routed.
        rc, out = adb.shell("dumpsys hdmi_control", timeout=15)
        trace.save("cec.txt", out)

    def _level(self, adb):
        """(level, lowest, highest) of the TV's media volume, or None."""
        ok, out = self._volume(adb, "--stream 3 --get")
        m = self.LEVEL_RE.search(out) if ok else None
        return tuple(int(g) for g in m.groups()) if m else None

    def key(self, a):
        k = a["key"]
        adb = self._adb()
        if k in self.VOLUME:
            # Every device: the volume key first (a box passes it to the TV over HDMI-CEC, a TV changes its speakers).
            # On a TV, check the level moved; if it did not, set it one step directly (some TVs ignore injected keys).
            if self.tv.get("box"):
                self._cec_volume(adb)
                return adb.key(24 if k == "volup" else 25)
            before = self._level(adb)
            sent = adb.key(24 if k == "volup" else 25)
            if not before:
                return sent
            v, lo, hi = before
            n = max(lo, min(hi, v + self.VOLUME[k]))
            after = self._level(adb)
            if n == v or (after and after[0] != v):
                return True
            return self._volume(adb, "--show --stream 3 --set %d" % n)[0]
        if k == "mute" and self.tv.get("box"):
            self._cec_volume(adb)
            return adb.key(164)
        if k == "mute" and not self._level(adb):
            return adb.key(164)
        if k == "mute":
            ok, out = self._volume(adb, "--stream 3 --get")
            m = re.search(r"volume is (\d+)", out)
            if not ok or not m:
                return False
            if int(m.group(1)) > 0:
                self.muted_level = int(m.group(1))
                return self._volume(adb, "--show --stream 3 --set 0")[0]
            return self._volume(adb, "--show --stream 3 --set %d" % (getattr(self, "muted_level", 0) or 5))[0]
        if k == "settings":
            return adb.shell("am start -a android.settings.SETTINGS", timeout=10)[0] == 0
        if k == "clear":
            return adb.shell("input keyevent 123 " + " ".join(["67"] * 60), timeout=20)[0] == 0
        return adb.key(self.KEYS[k])

    def text(self, a):
        t = str(a.get("text", ""))[:200]
        safe = re.sub(r"[^A-Za-z0-9 @._-]", "", t).replace(" ", "%s")
        return self._adb().shell("input text '%s'" % safe)[0] == 0 if safe else False

    def remote_info(self, _):
        """How the Remote page shows Volume and Mute: "show", "hide" (a box whose TV cannot take volume, or answered
        No), or "ask" (a box whose report cannot tell: ask Did The Volume Change? after the first press)."""
        if not self.tv.get("box"):
            return {"volume": "show"}
        answer = prefs.volume_answers().get(self.target)
        if answer:
            return {"volume": "show" if answer == "yes" else "hide"}
        if "cec" not in self.tv:
            rc, out = self._adb().shell("dumpsys hdmi_control", timeout=15)
            trace.save("cec.txt", out)
            self.tv["cec"] = cec.tv_volume(out) if rc == 0 else "unknown"
        return {"volume": {"none": "hide", "yes": "show"}.get(self.tv["cec"], "ask")}

    def volume_answer(self, a):
        """The answer to Did The Volume Change?, kept for this TV."""
        answer = "yes" if a.get("changed") else "no"
        prefs.set_volume_answer(self.target, answer)
        return {"volume": "show" if answer == "yes" else "hide"}

    def live_note(self, a):
        """A Live view problem seen by the window, written to the adb trace."""
        trace.note("live view (window): " + str(a.get("text", ""))[:300])
        return True

    def live_stop(self, _):
        """Stop real-time Live view (the window left the Remote page)."""
        LIVE.stop()
        return True

    def screen(self, _):
        png = self._adb().screencap()
        return "data:image/png;base64," + base64.b64encode(png).decode() if png else ""

    # ---------- install apps ----------
    installs = []          # [{name, path, status, detail}] shown on the Install Apps page

    def queue_apks(self, paths_):
        """Install each APK in turn (from Browse or a drop on the window), recording its status."""
        todo = [p for p in paths_ if str(p).lower().endswith(".apk") and os.path.isfile(p)]
        rows = [{"name": os.path.basename(p), "path": p, "status": "waiting", "detail": ""} for p in todo]
        self.installs.extend(rows)

        def run(job):
            for r in rows:
                r["status"] = "working"
                try:
                    res = self.install_apk({"path": r["path"]})
                    r["status"], r["detail"] = ("on", "Installed") if res["ok"] else ("failed", res["detail"])
                except Exception as e:  # noqa: BLE001 - shown on the row
                    r["status"], r["detail"] = "failed", str(e)
        if rows:
            self.jobs.start("install-apps", run)
        return len(rows)

    def pick_apks(self, _):
        import webview
        win = webview.windows[0]
        dialog = getattr(getattr(webview, "FileDialog", None), "OPEN", None) or webview.OPEN_DIALOG
        chosen = win.create_file_dialog(dialog, allow_multiple=True, file_types=("APK Files (*.apk)",))
        return self.queue_apks(list(chosen or []))

    def install_list(self, _):
        return [{k: r[k] for k in ("name", "status", "detail")} for r in self.installs]

    def clear_installs(self, _):
        self.installs[:] = [r for r in self.installs if r["status"] in ("waiting", "working")]
        return True

    def install_apk(self, a):
        path = a.get("path", "")
        if not (path.lower().endswith(".apk") and os.path.isfile(path)):
            raise ValueError("Not An APK File")
        ok, out = self._adb().install(path)
        return {"ok": ok, "detail": "" if ok else ("Not Made For This TV" if "INCOMPATIBLE" in out or "NO_MATCHING_ABIS" in out else out[-80:])}

    # ---------- devices, settings, profiles ----------
    def devices(self, _):
        return prefs.devices()

    def forget(self, a):
        prefs.forget_device(a.get("serial", ""))
        return prefs.devices()

    def check_again(self, a):
        """Turn off again anything recorded as turned off by you that the TV turned back on."""
        serial = a.get("serial") or self.target

        def run(job):
            adb = self._adb(serial)
            if not adb.connect(serial):
                raise RuntimeError("TV Not Reachable")
            rec = engine.Record(paths.sub("records"), serial)
            on = set(adb.packages("-e") or [])
            back = engine.came_back(rec, on)
            res = engine.clean(adb, back, rec, lambda p, s, d: job.item(p, s, d)) if back else {}
            prefs.set_device_status(serial, "All Still Off" if not back else "%d Came Back · Turned Off Again" % len(back))
            return {"came_back": len(back), "fixed": sum(1 for s, _ in res.values() if s == "off")}
        self.jobs.start("check", run)
        return True

    def settings(self, a):
        changes = a.get("changes", {})
        s = prefs.set_settings(changes)
        if {"weekly_check", "check_day", "check_time"} & set(changes):
            why = schedule.apply(s)
            if why and sys.platform == "win32":
                raise RuntimeError("Saved, But Windows Did Not Take The Weekly Check: " + why)
        return s

    def weekly_now(self, _):
        """Run Now: the weekly check, at once, on every saved TV."""
        self.jobs.start("weekly", lambda job: schedule.check_all(lambda serial, st: job.item(serial, "done", st)))
        return True

    def save_profile(self, a):
        name = str(a.get("name", "")).strip()[:40]
        if not name:
            raise ValueError("Name The Profile")
        return prefs.save_profile(name, a.get("options", {}))

    def update_check(self, _):
        req = urllib.request.Request(REPO_API, headers={"User-Agent": "CleanYourTVBetter"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                rel = json.loads(r.read().decode())
        except Exception:  # noqa: BLE001 - no release yet, or offline
            return {"current": APP_VERSION, "latest": APP_VERSION}
        latest = str(rel.get("tag_name", APP_VERSION)).lstrip("v")
        exe = next((x["browser_download_url"] for x in rel.get("assets", []) if x["name"].lower().endswith(".exe")), "")
        return {"current": APP_VERSION, "latest": latest, "url": exe}

    def licenses(self, _):
        folder = paths.resource("licenses")
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    # ---------- links, files, TV power ----------
    def _open(self, target):
        if os.name == "nt":
            os.startfile(target)  # noqa: S606 - a URL or folder the app itself chose
        else:
            import webbrowser
            webbrowser.open(target)
        return True

    def open_repo(self, _):
        return self._open(REPO_URL)

    def open_url(self, a):
        url = str(a.get("url", ""))
        if not url.startswith(REPO_URL + "/releases/"):
            raise ValueError("Only This App's Own Release Links Open")
        return self._open(url)

    def open_licenses(self, _):
        folder = paths.resource("licenses")
        if not os.path.isdir(folder):
            raise FileNotFoundError("License Files Not Found")
        return self._open(folder)

    def reboot(self, _):
        self._adb().run("reboot", timeout=15)
        return True

    def save_log(self, _):
        job = self.jobs.state()
        folder = paths.sub("logs")
        path = os.path.join(folder, time.strftime("clean-%Y%m%d-%H%M%S.txt"))
        lines = [f"{k}: {v['status']} {v['detail']}".rstrip() for k, v in (job.get("items") or {}).items()]
        lines += job.get("log") or []
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self._open(folder)
        return path
