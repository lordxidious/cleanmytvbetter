"""A stand-in for Google's adb, for the e2e tests: it answers like a real TV, from a JSON state file.

The app runs it in place of adb.exe when CYTB_ADB names fake_adb.cmd (Windows) or fake_adb (macOS, Linux).
CYTB_FAKE_STATE names the state file. Every command it was sent is added to the state's "log"."""
import contextlib
import json
import os
import socket
import struct
import sys
import time

HOME_QUERY = "cmd package resolve-activity --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
CLAIM_QUERY = "cmd package query-activities --brief -a android.intent.action.MAIN -c android.intent.category.HOME"
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")


@contextlib.contextmanager
def locked(path, wait=30.0):
    """One process at a time reads and writes the state file: the stand-ins run at the same time as each other
    (Live view, screenshots, keys), and on Windows a file cannot be replaced while another process reads it."""
    lock = path + ".lock"
    end = time.monotonic() + wait
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > wait:      # left by a stand-in that was stopped
                    os.remove(lock)
                    continue
            except OSError:
                pass
            if time.monotonic() > end:
                raise
            time.sleep(0.01)
    try:
        yield
    finally:
        os.close(fd)
        try:
            os.remove(lock)
        except OSError:
            pass


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, st):
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=1)
    os.replace(tmp, path)


def shell(st, cmd):
    """(exit code, output) of one shell command on the stand-in TV."""
    pk = st["packages"]
    words = cmd.split()
    if cmd.startswith("getprop "):
        return 0, st["props"].get(words[1], "") + "\n"
    if cmd.startswith("pm list packages"):
        names = sorted(pk)
        if " -e" in cmd:
            names = [p for p in names if pk[p] == "enabled"]
        elif " -d" in cmd:
            names = [p for p in names if pk[p] != "enabled"]
        return 0, "".join("package:%s\n" % p for p in names)
    if cmd.startswith("pm disable-user --user 0 "):
        p = words[-1]
        if p not in pk:
            return 1, "Exception occurred while executing 'disable-user':\njava.lang.IllegalArgumentException: Unknown package: %s\n" % p
        if p in st.get("protected", []):
            return 1, "java.lang.SecurityException: Cannot disable a protected package: %s\n" % p
        pk[p] = "disabled-user"
        return 0, "Package %s new state: disabled-user\n" % p
    if cmd.startswith("pm enable "):
        p = words[-1]
        if p not in pk:
            return 1, "Unknown package: %s\n" % p
        pk[p] = "enabled"
        return 0, "Package %s new state: enabled\n" % p
    if cmd.startswith("pm grant "):
        return 0, ""
    if cmd == HOME_QUERY:
        home = st["home"]
        if pk.get(home.split("/")[0]) != "enabled":
            home = "android/com.android.internal.app.ResolverActivity"
        return 0, "priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true\n%s\n" % home
    if cmd == CLAIM_QUERY:
        return 0, "".join(h + "\n" for h in st["launchers"] if pk.get(h.split("/")[0]) == "enabled")
    if cmd.startswith("cmd package set-home-activity --user 0 "):
        st["home"] = words[-1]
        return 0, "Success\n"
    if cmd.startswith("cmd package query-activities --brief"):
        return 0, ""
    if cmd.startswith("am start -W -n "):
        p = words[-1].split("/")[0]
        return (0, "Starting: Intent\nStatus: ok\nLaunchState: COLD\n") if pk.get(p) == "enabled" else \
            (1, "Error: Activity not started, unable to resolve Intent\n")
    if cmd.startswith("am start -a android.intent.action.VIEW"):
        st["opened"] = words[-1]
        return 0, "Starting: Intent\n"
    if cmd.startswith("dumpsys meminfo "):
        p = words[-1]
        off = sum(1 for v in pk.values() if v != "enabled")
        kb = st["memory_kb"].get(p, 150000) - 6000 * off
        return 0, "Applications Memory Usage (in Kilobytes):\n** MEMINFO in pid 1234 [%s] **\n  TOTAL PSS: %s TOTAL RSS: 1 TOTAL SWAP PSS: 0\n" % (p, format(max(kb, 50000), ","))
    if cmd.startswith("dumpsys package "):
        p = words[-1]
        if p not in pk:
            return 0, "Unable to find package: %s\n" % p
        perms = "android.permission.TV_INPUT_HARDWARE" if p in st.get("inputs", []) else "android.permission.INTERNET"
        return 0, "Packages:\n  Package [%s] (1a2b3c):\n    requested permissions:\n      %s\n    install permissions:\n" % (p, perms)
    if cmd == "dumpsys hdmi_control":
        return 0, st.get("hdmi_report", "")
    if cmd in ("dumpsys wifi", "dumpsys activity"):
        return 0, ""
    if cmd.startswith("settings put global "):
        st.setdefault("settings", {})[words[3]] = words[4]
        return 0, ""
    if cmd.startswith("input keyevent "):
        st.setdefault("keys", []).extend(int(w) for w in words[2:])
        return 0, ""
    if cmd.startswith("cmd media_session volume ") or cmd.startswith("media volume "):
        v = st.setdefault("volume", 7)
        if "--adj raise" in cmd:
            st["volume"] = min(15, v + 1)
        elif "--adj lower" in cmd:
            st["volume"] = max(0, v - 1)
        elif "--set" in cmd:
            st["volume"] = int(words[words.index("--set") + 1])
        return 0, "volume is %d in range [0..15]\n" % st["volume"]
    if cmd.startswith("cmd hdmi_control cec_setting set "):
        st.setdefault("cec", {})[words[4]] = words[5]
        return 0, ""
    if cmd == "am start -a android.settings.SETTINGS":
        st["opened"] = "settings"
        return 0, "Starting: Intent { act=android.settings.SETTINGS }\n"
    if cmd.startswith("input text "):
        st.setdefault("typed", []).append(cmd[len("input text "):].strip("'"))
        return 0, ""
    return 0, ""


STREAM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fixtures", "live", "stream.bin")


def serve_live(port):
    """Stand in for scrcpy's server on the TV: listen on the forwarded port, send the dummy byte, then the
    recorded stream (tests/fixtures/live/stream.bin) at 30 frames a second, over and over, until stopped."""
    with open(STREAM, "rb") as f:
        data = f.read()
    meta, packets, i = data[:12], [], 12
    while i < len(data):
        size = struct.unpack(">I", data[i + 8:i + 12])[0]
        packets.append(data[i:i + 12 + size])
        i += 12 + size
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    conn, _ = srv.accept()
    try:
        conn.sendall(b"\x00" + meta)
        while True:
            for pk in packets:
                conn.sendall(pk)
                if not pk[0] & 0x80:
                    time.sleep(1 / 30)
    except OSError:
        return 0


def main(argv):
    path = os.environ["CYTB_FAKE_STATE"]
    rest = argv[2:] if argv[:1] == ["-s"] else argv
    if rest[:1] == ["shell"] and len(rest) > 1 and rest[1].startswith("CLASSPATH=") and "app_process" in rest:
        with locked(path):
            st = load(path)
            st.setdefault("log", []).append(argv)
            st["live_started"] = st.get("live_started", 0) + 1
            save(path, st)
        return serve_live(st["live_port"])
    with locked(path):
        return answer(path, argv)


def answer(path, argv):
    st = load(path)
    st.setdefault("log", []).append(argv)
    out, rc, binary = "", 0, None
    if argv[:1] == ["-s"]:
        argv = argv[2:]
    cmd = argv[0] if argv else ""
    if cmd == "version":
        out = "Android Debug Bridge version 1.0.41\nVersion 36.0.0-stand-in\n"
    elif cmd == "connect":
        out = "connected to %s\n" % argv[1]
    elif cmd == "pair":
        ok = argv[2] == st.get("pair_code")
        out, rc = ("Successfully paired to %s [guid=adb-stand-in]\n" % argv[1], 0) if ok else ("Failed: Wrong password or connection was dropped.\n", 1)
    elif cmd == "get-state":
        out = st["state"] + "\n"
    elif cmd == "shell":
        rc, out = shell(st, " ".join(argv[1:]))
    elif cmd == "exec-out" and argv[1:3] == ["screencap", "-p"]:
        binary = PNG
    elif cmd == "install":
        apk = argv[-1]
        try:
            with open(apk, "rb") as f:
                good = f.read(2) == b"PK"
        except OSError:
            good = False
        if good:
            st["packages"][st.get("apk_package", "com.gathin.tvhome")] = "enabled"
            out = "Performing Streamed Install\nSuccess\n"
        else:
            out, rc = "Performing Streamed Install\nadb: failed to install %s: Failure [INSTALL_PARSE_FAILED_NOT_APK]\n" % apk, 1
    elif cmd == "mdns" and argv[1:2] == ["services"]:
        out = "List of discovered mdns services\n" + "".join(
            "adb-%d\t_adb-tls-connect._tcp\t%s\n" % (i, t) for i, t in enumerate(st.get("mdns", [])))
    elif cmd == "push":
        st.setdefault("pushed", []).append(argv[2])
        out = "%s: 1 file pushed.\n" % argv[1]
    elif cmd == "forward" and argv[1:2] == ["tcp:0"]:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        st["live_port"] = s.getsockname()[1]
        s.close()
        out = "%d\n" % st["live_port"]
    elif cmd == "forward" and argv[1:2] == ["--remove"]:
        st["live_removed"] = st.get("live_removed", 0) + 1
    elif cmd == "reboot":
        st["rebooted"] = st.get("rebooted", 0) + 1
    save(path, st)
    if binary is not None:
        sys.stdout.buffer.write(binary)
    else:
        sys.stdout.write(out)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
