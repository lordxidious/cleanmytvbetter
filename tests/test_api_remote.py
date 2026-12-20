"""Api methods for the Remote, Install Apps, Devices, Settings, links and logs pages (api.py from _volume on)."""
import os
import sys
import tempfile
import types
import unittest
import urllib.request
from unittest import mock

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import api as api_mod
from app.cytb.api import Api, REPO_URL, REPO_API
from app.cytb.version import APP_VERSION
from tests.api_remote_fakes import FakeJobs, VolumeTV

CMD = "cmd media_session volume "
OLD = "media volume "
TV_REPORT = ("mDeviceInfos:\n  CEC: logical_address: 0x00 device_type: 0 cec_version: 5 vendor_id: 32768 "
             "display_name: TV power_status: 0 physical_address: 0x0000 port_id: -1\n  Device features: "
             "set_audio_volume_level: %s \n")
# mutmut runs each test more than once in one process; derandomize keeps every run the same.
FUZZ = settings(derandomize=True, deadline=None, max_examples=150, database=None,
                suppress_health_check=[HealthCheck.differing_executors])


def make_api(adb=None, tv=None, target="1.2.3.4:5555"):
    a = Api()
    a.jobs = FakeJobs()
    a.target = target
    a.tv = dict(tv or {})
    a.installs = []
    a._adb = mock.MagicMock(return_value=adb)
    return a


# ---------- volume helpers ----------
class Volume(unittest.TestCase):
    def test_first_command_answers(self):
        adb = mock.MagicMock()
        adb.shell.return_value = (0, "volume is 5")
        self.assertEqual(make_api()._volume(adb, "--x"), (True, "volume is 5"))
        adb.shell.assert_called_once_with(CMD + "--x", timeout=10)

    def test_falls_back_on_bad_exit(self):
        adb = mock.MagicMock()
        adb.shell.side_effect = [(1, "ok"), (0, "old ok")]
        self.assertEqual(make_api()._volume(adb, "--x"), (True, "old ok"))
        self.assertEqual(adb.shell.call_args_list, [mock.call(CMD + "--x", timeout=10),
                                                    mock.call(OLD + "--x", timeout=10)])

    def test_falls_back_on_each_error_word(self):
        for word in ("Unknown command", "cmd: not found", "service inaccessible"):
            adb = mock.MagicMock()
            adb.shell.side_effect = [(0, word), (0, "fine")]
            self.assertEqual(make_api()._volume(adb, "a"), (True, "fine"), word)

    def test_error_words_fail_the_old_command_too(self):
        for word in ("Unknown", "not found", "inaccessible"):
            adb = mock.MagicMock()
            adb.shell.side_effect = [(0, word), (0, word)]
            self.assertEqual(make_api()._volume(adb, "a"), (False, ""), word)

    def test_both_fail(self):
        adb = mock.MagicMock()
        adb.shell.return_value = (1, "")
        self.assertEqual(make_api()._volume(adb, "a"), (False, ""))
        self.assertEqual(adb.shell.call_count, 2)

    def test_lowercase_words_are_fine(self):
        adb = mock.MagicMock()
        adb.shell.return_value = (0, "unknown NOT FOUND Inaccessible")
        self.assertEqual(make_api()._volume(adb, "a"), (True, "unknown NOT FOUND Inaccessible"))


class CecVolume(unittest.TestCase):
    def test_turns_on_once_and_saves_report(self):
        adb = mock.MagicMock()
        adb.shell.return_value = (0, "the report")
        a = make_api()
        with mock.patch.object(api_mod.trace, "save") as save:
            a._cec_volume(adb)
            a._cec_volume(adb)
        self.assertEqual(adb.shell.call_args_list, [
            mock.call("settings put global hdmi_control_volume_control_enabled 1", timeout=10),
            mock.call("cmd hdmi_control cec_setting set volume_control_enabled 1", timeout=10),
            mock.call("dumpsys hdmi_control", timeout=15)])
        save.assert_called_once_with("cec.txt", "the report")
        self.assertEqual(a.tv, {"cec_volume": True})
        self.assertIs(a.tv["cec_volume"], True)

    def test_already_on(self):
        adb = mock.MagicMock()
        a = make_api(tv={"cec_volume": True})
        with mock.patch.object(api_mod.trace, "save") as save:
            self.assertIsNone(a._cec_volume(adb))
        adb.shell.assert_not_called()
        save.assert_not_called()


class Level(unittest.TestCase):
    def test_reads_level(self):
        tv = VolumeTV(level=7, lo=1, hi=30)
        got = make_api()._level(tv)
        self.assertEqual(got, (7, 1, 30))
        self.assertIsInstance(got, tuple)
        self.assertEqual(tv.sent, [(CMD + "--stream 3 --get", 10)])

    def test_no_match(self):
        tv = VolumeTV(gets=[(0, "volume is 7")])
        self.assertIsNone(make_api()._level(tv))

    def test_failed_read_ignores_text(self):
        a = make_api()
        with mock.patch.object(a, "_volume", return_value=(False, "volume is 5 in range [0..15]")) as v:
            self.assertIsNone(a._level("adb"))
        v.assert_called_once_with("adb", "--stream 3 --get")


# ---------- key ----------
class KeyVolume(unittest.TestCase):
    def test_box_volume_goes_over_cec(self):
        for k, code in (("volup", 24), ("voldown", 25)):
            tv = VolumeTV()
            a = make_api(tv, {"box": True})
            with mock.patch.object(api_mod.trace, "save"):
                self.assertEqual(a.key({"key": k}), "sent")
            self.assertEqual(tv.keys, [code])
            self.assertTrue(a.tv["cec_volume"])
            self.assertNotIn((CMD + "--stream 3 --get", 10), tv.sent)

    def test_no_level_returns_key_result(self):
        for k, code in (("volup", 24), ("voldown", 25)):
            tv = VolumeTV(media=False)
            a = make_api(tv)
            self.assertEqual(a.key({"key": k}), "sent")
            self.assertEqual(tv.keys, [code])
            self.assertNotIn("cec_volume", a.tv)

    def test_key_moved_level(self):
        tv = VolumeTV(level=5)
        self.assertIs(make_api(tv).key({"key": "volup"}), True)
        self.assertEqual((tv.level, tv.sets()), (6, []))

    def test_key_ignored_sets_one_step(self):
        for k, want in (("volup", 6), ("voldown", 4)):
            tv = VolumeTV(level=5, keys_work=False)
            self.assertIs(make_api(tv).key({"key": k}), True)
            self.assertEqual(tv.sets(), [CMD + "--show --stream 3 --set %d" % want])
            self.assertEqual(tv.keys, [24 if k == "volup" else 25])

    def test_set_with_nonzero_lowest(self):
        tv = VolumeTV(level=5, lo=3, hi=9, keys_work=False)
        make_api(tv).key({"key": "voldown"})
        self.assertEqual(tv.sets(), [CMD + "--show --stream 3 --set 4"])

    def test_set_fails(self):
        tv = VolumeTV(level=5, keys_work=False, set_ok=False)
        self.assertIs(make_api(tv).key({"key": "volup"}), False)

    def test_at_top_and_bottom_nothing_to_set(self):
        for k, lvl, lo, hi in (("volup", 15, 0, 15), ("voldown", 0, 0, 15), ("voldown", 2, 2, 8), ("volup", 8, 2, 8)):
            tv = VolumeTV(level=lvl, lo=lo, hi=hi, keys_work=False)
            self.assertIs(make_api(tv).key({"key": k}), True)
            self.assertEqual(tv.sets(), [], (k, lvl))

    def test_second_read_fails_sets_step(self):
        tv = VolumeTV(level=5, gets=[(0, "volume is 5 in range [0..15]"), (1, "x"), (1, "x")])
        self.assertIs(make_api(tv).key({"key": "volup"}), True)
        self.assertEqual(tv.sets(), [CMD + "--show --stream 3 --set 6"])

    def test_after_compares_level_not_range(self):
        # The level did not move but the range numbers differ from it: still set directly.
        tv = VolumeTV(level=5, gets=[(0, "volume is 5 in range [0..15]"), (0, "volume is 5 in range [6..6]")])
        make_api(tv).key({"key": "volup"})
        self.assertEqual(tv.sets(), [CMD + "--show --stream 3 --set 6"])

    @FUZZ
    @given(st.integers(0, 40), st.integers(0, 40), st.integers(0, 40), st.booleans(), st.booleans())
    def test_fuzz_level_stays_in_range(self, v, lo, hi, up, works):
        lo, hi = min(lo, hi), max(lo, hi)
        v = max(lo, min(hi, v))
        tv = VolumeTV(level=v, lo=lo, hi=hi, keys_work=works)
        self.assertIs(make_api(tv).key({"key": "volup" if up else "voldown"}), True)
        want = max(lo, min(hi, v + (1 if up else -1)))
        self.assertEqual(tv.level, want)
        self.assertLessEqual(len(tv.sets()), 0 if works or want == v else 1)


class KeyMute(unittest.TestCase):
    def test_box_mute(self):
        tv = VolumeTV()
        a = make_api(tv, {"box": True})
        with mock.patch.object(api_mod.trace, "save"):
            self.assertEqual(a.key({"key": "mute"}), "sent")
        self.assertEqual(tv.keys, [164])
        self.assertTrue(a.tv["cec_volume"])

    def test_no_level_sends_mute_key(self):
        tv = VolumeTV(media=False)
        self.assertEqual(make_api(tv).key({"key": "mute"}), "sent")
        self.assertEqual(tv.keys, [164])

    def test_mutes_and_remembers(self):
        for lvl in (1, 9):
            tv = VolumeTV(level=lvl)
            a = make_api(tv)
            self.assertIs(a.key({"key": "mute"}), True)
            self.assertEqual(a.muted_level, lvl)
            self.assertEqual(tv.sets(), [CMD + "--show --stream 3 --set 0"])
            self.assertEqual(tv.keys, [])

    def test_unmutes_to_remembered(self):
        tv = VolumeTV(level=7)
        a = make_api(tv)
        a.key({"key": "mute"})
        self.assertIs(a.key({"key": "mute"}), True)
        self.assertEqual(tv.sets()[-1], CMD + "--show --stream 3 --set 7")
        self.assertEqual(a.muted_level, 7)

    def test_unmutes_to_five_by_default(self):
        tv = VolumeTV(level=0)
        a = make_api(tv)
        self.assertIs(a.key({"key": "mute"}), True)
        self.assertEqual(tv.sets(), [CMD + "--show --stream 3 --set 5"])
        self.assertFalse(hasattr(a, "muted_level"))

    def test_unmute_fails(self):
        tv = VolumeTV(level=0, set_ok=False)
        self.assertIs(make_api(tv).key({"key": "mute"}), False)

    def test_mute_fails(self):
        tv = VolumeTV(level=4, set_ok=False)
        self.assertIs(make_api(tv).key({"key": "mute"}), False)

    def test_second_read_fails(self):
        tv = VolumeTV(gets=[(0, "volume is 5 in range [0..15]"), (1, "volume is 5"), (1, "volume is 5")])
        self.assertIs(make_api(tv).key({"key": "mute"}), False)
        self.assertEqual(tv.sets(), [])

    def test_second_read_has_no_level(self):
        tv = VolumeTV(gets=[(0, "volume is 5 in range [0..15]"), (0, "volume")])
        self.assertIs(make_api(tv).key({"key": "mute"}), False)
        self.assertEqual(tv.sets(), [])

    def test_second_read_short_form(self):
        tv = VolumeTV(gets=[(0, "volume is 5 in range [0..15]"), (0, "volume is 3")])
        a = make_api(tv)
        self.assertIs(a.key({"key": "mute"}), True)
        self.assertEqual(a.muted_level, 3)


class KeyOther(unittest.TestCase):
    def test_settings(self):
        tv = VolumeTV()
        self.assertIs(make_api(tv).key({"key": "settings"}), True)
        self.assertEqual(tv.sent, [("am start -a android.settings.SETTINGS", 10)])

    def test_settings_fails(self):
        adb = mock.MagicMock()
        adb.shell.return_value = (1, "")
        self.assertIs(make_api(adb).key({"key": "settings"}), False)

    def test_clear(self):
        tv = VolumeTV()
        self.assertIs(make_api(tv).key({"key": "clear"}), True)
        self.assertEqual(tv.sent, [("input keyevent 123 " + " ".join(["67"] * 60), 20)])

    def test_clear_fails(self):
        adb = mock.MagicMock()
        adb.shell.return_value = (1, "")
        self.assertIs(make_api(adb).key({"key": "clear"}), False)

    def test_plain_keys(self):
        for k, code in Api.KEYS.items():
            for tv_info in ({}, {"box": True}):
                tv = VolumeTV()
                a = make_api(tv, tv_info)
                self.assertEqual(a.key({"key": k}), "sent")
                self.assertEqual(tv.keys, [code])
                self.assertNotIn("cec_volume", a.tv)

    def test_plain_key_without_volume(self):
        tv = VolumeTV(media=False)
        make_api(tv).key({"key": "home"})
        self.assertEqual(tv.keys, [3])

    def test_unknown_key(self):
        with self.assertRaises(KeyError):
            make_api(VolumeTV()).key({"key": "nope"})


# ---------- text ----------
ALLOWED = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@._-%s")


class Text(unittest.TestCase):
    def run_text(self, a, rc=0):
        adb = mock.MagicMock()
        adb.shell.return_value = (rc, "")
        return make_api(adb).text(a), adb

    def test_sends_safe_text(self):
        got, adb = self.run_text({"text": "Hi there! a@b.c_d-e"})
        self.assertIs(got, True)
        adb.shell.assert_called_once_with("input text 'Hi%sthere%sa@b.c_d-e'")

    def test_failure(self):
        got, _ = self.run_text({"text": "x"}, rc=1)
        self.assertIs(got, False)

    def test_nothing_left(self):
        for a in ({}, {"text": "!!!"}, {"text": ""}):
            got, adb = self.run_text(a)
            self.assertIs(got, False)
            adb.shell.assert_not_called()

    def test_cut_at_200(self):
        _, adb = self.run_text({"text": "a" * 250})
        adb.shell.assert_called_once_with("input text '%s'" % ("a" * 200))

    def test_cut_before_filter(self):
        _, adb = self.run_text({"text": "!" * 200 + "b"})
        adb.shell.assert_not_called()

    def test_non_string(self):
        _, adb = self.run_text({"text": 12345})
        adb.shell.assert_called_once_with("input text '12345'")

    @FUZZ
    @given(st.text(max_size=300))
    def test_fuzz_only_safe_characters(self, s):
        got, adb = self.run_text({"text": s})
        want = "".join(c for c in s[:200] if c.isascii() and (c.isalnum() or c in " @._-")).replace(" ", "%s")
        if want:
            self.assertIs(got, True)
            cmd = adb.shell.call_args[0][0]
            self.assertEqual(cmd, "input text '%s'" % want)
            self.assertTrue(set(cmd[12:-1]) <= ALLOWED)
        else:
            self.assertIs(got, False)
            adb.shell.assert_not_called()


# ---------- remote info, volume answer, live ----------
class RemoteInfo(unittest.TestCase):
    def setUp(self):
        p1 = mock.patch.object(api_mod.prefs, "volume_answers", return_value={})
        p2 = mock.patch.object(api_mod.trace, "save")
        self.answers, self.save = p1.start(), p2.start()
        self.addCleanup(mock.patch.stopall)

    def info(self, rc=0, out="", tv=None):
        adb = mock.MagicMock()
        adb.shell.return_value = (rc, out)
        a = make_api(adb, {"box": True} if tv is None else tv)
        return a.remote_info({}), a, adb

    def test_not_a_box(self):
        got, a, adb = self.info(tv={})
        self.assertEqual(got, {"volume": "show"})
        a._adb.assert_not_called()
        self.answers.assert_not_called()

    def test_saved_answers(self):
        for ans, want in (("yes", "show"), ("no", "hide")):
            self.answers.return_value = {"1.2.3.4:5555": ans, "other": "yes" if ans == "no" else "no"}
            got, a, adb = self.info(out=TV_REPORT % "Y")
            self.assertEqual(got, {"volume": want})
            adb.shell.assert_not_called()

    def test_answer_for_other_tv_ignored(self):
        self.answers.return_value = {"other": "no"}
        got, _, _ = self.info(out=TV_REPORT % "Y")
        self.assertEqual(got, {"volume": "show"})

    def test_reads_cec_report(self):
        for out, cec, want in ((TV_REPORT % "Y", "yes", "show"), ("", "none", "hide"),
                               (TV_REPORT % "N", "unknown", "ask")):
            got, a, adb = self.info(out=out)
            self.assertEqual(got, {"volume": want})
            self.assertEqual(a.tv["cec"], cec)
            adb.shell.assert_called_once_with("dumpsys hdmi_control", timeout=15)
            self.save.assert_called_with("cec.txt", out)

    def test_report_failed(self):
        got, a, _ = self.info(rc=1, out=TV_REPORT % "Y")
        self.assertEqual(got, {"volume": "ask"})
        self.assertEqual(a.tv["cec"], "unknown")

    def test_report_failed_empty(self):
        got, a, _ = self.info(rc=1, out="")
        self.assertEqual((got, a.tv["cec"]), ({"volume": "ask"}, "unknown"))

    def test_cec_already_read(self):
        for cec, want in (("yes", "show"), ("none", "hide"), ("unknown", "ask"), ("other", "ask")):
            got, a, adb = self.info(out=TV_REPORT % "Y", tv={"box": True, "cec": cec})
            self.assertEqual(got, {"volume": want})
            adb.shell.assert_not_called()


class VolumeAnswer(unittest.TestCase):
    def test_answers(self):
        for a, ans, want in (({"changed": True}, "yes", "show"), ({"changed": 0}, "no", "hide"), ({}, "no", "hide")):
            with mock.patch.object(api_mod.prefs, "set_volume_answer") as setter:
                self.assertEqual(make_api().volume_answer(a), {"volume": want})
            setter.assert_called_once_with("1.2.3.4:5555", ans)


class Live(unittest.TestCase):
    def test_note(self):
        with mock.patch.object(api_mod.trace, "note") as note:
            self.assertIs(make_api().live_note({"text": "x" * 400}), True)
        note.assert_called_once_with("live view (window): " + "x" * 300)

    def test_note_without_text(self):
        with mock.patch.object(api_mod.trace, "note") as note:
            make_api().live_note({})
        note.assert_called_once_with("live view (window): ")

    def test_note_number(self):
        with mock.patch.object(api_mod.trace, "note") as note:
            make_api().live_note({"text": 42})
        note.assert_called_once_with("live view (window): 42")

    def test_stop(self):
        with mock.patch.object(api_mod, "LIVE") as live:
            self.assertIs(make_api().live_stop({}), True)
        live.stop.assert_called_once_with()


class Screen(unittest.TestCase):
    def test_png(self):
        adb = mock.MagicMock()
        adb.screencap.return_value = b"\x89PNGab"
        self.assertEqual(make_api(adb).screen({}), "data:image/png;base64,iVBOR2Fi")

    def test_none(self):
        for png in (None, b""):
            adb = mock.MagicMock()
            adb.screencap.return_value = png
            self.assertEqual(make_api(adb).screen({}), "")


# ---------- install apps ----------
class Installs(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.f = {}
        for n in ("a.apk", "B.APK", "c.txt", "d.Apk"):
            self.f[n] = os.path.join(self.dir, n)
            open(self.f[n], "wb").close()
        self.missing = os.path.join(self.dir, "gone.apk")
        os.mkdir(os.path.join(self.dir, "folder.apk"))

    def test_queue_filters_and_records(self):
        a = make_api()
        paths = [self.f["a.apk"], self.f["B.APK"], self.f["c.txt"], self.missing, os.path.join(self.dir, "folder.apk")]
        self.assertEqual(a.queue_apks(paths), 2)
        self.assertEqual(a.installs, [
            {"name": "a.apk", "path": self.f["a.apk"], "status": "waiting", "detail": ""},
            {"name": "B.APK", "path": self.f["B.APK"], "status": "waiting", "detail": ""}])
        self.assertEqual([n for n, _ in a.jobs.started], ["install-apps"])

    def test_queue_keeps_earlier_rows(self):
        a = make_api()
        a.installs.append({"name": "old"})
        a.queue_apks([self.f["d.Apk"]])
        self.assertEqual([r["name"] for r in a.installs], ["old", "d.Apk"])

    def test_queue_nothing(self):
        a = make_api()
        self.assertEqual(a.queue_apks([self.f["c.txt"], self.missing]), 0)
        self.assertEqual((a.installs, a.jobs.started), ([], []))

    def test_queue_run_sets_each_status(self):
        a = make_api()
        seen = []

        def fake_install(arg):
            seen.append((arg, [r["status"] for r in a.installs]))
            name = os.path.basename(arg["path"])
            if name == "a.apk":
                return {"ok": True, "detail": "ignored"}
            if name == "B.APK":
                return {"ok": False, "detail": "Not Made For This TV"}
            raise RuntimeError("ADB Is Not Installed")
        a.install_apk = fake_install
        a.queue_apks([self.f["a.apk"], self.f["B.APK"], self.f["d.Apk"]])
        job = a.jobs.run()
        self.assertIsNone(job.result)
        self.assertEqual(seen, [({"path": self.f["a.apk"]}, ["working", "waiting", "waiting"]),
                                ({"path": self.f["B.APK"]}, ["on", "working", "waiting"]),
                                ({"path": self.f["d.Apk"]}, ["on", "failed", "working"])])
        self.assertEqual(a.install_list({}), [
            {"name": "a.apk", "status": "on", "detail": "Installed"},
            {"name": "B.APK", "status": "failed", "detail": "Not Made For This TV"},
            {"name": "d.Apk", "status": "failed", "detail": "ADB Is Not Installed"}])

    def test_install_list_only_shown_fields(self):
        a = make_api()
        a.installs = [{"name": "n", "path": "p", "status": "s", "detail": "d", "x": 1}]
        self.assertEqual(a.install_list({}), [{"name": "n", "status": "s", "detail": "d"}])

    def test_clear_keeps_unfinished(self):
        a = make_api()
        rows = a.installs
        rows.extend({"name": s, "status": s} for s in ("waiting", "on", "working", "failed"))
        self.assertIs(a.clear_installs({}), True)
        self.assertIs(a.installs, rows)
        self.assertEqual([r["name"] for r in rows], ["waiting", "working"])

    def test_install_apk(self):
        adb = mock.MagicMock()
        adb.install.return_value = (True, "Success")
        self.assertEqual(make_api(adb).install_apk({"path": self.f["a.apk"]}), {"ok": True, "detail": ""})
        adb.install.assert_called_once_with(self.f["a.apk"])

    def test_install_apk_uppercase(self):
        adb = mock.MagicMock()
        adb.install.return_value = (True, "")
        self.assertTrue(make_api(adb).install_apk({"path": self.f["B.APK"]})["ok"])

    def test_install_apk_incompatible(self):
        for out in ("Failure [INSTALL_FAILED_INCOMPATIBLE]", "INSTALL_FAILED_NO_MATCHING_ABIS: x"):
            adb = mock.MagicMock()
            adb.install.return_value = (False, out)
            self.assertEqual(make_api(adb).install_apk({"path": self.f["a.apk"]}),
                             {"ok": False, "detail": "Not Made For This TV"})

    def test_install_apk_other_failure_keeps_tail(self):
        adb = mock.MagicMock()
        out = "x" * 20 + "".join(chr(65 + i % 26) for i in range(80))
        adb.install.return_value = (False, out)
        self.assertEqual(make_api(adb).install_apk({"path": self.f["a.apk"]}), {"ok": False, "detail": out[-80:]})

    def test_install_apk_short_failure(self):
        adb = mock.MagicMock()
        adb.install.return_value = (False, "incompatible no_matching_abis")
        self.assertEqual(make_api(adb).install_apk({"path": self.f["a.apk"]})["detail"],
                         "incompatible no_matching_abis")

    def test_install_apk_refuses(self):
        for a in ({}, {"path": self.f["c.txt"]}, {"path": self.missing}, {"path": os.path.join(self.dir, "folder.apk")}):
            api = make_api()
            with self.assertRaises(ValueError) as e:
                api.install_apk(a)
            self.assertEqual(str(e.exception), "Not An APK File")
            api._adb.assert_not_called()


class PickApks(unittest.TestCase):
    def pick(self, module, chosen=("x.apk",)):
        win = mock.MagicMock()
        win.create_file_dialog.return_value = chosen
        module.windows = [win, mock.MagicMock()]
        a = make_api()
        a.queue_apks = mock.MagicMock(return_value=3)
        with mock.patch.dict(sys.modules, {"webview": module}):
            got = a.pick_apks({})
        return got, win, a

    def test_new_dialog_name(self):
        mod = types.SimpleNamespace(FileDialog=types.SimpleNamespace(OPEN="open-new"), OPEN_DIALOG="open-old")
        got, win, a = self.pick(mod, chosen=("a.apk", "b.apk"))
        self.assertEqual(got, 3)
        win.create_file_dialog.assert_called_once_with("open-new", allow_multiple=True,
                                                       file_types=("APK Files (*.apk)",))
        a.queue_apks.assert_called_once_with(["a.apk", "b.apk"])
        self.assertIsInstance(a.queue_apks.call_args[0][0], list)

    def test_old_dialog_name(self):
        for mod in (types.SimpleNamespace(OPEN_DIALOG="open-old"),
                    types.SimpleNamespace(FileDialog=types.SimpleNamespace(), OPEN_DIALOG="open-old"),
                    types.SimpleNamespace(FileDialog=types.SimpleNamespace(OPEN=None), OPEN_DIALOG="open-old")):
            _, win, _ = self.pick(mod)
            self.assertEqual(win.create_file_dialog.call_args[0], ("open-old",))

    def test_cancelled(self):
        mod = types.SimpleNamespace(OPEN_DIALOG="o")
        _, _, a = self.pick(mod, chosen=None)
        a.queue_apks.assert_called_once_with([])


# ---------- devices, settings, profiles ----------
class Devices(unittest.TestCase):
    def test_devices(self):
        with mock.patch.object(api_mod.prefs, "devices", return_value=["d"]):
            self.assertEqual(make_api().devices({}), ["d"])

    def test_forget(self):
        for a, serial in (({"serial": "s1"}, "s1"), ({}, "")):
            with mock.patch.object(api_mod.prefs, "forget_device") as forget, \
                    mock.patch.object(api_mod.prefs, "devices", return_value=["left"]):
                self.assertEqual(make_api().forget(a), ["left"])
            forget.assert_called_once_with(serial)


class CheckAgain(unittest.TestCase):
    def setUp(self):
        self.adb = mock.MagicMock()
        self.adb.connect.return_value = True
        self.adb.packages.return_value = ["a.b", "c.d"]
        patches = {"Record": mock.patch.object(api_mod.engine, "Record"),
                   "came_back": mock.patch.object(api_mod.engine, "came_back"),
                   "clean": mock.patch.object(api_mod.engine, "clean"),
                   "sub": mock.patch.object(api_mod.paths, "sub", return_value="REC"),
                   "status": mock.patch.object(api_mod.prefs, "set_device_status")}
        self.m = {k: p.start() for k, p in patches.items()}
        self.addCleanup(mock.patch.stopall)

    def check(self, a, target="1.2.3.4:5555"):
        api = make_api(self.adb, target=target)
        self.assertIs(api.check_again(a), True)
        self.assertEqual([n for n, _ in api.jobs.started], ["check"])
        return api, api.jobs.run()

    def test_nothing_came_back(self):
        self.m["came_back"].return_value = []
        api, job = self.check({"serial": "9.9.9.9:5555"})
        self.assertEqual(job.result, {"came_back": 0, "fixed": 0})
        api._adb.assert_called_once_with("9.9.9.9:5555")
        self.adb.connect.assert_called_once_with("9.9.9.9:5555")
        self.m["sub"].assert_called_once_with("records")
        self.m["Record"].assert_called_once_with("REC", "9.9.9.9:5555")
        self.adb.packages.assert_called_once_with("-e")
        self.m["came_back"].assert_called_once_with(self.m["Record"].return_value, {"a.b", "c.d"})
        self.m["clean"].assert_not_called()
        self.m["status"].assert_called_once_with("9.9.9.9:5555", "All Still Off")

    def test_some_came_back(self):
        self.m["came_back"].return_value = ["a.b", "c.d", "e.f"]

        def clean(adb, back, rec, cb):
            cb("a.b", "off", "d1")
            return {"a.b": ("off", ""), "c.d": ("failed", ""), "e.f": ("off", "x")}
        self.m["clean"].side_effect = clean
        api, job = self.check({}, target="5.5.5.5:5555")
        self.assertEqual(job.result, {"came_back": 3, "fixed": 2})
        api._adb.assert_called_once_with("5.5.5.5:5555")
        args = self.m["clean"].call_args[0]
        self.assertEqual(args[:3], (self.adb, ["a.b", "c.d", "e.f"], self.m["Record"].return_value))
        self.assertEqual(job.items, {"a.b": {"status": "off", "detail": "d1"}})
        self.m["status"].assert_called_once_with("5.5.5.5:5555", "3 Came Back · Turned Off Again")

    def test_no_packages_answer(self):
        self.adb.packages.return_value = None
        self.m["came_back"].return_value = []
        self.check({"serial": ""})
        self.m["came_back"].assert_called_once_with(self.m["Record"].return_value, set())
        self.adb.connect.assert_called_once_with("1.2.3.4:5555")

    def test_not_reachable(self):
        self.adb.connect.return_value = False
        api = make_api(self.adb)
        api.check_again({})
        with self.assertRaises(RuntimeError) as e:
            api.jobs.run()
        self.assertEqual(str(e.exception), "TV Not Reachable")
        self.m["Record"].assert_not_called()


class Settings(unittest.TestCase):
    def setUp(self):
        self.set = mock.patch.object(api_mod.prefs, "set_settings", return_value={"saved": 1}).start()
        self.apply = mock.patch.object(api_mod.schedule, "apply", return_value="").start()
        self.addCleanup(mock.patch.stopall)

    def test_plain_change(self):
        self.assertEqual(make_api().settings({"changes": {"theme": "dark"}}), {"saved": 1})
        self.set.assert_called_once_with({"theme": "dark"})
        self.apply.assert_not_called()

    def test_no_changes(self):
        self.assertEqual(make_api().settings({}), {"saved": 1})
        self.set.assert_called_once_with({})

    def test_schedule_keys_apply(self):
        for k in ("weekly_check", "check_day", "check_time"):
            self.apply.reset_mock()
            make_api().settings({"changes": {k: 1}})
            self.apply.assert_called_once_with({"saved": 1})

    def test_windows_refusal(self):
        self.apply.return_value = "Access Denied"
        with mock.patch.object(api_mod, "sys", types.SimpleNamespace(platform="win32")):
            with self.assertRaises(RuntimeError) as e:
                make_api().settings({"changes": {"check_day": "Mon"}})
        self.assertEqual(str(e.exception), "Saved, But Windows Did Not Take The Weekly Check: Access Denied")

    def test_refusal_ignored_elsewhere(self):
        self.apply.return_value = "no schtasks"
        with mock.patch.object(api_mod, "sys", types.SimpleNamespace(platform="linux")):
            self.assertEqual(make_api().settings({"changes": {"check_day": "Mon"}}), {"saved": 1})

    def test_no_refusal_on_windows(self):
        with mock.patch.object(api_mod, "sys", types.SimpleNamespace(platform="win32")):
            self.assertEqual(make_api().settings({"changes": {"check_time": "10:00"}}), {"saved": 1})


class WeeklyNow(unittest.TestCase):
    def test_runs_check_all(self):
        a = make_api()
        self.assertIs(a.weekly_now({}), True)
        self.assertEqual(a.jobs.started[0][0], "weekly")

        def check_all(cb):
            cb("1.1.1.1:5555", "All Still Off")
            return "res"
        with mock.patch.object(api_mod.schedule, "check_all", side_effect=check_all):
            job = a.jobs.run()
        self.assertEqual(job.result, "res")
        self.assertEqual(job.items, {"1.1.1.1:5555": {"status": "done", "detail": "All Still Off"}})


class SaveProfile(unittest.TestCase):
    def test_saves(self):
        with mock.patch.object(api_mod.prefs, "save_profile", return_value={"p": 1}) as save:
            self.assertEqual(make_api().save_profile({"name": "  Living Room  ", "options": {"ads": True}}), {"p": 1})
        save.assert_called_once_with("Living Room", {"ads": True})

    def test_default_options_and_cut(self):
        with mock.patch.object(api_mod.prefs, "save_profile") as save:
            make_api().save_profile({"name": "n" * 50})
        save.assert_called_once_with("n" * 40, {})

    def test_strip_before_cut(self):
        with mock.patch.object(api_mod.prefs, "save_profile") as save:
            make_api().save_profile({"name": " " * 5 + "n" * 40 + " "})
        save.assert_called_once_with("n" * 40, {})

    def test_needs_name(self):
        for a in ({}, {"name": "   "}, {"name": ""}):
            with mock.patch.object(api_mod.prefs, "save_profile") as save:
                with self.assertRaises(ValueError) as e:
                    make_api().save_profile(a)
            self.assertEqual(str(e.exception), "Name The Profile")
            save.assert_not_called()

    @FUZZ
    @given(st.one_of(st.text(max_size=80), st.integers()))
    def test_fuzz_names(self, name):
        want = str(name).strip()[:40]
        with mock.patch.object(api_mod.prefs, "save_profile", return_value="ok") as save:
            if not want:
                with self.assertRaises(ValueError):
                    make_api().save_profile({"name": name})
                save.assert_not_called()
            else:
                self.assertEqual(make_api().save_profile({"name": name}), "ok")
                save.assert_called_once_with(want, {})
                self.assertLessEqual(len(save.call_args[0][0]), 40)


class UpdateCheck(unittest.TestCase):
    def check(self, body=None, error=None):
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = (body or "{}").encode()
        with mock.patch.object(api_mod.urllib.request, "urlopen", return_value=resp, side_effect=error) as op:
            got = make_api().update_check({})
        return got, op

    def test_request(self):
        _, op = self.check('{"tag_name": "v1.0"}')
        req = op.call_args[0][0]
        self.assertIsInstance(req, urllib.request.Request)
        self.assertEqual(req.full_url, REPO_API)
        self.assertEqual(req.headers, {"User-agent": "CleanYourTVBetter"})
        self.assertEqual(op.call_args[1], {"timeout": 15})

    def test_offline(self):
        for err in (OSError("offline"), ValueError("bad")):
            got, _ = self.check(error=err)
            self.assertEqual(got, {"current": APP_VERSION, "latest": APP_VERSION})

    def test_bad_json(self):
        got, _ = self.check("not json")
        self.assertEqual(got, {"current": APP_VERSION, "latest": APP_VERSION})

    def test_latest_with_exe(self):
        body = ('{"tag_name": "vv9.8.7", "assets": [{"name": "notes.txt", "browser_download_url": "u0"}, '
                '{"name": "Setup.EXE", "browser_download_url": "u1"}, {"name": "b.exe", "browser_download_url": "u2"}]}')
        got, _ = self.check(body)
        self.assertEqual(got, {"current": APP_VERSION, "latest": "9.8.7", "url": "u1"})

    def test_no_tag_no_assets(self):
        got, _ = self.check("{}")
        self.assertEqual(got, {"current": APP_VERSION, "latest": APP_VERSION.lstrip("v"), "url": ""})

    def test_only_leading_v_dropped(self):
        got, _ = self.check('{"tag_name": "Xv2.0v"}')
        self.assertEqual(got["latest"], "Xv2.0v")

    def test_numeric_tag(self):
        got, _ = self.check('{"tag_name": 2, "assets": [{"name": "a.zip", "browser_download_url": "z"}]}')
        self.assertEqual(got, {"current": APP_VERSION, "latest": "2", "url": ""})


class Licenses(unittest.TestCase):
    def test_lists_sorted(self):
        d = tempfile.mkdtemp()
        for n in ("b.txt", "a.txt", "C.txt"):
            open(os.path.join(d, n), "w").close()
        with mock.patch.object(api_mod.paths, "resource", return_value=d) as res:
            self.assertEqual(make_api().licenses({}), ["C.txt", "a.txt", "b.txt"])
        res.assert_called_once_with("licenses")

    def test_missing(self):
        with mock.patch.object(api_mod.paths, "resource", return_value=os.path.join(tempfile.mkdtemp(), "no")):
            self.assertEqual(make_api().licenses({}), [])

    def test_open(self):
        d = tempfile.mkdtemp()
        a = make_api()
        a._open = mock.MagicMock(return_value="opened")
        with mock.patch.object(api_mod.paths, "resource", return_value=d) as res:
            self.assertEqual(a.open_licenses({}), "opened")
        res.assert_called_once_with("licenses")
        a._open.assert_called_once_with(d)

    def test_open_missing(self):
        a = make_api()
        a._open = mock.MagicMock()
        with mock.patch.object(api_mod.paths, "resource", return_value=os.path.join(tempfile.mkdtemp(), "no")):
            with self.assertRaises(FileNotFoundError) as e:
                a.open_licenses({})
        self.assertEqual(str(e.exception), "License Files Not Found")
        a._open.assert_not_called()


# ---------- links, files, TV power ----------
class Links(unittest.TestCase):
    def test_open_on_windows(self):
        fake_os = mock.MagicMock()
        fake_os.name = "nt"
        with mock.patch.object(api_mod, "os", fake_os), mock.patch("webbrowser.open") as web:
            self.assertIs(make_api()._open("C:\\x"), True)
        fake_os.startfile.assert_called_once_with("C:\\x")
        web.assert_not_called()

    def test_open_elsewhere(self):
        fake_os = mock.MagicMock()
        fake_os.name = "posix"
        with mock.patch.object(api_mod, "os", fake_os), mock.patch("webbrowser.open") as web:
            self.assertIs(make_api()._open("https://x"), True)
        web.assert_called_once_with("https://x")
        fake_os.startfile.assert_not_called()

    def test_open_repo(self):
        a = make_api()
        a._open = mock.MagicMock(return_value="r")
        self.assertEqual(a.open_repo({}), "r")
        a._open.assert_called_once_with(REPO_URL)

    def test_open_release_link(self):
        a = make_api()
        a._open = mock.MagicMock(return_value="r")
        url = REPO_URL + "/releases/tag/v1"
        self.assertEqual(a.open_url({"url": url}), "r")
        a._open.assert_called_once_with(url)

    def test_refuses_other_links(self):
        for a in ({}, {"url": REPO_URL}, {"url": REPO_URL + "/releases"}, {"url": REPO_URL + "/issues/1"},
                  {"url": "https://evil.example/" + REPO_URL + "/releases/"}, {"url": None}):
            api = make_api()
            api._open = mock.MagicMock()
            with self.assertRaises(ValueError) as e:
                api.open_url(a)
            self.assertEqual(str(e.exception), "Only This App's Own Release Links Open")
            api._open.assert_not_called()

    @FUZZ
    @given(st.one_of(st.text(max_size=60), st.text(max_size=30).map(lambda s: REPO_URL + "/releases/" + s),
                     st.text(max_size=30).map(lambda s: REPO_URL + s)))
    def test_fuzz_only_release_links(self, url):
        api = make_api()
        api._open = mock.MagicMock(return_value=True)
        if url.startswith(REPO_URL + "/releases/"):
            self.assertIs(api.open_url({"url": url}), True)
            api._open.assert_called_once_with(url)
        else:
            with self.assertRaises(ValueError):
                api.open_url({"url": url})
            api._open.assert_not_called()

    def test_reboot(self):
        adb = mock.MagicMock()
        self.assertIs(make_api(adb).reboot({}), True)
        adb.run.assert_called_once_with("reboot", timeout=15)


class SaveLog(unittest.TestCase):
    def save(self, state):
        d = tempfile.mkdtemp()
        a = make_api()
        a.jobs = FakeJobs(state)
        a._open = mock.MagicMock()
        fake_time = mock.MagicMock()
        fake_time.strftime.return_value = "clean-1.txt"
        with mock.patch.object(api_mod.paths, "sub", return_value=d) as sub, \
                mock.patch.object(api_mod, "time", fake_time):
            path = a.save_log({})
        sub.assert_called_once_with("logs")
        fake_time.strftime.assert_called_once_with("clean-%Y%m%d-%H%M%S.txt")
        self.assertEqual(path, os.path.join(d, "clean-1.txt"))
        a._open.assert_called_once_with(d)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_items_and_log(self):
        state = {"items": {"a.b": {"status": "off", "detail": "Done"}, "c.d": {"status": "kept", "detail": ""}},
                 "log": ["line 1", "line 2"]}
        self.assertEqual(self.save(state), "a.b: off Done\nc.d: kept\nline 1\nline 2\n")

    def test_idle(self):
        self.assertEqual(self.save({"status": "idle"}), "\n")

    def test_empty_values(self):
        self.assertEqual(self.save({"items": None, "log": None}), "\n")

    def test_writes_utf8(self):
        with mock.patch.object(api_mod, "open", create=True, side_effect=open) as op:
            text = self.save({"log": ["3 Came Back · Turned Off Again"]})
        self.assertEqual(text, "3 Came Back · Turned Off Again\n")
        self.assertEqual(op.call_args[1], {"encoding": "utf-8"})
        self.assertEqual(op.call_args[0][1], "w")


if __name__ == "__main__":
    unittest.main()
