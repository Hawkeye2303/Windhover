#!/bin/sh
export PYTHONPATH=/app/share/windhover/src QT_QPA_PLATFORM=xcb
# Every start has a /tmp of its own; this folder is shared, so a second start finds the first.
export TMPDIR="$XDG_RUNTIME_DIR/app/$FLATPAK_ID"
# The browser extension's helper, started by the browser: it only passes listings on to a running copy.
if [ "$1" = --browser-host ]; then
  shift
  exec python3 -m windhover.browser.host "$@"
fi
# The one-copy lock names a process number, and every start counts those anew: after a crash the old
# number may be somebody's again. A running copy also holds the file itself locked, so one that
# isn't is left over.
lock=$(python3 -c "from windhover.config.paths import USERDATA_DIR; print(USERDATA_DIR / 'app.lock')")
[ -n "$lock" ] && [ -f "$lock" ] && flock -n "$lock" rm -f "$lock"
exec python3 -m windhover "$@"
