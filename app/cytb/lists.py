"""Reads CleanYourTV's tested lists (examples/<model>/debloat.txt with tv.json) and finds the one for a TV."""
import json
import os
import re

PKG_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+\Z")


class ListError(ValueError):
    pass


def parse(text):
    """Package names from a debloat.txt: comments and blank lines dropped, one name per line.
    Raises ListError when a line is not a package name or no names are left (as disable.sh refuses)."""
    if text.startswith("﻿"):
        text = text[1:]
    pkgs, bad = [], []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        name = line.split()[0]
        (pkgs if PKG_RE.match(name) else bad).append(name)
    if bad:
        raise ListError("not a package name: " + ", ".join(bad))
    if not pkgs:
        raise ListError("no package names in the list")
    seen, out = set(), []
    for p in pkgs:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


ADS = ("adservice", "advert", "sponsor", "promo", "recommend", "acr", "demo", "channel", "shopping",
       "autoinstall", "auto-install", "retail", "signage", "sticker", "banner", "offer", "clickad", " ad ", " ads ")
TELEMETRY = ("feedback", "telemetry", "tracking", "tracker", "analytics", "metric", "consent", "logger", "report",
             "usage", "federated", "personaliz", "personalis", "stats", "crash", "diagnos", "rlz", "ping")


def notes(text):
    """{package: its note} from a debloat.txt: the comment on the package's own line."""
    out = {}
    for raw in text.lstrip("\ufeff").splitlines():
        body, _, note = raw.partition("#")
        name = body.strip().split()[0] if body.strip() else ""
        if name and PKG_RE.match(name):
            out[name] = note.strip()
    return out


def category(pkg, note):
    """"ads", "telemetry" or "preinstalled", sorted by the package's name and its note in the tested list."""
    text = " %s %s " % (re.sub(r"[^a-z0-9-]+", " ", (note or "").lower()), pkg.lower().replace(".", " "))
    if any(k in text for k in TELEMETRY):
        return "telemetry"
    if any(k in text for k in ADS):
        return "ads"
    return "preinstalled"


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def index(examples_dir):
    """[(folder, tv text, path to debloat.txt)] for every folder that has a debloat.txt."""
    out = []
    if not os.path.isdir(examples_dir):
        return out
    for name in sorted(os.listdir(examples_dir)):
        folder = os.path.join(examples_dir, name)
        lst = os.path.join(folder, "debloat.txt")
        if not os.path.isfile(lst):
            continue
        tv = ""
        try:
            with open(os.path.join(folder, "tv.json"), encoding="utf-8") as f:
                tv = json.load(f).get("tv", "")
        except (OSError, ValueError):
            pass
        out.append((name, tv, lst))
    return out


def find(examples_dir, model):
    """The tested list for a TV whose ro.product.model is model: (folder, tv text, path), or None.
    A folder matches when the model appears whole in its name or its tv text. Short or empty model
    names (under 4 characters) never match, so a list is never applied on a guess."""
    m = _norm(model)
    if len(m) < 4:
        return None
    hits = [e for e in index(examples_dir) if m in _norm(e[0]) or m in _norm(e[1])]
    return hits[0] if len(hits) == 1 else None
