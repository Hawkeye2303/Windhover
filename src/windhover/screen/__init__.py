"""The one exception to "the screen is never read" (CLAUDE.md section 1 "Screen", decided by
the user 2026-12-15; docs/remnant-ocr.md).

- capture.py: one picture of the Path of Exile 2 window's left part, only after a price-check
  press whose copy brought nothing (the clipboard wasn't read), only while PoE2 is in front,
  only with Settings → Hotkeys → "Read the Runeshape panel" (under the price key) on. The only module that
  touches the screen (tests/test_screen_capture.py checks).
- ocr.py: Windows' own text recognition (Windows.Media.Ocr through pywinrt) on that picture,
  on this PC. No network.

Nothing here runs on a timer, a log event or anything but that press; nothing read here ever
causes input to the game; the picture stays in memory (saved only with the debug setting
on, and then only the panel's part).
"""
