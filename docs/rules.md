# Rules the code keeps to

Windhover is a third-party tool for Path of Exile 2. Grinding Gear Games' Terms of Use and
their policy for third-party tools describe what such a tool may do. As with every
third-party tool, GGG doesn't officially endorse it. The rules below are what this code
follows, and many of them are
enforced by tests (`tests/test_hotkeys.py`, `tests/test_pricing_rules.py`,
`tests/test_browser_extension.py`, `tests/test_no_network.py` and others). A change that
would bend one of them is not made.

They hold on every system Windhover runs on. The code that talks to Windows, macOS or Linux is in one
folder (`src/windhover/system/`); the rules are kept by the shared code outside it, so a port can't
skip them ([porting.md](porting.md)).

Sources, worth re-reading before any change that touches input, the clipboard, the screen or
a network API (GGG rewords them from time to time):

- Third-party policy: https://www.pathofexile.com/developer/docs (API Policies / Third-Party
  Requirements)
- Terms of Use, section 7 "Restrictions":
  https://www.pathofexile.com/legal/terms-of-use-and-privacy-policy

## Input to the game

- Every input sent to the game is triggered by a **manual key press or click by the
  player**. Never by a timer, never by a change in the game's log or any other file, never by
  anything read from the screen.
- Each hotkey has **one fixed function** and performs **at most one game action**: one item
  copy, or one chat command such as `/hideout`. No cycling between actions, no sequences.
- Example of what is never done: "the log says the map is finished, so send `/hideout`".
- Hotkeys are active **only while the Path of Exile 2 window is in front**, and an action runs
  only if the game is still in front when the key is pressed.
- A chat command is one `SendInput` call (Enter, the text, Enter), only a single-line
  printable `/command`. An item copy is one Ctrl+Alt+C.
- **On Linux** the letters of a chat command would arrive as real key presses, so `/hideout` is
  **pasted** there, and nothing is ever typed (`src/windhover/system/linux/paste.py`). One press puts
  `/hideout` on the clipboard and waits until Wine has looked at it, then sends Enter and Ctrl+V,
  and the last Enter only if the game's Wine then asked for that text. Before each of these keys the
  game's window must have the keyboard and the clipboard must still be the tool's. If any
  of that fails, no more keys are sent. It is still one chat command per press, never tried twice, and
  the only thing the tool ever pastes.
- The optional keyboard hook (a helper process, installed only while the game is in front)
  reacts to and swallows only this tool's own key combinations. Every other key passes
  through at once and untouched; no key is stored, logged or sent anywhere. The tool's own
  injected keys never trigger its hotkeys.
- **On macOS** the same rules hold with macOS' own calls (`src/windhover/system/macos/keys.py`): a
  command or a copy is one run of `CGEventPost` events (`CGEventPostToPid`, to the game's process
  alone, when the player allowed only chosen apps), sent only from a hotkey press and only with
  the permission the player gave. There is no keyboard hook and no event tap:
  the hotkeys are registered with macOS (`RegisterEventHotKey`), only while the game is in
  front, and no other key is ever seen. The game is recognised by its bundle id.

## Reading data

- **The game's log (`Client.txt`)** may be read and watched, but **only to update this tool's
  own display and data**. It is the only file of the game that is ever opened, and it is never
  written to or changed. A log event never causes input to be sent to the game. Chat lines
  and server addresses are dropped and never stored. Other players' names aren't stored
  either, with one exception: the names in level-up lines (a party member's too), with their
  class and levels, for Settings → Tracking → Manage characters' "Seen in your log". They stay
  on this PC; "Not me" deletes a name's entry, and none of it goes into the trade log or
  diagnostics.
- **Clipboard: read at most once per manual key press**, right after the copy that key press
  made. No background clipboard monitoring, ever. The clipboard is written only on a click
  (a regex's Copy button, the regex wheel, the extension's Copy for PoB); the tool never pastes or types.
  **The one exception:** on Linux a press of the hideout key writes `/hideout` there and pastes it (see
  "Input to the game"), then empties the clipboard if it is still the tool's. **That clears what the
  player had copied**, which is neither read nor put back. During those moments the tool sees which
  programs ask for the text it put there, nothing else.
- **Screen: never captured, with one exception:** the prices of Runeshape rewards and of the
  items in Ritual's Favours window. Both are on in a new install, whose setup says so with
  both tick boxes; an update never turns them on. A press of the price key whose item copy
  brought nothing (so the clipboard was not read) takes **one** picture of the left part of
  the Path of Exile 2 window, only while the game is in front. It is looked at for:
  - the Ritual window: the items in its grid are recognised on this PC by comparing them with
    small fingerprints, and prices are shown over them. An item the tool isn't sure of shows
    a question mark;
  - the Runeshape panel: its text is read on this PC with Windows' own OCR, and prices are
    shown beside the Runeshape Combinations rows. Besides its text, the brightness and tint of
    the panel's paper in that same picture is checked, so a single reward isn't confused with
    an item's name on the ground.

  Never on a timer, a log event, a window change or anything but that press; never a second
  picture for the same press; never another window or the desktop. The picture stays in memory,
  is dropped after the read and is never sent anywhere. The one exception to "dropped" is
  **Save panel pictures**, a troubleshooting setting that is off by default: while it is on,
  the panel's or the grid's part of the picture is saved on the PC, only the last 20. Nothing
  read ever causes input to the game. GGG's overlay rule: "Reading from the screen or
  clipboard may only be performed once per manual key press." No other screenshots, OCR or
  pixel reading anywhere (`tests/test_screen_capture.py`).
- **Key and mouse presses while the Runeshape or Ritual prices show:** a new press of a key
  or mouse button closes them (Shift, Ctrl, Alt or the Windows key alone and this tool's own shortcuts
  don't). For that, Windows sends the app a copy of the keyboard and mouse input (raw input,
  not a hook), only while the prices are shown. Mouse movement is thrown away at once, and
  keys are only used to tell a new press from a key that is already held. Which key it was is
  never shown, stored or logged. Every press reaches the game as always, and nothing seen
  causes any input.
- **Clicks outside a small window (macOS):** while one is open, macOS reports left presses in
  other apps (`NSEvent`'s global monitor, `src/windhover/system/macos/mouse.py`), only to close it.
- The player can see what is read and why: the in-app page "What this tool reads"
  (`src/windhover/ui/pages/reads.py`) lists everything the tool reads, sends and writes.

## Never, under any circumstances

- Read or write game memory, inject into or hook the game process, modify the client or its
  files.
- Read, sniff or proxy the game's network traffic, or connect to game servers.
- Unpack, decompile or extract data from game files. Game data comes from official APIs or
  established community sources.
- Automate gameplay of any kind.
- Hide or disguise the tool from anti-cheat. It runs openly under its real name.
- Ask for, read, store or send a `POESESSID` or any other website session cookie.
- Scrape pathofexile.com's HTML pages.

## Network

Each kind of request has its own list of allowed hosts in `src/windhover/pricing/http.py`,
and each list is used only by the code that needs it (tests check this).

- **GGG** (`www.pathofexile.com`, `web.poecdn.com`): the trade site's search and GGG's
  Currency Exchange data, only on the player's key press or click. Like other price-check
  tools, the app uses the trade site's own search, the one the site's pages use (it isn't
  part of GGG's documented API).
  - Every request carries an honest User-Agent: the tool's name, version and a contact. The
    tool never pretends to be a browser. The contact set in Settings goes to GGG only; the
    community wiki, RePoE-fork, poe.ninja and GitHub get the project's page instead.
  - `X-Rate-Limit-*` and `Retry-After` are parsed and obeyed on every answer. When limited,
    the player sees "rate limited, retry in Xs"; nothing is retried aggressively.
  - **No background polling, no automatic re-checks, no live-search monitoring.** The one
    follow-up request is the next 10 listings of the same search, only when the player
    clicks "Load 10 more" at the end of the list. Results are cached briefly, so checking
    the same item again doesn't query again.
  - The app stays one request under each of the site's own published limits, and counts
    other tools' requests on the same connection when the site's answers show them. With
    Trade pacing: Careful (Settings) it also sends at most 30 trade requests in any 10
    minutes and spaces searches out from 25.
  - An official OAuth client, if one is ever needed for account data, is a public client
    with no secret embedded in the code or the program.
- **Community item names** (`www.poe2wiki.net`, `repoe-fork.github.io`): only from the
  "Update item names" button, or as the second part of "Update everything". One request
  every 2 s, no cookies, no retries. The wiki's anti-bot challenge is never worked around: if its API answers with it, the wiki is skipped.
- **Game data for a source build** (`repoe-fork.github.io`, `web.poecdn.com`,
  `www.poe2wiki.net`): only from `tools/generate_game_data.py`, run by hand, after it lists
  the hosts and asks; the same pace and honest User-Agent, with the builder's own contact.
- **Item pictures** (`repoe-fork.github.io`): only from the Build page's "Load pictures"
  button, and for the list of an unidentified unique's possible uniques while it is shown,
  one at a time with at least 0.3 s between two, stopped by a 429 or 503 answer.
- **Update item data** (for the Ritual window; its own button, or the last part of "Update
  everything"): the trade site's list of exchange items (`www.pathofexile.com`), RePoE-fork's
  list of uniques, then the pictures of new or changed items (`repoe-fork.github.io`), one at a
  time, 0.3 s apart, stopped by a 403, 429 or 503 answer. The pictures are turned into
  fingerprints on the PC and never saved.
- **Regex data:** only on a click on **Update regex data** in Settings → Game data, or in the first setup
  when that data is missing (never part of "Update everything"; clicked both, it runs after it), the app asks RePoE-fork (`repoe-fork.github.io`) for its index page and
  three files, about 17 MB, one request every 2 s, no retries, with the app's name and version and
  the project's page as the contact. When the player already has the newest data it stops after the
  first file. The regexes are built on the player's own PC by a helper process at low priority,
  which ends with the app. The downloads are deleted; the result stays in the player's own data
  folder and is never uploaded.
- **poe.ninja:** only its published economy API, for the prices of uniques in the Ritual
  window. Asked only when a press of the price key found that window with a unique in it and
  the league's saved prices are over an hour old: six requests, one at a time, with the app's
  name, version and the project's page as the contact, never a player's; no cookies; ETag and
  Cache-Control followed; no retries, at least an hour's wait after an error. Never on a timer,
  at start or in the background. Currency prices come from GGG's Currency Exchange data, not
  from poe.ninja.
- **Updates** (GitHub): one request for the latest release, on About's "Check for updates",
  at start, and every 10 minutes while the app runs (one small request to GitHub, on by
  default, can be turned off on the About page; an unchanged answer is GitHub's tiny "not
  modified", and a refusal's wait is obeyed). A new version shows a banner and one
  notification, never while the game is in front. The installer is downloaded only on the
  click "Download and install", and run only after its Ed25519 signature and SHA-256
  checksum match.
- **Discord status** (optional, off by default): only to the Discord app on this PC, through
  its local connection (never the internet), and only what the game's log already gives: the
  character's level and class, the area's name (in a map with its area level), the play time
  and, optionally, the number of maps this session. Updated only on an area change, a level-up,
  a change of character or the player's own Restart session, cleared when the game or the tool
  closes.

## The optional browser extension

The extension in `extension/` works only on the Path of Exile 2 trade site's search pages.
It reads only what the player's own trade page already loaded, by observing the page's own
answers. It **never sends a request**, never clicks, searches, whispers or loads more, ignores
live searches and never reads cookies or account data beyond what a listing shows (a seller's
name is kept in the app's memory only). It passes listings to the app **only from a trade page
the app opened for its own search**, marked with a one-time marker in the address's fragment
(which the site never receives), and only for that search; the app accepts only listings that
carry a marker it issued and that is still live. A trade page the player opens passes nothing.

The extension may add its own small, clearly marked buttons (Compare, Copy for PoB) to listing
rows. It never clicks, submits or changes the site's own elements, and never reads item data
from the page's markup: item data comes only from the JSON the page already loaded. It reads a
row's listing id only to attach its buttons, and finds which of the row's elements are buttons
only to place its own under them. A button sends only the clicked listing, only on that click,
and the popup's switch turns the buttons off at once.

It talks to the app only through the browser's native messaging and a local pipe, never a
network port; the app accepts only this extension and only its strict, size-limited listing
format.

## On the player's PC

- Everything runs locally: no account, no login, no telemetry, no server of this project.
- The tool must stay light next to the game: idle CPU under 1 %, no busy loops, background
  timers no faster than 250 ms (a few short, event-started waits, the optional Christmas
  theme's snowfall, which stops whenever the game is in front, and the Breach theme's short
  opening and search glow and Cyberpunk's opening flicker, which run only while they play,
  are the documented exceptions in the code; Reduce motion turns every theme animation off).
- Outside its own folders, it writes only what the player asks for: one `HKCU` Run value for
  "Start with Windows" (macOS: one file in `~/Library/LaunchAgents`), and the browser's
  native-messaging registration on "Install" for the extension. The uninstaller removes every registry entry the tool writes.

## If the tool is shared

"This product isn't affiliated with or endorsed by Grinding Gear Games in any way." No GGG
logos or branding are used.
