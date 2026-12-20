"""Stand-ins for tests/test_api_remote.py: a TV with a media volume, and a job runner that runs nothing by itself."""
import re

from app.cytb.jobs import Job

GET = "--stream 3 --get"


class VolumeTV:
    """Answers the volume shell commands and key presses the Remote page sends."""

    def __init__(self, level=5, lo=0, hi=15, keys_work=True, media=True, gets=None, set_ok=True, key_result="sent"):
        self.level, self.lo, self.hi = level, lo, hi
        self.keys_work, self.media, self.set_ok = keys_work, media, set_ok
        self.gets = list(gets or [])   # queued answers to the volume read: (rc, out)
        self.key_result = key_result
        self.sent, self.keys = [], []

    def shell(self, cmd, timeout=60):
        self.sent.append((cmd, timeout))
        if cmd.startswith("cmd media_session volume ") or cmd.startswith("media volume "):
            if not self.media:
                return 1, "media_session: not found"
            if cmd.endswith(GET):
                if self.gets:
                    return self.gets.pop(0)
                return 0, "volume is %d in range [%d..%d]" % (self.level, self.lo, self.hi)
            m = re.search(r"--set (\d+)$", cmd)
            if m:
                if not self.set_ok:
                    return 1, "Unknown command"
                self.level = int(m.group(1))
                return 0, ""
        return 0, "report"

    def key(self, code):
        self.keys.append(code)
        if self.keys_work and code in (24, 25):
            self.level = max(self.lo, min(self.hi, self.level + (1 if code == 24 else -1)))
        return self.key_result

    def sets(self):
        return [c for c, _ in self.sent if "--set" in c]


class FakeJobs:
    """Keeps the job a method starts; the test runs it on its own thread-free call."""

    def __init__(self, state=None):
        self.started = []
        self._state = state

    def start(self, name, fn):
        self.started.append((name, fn))
        return Job(name)

    def run(self, i=0):
        name, fn = self.started[i]
        job = Job(name)
        job.result = fn(job)
        return job

    def state(self):
        return self._state
