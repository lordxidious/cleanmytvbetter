import tempfile
import unittest

from app.cytb.adb import Adb
from app.cytb import engine
from tests.fake_tv import FakeTV


class CleanRestore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_clean_reports_each_and_saves_record_first(self):
        tv = FakeTV(["a.b.c", "d.e.f", "g.h.i", "x.y.z"], disabled=["g.h.i"], refuse=["d.e.f"])
        adb = Adb("adb", "1.2.3.4:5555", runner=tv.runner)
        rec = engine.Record(self.dir, "1.2.3.4:5555")
        seen = []
        res = engine.clean(adb, ["a.b.c", "d.e.f", "g.h.i", "n.o.p"], rec, lambda p, s, d: seen.append((p, s)))
        self.assertEqual(res["a.b.c"][0], "off")
        self.assertEqual(res["d.e.f"], ("failed", "Not Allowed By TV"))
        self.assertEqual(res["g.h.i"], ("off", "Already Off"))
        self.assertEqual(res["n.o.p"][0], "missing")
        self.assertEqual(rec.states, {"a.b.c": "enabled", "d.e.f": "enabled", "g.h.i": "disabled"})
        self.assertEqual(engine.Record(self.dir, "1.2.3.4:5555").states, rec.states)

    def test_reenabled_by_tv_reported_failed(self):
        tv = FakeTV(["a.b.c"], reenable=["a.b.c"])
        adb = Adb("adb", runner=tv.runner)
        res = engine.clean(adb, ["a.b.c"], engine.Record(self.dir, "t"))
        self.assertEqual(res["a.b.c"], ("failed", "Turned Back On By The TV"))

    def test_first_record_wins(self):
        tv = FakeTV(["a.b.c"])
        adb = Adb("adb", runner=tv.runner)
        engine.clean(adb, ["a.b.c"], engine.Record(self.dir, "t"))
        rec2 = engine.Record(self.dir, "t")
        engine.clean(adb, ["a.b.c"], rec2)
        self.assertEqual(engine.Record(self.dir, "t").states["a.b.c"], "enabled")

    def test_restore_puts_back_only_what_was_on(self):
        tv = FakeTV(["a.b.c", "g.h.i"], disabled=["g.h.i"])
        adb = Adb("adb", runner=tv.runner)
        rec = engine.Record(self.dir, "t")
        engine.clean(adb, ["a.b.c", "g.h.i"], rec)
        self.assertEqual(tv.disabled, {"a.b.c", "g.h.i"})
        engine.restore(adb, rec)
        self.assertEqual(tv.disabled, {"g.h.i"})

    def test_restore_single_app(self):
        tv = FakeTV(["a.b.c", "d.e.f"])
        adb = Adb("adb", runner=tv.runner)
        rec = engine.Record(self.dir, "t")
        engine.clean(adb, ["a.b.c", "d.e.f"], rec)
        engine.restore(adb, rec, only={"d.e.f"})
        self.assertEqual(tv.disabled, {"a.b.c"})

    def test_no_package_list_changes_nothing(self):
        tv = FakeTV([], answers={"pm list packages --user 0": (1, "error")})
        adb = Adb("adb", runner=tv.runner)
        with self.assertRaises(RuntimeError):
            engine.clean(adb, ["a.b.c"], engine.Record(self.dir, "t"))
        self.assertFalse(any(c.startswith("pm disable") for c in tv.sent))


if __name__ == "__main__":
    unittest.main()


class CameBack(unittest.TestCase):
    def test_only_apps_this_app_turned_off_count_as_came_back(self):
        import tempfile
        from app.cytb import engine
        from app.cytb.adb import Adb
        from tests.fake_tv import FakeTV
        tv = FakeTV(["a.b.ads", "a.b.refuses", "a.b.keep"], refuse={"a.b.refuses"})
        adb = Adb("adb", "tv:5555", tv.runner)
        with tempfile.TemporaryDirectory() as d:
            rec = engine.Record(d, "tv:5555")
            engine.clean(adb, ["a.b.ads", "a.b.refuses"], rec)
            tv.disabled.discard("a.b.ads")                  # the TV turns it back on
            enabled = set(adb.packages("-e"))
            self.assertEqual(engine.came_back(engine.Record(d, "tv:5555"), enabled), ["a.b.ads"])
            engine.restore(adb, rec)
            self.assertEqual(engine.Record(d, "tv:5555").off, set())


import json as _json
import os as _os
from unittest import mock as _mock

from hypothesis import HealthCheck as _HC, given as _given, settings as _settings, strategies as _st


class _Opens:
    """Wraps open() in engine to record the encoding of each call."""

    def __init__(self):
        self.calls = []
        self.real = open

    def __call__(self, path, mode="r", **kw):
        self.calls.append((path, mode, kw.get("encoding")))
        return self.real(path, mode, **kw)


class RecordFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_file_name_from_serial(self):
        self.assertEqual(engine.Record(self.dir, "1.2.3.4:5555").path, _os.path.join(self.dir, "1.2.3.4_5555.json"))

    def test_safe_chars_kept(self):
        self.assertEqual(_os.path.basename(engine.Record(self.dir, "aZ9-_.x").path), "aZ9-_.x.json")

    def test_unsafe_chars_replaced(self):
        self.assertEqual(_os.path.basename(engine.Record(self.dir, "a/b\\c d").path), "a_b_c_d.json")

    def test_empty_serial(self):
        self.assertEqual(_os.path.basename(engine.Record(self.dir, "").path), "tv.json")

    def test_new_record_is_empty(self):
        r = engine.Record(self.dir, "t")
        self.assertEqual((r.states, r.off, r.saved), ({}, set(), None))

    def test_loads_saved_file(self):
        with open(_os.path.join(self.dir, "t.json"), "w", encoding="utf-8") as f:
            _json.dump({"saved": "2020-01-01 00:00:00", "states": {"a.b": "enabled"}, "off": ["a.b"]}, f)
        r = engine.Record(self.dir, "t")
        self.assertEqual((r.states, r.off, r.saved), ({"a.b": "enabled"}, {"a.b"}, "2020-01-01 00:00:00"))

    def test_loads_file_missing_keys(self):
        with open(_os.path.join(self.dir, "t.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        r = engine.Record(self.dir, "t")
        self.assertEqual((r.states, r.off, r.saved), ({}, set(), None))

    def test_reads_and_writes_utf8(self):
        opens = _Opens()
        with _mock.patch("app.cytb.engine.open", opens, create=True):
            r = engine.Record(self.dir, "t")
            r.save()
            engine.Record(self.dir, "t")
        self.assertEqual([(m, e) for _, m, e in opens.calls], [("w", "utf-8"), ("r", "utf-8")])

    def test_save_writes_exact_json(self):
        r = engine.Record(self.dir, "t")
        r.states = {"b.b": "disabled", "a.a": "enabled"}
        r.off = {"z.z", "a.a"}
        r.saved = "S"
        r.save()
        with open(r.path, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text, _json.dumps({"saved": "S", "states": {"b.b": "disabled", "a.a": "enabled"},
                                            "off": ["a.a", "z.z"]}, indent=1, sort_keys=True))

    def test_save_stamps_time_once(self):
        r = engine.Record(self.dir, "t")
        r.save()
        self.assertRegex(r.saved, r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$")
        first = r.saved
        r.saved = "kept"
        r.save()
        self.assertEqual(engine.Record(self.dir, "t").saved, "kept")
        self.assertNotEqual(first, "kept")

    def test_save_makes_folder_and_saves_twice(self):
        r = engine.Record(_os.path.join(self.dir, "new", "deep"), "t")
        r.save()
        r.save()
        self.assertTrue(_os.path.isfile(r.path))
        self.assertEqual(_os.listdir(_os.path.dirname(r.path)), ["t.json"])

    def test_save_goes_through_tmp_file(self):
        r = engine.Record(self.dir, "t")
        real = _os.replace
        with _mock.patch.object(engine.os, "replace", side_effect=real) as rep:
            r.save()
        rep.assert_called_once_with(r.path + ".tmp", r.path)


class RecordAdd(unittest.TestCase):
    def test_add(self):
        r = engine.Record(tempfile.mkdtemp(), "t")
        new = r.add(["a.a", "b.b", "c.c"], enabled={"a.a"}, installed={"a.a", "b.b"})
        self.assertEqual(new, ["a.a", "b.b"])
        self.assertEqual(r.states, {"a.a": "enabled", "b.b": "disabled"})

    def test_add_skips_recorded_and_goes_on(self):
        r = engine.Record(tempfile.mkdtemp(), "t")
        r.states = {"a.a": "disabled"}
        new = r.add(["a.a", "b.b"], enabled={"a.a", "b.b"}, installed={"a.a", "b.b"})
        self.assertEqual(new, ["b.b"])
        self.assertEqual(r.states, {"a.a": "disabled", "b.b": "enabled"})

    def test_add_skips_missing_and_goes_on(self):
        r = engine.Record(tempfile.mkdtemp(), "t")
        self.assertEqual(r.add(["x.x", "b.b"], enabled=set(), installed={"b.b"}), ["b.b"])


def _adb(tv, target=None):
    return Adb("adb", target, runner=tv.runner)


class Clean(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_commands_sent_in_order(self):
        tv = FakeTV(["a.a", "b.b"], disabled=["b.b"])
        engine.clean(_adb(tv), ["a.a", "b.b"], engine.Record(self.dir, "t"))
        self.assertEqual(tv.sent, ["pm list packages --user 0", "pm list packages -e --user 0",
                                   "pm disable-user --user 0 a.a", "pm list packages -e --user 0"])

    def test_progress_sequence(self):
        tv = FakeTV(["a.a", "b.b", "c.c"], disabled=["b.b"], refuse=["c.c"])
        seen = []
        engine.clean(_adb(tv), ["a.a", "b.b", "c.c", "d.d"], engine.Record(self.dir, "t"),
                     lambda p, s, d: seen.append((p, s, d)))
        self.assertEqual(seen, [("a.a", "working", ""), ("a.a", "off", ""), ("b.b", "off", "Already Off"),
                                ("c.c", "working", ""), ("c.c", "failed", "Not Allowed By TV"),
                                ("d.d", "missing", "Not On This TV")])

    def test_result_exact(self):
        tv = FakeTV(["a.a", "b.b", "c.c"], disabled=["b.b"], refuse=["c.c"])
        res = engine.clean(_adb(tv), ["a.a", "b.b", "c.c", "d.d"], engine.Record(self.dir, "t"))
        self.assertEqual(res, {"a.a": ("off", ""), "b.b": ("off", "Already Off"),
                               "c.c": ("failed", "Not Allowed By TV"), "d.d": ("missing", "Not On This TV")})

    def test_default_progress(self):
        tv = FakeTV(["a.a"])
        self.assertEqual(engine.clean(_adb(tv), ["a.a"], engine.Record(self.dir, "t")), {"a.a": ("off", "")})

    def test_record_saved_before_first_change(self):
        tv = FakeTV(["a.a"])
        rec = engine.Record(self.dir, "t")
        seen = []
        real = tv.runner

        def runner(args, timeout=60):
            if "disable-user" in args[-1]:
                seen.append(engine.Record(self.dir, "t").states)
            return real(args, timeout)
        engine.clean(Adb("adb", runner=runner), ["a.a"], rec)
        self.assertEqual(seen, [{"a.a": "enabled"}])

    def test_off_saved_after_run(self):
        tv = FakeTV(["a.a", "b.b", "c.c", "e.e"], disabled=["b.b"], refuse=["c.c"], reenable=["e.e"])
        rec = engine.Record(self.dir, "t")
        engine.clean(_adb(tv), ["a.a", "b.b", "c.c", "e.e"], rec)
        self.assertEqual(rec.off, {"a.a"})
        self.assertEqual(engine.Record(self.dir, "t").off, {"a.a"})

    def test_off_keeps_earlier_runs(self):
        tv = FakeTV(["a.a", "b.b"])
        rec = engine.Record(self.dir, "t")
        rec.off = {"z.z"}
        engine.clean(_adb(tv), ["a.a"], rec)
        self.assertEqual(rec.off, {"a.a", "z.z"})

    def test_turned_back_on_progress(self):
        tv = FakeTV(["a.a"], reenable=["a.a"])
        seen = []
        engine.clean(_adb(tv), ["a.a"], engine.Record(self.dir, "t"), lambda p, s, d: seen.append((p, s, d)))
        self.assertEqual(seen[-1], ("a.a", "failed", "Turned Back On By The TV"))
        self.assertEqual(len(seen), 3)

    def test_already_off_turned_on_during_run(self):
        tv = FakeTV(["b.b"], disabled=["b.b"], answers={})
        calls = {"n": 0}
        real = tv.runner

        def runner(args, timeout=60):
            if args[-1] == "pm list packages -e --user 0":
                calls["n"] += 1
                if calls["n"] == 2:
                    return 0, "package:b.b\n"
            return real(args, timeout)
        res = engine.clean(Adb("adb", runner=runner), ["b.b"], engine.Record(self.dir, "t"))
        self.assertEqual(res, {"b.b": ("failed", "Turned Back On By The TV")})

    def test_second_list_fails(self):
        tv = FakeTV(["a.a"])
        calls = {"n": 0}
        real = tv.runner

        def runner(args, timeout=60):
            if args[-1] == "pm list packages -e --user 0":
                calls["n"] += 1
                if calls["n"] == 2:
                    return 1, "error"
            return real(args, timeout)
        res = engine.clean(Adb("adb", runner=runner), ["a.a"], engine.Record(self.dir, "t"))
        self.assertEqual(res, {"a.a": ("off", "")})

    def test_enabled_list_fails(self):
        tv = FakeTV(["a.a"], answers={"pm list packages -e --user 0": (1, "error")})
        rec = engine.Record(self.dir, "t")
        with self.assertRaises(RuntimeError):
            engine.clean(_adb(tv), ["a.a"], rec)
        self.assertEqual(rec.states, {})

    def test_no_list_message_and_no_record(self):
        tv = FakeTV([])
        rec = engine.Record(self.dir, "t")
        with self.assertRaises(RuntimeError) as cm:
            engine.clean(_adb(tv), ["a.a"], rec)
        self.assertEqual(str(cm.exception), "The TV did not list its apps. Nothing was changed.")
        self.assertFalse(_os.path.exists(rec.path))

    def test_failed_reason_from_output(self):
        tv = FakeTV(["a.a"], answers={"pm disable-user --user 0 a.a": (0, "weird")})
        res = engine.clean(_adb(tv), ["a.a"], engine.Record(self.dir, "t"))
        self.assertEqual(res, {"a.a": ("failed", "TV Refused")})


class CameBackOnly(unittest.TestCase):
    def test_sorted_and_filtered(self):
        r = engine.Record(tempfile.mkdtemp(), "t")
        r.off = {"c.c", "a.a", "b.b"}
        self.assertEqual(engine.came_back(r, {"c.c", "a.a", "x.x"}), ["a.a", "c.c"])


class Restore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def rec(self, states, off=()):
        r = engine.Record(self.dir, "t")
        r.states, r.off = dict(states), set(off)
        return r

    def test_result_and_progress(self):
        tv = FakeTV(["a.a", "b.b", "c.c"], disabled=["a.a", "b.b"])
        r = self.rec({"c.c": "enabled", "b.b": "disabled", "a.a": "enabled"}, off={"a.a", "c.c", "b.b"})
        seen = []
        res = engine.restore(_adb(tv), r, progress=lambda p, s, d: seen.append((p, s, d)))
        self.assertEqual(res, {"a.a": ("on", ""), "b.b": ("off", "Already As Saved"), "c.c": ("on", "Already As Saved")})
        self.assertEqual(seen, [("a.a", "on", ""), ("b.b", "off", "Already As Saved"), ("c.c", "on", "Already As Saved")])
        self.assertEqual(r.off, {"b.b"})
        self.assertEqual(tv.sent, ["pm list packages -d --user 0", "pm enable a.a"])

    def test_saved_to_file(self):
        tv = FakeTV(["a.a"], disabled=["a.a"])
        r = self.rec({"a.a": "enabled"}, off={"a.a"})
        engine.restore(_adb(tv), r)
        self.assertEqual(engine.Record(self.dir, "t").off, set())

    def test_failed_enable(self):
        tv = FakeTV(["a.a"], disabled=["a.a"], answers={"pm enable a.a": (1, "Unknown package")})
        r = self.rec({"a.a": "enabled"}, off={"a.a"})
        self.assertEqual(engine.restore(_adb(tv), r), {"a.a": ("failed", "Not On This TV")})
        self.assertEqual(r.off, {"a.a"})

    def test_only_empty_restores_nothing(self):
        tv = FakeTV(["a.a"], disabled=["a.a"])
        self.assertEqual(engine.restore(_adb(tv), self.rec({"a.a": "enabled"}), only=set()), {})

    def test_only_some(self):
        tv = FakeTV(["a.a", "b.b"], disabled=["a.a", "b.b"])
        res = engine.restore(_adb(tv), self.rec({"a.a": "enabled", "b.b": "enabled"}), only=["b.b"])
        self.assertEqual(res, {"b.b": ("on", "")})

    def test_list_fails(self):
        tv = FakeTV(["a.a"], disabled=["a.a"], answers={"pm list packages -d --user 0": (1, "x")})
        with self.assertRaises(RuntimeError) as cm:
            engine.restore(_adb(tv), self.rec({"a.a": "enabled"}))
        self.assertEqual(str(cm.exception), "The TV did not list its apps. Nothing was changed.")
        self.assertIn("a.a", tv.disabled)
        self.assertFalse(any(c.startswith("pm enable") for c in tv.sent))


class Reason(unittest.TestCase):
    def test_not_allowed(self):
        for out in ("java.lang.SecurityException: x", "Cannot Disable it", "NOT ALLOWED", "is Protected"):
            self.assertEqual(engine._reason(out), "Not Allowed By TV", out)

    def test_not_found(self):
        for out in ("Unknown Package: a", "Package NOT FOUND"):
            self.assertEqual(engine._reason(out), "Not On This TV", out)

    def test_other(self):
        for out in ("", None, "boom", "xxxx", "XXXX"):
            self.assertEqual(engine._reason(out), "TV Refused", out)

    def test_not_allowed_wins(self):
        self.assertEqual(engine._reason("unknown package; protected"), "Not Allowed By TV")

    @_settings(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=200)
    @_given(_st.one_of(_st.none(), _st.text(max_size=40)))
    def test_fuzz(self, out):
        low = (out or "").lower()
        want = "TV Refused"
        if any(k in low for k in ("unknown package", "not found")):
            want = "Not On This TV"
        if any(k in low for k in ("securityexception", "cannot disable", "not allowed", "protected")):
            want = "Not Allowed By TV"
        self.assertEqual(engine._reason(out), want)
