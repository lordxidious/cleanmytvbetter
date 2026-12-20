"""The local server: token checks, the API calls, the page, the live relay. The handler is driven directly on
in-memory streams; one test starts the real server on 127.0.0.1 with a free port."""
import http.client
import io
import json
import os
import threading
import unittest
from unittest import mock

from hypothesis import given, settings, strategies as st

from app.cytb import paths, server

TOKEN = server.TOKEN


class FakeApi:
    """Records each call; ping returns what it was given."""
    hidden = "not callable"

    def __init__(self):
        self.calls = []

    def ping(self, arg):
        self.calls.append(arg)
        return {"got": arg}

    def boom(self, arg):
        raise ValueError("boom")

    def silent(self, arg):
        raise RuntimeError()

    def queue_apks(self, arg):
        self.calls.append(("queue", arg))
        return 1

    def _secret(self, arg):
        self.calls.append(("secret", arg))
        return 1

    def _adb(self):
        return "ADB"


def handler(method, path, headers=None, body=b"", api=None):
    h = server.Handler.__new__(server.Handler)
    h.path = path
    h.command = method
    h.request_version = "HTTP/1.1"
    h.requestline = "%s %s HTTP/1.1" % (method, path)
    h.client_address = ("127.0.0.1", 1)
    raw = "".join("%s: %s\r\n" % kv for kv in (headers or {}).items()) + "\r\n"
    h.headers = http.client.parse_headers(io.BytesIO(raw.encode()))
    h.rfile = io.BytesIO(body)
    h.wfile = io.BytesIO()
    h.api = api if api is not None else FakeApi()
    return h


def parse(h):
    head, _, body = h.wfile.getvalue().partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    code = int(lines[0].split()[1])
    hdrs = {}
    for line in lines[1:]:
        k, _, v = line.partition(": ")
        hdrs[k] = v
    return code, hdrs, body


def post(path, body=b"", token=TOKEN, api=None, length=True):
    headers = {}
    if token is not None:
        headers["X-Token"] = token
    if length:
        headers["Content-Length"] = str(len(body))
    h = handler("POST", path, headers, body, api)
    h.do_POST()
    return h, parse(h)


def answer(path, body=b"", **kw):
    h, (code, hdrs, data) = post(path, body, **kw)
    return code, json.loads(data)


class Send(unittest.TestCase):
    def test_json_body_and_headers(self):
        h = handler("GET", "/")
        h._send(201, {"a": 1})
        code, hdrs, body = parse(h)
        self.assertEqual(code, 201)
        self.assertEqual(body, json.dumps({"a": 1}).encode())
        self.assertEqual(hdrs["Content-Type"], "application/json")
        self.assertEqual(hdrs["Content-Length"], str(len(body)))
        self.assertEqual(hdrs["Cache-Control"], "no-store")

    def test_bytes_body_sent_as_is(self):
        h = handler("GET", "/")
        h._send(200, b"<p>hi</p>", "text/plain")
        code, hdrs, body = parse(h)
        self.assertEqual(body, b"<p>hi</p>")
        self.assertEqual(hdrs["Content-Type"], "text/plain")
        self.assertEqual(hdrs["Content-Length"], "9")

    def test_log_message_is_quiet(self):
        h = handler("GET", "/")
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            h.log_message("%s", "x")
            h._send(200, {})
        self.assertEqual(err.getvalue(), "")


class Get(unittest.TestCase):
    def page(self):
        with open(os.path.join(paths.program_dir(), "ui", "dashboard.html"), "rb") as f:
            return f.read()

    def get(self, path, headers=None):
        h = handler("GET", path, headers)
        h.do_GET()
        return parse(h)

    def test_root_serves_dashboard(self):
        code, hdrs, body = self.get("/")
        self.assertEqual(code, 200)
        self.assertEqual(body, self.page())
        self.assertEqual(hdrs["Content-Type"], "text/html; charset=utf-8")

    def test_index_html_and_query(self):
        for p in ("/index.html", "/?x=1", "/index.html?a=b"):
            code, _, body = self.get(p)
            self.assertEqual((code, body), (200, self.page()), p)

    def test_other_paths_not_found(self):
        for p in ("/x", "/index.htm", "/api/ping", "/ui/dashboard.html", "x/"):
            code, hdrs, body = self.get(p)
            self.assertEqual(code, 404, p)
            self.assertEqual(json.loads(body), {"error": "not found"})
            self.assertEqual(hdrs["Content-Type"], "application/json")

    def test_live_needs_token(self):
        with mock.patch.object(server, "LIVE") as live:
            for headers in ({}, {"X-Token": "wrong"}):
                code, _, body = self.get("/live", headers)
                self.assertEqual(code, 403)
                self.assertEqual(json.loads(body), {"error": "forbidden"})
        live.start.assert_not_called()

    def test_live_with_token_relays(self):
        sock = mock.Mock()
        sock.recv.side_effect = [b"ab", b""]
        with mock.patch.object(server, "LIVE") as live:
            live.start.return_value = sock
            code, _, body = self.get("/live", {"X-Token": TOKEN})
        self.assertEqual((code, body), (200, b"ab"))

    def test_live_with_query_is_not_live(self):
        with mock.patch.object(server, "LIVE") as live:
            code, _, _ = self.get("/live?x", {"X-Token": TOKEN})
        self.assertEqual(code, 404)
        live.start.assert_not_called()


class Live(unittest.TestCase):
    def run_live(self, chunks, api=None):
        sock = mock.Mock()
        sock.recv.side_effect = chunks
        h = handler("GET", "/live", {"X-Token": TOKEN}, api=api)
        h.wfile = mock.Mock(wraps=io.BytesIO())
        with mock.patch.object(server, "LIVE") as live:
            live.start.return_value = sock
            h._live()
        return h, sock, live

    def out(self, h):
        h2 = handler("GET", "/")
        h2.wfile = h.wfile._mock_wraps
        return parse(h2)

    def test_relays_every_chunk_then_stops(self):
        h, sock, live = self.run_live([b"ab", b"cd", b""])
        code, hdrs, body = self.out(h)
        self.assertEqual(code, 200)
        self.assertEqual(body, b"abcd")
        self.assertEqual(hdrs["Content-Type"], "application/octet-stream")
        self.assertEqual(hdrs["Cache-Control"], "no-store")
        self.assertEqual(hdrs["Connection"], "close")
        self.assertNotIn("Content-Length", hdrs)
        live.start.assert_called_once_with("ADB")
        live.stop.assert_called_once_with(only=sock)
        self.assertEqual(sock.recv.call_args_list, [mock.call(65536)] * 3)

    def test_flushes_each_chunk(self):
        h, sock, live = self.run_live([b"ab", b"cd", b""])
        names = [c[0] for c in h.wfile.method_calls if c[0] in ("write", "flush")]
        self.assertEqual(names[-4:], ["write", "flush", "write", "flush"])

    def test_socket_error_ends_quietly(self):
        h, sock, live = self.run_live([b"ab", OSError("gone")])
        code, _, body = self.out(h)
        self.assertEqual((code, body), (200, b"ab"))
        live.stop.assert_called_once_with(only=sock)

    def test_other_error_still_stops(self):
        sock = mock.Mock()
        sock.recv.side_effect = ValueError("bad")
        h = handler("GET", "/live")
        with mock.patch.object(server, "LIVE") as live:
            live.start.return_value = sock
            with self.assertRaises(ValueError):
                h._live()
        live.stop.assert_called_once_with(only=sock)

    def test_start_failure_is_503_and_noted(self):
        h = handler("GET", "/live")
        with mock.patch.object(server, "LIVE") as live, mock.patch("app.cytb.trace.note") as note:
            live.start.side_effect = RuntimeError("no tv")
            h._live()
        code, hdrs, body = parse(h)
        self.assertEqual(code, 503)
        self.assertEqual(json.loads(body), {"error": "no tv"})
        note.assert_called_once_with("live view did not start: no tv")
        live.stop.assert_not_called()

    def test_adb_failure_is_503(self):
        api = FakeApi()
        api._adb = mock.Mock(side_effect=RuntimeError("ADB Is Not Installed"))
        h = handler("GET", "/live", api=api)
        with mock.patch.object(server, "LIVE") as live, mock.patch("app.cytb.trace.note"):
            h._live()
        self.assertEqual(parse(h)[0], 503)
        live.start.assert_not_called()


class Post(unittest.TestCase):
    def test_call_returns_data(self):
        api = FakeApi()
        code, data = answer("/api/ping", b'{"a": 1}', api=api)
        self.assertEqual((code, data), (200, {"ok": True, "data": {"got": {"a": 1}}}))
        self.assertEqual(api.calls, [{"a": 1}])

    def test_json_content_type(self):
        h, (code, hdrs, body) = post("/api/ping", b"{}")
        self.assertEqual(hdrs["Content-Type"], "application/json")

    def test_wrong_or_missing_token_forbidden(self):
        for token in (None, "", "wrong", TOKEN + "x"):
            api = FakeApi()
            code, data = answer("/api/ping", b"{}", token=token, api=api)
            self.assertEqual((code, data), (403, {"error": "forbidden"}), token)
            self.assertEqual(api.calls, [])

    def test_path_outside_api_forbidden(self):
        for p in ("/ping", "/apix/ping", "api/ping", "/API/ping", "/live"):
            code, data = answer(p, b"{}")
            self.assertEqual((code, data), (403, {"error": "forbidden"}), p)

    def test_unknown_private_and_hidden_calls(self):
        api = FakeApi()
        for p in ("/api/nope", "/api/_secret", "/api/queue_apks", "/api/hidden", "/api/", "/api/__init__",
                  "/api/ping/", "/api//ping"):
            code, data = answer(p, b"{}", api=api)
            self.assertEqual((code, data), (404, {"error": "unknown call"}), p)
        self.assertEqual(api.calls, [])

    def test_name_starts_right_after_api(self):
        api = FakeApi()
        self.assertEqual(answer("/api/ping", b"{}", api=api)[1]["ok"], True)
        self.assertEqual(answer("/api/ing", b"{}", api=api)[0], 404)

    def test_empty_body_is_empty_dict(self):
        api = FakeApi()
        code, data = answer("/api/ping", b"", api=api)
        self.assertEqual(data, {"ok": True, "data": {"got": {}}})

    def test_no_length_reads_nothing(self):
        api = FakeApi()
        code, data = answer("/api/ping", b"[", api=api, length=False)
        self.assertEqual(data, {"ok": True, "data": {"got": {}}})

    def test_length_header_bounds_read(self):
        api = FakeApi()
        h = handler("POST", "/api/ping", {"X-Token": TOKEN, "Content-Length": "8"}, b'{"a": 1}garbage', api)
        h.do_POST()
        self.assertEqual(json.loads(parse(h)[2]), {"ok": True, "data": {"got": {"a": 1}}})

    def test_body_capped_at_one_megabyte(self):
        limit = 1 << 20
        doc = b'{"a": 1}'
        body = doc + b" " * (limit - len(doc)) + b"x"
        api = FakeApi()
        h = handler("POST", "/api/ping", {"X-Token": TOKEN, "Content-Length": str(len(body))}, body, api)
        h.do_POST()
        self.assertEqual(json.loads(parse(h)[2]), {"ok": True, "data": {"got": {"a": 1}}})

    def test_one_byte_short_of_cap_is_read_whole(self):
        limit = 1 << 20
        doc = b'{"a": 1}'
        body = doc + b" " * (limit - len(doc) - 1) + b"x"
        h = handler("POST", "/api/ping", {"X-Token": TOKEN, "Content-Length": str(len(body))}, body)
        h.do_POST()
        self.assertIs(json.loads(parse(h)[2])["ok"], False)

    def test_non_dict_body_becomes_empty_dict(self):
        for body in (b"[1, 2]", b"7", b'"s"', b"null"):
            api = FakeApi()
            code, data = answer("/api/ping", body, api=api)
            self.assertEqual(data, {"ok": True, "data": {"got": {}}}, body)

    def test_bad_json_reported(self):
        code, data = answer("/api/ping", b"{nope")
        self.assertEqual(code, 200)
        self.assertIs(data["ok"], False)
        self.assertTrue(data["error"])
        self.assertEqual(set(data), {"ok", "error"})

    def test_bad_length_reported(self):
        h = handler("POST", "/api/ping", {"X-Token": TOKEN, "Content-Length": "abc"}, b"{}")
        h.do_POST()
        data = json.loads(parse(h)[2])
        self.assertIs(data["ok"], False)
        self.assertIn("abc", data["error"])

    def test_error_message_sent_back(self):
        self.assertEqual(answer("/api/boom", b"{}"), (200, {"ok": False, "error": "boom"}))

    def test_empty_error_uses_class_name(self):
        self.assertEqual(answer("/api/silent", b"{}"), (200, {"ok": False, "error": "RuntimeError"}))


class HeaderNames(unittest.TestCase):
    """The handler asks for headers by their usual names (a case-sensitive mapping shows the name used)."""
    def test_post_token_and_length(self):
        h = handler("POST", "/api/ping", body=b'{"a": 1}garbage')
        h.headers = {"X-Token": TOKEN, "Content-Length": "8"}
        h.do_POST()
        self.assertEqual(json.loads(parse(h)[2]), {"ok": True, "data": {"got": {"a": 1}}})

    def test_live_token(self):
        sock = mock.Mock()
        sock.recv.side_effect = [b"z", b""]
        h = handler("GET", "/live")
        h.headers = {"X-Token": TOKEN}
        with mock.patch.object(server, "LIVE") as live:
            live.start.return_value = sock
            h.do_GET()
        self.assertEqual(parse(h)[0], 200)


class PostFuzz(unittest.TestCase):
    def test_any_body_gets_a_json_answer(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.binary(max_size=64))
        def check(body):
            code, data = answer("/api/ping", body)
            self.assertEqual(code, 200)
            self.assertIn(data["ok"], (True, False))
        check()

    def test_any_path_is_safe(self):
        @settings(derandomize=True, deadline=None, max_examples=200)
        @given(st.text(max_size=20))
        def check(name):
            api = FakeApi()
            code, data = answer("/api/" + name, b"{}", api=api)
            if name == "ping":
                self.assertEqual(code, 200)
            else:
                self.assertIn(code, (200, 404))
                if name.startswith("_") or name == "queue_apks":
                    self.assertEqual(code, 404)
            self.assertNotIn(("secret", {}), api.calls)
            self.assertNotIn(("queue", {}), api.calls)
        check()

    def test_wrong_token_always_forbidden(self):
        @settings(derandomize=True, deadline=None, max_examples=100)
        @given(st.text(max_size=40))
        def check(token):
            if token == TOKEN:
                return
            try:
                token.encode("latin-1")
            except UnicodeEncodeError:
                return
            if "\r" in token or "\n" in token or token.strip() != token:
                return
            code, data = answer("/api/ping", b"{}", token=token)
            self.assertEqual(code, 403)
        check()


class Start(unittest.TestCase):
    def setUp(self):
        self.old_api = server.Handler.api
        self.srv = None
        self.threads = []

    def tearDown(self):
        if self.srv is not None:
            if any(kw.get("target") == self.srv.serve_forever for kw in self.threads):
                self.srv.shutdown()     # waits forever if it never served
            self.srv.server_close()
        server.Handler.api = self.old_api

    def test_threads_are_daemons(self):
        self.assertIs(server.Server.daemon_threads, True)

    def test_start_serves_on_localhost(self):
        made, bound = [], []
        real, real_server = threading.Thread, server.Server

        def thread(*a, **kw):
            made.append(kw)
            self.threads.append(kw)
            return real(*a, **kw)

        def make_server(address, handler_cls):
            bound.append((address, handler_cls))
            return real_server(address, handler_cls)

        with mock.patch.object(server, "Api", return_value=FakeApi()) as api_cls, \
                mock.patch.object(server.threading, "Thread", side_effect=thread), \
                mock.patch.object(server, "Server", side_effect=make_server):
            self.srv, url = server.start()
        self.assertEqual(bound, [(("127.0.0.1", 0), server.Handler)])
        api_cls.assert_called_once_with()
        self.assertIsInstance(server.Handler.api, FakeApi)
        host, port = self.srv.server_address
        self.assertEqual(host, "127.0.0.1")
        self.assertGreater(port, 0)
        self.assertEqual(url, "http://127.0.0.1:%d/#%s" % (port, TOKEN))
        self.assertEqual(len(made), 1)
        self.assertIs(made[0]["daemon"], True)
        self.assertEqual(made[0].get("target"), self.srv.serve_forever)
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("POST", "/api/ping", body=b'{"x": 2}', headers={"X-Token": TOKEN})
        r = conn.getresponse()
        self.assertEqual(json.loads(r.read()), {"ok": True, "data": {"got": {"x": 2}}})
        conn.close()


if __name__ == "__main__":
    unittest.main()
