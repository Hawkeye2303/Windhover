# Contributing

Issues and pull requests are welcome: bug reports, ideas, fixes and new features alike.

## Build and test

The [README](README.md#building-from-source) explains how to run Windhover from source,
generate the game data, run the tests and build the installer. In short:

```
.venv\Scripts\python -m tests.run_all
```

On macOS: `.venv/bin/python -m tests.run_all`; tests of Windows' own calls are skipped there.

The tests never reach the network. Please run them before opening a pull request, and add
tests for what you change.

## The rules come first

Every change must keep to [docs/rules.md](docs/rules.md), the rules this project follows
from Grinding Gear Games' Terms of Use and third-party policy, among them:

- every input to the game comes from the player's own key press or click, and each hotkey
  does one fixed thing with at most one game action;
- no automation of any kind: nothing sent to the game from a timer, the log or the screen;
- the clipboard (and the screen, only for the Ritual and Runeshape prices) is read at most
  once per key press; no game memory, files or network traffic, ever;
- network requests only to the hosts the app names, with an honest User-Agent, obeying
  rate limits, and only when the player asks.

Many of them are enforced by tests. A change that would bend one won't be merged, however
useful it is.

## Not affiliated with GGG

This product isn't affiliated with or endorsed by Grinding Gear Games in any way. Please don't
add GGG's logos or branding, and don't include data extracted from the game client.
