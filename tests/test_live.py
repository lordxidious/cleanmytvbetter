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


import subprocess as _subprocess
from unittest import mock as _mock

from app.cytb import paths as _paths


class Clock:
    """A fake time module: each sleep moves the clock 1 second."""

    def __init__(self):
        self.now, self.sleeps = 100.0, []

    def monotonic(self):
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += 1


class Log:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class Sock(FakeSock):
    def __init__(self, first=b"\x00", error=None):
        super().__init__(first)
        self.timeouts, self.reads, self.error = [], [], error

    def settimeout(self, t):
        self.timeouts.append(t)

    def recv(self, n):
        self.reads.append(n)
        return self.first

    def close(self):
        self.closed = True
        if self.error:
            raise self.error


class Proc2(FakeProc):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.kwargs, self.waits, self.dead = k, [], False

    def poll(self):
        return 1 if (self.killed or self.dead) else None

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return 0


class Adb2(FakeAdb):
    exe = "adb"

    def __init__(self, push_rc=0, forward=(0, "40123\n")):
        super().__init__(push_rc)
        self.forward, self.timeouts = forward, []

    def run(self, *args, timeout=60):
        self.calls.append(args)
        self.timeouts.append(timeout)
        if args[0] == "push":
            return self.push_rc, ""
        if args[:2] == ("forward", "tcp:0"):
            return self.forward
        return 0, ""


class Start(unittest.TestCase):
    def setUp(self):
        self.clock, self.log, self.notes = Clock(), Log(), []
        self.procs, self.connects = [], []
        ps = [_mock.patch.object(live, "time", self.clock),
              _mock.patch.object(live.trace, "open_log", side_effect=self.open_log),
              _mock.patch.object(live.trace, "note", side_effect=self.notes.append),
              _mock.patch.object(live.random, "randrange", side_effect=self.randrange)]
        self.logs, self.ranges = [], []
        for p in ps:
            p.start()
            self.addCleanup(p.stop)

    def open_log(self, name):
        self.logs.append(name)
        return self.log

    def randrange(self, a, b):
        self.ranges.append((a, b))
        return 0xABC

    def popen(self, *a, **k):
        p = Proc2(*a, **k)
        self.procs.append(p)
        return p

    def connector(self, socks):
        def connect(addr, timeout=None):
            self.connects.append((addr, timeout))
            s = socks.pop(0) if len(socks) > 1 else socks[0]
            if isinstance(s, Exception):
                raise s
            return s
        return connect

    def test_push_args(self):
        adb = Adb2()
        live.Live().start(adb, popen=self.popen, connect=self.connector([Sock()]))
        jar = _paths.resource("platforms", "android", "scrcpy-server-v3.3.4")
        self.assertEqual(adb.calls[0], ("push", jar, "/data/local/tmp/cytb-scrcpy-server.jar"))
        self.assertEqual(adb.timeouts[:2], [30, 10])

    def test_forward_args(self):
        adb = Adb2()
        live.Live().start(adb, popen=self.popen, connect=self.connector([Sock()]))
        self.assertEqual(adb.calls[1], ("forward", "tcp:0", "localabstract:scrcpy_00000abc"))
        self.assertEqual(self.ranges, [(1, 0x7FFFFFFF)])

    def test_popen_call(self):
        adb = Adb2()
        live.Live().start(adb, popen=self.popen, connect=self.connector([Sock()]))
        p = self.procs[0]
        self.assertEqual(p.args, ["adb"] + live.server_args(0xABC))
        self.assertEqual(p.kwargs, {"cwd": live.home("adb"), "stdin": _subprocess.DEVNULL, "stdout": self.log,
                                    "stderr": self.log, "creationflags": 0})
        self.assertEqual(self.logs, ["live-server.txt"])
        self.assertTrue(self.log.closed)

    def test_no_window_flag(self):
        with _mock.patch.object(_subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True):
            live.Live().start(Adb2(), popen=self.popen, connect=self.connector([Sock()]))
        self.assertEqual(self.procs[0].kwargs["creationflags"], 0x08000000)

    def test_devnull_log_not_closed(self):
        self.log = _subprocess.DEVNULL
        live.Live().start(Adb2(), popen=self.popen, connect=self.connector([Sock()]))
        self.assertEqual(self.procs[0].kwargs["stdout"], _subprocess.DEVNULL)

    def test_socket_setup(self):
        s = Sock()
        lv = live.Live()
        self.assertIs(lv.start(Adb2(), popen=self.popen, connect=self.connector([s])), s)
        self.assertEqual(self.connects, [(("127.0.0.1", 40123), 2)])
        self.assertEqual(s.timeouts, [5, None])
        self.assertEqual(s.reads, [1])
        self.assertFalse(s.closed)
        self.assertEqual((lv.sock, lv.port, lv.proc), (s, 40123, self.procs[0]))

    def test_port_from_text(self):
        lv = live.Live()
        lv.start(Adb2(forward=(0, "port 51234 ok")), popen=self.popen, connect=self.connector([Sock()]))
        self.assertEqual(lv.port, 51234)
        self.assertEqual(self.connects[0][0], ("127.0.0.1", 51234))

    def test_forward_rc_fails(self):
        with self.assertRaises(RuntimeError) as cm:
            live.Live().start(Adb2(forward=(1, "40123")), popen=self.popen, connect=None)
        self.assertEqual(str(cm.exception), "Could Not Open The Live View Link")
        self.assertEqual(self.procs, [])

    def test_forward_no_port(self):
        for out in ("", None, "error: no"):
            with self.assertRaises(RuntimeError) as cm:
                live.Live().start(Adb2(forward=(0, out)), popen=self.popen, connect=None)
            self.assertEqual(str(cm.exception), "Could Not Open The Live View Link")

    def test_no_forward_text_searched_as_empty(self):
        import re
        real = re.search
        with _mock.patch.object(live.re, "search", side_effect=real) as search:
            with self.assertRaises(RuntimeError):
                live.Live().start(Adb2(forward=(0, None)), popen=self.popen, connect=None)
        search.assert_called_once_with(r"(\d+)", "")

    def test_push_fails_message(self):
        adb = Adb2(push_rc=1)
        with self.assertRaises(RuntimeError) as cm:
            live.Live().start(adb, popen=self.popen, connect=None)
        self.assertEqual(str(cm.exception), "Could Not Copy The Live View Helper To The TV")
        self.assertEqual(len(adb.calls), 1)

    def test_retries_until_dummy_byte(self):
        bad, good = Sock(b"\x01"), Sock()
        s = live.Live().start(Adb2(), popen=self.popen, connect=self.connector([OSError("refused"), bad, good]))
        self.assertIs(s, good)
        self.assertTrue(bad.closed)
        self.assertEqual(self.clock.sleeps, [0.2, 0.2])

    def test_default_wait_is_8_seconds(self):
        lv, adb = live.Live(), Adb2()
        with self.assertRaises(RuntimeError) as cm:
            lv.start(adb, popen=self.popen, connect=self.connector([Sock(b"")]))
        self.assertEqual(str(cm.exception), "Live View Did Not Start")
        self.assertEqual(len(self.connects), 8)
        self.assertEqual(self.notes, ["live view did not start: the helper on the TV never answered"])
        self.assertEqual(adb.calls[-1], ("forward", "--remove", "tcp:40123"))
        self.assertTrue(self.procs[0].killed)
        self.assertEqual((lv.proc, lv.sock, lv.port, lv.adb), (None, None, None, None))

    def test_wait_counts(self):
        with self.assertRaises(RuntimeError):
            live.Live().start(Adb2(), popen=self.popen, connect=self.connector([OSError("x")]), wait=3)
        self.assertEqual(len(self.connects), 3)

    def test_zero_wait_never_connects(self):
        with self.assertRaises(RuntimeError):
            live.Live().start(Adb2(), popen=self.popen, connect=self.connector([Sock()]), wait=0)
        self.assertEqual(self.connects, [])

    def test_server_died(self):
        def popen(*a, **k):
            p = self.popen(*a, **k)
            p.dead = True
            return p
        with self.assertRaises(RuntimeError) as cm:
            live.Live().start(Adb2(), popen=popen, connect=self.connector([Sock()]))
        self.assertEqual(str(cm.exception), "Live View Did Not Start")
        self.assertEqual(self.connects, [])
        self.assertEqual(self.clock.sleeps, [])

    def test_start_stops_previous_stream(self):
        lv, adb = live.Live(), Adb2()
        first = lv.start(adb, popen=self.popen, connect=self.connector([Sock()]))
        second = Sock()
        lv.start(adb, popen=self.popen, connect=self.connector([second]))
        self.assertTrue(first.closed)
        self.assertFalse(second.closed)
        self.assertIn(("forward", "--remove", "tcp:40123"), adb.calls)


class Stop(unittest.TestCase):
    def running(self):
        lv, adb, s, p = live.Live(), Adb2(), Sock(), Proc2(["x"])
        lv.adb, lv.port, lv.sock, lv.proc = adb, 40123, s, p
        return lv, adb, s, p

    def test_stop_all(self):
        lv, adb, s, p = self.running()
        lv.stop()
        self.assertTrue(s.closed and p.killed)
        self.assertEqual(p.waits, [5])
        self.assertEqual(adb.calls, [("forward", "--remove", "tcp:40123")])
        self.assertEqual(adb.timeouts, [10])
        self.assertEqual((lv.proc, lv.sock, lv.port, lv.adb), (None, None, None, None))

    def test_close_error_ignored(self):
        lv, adb, s, p = self.running()
        s.error = OSError("gone")
        lv.stop()
        self.assertTrue(p.killed)
        self.assertIsNone(lv.sock)

    def test_exited_proc_not_killed(self):
        lv, adb, s, p = self.running()
        p.dead = True
        lv.stop()
        self.assertFalse(p.killed)
        self.assertEqual(p.waits, [])

    def test_wait_timeout_ignored(self):
        lv, adb, s, p = self.running()
        p.wait = _mock.Mock(side_effect=_subprocess.TimeoutExpired("x", 5))
        lv.stop()
        self.assertEqual(adb.calls, [("forward", "--remove", "tcp:40123")])

    def test_no_port_no_forward_removal(self):
        lv, adb, s, p = self.running()
        lv.port = None
        lv.stop()
        self.assertEqual(adb.calls, [])

    def test_no_adb_nothing_sent(self):
        lv = live.Live()
        lv.port = 40123
        lv.stop()
        self.assertIsNone(lv.port)

    def test_idle_stop(self):
        lv = live.Live()
        lv.stop()
        self.assertEqual((lv.proc, lv.sock, lv.port, lv.adb), (None, None, None, None))

    def test_only_other_socket_keeps_all(self):
        lv, adb, s, p = self.running()
        lv.stop(only=Sock())
        self.assertFalse(s.closed or p.killed)
        self.assertEqual(adb.calls, [])
        self.assertIs(lv.adb, adb)

    def test_only_current_socket(self):
        lv, adb, s, p = self.running()
        lv.stop(only=s)
        self.assertTrue(s.closed and p.killed)

    def test_only_with_no_stream(self):
        lv = live.Live()
        lv.port = 5
        lv.stop(only=Sock())
        self.assertEqual(lv.port, 5)


class ServerArgs(unittest.TestCase):
    def test_exact(self):
        self.assertEqual(live.server_args(0xABC), [
            "shell", "CLASSPATH=/data/local/tmp/cytb-scrcpy-server.jar", "app_process", "/",
            "com.genymobile.scrcpy.Server", "3.3.4", "scid=00000abc", "log_level=warn", "audio=false",
            "control=false", "tunnel_forward=true", "send_device_meta=false", "video_codec=h264", "max_size=1280",
            "max_fps=60", "video_bit_rate=6000000", "video_codec_options=i-frame-interval=1", "power_on=false",
            "cleanup=true"])

    def test_new_live_is_idle(self):
        lv = live.Live()
        self.assertEqual((lv.proc, lv.sock, lv.port, lv.adb), (None, None, None, None))
        self.assertTrue(lv.lock.acquire(blocking=False))
        lv.lock.release()


from hypothesis import HealthCheck as _HC, given as _given, settings as _settings, strategies as _st


class ForwardFuzz(unittest.TestCase):
    @_settings(derandomize=True, deadline=None, suppress_health_check=[_HC.differing_executors], max_examples=200)
    @_given(_st.one_of(_st.none(), _st.text(alphabet="0123456789 abc:\n-", max_size=20)), _st.integers(0, 1))
    def test_port_is_first_number(self, out, rc):
        import re
        adb = Adb2(forward=(rc, out))
        socks = []

        def connect(addr, timeout=None):
            socks.append(addr)
            return Sock()
        m = re.search(r"\d+", out or "")
        lv = live.Live()
        with _mock.patch.object(live.trace, "open_log", return_value=_subprocess.DEVNULL):
            if rc or not m:
                with self.assertRaises(RuntimeError):
                    lv.start(adb, popen=Proc2, connect=connect)
                self.assertEqual(socks, [])
            else:
                lv.start(adb, popen=Proc2, connect=connect)
                self.assertEqual(socks, [("127.0.0.1", int(m.group(0)))])
                lv.stop()
