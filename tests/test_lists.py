import os
import unittest

from app.cytb import lists

EX = os.path.join(os.path.dirname(__file__), "fixtures", "examples")


class Parse(unittest.TestCase):
    def test_comments_blank_and_trailing_notes_dropped(self):
        self.assertEqual(lists.parse("# head\n\ncom.a.b   # note\n  com.c.d\ncom.a.b\n"), ["com.a.b", "com.c.d"])

    def test_bom_stripped(self):
        self.assertEqual(lists.parse("﻿com.a.b\n"), ["com.a.b"])

    def test_bad_name_refused(self):
        with self.assertRaises(lists.ListError):
            lists.parse("com.a.b\nrm -rf /\n")

    def test_empty_list_refused(self):
        with self.assertRaises(lists.ListError):
            lists.parse("# only comments\n\n")

    def test_real_list_parses(self):
        with open(os.path.join(EX, "acer-ar3-r3", "debloat.txt"), encoding="utf-8") as f:
            pkgs = lists.parse(f.read())
        self.assertIn("com.google.android.feedback", pkgs)
        self.assertTrue(all(lists.PKG_RE.match(p) for p in pkgs))


class Find(unittest.TestCase):
    def test_model_in_folder_name(self):
        hit = lists.find(EX, "AFTDEC012E")
        self.assertEqual(hit[0], "amazon-fire-tv-aftdec012e")

    def test_unknown_model(self):
        self.assertIsNone(lists.find(EX, "ZZ-NOPE-9000"))

    def test_short_model_never_matches(self):
        self.assertIsNone(lists.find(EX, "R3"))
        self.assertIsNone(lists.find(EX, ""))


if __name__ == "__main__":
    unittest.main()


import json as _json
import tempfile as _tempfile
from unittest import mock as _mock

from hypothesis import HealthCheck as _HC, given as _given, settings as _settings, strategies as _st

_NAME = _st.from_regex(r"\A[A-Za-z_][A-Za-z0-9_]{0,4}(\.[A-Za-z0-9_]{1,4}){1,3}\Z")
# mutmut runs pytest twice in one process, so a test method meets a second TestCase instance
_FUZZ = dict(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=200)


class ParseMore(unittest.TestCase):
    def test_first_word_of_line(self):
        self.assertEqual(lists.parse("com.a.b extra words\n"), ["com.a.b"])

    def test_bom_only_at_start(self):
        self.assertEqual(lists.parse("\ufeffa.b\nc.d"), ["a.b", "c.d"])

    def test_hash_in_line_after_name(self):
        self.assertEqual(lists.parse("a.b#note # more\n"), ["a.b"])

    def test_bad_names_listed_in_message(self):
        with self.assertRaises(lists.ListError) as cm:
            lists.parse("a.b\nrm -rf\nnodot\n")
        self.assertEqual(str(cm.exception), "not a package name: rm, nodot")

    def test_empty_message(self):
        with self.assertRaises(lists.ListError) as cm:
            lists.parse("")
        self.assertEqual(str(cm.exception), "no package names in the list")

    def test_order_kept_and_duplicates_dropped(self):
        self.assertEqual(lists.parse("z.z\na.a\nz.z\nm.m\na.a\n"), ["z.z", "a.a", "m.m"])

    def test_split_at_first_hash_only(self):
        seen = []

        class Line(str):
            def split(self, sep=None, maxsplit=-1):
                seen.append((sep, maxsplit))
                return str.split(self, sep, maxsplit)

        class Text(str):
            def splitlines(self, *a):
                return [Line(l) for l in str.splitlines(self, *a)]
        self.assertEqual(lists.parse(Text("a.b # x # y\n")), ["a.b"])
        self.assertEqual(seen, [("#", 1)])

    def test_list_error_is_value_error(self):
        self.assertTrue(issubclass(lists.ListError, ValueError))

    @_settings(**_FUZZ)
    @_given(_st.lists(_st.tuples(_NAME, _st.sampled_from(["", " ", "\t"]), _st.sampled_from(["", " # note", "#x#y"])),
                      min_size=1, max_size=8), _st.booleans())
    def test_fuzz_valid(self, rows, bom):
        text = ("\ufeff" if bom else "") + "\n# comment\n".join(sp + n + c for n, sp, c in rows)
        want = []
        for n, _, _ in rows:
            if n not in want:
                want.append(n)
        self.assertEqual(lists.parse(text), want)

    @_settings(**_FUZZ)
    @_given(_st.text(max_size=60))
    def test_fuzz_any_text(self, text):
        try:
            out = lists.parse(text)
        except lists.ListError:
            return
        self.assertTrue(out)
        self.assertEqual(len(out), len(set(out)))
        self.assertTrue(all(lists.PKG_RE.match(p) for p in out))


class Notes(unittest.TestCase):
    def test_notes(self):
        text = "\ufeff# header\ncom.a.b   # Ads service \ncom.c.d\n  \nnot-a-name # x\n#com.e.f # y\n"
        self.assertEqual(lists.notes(text), {"com.a.b": "Ads service", "com.c.d": ""})

    def test_first_word(self):
        self.assertEqual(lists.notes("a.b c.d # n"), {"a.b": "n"})

    def test_hash_in_note(self):
        self.assertEqual(lists.notes("a.b # one # two"), {"a.b": "one # two"})

    def test_bom_stripped(self):
        self.assertEqual(lists.notes("\ufeffa.b # n"), {"a.b": "n"})

    def test_only_bom_stripped(self):
        self.assertEqual(lists.notes("Xa.b # n"), {"Xa.b": "n"})

    def test_blank_line_never_checked_as_name(self):
        real = lists.PKG_RE
        with _mock.patch.object(lists, "PKG_RE") as rx:
            rx.match.side_effect = real.match
            lists.notes("  # only a note\n\na.b\n")
        self.assertEqual([c.args for c in rx.match.call_args_list], [("a.b",)])

    @_settings(**_FUZZ)
    @_given(_st.lists(_st.tuples(_NAME, _st.text(alphabet="ab #\t", max_size=8)), max_size=6))
    def test_fuzz(self, rows):
        text = "\n".join("%s #%s" % (n, note) for n, note in rows)
        want = {}
        for n, note in rows:
            want[n] = note.strip()     # the last note for a name wins
        self.assertEqual(lists.notes(text), want)


class Category(unittest.TestCase):
    def test_telemetry_from_name(self):
        self.assertEqual(lists.category("com.google.android.feedback", ""), "telemetry")

    def test_telemetry_name_upper_case(self):
        self.assertEqual(lists.category("com.Vendor.Analytics", None), "telemetry")

    def test_telemetry_from_note(self):
        self.assertEqual(lists.category("com.x.y", "Sends USAGE data"), "telemetry")

    def test_telemetry_wins_over_ads(self):
        self.assertEqual(lists.category("com.x.promo", "crash reports"), "telemetry")

    def test_ads_from_note(self):
        self.assertEqual(lists.category("com.x.y", "Shows a Banner"), "ads")

    def test_ad_word_in_name(self):
        self.assertEqual(lists.category("com.ad.x", ""), "ads")

    def test_ad_word_at_end_of_name(self):
        self.assertEqual(lists.category("com.x.ad", ""), "ads")

    def test_ad_word_with_punctuation(self):
        self.assertEqual(lists.category("com.x.y", "an ad."), "ads")
        self.assertEqual(lists.category("com.x.y", "(ads)"), "ads")

    def test_ad_inside_word_is_not_ads(self):
        self.assertEqual(lists.category("com.x.load", "loader"), "preinstalled")

    def test_hyphen_kept(self):
        self.assertEqual(lists.category("com.x.y", "Auto-Install helper"), "ads")

    def test_no_note_is_empty_text(self):
        real = lists.re.sub
        with _mock.patch.object(lists.re, "sub", side_effect=real) as sub:
            lists.category("com.x.y", None)
        self.assertEqual(sub.call_args.args[2], "")

    def test_plain(self):
        self.assertEqual(lists.category("com.x.y", None), "preinstalled")
        self.assertEqual(lists.category("com.x.y", "Netflix"), "preinstalled")

    @_settings(**_FUZZ)
    @_given(_NAME, _st.one_of(_st.none(), _st.text(max_size=30)))
    def test_fuzz(self, pkg, note):
        import re
        text = " %s %s " % (re.sub(r"[^a-z0-9-]+", " ", (note or "").lower()), pkg.lower().replace(".", " "))
        want = "telemetry" if any(k in text for k in lists.TELEMETRY) else (
            "ads" if any(k in text for k in lists.ADS) else "preinstalled")
        self.assertEqual(lists.category(pkg, note), want)


class Norm(unittest.TestCase):
    def test_norm(self):
        self.assertEqual(lists._norm("AFT-Dec 012e!"), "aftdec012e")
        self.assertEqual(lists._norm(None), "")
        self.assertEqual(lists._norm(""), "")


class Index(unittest.TestCase):
    def setUp(self):
        self.dir = _tempfile.mkdtemp()

    def add(self, name, tv=None, raw=None, lst=True):
        import os as o
        d = o.path.join(self.dir, name)
        o.makedirs(d)
        if lst:
            open(o.path.join(d, "debloat.txt"), "w").close()
        if tv is not None:
            with open(o.path.join(d, "tv.json"), "w", encoding="utf-8") as f:
                _json.dump(tv, f)
        if raw is not None:
            with open(o.path.join(d, "tv.json"), "wb") as f:
                f.write(raw)
        return o.path.join(d, "debloat.txt")

    def test_missing_folder(self):
        self.assertEqual(lists.index(os.path.join(self.dir, "none")), [])

    def test_entries_sorted(self):
        b = self.add("b-tv", {"tv": "Brand B"})
        a = self.add("a-tv", {"tv": "Brand A"})
        self.assertEqual(lists.index(self.dir), [("a-tv", "Brand A", a), ("b-tv", "Brand B", b)])

    def test_no_list_skipped_and_rest_kept(self):
        self.add("a-tv", {"tv": "A"}, lst=False)
        b = self.add("b-tv", {"tv": "B"})
        self.assertEqual(lists.index(self.dir), [("b-tv", "B", b)])

    def test_file_not_folder_skipped(self):
        open(os.path.join(self.dir, "readme.txt"), "w").close()
        self.assertEqual(lists.index(self.dir), [])

    def test_tv_json_missing_or_bad(self):
        a = self.add("a", None)
        b = self.add("b", raw=b"{not json")
        c = self.add("c", {"other": 1})
        self.assertEqual(lists.index(self.dir), [("a", "", a), ("b", "", b), ("c", "", c)])

    def test_tv_json_utf8(self):
        a = self.add("a", raw='{"tv": "T\u00e9l\u00e9"}'.encode("utf-8"))
        opens = []
        real = open

        def wrap(path, *args, **kw):
            opens.append(kw.get("encoding"))
            return real(path, *args, **kw)
        with _mock.patch("app.cytb.lists.open", wrap, create=True):
            self.assertEqual(lists.index(self.dir), [("a", "T\u00e9l\u00e9", a)])
        self.assertEqual(opens, ["utf-8"])


class FindMore(unittest.TestCase):
    def setUp(self):
        self.dir = _tempfile.mkdtemp()

    def add(self, name, tv):
        d = os.path.join(self.dir, name)
        os.makedirs(d)
        open(os.path.join(d, "debloat.txt"), "w").close()
        with open(os.path.join(d, "tv.json"), "w", encoding="utf-8") as f:
            _json.dump({"tv": tv}, f)
        return (name, tv, os.path.join(d, "debloat.txt"))

    def test_model_in_tv_text(self):
        e = self.add("brand-x", "Brand X, model QX-55A")
        self.assertEqual(lists.find(self.dir, "qx55a"), e)

    def test_model_in_name(self):
        e = self.add("brand-qx55a", "Brand X")
        self.assertEqual(lists.find(self.dir, "QX 55A"), e)

    def test_two_hits_none(self):
        self.add("a-qx55a", "")
        self.add("b", "QX55A")
        self.assertIsNone(lists.find(self.dir, "QX55A"))

    def test_four_chars_match(self):
        e = self.add("abcd", "")
        self.assertEqual(lists.find(self.dir, "a-b-c-d"), e)

    def test_three_chars_never(self):
        self.add("abc", "")
        self.assertIsNone(lists.find(self.dir, "abc"))
        self.assertIsNone(lists.find(self.dir, None))

    def test_real_fixture_by_tv_text(self):
        hit = lists.find(EX, "Acer R3 (SCBC")
        self.assertEqual(hit[0], "acer-ar3-r3")
