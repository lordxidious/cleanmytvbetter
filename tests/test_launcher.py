import unittest

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import launcher
from app.cytb.guards import HOME_QUERY

# fixed seed, no deadline; mutmut calls each test from more than one runner, which is harmless here
FUZZ = settings(derandomize=True, deadline=None, suppress_health_check=[HealthCheck.differing_executors])

STOCK = "com.google.android.tvlauncher/.MainActivity"
SET_HOME = "cmd package set-home-activity --user 0 "


class FakeAdb:
    """Answers shell commands from a dict (a list value gives answers in turn); records each call."""

    def __init__(self, answers=None, install=(True, "Success")):
        self.answers = dict(answers or {})
        self.calls, self.timeouts, self.installed = [], [], []
        self.install_result = install

    def shell(self, cmd, timeout=None):
        self.calls.append(cmd)
        self.timeouts.append(timeout)
        a = self.answers.get(cmd, (0, ""))
        if isinstance(a, list):
            return a.pop(0) if len(a) > 1 else a[0]
        return a

    def install(self, path):
        self.installed.append(path)
        return self.install_result


class Constants(unittest.TestCase):
    def test_values(self):
        self.assertEqual(launcher.CYT_PKG, "com.gathin.tvhome")
        self.assertEqual(launcher.CYT_HOME, "com.gathin.tvhome/com.gathin.tvhome.MainActivity")
        self.assertEqual(launcher.ADGUARD, "dns.adguard-dns.com")
        self.assertEqual(launcher.PLAY, {"flauncher": "me.efesser.flauncher", "projectivy": "com.spocky.projengmenu"})


class CurrentHome(unittest.TestCase):
    def test_last_nonblank_line(self):
        adb = FakeAdb({HOME_QUERY: (0, "priority=0 preferredOrder=0\n  " + STOCK + "  \n\n  \n")})
        self.assertEqual(launcher.current_home(adb), STOCK)
        self.assertEqual(adb.calls, [HOME_QUERY])

    def test_two_lines_takes_last(self):
        adb = FakeAdb({HOME_QUERY: (0, "first/.A\nsecond/.B\n")})
        self.assertEqual(launcher.current_home(adb), "second/.B")

    def test_failed_query_empty(self):
        self.assertEqual(launcher.current_home(FakeAdb({HOME_QUERY: (1, "x/.Y\n")})), "")

    def test_blank_output_empty(self):
        self.assertEqual(launcher.current_home(FakeAdb({HOME_QUERY: (0, "\n   \n")})), "")

    @settings(FUZZ, max_examples=200)
    @given(st.integers(-3, 3), st.text())
    def test_fuzz_never_raises(self, rc, out):
        home = launcher.current_home(FakeAdb({HOME_QUERY: (rc, out)}))
        if rc != 0 or not out.strip():
            self.assertEqual(home, "")
        else:
            self.assertEqual(home, [ln.strip() for ln in out.splitlines() if ln.strip()][-1])


START = "am start -W -n " + launcher.CYT_HOME
GRANT = "pm grant com.gathin.tvhome android.permission.ACCESS_FINE_LOCATION"
CYT_SET = SET_HOME + launcher.CYT_HOME


class InstallCyt(unittest.TestCase):
    def good(self, homes):
        return FakeAdb({HOME_QUERY: [(0, h + "\n") for h in homes], START: (0, "Starting\nStatus: ok\n")})

    def test_success(self):
        adb = self.good([STOCK, launcher.CYT_HOME])
        self.assertEqual(launcher.install_cyt(adb, "/a/cyt.apk"), (True, ""))
        self.assertEqual(adb.installed, ["/a/cyt.apk"])
        self.assertEqual(adb.calls, [HOME_QUERY, START, GRANT, CYT_SET, HOME_QUERY])

    def test_install_refused_keeps_last_120(self):
        out = "A" * 10 + "B" * 120
        adb = FakeAdb(install=(False, out))
        self.assertEqual(launcher.install_cyt(adb, "x.apk"), (False, "Install Refused: " + "B" * 120))
        self.assertEqual(adb.calls, [HOME_QUERY])

    def test_install_refused_short(self):
        adb = FakeAdb(install=(False, "INSTALL_FAILED"))
        self.assertEqual(launcher.install_cyt(adb, "x.apk"), (False, "Install Refused: INSTALL_FAILED"))

    def test_start_without_ok(self):
        adb = FakeAdb({START: (0, "Status: timeout")})
        self.assertEqual(launcher.install_cyt(adb, "x"), (False, "New Launcher Did Not Start"))
        self.assertEqual(adb.calls, [HOME_QUERY, START])

    def test_start_error_even_with_ok(self):
        adb = FakeAdb({START: (0, "Error: activity class does not exist\nStatus: ok")})
        self.assertEqual(launcher.install_cyt(adb, "x"), (False, "New Launcher Did Not Start"))

    def test_start_lowercase_error_with_ok(self):
        adb = FakeAdb({START: (0, "error type 3 Status: ok")})
        self.assertEqual(launcher.install_cyt(adb, "x"), (False, "New Launcher Did Not Start"))

    def test_error_not_at_start_ok(self):
        adb = self.good([STOCK, launcher.CYT_HOME])
        adb.answers[START] = (0, "Status: ok\nError later")
        self.assertEqual(launcher.install_cyt(adb, "x"), (True, ""))

    def test_home_needs_slash_after_pkg(self):
        adb = self.good([STOCK, "com.gathin.tvhomeX/.Main"])
        ok, why = launcher.install_cyt(adb, "x")
        self.assertEqual((ok, why), (False, "Home Did Not Switch To The New Launcher"))
        self.assertEqual(adb.calls[-1], SET_HOME + STOCK)

    def test_rollback_to_stock(self):
        adb = self.good([STOCK, STOCK])
        self.assertEqual(launcher.install_cyt(adb, "x"), (False, "Home Did Not Switch To The New Launcher"))
        self.assertEqual(adb.calls, [HOME_QUERY, START, GRANT, CYT_SET, HOME_QUERY, SET_HOME + STOCK])

    def test_no_rollback_without_stock(self):
        adb = FakeAdb({HOME_QUERY: [(1, ""), (0, "other/.X")], START: (0, "Status: ok")})
        self.assertEqual(launcher.install_cyt(adb, "x"), (False, "Home Did Not Switch To The New Launcher"))
        self.assertEqual(adb.calls, [HOME_QUERY, START, GRANT, CYT_SET, HOME_QUERY])

    def test_no_rollback_when_stock_has_no_slash(self):
        adb = self.good(["No activity found", "other/.X"])
        launcher.install_cyt(adb, "x")
        self.assertEqual(adb.calls, [HOME_QUERY, START, GRANT, CYT_SET, HOME_QUERY])


class PlayStore(unittest.TestCase):
    def cmd(self, pkg):
        return "am start -a android.intent.action.VIEW -d market://details?id=" + pkg

    def test_flauncher(self):
        adb = FakeAdb()
        self.assertIs(launcher.open_play_store(adb, "flauncher"), True)
        self.assertEqual(adb.calls, [self.cmd("me.efesser.flauncher")])

    def test_projectivy(self):
        adb = FakeAdb()
        self.assertIs(launcher.open_play_store(adb, "projectivy"), True)
        self.assertEqual(adb.calls, [self.cmd("com.spocky.projengmenu")])

    def test_failed_rc(self):
        self.assertIs(launcher.open_play_store(FakeAdb({self.cmd("me.efesser.flauncher"): (1, "")}), "flauncher"), False)

    def test_error_text(self):
        adb = FakeAdb({self.cmd("me.efesser.flauncher"): (0, "Starting: Intent\nError: no activity")})
        self.assertIs(launcher.open_play_store(adb, "flauncher"), False)

    def test_unknown(self):
        with self.assertRaises(KeyError):
            launcher.open_play_store(FakeAdb(), "other")


SPEC = "settings put global private_dns_specifier dns.adguard-dns.com"
MODE_ON = "settings put global private_dns_mode hostname"
MODE_OFF = "settings put global private_dns_mode opportunistic"


class AdGuard(unittest.TestCase):
    def test_on_default(self):
        adb = FakeAdb()
        self.assertIs(launcher.set_adguard(adb), True)
        self.assertEqual(adb.calls, [SPEC, MODE_ON])

    def test_on_mode_fails(self):
        adb = FakeAdb({MODE_ON: (1, ""), SPEC: (0, "")})
        self.assertIs(launcher.set_adguard(adb, True), False)

    def test_on_result_from_mode_not_specifier(self):
        adb = FakeAdb({SPEC: (1, "")})
        self.assertIs(launcher.set_adguard(adb, True), True)

    def test_off(self):
        adb = FakeAdb()
        self.assertIs(launcher.set_adguard(adb, False), True)
        self.assertEqual(adb.calls, [MODE_OFF])

    def test_off_fails(self):
        self.assertIs(launcher.set_adguard(FakeAdb({MODE_OFF: (2, "")}), on=False), False)


MEM = "dumpsys meminfo com.home"


class HomeMemory(unittest.TestCase):
    def kb(self, rc, out):
        adb = FakeAdb({MEM: (rc, out)})
        v = launcher.home_memory_kb(adb, "com.home")
        self.assertEqual(adb.calls, [MEM])
        self.assertEqual(adb.timeouts, [30])
        return v

    def test_total_pss(self):
        self.assertEqual(self.kb(0, "  TOTAL PSS:   123,456  TOTAL RSS: 9"), 123456)

    def test_total_pss_no_space(self):
        self.assertEqual(self.kb(0, "TOTAL PSS:77"), 77)

    def test_total_table_row(self):
        self.assertEqual(self.kb(0, "header\n   TOTAL    45,678   100   200\n"), 45678)

    def test_total_row_at_line_start(self):
        self.assertEqual(self.kb(0, "TOTAL 5"), 5)

    def test_total_not_at_line_start_ignored(self):
        self.assertEqual(self.kb(0, "x TOTAL 5"), 0)

    def test_pss_preferred_over_table(self):
        self.assertEqual(self.kb(0, "  TOTAL  999\n TOTAL PSS: 12\n"), 12)

    def test_failed_rc(self):
        self.assertEqual(self.kb(1, "TOTAL PSS: 12"), 0)

    def test_nothing(self):
        self.assertEqual(self.kb(0, "No process found"), 0)

    @settings(FUZZ, max_examples=200)
    @given(st.integers(0, 10 ** 9))
    def test_fuzz_numbers(self, n):
        self.assertEqual(self.kb(0, "TOTAL PSS: {:,}".format(n)), n)
        self.assertEqual(self.kb(0, "  TOTAL {:,} 1 2".format(n)), n)

    @settings(FUZZ, max_examples=200)
    @given(st.text())
    def test_fuzz_text_never_raises(self, out):
        self.assertGreaterEqual(self.kb(0, out), 0)

    @settings(FUZZ, max_examples=200)
    @given(st.sampled_from(["TOTAL PSS:", "TOTAL", "  TOTAL"]), st.text(alphabet=" ,0123456789\n", max_size=20))
    def test_fuzz_total_line_never_raises(self, head, tail):
        self.assertGreaterEqual(self.kb(0, head + " " + tail), 0)

    def test_bare_commas_give_zero(self):
        self.assertEqual(self.kb(0, "TOTAL PSS: ,"), 0)
        self.assertEqual(self.kb(0, "  TOTAL  ,,  1"), 0)


if __name__ == "__main__":
    unittest.main()
