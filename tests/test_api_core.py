"""Unit tests for Api in app/cytb/api.py: setup, connect, TV details, plan, clean, restore, AI helper and app manager.
Every module api.py talks to is mocked: no adb, no network, no threads, no real data folder."""
import os
import re
import string
import tempfile
import unittest
from unittest import mock

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import api as api_mod
from app.cytb import guards, jobs, launcher
from app.cytb.jobs import Job
from app.cytb.version import APP_VERSION
from tests.api_fakes import SyncJobs, make_api, patch_module

# mutmut runs each test more than once in one process, on new TestCase objects; setUp gives each a fresh state.
FUZZ = settings(derandomize=True, deadline=None, max_examples=200,
                suppress_health_check=[HealthCheck.differing_executors])
IP_RE = re.compile(r"\d{1,3}(\.\d{1,3}){3}(:\d{1,5})?")
ADDR_RE = re.compile(r"\d{1,3}(\.\d{1,3}){3}:\d{1,5}")


class Init(unittest.TestCase):
    def test_fresh_state(self):
        a = api_mod.Api()
        self.assertIsInstance(a.jobs, jobs.Jobs)
        self.assertEqual(a.target, "")
        self.assertEqual(a.tv, {})
        self.assertIsInstance(a.tv, dict)
        self.assertIsNone(a.plan_cache)

    def test_job_idle_from_real_jobs(self):
        self.assertEqual(api_mod.Api().job({}), {"status": "idle"})

    def test_job_returns_jobs_state(self):
        a = api_mod.Api()
        a.jobs = SyncJobs()
        self.assertEqual(a.job(None), {"status": "idle-fake"})


class AdbHelper(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, self.adb_cls = make_api(self)
        self.api.target = "9.9.9.9:5555"

    def test_default_target_is_current(self):
        got = self.api._adb()
        self.adb_cls.assert_called_once_with("/t/adb", "9.9.9.9:5555")
        self.assertIs(got, self.adb_cls.return_value)

    def test_empty_target_kept(self):
        self.api._adb("")
        self.adb_cls.assert_called_once_with("/t/adb", "")

    def test_given_target(self):
        self.api._adb("1.1.1.1:5")
        self.adb_cls.assert_called_once_with("/t/adb", "1.1.1.1:5")

    def test_no_adb_raises(self):
        for exe in ("", None):
            self.tools.adb_path.return_value = exe
            with self.assertRaises(RuntimeError) as cm:
                self.api._adb()
            self.assertEqual(str(cm.exception), "ADB Is Not Installed")
        self.adb_cls.assert_not_called()


class Progress(unittest.TestCase):
    def test_callback_writes_progress(self):
        job = Job("x")
        cb = api_mod.Api._progress(job, "git")
        cb(3, 10, 2.5)
        self.assertEqual(job.progress, {"git": {"done": 3, "total": 10, "speed": 2.5}})
        cb(10, 10, 0)
        self.assertEqual(job.progress["git"], {"done": 10, "total": 10, "speed": 0})


class Info(unittest.TestCase):
    def test_info(self):
        a, _, _ = make_api(self)
        prefs = patch_module(self, "prefs")
        prefs.settings.return_value = {"s": 1}
        prefs.profiles.return_value = {"p": 2}
        self.assertEqual(a.info({}), {"version": APP_VERSION, "settings": {"s": 1}, "profiles": {"p": 2}})

    def test_setup_status(self):
        a, tools, _ = make_api(self)
        tools.status.return_value = {"adb": "ok"}
        self.assertEqual(a.setup_status({}), {"adb": "ok"})


class SetupInstall(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, _ = make_api(self)

    def _check_progress(self, installer, key):
        job = self.api.jobs.run()
        self.assertIs(job.result, installer.return_value)
        cb = installer.call_args[0][0]
        cb(1, 2, 3)
        self.assertEqual(job.progress, {key: {"done": 1, "total": 2, "speed": 3}})

    def test_git(self):
        self.assertIs(self.api.setup_install({"what": "git"}), True)
        self.assertEqual(self.api.jobs.started[-1][0], "install-git")
        self._check_progress(self.tools.install_git, "git")
        self.tools.install_adb.assert_not_called()

    def test_adb(self):
        self.api.setup_install({"what": "adb"})
        self.assertEqual(self.api.jobs.started[-1][0], "install-adb")
        self._check_progress(self.tools.install_adb, "adb")
        self.tools.install_git.assert_not_called()

    def test_claude(self):
        self.api.setup_install({"what": "claude"})
        self.assertEqual(self.api.jobs.started[-1][0], "install-claude")
        self._check_progress(self.tools.install_claude, "claude")

    def test_lists(self):
        self.api.setup_install({"what": "lists"})
        self.assertEqual(self.api.jobs.started[-1][0], "install-lists")
        job = self.api.jobs.run()
        self.tools.update_lists.assert_called_once_with()
        self.assertIs(job.result, self.tools.update_lists.return_value)

    def test_unknown_tool_fails_in_job(self):
        self.assertIs(self.api.setup_install({"what": "vim"}), True)
        self.assertEqual(self.api.jobs.started[-1][0], "install-vim")
        with self.assertRaises(ValueError) as cm:
            self.api.jobs.run()
        self.assertEqual(str(cm.exception), "unknown tool")

    def test_missing_what(self):
        self.api.setup_install({})
        self.assertEqual(self.api.jobs.started[-1][0], "install-None")
        with self.assertRaises(ValueError):
            self.api.jobs.run()
        for f in (self.tools.install_git, self.tools.install_adb, self.tools.update_lists, self.tools.install_claude):
            f.assert_not_called()


class RefreshLists(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, _ = make_api(self)
        p = mock.patch("threading.Thread")
        self.thread = p.start()
        self.addCleanup(p.stop)

    def test_starts_daemon_thread(self):
        self.assertIs(self.api.refresh_lists({}), True)
        self.thread.assert_called_once()
        kw = self.thread.call_args.kwargs
        self.assertIs(kw["daemon"], True)
        self.thread.return_value.start.assert_called_once_with()
        self.tools.update_lists.assert_not_called()
        kw["target"]()
        self.tools.update_lists.assert_called_once_with()

    def test_error_swallowed(self):
        self.tools.update_lists.side_effect = OSError("offline")
        self.api.refresh_lists({})
        self.assertIsNone(self.thread.call_args.kwargs["target"]())


class Scan(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, _ = make_api(self)
        self.scan = patch_module(self, "scan")

    def test_found(self):
        self.scan.find_all.return_value = (["192.168.1.0", "10.0.0.0"], [{"ip": "192.168.1.5"}])
        self.assertIs(self.api.scan({}), True)
        self.assertEqual(self.api.jobs.started[-1][0], "scan")
        job = self.api.jobs.run()
        self.scan.find_all.assert_called_once_with("/t/adb")
        self.assertEqual(job.result, {"ip": "192.168.1.0", "nets": ["192.168.1.0", "10.0.0.0"],
                                      "found": [{"ip": "192.168.1.5"}]})

    def test_no_networks(self):
        self.scan.find_all.return_value = ([], [])
        self.api.scan({})
        self.assertEqual(self.api.jobs.run().result, {"ip": "", "nets": [], "found": []})


class Connect(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, self.adb_cls = make_api(self)
        self.adb = self.adb_cls.return_value
        self.adb.state.return_value = "device"

    def test_adds_default_port(self):
        self.api.target = "old:5555"
        self.api.tv = {"model": "X"}
        got = self.api.connect({"ip": " 192.168.1.20 "})
        self.assertEqual(got, {"target": "192.168.1.20:5555", "state": "device"})
        self.assertEqual(self.adb_cls.call_args_list,
                         [mock.call("/t/adb", ""), mock.call("/t/adb", "192.168.1.20:5555")])
        self.adb.connect.assert_called_once_with("192.168.1.20:5555")
        self.assertEqual(self.api.target, "192.168.1.20:5555")
        self.assertEqual(self.api.tv, {})

    def test_keeps_given_port(self):
        got = self.api.connect({"ip": "10.0.0.2:40000"})
        self.assertEqual(got["target"], "10.0.0.2:40000")
        self.adb.connect.assert_called_once_with("10.0.0.2:40000")

    def test_same_tv_keeps_details(self):
        self.api.target = "10.0.0.2:5555"
        self.api.tv = {"model": "X"}
        self.api.connect({"ip": "10.0.0.2"})
        self.assertEqual(self.api.tv, {"model": "X"})

    def test_state_read_after_connect(self):
        self.adb.state.return_value = "offline"
        self.assertEqual(self.api.connect({"ip": "1.2.3.4"})["state"], "offline")

    def test_rejects_bad_input(self):
        for bad in ({}, {"ip": ""}, {"ip": None}, {"ip": "1.2.3"}, {"ip": "1.2.3.4.5"}, {"ip": "a1.2.3.4"},
                    {"ip": "1.2.3.4:"}, {"ip": "1.2.3.4:123456"}, {"ip": "1234.1.1.1"}, {"ip": "tv.local"}):
            with self.assertRaises(ValueError) as cm:
                self.api.connect(bad)
            self.assertEqual(str(cm.exception), "Not An IP Address")
        self.adb_cls.assert_not_called()
        self.assertEqual(self.api.target, "")

    @FUZZ
    @given(st.text(alphabet=string.digits + ".: x", max_size=24))
    def test_fuzz_only_ips_pass(self, text):
        self.adb_cls.reset_mock()
        if IP_RE.fullmatch(text.strip()):
            got = self.api.connect({"ip": text})
            ip = text.strip()
            self.assertEqual(got["target"], ip if ":" in ip else ip + ":5555")
            self.adb.connect.assert_called_with(got["target"])
        else:
            with self.assertRaises(ValueError):
                self.api.connect({"ip": text})
            self.adb_cls.assert_not_called()

    @FUZZ
    @given(st.lists(st.integers(0, 999), min_size=4, max_size=4), st.one_of(st.none(), st.integers(0, 99999)))
    def test_fuzz_valid_ips(self, parts, port):
        ip = ".".join(map(str, parts)) + ("" if port is None else ":%d" % port)
        got = self.api.connect({"ip": ip})
        self.assertEqual(got["target"], ip if port is not None else ip + ":5555")
        self.assertEqual(self.api.target, got["target"])


class Pair(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, self.adb_cls = make_api(self)
        self.api.target = "5.5.5.5:5555"
        self.adb = self.adb_cls.return_value

    def test_pairs(self):
        self.adb.pair.return_value = True
        self.assertEqual(self.api.pair({"address": "192.168.1.9:37011", "code": "123456"}), {"paired": True})
        self.adb_cls.assert_called_once_with("/t/adb", "")
        self.adb.pair.assert_called_once_with("192.168.1.9:37011", "123456")

    def test_numbers_made_text(self):
        self.adb.pair.return_value = False
        self.assertEqual(self.api.pair({"address": "1.2.3.4:5", "code": 123456}), {"paired": False})
        self.adb.pair.assert_called_once_with("1.2.3.4:5", "123456")

    def test_rejects(self):
        for bad in ({}, {"address": "1.2.3.4:5"}, {"code": "123456"},
                    {"address": "1.2.3.4", "code": "123456"}, {"address": "1.2.3.4:5", "code": "12345"},
                    {"address": "1.2.3.4:5", "code": "1234567"}, {"address": "1.2.3.4:5", "code": "12345a"},
                    {"address": "x1.2.3.4:5", "code": "123456"}):
            with self.assertRaises(ValueError) as cm:
                self.api.pair(bad)
            self.assertEqual(str(cm.exception), "Enter The Address With Its Port And The 6-Digit Code")
        self.adb_cls.assert_not_called()

    @FUZZ
    @given(st.text(alphabet=string.digits + ".:a", max_size=22), st.text(alphabet=string.digits + "a ", max_size=8))
    def test_fuzz(self, addr, code):
        self.adb.reset_mock()
        if ADDR_RE.fullmatch(addr) and re.fullmatch(r"\d{6}", code):
            self.api.pair({"address": addr, "code": code})
            self.adb.pair.assert_called_once_with(addr, code)
        else:
            with self.assertRaises(ValueError):
                self.api.pair({"address": addr, "code": code})
            self.adb.pair.assert_not_called()


class TvState(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, self.adb_cls = make_api(self)
        self.adb = self.adb_cls.return_value
        self.adb.state.return_value = "device"
        self.props = {"ro.product.manufacturer": "Sony", "ro.product.model": "BRAVIA 4K",
                      "ro.build.version.sdk": "30", "ro.hdmi.device_type": "", "ro.hdmi.cec_device_types": ""}
        self.adb.getprop.side_effect = lambda name: self.props[name]

    def test_no_target(self):
        self.assertEqual(self.api.tv_state({}), {"state": "", "tv": {}})
        self.adb_cls.assert_not_called()

    def test_reads_details_once(self):
        self.api.target = "1.2.3.4:5555"
        got = self.api.tv_state({})
        tv = {"brand": "Sony", "model": "BRAVIA 4K", "sdk": "30", "target": "1.2.3.4:5555", "fire": False,
              "box": False}
        self.assertEqual(got, {"state": "device", "tv": tv})
        self.assertIs(got["tv"]["fire"], False)
        self.assertIs(got["tv"]["box"], False)
        self.assertEqual(self.adb_cls.call_args_list, [mock.call("/t/adb", "1.2.3.4:5555")] * 2)
        self.adb.getprop.reset_mock()
        self.assertEqual(self.api.tv_state({}), {"state": "device", "tv": tv})
        self.adb.getprop.assert_not_called()

    def test_not_device_skips_details(self):
        self.api.target = "1.2.3.4:5555"
        self.adb.state.return_value = "unauthorized"
        self.assertEqual(self.api.tv_state({}), {"state": "unauthorized", "tv": {}})
        self.adb.getprop.assert_not_called()

    def _tv(self, **props):
        self.props.update(props)
        self.api.target = "t:5555"
        self.api.tv = {}
        return self.api.tv_state({})["tv"]

    def test_fire(self):
        self.assertIs(self._tv(**{"ro.product.manufacturer": "Amazon"})["fire"], True)
        self.assertIs(self._tv(**{"ro.product.manufacturer": "amazon"})["fire"], True)
        self.assertIs(self._tv(**{"ro.product.manufacturer": "Amazonia"})["fire"], False)

    def test_box_old_android(self):
        self.assertIs(self._tv(**{"ro.hdmi.device_type": "4"})["box"], True)
        self.assertIs(self._tv(**{"ro.hdmi.device_type": "0, 4"})["box"], True)
        self.assertIs(self._tv(**{"ro.hdmi.device_type": "14"})["box"], False)
        self.assertIs(self._tv(**{"ro.hdmi.device_type": "0"})["box"], False)

    def test_box_new_android(self):
        self.assertIs(self._tv(**{"ro.hdmi.cec_device_types": "playback_device"})["box"], True)
        self.assertIs(self._tv(**{"ro.hdmi.cec_device_types": "tv, playback_device"})["box"], True)
        self.assertIs(self._tv(**{"ro.hdmi.cec_device_types": "tv"})["box"], False)
        self.assertIs(self._tv(**{"ro.hdmi.cec_device_types": "playback_devices"})["box"], False)

    @FUZZ
    @given(st.lists(st.sampled_from(["0", "4", "14", "tv", "playback_device", " "]), max_size=4),
           st.lists(st.sampled_from(["0", "4", "tv", "playback_device", "audio_system"]), max_size=4))
    def test_fuzz_box(self, old, new):
        sep = lambda items: " , ".join(items)  # noqa: E731
        got = self._tv(**{"ro.hdmi.device_type": sep(old), "ro.hdmi.cec_device_types": sep(new)})["box"]
        old_items = [x.replace(" ", "") for x in sep(old).split(",")]
        new_items = [x.replace(" ", "") for x in sep(new).split(",")]
        self.assertIs(got, "4" in old_items or "playback_device" in new_items)


class Plan(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, _ = make_api(self)
        self.dir = tempfile.mkdtemp()
        self.tools.lists_dir.return_value = self.dir
        self.lists = patch_module(self, "lists")
        self.prefs = patch_module(self, "prefs")
        self.prefs.settings.return_value = {"options": {"ads": True, "telemetry": False, "preinstalled": False}}
        self.path = os.path.join(self.dir, "list.txt")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("a.b.c # Wérbung\n")
        self.lists.find.return_value = ("sony-bravia", "Sony BRAVIA", self.path)
        self.lists.parse.return_value = ["a.b.c", "d.e.f", "g.h.i"]
        self.lists.notes.return_value = {"a.b.c": "Wérbung"}
        cats = {"a.b.c": "ads", "d.e.f": "telemetry", "g.h.i": "preinstalled"}
        self.lists.category.side_effect = lambda p, note: cats[p]
        self.opened = []
        real_open = open

        def spy_open(*args, **kw):
            self.opened.append((args, kw))
            return real_open(*args, **kw)
        p = mock.patch.object(api_mod, "open", spy_open, create=True)
        p.start()
        self.addCleanup(p.stop)

    def test_no_list(self):
        self.lists.find.return_value = None
        self.api.tv = {"model": "XYZ-1"}
        got = self.api.plan({})
        self.assertEqual(got, {"list": None, "apps": []})
        self.assertIs(self.api.plan_cache, got)
        self.lists.find.assert_called_once_with(os.path.join(self.dir, "examples"), "XYZ-1")
        self.assertEqual(self.opened, [])

    def test_no_model_asks_with_empty(self):
        self.lists.find.return_value = None
        self.api.plan({})
        self.lists.find.assert_called_once_with(os.path.join(self.dir, "examples"), "")

    def test_list_from_saved_options(self):
        got = self.api.plan({})
        self.assertEqual(self.opened, [((self.path,), {"encoding": "utf-8"})])
        self.lists.notes.assert_called_once_with("a.b.c # Wérbung\n")
        self.lists.parse.assert_called_once_with("a.b.c # Wérbung\n")
        self.assertEqual(self.lists.category.call_args_list,
                         [mock.call("a.b.c", "Wérbung"), mock.call("d.e.f", ""), mock.call("g.h.i", "")])
        self.assertEqual(got, {"list": "sony-bravia", "tv": "Sony BRAVIA", "apps": [
            {"pkg": "a.b.c", "note": "Wérbung", "category": "ads", "selected": True},
            {"pkg": "d.e.f", "note": "", "category": "telemetry", "selected": False},
            {"pkg": "g.h.i", "note": "", "category": "preinstalled", "selected": False}]})
        self.assertIs(self.api.plan_cache, got)

    def test_given_options_win(self):
        got = self.api.plan({"options": {"telemetry": 1, "preinstalled": "yes"}})
        self.prefs.settings.assert_not_called()
        sel = [x["selected"] for x in got["apps"]]
        self.assertEqual(sel, [False, True, True])
        for x in sel:
            self.assertIsInstance(x, bool)

    def test_empty_options_use_saved(self):
        got = self.api.plan({"options": {}})
        self.assertEqual([x["selected"] for x in got["apps"]], [True, False, False])

    @FUZZ
    @given(st.dictionaries(st.sampled_from(["ads", "telemetry", "preinstalled", "launcher"]),
                           st.one_of(st.booleans(), st.none(), st.integers(0, 2), st.text(max_size=2)), min_size=1))
    def test_fuzz_selected_follows_options(self, opts):
        got = self.api.plan({"options": opts})
        for app in got["apps"]:
            self.assertIs(app["selected"], bool(opts.get(app["category"])))


class CleanBase(unittest.TestCase):
    """Mocks every module clean() uses; current_home answers from self.homes in turn."""

    def setUp(self):
        self.api, self.tools, self.adb_cls = make_api(self)
        self.adb = self.adb_cls.return_value
        self.api.target = "192.168.1.7:5555"
        self.api.tv = {"brand": "Sony", "model": "BRAVIA"}
        self.prefs = patch_module(self, "prefs")
        self.prefs.settings.return_value = {"options": {"launcher": "stock"}}
        self.paths = patch_module(self, "paths")
        self.paths.sub.return_value = "/rec"
        self.paths.resource.return_value = "/res/cyt.apk"
        self.launcher = patch_module(self, "launcher", CYT_PKG=launcher.CYT_PKG, PLAY=dict(launcher.PLAY))
        self.homes = ["com.old.home/.Main", "com.new.home/.Main"]
        self.launcher.current_home.side_effect = lambda adb: self.homes.pop(0)
        self.launcher.home_memory_kb.side_effect = lambda adb, pkg: {"com.old.home": 500, "com.new.home": 200}[pkg]
        self.time = patch_module(self, "time")
        self.record = self._patch(api_mod.engine, "Record")
        self.rec = self.record.return_value
        self.rec.states = {"a.b.c": "enabled", "x.y.z": "enabled"}
        self.engine_clean = self._patch(api_mod.engine, "clean")
        self.engine_clean.return_value = {}
        self.guards_plan = self._patch(api_mod.guards, "plan")
        self.guards_plan.return_value = ([], [])
        self.isfile = self._patch(api_mod.os.path, "isfile")
        self.isfile.return_value = True

    def _patch(self, obj, name):
        p = mock.patch.object(obj, name)
        m = p.start()
        self.addCleanup(p.stop)
        return m

    def go(self, **a):
        self.assertIs(self.api.clean(a), True)
        self.assertEqual(self.api.jobs.started[-1][0], "clean")
        return self.api.jobs.run()


class Clean(CleanBase):
    def test_bad_names_dropped(self):
        self.go(pkgs=["a.b.c", "bad name", "x", "d.e.f", "1.a"])
        self.guards_plan.assert_called_once_with(["a.b.c", "d.e.f"], self.adb.shell)

    def test_no_pkgs_key(self):
        self.go()
        self.guards_plan.assert_called_once_with([], self.adb.shell)

    def test_record_and_adb(self):
        self.go(pkgs=["a.b.c"])
        self.paths.sub.assert_called_once_with("records")
        self.record.assert_called_once_with("/rec", "192.168.1.7:5555")
        self.adb_cls.assert_called_once_with("/t/adb", "192.168.1.7:5555")

    def test_home_read_before_job(self):
        self.api.clean({"pkgs": []})
        self.launcher.current_home.assert_called_once_with(self.adb)
        self.assertEqual(self.homes, ["com.new.home/.Main"])

    def test_full_result(self):
        self.guards_plan.return_value = (["a.b.c", "d.e.f", "g.h.i"], [("x.y.z", "Home Screen")])
        self.engine_clean.return_value = {"a.b.c": ("off", ""), "d.e.f": ("failed", "No"),
                                          "g.h.i": ("off", "Already Off"), "m.n.o": ("missing", ""),
                                          "p.q.r": ("off", "")}
        job = self.go(pkgs=["a.b.c", "d.e.f", "g.h.i", "x.y.z"])
        self.assertEqual(job.result, {"mem_before": 500, "mem_after": 200, "off": 3, "failed": ["d.e.f"],
                                      "kept": ["x.y.z"], "backup": 2})
        self.assertEqual(job.items["x.y.z"], {"status": "kept", "detail": "Home Screen"})
        self.assertEqual(self.launcher.home_memory_kb.call_args_list,
                         [mock.call(self.adb, "com.old.home"), mock.call(self.adb, "com.new.home")])
        self.assertEqual(self.launcher.current_home.call_args_list, [mock.call(self.adb)] * 2)
        self.time.sleep.assert_called_once_with(2)

    def test_engine_called_with_safe_list(self):
        self.guards_plan.return_value = (["a.b.c"], [])
        self.engine_clean.side_effect = lambda adb, safe, rec, cb: (cb("a.b.c", "off", "Done"), {})[1]
        job = self.go(pkgs=["a.b.c"])
        args = self.engine_clean.call_args[0]
        self.assertEqual(args[:3], (self.adb, ["a.b.c"], self.rec))
        self.assertEqual(job.items["a.b.c"], {"status": "off", "detail": "Done"})

    def test_no_home_no_memory(self):
        self.homes = ["", ""]
        job = self.go(pkgs=[])
        self.assertEqual(job.result["mem_before"], 0)
        self.assertEqual(job.result["mem_after"], 0)
        self.launcher.home_memory_kb.assert_not_called()

    def test_remembers_device(self):
        self.go(pkgs=[])
        self.prefs.remember_device.assert_called_once_with("192.168.1.7:5555", "Sony", "BRAVIA", "192.168.1.7")

    def test_remembers_unknown_device(self):
        self.api.tv = {}
        self.go(pkgs=[])
        self.prefs.remember_device.assert_called_once_with("192.168.1.7:5555", "", "", "192.168.1.7")

    def test_adguard(self):
        self.prefs.settings.return_value = {"options": {"adguard_dns": True}}
        self.launcher.set_adguard.return_value = True
        job = self.go(pkgs=[])
        self.launcher.set_adguard.assert_called_once_with(self.adb)
        self.assertEqual(job.items, {"AdGuard Private DNS": {"status": "on", "detail": ""}})

    def test_adguard_failed(self):
        self.launcher.set_adguard.return_value = False
        job = self.go(pkgs=[], options={"adguard_dns": 1})
        self.assertEqual(job.items, {"AdGuard Private DNS": {"status": "failed", "detail": ""}})

    def test_no_adguard(self):
        job = self.go(pkgs=[], options={"adguard_dns": False})
        self.launcher.set_adguard.assert_not_called()
        self.assertEqual(job.items, {})
        self.prefs.settings.assert_not_called()

    def test_saved_options_used(self):
        self.prefs.settings.return_value = {"options": {"launcher": "flauncher"}}
        self.go(pkgs=[], options={})
        self.launcher.open_play_store.assert_called_once_with(self.adb, "flauncher")


class CleanLauncher(CleanBase):
    def test_installs_cyt(self):
        self.launcher.install_cyt.return_value = (True, "")
        job = self.go(options={"launcher": "cleanyourtv"})
        self.paths.resource.assert_called_once_with("platforms", "android", "cleanyourtv-launcher.apk")
        self.isfile.assert_called_once_with("/res/cyt.apk")
        self.launcher.install_cyt.assert_called_once_with(self.adb, "/res/cyt.apk")
        self.assertEqual(job.items, {launcher.CYT_PKG: {"status": "on", "detail": "New Home Screen"}})

    def test_cyt_failed(self):
        self.launcher.install_cyt.return_value = (False, "Install Refused")
        job = self.go(options={"launcher": "cleanyourtv"})
        self.assertEqual(job.items, {launcher.CYT_PKG: {"status": "failed", "detail": "Install Refused"}})

    def test_cyt_ok_with_note(self):
        self.launcher.install_cyt.return_value = (True, "Set As Home")
        job = self.go(options={"launcher": "cleanyourtv"})
        self.assertEqual(job.items, {launcher.CYT_PKG: {"status": "on", "detail": "Set As Home"}})

    def test_cyt_not_bundled(self):
        self.isfile.return_value = False
        job = self.go(options={"launcher": "cleanyourtv"})
        self.launcher.install_cyt.assert_not_called()
        self.assertEqual(job.items, {launcher.CYT_PKG: {"status": "failed", "detail": "Launcher Not Bundled"}})

    def test_cyt_skipped_on_fire(self):
        self.api.tv["fire"] = True
        job = self.go(options={"launcher": "cleanyourtv"})
        self.launcher.install_cyt.assert_not_called()
        self.launcher.open_play_store.assert_not_called()
        self.assertEqual(job.items, {})

    def test_play_launcher(self):
        for name in launcher.PLAY:
            self.homes = ["a/.b", "a/.b"]
            self.launcher.home_memory_kb.side_effect = None
            job = self.go(options={"launcher": name})
            self.launcher.open_play_store.assert_called_with(self.adb, name)
            self.assertEqual(job.items, {name: {"status": "on", "detail": "Opened In Google Play On The TV"}})
        self.launcher.install_cyt.assert_not_called()

    def test_play_skipped_on_fire(self):
        self.api.tv["fire"] = True
        job = self.go(options={"launcher": "flauncher"})
        self.launcher.open_play_store.assert_not_called()
        self.assertEqual(job.items, {})

    def test_stock_launcher_untouched(self):
        job = self.go(options={"launcher": "stock"})
        self.launcher.install_cyt.assert_not_called()
        self.launcher.open_play_store.assert_not_called()
        self.paths.resource.assert_not_called()
        self.assertEqual(job.items, {})


class Restore(CleanBase):
    def setUp(self):
        super().setUp()
        self.engine_restore = self._patch(api_mod.engine, "restore")

    def test_restore_all(self):
        self.assertIs(self.api.restore({}), True)
        self.assertEqual(self.api.jobs.started[-1][0], "restore")
        self.paths.sub.assert_called_once_with("records")
        self.record.assert_called_once_with("/rec", "192.168.1.7:5555")
        self.engine_restore.assert_not_called()
        self.engine_restore.side_effect = lambda adb, rec, only, cb: (cb("a.b.c", "on", "Back"), "res")[1]
        job = self.api.jobs.run()
        self.assertEqual(job.result, "res")
        args = self.engine_restore.call_args[0]
        self.assertEqual(args[:3], (self.adb, self.rec, None))
        self.assertEqual(job.items, {"a.b.c": {"status": "on", "detail": "Back"}})

    def test_restore_only(self):
        self.api.restore({"only": ["a.b.c", "d.e.f", "a.b.c"]})
        self.api.jobs.run()
        self.assertEqual(self.engine_restore.call_args[0][2], {"a.b.c", "d.e.f"})

    def test_empty_only_means_all(self):
        self.api.restore({"only": []})
        self.api.jobs.run()
        self.assertIsNone(self.engine_restore.call_args[0][2])


class AiClean(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, _ = make_api(self, adb_exe=os.path.join("/t", "pt", "adb"))
        self.tools.lists_dir.return_value = "/lists"
        self.tools.claude_path.return_value = "/c/claude"
        self.api.target = "1.2.3.4:5555"
        self.api.tv = {"brand": "TCL", "model": "C845"}
        self.prefs = patch_module(self, "prefs")
        self.prefs.settings.return_value = {"ai_helper": "ollama", "local_model": "qwen"}
        self.ai = patch_module(self, "ai")
        self.ai.run.return_value = 7
        p = mock.patch.dict(os.environ, {"PATH": "/usr/bin", "CYTB_MARK": "1"})
        p.start()
        self.addCleanup(p.stop)

    def test_runs_helper(self):
        self.assertIs(self.api.ai_clean({}), True)
        self.assertEqual(self.api.jobs.started[-1][0], "ai")
        self.ai.prompt_for.assert_called_once_with("TCL", "C845", "1.2.3.4:5555", set(guards.KNOWN_LAUNCHERS))
        self.ai.run.assert_not_called()
        job = self.api.jobs.run()
        self.assertEqual(job.result, {"exit": 7})
        args = self.ai.run.call_args[0]
        self.assertEqual(args[:3], ("ollama", self.ai.prompt_for.return_value, "/lists"))
        self.assertEqual(args[4], "qwen")
        env = args[5]
        self.assertEqual(env["PATH"], os.path.join("/t", "pt") + os.pathsep + "/usr/bin")
        self.assertEqual(env["CYTB_MARK"], "1")
        args[3]("a line")
        self.assertEqual(job.log, ["a line"])
        self.tools.install_claude.assert_not_called()
        self.assertEqual(os.environ["PATH"], "/usr/bin")

    def test_no_path_var(self):
        del os.environ["PATH"]
        self.api.ai_clean({})
        self.api.jobs.run()
        self.assertEqual(self.ai.run.call_args[0][5]["PATH"], os.path.join("/t", "pt") + os.pathsep)

    def test_defaults(self):
        self.prefs.settings.return_value = {}
        self.api.tv = {}
        self.api.ai_clean({})
        self.ai.prompt_for.assert_called_once_with("", "", "1.2.3.4:5555", set(guards.KNOWN_LAUNCHERS))
        self.api.jobs.run()
        args = self.ai.run.call_args[0]
        self.assertEqual(args[0], "claude")
        self.assertEqual(args[4], "")

    def test_installs_claude_when_missing(self):
        self.prefs.settings.return_value = {"ai_helper": "claude"}
        self.tools.claude_path.return_value = ""
        self.api.ai_clean({})
        job = self.api.jobs.run()
        cb = self.tools.install_claude.call_args[0][0]
        cb(1, 4, 9)
        self.assertEqual(job.progress, {"claude": {"done": 1, "total": 4, "speed": 9}})
        self.ai.run.assert_called_once()

    def test_claude_present_not_installed(self):
        self.prefs.settings.return_value = {"ai_helper": "claude"}
        self.api.ai_clean({})
        self.api.jobs.run()
        self.tools.install_claude.assert_not_called()

    def test_other_helper_never_installs_claude(self):
        self.tools.claude_path.return_value = ""
        self.api.ai_clean({})
        self.api.jobs.run()
        self.tools.install_claude.assert_not_called()


class AppsBase(unittest.TestCase):
    def setUp(self):
        self.api, self.tools, self.adb_cls = make_api(self)
        self.adb = self.adb_cls.return_value
        self.api.target = "1.2.3.4:5555"
        self.paths = patch_module(self, "paths")
        self.paths.sub.return_value = "/rec"
        p = mock.patch.object(api_mod.engine, "Record")
        self.record = p.start()
        self.addCleanup(p.stop)
        self.rec = self.record.return_value
        self.rec.off = set()
        self.installed = ["c.c.c", "a.a.a", "b.b.b"]
        self.enabled = ["a.a.a", "c.c.c"]
        self.adb.packages.side_effect = lambda flag="": {"": self.installed, "-e": self.enabled}[flag]


class Apps(AppsBase):
    def test_lists_sorted_with_state(self):
        self.rec.off = {"b.b.b", "c.c.c"}
        got = self.api.apps({})
        self.assertEqual(got, [{"pkg": "a.a.a", "on": True, "by_you": False},
                               {"pkg": "b.b.b", "on": False, "by_you": True},
                               {"pkg": "c.c.c", "on": True, "by_you": False}])
        self.paths.sub.assert_called_once_with("records")
        self.record.assert_called_once_with("/rec", "1.2.3.4:5555")
        self.adb_cls.assert_called_once_with("/t/adb", "1.2.3.4:5555")

    def test_off_not_by_app(self):
        got = self.api.apps({})
        self.assertEqual(got[1], {"pkg": "b.b.b", "on": False, "by_you": False})

    def test_no_answer_from_tv(self):
        self.installed, self.enabled = None, None
        self.assertEqual(self.api.apps({}), [])

    def test_no_enabled_answer(self):
        self.enabled = None
        self.assertEqual([x["on"] for x in self.api.apps({})], [False, False, False])


class AppToggle(AppsBase):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(api_mod.guards, "plan")
        self.plan = p.start()
        self.addCleanup(p.stop)
        self.plan.return_value = (["b.b.b"], [])
        self.adb.disable.return_value = (True, "")
        self.adb.enable.return_value = (True, "")

    def test_bad_name(self):
        for a in ({}, {"pkg": ""}, {"pkg": "nodots"}, {"pkg": "a b.c"}, {"pkg": "1a.b"}):
            with self.assertRaises(ValueError) as cm:
                self.api.app_toggle(a)
            self.assertEqual(str(cm.exception), "Not A Package Name")
        self.adb_cls.assert_not_called()

    def test_turn_off(self):
        self.assertEqual(self.api.app_toggle({"pkg": "b.b.b", "on": False}), {"ok": True, "detail": ""})
        self.plan.assert_called_once_with(["b.b.b"], self.adb.shell)
        self.rec.add.assert_called_once_with(["b.b.b"], {"a.a.a", "c.c.c"}, {"a.a.a", "b.b.b", "c.c.c"})
        self.adb.disable.assert_called_once_with("b.b.b")
        self.adb.enable.assert_not_called()
        self.assertEqual(self.rec.off, {"b.b.b"})
        self.assertEqual(self.rec.save.call_count, 2)
        self.paths.sub.assert_called_once_with("records")
        self.record.assert_called_once_with("/rec", "1.2.3.4:5555")
        self.adb_cls.assert_called_once_with("/t/adb", "1.2.3.4:5555")

    def test_off_when_on_missing(self):
        self.api.app_toggle({"pkg": "b.b.b"})
        self.adb.disable.assert_called_once_with("b.b.b")

    def test_record_saved_before_disable(self):
        order = []
        self.rec.save.side_effect = lambda: order.append(("save", set(self.rec.off)))
        self.adb.disable.side_effect = lambda p: (order.append("disable"), (True, ""))[1]
        self.api.app_toggle({"pkg": "b.b.b", "on": 0})
        self.assertEqual(order, [("save", set()), "disable", ("save", {"b.b.b"})])

    def test_off_no_package_answers(self):
        self.installed, self.enabled = None, None
        self.api.app_toggle({"pkg": "b.b.b", "on": False})
        self.rec.add.assert_called_once_with(["b.b.b"], set(), set())

    def test_held_not_turned_off(self):
        self.plan.return_value = ([], [("b.b.b", "Home Screen"), ("b.b.b", "Other")])
        self.assertEqual(self.api.app_toggle({"pkg": "b.b.b"}), {"ok": False, "detail": "Home Screen"})
        self.adb.disable.assert_not_called()
        self.rec.add.assert_not_called()
        self.rec.save.assert_not_called()

    def test_off_refused(self):
        self.adb.disable.return_value = (False, "java.lang.SecurityException: no")
        self.assertEqual(self.api.app_toggle({"pkg": "b.b.b"}), {"ok": False, "detail": "Not Allowed By TV"})
        self.assertEqual(self.rec.off, set())
        self.assertEqual(self.rec.save.call_count, 1)

    def test_turn_on(self):
        self.rec.off = {"b.b.b", "c.c.c"}
        self.assertEqual(self.api.app_toggle({"pkg": "b.b.b", "on": 1}), {"ok": True, "detail": ""})
        self.adb.enable.assert_called_once_with("b.b.b")
        self.adb.disable.assert_not_called()
        self.plan.assert_not_called()
        self.rec.add.assert_not_called()
        self.assertEqual(self.rec.off, {"c.c.c"})
        self.rec.save.assert_called_once_with()

    def test_turn_on_not_recorded(self):
        self.assertTrue(self.api.app_toggle({"pkg": "b.b.b", "on": True})["ok"])
        self.assertEqual(self.rec.off, set())

    def test_on_refused(self):
        self.rec.off = {"b.b.b"}
        self.adb.enable.return_value = (False, "Unknown package: b.b.b")
        self.assertEqual(self.api.app_toggle({"pkg": "b.b.b", "on": True}), {"ok": False, "detail": "Not On This TV"})
        self.assertEqual(self.rec.off, {"b.b.b"})
        self.rec.save.assert_not_called()

    @FUZZ
    @given(st.text(alphabet=string.ascii_letters + string.digits + "._ -", max_size=16))
    def test_fuzz_name_check(self, name):
        self.adb.reset_mock()
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+", name):
            self.assertTrue(self.api.app_toggle({"pkg": name, "on": True})["ok"])
            self.adb.enable.assert_called_once_with(name)
        else:
            with self.assertRaises(ValueError):
                self.api.app_toggle({"pkg": name, "on": True})
            self.adb.enable.assert_not_called()


if __name__ == "__main__":
    unittest.main()
