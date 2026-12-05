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
