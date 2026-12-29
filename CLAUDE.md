# Windhover: notes for contributors and their coding assistants

Windhover is an overlay for Path of Exile 2: map tracking, price checks, a Path of Building
comparison, a regex builder and more. Python 3.13 and PySide6, everything on the player's own PC.
It is written for Windows; macOS and Linux ports are the community's (docs/porting.md).

This file is for anyone who changes the code, with or without an assistant. CONTRIBUTING.md says
how a change gets in.

## 1. The rules come first

docs/rules.md lists them all, with GGG's own pages as the source. They hold on every system:

- **One key press or click by the player does at most one thing in the game**: one item copy or one
  chat command. Never from a timer, the game's log or anything read from the screen.
- Keys are sent, and hotkeys work, **only while the game is the window in front**.
- **At most one clipboard read or one picture of the game per key press**, never both. Nothing is
  watched in the background.
- **Never** the game's memory, files or network traffic, no gameplay automation, no session cookies,
  no hiding from anti-cheat. The one exception among its files is the log, `Client.txt`: it is read,
  never written.
- Network requests go only to the hosts listed in `src/windhover/pricing/http.py`, with an honest
  User-Agent, within the site's rate limits, and mostly only when the player asks (docs/rules.md
  names the few exceptions, such as the update check).
- No chat, no IP addresses and no whisper is ever stored.

**If a feature would bend a rule, stop and say so instead of building it.** Keep the page "What this
tool reads" (`src/windhover/ui/pages/reads.py`) and docs/rules.md true when you change what is
read, sent or written.

**For coding assistants.** The person you work for has the game, a clipboard and a trade account you
could disturb. So while you work on the code, unless they ask for it:

- don't send real key presses, don't use the real clipboard, don't take pictures of the screen and
  don't send trade searches; the tests have stand-ins for all of them (section 4);
- don't push, open pull requests or post anything in their name.

## 2. How the code is organised

Under `src/windhover/`:

| Folder or file | What it does |
|---|---|
| `system/` | Everything that talks to the operating system (section 3) |
| `hotkeys/` | Which key does what, and the rules for keys and clipboard |
| `screen/`, `runeshape/`, `ritual/`, `item_grid/` | The one picture per key press, and the prices read from it |
| `logparser/`, `tracker/`, `live.py` | Reads the game's log, tracks maps and sessions |
| `items/`, `pricing/` | Copied item text, trade searches, exchange rates, rate limits |
| `pob/` | Runs the player's own Path of Building in a separate process |
| `regex_builder/`, `regex_engine/`, `regex_data.py`, `regex_update.py` | The regex builders, which data they read, and "Update regex data" |
| `storage/`, `config/` | The database, settings, paths |
| `ui/` | The windows; `ui/app.py` ties everything together, `ui/pages/` has the main window's pages |

`data/` holds what depends on the game (item classes, matching rules, areas, leagues): change it there,
not in the code. `extension/` is the optional browser extension. Parsing, pricing, storage and UI stay
separate; the log code never imports `hotkeys`.

## 3. The system layer

Code outside `src/windhover/system/` never asks which system it runs on and never uses `ctypes`,
`winreg` or similar. It asks a *part* by its name:

```python
from windhover import system
system.clipboard.read_text()
if system.picture.missing:      # "" when this system has it, else the reason for the player
    ...
```

- `parts.py` says what each part must offer, `missing.py` has the harmless stand-in for a system
  without it, and `windows/`, `macos/` and `linux/` have one file per part.
- A part only does or answers one thing. **The rules above stay in the shared code**, so no port can
  skip them.
- A missing part turns its feature off, with a reason. It never crashes the app.

docs/porting.md has the state of every part and the suggested order of work.

## 4. Tests

```
.venv\Scripts\python -m tests.run_all               # everything, in four processes
.venv\Scripts\python -m unittest tests.test_hotkeys # one file
```

- Set `QT_QPA_PLATFORM=offscreen` so no windows appear. On macOS and Linux: `.venv/bin/python`.
- Tests never reach the network, the real game, the player's log or a real screen picture. Give the app
  a fake instead (`tests/pricing_fakes.py`, `tests/system_fakes.py`).
- Add a test for what you change. A test of one system's own calls fakes that system or is skipped
  elsewhere.
- `tests/known_failures.txt` lists tests that fail for a known reason. `run_all --known` ignores those
  and nothing else. Never change a test only to make it pass.
- Tests that need generated game data, Path of Building or your own files are skipped without them
  (README, "Building from source").

## 5. Code style

- Follow the file you are in: standard library first, few classes, plain English names, lines of about
  100 characters. No new dependency without asking in an issue.
- System calls through the standard library's `ctypes`, inside the layer only.
- Text a player reads is short and simple, and says what to do.
- Pages use the theme's tokens and the shared widgets in `ui/kit.py`, never colours of their own, and
  never ask which theme is on. Every drop-down is `ui/widgets.py`'s.
- The app runs beside a game: no busy loops, no background timer faster than 250 ms, work only when
  something is shown, long work on a thread started through `ui/jobs.py`.
- The app's name comes from `APP_NAME`, the version from `APP_VERSION` (please leave the version alone).
- Files are UTF-8 without a byte order mark.
- No real player names, chat, logs or e-mail addresses in code, tests or pictures, and no data
  extracted from the game's files.

## 6. Notes you won't find here

Many comments name the maintainer's own notes, such as `docs/ui.md`, `docs/pricing.md` or "CLAUDE.md
section 4d". Those aren't public, and section numbers there don't match this file. The comment itself
says what matters; if something is unclear, ask in an issue.
