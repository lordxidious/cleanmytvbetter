"""Settings, saved devices and profiles, kept as JSON in the data folder. Writes go through a temp file."""
import json
import os
import threading

from . import paths

DEFAULTS = {
    "update_lists": True, "weekly_check": True, "check_day": "Sunday", "check_time": "09:00",
    "notify": True, "check_updates": True, "ai_helper": "claude", "local_model": "",
    "options": {"launcher": "cleanyourtv", "ads": True, "telemetry": True, "preinstalled": False,
                "adguard_dns": True},
}
_lock = threading.RLock()   # held for each whole read-change-write, so two saves at once never lose a change


def _file(name):
    return os.path.join(paths.data_dir(), name)


def load(name, default):
    # Under the lock too: on Windows a file being read cannot be replaced, and a read during a replace fails.
    try:
        with _lock, open(_file(name), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def save(name, data):
    with _lock:
        tmp = _file(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1, sort_keys=True)
        os.replace(tmp, _file(name))


def settings():
    s = dict(DEFAULTS)
    s.update(load("settings.json", {}))
    opts = s.get("options")
    s["options"] = dict(DEFAULTS["options"], **(opts if isinstance(opts, dict) else {}))
    return s


def set_settings(changes):
    with _lock:
        s = settings()
        for k, v in (changes or {}).items():
            if k in DEFAULTS:
                s[k] = v
        save("settings.json", s)
        return s


def devices():
    return load("devices.json", [])


def remember_device(serial, brand, model, ip):
    with _lock:
        import time
        devs = [d for d in devices() if d.get("serial") != serial]
        devs.insert(0, {"serial": serial, "brand": brand, "model": model, "ip": ip,
                        "cleaned": time.strftime("%Y-%m-%d"), "status": "All Still Off"})
        save("devices.json", devs)
        return devs


def set_device_status(serial, status):
    with _lock:
        devs = devices()
        for d in devs:
            if d.get("serial") == serial:
                d["status"] = status
        save("devices.json", devs)


def forget_device(serial):
    with _lock:
        save("devices.json", [d for d in devices() if d.get("serial") != serial])
        answers = volume_answers()
        if answers.pop(serial, None) is not None:
            save("volume.json", answers)


def volume_answers():
    """{serial: "yes" or "no"}: the answer to Did The Volume Change? for each streaming box."""
    return load("volume.json", {})


def set_volume_answer(serial, answer):
    with _lock:
        answers = volume_answers()
        answers[serial] = answer
        save("volume.json", answers)


def profiles():
    return load("profiles.json", {})


def save_profile(name, options):
    with _lock:
        p = profiles()
        p[name] = options
        save("profiles.json", p)
        return p
