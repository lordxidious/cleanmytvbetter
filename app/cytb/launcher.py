"""Puts a new home screen on the TV the way CleanYourTV's build-and-install script does: install, start, make it
Home, check that Home really landed on it, and roll back to the stock launcher if it did not.
Also sets AdGuard Private DNS."""
from .guards import HOME_QUERY

CYT_PKG = "com.gathin.tvhome"
CYT_HOME = CYT_PKG + "/com.gathin.tvhome.MainActivity"
ADGUARD = "dns.adguard-dns.com"           # AdGuard's default filtering server (adguard-dns.io/public-dns.html)
PLAY = {"flauncher": "me.efesser.flauncher", "projectivy": "com.spocky.projengmenu"}


def current_home(adb):
    rc, out = adb.shell(HOME_QUERY)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()] if rc == 0 else []
    return lines[-1] if lines else ""


def install_cyt(adb, apk_path):
    """Install the bundled CleanYourTV launcher and make it Home. Returns (ok, reason)."""
    stock = current_home(adb)
    ok, out = adb.install(apk_path)
    if not ok:
        return False, "Install Refused: " + out[-120:]
    rc, out = adb.shell("am start -W -n " + CYT_HOME)
    if "Status: ok" not in out or out.lower().startswith("error"):
        return False, "New Launcher Did Not Start"
    adb.shell("pm grant %s android.permission.ACCESS_FINE_LOCATION" % CYT_PKG)
    rc, out = adb.shell("cmd package set-home-activity --user 0 " + CYT_HOME)
    home = current_home(adb)
    if home.startswith(CYT_PKG + "/"):
        return True, ""
    if stock and "/" in stock:                         # roll back: Home goes back to what it was
        adb.shell("cmd package set-home-activity --user 0 " + stock)
    return False, "Home Did Not Switch To The New Launcher"


def open_play_store(adb, which):
    """FLauncher and Projectivy are installed from Google Play on the TV itself."""
    pkg = PLAY[which]
    rc, out = adb.shell("am start -a android.intent.action.VIEW -d market://details?id=" + pkg)
    return rc == 0 and "Error" not in out


def set_adguard(adb, on=True):
    if on:
        adb.shell("settings put global private_dns_specifier " + ADGUARD)
        rc, _ = adb.shell("settings put global private_dns_mode hostname")
    else:
        rc, _ = adb.shell("settings put global private_dns_mode opportunistic")
    return rc == 0


def home_memory_kb(adb, home_pkg):
    """The home screen's memory use (total PSS, in KB) from dumpsys meminfo, or 0 when it cannot be read."""
    import re
    rc, out = adb.shell("dumpsys meminfo " + home_pkg, timeout=30)
    m = re.search(r"TOTAL PSS:\s*([0-9][0-9,]*)", out) or re.search(r"^\s*TOTAL\s+([0-9][0-9,]*)", out, re.M)
    return int(m.group(1).replace(",", "")) if rc == 0 and m else 0
