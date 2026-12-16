"""v0.62.2: userdata/crash.log through faulthandler (crashlog.py). A crash is simulated with
faulthandler's own dump into the same file (a real access violation would also leave an
entry in Windows' event log)."""
import faulthandler
import sys
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import crashlog, errorlog


class CrashLogTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        was = faulthandler.is_enabled()   # PYTHONFAULTHANDLER=1 runs keep theirs afterwards

        def restore():
            crashlog.stop()
            if was:
                faulthandler.enable(file=sys.__stderr__, all_threads=True)
        self.addCleanup(restore)

    def text(self):
        return crashlog.log_path(self.dir).read_text(encoding="utf-8")

    def test_a_normal_end_leaves_nothing(self):
        path = crashlog.log_path(self.dir)
        path.write_text("2026-12-01 10:00:00 Earlier crash\n", encoding="utf-8")
        self.assertEqual(crashlog.start(self.dir, "Name", "9.9.9"), path)
        self.assertTrue(faulthandler.is_enabled())
        lines = self.text().splitlines()
        self.assertEqual(lines[0], "2026-12-01 10:00:00 Earlier crash")   # appended
        self.assertRegex(lines[1], r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d Name 9\.9\.9 started")
        crashlog.stop()
        self.assertFalse(faulthandler.is_enabled())
        self.assertEqual(self.text(), "2026-12-01 10:00:00 Earlier crash\n")

    def test_a_crash_keeps_its_stacks_with_date_and_version_and_no_values(self):
        secret = "Rarity: Rare SECRET ITEM TEXT"   # a local value: never written

        def deep_in_the_app(text):
            faulthandler.dump_traceback(file=crashlog._file, all_threads=True)
            return text
        crashlog.start(self.dir, "Name", "9.9.9")
        deep_in_the_app(secret)
        crashlog.stop()
        text = self.text()
        self.assertIn("Name 9.9.9 started", text)
        self.assertIn("deep_in_the_app", text)             # where it was
        self.assertIn("test_crashlog.py", text)
        self.assertNotIn("SECRET", text)                   # never a value
        crashlog.start(self.dir, "Name", "9.9.10")        # the next run appends
        crashlog.stop()
        self.assertEqual(self.text(), text)

    def test_trimmed_and_never_fatal(self):
        path = crashlog.log_path(self.dir)
        path.write_bytes(b"old line\n" * 40_000)          # 360 KB
        crashlog.start(self.dir, "Name", "1")
        crashlog.stop()
        self.assertLessEqual(path.stat().st_size, crashlog.MAX_BYTES // 2 + 10)
        blocked = self.dir / "file"
        blocked.write_text("x", encoding="utf-8")         # a file where the folder should be
        self.assertIsNone(crashlog.start(blocked, "Name", "1"))
        crashlog.stop()                                   # nothing to stop: no error

    def test_started_only_by_main(self):
        """Like error.log's start: only main() turns it on, never a test or an import."""
        src = (Path(__file__).resolve().parents[1] / "src" / "windhover")
        callers = [p.relative_to(src).as_posix() for p in src.rglob("*.py")
                   if "crashlog.start(" in p.read_text(encoding="utf-8")]
        self.assertEqual(callers, ["ui/app.py"])
        app = (src / "ui" / "app.py").read_text(encoding="utf-8")
        main = app[app.index("def main()"):]
        self.assertIn("crashlog.start(", main)
        self.assertIn("crashlog.stop()", main)
        self.assertEqual(errorlog.MAX_BYTES, crashlog.MAX_BYTES)


if __name__ == "__main__":
    unittest.main()
