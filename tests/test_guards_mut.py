"""guards with exact answers: which commands run, which packages are held and why, plus fuzzing of every input."""
import collections
import re
import unittest

from hypothesis import HealthCheck, assume, given, settings, strategies as st

from app.cytb import guards
from app.cytb.lists import PKG_RE

STOCK = "com.google.android.apps.tv.launcherx"
OLD = "com.google.android.tvlauncher"
NEW = "tv.cleanyour.launcher"
HOME_Q = guards.HOME_QUERY
CLAIM_Q = guards.CLAIM_QUERY
WIFI = "dumpsys wifi"
ACT = "dumpsys activity"
SDK = "getprop ro.build.version.sdk"
IN_Q = "cmd package query-activities --brief -a android.intent.action.VIEW -t vnd.android.cursor.item/channel"
SET_Q = "cmd package query-activities --brief -a android.settings.SETTINGS"
ALL = ("setupwraith", "home", "tvinput", "handlers")
NO_HOME = ("setupwraith", "tvinput", "handlers")
NO_INPUT = ("setupwraith", "home", "handlers")
NO_HANDLERS = ("setupwraith", "home", "tvinput")

R_WIFI_UNKNOWN = "Could Not Check Who Owns The Saved Wi-Fi"
R_WIFI = "Owns The Saved Wi-Fi Network"
R_HOME = "Owns Home And No Other Home Screen Is Ready"
R_SETUP_HOME = "Owns Home And The Setup App Would Take Over Home"
R_NO_OTHER = "No Other App Could Answer Home"
R_ASK = "Could Not Ask The TV Which Apps Answer Home"
R_INPUT = "Drives The HDMI, AV Or Tuner Inputs"
R_RESTART = "TV Must Restart Before This Can Be Checked"
R_FIRMWARE = "Input Check Cannot Be Read On This Firmware"
R_OPENS_INPUTS = "Opens The TV's Inputs"
R_OPENS_SETTINGS = "Opens Settings"
REASONS = {R_WIFI_UNKNOWN, R_WIFI, R_HOME, R_SETUP_HOME, R_NO_OTHER, R_ASK, R_INPUT, R_RESTART, R_FIRMWARE,
           R_OPENS_INPUTS, R_OPENS_SETTINGS}


class Shell:
    """Answers from a dict (default (0, "")) and records every command."""

    def __init__(self, answers=None):
        self.answers, self.cmds = answers or {}, []

    def __call__(self, cmd):
        self.cmds.append(cmd)
        return self.answers.get(cmd, (0, ""))


class Names(unittest.TestCase):
    def test_bad_names_listed(self):
        sh = Shell()
        with self.assertRaises(guards.CoreRefusal) as e:
            guards.plan(["com.a.b", "bad", "x y.z", "android"], sh)
        self.assertEqual(str(e.exception), "not a package name: bad, x y.z, android")
        self.assertEqual(sh.cmds, [])

    def test_core_listed(self):
        sh = Shell()
        with self.assertRaises(guards.CoreRefusal) as e:
            guards.plan(["com.a.b", "android.ext.services", "com.android.phone"], sh)
        self.assertEqual(str(e.exception),
                         "the list turns off core Android or TV packages: android.ext.services, com.android.phone")
        self.assertEqual(sh.cmds, [])

    def test_refusal_is_value_error(self):
        self.assertTrue(issubclass(guards.CoreRefusal, ValueError))

    def test_empty_list_asks_nothing(self):
        sh = Shell()
        self.assertEqual(guards.plan([], sh), ([], []))
        self.assertEqual(sh.cmds, [])

    def test_everything_forced_asks_nothing(self):
        sh = Shell()
        self.assertEqual(guards.plan(["com.a.b", guards.SETUP, STOCK], sh, force=ALL),
                         (["com.a.b", guards.SETUP, STOCK], []))
        self.assertEqual(sh.cmds, [])

    def test_input_list_not_changed(self):
        pkgs = ["com.x.y"]
        guards.plan(pkgs, Shell({"dumpsys package com.x.y": (0, "hung system process")}), force=NO_INPUT)
        self.assertEqual(pkgs, ["com.x.y"])

    def test_any_iterable(self):
        safe, _ = guards.plan(iter(["com.a.b"]), Shell(), force=ALL)
        self.assertEqual(safe, ["com.a.b"])


class Core(unittest.TestCase):
    def test_core_names(self):
        for p in ["android", "android.ext.shared", "com.android.sdksandbox", "com.google.android.sdksandbox",
                  "com.android.systemui", "com.android.shell", "com.android.tv.settings",
                  "com.google.android.permissioncontroller", "com.android.providers.media",
                  "com.google.android.overlay.modules.x", "com.cltv.mal", "com.mediatek.tv.agent"]:
            self.assertEqual(guards.core_packages([p]), [p], p)

    def test_not_core(self):
        for p in ["com.android.providers.calendar", "com.android.providers.contacts",
                  "com.android.providers.userdictionary", "com.android.providers.blockednumber",
                  "com.android.phone2", "xandroid", "com.mediatek.tvx", "com.android.vending"]:
            self.assertEqual(guards.core_packages([p]), [], p)


class Setup(unittest.TestCase):
    def plan(self, answers, pkgs=(guards.SETUP,), force=("home", "tvinput", "handlers")):
        self.sh = Shell(answers)
        return guards.plan(list(pkgs), self.sh, force=force)

    def test_owns_wifi(self):
        out = self.plan({WIFI: (0, "x cname=com.google.android.tungsten.setupwraith y")})
        self.assertEqual(out, ([], [(guards.SETUP, R_WIFI)]))
        self.assertEqual(self.sh.cmds, [WIFI])

    def test_owner_among_several(self):
        out = self.plan({WIFI: (0, "cname=android\ncname=x.setupwraith.y\n")}, pkgs=[guards.SETUP, "com.a.b"])
        self.assertEqual(out, (["com.a.b"], [(guards.SETUP, R_WIFI)]))

    def test_wifi_unreadable(self):
        self.assertEqual(self.plan({WIFI: (1, "cname=android")}), ([], [(guards.SETUP, R_WIFI_UNKNOWN)]))

    def test_wifi_unreadable_even_if_setup_named(self):
        self.assertEqual(self.plan({WIFI: (1, "cname=x.setupwraith")}), ([], [(guards.SETUP, R_WIFI_UNKNOWN)]))

    def test_no_owners(self):
        self.assertEqual(self.plan({WIFI: (0, "no networks")}), ([], [(guards.SETUP, R_WIFI_UNKNOWN)]))

    def test_other_owner(self):
        self.assertEqual(self.plan({WIFI: (0, "cname=android")}), ([guards.SETUP], []))

    def test_owner_name_case_matters(self):
        self.assertEqual(self.plan({WIFI: (0, "cname=x.SETUPWRAITH")}), ([guards.SETUP], []))

    def test_forced(self):
        self.assertEqual(self.plan({WIFI: (1, "")}, force=ALL), ([guards.SETUP], []))
        self.assertEqual(self.sh.cmds, [])

    def test_not_listed_wifi_not_read(self):
        self.assertEqual(self.plan({}, pkgs=["com.a.b"]), (["com.a.b"], []))
        self.assertEqual(self.sh.cmds, [])

    def test_only_setup_held_then_nothing_else_asked(self):
        self.plan({WIFI: (1, "")}, force=())
        self.assertEqual(self.sh.cmds, [WIFI])


class Home(unittest.TestCase):
    def plan(self, answers, pkgs, force=NO_HOME):
        self.sh = Shell(answers)
        return guards.plan(list(pkgs), self.sh, force=force)

    def test_owner_held(self):
        out = self.plan({HOME_Q: (0, STOCK + "/.M\n"), CLAIM_Q: (0, "  %s/.M\n" % STOCK)}, [STOCK, "com.a.b"])
        self.assertEqual(out, (["com.a.b"], [(STOCK, R_HOME)]))
        self.assertEqual(self.sh.cmds, [HOME_Q, CLAIM_Q])

    def test_owner_held_when_claims_unreadable(self):
        out = self.plan({HOME_Q: (0, STOCK + "/.M\n"), CLAIM_Q: (1, "%s/.M\n%s/.H\n" % (STOCK, NEW))}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_HOME)]))

    def test_owner_allowed_with_other_launcher(self):
        out = self.plan({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, "%s/.M\n%s/.H\n" % (STOCK, NEW))}, [STOCK])
        self.assertEqual(out, ([STOCK], []))

    def test_other_launcher_also_listed(self):
        out = self.plan({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, "%s/.M\n%s/.H\n" % (STOCK, NEW))}, [STOCK, NEW])
        self.assertEqual(out, ([NEW], [(STOCK, R_HOME)]))

    def test_setup_would_take_over(self):
        claims = "%s/.M\n%s/.Home\n%s/.Recovery\n" % (STOCK, NEW, guards.SETUP)
        out = self.plan({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, claims)}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_SETUP_HOME)]))

    def test_setup_listed_too_does_not_take_over(self):
        claims = "%s/.M\n%s/.Home\n%s/.Recovery\n" % (STOCK, NEW, guards.SETUP)
        out = self.plan({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, claims)}, [STOCK, guards.SETUP],
                        force=("setupwraith", "tvinput", "handlers"))
        self.assertEqual(out, ([STOCK, guards.SETUP], []))

    def test_setup_prefix_must_be_whole_name(self):
        claims = "%s/.M\n%s/.Home\n%sx/.R\n" % (STOCK, NEW, guards.SETUP)
        out = self.plan({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, claims)}, [STOCK])
        self.assertEqual(out, ([STOCK], []))

    def test_owner_not_listed(self):
        out = self.plan({HOME_Q: (0, NEW + "/.H\n")}, [STOCK])
        self.assertEqual(out, ([STOCK], []))
        self.assertEqual(self.sh.cmds, [HOME_Q])

    def test_last_line_counts(self):
        out = self.plan({HOME_Q: (0, "noise\n\n  com.a.b/.X\n  %s/.M  \n\n" % STOCK), CLAIM_Q: (0, STOCK + "/.M")},
                        [STOCK, "com.a.b"])
        self.assertEqual(out, (["com.a.b"], [(STOCK, R_HOME)]))

    def test_failed_query_output_ignored(self):
        out = self.plan({HOME_Q: (1, "com.x.y/.A"), ACT: (1, ""), CLAIM_Q: (1, "")}, ["com.x.y"])
        self.assertEqual(out, (["com.x.y"], []))
        self.assertEqual(self.sh.cmds, [HOME_Q, ACT, CLAIM_Q])

    def test_resolver_falls_back_to_activity(self):
        act = "  mHomeProcess: ProcessRecord{9d1 1234:%s/u0a55}\n" % STOCK
        out = self.plan({HOME_Q: (0, "android/com.android.internal.app.ResolverActivity"), ACT: (0, act),
                         CLAIM_Q: (0, STOCK + "/.M")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_HOME)]))
        self.assertEqual(self.sh.cmds, [HOME_Q, ACT, CLAIM_Q])

    def test_no_activity_falls_back(self):
        act = "mHomeProcess: ProcessRecord{9d1 1234:%s/u0a55}" % STOCK
        out = self.plan({HOME_Q: (0, "No activity found"), ACT: (0, act), CLAIM_Q: (0, "")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_HOME)]))

    def test_activity_space_before_name(self):
        out = self.plan({HOME_Q: (0, ""), ACT: (0, "mHomeProcess: x %s/.M" % STOCK), CLAIM_Q: (0, "")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_HOME)]))

    def test_activity_rc_fail_ignored(self):
        act = "mHomeProcess: ProcessRecord{9d1 1234:%s/u0a55}" % STOCK
        out = self.plan({HOME_Q: (0, ""), ACT: (1, act), CLAIM_Q: (0, STOCK + "/.M")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_NO_OTHER)]))

    def test_activity_not_package(self):
        out = self.plan({HOME_Q: (0, ""), ACT: (0, "mHomeProcess: ProcessRecord{1 2/3}"),
                         CLAIM_Q: (0, STOCK + "/.M")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_NO_OTHER)]))

    def test_activity_other_text_ignored(self):
        out = self.plan({HOME_Q: (0, ""), ACT: (0, "mFocusedApp: x %s/.M" % STOCK), CLAIM_Q: (1, "")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_ASK)]))

    def test_unknown_home_holds_known_launchers(self):
        out = self.plan({HOME_Q: (1, ""), ACT: (1, ""), CLAIM_Q: (1, "")}, [STOCK, "com.a.b", OLD, "com.mitv.tvhome"])
        self.assertEqual(out, (["com.a.b"], [(OLD, R_ASK), (STOCK, R_ASK), ("com.mitv.tvhome", R_ASK)]))

    def test_unknown_home_no_claim_lines(self):
        out = self.plan({HOME_Q: (1, ""), ACT: (1, ""), CLAIM_Q: (0, "No activities found\n")}, [STOCK])
        self.assertEqual(out, ([], [(STOCK, R_ASK)]))

    def test_unknown_home_only_launchers_listed(self):
        claims = "%s/.M\n%s/.H\ncom.android.tv.settings/.FallbackHome\n" % (STOCK, OLD)
        out = self.plan({HOME_Q: (1, ""), ACT: (1, ""), CLAIM_Q: (0, claims)}, [OLD, "com.a.b", STOCK])
        self.assertEqual(out, (["com.a.b"], [(OLD, R_NO_OTHER), (STOCK, R_NO_OTHER)]))

    def test_unknown_home_other_launcher_left(self):
        claims = "%s/.M\n%s/.H\n" % (STOCK, NEW)
        out = self.plan({HOME_Q: (1, ""), ACT: (1, ""), CLAIM_Q: (0, claims)}, [STOCK, "com.a.b"])
        self.assertEqual(out, ([STOCK, "com.a.b"], []))

    def test_unknown_home_no_launcher_listed(self):
        out = self.plan({HOME_Q: (1, ""), ACT: (1, ""), CLAIM_Q: (0, NEW + "/.H")}, ["com.a.b"])
        self.assertEqual(out, (["com.a.b"], []))

    def test_forced(self):
        out = self.plan({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, STOCK + "/.M")}, [STOCK], force=ALL)
        self.assertEqual(out, ([STOCK], []))
        self.assertEqual(self.sh.cmds, [])

    def test_home_asked_when_setup_forced_only(self):
        self.plan({}, ["com.a.b"], force=("setupwraith", "tvinput", "handlers"))
        self.assertEqual(self.sh.cmds[0], HOME_Q)


class HomeClaims(unittest.TestCase):
    def test_claims_parsed_sorted_unique(self):
        sh = Shell({CLAIM_Q: (0, "  b.c/.X\nnoise\na.b/.Y$Z\nb.c/.X\n")})
        self.assertEqual(guards._home_claims(sh), ["a.b/.Y$Z", "b.c/.X"])

    def test_claims_none(self):
        self.assertIsNone(guards._home_claims(Shell({CLAIM_Q: (1, "a.b/.X")})))
        self.assertIsNone(guards._home_claims(Shell({CLAIM_Q: (0, "nothing")})))


class Launchers(unittest.TestCase):
    def test_none(self):
        self.assertEqual(guards._launchers_in(None), set())

    def test_split_on_first_slash(self):
        self.assertEqual(guards._launchers_in(["com.a.b/.A/B"]), {"com.a.b"})

    def test_fallback_home_skipped(self):
        self.assertEqual(guards._launchers_in(["com.x.y/.FallbackHome", "com.z.w/.M"]), {"com.z.w"})

    def test_fallback_home_case_matters(self):
        self.assertEqual(guards._launchers_in(["com.x.y/.fallbackhome", "com.z.w/.FALLBACKHOME"]),
                         {"com.x.y", "com.z.w"})

    def test_fallback_home_must_end(self):
        self.assertEqual(guards._launchers_in(["com.x.y/.FallbackHomeX"]), {"com.x.y"})

    def test_factory_apps_skipped(self):
        claims = ["com.v.factorytest/.A", "com.v.Factory_Test/.A", "com.v.FACTORYMODE.app/.A", "com.v.factory/.A"]
        self.assertEqual(guards._launchers_in(claims), {"com.v.factory"})

    def test_skip_then_keep_going(self):
        self.assertEqual(guards._launchers_in(["com.v.factorytest/.A", "com.b.c/.M"]), {"com.b.c"})
        self.assertEqual(guards._launchers_in(["com.v.x/.FallbackHome", "com.b.c/.M"]), {"com.b.c"})

    def test_not_launchers(self):
        claims = [p + "/.A" for p in guards.NOT_LAUNCHERS] + ["com.b.c/.M"]
        self.assertEqual(guards._launchers_in(claims), {"com.b.c"})


class Inputs(unittest.TestCase):
    def plan(self, answers, pkgs):
        self.sh = Shell(answers)
        return guards.plan(list(pkgs), self.sh, force=NO_INPUT)

    def test_commands(self):
        self.plan({}, ["com.x.y", "com.z.w"])
        self.assertEqual(self.sh.cmds, [SDK, "dumpsys package com.x.y", "dumpsys package com.z.w"])

    def test_hardware_held(self):
        d = "  requested permissions:\n    android.permission.TV_INPUT_HARDWARE\n  install permissions:\n"
        answers = {"dumpsys package com.x.y": (0, d), "dumpsys package com.a.b": (0, "Unable to find")}
        self.assertEqual(self.plan(answers, ["com.x.y", "com.a.b"]),
                         (["com.a.b"], [("com.x.y", R_INPUT)]))

    def test_new_firmware_package_found(self):
        out = self.plan({"dumpsys package com.x.y": (0, "Package [com.x.y] (1):"), SDK: (0, " 30\n")}, ["com.x.y"])
        self.assertEqual(out, (["com.x.y"], []))

    def test_unreadable_sdk(self):
        out = self.plan({"dumpsys package com.x.y": (0, "Package [com.x.y] (1):"), SDK: (0, "abc")}, ["com.x.y"])
        self.assertEqual(out, ([], [("com.x.y", R_FIRMWARE)]))

    def test_failed_dumpsys_skipped_and_next_checked(self):
        out = self.plan({"dumpsys package com.x.y": (1, "hung system process"),
                         "dumpsys package com.z.w": (0, "hung system process")}, ["com.x.y", "com.z.w"])
        self.assertEqual(out, (["com.x.y"], [("com.z.w", R_RESTART)]))

    def test_forced(self):
        out = self.plan({"dumpsys package com.x.y": (0, "hung system process")}, [])
        self.assertEqual(out, ([], []))
        sh = Shell({"dumpsys package com.x.y": (0, "hung system process")})
        self.assertEqual(guards.plan(["com.x.y"], sh, force=ALL), (["com.x.y"], []))


class Handlers(unittest.TestCase):
    def plan(self, answers, pkgs, force=NO_HANDLERS):
        self.sh = Shell(answers)
        return guards.plan(list(pkgs), self.sh, force=force)

    def test_held_in_order(self):
        out = self.plan({IN_Q: (0, "  com.tv.z/.A\n  com.tv.live/.Main\nNo activities\n"),
                         SET_Q: (0, "com.tv.set/.S\n  com.tv.live/.Other\n")},
                        ["com.a.b", "com.tv.z", "com.tv.set", "com.tv.live"])
        self.assertEqual(out, (["com.a.b"], [("com.tv.live", R_OPENS_INPUTS), ("com.tv.z", R_OPENS_INPUTS),
                                             ("com.tv.set", R_OPENS_SETTINGS)]))
        self.assertEqual(self.sh.cmds, [IN_Q, SET_Q])

    def test_unlisted_handlers_ignored(self):
        self.assertEqual(self.plan({IN_Q: (0, "com.tv.live/.M")}, ["com.a.b"]), (["com.a.b"], []))

    def test_names_need_a_dot(self):
        self.assertEqual(self.plan({SET_Q: (0, "settings/.S\n1com.a.b/.S\n")}, ["com.a.b"]), (["com.a.b"], []))

    def test_forced(self):
        self.assertEqual(self.plan({IN_Q: (0, "com.a.b/.M")}, ["com.a.b"], force=ALL), (["com.a.b"], []))
        self.assertEqual(self.sh.cmds, [])


class Section(unittest.TestCase):
    S = "requested permissions:"

    def test_missing(self):
        self.assertEqual(guards._section("abc", self.S), "")

    def test_at_start(self):
        self.assertEqual(guards._section(self.S + " A", self.S), self.S + " A")

    def test_first_of_two(self):
        d = "x " + self.S + " A install permissions: " + self.S + " B"
        self.assertEqual(guards._section(d, self.S), self.S + " A ")

    def test_ends_at_runtime(self):
        self.assertEqual(guards._section("z" + self.S + " A runtime permissions: B", self.S), self.S + " A ")

    def test_ends_at_user(self):
        self.assertEqual(guards._section(self.S + " A\nUser 10: B", self.S), self.S + " A\n")

    def test_user_case_matters(self):
        self.assertEqual(guards._section(self.S + " A user 0: B", self.S), self.S + " A user 0: B")

    def test_end_inside_start_ignored(self):
        self.assertEqual(guards._section("install permissions: X", "install permissions:"), "install permissions: X")


class TvInput(unittest.TestCase):
    def test_requested(self):
        self.assertEqual(guards._tv_input("p", "requested permissions:\n TV_INPUT_HARDWARE\n", 0), R_INPUT)
        self.assertEqual(guards._tv_input("p", "requested permissions:\n X\ninstall permissions: TV_INPUT_HARDWARE", 0),
                         "")

    def test_granted(self):
        self.assertEqual(guards._tv_input("p", "grantedPermissions:\n android.permission.TV_INPUT_HARDWARE\n", 0),
                         R_INPUT)
        self.assertEqual(guards._tv_input("p", "grantedPermissions:\n x\nUser 0: TV_INPUT_HARDWARE", 0), "")
        self.assertEqual(guards._tv_input("p", "x grantedPermissions: tv_input_hardware", 0), "")

    def test_service_table(self):
        d = "Service Resolver Table:\n android.media.tv.TvInputService"
        self.assertEqual(guards._tv_input("p", d, 0), R_INPUT)
        self.assertEqual(guards._tv_input("p", "Service Resolver Table:\n x", 0), "")
        self.assertEqual(guards._tv_input("p", "service resolver table: android.media.tv.TvInputService", 30),
                         R_FIRMWARE)

    def test_unable_to_find(self):
        self.assertEqual(guards._tv_input("p", "Unable to find package: p", 0), "")
        self.assertEqual(guards._tv_input("p", "unable to find", 0), R_FIRMWARE)

    def test_hung(self):
        self.assertEqual(guards._tv_input("p", "x hung system process", 0), R_RESTART)
        self.assertEqual(guards._tv_input("p", "HUNG SYSTEM PROCESS", 99), R_FIRMWARE)

    def test_package_and_sdk(self):
        self.assertEqual(guards._tv_input("a.b", "Package [a.b] (1):", 23), "")
        self.assertEqual(guards._tv_input("a.b", "Package [a.b] (1):", 22), R_FIRMWARE)
        self.assertEqual(guards._tv_input("a.b", "Package [a.c] (1):", 30), R_FIRMWARE)
        self.assertEqual(guards._tv_input("a.b", "package [a.b]", 30), R_FIRMWARE)
        self.assertEqual(guards._tv_input("a.b", "", 30), R_FIRMWARE)


# ---------- fuzzing ----------

# mutmut reruns tests in one process with new TestCase objects; the fuzz tests keep no state between runs.
ONE_RUNNER = [HealthCheck.differing_executors]

NAMES = [STOCK, OLD, NEW, guards.SETUP, "com.mitv.tvhome", "com.a.b", "com.tv.live", "com.x.factorytest",
         "com.android.tv.settings", "com.android.providers.calendar"]
SNIPPETS = ["cname=com.google.android.tungsten.setupwraith", "cname=android", "hung system process",
            "Unable to find", "Service Resolver Table:\n android.media.tv.TvInputService",
            "requested permissions:\n TV_INPUT_HARDWARE\ninstall permissions:", "grantedPermissions: TV_INPUT_HARDWARE",
            "android/com.android.internal.app.ResolverActivity", "30", "22", "abc",
            "mHomeProcess: ProcessRecord{1 2:%s/u0a1}" % STOCK, "Package [com.a.b]", "x.FallbackHome"]
OUT = st.one_of(st.text(max_size=40), st.sampled_from(SNIPPETS),
                st.lists(st.sampled_from(NAMES), max_size=4).map(lambda ps: "\n".join("  %s/.A" % p for p in ps)))
PKG = st.one_of(st.sampled_from(NAMES), st.from_regex(r"[a-z]{1,3}(\.[a-z]{1,3}){1,2}", fullmatch=True))
FORCE = st.lists(st.sampled_from(ALL), unique=True)


def fuzz_shell(data):
    def shell(cmd):
        assert isinstance(cmd, str)
        return data.draw(st.sampled_from([0, 0, 1])), data.draw(OUT)
    return shell


class Fuzz(unittest.TestCase):
    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.lists(PKG, max_size=8, unique=True), FORCE, st.data())
    def test_plan_splits_list(self, pkgs, force, data):
        assume(not guards.core_packages(pkgs))
        safe, held = guards.plan(pkgs, fuzz_shell(data), force=force)
        self.assertEqual(collections.Counter(safe + [p for p, _ in held]), collections.Counter(pkgs))
        self.assertTrue({why for _, why in held} <= REASONS)
        self.assertEqual(safe, [p for p in pkgs if p in safe])

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.lists(PKG, max_size=8, unique=True), st.data())
    def test_forcing_more_never_holds_more(self, pkgs, data):
        assume(not guards.core_packages(pkgs))
        answers = {}

        def shell(cmd):
            if cmd not in answers:
                answers[cmd] = (data.draw(st.sampled_from([0, 1])), data.draw(OUT))
            return answers[cmd]
        safe_none, _ = guards.plan(pkgs, shell)
        safe_all, held_all = guards.plan(pkgs, shell, force=ALL)
        self.assertEqual((safe_all, held_all), (pkgs, []))
        self.assertTrue(set(safe_none) <= set(pkgs))

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.lists(st.text(max_size=20), min_size=1, max_size=5))
    def test_names_checked_first(self, pkgs):
        sh = Shell()
        bad = [p for p in pkgs if not PKG_RE.match(p)]
        core = guards.core_packages([p for p in pkgs if PKG_RE.match(p)])
        if bad:
            with self.assertRaises(guards.CoreRefusal) as e:
                guards.plan(pkgs, sh, force=ALL)
            self.assertEqual(str(e.exception), "not a package name: " + ", ".join(bad))
        elif core:
            with self.assertRaises(guards.CoreRefusal):
                guards.plan(pkgs, sh, force=ALL)
        else:
            self.assertEqual(guards.plan(pkgs, sh, force=ALL), (pkgs, []))
        self.assertEqual(sh.cmds, [])

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.from_regex(PKG_RE, fullmatch=True))
    def test_core_matches_regex(self, p):
        self.assertEqual(guards.core_packages([p]),
                         [p] if guards.CORE_RE.match(p) and not guards.CORE_OK.match(p) else [])

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.text(max_size=120), st.text(max_size=12), st.integers(min_value=-5, max_value=40))
    def test_tv_input_any_text(self, d, p, sdk):
        self.assertIn(guards._tv_input(p, d, sdk), REASONS | {""})

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.text(max_size=80), st.sampled_from(["requested permissions:", "grantedPermissions:"]),
           st.text(max_size=40))
    def test_section_is_a_slice(self, before, start, after):
        d = before.replace(start, "") + start + after
        s = guards._section(d, start)
        self.assertTrue(s.startswith(start))
        self.assertTrue(d.find(s) == d.find(start))
        self.assertNotRegex(s[len(start):], r"(install|runtime) permissions:|User [0-9]+:")

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.lists(st.tuples(st.sampled_from(NAMES + ["com.v.FactoryMode"]),
                              st.sampled_from([".M", ".FallbackHome", ".X$Y"])), max_size=6))
    def test_launchers_subset(self, pairs):
        out = guards._launchers_in(["%s/%s" % pa for pa in pairs])
        self.assertTrue(out <= {p for p, _ in pairs})
        self.assertFalse(out & guards.NOT_LAUNCHERS)
        self.assertFalse(any(re.search("factory", p, re.I) for p in out))
        for p, a in pairs:
            if a != ".FallbackHome" and p not in guards.NOT_LAUNCHERS and "factory" not in p.lower():
                self.assertIn(p, out)

    @settings(derandomize=True, deadline=None, max_examples=200, suppress_health_check=ONE_RUNNER)
    @given(st.text(max_size=200), st.sampled_from([0, 1]))
    def test_home_claims_any_text(self, out, rc):
        claims = guards._home_claims(lambda cmd: (rc, out))
        if claims is not None:
            self.assertEqual(claims, sorted(set(claims)))
            self.assertTrue(all("/" in c for c in claims))


class Bugs(unittest.TestCase):
    def test_duplicate_home_owner_fully_held(self):
        sh = Shell({HOME_Q: (0, STOCK + "/.M"), CLAIM_Q: (0, STOCK + "/.M")})
        safe, held = guards.plan([STOCK, STOCK], sh, force=NO_HOME)
        self.assertNotIn(STOCK, safe)
        self.assertEqual([p for p, _ in held], [STOCK])

    def test_duplicates_kept_once_in_order(self):
        safe, held = guards.plan(["b.b", "a.a", "b.b", "c.c", "a.a"], Shell(), force=ALL)
        self.assertEqual((safe, held), (["b.b", "a.a", "c.c"], []))

    def test_trailing_newline_refused(self):
        with self.assertRaises(guards.CoreRefusal):
            guards.plan(["com.a.b\n"], Shell(), force=ALL)


if __name__ == "__main__":
    unittest.main()
