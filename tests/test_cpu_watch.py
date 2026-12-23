"""v0.46.11 (review C-4): the CPU spin safety log. The decision, the report, the one-time
write and the 5 s floor; the 30 s real-time run is in the report of 2026-12-09."""
import tempfile
import threading
import time
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import cpu_watch
from windhover.cpu_watch import BusyCheck, CpuWatch


class BusyCheckTests(unittest.TestCase):
    def run_shares(self, shares, step=5.0):
        check = BusyCheck(0.0, 0.0)
        cpu = now = 0.0
        fired = []
        for share in shares:
            cpu += share * step
            now += step
            fired.append(check.step(cpu, now))
        return fired

    def test_fires_once_after_thirty_seconds_above_half_a_core(self):
        fired = self.run_shares([0.9] * 10)
        self.assertEqual(fired.index(True), 5)             # 6 intervals of 5 s = 30 s
        self.assertEqual(fired.count(True), 1)             # once per run

    def test_a_dip_starts_the_count_again(self):
        self.assertNotIn(True, self.run_shares([0.9] * 5 + [0.2] + [0.9] * 5))
        self.assertNotIn(True, self.run_shares([0.5] * 20))          # 50 % is not above
        self.assertNotIn(True, self.run_shares([0.05] * 100))        # idle


class ReportTests(unittest.TestCase):
    def test_the_report_names_the_busy_thread_and_where_it_is(self):
        stop = threading.Event()

        def spin_here():
            while not stop.is_set():
                sum(range(1000))
        worker = threading.Thread(target=spin_here, name="busy-test-thread", daemon=True)
        worker.start()
        try:
            time.sleep(0.2)
            text = cpu_watch.busy_report(samples=2, pause=0.05)
        finally:
            stop.set()
            worker.join(2)
        self.assertIn("busy-test-thread:", text)
        self.assertIn("in spin_here", text)
        self.assertIn("Stacks, sample 2 of 2", text)

    def test_written_once_to_the_error_log_and_never_faster_than_5_s(self):
        with tempfile.TemporaryDirectory() as d:
            watch = CpuWatch(Path(d), interval=0.1, report=lambda: "the report")
            self.assertEqual(watch.interval, 5.0)
            path = watch.write()
            text = path.read_text(encoding="utf-8")
            self.assertEqual(path.name, "error.log")
            self.assertIn("CPU above 50% of one core for 30 s", text)
            self.assertIn("the report", text)

    def test_the_entry_says_what_the_main_window_showed(self):
        with tempfile.TemporaryDirectory() as d:
            watch = CpuWatch(Path(d), report=lambda: "the report", clock=lambda: 103.2,
                             shown=lambda: (100.0, "Main window: page Runs"))
            text = watch.write().read_text(encoding="utf-8")
            self.assertIn("Main window: page Runs (noted 3 s before)\nthe report", text)
        for shown in (None, lambda: None):   # not told, or before the first tick
            with tempfile.TemporaryDirectory() as d:
                watch = CpuWatch(Path(d), report=lambda: "the report", shown=shown)
                self.assertNotIn("Main window", watch.write().read_text(encoding="utf-8"))

    def test_the_thread_starts_and_stops(self):
        with tempfile.TemporaryDirectory() as d:
            watch = CpuWatch(Path(d))
            watch.start()
            self.assertTrue(watch._thread.is_alive() and watch._thread.daemon)
            watch.stop()
            self.assertFalse(watch._thread.is_alive())
            self.assertIsNone(watch.written)


if __name__ == "__main__":
    unittest.main()
