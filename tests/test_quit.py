"""Quitting's waits (v1.0.0.8, review T-2): everything is saved before any wait, the jobs are
waited for together at most QUIT_WAIT_S (before: 20 s for the app's jobs, then 20 s for each
Update button's), and a job still running after that ends with the process instead of
Qt's abort at exit. Offscreen, temporary userdata, fake work (no network)."""
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_ui import QApplication, UiTestCase


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class QuitWaitTests(UiTestCase):
    def hanging_work(self):
        """A job's work that answers only when released (a network read in flight that
        doesn't look at its cancel flag)."""
        release, started = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def price_work(report):
            started.set()
            release.wait(30)

        def update_work(report, cancelled):
            started.set()
            release.wait(30)
        return release, started, price_work, update_work

    def test_saved_before_the_wait_and_one_short_wait_for_all(self):
        from windhover.storage import Store
        from windhover.ui import app as app_module, jobs
        from windhover.ui.price_job import PriceJob
        app = self.make_app()
        release, started, price_work, update_work = self.hanging_work()
        job = PriceJob(price_work, 1)
        app.threads.start(job)
        self.assertTrue(started.wait(5))
        started.clear()
        app.trade_data_task.start(update_work, lambda j: (True, ""), "…")
        self.assertTrue(started.wait(5))
        order = []
        real_close, real_wait = Store.close, jobs.Jobs.wait_closed

        def close(store):
            order.append("store closed")
            return real_close(store)

        def wait(owner, until):
            order.append("wait")
            return real_wait(owner, until)
        with mock.patch.object(app_module, "QUIT_WAIT_S", 0.5), \
                mock.patch.object(Store, "close", close), \
                mock.patch.object(jobs.Jobs, "wait_closed", wait):
            t = time.monotonic()
            app.quit()
            took = time.monotonic() - t
        self.assertLess(took, 2.0)                     # 0.5 s for both, not 20 s each
        self.assertEqual(order[0], "store closed")     # saved before anything is waited for
        self.assertEqual(order.count("wait"), 4)       # the app's jobs and the three Update tasks
        self.assertEqual(app.jobs_left_running, 2)
        with self.assertRaises(sqlite3.ProgrammingError):
            app.store.db.execute("SELECT 1")
        release.set()                                  # let the threads end before Qt goes
        self.assertTrue(job.wait(10000))

    def test_a_job_that_ends_in_time_is_waited_for(self):
        from windhover.ui.price_job import PriceJob
        app = self.make_app()
        started = threading.Event()

        def quick(report):
            started.set()
            time.sleep(0.2)
        job = PriceJob(quick, 1)
        app.threads.start(job)
        self.assertTrue(started.wait(5))
        app.quit()
        self.assertEqual(app.jobs_left_running, 0)
        self.assertTrue(job.isFinished())


class EndWithJobsLeftTests(unittest.TestCase):
    def test_the_process_ends_only_when_jobs_were_left_and_says_so(self):
        from windhover import errorlog
        from windhover.ui.app import end_if_jobs_left
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            ended = []
            end_if_jobs_left(SimpleNamespace(jobs_left_running=0), folder, ended.append)
            end_if_jobs_left(None, folder, ended.append)   # the start failed: no app
            self.assertEqual(ended, [])
            self.assertFalse(errorlog.log_path(folder).exists())
            end_if_jobs_left(SimpleNamespace(jobs_left_running=2), folder, ended.append)
            self.assertEqual(ended, [0])
            text = errorlog.log_path(folder).read_text(encoding="utf-8")
            self.assertIn("Quit: 2 worker thread(s) still running", text)
            self.assertIn("everything was saved before", text)

    def test_the_watchdog_outlasts_the_wait(self):
        """crash.log's stack dump after a quit that doesn't end (crashlog.watch_quit, 15 s)
        comes only after the longest normal quit: the keyboard helper (1.5 s + 0.5 s), the
        PoB worker (1 s + 2 s) and the jobs' wait."""
        import inspect
        from windhover import crashlog
        from windhover.ui.app import QUIT_WAIT_S
        watchdog = inspect.signature(crashlog.watch_quit).parameters["seconds"].default
        self.assertGreater(watchdog, QUIT_WAIT_S + 2.0 + 3.0 + 2.0)


if __name__ == "__main__":
    unittest.main()
