"""Settings, devices, volume answers and profiles, each in its own temp data folder."""
import builtins
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from hypothesis import given, settings, strategies as st

from app.cytb import prefs

JSON = st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=8),
                    lambda c: st.lists(c, max_size=4) | st.dictionaries(st.text(max_size=6), c, max_size=4),
                    max_leaves=12)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        p = mock.patch.object(prefs.paths, "data_dir", return_value=self.dir)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(shutil.rmtree, self.dir, True)

    def path(self, name):
        return os.path.join(self.dir, name)

    def write(self, name, text):
        with open(self.path(name), "wb") as f:
            f.write(text.encode("utf-8") if isinstance(text, str) else text)

    def read(self, name):
        with open(self.path(name), encoding="utf-8") as f:
            return json.load(f)

    def opened(self):
        """Records every open() the prefs module makes."""
        calls = []
        real = builtins.open

        def spy(*a, **kw):
            calls.append((a, kw))
            return real(*a, **kw)

        p = mock.patch("app.cytb.prefs.open", side_effect=spy, create=True)
        p.start()
        self.addCleanup(p.stop)
        return calls


class File(Base):
    def test_file_in_data_dir(self):
        self.assertEqual(prefs._file("x.json"), os.path.join(self.dir, "x.json"))


class Load(Base):
    def test_missing_gives_default(self):
        d = {"d": 1}
        self.assertIs(prefs.load("nope.json", d), d)

    def test_reads_saved_json(self):
        self.write("a.json", '{"k": "v"}')
        self.assertEqual(prefs.load("a.json", {}), {"k": "v"})

    def test_reads_utf8(self):
        self.write("a.json", '{"k": "Télé ✓"}')
        self.assertEqual(prefs.load("a.json", {}), {"k": "Télé ✓"})

    def test_opens_as_utf8(self):
        self.write("a.json", "{}")
        calls = self.opened()
        prefs.load("a.json", {})
        self.assertEqual(calls[0][1].get("encoding"), "utf-8")
        self.assertEqual(calls[0][0][0], self.path("a.json"))

    def test_wrong_type_gives_default(self):
        self.write("a.json", "[1, 2]")
        d = {}
        self.assertIs(prefs.load("a.json", d), d)
        self.write("b.json", '{"a": 1}')
        self.assertEqual(prefs.load("b.json", []), [])

    def test_bad_json_gives_default(self):
        self.write("a.json", "{bad")
        self.assertEqual(prefs.load("a.json", {"z": 0}), {"z": 0})

    def test_bad_bytes_give_default(self):
        self.write("a.json", b"\xff\xfe{")
        self.assertEqual(prefs.load("a.json", []), [])

    def test_folder_in_the_way_gives_default(self):
        os.mkdir(self.path("a.json"))
        self.assertEqual(prefs.load("a.json", {}), {})

    def test_fuzz_any_bytes_never_raise(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.binary(max_size=40))
        def check(data):
            self.write("f.json", data)
            for default in ({}, []):
                got = prefs.load("f.json", default)
                self.assertIsInstance(got, type(default))
        check()


class Save(Base):
    def test_writes_sorted_indented_json(self):
        prefs.save("a.json", {"b": 1, "a": [1, 2]})
        with open(self.path("a.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), json.dumps({"b": 1, "a": [1, 2]}, indent=1, sort_keys=True))

    def test_goes_through_temp_file(self):
        calls = self.opened()
        with mock.patch.object(prefs.os, "replace", wraps=os.replace) as rep:
            prefs.save("a.json", {"x": "é"})
        (args, kw), = calls
        self.assertEqual(args[0], self.path("a.json") + ".tmp")
        self.assertEqual(args[1], "w")
        self.assertEqual(kw.get("encoding"), "utf-8")
        rep.assert_called_once_with(self.path("a.json") + ".tmp", self.path("a.json"))
        self.assertEqual(sorted(os.listdir(self.dir)), ["a.json"])
        self.assertEqual(self.read("a.json"), {"x": "é"})

    def test_replaces_old_file(self):
        prefs.save("a.json", {"v": 1})
        prefs.save("a.json", {"v": 2})
        self.assertEqual(self.read("a.json"), {"v": 2})

    def test_fuzz_round_trip(self):
        @settings(derandomize=True, deadline=None, max_examples=150)
        @given(st.dictionaries(st.text(max_size=8), JSON, max_size=5))
        def check(data):
            prefs.save("r.json", data)
            self.assertEqual(prefs.load("r.json", {}), data)
        check()


class Settings(Base):
    def test_defaults_when_nothing_saved(self):
        s = prefs.settings()
        self.assertEqual(s, prefs.DEFAULTS)
        self.assertIsNot(s, prefs.DEFAULTS)
        self.assertIsNot(s["options"], prefs.DEFAULTS["options"])

    def test_reads_settings_json(self):
        self.write("settings.json", '{"notify": false, "extra": 1}')
        s = prefs.settings()
        self.assertIs(s["notify"], False)
        self.assertEqual(s["extra"], 1)
        self.assertEqual(s["check_day"], "Sunday")

    def test_options_merge_with_defaults(self):
        self.write("settings.json", '{"options": {"ads": false, "new": 3}}')
        o = prefs.settings()["options"]
        self.assertIs(o["ads"], False)
        self.assertEqual(o["new"], 3)
        self.assertEqual(o["launcher"], "cleanyourtv")
        self.assertIs(prefs.DEFAULTS["options"]["ads"], True)

    def test_options_not_an_object_gives_defaults(self):
        for bad in ("null", "5", '"x"', "[1, 2]", "true"):
            self.write("settings.json", '{"options": %s, "notify": false}' % bad)
            s = prefs.settings()
            self.assertEqual(s["options"], prefs.DEFAULTS["options"], bad)
            self.assertIs(s["notify"], False)

    def test_set_settings_with_bad_options_still_reads_back(self):
        prefs.set_settings({"options": None})
        self.assertEqual(prefs.settings()["options"], prefs.DEFAULTS["options"])

    def test_fuzz_options_value_never_crashes(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=5),
                            lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=5), c, max_size=3),
                            max_leaves=8))
        def check(value):
            self.write("settings.json", json.dumps({"options": value}))
            o = prefs.settings()["options"]
            self.assertIsInstance(o, dict)
            for k in prefs.DEFAULTS["options"]:
                self.assertIn(k, o)
        check()

    def test_set_settings_keeps_known_keys_only(self):
        s = prefs.set_settings({"notify": False, "bogus": 1, "check_time": "21:00"})
        self.assertIs(s["notify"], False)
        self.assertNotIn("bogus", s)
        self.assertEqual(s["check_time"], "21:00")
        saved = self.read("settings.json")
        self.assertEqual(saved, s)
        self.assertEqual(prefs.settings(), s)

    def test_set_settings_none_saves_defaults(self):
        s = prefs.set_settings(None)
        self.assertEqual(s, prefs.DEFAULTS)
        self.assertEqual(self.read("settings.json"), prefs.DEFAULTS)

    def test_set_settings_builds_on_saved(self):
        prefs.set_settings({"notify": False})
        s = prefs.set_settings({"ai_helper": "none"})
        self.assertIs(s["notify"], False)
        self.assertEqual(s["ai_helper"], "none")

    def test_fuzz_set_settings(self):
        @settings(derandomize=True, deadline=None, max_examples=100)
        @given(st.dictionaries(st.text(max_size=12), JSON, max_size=6))
        def check(changes):
            s = prefs.set_settings(changes)
            self.assertEqual(set(s), set(prefs.DEFAULTS))
            for k, v in changes.items():
                if k in prefs.DEFAULTS:
                    self.assertEqual(s[k], v)
        check()


class Devices(Base):
    def test_none_saved(self):
        self.assertEqual(prefs.devices(), [])

    def test_wrong_type_is_empty(self):
        self.write("devices.json", "{}")
        self.assertEqual(prefs.devices(), [])

    def test_remember_puts_newest_first(self):
        with mock.patch("time.strftime", return_value="2026-01-02") as tm:
            prefs.remember_device("s1", "B1", "M1", "1.1.1.1")
            devs = prefs.remember_device("s2", "B2", "M2", "2.2.2.2")
        tm.assert_called_with("%Y-%m-%d")
        self.assertEqual(devs, [
            {"serial": "s2", "brand": "B2", "model": "M2", "ip": "2.2.2.2", "cleaned": "2026-01-02",
             "status": "All Still Off"},
            {"serial": "s1", "brand": "B1", "model": "M1", "ip": "1.1.1.1", "cleaned": "2026-01-02",
             "status": "All Still Off"}])
        self.assertEqual(self.read("devices.json"), devs)
        self.assertEqual(prefs.devices(), devs)

    def test_remember_again_replaces(self):
        prefs.remember_device("s1", "B", "M", "1")
        prefs.remember_device("s2", "B", "M", "2")
        devs = prefs.remember_device("s1", "B", "M", "3")
        self.assertEqual([(d["serial"], d["ip"]) for d in devs], [("s1", "3"), ("s2", "2")])

    def test_remember_dates_today(self):
        import time
        d = prefs.remember_device("s", "b", "m", "i")[0]
        self.assertEqual(d["cleaned"], time.strftime("%Y-%m-%d"))

    def test_remember_skips_entries_without_serial(self):
        self.write("devices.json", '[{"x": 1}]')
        devs = prefs.remember_device("s", "b", "m", "i")
        self.assertEqual(devs[1], {"x": 1})

    def test_set_status(self):
        prefs.remember_device("s1", "B", "M", "1")
        prefs.remember_device("s2", "B", "M", "2")
        prefs.set_device_status("s1", "Not Reachable")
        self.assertEqual({d["serial"]: d["status"] for d in self.read("devices.json")},
                         {"s1": "Not Reachable", "s2": "All Still Off"})

    def test_set_status_unknown_serial_changes_nothing(self):
        self.write("devices.json", '[{"x": 1}]')
        prefs.set_device_status("s9", "Gone")
        self.assertEqual(self.read("devices.json"), [{"x": 1}])

    def test_forget(self):
        prefs.remember_device("s1", "B", "M", "1")
        prefs.remember_device("s2", "B", "M", "2")
        prefs.set_volume_answer("s1", "yes")
        prefs.set_volume_answer("s2", "no")
        prefs.forget_device("s1")
        self.assertEqual([d["serial"] for d in self.read("devices.json")], ["s2"])
        self.assertEqual(self.read("volume.json"), {"s2": "no"})

    def test_forget_without_answer_leaves_volume_alone(self):
        prefs.remember_device("s1", "B", "M", "1")
        prefs.forget_device("s1")
        self.assertEqual(self.read("devices.json"), [])
        self.assertFalse(os.path.exists(self.path("volume.json")))

    def test_forget_keeps_other_answers_untouched(self):
        self.write("volume.json", '{"s2":"no"}')
        prefs.forget_device("s1")
        with open(self.path("volume.json"), encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"s2":"no"}')

    def test_forget_with_null_answer_still_removes_device(self):
        self.write("volume.json", '{"s1": null}')
        prefs.forget_device("s1")
        self.assertEqual(self.read("volume.json"), {"s1": None})


class Volume(Base):
    def test_none_saved(self):
        self.assertEqual(prefs.volume_answers(), {})

    def test_wrong_type(self):
        self.write("volume.json", "[]")
        self.assertEqual(prefs.volume_answers(), {})

    def test_set_and_read(self):
        prefs.set_volume_answer("a", "yes")
        prefs.set_volume_answer("b", "no")
        prefs.set_volume_answer("a", "no")
        self.assertEqual(prefs.volume_answers(), {"a": "no", "b": "no"})
        self.assertEqual(self.read("volume.json"), {"a": "no", "b": "no"})


class Profiles(Base):
    def test_none_saved(self):
        self.assertEqual(prefs.profiles(), {})

    def test_wrong_type(self):
        self.write("profiles.json", "[1]")
        self.assertEqual(prefs.profiles(), {})

    def test_save_profile(self):
        prefs.save_profile("p1", {"ads": False})
        p = prefs.save_profile("p2", {"ads": True})
        self.assertEqual(p, {"p1": {"ads": False}, "p2": {"ads": True}})
        self.assertEqual(self.read("profiles.json"), p)
        self.assertEqual(prefs.profiles(), p)


if __name__ == "__main__":
    unittest.main()
