"""The real helper (regex_builder/worker.py) for tests/test_regex_update.py, whose made-up export is
far smaller than the game's: only the least number of mods is taken off.

    python tests/regex_build_worker.py [--hang] --raw <folder> --out <folder> --parent <pid> …

--hang: it says it has begun, then works for ever (a cancel, the app ending)."""
import json
import sys
import time

from windhover.regex_builder import generator, worker

real = generator.load_config
generator.load_config = lambda: {k: v for k, v in real().items() if k != "least"}

if __name__ == "__main__":
    if "--hang" in sys.argv:
        real_build = worker.make_data.build

        def build(*_args, progress, **_kw):
            progress(1, 4)
            while True:
                time.sleep(0.05)
        worker.make_data.build = build
        sys.argv.remove("--hang")
    worker.main(sys.argv[1:])
