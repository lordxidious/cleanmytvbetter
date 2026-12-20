"""The safety checks CleanYourTV's tools/disable.sh makes before a list reaches the TV, carried over as they are.
plan() returns the packages that are safe to turn off and, for every one held back, the reason."""
import re

from .lists import PKG_RE

CORE_RE = re.compile(
    r"^(android|android\.ext\.(services|shared)|com\.(google\.)?android\.sdksandbox|com\.android\.location\.fused"
    r"|com\.android\.systemui|com\.android\.shell|com\.android\.phone|com\.android\.settings|com\.android\.tv\.settings"
    r"|com\.(google\.)?android\.(permissioncontroller|packageinstaller|ext\.services|ext\.shared|modulemetadata)"
    r"|com\.google\.android\.overlay\.modules.*|com\.android\.providers\..*|com\.cltv\.mal"
    r"|com\.mediatek\.(tis|tv\.service|tv\.agent))$")
CORE_OK = re.compile(r"^com\.android\.providers\.(calendar|contacts|userdictionary|blockednumber)$")
SETUP = "com.google.android.tungsten.setupwraith"
KNOWN_LAUNCHERS = ("com.google.android.tvlauncher", "com.google.android.apps.tv.launcherx",
                   "com.google.android.leanbacklauncher", "com.mitv.tvhome")
NOT_LAUNCHERS = {SETUP, "com.android.tv.settings", "com.android.settings", "com.android.provision"}
HOME_QUERY = "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
CLAIM_QUERY = "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
COMP_RE = re.compile(r"^\s*([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)")
NAME_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/")


class CoreRefusal(ValueError):
    """The list turns off packages a TV may not boot without. Nothing is sent to the TV."""


def core_packages(pkgs):
    return [p for p in pkgs if CORE_RE.match(p) and not CORE_OK.match(p)]


def _home_claims(shell):
    rc, out = shell(CLAIM_QUERY)
    if rc != 0:
        return None
    claims = sorted({"%s/%s" % m.groups() for m in map(COMP_RE.match, out.splitlines()) if m})
    return claims or None


def _launchers_in(claims):
    out = set()
    for c in claims or ():
        pkg, act = c.split("/", 1)
        if act.endswith("FallbackHome") or re.search(r"factorytest|factory_test|factorymode", pkg, re.I):
            continue
        if pkg not in NOT_LAUNCHERS:
            out.add(pkg)
    return out


def plan(pkgs, shell, force=()):
    """(safe, held) for a list. shell(cmd) -> (exit code, output) runs one command on the TV.
    held is [(package, reason)]. force may hold "setupwraith", "home", "tvinput", "handlers": the same
    overrides as disable.sh's FORCE_SETUPWRAITH, FORCE_HOME, TVINPUT_ALLOW and HANDLERS_ALLOW."""
    pkgs = list(pkgs)
    bad = [p for p in pkgs if not PKG_RE.match(p)]
    if bad:
        raise CoreRefusal("not a package name: " + ", ".join(bad))
    pkgs = list(dict.fromkeys(pkgs))     # a name listed twice would keep its second copy past a hold
    core = core_packages(pkgs)
    if core:
        raise CoreRefusal("the list turns off core Android or TV packages: " + ", ".join(core))
    held = []

    def hold(p, why):
        if p in pkgs:
            pkgs.remove(p)
            held.append((p, why))

    # Setup app: it owns the Wi-Fi saved during first-run setup; turned off, the TV drops off Wi-Fi.
    if SETUP in pkgs and "setupwraith" not in force:
        rc, wifi = shell("dumpsys wifi")
        owners = re.findall(r"cname=(\S+)", wifi) if rc == 0 else []
        if not owners:
            hold(SETUP, "Could Not Check Who Owns The Saved Wi-Fi")
        elif any("setupwraith" in o for o in owners):
            hold(SETUP, "Owns The Saved Wi-Fi Network")

    # Home: never leave the TV with nothing to answer the Home button.
    if pkgs and "home" not in force:
        rc, out = shell(HOME_QUERY)
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()] if rc == 0 else []
        home = lines[-1].split("/")[0] if lines else ""
        if not PKG_RE.match(home or "") or home == "android":
            rc2, act = shell("dumpsys activity")
            m = re.search(r"mHomeProcess:.*[: ]([A-Za-z0-9_.]+)/[A-Za-z0-9_.]+", act) if rc2 == 0 else None
            home = m.group(1) if m and PKG_RE.match(m.group(1)) else ""
        if home:
            if home in pkgs:
                claims = _home_claims(shell) or []
                others = _launchers_in(claims) - {home} - set(pkgs)
                setup_home = any(c.startswith(SETUP + "/") for c in claims) and SETUP not in pkgs
                if not others:
                    hold(home, "Owns Home And No Other Home Screen Is Ready")
                elif setup_home:
                    hold(home, "Owns Home And The Setup App Would Take Over Home")
        else:
            claims = _home_claims(shell)
            if claims is not None:
                launchers = _launchers_in(claims)
                listed = [p for p in pkgs if p in launchers]
                if listed and not (launchers - set(pkgs)):
                    for p in listed:
                        hold(p, "No Other App Could Answer Home")
            else:
                for p in KNOWN_LAUNCHERS:
                    hold(p, "Could Not Ask The TV Which Apps Answer Home")

    # Inputs: the software layer under HDMI, AV and the tuner.
    if pkgs and "tvinput" not in force:
        rc, sdk = shell("getprop ro.build.version.sdk")
        try:
            sdk = int(sdk.strip())
        except ValueError:
            sdk = 0
        for p in list(pkgs):
            rc, d = shell("dumpsys package " + p)
            if rc != 0:
                continue
            verdict = _tv_input(p, d, sdk)
            if verdict:
                hold(p, verdict)

    # Apps the TV opens its inputs and Settings with.
    if pkgs and "handlers" not in force:
        q = "cmd package query-activities --brief"
        _, inputs = shell(q + " -a android.intent.action.VIEW -t vnd.android.cursor.item/channel")
        _, settings = shell(q + " -a android.settings.SETTINGS")
        for p in sorted({m.group(1) for m in map(NAME_RE.match, inputs.splitlines()) if m}):
            hold(p, "Opens The TV's Inputs")
        for p in sorted({m.group(1) for m in map(NAME_RE.match, settings.splitlines()) if m}):
            hold(p, "Opens Settings")
    return pkgs, held


def _section(d, start):
    i = d.find(start)
    if i < 0:
        return ""
    rest = d[i:]
    m = re.search(r"(install|runtime) permissions:|User [0-9]+:", rest[len(start):])
    return rest[:len(start) + m.start()] if m else rest


def _tv_input(p, d, sdk):
    """Why p is held back by the input check, or "" when it may be turned off."""
    if "requested permissions:" in d:
        return "Drives The HDMI, AV Or Tuner Inputs" if "TV_INPUT_HARDWARE" in _section(d, "requested permissions:") else ""
    if "grantedPermissions:" in d:
        return "Drives The HDMI, AV Or Tuner Inputs" if "TV_INPUT_HARDWARE" in _section(d, "grantedPermissions:") else ""
    if "Service Resolver Table:" in d:
        return "Drives The HDMI, AV Or Tuner Inputs" if "android.media.tv.TvInputService" in d else ""
    if "Unable to find" in d:
        return ""
    if "hung system process" in d:
        return "TV Must Restart Before This Can Be Checked"
    if ("Package [%s]" % p) in d and sdk >= 23:
        return ""
    return "Input Check Cannot Be Read On This Firmware"
