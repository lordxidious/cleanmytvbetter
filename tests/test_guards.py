import unittest

from app.cytb import guards

STOCK = "com.google.android.apps.tv.launcherx"
NEW = "tv.cleanyour.launcher"
HOME_Q = guards.HOME_QUERY
CLAIM_Q = guards.CLAIM_QUERY


def shell_from(answers):
    def shell(cmd):
        return answers.get(cmd, (0, ""))
    return shell


class Core(unittest.TestCase):
    def test_core_package_refuses_whole_list(self):
        with self.assertRaises(guards.CoreRefusal):
            guards.plan(["com.a.b", "com.android.location.fused"], shell_from({}))

    def test_allowed_providers_pass(self):
        safe, held = guards.plan(["com.android.providers.calendar"], shell_from({}), force=("home", "tvinput", "handlers"))
        self.assertEqual(safe, ["com.android.providers.calendar"])


class Setup(unittest.TestCase):
    def test_setupwraith_held_when_it_owns_wifi(self):
        sh = shell_from({"dumpsys wifi": (0, "Network cname=com.google.android.tungsten.setupwraith x")})
        safe, held = guards.plan([guards.SETUP, "com.a.b"], sh, force=("home",))
        self.assertNotIn(guards.SETUP, safe)
        self.assertEqual(held[0][0], guards.SETUP)

    def test_setupwraith_held_when_wifi_unreadable(self):
        safe, _ = guards.plan([guards.SETUP], shell_from({"dumpsys wifi": (1, "")}), force=("home",))
        self.assertEqual(safe, [])

    def test_setupwraith_allowed_when_other_owner(self):
        sh = shell_from({"dumpsys wifi": (0, "cname=android")})
        safe, _ = guards.plan([guards.SETUP], sh, force=("home", "tvinput", "handlers"))
        self.assertEqual(safe, [guards.SETUP])


class Home(unittest.TestCase):
    def test_stock_home_held_when_no_other_launcher(self):
        sh = shell_from({HOME_Q: (0, STOCK + "/.MainActivity\n"), CLAIM_Q: (0, "  %s/.MainActivity\n" % STOCK)})
        safe, held = guards.plan([STOCK], sh, force=("tvinput", "handlers"))
        self.assertEqual(safe, [])
        self.assertIn("No Other Home Screen", held[0][1])

    def test_stock_home_allowed_once_new_launcher_answers(self):
        sh = shell_from({HOME_Q: (0, STOCK + "/.M\n"), CLAIM_Q: (0, "%s/.M\n%s/.Home\n" % (STOCK, NEW))})
        safe, _ = guards.plan([STOCK], sh, force=("tvinput", "handlers"))
        self.assertEqual(safe, [STOCK])

    def test_setup_app_taking_home_holds_stock(self):
        claims = "%s/.M\n%s/.Home\n%s/.RecoveryActivity\n" % (STOCK, NEW, guards.SETUP)
        sh = shell_from({HOME_Q: (0, STOCK + "/.M\n"), CLAIM_Q: (0, claims)})
        safe, held = guards.plan([STOCK], sh, force=("tvinput", "handlers"))
        self.assertEqual(safe, [])

    def test_fallback_home_and_settings_are_not_launchers(self):
        claims = "%s/.M\ncom.android.tv.settings/.FallbackHome\ncom.android.settings/.FallbackHome\n" % STOCK
        sh = shell_from({HOME_Q: (0, STOCK + "/.M\n"), CLAIM_Q: (0, claims)})
        safe, _ = guards.plan([STOCK], sh, force=("tvinput", "handlers"))
        self.assertEqual(safe, [])

    def test_unknown_home_and_no_claims_holds_known_launchers(self):
        sh = shell_from({HOME_Q: (1, ""), "dumpsys activity": (1, ""), CLAIM_Q: (1, "")})
        safe, _ = guards.plan([STOCK, "com.a.b"], sh, force=("tvinput", "handlers"))
        self.assertEqual(safe, ["com.a.b"])


class Inputs(unittest.TestCase):
    def test_tv_input_hardware_held(self):
        d = "Packages:\n  requested permissions:\n    android.permission.TV_INPUT_HARDWARE\n  install permissions:\n"
        sh = shell_from({"dumpsys package com.mtk.tv": (0, d), "getprop ro.build.version.sdk": (0, "30")})
        safe, held = guards.plan(["com.mtk.tv"], sh, force=("home", "handlers"))
        self.assertEqual(safe, [])

    def test_permission_outside_requested_block_ignored(self):
        d = "  requested permissions:\n    android.permission.INTERNET\n  install permissions:\n    TV_INPUT_HARDWARE\n"
        sh = shell_from({"dumpsys package com.x.y": (0, d)})
        safe, _ = guards.plan(["com.x.y"], sh, force=("home", "handlers"))
        self.assertEqual(safe, ["com.x.y"])

    def test_hung_dumpsys_held(self):
        sh = shell_from({"dumpsys package com.x.y": (0, "Service dumps disabled due to hung system process")})
        safe, _ = guards.plan(["com.x.y"], sh, force=("home", "handlers"))
        self.assertEqual(safe, [])

    def test_unreadable_old_firmware_held(self):
        sh = shell_from({"dumpsys package com.x.y": (0, "Package [com.x.y] (abc):"),
                         "getprop ro.build.version.sdk": (0, "21")})
        safe, _ = guards.plan(["com.x.y"], sh, force=("home", "handlers"))
        self.assertEqual(safe, [])


class Handlers(unittest.TestCase):
    def test_input_and_settings_openers_held(self):
        q = "cmd package query-activities --brief"
        sh = shell_from({q + " -a android.intent.action.VIEW -t vnd.android.cursor.item/channel": (0, "  com.tv.live/.Main\n"),
                         q + " -a android.settings.SETTINGS": (0, "  com.tv.settings2/.S\n")})
        safe, held = guards.plan(["com.tv.live", "com.tv.settings2", "com.a.b"], sh, force=("home", "tvinput"))
        self.assertEqual(safe, ["com.a.b"])
        self.assertEqual(len(held), 2)


if __name__ == "__main__":
    unittest.main()
