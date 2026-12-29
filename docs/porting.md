# Porting Windhover to another system

Windhover was written for Windows. This page is for people who bring it to macOS or Linux: what
works where, what is missing, where your code goes, and the rules every port keeps.

Ports are **experimental and supported by the community**. For Linux there is a download, the
[Flatpak](../packaging/flatpak/README.md); macOS runs from source for now. The maintainer
has a Windows PC only. A change for macOS or Linux is read and run against the tests, but only you
can try it in the game. Please say in each pull request what you tried, and on which system version.
How to send one: [CONTRIBUTING.md](../CONTRIBUTING.md).

## The rules come first

[rules.md](rules.md) holds on every system. In short:

- One key press by the player does at most one thing in the game: one item copy or one chat command.
- Keys are sent only while the game is in front, and never because of a timer, the log or the screen.
- The clipboard is read at most once per key press, the screen at most once per key press, never both.
- No game memory, no game files, no network traffic of the game, nothing hidden from anti-cheat. The
  one exception among the files is the game's log, `Client.txt`: it is read, never written.
- Keys and clicks the player makes for other programs are never stored or blocked.

The shared code keeps these rules, so your part doesn't have to decide any of it: it only answers
"which window is in front?" or does "send exactly these keys now". If your system can only do
something in a way that bends a rule (for example by watching every key), leave that part out and
say so. A missing part is fine. A bent rule isn't.

## You already have a port working?

Don't start over. Open a draft pull request with what you have and say what works, on which system. We
will sort out together how it fits the layer, and in which pieces it goes in.

## How the layer works

Everything that talks to the operating system is in one folder. Nothing outside it asks which system
it runs on, and a test makes sure of that.

```
src/windhover/system/
    __init__.py      picks the system, once
    parts.py         what each part must offer, in a few lines each
    missing.py       the stand-in for each part a system doesn't have
    windows/         one file per part
    macos/
    linux/           Linux' parts (X11)
```

The `PARTS` table in `windows/__init__.py`, `macos/__init__.py` and `linux/__init__.py` names the
parts that system has. The rest of the app asks for a part by its name, for example
`system.clipboard.read_text()`, and gets either your file or the stand-in. With a stand-in the
feature is off, and the app says "Not available on this system yet." instead of crashing. The app
starts and shows every page with no parts at all, so you can begin with one part and add the others
one by one.

To add a part:

1. Read its few lines in `parts.py`, and the Windows file as the example.
2. Write your file in your system's folder and add it to that folder's `PARTS`.
3. Add tests with the system's own calls faked, as `tests/test_macos_backend.py` does, so they run
   everywhere.
4. Run `python -m tests.run_all --known`. `tests/test_system_parts.py` compares every part of every
   system with `parts.py`.
5. Keep the page "What this tool reads" true: your system's `desktop` part has the words
   (`DIFFERENCES`).

Please use Python's standard library (`ctypes`) for system calls, as the Windows and macOS parts do.
If a part really needs a new package, open an issue first: "New issue" has a form for ports.

The part `keys` can grow in steps. `missing.NoKeys` is a complete stand-in you can start from: with
only `foreground_window` and `find_window` the app already knows whether the game is open and in
front. An action your system can't do safely goes into the backend's `not_offered`, with the reason:
its key is then left to the game, and Settings and the first setup show the reason. Where a chat command
can't be typed safely but there is a safe way of its own, the backend has a `send_command`, and
`action_notes` tells the player what is different.

## What works where

- **Works**: someone used it in the game.
- **Untested**: the code is there, but nobody has confirmed it.
- **Shared**: ordinary Python and Qt code, the same on every system. It should work; please check.
- **Missing**: off for now.
- **Not needed**: this system does without it.

| Part | What it does | Windows | macOS | Linux (X11) | Work on Linux |
|---|---|---|---|---|---|
| `keys`: game window | Is the game open, and is it in front? | Works | Works | Works | Easy: `_NET_ACTIVE_WINDOW` and the window's class |
| `keys`: hotkeys | A few keys, only while the game is in front | Works | Works, but not loot mode's key | Works; loot mode's key: untested | Medium: `XGrabKey` |
| `keys`: sending | One item copy or one chat command | Works | Works | Works for the item copy; `/hideout` is pasted: untested | Hard: see "Open points" |
| `keys`: any press | Closes the prices drawn over the game | Works | Missing | Works | Medium: XInput2, only while prices show |
| `keyboard_helper` | Keeps our keys from the game where registering them doesn't | Works | Not needed | Not needed | None if `XGrabKey` is enough |
| `clipboard` | One read after a copy, one write on a click | Works | Works | Works | Medium: X11 has no change counter |
| `game_windows` | Our windows stay over the game and leave it the keyboard; replacement fonts | Works | Works | Works | Medium: differs between window managers |
| `mouse` | A click outside closes the small windows | Works | Untested | Works | Medium: XInput2 |
| `picture` | One picture of the game per key press, for Ritual and Runeshape prices | Works | Missing | Works for the Ritual prices | Medium: `XGetImage` |
| `text_recognition` | Reads the Runeshape rewards in that picture | Works | Missing | Missing | Hard: Linux has none built in |
| `game_log` | Finds `Client.txt` | Works | Works | Works | Easy: the Steam folders |
| `login` | Starts Windhover at login, only when ticked | Works | Untested | Untested | Easy: a file in `~/.config/autostart` |
| `discord` | Talks to the Discord app on the same PC | Works | Missing | Missing | Easy: a local socket |
| `browser_install` | Tells the browsers where the extension's helper is | Works | Missing | Missing | Easy: a file per browser |
| `browser_host` | The running helper: finds the app, ends for an update | Works | Missing | Missing | Medium |
| `processes` | Our helper processes end with the app and run at low priority | Works | Missing | Works | Easy; needed for Path of Building |
| `path_of_building` | Finds Path of Building and opens its Lua library | Works | Missing | Works | Hard: it ships a Windows library |
| `one_copy` | Tells an installer that Windhover runs | Works | Not needed | Not needed | None: the Flatpak installs without it |
| `updates` | Starts the installer of a new version | Works | Missing | Missing | Hard: the Flatpak is installed by hand |
| `folders` | Where an installed copy keeps its data | Works | Not needed from source | Works | Easy, with a package: the [Flatpak](../packaging/flatpak/README.md) |
| `desktop` | Names, tray icon, key names, the words on "What this tool reads" | Works | Works, two answers missing | Works, two answers missing | Easy, and a good first one |

These are shared and have no part: only one copy runs at a time, the check for a new version (without
an installer it opens the release's page), settings, history, price searches, the regex builders and
the themes.

Notes on the table:

- **The macOS states are from plgagnon**, who wrote that port and used it in the game on macOS 27.3.
  His files were moved into this folder afterwards and have not run on a Mac since. The first thing
  to do there is to try it once.
- **plgagnon, please check the macOS column.** "Works" there rests on your word: is each one right, and
  can you settle the two that say "Untested"?
- The two missing answers in macOS' `desktop`: whether the menu bar is light, and whether a window's
  edge is being dragged.
- Ritual prices need only `picture`. Runeshape prices need `picture` and `text_recognition`.
- **The price key with no item under the mouse:** with a `picture` part, one picture is taken for the
  Ritual and Runeshape prices. Without one, the app says "No item under the mouse." and that these
  prices aren't available on this system yet. On macOS it adds
  where to look when the permission covers chosen apps only. When the permission is missing, it says
  so and where to give it.
- Linux on Wayland isn't in the table. There a program can't freely register global keys, send keys
  or place its windows, so it needs its own discussion. X11 comes first. In a Wayland session the hotkeys are off, and the
  app says so.

## Linux, in small pull requests

Each step is useful by itself and can be merged by itself.

1. **`desktop` and `game_log`.** The names, and `Client.txt` in Steam's usual folders, the Flatpak
   one included. Maps, time and deaths are tracked from here on.
2. **`keys`: the game window.** Is the game open, is it in front?
3. **`game_windows`.** The overlay stays on top and leaves the keyboard to the game. Fonts too.
4. **`clipboard`.** First the write (the regex wheel's click), then the one read after a copy.
5. **`keys`: hotkeys.** The ones that send nothing to the game: overlay, regex wheel, exchange.
6. **`keys`: sending.** The item copy, and with it price checks. Then `/hideout`: open point 7.
7. **`mouse`.** A click outside closes the small windows.
8. **`login` and `discord`.** Two short ones, in any order.
9. **`picture`** and "any press closes the prices". This gives the Ritual prices.
10. **The rest:** text recognition, the extension's helper, Path of Building, a package. Please open
    an issue before you start one of these.

## macOS, in small pull requests

1. **Try the moved files once** and report what works. Then the open points 1 to 4 below.
2. **`discord` and `processes`.** Short ones.
3. **`browser_install` and `browser_host`.** A start script, and the browsers' folders for helpers.
4. **Loot mode's key.** It is the game's own Ctrl+Alt+C, so the game must still get it.
5. **`picture`**, which needs the Screen Recording permission, and "any press closes the prices".
   This gives the Ritual prices.
6. **`text_recognition`** with macOS' own Vision framework. This gives the Runeshape prices.
7. **`path_of_building`**, and an app bundle with its own permissions.

## Open points

macOS. Nothing was changed here, because only someone with a Mac can test it:

1. **Keys go to the app in front, not always to the game's process.** Sending `/hideout` takes about
   140 ms, and the game is checked before the first key only. If the player switches apps in between
   and the permission covers all apps, the rest could be typed elsewhere. Can the keys always go to
   the game's process, as they already do with the permission for chosen apps?
2. **The game's process is looked up a moment after the check** that the game is in front. Both should
   come from the same answer.
3. **`_setPreventsActivation:` is a private Apple call.** The code asks first whether it exists. Is it
   needed, and is there a public way?
4. **The Yule theme's snow** over the main window may float above other apps.
5. **Start at login:** does macOS then want the permission for Python itself instead of the terminal?
6. **App Nap** is off the whole time. Would it be enough while the game is open?

Linux:

7. **Sending keys:** `XTEST` sends to whichever window has the keyboard, so that is checked right
   before; the game under Proton ignores `XSendEvent`. **`/hideout` is pasted, and nobody has tried it in
   the game yet** (`system/linux/paste.py`). Typed letters arrive as key presses, so if the chat didn't
   open, one press could do several things in the game; typed text is never sent. The steps: `/hideout`
   on the clipboard; wait until Wine has asked for its formats; Enter and Ctrl+V; wait until the same Wine
   window asks for the text; the last Enter; empty the clipboard. If a step doesn't come in time, or the
   keyboard or the clipboard is lost, nothing more is sent. How Wine asks was read in its source
   (`dlls/winex11.drv/clipboard.c`, Proton 9 and 10): one hidden window for each Wine asks for the formats as
   soon as the clipboard changes, and for the text only when a program in it reads the clipboard. What
   follows from that:
   - Another Windows program in the game's own Wine that reads the clipboard in that moment can't be
     told from the game.
   - While a second Wine runs, `/hideout` does nothing, or stays in the chat unsent.
   - A press clears what the player had copied.

   `WINDHOVER_DEBUG=1` writes in the terminal why a press ended early.
8. **Clipboard:** how to tell that the copy has arrived without reading the content first, and without
   listening to the clipboard the rest of the time. A hint: the XFixes extension can report that the
   clipboard has a new owner, without its content being read. Listen only while waiting for the one
   copy after a key press, and stop as soon as it came or the wait is over.
9. **Steam Deck:** its game mode shows windows in its own way. Is an overlay possible there?
10. **Text recognition:** which package, and how large is it?

Both:

11. **The tests aren't all green yet** on macOS and Linux. The pull request checks run there, and may
    fail for now. Fixing or skipping such a test, with the reason, is a good first pull request.
12. **The Enabled/Disabled button** in Settings → Hotkeys gets 1 pixel wider on macOS when it is
    switched (`OnOffPill` in `ui/kit.py`), so a test about it fails there. It should always be as wide
    as its longer text.

## Not affiliated with GGG

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.
