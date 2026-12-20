"""fastdl against a fake network, fake threads and a fake clock: exact requests, retries, progress and file reads.
Nothing here opens a socket or sleeps."""
import builtins
import hashlib
import http.client
import os
import tempfile
import types
import unittest
import urllib.request
from unittest import mock

from hypothesis import HealthCheck, given, settings, strategies as st

from app.cytb import fastdl

URL = "http://fake.test/f.bin"
MISSING = object()
UA = {"User-agent": "CleanYourTVBetter"}


# mutmut reruns tests in one process with new TestCase objects; the fuzz tests keep no state between runs.
ONE_RUNNER = [HealthCheck.differing_executors]

class FakeResponse:
    def __init__(self, net, body, headers, url):
        self.net, self.body, self.headers, self.url, self.pos = net, body, headers, url, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def geturl(self):
        return self.url

    def read(self, n=-1):
        self.net.reads.append(n)
        if n is None or n < 0:
            n = len(self.body) - self.pos
        b = self.body[self.pos:self.pos + n]
        self.pos += len(b)
        return b


class FakeNet:
    """A server. length None sends no Content-Length; accept None sends no Accept-Ranges.
    faults maps the GET number (from 0) to "refuse" or "short"; default applies to the rest."""

    def __init__(self, data, length="auto", accept="bytes", final_url=None, faults=None, default=None):
        self.data, self.accept, self.final_url = data, accept, final_url
        self.length = len(data) if length == "auto" else length
        self.faults, self.default = faults or {}, default
        self.calls, self.reads = [], []

    def gets(self):
        return [c for c in self.calls if c[0] == "GET"]

    def urlopen(self, req, timeout=MISSING):
        headers = dict(req.header_items())
        self.calls.append((req.get_method(), req.full_url, headers, timeout))
        if req.get_method() == "HEAD":
            h = http.client.HTTPMessage()
            if self.length is not None:
                h["Content-Length"] = str(self.length)
            if self.accept is not None:
                h["Accept-Ranges"] = self.accept
            return FakeResponse(self, b"", h, self.final_url or req.full_url)
        n = len(self.gets()) - 1
        body, start = self.data, 0
        if "Range" in headers and self.accept:
            a, b = headers["Range"].split("=")[1].split("-")
            start = int(a)
            body = self.data[int(a):int(b) + 1]
        fault = self.faults.get(n, self.default)
        if fault == "refuse":
            raise OSError("refused %d" % start)
        if fault == "short":
            body = body[:-1]
        return FakeResponse(self, body, http.client.HTTPMessage(), req.full_url)


class FakeThread:
    def __init__(self, owner, target, args, kw):
        self.owner, self.target, self.args, self.kw = owner, target, args, kw
        self.started, self.ran, self.polls = False, False, 0
        self.delay = owner.delays[len(owner.made)] if len(owner.made) < len(owner.delays) else 0

    def start(self):
        self.started = True

    def is_alive(self):
        assert self.started
        if self.polls < self.delay:
            self.polls += 1
            return True
        if not self.ran:
            self.ran = True
            self.target(*self.args)
        return False


class FakeThreading:
    """Each thread runs its target the first time it is polled after `delay` polls that report it alive."""

    def __init__(self, delays=()):
        self.delays, self.made = list(delays), []

    def Thread(self, target=None, args=(), **kw):
        t = FakeThread(self, target, args, kw)
        self.made.append(t)
        return t


class FakeClock:
    def __init__(self, start=10.0, step=0.75):
        self.now, self.step, self.sleeps = start - step, step, []

    def monotonic(self):
        self.now += self.step
        return self.now

    def sleep(self, s):
        self.sleeps.append(s)


class FileSpy:
    """Wraps open() to record read sizes, and fails a read loop that keeps reading past the end."""

    def __init__(self):
        self.reads = []

    def open(self, path, mode="r", *a, **kw):
        f = builtins.open(path, mode, *a, **kw)
        spy = self

        class Wrapped:
            empties = 0

            def __enter__(self):
                f.__enter__()
                return self

            def __exit__(self, *e):
                return f.__exit__(*e)

            def write(self, b):
                return f.write(b)

            def read(self, n=-1):
                b = f.read(n)
                spy.reads.append((os.path.basename(path), n))
                if not b:
                    Wrapped.empties += 1
                    if Wrapped.empties > 1:
                        raise AssertionError("read past the end of " + path)
                return b

        return Wrapped()


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.out = os.path.join(self.dir, "o.bin")

    def run_dl(self, net, threads=None, clock=None, spy=None, **kw):
        self.threads = threads or FakeThreading()
        self.clock = clock or FakeClock()
        fake_urllib = types.SimpleNamespace(request=types.SimpleNamespace(Request=urllib.request.Request,
                                                                          urlopen=net.urlopen))
        patches = [mock.patch.object(fastdl, "urllib", fake_urllib),
                   mock.patch.object(fastdl, "threading", self.threads),
                   mock.patch.object(fastdl, "time", self.clock)]
        patches.append(mock.patch.object(fastdl, "open", (spy or FileSpy()).open, create=True))
        for p in patches:
            p.start()
        try:
            return fastdl.download(URL, self.out, **kw)
        finally:
            for p in patches:
                p.stop()

    def content(self):
        with open(self.out, "rb") as f:
            return f.read()

    def ranges(self, net):
        return [c[2].get("Range") for c in net.gets()]


class Head(Base):
    def test_head_request_method_and_agent(self):
        net = FakeNet(b"x" * 10)
        self.run_dl(net)
        self.assertEqual(net.calls[0][:3], ("HEAD", URL, UA))

    def test_head_uses_default_timeout(self):
        net = FakeNet(b"x" * 10)
        self.run_dl(net)
        self.assertEqual([c[3] for c in net.calls], [30] * len(net.calls))

    def test_timeout_passed_everywhere(self):
        net = FakeNet(b"x" * 100)
        self.run_dl(net, timeout=7)
        self.assertEqual({c[3] for c in net.calls}, {7})

    def test_head_direct(self):
        net = FakeNet(b"x" * 5, final_url="http://fake.test/final")
        with mock.patch.object(fastdl.urllib.request, "urlopen", net.urlopen):
            self.assertEqual(fastdl._head(URL, 4), ("http://fake.test/final", 5, True))
        self.assertEqual(net.calls, [("HEAD", URL, UA, 4)])

    def test_head_without_headers(self):
        net = FakeNet(b"", length=None, accept=None)
        with mock.patch.object(fastdl.urllib.request, "urlopen", net.urlopen):
            self.assertEqual(fastdl._head(URL, 4), (URL, 0, False))

    def test_head_ranges_must_say_bytes(self):
        net = FakeNet(b"x", accept="none")
        with mock.patch.object(fastdl.urllib.request, "urlopen", net.urlopen):
            self.assertFalse(fastdl._head(URL, 4)[2])

    def test_redirect_target_is_downloaded(self):
        net = FakeNet(b"abc", final_url="http://fake.test/real")
        self.run_dl(net)
        self.assertEqual({c[1] for c in net.gets()}, {"http://fake.test/real"})


class Split(Base):
    def test_default_sixteen_ranges(self):
        data = os.urandom(1000)
        net = FakeNet(data)
        self.assertEqual(self.run_dl(net), self.out)
        want = ["bytes=%d-%d" % (i * 63, min(i * 63 + 62, 999)) for i in range(16)]
        self.assertEqual(self.ranges(net), want)
        self.assertEqual(self.content(), data)

    def test_get_headers_exact(self):
        net = FakeNet(b"abcd")
        self.run_dl(net, streams=2)
        self.assertEqual([c[2] for c in net.gets()],
                         [dict(UA, Range="bytes=0-1"), dict(UA, Range="bytes=2-3")])

    def test_two_streams(self):
        data = os.urandom(301)
        net = FakeNet(data)
        self.run_dl(net, streams=2)
        self.assertEqual(self.ranges(net), ["bytes=0-150", "bytes=151-300"])
        self.assertEqual(self.content(), data)

    def test_streams_capped_at_32(self):
        net = FakeNet(os.urandom(1000))
        self.run_dl(net, streams=100)
        self.assertEqual(len(net.gets()), 32)
        self.assertEqual(self.ranges(net)[-1], "bytes=992-999")

    def test_streams_at_least_one(self):
        net = FakeNet(b"abc")
        self.run_dl(net, streams=0)
        self.assertEqual(self.ranges(net), [None])

    def test_one_byte_file_one_range(self):
        net = FakeNet(b"z")
        self.assertEqual(self.run_dl(net), self.out)
        self.assertEqual(self.ranges(net), ["bytes=0-0"])
        self.assertEqual(self.content(), b"z")

    def test_small_file_stops_at_end(self):
        net = FakeNet(b"0123456789")
        self.assertEqual(self.run_dl(net), self.out)
        self.assertEqual(self.ranges(net), ["bytes=%d-%d" % (i, i) for i in range(10)])
        self.assertEqual(self.content(), b"0123456789")

    def test_part_files_named_and_removed(self):
        net = FakeNet(b"x" * 20)
        self.run_dl(net, streams=12)
        self.assertEqual(os.listdir(self.dir), ["o.bin"])

    def test_no_ranges_single_plain_get(self):
        net = FakeNet(b"hello", accept=None)
        self.run_dl(net)
        self.assertEqual(self.ranges(net), [None])
        self.assertEqual(self.content(), b"hello")

    def test_ranges_but_no_length_single_get(self):
        net = FakeNet(b"hello", length=None)
        seen = []
        self.run_dl(net, progress=lambda *a: seen.append(a))
        self.assertEqual(self.ranges(net), [None])
        self.assertEqual(self.content(), b"hello")
        self.assertEqual(seen, [(5, 5, 0.0)])

    def test_no_length_no_ranges(self):
        net = FakeNet(b"hello", length=None, accept=None)
        self.run_dl(net)
        self.assertEqual(self.content(), b"hello")

    def test_zero_length_with_ranges(self):
        net = FakeNet(b"abc", length=0)
        self.run_dl(net)
        self.assertEqual(self.ranges(net), [None])
        self.assertEqual(self.content(), b"abc")

    def test_makes_missing_folder(self):
        self.out = os.path.join(self.dir, "a", "b", "o.bin")
        self.run_dl(FakeNet(b"abc"))
        self.assertEqual(self.content(), b"abc")

    def test_threads_are_daemons(self):
        self.run_dl(FakeNet(b"x" * 40), streams=4)
        self.assertEqual(len(self.threads.made), 4)
        self.assertTrue(all(t.kw == {"daemon": True} for t in self.threads.made))


class Reads(Base):
    def test_network_read_size(self):
        net = FakeNet(os.urandom(200_000), accept=None)
        self.run_dl(net)
        self.assertEqual(set(net.reads), {1 << 16})
        self.assertEqual(len(net.reads), 5)

    def test_file_read_sizes(self):
        spy = FileSpy()
        data = b"abcdef"
        self.run_dl(FakeNet(data), spy=spy, streams=2, sha256=hashlib.sha256(data).hexdigest())
        self.assertEqual(spy.reads, [("o.bin.part00", 1 << 20), ("o.bin.part00", 1 << 20),
                                     ("o.bin.part01", 1 << 20), ("o.bin.part01", 1 << 20),
                                     ("o.bin", 1 << 20), ("o.bin", 1 << 20)])

    def test_checksum_case_insensitive(self):
        data = b"abcdef"
        self.run_dl(FakeNet(data), sha256=hashlib.sha256(data).hexdigest().upper())
        self.assertEqual(self.content(), data)

    def test_checksum_of_large_file(self):
        data = os.urandom((1 << 20) * 2 + 5)
        self.run_dl(FakeNet(data), sha256=hashlib.sha256(data).hexdigest(), streams=3)
        self.assertEqual(self.content(), data)

    def test_bad_checksum_message_and_delete(self):
        with self.assertRaises(IOError) as e:
            self.run_dl(FakeNet(b"abc"), sha256="0" * 64)
        self.assertEqual(str(e.exception), "checksum verification failed")
        self.assertEqual(os.listdir(self.dir), [])


class Retry(Base):
    def test_short_stream_retried_then_ok(self):
        net = FakeNet(b"hello", accept=None, faults={0: "short"})
        self.assertEqual(self.run_dl(net), self.out)
        self.assertEqual(len(net.gets()), 2)
        self.assertEqual(self.clock.sleeps, [1])
        self.assertEqual(self.content(), b"hello")

    def test_short_range_retried_then_ok(self):
        net = FakeNet(b"abcdef", faults={1: "short"})
        self.run_dl(net, streams=2)
        self.assertEqual(self.ranges(net), ["bytes=0-2", "bytes=3-5", "bytes=3-5"])
        self.assertEqual(self.content(), b"abcdef")

    def test_refused_retried_then_ok(self):
        net = FakeNet(b"hello", faults={0: "refuse", 1: "refuse"})
        self.run_dl(net, streams=1)
        self.assertEqual(self.clock.sleeps, [1, 2])
        self.assertEqual(self.content(), b"hello")

    def test_always_short_fails(self):
        net = FakeNet(b"hello", accept=None, default="short")
        with self.assertRaises(IOError) as e:
            self.run_dl(net)
        self.assertEqual(str(e.exception), "download failed: stream ended early")
        self.assertEqual(len(net.gets()), 3)
        self.assertEqual(self.clock.sleeps, [1, 2, 3])
        self.assertEqual(os.listdir(self.dir), [])

    def test_always_short_range_fails(self):
        net = FakeNet(b"abcdef", default="short")
        with self.assertRaises(IOError) as e:
            self.run_dl(net, streams=2)
        self.assertEqual(str(e.exception), "download failed: stream ended early")

    def test_tries_count(self):
        net = FakeNet(b"hello", default="refuse")
        with self.assertRaises(IOError):
            self.run_dl(net, streams=1, tries=5)
        self.assertEqual(len(net.gets()), 5)
        self.assertEqual(self.clock.sleeps, [1, 2, 3, 4, 5])

    def test_first_failed_part_reported(self):
        net = FakeNet(b"abcdef", default="refuse")
        with self.assertRaises(IOError) as e:
            self.run_dl(net, streams=2, tries=1)
        self.assertEqual(str(e.exception), "download failed: refused 0")

    def test_one_failed_part_of_two(self):
        net = FakeNet(b"abcdef", faults={1: "refuse"})
        with self.assertRaises(IOError) as e:
            self.run_dl(net, streams=2, tries=1)
        self.assertEqual(str(e.exception), "download failed: refused 3")
        self.assertEqual(os.listdir(self.dir), [])

    def test_zero_tries_joins_parts_on_disk(self):
        # With no attempts, parts start with no error and nothing fetched.
        for i, b in enumerate([b"ab", b"cd"]):
            with open(self.out + ".part%02d" % i, "wb") as f:
                f.write(b)
        net = FakeNet(b"wxyz")
        self.run_dl(net, streams=2, tries=0)
        self.assertEqual(net.gets(), [])
        self.assertEqual(self.content(), b"abcd")


class Progress(Base):
    def test_progress_ticks(self):
        # Part 0 finishes at once; part 1 stays alive for 4 polls. The clock moves 0.75 s per poll.
        seen = []
        net = FakeNet(b"x" * 100)
        self.run_dl(net, streams=2, threads=FakeThreading([0, 4]), progress=lambda *a: seen.append(a))
        self.assertEqual(seen, [(50, 100, 50 / 1.5), (50, 100, 0 / 1.5), (100, 100, 0.0)])
        self.assertEqual(self.clock.sleeps, [0.25] * 4)

    def test_progress_at_exactly_one_second(self):
        seen = []
        net = FakeNet(b"x" * 100)
        self.run_dl(net, streams=2, threads=FakeThreading([0, 3]), clock=FakeClock(step=0.5),
                    progress=lambda *a: seen.append(a))
        self.assertEqual(seen, [(50, 100, 50.0), (100, 100, 0.0)])

    def test_progress_speed_between_ticks(self):
        seen = []
        net = FakeNet(b"x" * 90)
        self.run_dl(net, streams=3, threads=FakeThreading([0, 2, 3]), clock=FakeClock(step=0.5),
                    progress=lambda *a: seen.append(a))
        self.assertEqual(seen, [(30, 90, 30.0), (60, 90, 30.0), (90, 90, 0.0)])

    def test_progress_final_is_float_zero(self):
        seen = []
        self.run_dl(FakeNet(b"abc"), progress=lambda *a: seen.append(a))
        self.assertEqual(seen, [(3, 3, 0.0)])
        self.assertIsInstance(seen[0][2], float)


class Fuzz(Base):
    @settings(derandomize=True, deadline=None, max_examples=150, suppress_health_check=ONE_RUNNER)
    @given(st.binary(max_size=300), st.integers(min_value=-3, max_value=40), st.booleans(), st.booleans())
    def test_any_size_and_streams(self, data, streams, ranges, length):
        self.setUp()
        net = FakeNet(data, length="auto" if length else None, accept="bytes" if ranges else None)
        self.assertEqual(self.run_dl(net, streams=streams, sha256=hashlib.sha256(data).hexdigest()), self.out)
        self.assertEqual(self.content(), data)
        self.assertEqual(os.listdir(self.dir), ["o.bin"])
        n = len(net.gets())
        self.assertLessEqual(n, max(1, min(streams, 32)))
        if not (ranges and length and data):
            self.assertEqual(n, 1)

    @settings(derandomize=True, deadline=None, max_examples=60, suppress_health_check=ONE_RUNNER)
    @given(st.binary(min_size=1, max_size=100), st.integers(min_value=1, max_value=8),
           st.dictionaries(st.integers(min_value=0, max_value=20), st.sampled_from(["refuse", "short"])))
    def test_faults_never_give_wrong_bytes(self, data, streams, faults):
        self.setUp()
        net = FakeNet(data, faults=faults)
        try:
            self.run_dl(net, streams=streams)
        except IOError as e:
            self.assertTrue(str(e).startswith("download failed: "))
            self.assertEqual(os.listdir(self.dir), [])
        else:
            self.assertEqual(self.content(), data)


if __name__ == "__main__":
    unittest.main()
