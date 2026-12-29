<p align="center">
  <img src="src/windhover/ui/assets/logo.svg" width="96" alt="Windhover logo">
</p>

<h1 align="center">Windhover</h1>

<p align="center">
  A Path of Exile 2 overlay for Windows, and for Linux on X11 (experimental), that tracks
  your maps, prices your items, compares gear with your Path of Building build and writes
  your search regexes.
</p>

<p align="center">
  <b><a href="https://github.com/Hawkeye2303/Windhover/releases/latest">Download the latest release</a></b>
  · <a href="#fair-play">Fair play</a>
  · <a href="LICENSE">MIT License</a>
</p>

This repository holds Windhover's source code and its releases. To play with it, get the file for
your system from the [Releases page](https://github.com/Hawkeye2303/Windhover/releases/latest):
on Windows the installer (`Windhover-<version>-setup.exe`), on Linux the Flatpak
(`Windhover-linux-x86_64.flatpak`, [how to install it](#on-linux-experimental)). Only the Windows
version updates itself.

## A quick look

<p align="center">
  <img src="docs/images/overlay.png" width="482" alt="The map overlay, full and minimised">
</p>
<p align="center"><em>The map overlay: the running map, its timer and your session; minimised, just the timer.</em></p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/price-check.png" alt="A price check"></td>
    <td width="50%"><img src="docs/images/build-compare.png" alt="The build comparison"></td>
  </tr>
  <tr>
    <td><em>Price check (Ctrl+D): the item's stats as search filters, the cheapest listings and an estimate.</em></td>
    <td><em>Build comparison (Ctrl+Alt+B): what the item would change for your build, slot by slot.</em></td>
  </tr>
</table>

<p align="center">
  <img src="docs/images/exchange.png" width="440" alt="The currency exchange window">
</p>
<p align="center"><em>Currency exchange (Ctrl+Alt+E): the last hour's rates from GGG's own exchange data.</em></p>

<img src="docs/images/session.png" alt="The Session page">
<p align="center"><em>The Session page: your maps, their times and where the time went.</em></p>

<img src="docs/images/find-upgrades.png" alt="Find upgrades on the Build page">
<p align="center"><em>Find upgrades: which stats help your build most, one trade search, and every listing measured against your gear.</em></p>

<img src="docs/images/runs-loot.png" alt="The Runs page with a run's loot open">
<p align="center"><em>The Runs page: every map with its time, the loot you logged, its costs and the profit.</em></p>

<img src="docs/images/regex-builder.png" alt="The waystone regex builder">
<p align="center"><em>A regex builder: pick the mods you want or don't, copy the regex, paste it into the game's search box.</em></p>

<img src="docs/images/regex-saved.png" alt="The Saved page">
<p align="center"><em>The Saved page: your regexes as cards, in the order of the in-game wheel (Ctrl+Alt+R).</em></p>

The pictures use made-up runs, builds and prices.

## Features

**Tracking**
- Maps, bosses and league areas tracked by themselves from the game's log (`Client.txt`): time, deaths, level-ups.
- A small overlay with the running map's timer and your session: maps, maps per hour, median time. It stays hidden until you press Ctrl+Alt+O.
- The map timer pauses while you are in your hideout or a town (a switch in Settings); the session still counts that time.
- Sessions and runs kept on your PC; maps played while the app was closed (up to 7 days) are added at the next start.
- "Playing as" on the Session page and in the tray menu: the character you're playing, which follows your level-ups, deaths and your own local chat, or is picked by hand. Add your characters in Settings → Tracking → Manage characters: it also lists the characters found in your game log, marks the ones likely yours, and keeps a league for each of yours. Each character's level and class come from the whole game log.
- Optional Discord status (Settings → Discord, off by default): your character's level and class, the area (in a map with its area level), your play time, optionally your maps this session, and a Get Windhover button on your Discord profile. It talks only to the Discord app on your PC, never over the internet.

**Price checks**
- Ctrl+D on any item: its stats as filters, one trade search, the 10 cheapest listings and an estimate; "Load 10 more" at the end of the list for the next 10. Gem, item, skill, area and an optional required level as filters too, each with a min and a max set in a small panel under its chip.
- A "Runes" switch on items whose runes change a number: search with the runes in it, or without them. The total Life and Mana rows count Strength and Intelligence, as the trade site does.
- Currency, runes, omens and other stackables priced from GGG's own Currency Exchange data, across all of an item's markets.
- A currency exchange window (Ctrl+Alt+E) with the last hour's rates.

<p align="center">
  <img src="docs/images/runeshape-pricing.png" width="480" alt="Runeshape rewards with their prices, quantities included, beside the game's Runeshape Combinations panel">
</p>
<p align="center"><em>Runeshape rewards priced in place, quantities included; Best marks the most valuable choice.</em></p>

<p align="center">
  <img src="docs/images/runeshape-confidence.png" width="480" alt="Runeshape rune rewards, with Best on a cheaper rune whose price rests on enough trades">
</p>
<p align="center"><em>Best goes to Ancient Rune of Shattering (3.2 ex), not Discovery (4.2 ex): Discovery's price rests on too few trades that hour (red), so it isn't trusted, while Shattering is the most valuable row with enough trades.</em></p>

**Ritual prices**

Open Ritual's Favours window, keep the mouse off its items and press the price key (Ctrl+D). Every
item gets its price, and a list beside the window shows the most valuable first.

<p align="center">
  <img src="docs/images/ritual-pricing.png" width="640" alt="Ritual's Favours window with a price on every item, and a list of the most valuable items beside it">
</p>
<p align="center"><em>Omens and currency use the game's Currency Exchange prices. Prices of uniques are estimates from poe.ninja that ignore rolls ("~"). An item Windhover isn't sure of shows "?".</em></p>

So far this has been tried in the game at 1920 × 1080 only.

**Turning it on or off:** the Ritual and Runeshape prices are both on in a new install, and the
setup says so. An update never turns them on. Settings → Hotkeys has both boxes, under the price
key. Each press takes one picture of the game window ([What it reads](#what-it-reads)).

**Build comparison and upgrades**
- Ctrl+Alt+B: compares an item with your Path of Building build: the item under the mouse, or, if nothing can be copied there, the item you last copied (for example from the trade site). Worked out by your own installed Path of Building.
- Find upgrades: which stats would help a slot most, a trade search for them, and every listing compared with what you wear.

**Loot and profit**
- Loot mode: Ctrl+Alt+C logs the hovered item to the map you are running, valued at that hour's exchange rates.
- Waystone and tablet costs per map; revenue, costs and profit per run, per day and in total.

**Regex**
- Its own regex builder for waystones, tablets, relics and items.
- Saved regexes, and an in-game wheel (Ctrl+Alt+R) that copies one with a click.

Also: F5 takes you to your hideout. Each hotkey can be changed, or switched off, in Settings → Hotkeys.

## Themes

Six themes. Settings → Appearance picks one for the **main window** and one for the
**in-game windows**, separately, and applies it at once.

<table>
  <tr>
    <td width="50%"><img src="docs/images/theme-gold.png" alt="The Gold theme"></td>
    <td width="50%"><img src="docs/images/theme-blue.png" alt="The Blue theme"></td>
  </tr>
  <tr>
    <td><em><b>Gold</b>, the default: warm and quiet, gold on near-black, a menu on the left.</em></td>
    <td><em><b>Blue</b>: cool and crisp, rounded cards on deep navy and a slim icon bar.</em></td>
  </tr>
  <tr>
    <td><img src="docs/images/theme-violet.png" alt="The Violet theme"></td>
    <td><img src="docs/images/theme-yule.png" alt="The Yule theme"></td>
  </tr>
  <tr>
    <td><em><b>Violet</b>: dusky and ornate, engraved plates and a menu along the top.</em></td>
    <td><em><b>Yule</b>: Christmas. Pine green, a velvet-red menu, snow and lights.</em></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/images/theme-breach.png" alt="The Breach theme"></td>
  </tr>
  <tr>
    <td colspan="2"><em><b>Breach</b>: grey stone, black chitin and a corner of flesh, with its own "It That..." wording ("We That Price Check").</em></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/images/theme-cyberpunk.png" alt="The Cyberpunk theme"></td>
  </tr>
  <tr>
    <td colspan="2"><em><b>Cyberpunk</b>: cyan and magenta light on near-black, cut corners and a faint grid.</em></td>
  </tr>
</table>

In **Cyberpunk** the in-game windows open with a short flicker; **Reduce motion** turns it off.

**Yule** goes all out: snow falls over the main window, garlands with bows, baubles and lights
hang across its top and lie on every in-game window, the Session figures and the price
estimate are wrapped as presents, the logo wears a Santa hat, and the minimised overlay and
the regex wheel sit inside a wreath.

<p align="center">
  <img src="docs/images/yule-popups.png" alt="The build comparison and the currency exchange in Yule">
</p>
<p align="center"><em>Every in-game window gets its garland; clicks go straight through it.</em></p>

<table>
  <tr>
    <td width="58%"><img src="docs/images/yule-ingame.png" alt="The overlay in Yule, full and minimised in its wreath"></td>
    <td width="42%"><img src="docs/images/yule-wheel.png" alt="The regex wheel in its wreath"></td>
  </tr>
  <tr>
    <td><em>The overlay with its garland, and minimised: the logo in its hat, inside a wreath.</em></td>
    <td><em>The regex wheel (Ctrl+Alt+R) in its wreath.</em></td>
  </tr>
</table>

Yule's snow and twinkling lights stop while the game is in front, so they never cost the game
anything; over the game the decorations stand still (an opt-in lets the lights twinkle in town
and your hideout). Each part can be switched off in Settings → Appearance.

**Breach**'s in-game windows open with a short fade, and a search makes the chitin glow once.
**Reduce motion** in Settings → Appearance turns off every theme animation: Breach's opening and
glow, and Yule's snow and twinkling lights.

<img src="docs/images/settings-appearance.png" alt="Settings, Appearance">
<p align="center"><em>Settings → Appearance: one theme for the main window, one for the in-game windows.</em></p>

## Fair play

Windhover only acts when you press a key or click: one action per key press, no automated
gameplay, and it keeps to the trade site's rate limits. Like other price-check tools, it uses
the trade site's own search. As with every third-party tool, GGG doesn't officially endorse
it. The details: [docs/rules.md](docs/rules.md).

## What it reads

- **Hotkeys work only while the game is the window in front.** Everywhere else your keys are left alone.
- **One action per key press.** A hotkey sends at most one thing to the game (one item copy, or the `/hideout` command), and only when you press it. Never from a timer, never from the log.
- **One clipboard read per key press**, right after the copy. The clipboard is never watched.
- **It never reads the game's memory or the game's files**, and injects nothing into the game. From the game it reads its log file.
- **One picture of the game window, only for the Ritual and Runeshape prices.** When you press the price key with no item under the mouse, Windhover takes one picture of the game window's left part. It stays in memory, is dropped after the read and is never sent anywhere. Never on a timer, and never of anything but the game. Both options are on in a new install, whose setup shows their two tick boxes (Settings → Hotkeys turns them off); an update never turns them on. The one exception to "dropped" is **Save panel pictures**, a troubleshooting setting that is off by default: while you have it on, Windhover saves the panel's part of the picture on your PC and keeps only the last 20. While the prices show, Windows also sends the app a copy of your key and mouse presses, only so a new press can close them; which key it was is never shown, stored or logged.
- **Price checks use the trade site's own search**, the way your browser does. It isn't an official, documented API. Windhover searches only when you press the price key or click, follows the limits the site sends in its answers and sends no login cookie.
- **Discord only with its option on** (Settings → Discord; off by default): your character's level and class, the area's name and level, your play time and, if you choose, your maps this session, all from the game's log, sent only to the Discord app on your PC through its local connection, never over the internet. Cleared when the game or Windhover closes.
- **Everything stays on your PC.** No account, no login, no telemetry.
- **The sites it asks:** GGG's trade site and exchange data (`www.pathofexile.com`, `web.poecdn.com`) for prices; `poe.ninja` for the prices of uniques, at most once an hour and only when you price a Ritual window; the community wiki (`www.poe2wiki.net`) and RePoE-fork (`repoe-fork.github.io`) for item names, pictures and new items, when you click an update or picture button or price an unidentified unique; GitHub for Windhover's own updates. They get the app's name, its version and a contact, never anything about your items beyond the search itself. GGG gets the contact set in Settings, every other site the project's page.

The in-app page "What this tool reads" lists everything it reads, sends and writes, and
when. Its text is in [src/windhover/ui/pages/reads.py](src/windhover/ui/pages/reads.py).

## Installing

On Windows, download `Windhover-<version>-setup.exe` from the
[latest release](https://github.com/Hawkeye2303/Windhover/releases/latest) and run it.
It installs Windhover for your Windows user only, without administrator rights, into
`%LOCALAPPDATA%\Programs\Windhover`, with a Start menu entry (a desktop shortcut if you tick
it).

On Linux: [On Linux (experimental)](#on-linux-experimental).

- **Your data** lives in `%LOCALAPPDATA%\Windhover`.
- **Uninstall** in Settings → Apps: it closes a running Windhover, removes the program, the
  shortcuts and the registry entries it wrote, and asks once whether to delete your data too,
  with **Keep my data** first.
- **Updates:** Windhover asks GitHub for the latest release at start and then every 10
  minutes while it runs: one small request each time (About lets you switch both off and check
  by hand). A new version shows a banner in the main window and one Windows notification per
  version, never while the game is in front; nothing is downloaded or installed until you click
  **Download and install**, which installs it only after its signature and checksum match.

## Troubleshooting

- **Something else happens when you price check.** Other apps can react to the same keys. For example, if Discord's clip shortcut is set to your price key, or to Alt+C (part of the game's Ctrl+Alt+C copy key), a price check may also save a clip. If something else happens when you price check, change the key in Settings → Hotkeys or in that app.

## Building from source

You need Windows 10 or 11, **Python 3.13** (64-bit, from python.org) and, for the build
features, [Path of Building for PoE2](THIRD_PARTY_NOTICES.md#path-of-building-community-poe2-code-mit)
installed.

**Run it from source.** Clone this repository (or "Download ZIP"), open a terminal in its
folder and run:

```
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install PySide6==6.12.1 -e .
.venv\Scripts\pythonw -m windhover
```

Windhover sits in the tray; its menu opens the main window. At the first start a short setup
walks through the game data, the league, the game's log (`Client.txt`, found by itself in
Steam's libraries, the Epic Games Launcher or the standalone client's folder), your character
names, Path of Building and the hotkeys (every step can be skipped). Only one copy runs at a
time. A source copy keeps its data in the `userdata` folder beside the code. If you move or
rename the folder later, delete `.venv` and run the install command again.

**Generate game data.** This repository leaves out two bulk files of game text (it belongs to
Grinding Gear Games): the regex builders' data (`data/regex_own/`) and the Currency Exchange
item names (`data/currency_names.json`). Make them once, before the first start:

```
.venv\Scripts\python tools\generate_game_data.py --contact "your GitHub profile or e-mail"
```

It lists what it will download and asks first: RePoE-fork's PoE2 export
(`repoe-fork.github.io`, one file every 2 s), 28 hours of GGG's Currency Exchange data
(`web.poecdn.com`, one a second) and item names from the community wiki
(`www.poe2wiki.net`, one request every 2 s). Every request carries your contact in its
User-Agent, as GGG's developer policy asks, so give your own. Building the regex data takes a
few minutes. `--check` only says what is missing; with the data present it does nothing.
Without it the app still starts, but the regex builders only say that their data is missing,
Find upgrades needs it as well, and exchange items have no names until
Settings → Update item names.

**Run the tests:**

```
.venv\Scripts\python -m tests.run_all
```

The tests never reach the network. Tests that need the generated game data, your own Path of
Building, saved builds or game samples are skipped, with the reason, when those aren't there.

### On macOS (experimental)

For the native macOS client of Path of Exile 2 (Steam or standalone), from source only: there
is no installer yet. You need **Python 3.13** (python.org or `brew install python@3.13`):

```
python3.13 -m venv .venv
.venv/bin/python -m pip install PySide6==6.12.1 -e .
.venv/bin/python tools/generate_game_data.py --contact "your GitHub profile or e-mail"
.venv/bin/python -m windhover
```

Windhover sits in the menu bar, without a Dock icon; `.venv/bin/python -m tests.run_all` runs
the tests.

- **Permission to send keys:** needed to copy the hovered item and to send `/hideout`.
  Everything else works without it. No Input Monitoring or Screen Recording permission is used.
  It goes to the app Windhover runs from (Terminal, iTerm, …), in System Settings → Privacy &
  Security; restart Windhover afterwards.
  - macOS 27.3 and later: **System & App Protection Override** → **+** → your terminal →
    **Choose Apps** → Path of Exile 2, **At Any Time**. Don't pick Override System Protections:
    Windhover doesn't need it, and everything run in that terminal would get it.
  - macOS 27.0 to 27.2: **Device Control and Data Access**; before: **Accessibility**.
- **Clipboard:** if macOS asks whether Windhover may paste from Path of Exile 2, allow it.
- **Keys:** Ctrl is the Control key (⌃) and Alt the Option key (⌥): a price check is ⌃D. For
  F5, press fn too, or turn on "Use F1, F2, etc. keys as standard function keys".
- **Client.txt** is found by itself in `~/Library/Application Support/Path of Exile 2/Cache/Logs`
  or in a Steam library.
- **Not on macOS yet:** loot mode's Ctrl+Alt+C, build comparison and Find upgrades (they run Path
  of Building's Windows files), the Ritual and Runeshape prices, the browser extension and the
  Discord status.

What works on which system, and what is still missing: [docs/porting.md](docs/porting.md). Ports are
experimental and supported by the community.

When something doesn't work, `.venv/bin/python tools/show_foreground_window.py` says whether the
permission is there, which Client.txt was found and whether the game is recognised.

### On Linux (experimental)

For Path of Exile 2 under Steam's Proton. It needs an **X11** session; in a Wayland session the
hotkeys are off.

**Install the download.** Get `Windhover-linux-x86_64.flatpak` from the
[latest release](https://github.com/Hawkeye2303/Windhover/releases/latest), open a terminal in its folder and
run:

```
flatpak install --user Windhover-linux-x86_64.flatpak
```

The regex builders and Find upgrades have no data in this download. It doesn't update itself:
install a newer version by hand, the same way, over the old one. Your data stays.

**Or build it yourself**, from this repository:

```
tools/linux/build_flatpak.sh
```

What you need for that and how to add the missing data, where your own data is and how to allow a
Steam library on another drive: [packaging/flatpak/README.md](packaging/flatpak/README.md). What
works and what is still missing: [docs/porting.md](docs/porting.md).

**Build the installer** (Windows):

```
set WINDHOVER_CONTACT=your GitHub profile or e-mail
tools\build_installer.bat
```

It first makes the game data if it is missing (as above; the variable is its contact).
Everything it downloads or makes stays in `.build-tools\` (git-ignored): a Python 3.13
environment with the exact, hash-checked versions in `packaging\build-requirements.txt`,
and Inno Setup (downloaded only when missing, after asking; its checksum and signature are
checked before it runs). The result is `.build-tools\installer\Windhover-<version>-setup.exe`.
An installer you build yourself isn't signed: only the official releases carry the release
signature that the app's updater checks.

## Browser extension (optional)

Logged out, the trade site refuses some searches the app would like to run (Best mix's
weighted searches above all). The optional browser extension in `extension/` passes the
listings your own, logged-in browser loaded back to the app, which compares them with your
build like its own results; only for a search Windhover opened itself ("Open this search on
the trade site"), never for a search you open. It also puts small **Compare** and **Copy for
PoB** buttons under every listing: Compare shows the item against your build, Copy for PoB puts
it on the clipboard for Path of Building. It sends no request of its own, never clicks,
searches or whispers, never reads cookies, ignores live searches and works only on
the Path of Exile 2 trade site's search pages (`www.pathofexile.com/trade2/search/poe2`);
everywhere else it does nothing and its icon is grey.

The extension comes with Windhover: the installed program keeps it in
`%LOCALAPPDATA%\Programs\Windhover\browser-extension` (a source copy uses its `extension`
folder), and each release also offers it alone as `Windhover-extension-<version>.zip` (unpack
it into a folder of its own). Chrome, Edge or Brave loads it from that folder in five steps:

1. In Windhover, click **Settings → Browser extension → Install** (once: two small files and
   one registry value per browser, for your Windows user only; Brave reads Chrome's;
   **Remove** takes them away).
2. Open `chrome://extensions` in Chrome, `edge://extensions` in Edge or `brave://extensions`
   in Brave.
3. Turn on **Developer mode** (Chrome and Brave: the switch at the top right; Edge: in the
   left column).
4. Click **Load unpacked**.
5. Pick the extension folder. **Settings → Browser extension** shows it and has an
   **Open extension folder** button.

**On Linux** Install makes one link per browser instead of the registry values, and Chromium, Firefox
and Zen work too. For the last two it also makes an add-on file; **Settings → Browser extension** says
how to load it. Zen keeps it once its signature check is off, and Zen from Flathub needs one more
setting before an add-on can start its helper. Firefox itself takes only signed add-ons and this one
isn't signed, so there it has to be loaded again each time Firefox starts. After loading it, open the
trade site in a new tab.

Pin the extension: its badge is green with the number of listings passed on, amber when the
app isn't running, red when the helper isn't installed. **After an update of Windhover**,
press **Reload** on the Windhover extension in `chrome://extensions` (`edge://extensions`,
`brave://extensions`): updates rewrite the folder, but the browser keeps running the old copy
until then.

## Credits and licence

Windhover is released under the [MIT License](LICENSE).
Copyright (c) 2026 The Windhover contributors.

It builds on the work of others, with thanks:

- **Path of Building Community (PoE2):** the build comparison runs your own installed copy; a small part of its code is adapted here (MIT).
- **ExileLens:** the way to talk to Path of Building is adapted from it (MIT).
- **Qt / PySide6:** the whole interface (LGPL).
- **RePoE-fork:** the data the regex builders are built from, and item names, item pictures and the item fingerprints of the Ritual prices.
- **poe.ninja:** the estimated prices of uniques in the Ritual window.

Details, sources and licence texts: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.
