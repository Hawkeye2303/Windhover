"""The browser extension's connector (v0.74.0, the maintainer's prompt of 2026-12-10; research
docs/research/trade-extension.md, audit docs/tos-audit-trade-extension.md).

The extension (extension/ in the repository) reads the trade-site listings the user's own
browser loaded and passes them, through Chrome's native messaging, to a small host program
Chrome starts (host.py), which forwards them to the running app over its local pipe
(local_pipe.py). No network port, no request to any site.

- messages.py: the one strict format; the host and the app drop anything else.
- pipe.py: how the host's messages travel over the pipe.
- host.py: the native messaging host (stdlib only, no Qt).
- install.py: Install / Remove for the current user (two HKCU registry keys, Chrome's and
  Edge's, and the host's two files in userdata/browser_host).
- inbox.py: which search a message belongs to (the one "Open this search on the trade
  site" opened, or another), in memory only.
"""
