"""Stand-ins for the Api unit tests: a job runner that runs on the test thread, and helpers to patch api.py's modules."""
from unittest import mock

from app.cytb import api as api_mod
from app.cytb.jobs import Job


class SyncJobs:
    """Records each start(name, fn); run() calls the last fn with a real Job on this thread."""

    def __init__(self):
        self.started = []

    def start(self, name, fn):
        self.started.append((name, fn))
        return None

    def run(self):
        name, fn = self.started[-1]
        job = Job(name)
        job.result = fn(job)
        return job

    def state(self):
        return {"status": "idle-fake"}


def patch_module(test, name, **attrs):
    """Patch api.<name> with a MagicMock for the rest of the test; returns the mock."""
    m = mock.MagicMock(**attrs)
    p = mock.patch.object(api_mod, name, m)
    p.start()
    test.addCleanup(p.stop)
    return m


def make_api(test, adb_exe="/t/adb"):
    """An Api with a SyncJobs runner, a mocked tools_setup and a mocked Adb class. Returns (api, tools, adb_cls)."""
    tools = patch_module(test, "tools_setup")
    tools.adb_path.return_value = adb_exe
    adb_cls = patch_module(test, "Adb")
    a = api_mod.Api()
    a.jobs = SyncJobs()
    return a, tools, adb_cls
