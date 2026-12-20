"""Cleaning and restore. Before the first change reaches the TV, the state of every package the run touches
is saved, so Restore puts back exactly what was there (as CleanYourTV's recovery record does)."""
import json
import os
import time


class Record:
    """What a TV looked like before cleaning: package -> "enabled" or "disabled". One file per TV, kept in
    the app's data folder. The first record wins: a retry after a half-finished run never overwrites it."""

    def __init__(self, folder, serial):
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in serial) or "tv"
        self.path = os.path.join(folder, safe + ".json")
        self.states = {}
        self.off = set()                    # packages this app turned off, so Check Again knows what came back
        self.saved = None
        if os.path.isfile(self.path):
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            self.states, self.saved = data.get("states", {}), data.get("saved")
            self.off = set(data.get("off", []))

    def add(self, pkgs, enabled, installed):
        """Record pkgs not yet recorded, with their state now. Returns the names newly recorded."""
        new = []
        for p in pkgs:
            if p in self.states or p not in installed:
                continue
            self.states[p] = "enabled" if p in enabled else "disabled"
            new.append(p)
        return new

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.saved = self.saved or time.strftime("%Y-%m-%d %H:%M:%S")
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"saved": self.saved, "states": self.states, "off": sorted(self.off)}, f, indent=1, sort_keys=True)
        os.replace(tmp, self.path)


def clean(adb, pkgs, record, progress=lambda pkg, status, detail: None):
    """Turn off pkgs one at a time and report each. Returns {pkg: (status, detail)} where status is
    "off", "failed" or "missing". The record is saved before the first package is touched."""
    installed = set(adb.packages() or [])
    enabled = adb.packages("-e")
    if not installed or enabled is None:
        raise RuntimeError("The TV did not list its apps. Nothing was changed.")
    enabled = set(enabled)
    record.add(pkgs, enabled, installed)
    record.save()
    result = {}
    for p in pkgs:
        if p not in installed:
            result[p] = ("missing", "Not On This TV")
        elif p not in enabled:
            result[p] = ("off", "Already Off")
        else:
            progress(p, "working", "")
            ok, out = adb.disable(p)
            result[p] = ("off", "") if ok else ("failed", _reason(out))
        progress(p, *result[p])
    still_on = set(adb.packages("-e") or [])
    for p, (status, _) in list(result.items()):
        if status == "off" and p in still_on:
            result[p] = ("failed", "Turned Back On By The TV")
            progress(p, *result[p])
    record.off |= {p for p, (status, detail) in result.items() if status == "off" and detail != "Already Off"}
    record.save()
    return result


def came_back(record, enabled):
    """Packages this app turned off that the TV has turned back on."""
    return sorted(p for p in record.off if p in enabled)


def restore(adb, record, only=None, progress=lambda pkg, status, detail: None):
    """Put recorded packages back to their saved state (all of them, or only those in only)."""
    disabled = adb.packages("-d")
    if disabled is None:
        raise RuntimeError("The TV did not list its apps. Nothing was changed.")
    disabled = set(disabled)
    result = {}
    for p, state in sorted(record.states.items()):
        if only is not None and p not in only:
            continue
        if state == "enabled" and p in disabled:
            ok, out = adb.enable(p)
            result[p] = ("on", "") if ok else ("failed", _reason(out))
        else:
            result[p] = ("on" if state == "enabled" else "off", "Already As Saved")
        if state == "enabled" and result[p][0] == "on":
            record.off.discard(p)
        progress(p, *result[p])
    record.save()
    return result


def _reason(out):
    low = (out or "").lower()
    if "securityexception" in low or "cannot disable" in low or "not allowed" in low or "protected" in low:
        return "Not Allowed By TV"
    if "unknown package" in low or "not found" in low:
        return "Not On This TV"
    return "TV Refused"
