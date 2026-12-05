"""Downloads a file in parallel byte ranges with a live progress callback, then checks its SHA-256.
Falls back to one stream when the server does not take byte ranges."""
import hashlib
import os
import threading
import time
import urllib.request

UA = "CleanYourTVBetter"


def _head(url, timeout):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.geturl(), int(r.headers.get("Content-Length") or 0), "bytes" in (r.headers.get("Accept-Ranges") or "")


def download(url, out_path, streams=16, sha256=None, progress=lambda done, total, speed: None, timeout=30,
             tries=3):
    """Download url to out_path. progress(done bytes, total bytes, bytes per second) is called about once a
    second. Raises on failure; a file that fails its checksum is deleted."""
    src, total, ranges = _head(url, timeout)
    if total <= 0 or not ranges:
        streams = 1
    streams = max(1, min(streams, 32))
    chunk = -(-total // streams) if total > 0 else 0
    parts = []
    for i in range(streams):
        start = i * chunk
        if total > 0 and start >= total:
            break
        end = min(start + chunk, total) - 1 if total > 0 else None
        parts.append({"start": start, "end": end, "file": "%s.part%02d" % (out_path, i), "got": 0, "err": None})
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    def fetch(p):
        for attempt in range(tries):
            p["got"], p["err"] = 0, None
            headers = {"User-Agent": UA}
            if streams > 1:
                headers["Range"] = "bytes=%d-%d" % (p["start"], p["end"])
            try:
                with urllib.request.urlopen(urllib.request.Request(src, headers=headers), timeout=timeout) as r, \
                        open(p["file"], "wb") as f:
                    while True:
                        b = r.read(1 << 16)
                        if not b:
                            break
                        f.write(b)
                        p["got"] += len(b)
                want = (p["end"] - p["start"] + 1) if streams > 1 else total
                if want and p["got"] != want:
                    raise IOError("stream ended early")
                return
            except Exception as e:  # noqa: BLE001 - retried, then reported
                p["err"] = e
                time.sleep(1 + attempt)

    threads = [threading.Thread(target=fetch, args=(p,), daemon=True) for p in parts]
    for t in threads:
        t.start()
    last_t, last_b = time.monotonic(), 0
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.25)
            now, done = time.monotonic(), sum(p["got"] for p in parts)
            if now - last_t >= 1:
                progress(done, total, (done - last_b) / (now - last_t))
                last_t, last_b = now, done
        failed = [p for p in parts if p["err"]]
        if failed:
            raise IOError("download failed: %s" % failed[0]["err"])
        with open(out_path, "wb") as out:
            for p in parts:
                with open(p["file"], "rb") as f:
                    while True:
                        b = f.read(1 << 20)
                        if not b:
                            break
                        out.write(b)
        progress(os.path.getsize(out_path), total or os.path.getsize(out_path), 0.0)
    finally:
        for p in parts:
            try:
                os.remove(p["file"])
            except OSError:
                pass
    if sha256:
        h = hashlib.sha256()
        with open(out_path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        if h.hexdigest().lower() != sha256.lower():
            os.remove(out_path)
            raise IOError("checksum verification failed")
    return out_path
