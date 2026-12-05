"""Long tasks (downloads, cleaning, scans) run on a worker thread; the page polls their state."""
import threading
import time
import traceback


class Job:
    def __init__(self, name):
        self.name, self.status, self.error = name, "running", ""
        self.items, self.progress, self.result, self.log = {}, {}, None, []
        self.started = time.time()

    def item(self, key, status, detail=""):
        self.items[key] = {"status": status, "detail": detail}

    def to_dict(self):
        return {"name": self.name, "status": self.status, "error": self.error, "items": self.items,
                "progress": self.progress, "result": self.result, "log": self.log[-200:]}


class Jobs:
    def __init__(self):
        self.current, self._lock = None, threading.Lock()

    def start(self, name, fn):
        """Run fn(job) on a thread. Only one job at a time: a second start while one runs is refused."""
        with self._lock:
            if self.current and self.current.status == "running":
                raise RuntimeError("Another Task Is Still Running")
            job = Job(name)
            self.current = job

        def work():
            try:
                job.result = fn(job)
                job.status = "done"
            except Exception as e:  # noqa: BLE001 - shown to the user and logged
                job.status, job.error = "failed", str(e) or e.__class__.__name__
                job.log.append(traceback.format_exc())
        threading.Thread(target=work, daemon=True).start()
        return job

    def state(self):
        return self.current.to_dict() if self.current else {"status": "idle"}
