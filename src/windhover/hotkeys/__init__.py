"""Global hotkeys, game-window focus check and (later) clipboard access.

Rules (CLAUDE.md section 1): every game input comes from a manual key press,
one fixed function and at most one game action per hotkey, clipboard read
at most once per key press, hotkeys active only while PoE2 is focused.

Modules: win32 (the only Windows API calls), macos (the same for macOS), game_window (is PoE2 in front?),
chat (one chat command as key events), manager (registration and the fixed
actions), qt_bridge (Qt event loop glue). Log handling must never import this package.
"""
