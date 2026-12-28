# Contributing

Issues and pull requests are welcome: bug reports, ideas, fixes, new features, and ports to macOS and
Linux.

## The rules come first

Every change must keep to [docs/rules.md](docs/rules.md), the rules this project follows
from Grinding Gear Games' Terms of Use and third-party policy, among them:

- every input to the game comes from the player's own key press or click, and each hotkey
  does one fixed thing with at most one game action;
- no automation of any kind: nothing sent to the game from a timer, the log or the screen;
- the clipboard (and the screen, only for the Ritual and Runeshape prices) is read at most
  once per key press; no game memory, files or network traffic, ever (the one exception is
  the game's log, `Client.txt`, which is read, never written);
- network requests only to the hosts the app names, with an honest User-Agent, obeying
  rate limits, and only when the player asks.

Many of them are enforced by tests. A change that would bend one won't be merged, however
useful it is.

## How to send a change

1. Fork the repository and make a branch.
2. Keep the pull request small: one fix, one feature or one part of a port. Small ones are read and
   merged much sooner. For something big, please open an issue first.
3. Drafts are welcome. Open one early if you want an opinion on the way.
4. Say what you changed, what you tried in the game, and on which system.
5. No personal data: no real player names, chat, logs, e-mail addresses or build codes in code,
   tests, pictures or texts. Your commits show the name and e-mail address set in your git; GitHub can
   give you a private address (Settings → Emails).

[CLAUDE.md](CLAUDE.md) says how the code is organised, how it is tested and which style it follows. It
is written for people and for coding assistants alike.

## What happens to it

- The maintainer keeps a working copy apart from this repository, and each update here comes from it.
  An accepted change goes through that copy, with your name kept as its author. So your code can look a
  little different here afterwards.
- Checks run on Windows, Linux and macOS for each pull request. For now the Linux and macOS ones may
  fail; the Windows one should pass.
- Only the maintainer publishes releases. Please leave the version number alone.

## Ports to macOS and Linux

They are experimental, run from source for now, and are supported by the community: the maintainer has
a Windows PC only and can't try them. [docs/porting.md](docs/porting.md) shows what works where, how a
part is added, and in which order small pull requests help most.

## Build and test

The [README](README.md#building-from-source) explains how to run Windhover from source,
generate the game data, run the tests and build the installer. In short:

```
.venv\Scripts\python -m tests.run_all
```

On macOS: `.venv/bin/python -m tests.run_all`; tests of Windows' own calls are skipped there.

The tests never reach the network. Please run them before opening a pull request, and add
tests for what you change. A few tests fail for a known reason (`tests/known_failures.txt`); with
`--known` at the end of the command only new failures count.

## Not affiliated with GGG

This product isn't affiliated with or endorsed by Grinding Gear Games in any way. Please don't
add GGG's logos or branding, and don't include data extracted from the game client.
