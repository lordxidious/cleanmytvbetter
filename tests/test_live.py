"""Live view: scrcpy's server is started once with the pinned version, and the stream opens on the dummy byte."""
import unittest

from app.cytb import live


class FakeAdb:
    exe = None

    def __init__(self, push_rc=0):
        self.calls, self.push_rc = [], push_rc

    def _args(self, *rest):
        return ["adb"] + list(rest)

    def run(self, *args, timeout=60):
        self.calls.append(args)
        if args[0] == "push":
            return self.push_rc, ""
        if args[:2] == ("forward", "tcp:0"):
            return 0, "40123\n"
        return 0, ""


class FakeProc:
    def __init__(self, *a, **k):
        self.args, self.killed = a[0], False

    def poll(self):
        return 0 if self.killed else None

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        return 0


class FakeSock:
    def __init__(self, first):
        self.first, self.closed = first, False

    def settimeout(self, t):
        pass

    def recv(self, n):
        return self.first

    def close(self):
        self.closed = True


class Live(unittest.TestCase):
    def test_server_args(self):
        a = live.server_args(0x1234)
        self.assertEqual(a[4:6], ["com.genymobile.scrcpy.Server", "3.3.4"])
        for want in ("scid=00001234", "audio=false", "control=false", "tunnel_forward=true", "send_device_meta=false",
                     "video_codec=h264", "max_fps=60", "power_on=false"):
            self.assertIn(want, a)

    def test_starts_on_dummy_byte(self):
        lv, adb, socks = live.Live(), FakeAdb(), [FakeSock(b""), FakeSock(b"\x00")]
        s = lv.start(adb, popen=FakeProc, connect=lambda addr, timeout: socks.pop(0), wait=3)
        self.assertEqual(lv.port, 40123)
        self.assertIs(s, lv.sock)
        self.assertEqual(adb.calls[1][:2], ("forward", "tcp:0"))
        lv.stop()
        self.assertTrue(s.closed)
        self.assertEqual(adb.calls[-1], ("forward", "--remove", "tcp:40123"))

    def test_push_failure(self):
        with self.assertRaises(RuntimeError):
            live.Live().start(FakeAdb(push_rc=1), popen=FakeProc, connect=None, wait=1)

    def test_never_listens(self):
        lv, adb = live.Live(), FakeAdb()
        with self.assertRaises(RuntimeError):
            lv.start(adb, popen=FakeProc, connect=lambda addr, timeout: FakeSock(b""), wait=0.5)
        self.assertEqual(adb.calls[-1], ("forward", "--remove", "tcp:40123"))
        self.assertIsNone(lv.proc)

    def test_stop_only_the_current_stream(self):
        lv, adb = live.Live(), FakeAdb()
        s = lv.start(adb, popen=FakeProc, connect=lambda addr, timeout: FakeSock(b"\x00"), wait=2)
        lv.stop(only=FakeSock(b""))
        self.assertIs(lv.sock, s)
        lv.stop(only=s)
        self.assertIsNone(lv.sock)


if __name__ == "__main__":
    unittest.main()
