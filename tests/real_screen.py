"""Runs a test on a 1920 x 1080 screen with Windows' own fonts: `@on_a_normal_screen`.

Qt's offscreen screen is 800 x 800 and has no fonts (boxes for letters), so a test that places
windows, or looks at drawn text, runs itself again in a process with a normal one."""

from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FONTS = Path("C:/Windows/Fonts")
INSIDE = "WINDHOVER_TEST_NORMAL_SCREEN"


def on_a_normal_screen(test):
    @functools.wraps(test)
    def run(self):
        if os.environ.get(INSIDE):
            return test(self)
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / "src")]))
            env[INSIDE] = "1"
            if FONTS.is_dir():
                env["QT_QPA_FONTDIR"] = FONTS.as_posix()
            cls = type(self)
            done = subprocess.run(
                [sys.executable, "-m", "unittest",
                 f"{cls.__module__}.{cls.__qualname__}.{test.__name__}"],
                capture_output=True, text=True, env=env, timeout=300, cwd=d)
        self.assertEqual(done.returncode, 0, done.stderr[-3000:])
        self.assertIn("Ran 1 test", done.stderr)
        self.assertNotIn("skipped", done.stderr)
    return run
