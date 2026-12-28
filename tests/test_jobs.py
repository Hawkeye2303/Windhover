"""v0.62.1: every worker thread is owned until Qt deleted it (ui/jobs.py) and Python's cycle
collector runs only on the UI thread while the app runs (ui/collector.py). The test crash of
2026-12-09: docs/status-notes.md "Crash note"."""
import gc
import re
import threading
import time
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import QApplication, UiTestCase, _wait_for

SRC = Path(__file__).resolve().parents[1] / "src" / "windhover"


def flush_deletes(qt):
    from PySide6.QtCore import QCoreApplication, QEvent
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qt.processEvents()


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class JobsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def job(self, gate=None):
        from windhover.ui.price_job import PriceJob

        def work(report):
            if gate is not None:
                while not gate.wait(0.01):
                    report("waiting")   # raises JobCancelled once cancelled
            return 7
        return PriceJob(work, 1)

    def test_owned_until_finished_then_deleted_the_qt_way(self):
        import shiboken6
        from windhover.ui.jobs import Jobs
        jobs, seen, results = Jobs(), [], []
        job = self.job()
        job.done.connect(results.append)
        self.assertTrue(jobs.start(job, seen.append))
        self.assertEqual(jobs.running(), [job])
        _wait_for(lambda: seen, 5)
        self.assertEqual(seen, [job])                 # once, on this thread, after the end
        self.assertTrue(job.isFinished())
        self.assertEqual(jobs.running(), [])
        self.assertTrue(shiboken6.isValid(job))       # deleted by Qt, not by Python ...
        flush_deletes(self.qt)
        self.assertFalse(shiboken6.isValid(job))      # ... at the next deletion pass
        jobs._prune()
        self.assertEqual(jobs._ending, [])

    def test_an_ended_job_lets_go_of_its_work(self):
        """The Ritual and Runeshape read's work holds the game's picture (1.0.16.24)."""
        import weakref
        from windhover.ui.price_job import PriceJob

        class Picture:
            pass
        picture = Picture()
        gone = weakref.ref(picture)
        job = PriceJob(lambda report, held=picture: bool(held), 1)
        del picture
        job.run()
        self.assertIsNone(gone())

    def test_shutdown_cancels_waits_and_never_calls_back(self):
        import shiboken6
        from windhover.ui.jobs import Jobs
        jobs, seen = Jobs(), []
        gate = threading.Event()
        job = self.job(gate)
        jobs.start(job, seen.append)
        _wait_for(lambda: job.isRunning(), 2)
        self.assertEqual(jobs.shutdown(5000), [])     # cancelled at its next report
        self.assertTrue(job.isFinished())
        flush_deletes(self.qt)
        self.assertEqual(seen, [])                    # a quit app's handler never runs
        self.assertFalse(shiboken6.isValid(job))
        later = self.job()
        self.assertFalse(jobs.start(later, seen.append))   # nothing new once quitting
        time.sleep(0.05)
        self.assertFalse(later.isRunning() if shiboken6.isValid(later) else False)
        flush_deletes(self.qt)
        self.assertEqual(seen, [])

    def test_a_job_that_outlives_the_wait_stays_referenced(self):
        from windhover.ui.price_job import PriceJob
        from windhover.ui.jobs import Jobs
        jobs, gate = Jobs(), threading.Event()
        job = PriceJob(lambda report: gate.wait(5), 1)   # ignores cancel
        jobs.start(job)
        _wait_for(lambda: job.isRunning(), 2)
        self.assertEqual(jobs.shutdown(50), [job])
        self.assertIn(job, jobs._ending)              # never freed while it runs
        gate.set()
        self.assertTrue(job.wait(5000))

    def test_only_jobs_py_starts_a_thread(self):
        """Every QThread goes through Jobs.start (no bare `job.start(` anywhere else)."""
        found = []
        for path in SRC.rglob("*.py"):
            if path.name == "jobs.py":
                continue
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\b\w*job\.start\(", line):
                    found.append(f"{path.relative_to(SRC)}:{n}: {line.strip()}")
        self.assertEqual(found, [])


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CollectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        from windhover.ui import collector
        self.assertFalse(collector.installed())
        self.addCleanup(gc.set_threshold, *gc.get_threshold())

    def test_install_and_release_are_counted(self):
        from windhover.ui import collector
        self.assertTrue(gc.isenabled())
        collector.install()
        collector.install()                       # two apps (tests)
        self.assertFalse(gc.isenabled())          # never by itself in another thread
        collector.release()
        self.assertFalse(gc.isenabled())
        collector.release()
        self.assertTrue(gc.isenabled())           # the last app quit
        collector.release()                       # an extra release changes nothing
        self.assertTrue(gc.isenabled())

    def test_collects_on_this_thread_when_due(self):
        from windhover.ui import collector
        c = collector.install()
        self.addCleanup(collector.release)
        self.assertGreaterEqual(c.timer.interval(), 250)   # CLAUDE.md 2: no faster timer
        gc.collect()
        gc.set_threshold(5, 10, 10)
        threads = []
        gc.callbacks.append(cb := lambda phase, info: threads.append(threading.get_ident()))
        self.addCleanup(gc.callbacks.remove, cb)
        garbage = []
        for _ in range(50):                       # cycles, as a dropped window leaves
            a = {}
            a["self"] = a
            garbage.append(a)
        del garbage, a
        self.assertEqual(c.check(), 0)            # due: the youngest generation
        self.assertEqual(set(threads), {threading.get_ident()})

    def test_the_full_collection_at_most_once_a_minute(self):
        from windhover.ui import collector
        class FakeGc:
            counts, collected = (0, 0, 0), []

            def get_count(self):
                return self.counts

            def get_threshold(self):
                return (700, 10, 10)

            def collect(self, gen):
                self.collected.append(gen)
        now, fake = [1000.0], FakeGc()
        c = collector.Collector(clock=lambda: now[0], gc_module=fake)
        self.assertIsNone(c.check())              # nothing due: nothing collected
        fake.counts = (701, 3, 0)
        self.assertEqual(c.check(), 0)
        fake.counts = (701, 11, 0)
        self.assertEqual(c.check(), 1)            # the oldest one due
        fake.counts = (701, 11, 11)
        self.assertEqual(c.check(), 1)            # a full one: not within the minute
        now[0] += collector.FULL_EVERY_S + 1
        self.assertEqual(c.check(), 2)
        self.assertEqual(c.check(), 1)            # and then not again for a minute
        self.assertEqual(fake.collected, [0, 1, 1, 2, 1])


class AppJobTests(UiTestCase):
    def test_the_app_owns_its_threads_and_quit_ends_them(self):
        import shiboken6
        from windhover.ui import collector
        app = self.make_app()
        self.assertTrue(collector.installed())
        self.assertFalse(gc.isenabled())
        gate = threading.Event()
        started = []
        app._pob_submit("compare", lambda: (started.append(1), gate.wait(10)),
                        lambda _r: None, lambda _e: None, key=1)
        app._pob_submit("compare", lambda: started.append(2), lambda _r: None,
                        lambda _e: None, key=2)
        job = app._pob_job
        self.assertIn(job, app._jobs)
        _wait_for(lambda: started, 2)
        gate.set()
        app.quit()
        self.app = None
        self.assertTrue(job.isFinished())
        flush_deletes(self.qt)
        self.assertFalse(shiboken6.isValid(job))
        self.assertEqual(started, [1])        # the waiting task never starts for a quit app
        self.assertEqual(app._jobs, [])
        self.assertTrue(gc.isenabled())       # the collector went with the app

    def test_after_a_test_nothing_of_its_app_is_left(self):
        """v0.62.3: each UI test's cleanup ends its apps (also one it left running), waits
        for their threads, hides its windows, carries out Qt's deletions and collects here,
        so no leftover waits for a later test's moment (tests/test_ui.py settle_qt)."""
        import weakref
        from windhover.ui import collector
        first = self.make_app()
        refs = [weakref.ref(first), weakref.ref(first.window)]
        first.show_build_compare("Item Class: Rings\nRarity: Rare\nX\nRuby Ring\n")
        app = self.make_app()                 # a second app; the first is never quit
        refs += [weakref.ref(app), weakref.ref(app.threads)]
        _wait_for(lambda a=first, b=app: not a._jobs and not b._jobs, 5)
        del first, app
        self._settle()                        # what every UI test's cleanup does
        import shiboken6
        names = ["first app", "its overlay", "second app", "its threads"]
        for r in refs[1::2]:                  # every Qt part deleted, the Qt way
            self.assertTrue(r() is None or not shiboken6.isValid(r()))
        if any(r() is not None for r in refs):
            # rarely a Qt connection still holds one for a moment (the comparison windows'
            # manager): it never outlives the next test's cleanup
            self._settle()
        self.assertEqual([n for n, r in zip(names, refs) if r() is not None], [])
        self.assertFalse(collector.installed())
        self.assertTrue(gc.isenabled())


if __name__ == "__main__":
    unittest.main()
