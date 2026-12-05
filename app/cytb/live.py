"""Real-time Live view: scrcpy's server (Apache-2.0, pinned to SERVER_VERSION) runs on the TV through adb and
streams its screen as H.264. The app relays the stream to the window, which decodes it.

Stream format (scrcpy 3.3.4, server/.../device/Streamer.java and DesktopConnection.java):
  1 dummy byte (forward tunnel), then 12 bytes codec meta (u32 codec id, u32 width, u32 height),
  then packets, each with a 12-byte header: u64 PTS with bit 63 = config packet, bit 62 = key frame; u32 size."""
import atexit
import random
import re
import socket
import subprocess
import threading
import time

from . import paths
from . import trace
from .adb import home

SERVER_VERSION = "3.3.4"
SERVER_FILE = "scrcpy-server-v" + SERVER_VERSION
ON_TV = "/data/local/tmp/cytb-scrcpy-server.jar"
MAX_SIZE = 1280            # longest side of the picture, in pixels
MAX_FPS = 60
BIT_RATE = 6000000


def server_args(scid):
    """The arguments that start scrcpy's server for one video-only stream (no audio, no control, screen left on)."""
    return ["shell", "CLASSPATH=" + ON_TV, "app_process", "/", "com.genymobile.scrcpy.Server", SERVER_VERSION,
            "scid=%08x" % scid, "log_level=warn", "audio=false", "control=false", "tunnel_forward=true",
            "send_device_meta=false", "video_codec=h264", "max_size=%d" % MAX_SIZE, "max_fps=%d" % MAX_FPS,
            "video_bit_rate=%d" % BIT_RATE, "video_codec_options=i-frame-interval=1",   # a full frame every second
            "power_on=false", "cleanup=true"]


class Live:
    """One stream at a time. start() returns the connected socket with the dummy byte already read."""

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = self.sock = self.port = self.adb = None

    def start(self, adb, popen=subprocess.Popen, connect=socket.create_connection, wait=8.0):
        self.stop()
        with self.lock:
            jar = paths.resource("platforms", "android", SERVER_FILE)
            rc, out = adb.run("push", jar, ON_TV, timeout=30)
            if rc != 0:
                raise RuntimeError("Could Not Copy The Live View Helper To The TV")
            scid = random.randrange(1, 0x7FFFFFFF)
            rc, out = adb.run("forward", "tcp:0", "localabstract:scrcpy_%08x" % scid, timeout=10)
            m = re.search(r"(\d+)", out or "")
            if rc != 0 or not m:
                raise RuntimeError("Could Not Open The Live View Link")
            self.adb, self.port = adb, int(m.group(1))
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            out = trace.open_log("live-server.txt")      # what scrcpy's server says, for finding faults
            self.proc = popen(adb._args(*server_args(scid)), cwd=home(adb.exe), stdin=subprocess.DEVNULL,
                              stdout=out, stderr=out, creationflags=flags)
            if out is not subprocess.DEVNULL:
                out.close()
            # Until the server listens, adb accepts the connection and closes it at once: retry until the dummy byte.
            end = time.monotonic() + wait
            while time.monotonic() < end:
                if self.proc.poll() is not None:
                    break
                try:
                    s = connect(("127.0.0.1", self.port), timeout=2)
                    s.settimeout(5)
                    if s.recv(1) == b"\x00":
                        s.settimeout(None)
                        self.sock = s
                        return s
                    s.close()
                except OSError:
                    pass
                time.sleep(0.2)
        self.stop()
        trace.note("live view did not start: the helper on the TV never answered")
        raise RuntimeError("Live View Did Not Start")

    def stop(self, only=None):
        """Stop the stream. With only, stop it only if that socket is still the current stream's."""
        with self.lock:
            if only is not None and only is not self.sock:
                return
            if self.sock:
                try:
                    self.sock.close()
                except OSError:
                    pass
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            if self.adb and self.port:
                self.adb.run("forward", "--remove", "tcp:%d" % self.port, timeout=10)
            self.proc = self.sock = self.port = self.adb = None


LIVE = Live()
atexit.register(LIVE.stop)      # closing the app ends the stream and the helper on the TV
