import hashlib
import http.server
import os
import tempfile
import threading
import unittest

from app.cytb import fastdl

DATA = os.urandom(1_234_567)


class RangeHandler(http.server.BaseHTTPRequestHandler):
    ranges = True

    def log_message(self, *a):
        pass

    def _head(self, code, length, extra=()):
        self.send_response(code)
        self.send_header("Content-Length", str(length))
        if self.ranges:
            self.send_header("Accept-Ranges", "bytes")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()

    def do_HEAD(self):
        self._head(200, len(DATA))

    def do_GET(self):
        rng = self.headers.get("Range")
        if rng and self.ranges:
            a, b = rng.split("=")[1].split("-")
            a, b = int(a), int(b)
            self._head(206, b - a + 1, [("Content-Range", "bytes %d-%d/%d" % (a, b, len(DATA)))])
            self.wfile.write(DATA[a:b + 1])
        else:
            self._head(200, len(DATA))
            self.wfile.write(DATA)


class NoRange(RangeHandler):
    ranges = False


def serve(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d/f.bin" % srv.server_address[1]


class Download(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.sha = hashlib.sha256(DATA).hexdigest()

    def test_multi_stream_matches_and_cleans_parts(self):
        srv, url = serve(RangeHandler)
        out = os.path.join(self.dir, "f.bin")
        fastdl.download(url, out, streams=16, sha256=self.sha)
        srv.shutdown()
        srv.server_close()
        with open(out, "rb") as f:
            self.assertEqual(f.read(), DATA)
        self.assertEqual(os.listdir(self.dir), ["f.bin"])

    def test_single_stream_when_no_ranges(self):
        srv, url = serve(NoRange)
        out = os.path.join(self.dir, "g.bin")
        fastdl.download(url, out, sha256=self.sha)
        srv.shutdown()
        srv.server_close()
        self.assertEqual(os.path.getsize(out), len(DATA))

    def test_bad_checksum_deletes_file(self):
        srv, url = serve(RangeHandler)
        out = os.path.join(self.dir, "h.bin")
        with self.assertRaises(IOError):
            fastdl.download(url, out, sha256="0" * 64)
        srv.shutdown()
        srv.server_close()
        self.assertFalse(os.path.exists(out))

    def test_progress_reaches_total(self):
        srv, url = serve(RangeHandler)
        seen = []
        fastdl.download(url, os.path.join(self.dir, "p.bin"), progress=lambda d, t, s: seen.append((d, t)))
        srv.shutdown()
        srv.server_close()
        self.assertEqual(seen[-1], (len(DATA), len(DATA)))


if __name__ == "__main__":
    unittest.main()
