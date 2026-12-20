import threading
import unittest
from unittest import mock

from app.cytb import jobs


class SyncThread:
    """Stands in for threading.Thread: records its arguments and runs the target at start()."""
    made = []

    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs
        SyncThread.made.append(self)

    def start(self):
        self.kwargs["target"]()


class JobTests(unittest.TestCase):
    def test_new_job_fields(self):
        with mock.patch.object(jobs.time, "time", return_value=123.5):
            j = jobs.Job("scan")
        self.assertEqual(j.name, "scan")
        self.assertEqual(j.status, "running")
        self.assertEqual(j.error, "")
        self.assertEqual(j.items, {})
        self.assertEqual(j.progress, {})
        self.assertIsNone(j.result)
        self.assertEqual(j.log, [])
        self.assertEqual(j.started, 123.5)

    def test_item_with_detail(self):
        j = jobs.Job("x")
        j.item("a.b", "off", "Already Off")
        self.assertEqual(j.items, {"a.b": {"status": "off", "detail": "Already Off"}})

    def test_item_default_detail_empty(self):
        j = jobs.Job("x")
        j.item("a.b", "off")
        self.assertEqual(j.items["a.b"], {"status": "off", "detail": ""})

    def test_item_overwrites(self):
        j = jobs.Job("x")
        j.item("k", "one")
        j.item("k", "two", "d")
        self.assertEqual(j.items, {"k": {"status": "two", "detail": "d"}})

    def test_to_dict_exact(self):
        j = jobs.Job("clean")
        j.status, j.error, j.result = "failed", "boom", {"r": 1}
        j.item("p", "s", "d")
        j.progress = {"done": 1}
        j.log = ["l1", "l2"]
        self.assertEqual(j.to_dict(), {"name": "clean", "status": "failed", "error": "boom",
                                       "items": {"p": {"status": "s", "detail": "d"}},
                                       "progress": {"done": 1}, "result": {"r": 1}, "log": ["l1", "l2"]})

    def test_to_dict_keeps_last_200_log_lines(self):
        j = jobs.Job("x")
        j.log = [str(i) for i in range(250)]
        log = j.to_dict()["log"]
        self.assertEqual(len(log), 200)
        self.assertEqual(log[0], "50")
        self.assertEqual(log[-1], "249")

    def test_to_dict_short_log_whole(self):
        j = jobs.Job("x")
        j.log = [str(i) for i in range(201)]
        self.assertEqual(j.to_dict()["log"], [str(i) for i in range(1, 201)])


class JobsSyncTests(unittest.TestCase):
    """Threads replaced by a synchronous stand-in, so the results are fixed when start() returns."""

    def setUp(self):
        SyncThread.made = []
        p = mock.patch.object(jobs.threading, "Thread", SyncThread)
        p.start()
        self.addCleanup(p.stop)

    def test_idle_state(self):
        self.assertEqual(jobs.Jobs().state(), {"status": "idle"})
        self.assertIsNone(jobs.Jobs().current)

    def test_success_sets_result_and_done(self):
        js = jobs.Jobs()
        job = js.start("dl", lambda j: 42)
        self.assertIs(js.current, job)
        self.assertEqual(job.name, "dl")
        self.assertEqual(job.result, 42)
        self.assertEqual(job.status, "done")
        self.assertEqual(job.error, "")
        self.assertEqual(job.log, [])
        self.assertEqual(js.state(), job.to_dict())

    def test_fn_gets_the_job(self):
        seen = []
        job = jobs.Jobs().start("a", lambda j: seen.append(j))
        self.assertEqual(seen, [job])

    def test_thread_is_daemon_with_target_only(self):
        jobs.Jobs().start("a", lambda j: None)
        self.assertEqual(len(SyncThread.made), 1)
        t = SyncThread.made[0]
        self.assertEqual(t.args, ())
        self.assertEqual(set(t.kwargs), {"target", "daemon"})
        self.assertIs(t.kwargs["daemon"], True)

    def test_failure_message(self):
        def bad(j):
            raise ValueError("no network")
        job = jobs.Jobs().start("a", bad)
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.error, "no network")
        self.assertIsNone(job.result)
        self.assertEqual(len(job.log), 1)
        self.assertIn("Traceback", job.log[0])
        self.assertIn("ValueError: no network", job.log[0])

    def test_failure_without_message_uses_class_name(self):
        def bad(j):
            raise KeyError()
        job = jobs.Jobs().start("a", bad)
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.error, "KeyError")

    def test_failure_keeps_earlier_log(self):
        def bad(j):
            j.log.append("step")
            raise RuntimeError("x")
        job = jobs.Jobs().start("a", bad)
        self.assertEqual(job.log[0], "step")
        self.assertEqual(len(job.log), 2)

    def test_new_job_allowed_after_done_or_failed(self):
        js = jobs.Jobs()
        first = js.start("a", lambda j: 1)
        second = js.start("b", lambda j: 1 / 0)
        self.assertIsNot(first, second)
        self.assertEqual(second.status, "failed")
        third = js.start("c", lambda j: 3)
        self.assertIs(js.current, third)
        self.assertEqual(js.state()["name"], "c")

    def test_second_start_refused_while_running(self):
        js = jobs.Jobs()
        js.current = jobs.Job("busy")
        with self.assertRaises(RuntimeError) as cm:
            js.start("other", lambda j: None)
        self.assertEqual(str(cm.exception), "Another Task Is Still Running")
        self.assertEqual(js.current.name, "busy")
        self.assertEqual(SyncThread.made, [])

    def test_lock_is_held_during_check(self):
        js = jobs.Jobs()
        lock = mock.MagicMock()
        js._lock = lock
        js.start("a", lambda j: None)
        lock.__enter__.assert_called_once()
        lock.__exit__.assert_called_once()

    def test_own_lock_is_a_lock(self):
        js = jobs.Jobs()
        self.assertTrue(js._lock.acquire(blocking=False))
        js._lock.release()


class JobsRealThreadTests(unittest.TestCase):
    def test_runs_on_another_thread_and_refuses_overlap(self):
        js = jobs.Jobs()
        go, entered = threading.Event(), threading.Event()
        where = []

        def fn(j):
            where.append(threading.current_thread())
            entered.set()
            go.wait(5)
            return "ok"
        job = js.start("long", fn)
        self.assertTrue(entered.wait(5))
        self.assertIsNot(where[0], threading.current_thread())
        self.assertTrue(where[0].daemon)
        self.assertEqual(js.state()["status"], "running")
        with self.assertRaises(RuntimeError):
            js.start("other", lambda j: None)
        go.set()
        where[0].join(5)
        self.assertEqual(job.status, "done")
        self.assertEqual(job.result, "ok")


if __name__ == "__main__":
    unittest.main()
