"""The "What this tool reads" section (required by CLAUDE.md section 1).

Keep this text in sync with what the code actually does whenever a feature
touches the log, clipboard, screen, network, input, the registry or files.
"""
import sys
from html import escape

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ... import APP_NAME
from .. import kit
from ..app_icon import app_user_model_id
from ..hotkey_lines import BUILD_COMPARE_LINE
from .common import page_column

NOT_AFFILIATED = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."
TRADE_SITE_NOTE = ("{app} only acts when you press a key or click: one action per key press, "
                   "no automated gameplay, and it keeps to the trade site's rate limits. Like "
                   "other price-check tools, it uses the trade site's own search. As with every "
                   "third-party tool, GGG doesn't officially endorse it.").format(app=APP_NAME)
"""1.0.1.37 (the audit of 2026-12-16): the plain words on the trade search, shown on this page,
in About and in the first-start setup, and in the README."""
def regex_credit() -> str:
    """Where the Regex builders' mod regexes come from, as rich text. Links open in your
    browser only when you click them."""
    from ...regex_builder import sources
    return ("The Regex builders are this tool's own, with its own mod regexes, built by "
            "tools/build_regex_data.py from "
            '<a href="https://github.com/repoe-fork/repoe">RePoE-fork</a>\'s export of '
            f"the game's mod list ({sources.version() or 'version unknown'}, "
            f"{sources.data_date()}; RePoE-fork's code is MIT-licensed; nothing is "
            "downloaded). Game text belongs to Grinding Gear Games.")


def builder_footer() -> str:
    """The Regex builders' footer."""
    from ... import APP_NAME
    from ...regex_builder import sources
    return (f"{APP_NAME}'s own regex builder; mod data from "
            '<a href="https://github.com/repoe-fork/repoe">RePoE-fork</a> '
            f"({sources.version() or 'version unknown'}, {sources.data_date()}). See About.")


def _p(*sentences: str) -> str:
    """One short paragraph of a Details text."""
    return '<p style="margin-top:0; margin-bottom:6px">' + " ".join(sentences) + "</p>"


def _ul(*items: str) -> str:
    """A list, one point per host, action or file (v0.34.4: long texts split up)."""
    rows = "".join(f'<li style="margin-bottom:3px">{item}</li>' for item in items)
    return f'<ul style="margin-top:0; margin-bottom:6px; -qt-list-indent:1">{rows}</ul>'


ON_MACOS = ("On macOS", "What is different here", True,
            _p(f"The other entries describe {APP_NAME} on Windows. On macOS:")
            + _ul("<b>The game window:</b> every 0.25 s macOS is asked which app is in front, by "
                  "its bundle id only; window titles are never read. Whether the game is open is "
                  "asked the same way, once a second.",
                  "<b>Keyboard:</b> there is no keyboard hook and no helper process. While the "
                  "game is in front, this tool's hotkeys are registered with macOS, which "
                  "reports only those and keeps them from the game; no other key is ever seen.",
                  "<b>Input to the game:</b> the same one action per key press. macOS allows it "
                  "only with your permission (System & App Protection Override; Accessibility before "
                  "macOS 27), which this tool uses for nothing else. If you give it for Path of "
                  "Exile 2 only, the keys are sent to the game's process alone.",
                  "<b>Mouse:</b> while one of the small windows is open, macOS reports left "
                  "clicks in other apps, only so that such a click closes the window. No "
                  "position, movement or other button is used, and no click is blocked.",
                  "<b>Clipboard:</b> read once per key press, as on Windows, with the same check "
                  "of a change counter first. macOS may ask you to allow it.",
                  "<b>Screen:</b> never read: the Ritual and Runeshape prices aren't available, "
                  "whatever their settings say.",
                  "<b>Client.txt:</b> looked for in your Library's <i>Application Support</i> "
                  "folder (the game's own folder there, then Steam's libraries). There is no "
                  "registry.",
                  "<b>Start at login:</b> one file in <i>~/Library/LaunchAgents</i>, only while "
                  "you have it ticked.",
                  "<b>Not available yet:</b> loot mode's key, the browser extension's helper, the "
                  "Discord status and the comparison with Path of Building."))
"""The page's first entry on macOS: what the others say about Windows' ways."""

# (section, [(what, verdict, active, rich text)]); active verdicts are gold, "never" ones quiet.
READS: tuple[tuple[str, tuple[tuple[str, str, bool, str], ...]], ...] = (
    ("What is read", (
        *((ON_MACOS,) if sys.platform == "darwin" else ()),
        ("Game log (Client.txt)", "Read-only", True,
         _p("Read continuously, read-only, to track maps, time, deaths and level-ups. At start "
            "the last ~2 MB are re-read to find the current area. Your runs are read again from "
            "the whole file, or from the part of a time range you choose, only when you click "
            "<b>Read Client.txt</b> in Runs → More → Rebuild from Client.txt (Settings → "
            "<b>Import history</b> opens it with the whole log picked).")
         + _p("At start, if <b>Catch up on maps played while the app was closed</b> is on "
              "(Settings → Tracking), the part written since the app last ran (at most the "
              "last 7 days) is read once in the background, to add the runs it missed. The "
              "app remembers where it stopped reading (the time of the last line and the "
              "file's size) in settings.json.")
         + _p("At the first start the whole file is searched in the background for the names in "
              "<b>My characters</b>, to know each one's last level and class and which one "
              "you played last (its level-ups, deaths and your own local chat lines; other "
              "players' lines are skipped). Only that is kept, for your characters only, in "
              "the app's database, with the point where the search stopped, so later starts "
              "read only what was added since. For a name you add to My characters the file is "
              "searched from its beginning once. Nothing else of those lines is kept.")
         + _p("The same search also notes every name in a level-up line, so Settings → "
              "Tracking → Manage characters can show <b>Seen in your log</b> and you can add "
              "your own characters: "
              "per name only its class, the levels it reached, how many game starts it "
              "levelled in and the time of its first and last level-up, in the app's "
              "database. Never chat, and never anything else of other players. A name you "
              "mark <b>Not me</b> is deleted from it and never noted again; <b>Show again</b> "
              "searches the whole file once more, for that name only. Nothing is added to "
              "My characters without your click, and none of it is ever sent anywhere. The "
              "log never names a league: a character's league is a guess from when it was "
              "first seen, and the one you pick is kept instead.")
         + _p("<b>Finding it</b> (when no file is chosen in Settings → Tracking): Steam's "
              "folder is read from your user's registry (read-only, never changed), then the "
              "list of Steam libraries in Steam's <i>libraryfolders.vdf</i> and the game's "
              "entry in it, the Epic Games Launcher's list of installed games and the "
              "standalone client's folder; in each only whether a Client.txt is there is "
              "checked. While none is found this is done again every minute (a file you chose "
              "that isn't there is looked for every 10 seconds). No other file of the game is "
              "opened.")
         + _p("Chat lines are skipped and never stored; server IP addresses are never stored; "
              "of other players only the names in level-up lines are kept, as described "
              "above. One kind of spoken line is looked at: "
              "Kulemak's, in the Well of Souls' arena, only to tell his fight (an Abyss "
              "pinnacle run) from a visit to reveal or desecrate (town time); only that he "
              "spoke is used, never the text.")),
        ("Windows", "Front window only", True,
         _p("Every 0.25 s the title and type (class) of the window in front are read, to know "
            "whether the game is focused. Hotkeys are registered with Windows only while it is, "
            "so other apps keep their keys. When you change a hotkey, the new key is registered "
            "for a moment to check that no other app uses it.")
         + _p("Once a second Windows is asked whether a window with the game's title and type "
              "is open (in front or not), to notice when the game isn't writing to the "
              "Client.txt chosen in Settings.")
         + _p("The game window is never moved, focused or changed, and the game process is "
              "never opened.")
         + _p("Whether Windows' taskbar is light or dark (Settings → Personalisation → Colours; "
              "read from your user's registry, never changed) is read at start, when Windows' "
              "colours change and when the tray menu or this window opens, so the tray icon is "
              "drawn in a shade you can see. The tool also gives its own process an app id ("
              f"<i>{escape(app_user_model_id())}</i>) so the taskbar shows its icon; nothing "
              "is registered or written for that.")
         + _p("<b>Keyboard focus and the mouse position:</b>")
         + _ul("The price window opens without taking focus, so the game keeps your keys. It "
               "takes keyboard focus only when you click into one of its number fields, to "
               "type; Enter or <b>Search</b> gives the focus up again (Windows then hands it to "
               "the window you used before), and a click outside it while you're typing closes "
               "it. Time with the price window focused isn't counted as away.",
               "The currency exchange window (Ctrl+Alt+E unless you changed it) opens without "
               "focus like the price window; it takes keyboard focus only when you click into "
               "its <i>I have</i> / <i>I want</i> fields, and choosing an item gives the focus "
               "up again.",
               "When you press the regex picker hotkey (Ctrl+Alt+R unless you changed it), the "
               "mouse position is read <b>once</b>, to open the picker centred on the mouse; "
               "the picker never takes focus.")),
        ("Keyboard", "Only this tool's hotkeys", True,
         _p("A keyboard hook is active only while Path of Exile 2 is in front. It only "
            "recognises this tool's hotkeys (e.g. Ctrl+D) and swallows just those, so the "
            "game doesn't also act on them (e.g. move on D); every other key passes straight "
            "through. A hotkey switched to <b>Disabled</b> in Settings → Hotkeys isn't "
            "listened for at all: the game gets that key as if this tool weren't there.")
         + _p("It never records keys: nothing you type is stored, logged or sent anywhere. It "
              "runs in a small helper process of this tool (same name), which ends with the "
              "tool.")
         + _p("While the Runeshape prices or the Ritual prices are shown over the game, any new key press closes "
              "them. For that, Windows sends this tool a copy of every key press and release "
              "(raw input, not a hook) until the prices close. It is used only to tell a new "
              "press from a key you already hold: the keys held down are remembered until "
              "then, in memory only. Which key it was is never shown, stored or logged, and "
              "the game gets every press as always.")),
        ("Mouse", "Only while one of this tool's small windows is open", True,
         _p("Only while the price window, the build comparison window, the regex picker, the "
            "currency exchange window, the loot window or the costs window is open, the tool "
            "receives Windows' raw mouse input so a "
            "left click outside the window (e.g. into the game) closes it (for the round "
            "picker: outside the wheel); right, middle and side buttons never close it, so you "
            "can use skills with it open.")
         + _p("Of each mouse message only whether the left button was pressed is looked at; on "
              "such a press, the mouse position is compared with the window's edges. Movement "
              "is never used, clicks still go where they went (nothing is blocked or changed), "
              "and nothing is stored, logged or sent anywhere. It stops when the window closes. "
              "The keyboard is not part of this.")
         + _p("Pinned build comparison cards don't use it: they stay until you close them, a "
              "click on one closes nothing, and while only cards are open no mouse input is "
              "received at all.")
         + _p("While the Runeshape prices or the Ritual prices are shown over the game, the mouse position is read "
              "every 0.25 s, to explain the price under it; moving it closes nothing. A press of "
              "any mouse button closes them, and still goes to the game: Windows sends this "
              "tool raw mouse input for that too, and movement in it is thrown away at once.")),
        ("Clipboard (read)", "Once per price-check, build-comparison or loot press", True,
         _p("Only after you press one of these hotkeys yourself, while the game is in front. "
            "The price-check hotkey (Ctrl+D unless you changed it) and the build "
            "comparison hotkey (Ctrl+Alt+B):")
         + _ul("the tool copies the hovered item (Ctrl+Alt+C);",
               "then for at most three quarters of a second checks Windows' clipboard "
               "change counter (a number, not the content) to see when the copy has arrived;",
               "and reads the clipboard text <b>exactly once</b>. If nothing was copied (no "
               "item under the mouse, or the game too slow), the price check reads nothing "
               "and its window says so. The build comparison then makes its one read "
               "anyway, to use an item you copied earlier (for example with the trade "
               "window's copy button): its window then says \u201cFrom your clipboard (not "
               "the item under the mouse)\u201d, and text that isn't an item is neither "
               "shown nor kept.")
         + _p("To send the copy, the tool checks whether you still hold Ctrl and Alt (only "
              "those two keys, only at that moment) and presses the ones you already let go "
              "of, so a quick tap still copies.")
         + _p("<b>Loot mode</b> (the overlay's <b>Loot</b> button; off at start and never on "
              "by itself, off again at the next map or when the game closes): only while it "
              "is on, <b>Ctrl+Alt+C</b> itself is this tool's hotkey. It copies the hovered "
              "item in the same way (you already hold Ctrl and Alt, so only C is sent) and "
              "reads the clipboard text <b>exactly once</b>. The item's text is stored with "
              "the logged item in this tool's database (only the item's own text; no chat, no "
              "player names). While loot mode is off, Ctrl+Alt+C isn't registered or hooked "
              "at all: the game alone gets it, as before. In loot mode only your own key "
              "press counts: the keys this tool sends itself never start anything.")
         + _p("On the Build page, <b>Paste an item</b> takes what you paste there yourself "
              "(Ctrl+V); the field never reads the clipboard by itself and keeps none of the "
              "text. The same for <b>Add item</b> in a run's loot on the Runs page: what you "
              "paste there is logged to that run (its text is stored with the item).")
         + _p("Never in the background: this tool reads the clipboard at no other time. (Qt, "
              "the window toolkit, registers with Windows for clipboard change notices in every "
              "Qt program, for its own text fields; the tool doesn't use them and nothing is "
              "read because of them.) Your previous clipboard contents are not read or "
              "restored: the item text stays on the clipboard.")
         + _p("The text is used only for the window of the key you pressed: the price window, "
              "or the build comparison (calculated on this PC, never priced, nothing sent); it "
              "isn't stored, except loot mode's, which is the logged item. If you press one key while another's copy is still on its way, "
              "only the last press reads, once. The regex picker and the currency exchange "
              "window never read the clipboard.")),
        ("Path of Building", "Read-only: the Build page and the build comparison key", True,
         _p("<b>The Build page</b> reads PoB's builds folder (Documents › Path of Building "
            "(PoE2) › Builds unless you choose another, its subfolders too) when you open the "
            "page or click Refresh, never in the background: each build's name, class, level "
            "and date for the list, and the chosen build's stored numbers (Overview and All "
            "stats), sets and items. "
            "Opening the page never starts PoB; only its Recalculate button and <b>Find "
            "upgrades</b> do (that one measures, on your click, how much each stat your "
            "slot can roll would help, with your PoB on this computer; the results are kept "
            "in memory until the build changes; the listings a search finds are compared "
            "the same way, the same PoB, one after another). The first "
            "time it shows items, the saved Format check files (<i>samples/trade_fetch</i>, if "
            "any) are read once for their picture links.")
         + _p("<b>The comparison</b> runs only if you choose a build and press the build "
              "comparison hotkey (Ctrl+Alt+B unless you changed it). " + BUILD_COMPARE_LINE
              + " Its window shows what the item would change for that build, calculated by "
              "your own installed <b>Path of Building for PoE2</b>.")
         + _ul("Its program folder and your build file are <b>only read</b>, never changed; "
               "PoB's own settings and saved builds are never used. Besides running it, "
               "this tool reads PoB's item base list (Data › Bases) for the item tooltips and "
               "its jewel mod list (Data › ModJewel.lua) for which stats a jewel type can "
               "roll in Find upgrades.",
               "PoB runs in a separate background process of this tool (below-normal priority, "
               "no window), started by the first comparison (a price check never starts it), "
               "ended when it has been unused for the time set on the Build page (5 minutes "
               "unless changed; Unlimited keeps it until this tool quits) and always when this "
               "tool quits or crashes.",
               "Inside it, PoB's updater, network access, file writes and anything that would "
               "start other programs are switched off.",
               "The build file's date and size are looked at when a comparison starts (no file "
               "watching), so a build you save again in PoB is reloaded then.",
               "The item is the text that key press read (or that you pasted on the Build "
               "page), or a trade search result already fetched (its right-click \"Compare "
               "with build\" and \"Compare all\"): no other copy, no other clipboard read, "
               "no new search or fetch, nothing sent to the game or anywhere else.",
               "\"Equip\" writes only this tool's own working copy (userdata/pob, one "
               "per build), never your PoB file; the item set, skill set, tree and DPS skill "
               "chosen on the Build page are kept in this tool's settings only.")),
        ("Browser extension", "Only if you install it", True,
         _p("Only if you load this tool's browser extension (the <i>browser-extension</i> "
            "folder beside the program, shown in Settings → Browser extension) in "
            "Chrome, Edge or Brave and click <b>Install</b> in Settings → Browser extension. "
            "It runs "
            "only on the Path of Exile 2 trade site's search pages "
            "(<i>www.pathofexile.com/trade2/search/poe2</i>), in the tab you opened; "
            "everywhere else it does nothing and its icon is grey. Its popup has two "
            f"switches: <b>Allow {escape(APP_NAME)} to read listings when it asks</b> and "
            "<b>Show "
            "Compare and Copy buttons on trade listings</b> (both on until you turn them "
            "off).")
         + _ul("<b>What it reads:</b> the trade site's own answers to the searches and "
               "fetches the page itself makes (the search's id and how many it found, and up "
               "to 20 listings per fetch), and once, when the page opens, the address's "
               "<i>#windhover-ask=</i> mark (never sent to the site). Live searches are "
               "ignored.",
               "<b>Listings only when this tool asks:</b> when you open a search from Find "
               "upgrades or Best mix, this tool puts a one-time mark into the address. Only "
               "that page's search passes its listings on, and this tool takes only marks it "
               "made and hasn't used up (unused for 2 minutes, or 30 minutes after the last "
               "listings, a mark is void; a new search from the same slot ends it). A search "
               "you open yourself passes nothing on: the extension only counts it for its "
               "<i>What it saw</i>.",
               "<b>The buttons:</b> the extension adds its own small, clearly marked "
               "<b>Compare</b> and <b>Copy for PoB</b> buttons to listing rows. It never "
               "clicks, submits or changes the site's own elements, and never reads item data "
               "from the page's markup: item data only comes from the JSON the page already "
               "loaded. It reads a row's listing id only to attach its buttons. A click sends "
               "only that one listing: <b>Compare</b> opens the build comparison beside the "
               "browser (placed by the browser window's size and position, which this tool "
               "asks Windows for; never a picture of the screen), <b>Copy for PoB</b> has "
               "this tool put the item's text on the clipboard. Unidentified items can't be "
               "compared: their buttons are greyed out.",
               "<b>What it passes on:</b> per listing its id, price, listed time, buyout fee, "
               "the seller's account name and online state, and the item's own data (name, "
               "base, rarity, item level, mods, properties, requirements, sockets); never "
               "whispers, stash names, notes, character names, cookies or your session id. "
               "Once per connection it also tells its own version number, so this tool can "
               "say when the browser still runs an older copy (\"Press Reload\"). "
               "A message that doesn't fit this exact form is dropped whole.",
               "<b>How:</b> Chrome's native messaging starts a small helper of this tool "
               "(<i>userdata/browser_host/host.bat</i>), which accepts only this extension, "
               "checks every message again and writes it to this tool's local pipe (this PC "
               "and your Windows user only). No network port; neither the extension nor the "
               "helper sends anything to any website.",
               "<b>What it never does:</b> send a request of its own, click, search, whisper, "
               "load more or change the page; read or store cookies or account data; work on "
               "any other site.",
               "<b>Kept:</b> in this tool's memory only, until it quits: the listings of a "
               "search it asked for (in the Find upgrades panel while it is open for that "
               "slot; otherwise they are dropped), the last 50 items you compared from the "
               "browser (the Build page's Browser tab; a click there shows the comparison "
               "again), the seller's name only for the <b>↗</b> button, as for this tool's "
               "own searches, and the marks of the last 10 searches it opened. The extension "
               "keeps the listings of the open page in that page's memory for its buttons, "
               "and its switches and counters in the browser's memory only; nothing on "
               "disk.")),
        ("Screen", "Only for Ritual and Runeshape prices", False,
         _p("Only with <b>Read the Ritual window</b> or <b>Read the Runeshape panel</b> on "
            "(Settings → Hotkeys, under the price key; both are on in a new install, whose setup "
            "says so, and an update never turns them on). A press of the <b>price key</b> (Ctrl+D unless you "
            "changed it) whose copy brought "
            "nothing (no item was under the mouse; the clipboard was not read) takes <b>one</b> "
            "picture of the Path of Exile 2 window's left part, where the Ritual window and the "
            "Runeshape panel are (the left 45 % and the top 80 %), only while the game is in front. It stays in memory and is never sent "
            "anywhere.",
            "<b>Runeshape:</b> its text is read on "
            "this PC with Windows' own text recognition to find the Runeshape Combinations "
            "panel's rewards; text that is no reward is dropped at once. Besides its text, the "
            "brightness and tint of the panel's paper in that same picture is checked, so a "
            "single reward isn't confused with an item's name on the ground.",
            "<b>Ritual:</b> the same "
            "one picture is first looked at for Ritual's Favours window; it is then a little "
            "wider, up to the inventory. The items in its grid are recognised on this PC by "
            "comparing them with small fingerprints (those that come with this tool and those "
            "<b>Update item data</b> added), never by reading the game's files, and prices are shown over them. An item it isn't sure of shows "
            "a question mark.",
            "<b>Never:</b> on a timer, a log line or anything but that press; a second picture "
            "for the same press; another window or the desktop; input to the game because of "
            "something read.",
            "<b>Kept:</b> nothing; the picture is dropped after the read. With <b>Save panel "
            "pictures</b> on (for troubleshooting, off by default), only the found panel's or grid's part is saved "
            "to <code>userdata\\ocr_debug</code> (the last 20).")),
        ("Game memory, files, network traffic", "Never", False,
         "Never read, changed or intercepted."),
    )),
    ("What is sent or written", (
        ("Input to the game", "Only on your key press", True,
         _p("Only when you press a hotkey yourself, while Path of Exile 2 is the window in "
            "front, one action per press:")
         + _ul("<b>Go to hideout</b> (F5 unless you changed it) sends the single chat command "
               "<i>/hideout</i> (Enter, the text, Enter);",
               "<b>Price check</b> (Ctrl+D unless you changed it) and <b>Build "
               "comparison</b> (Ctrl+Alt+B unless you changed it) each send one item copy, "
               "Ctrl+Alt+C (only the keys you aren't already holding; those it presses "
               "itself are let go a moment after the C);",
               "<b>Log loot</b> (Ctrl+Alt+C itself, only while loot mode is on) sends the same "
               "one item copy (only C: you hold Ctrl and Alt);",
               "the <b>Regex picker</b> (Ctrl+Alt+R unless you changed it), <b>Currency "
               "exchange</b> (Ctrl+Alt+E) and <b>Show/hide overlay</b> (Ctrl+Alt+O) send "
               "nothing to the game.")
         + _p("Never triggered by a timer, the log or anything else. No mouse input.")),
        ("Clipboard (written)", "Only when you click a regex or Copy", True,
         _p("Only when you click an entry in the regex picker, or <b>Copy</b> in a Regex "
            "builder or on a saved regex's card: that regex is put on the clipboard, <b>once "
            "per click</b>, replacing what was there. Also when you click <b>Copy for "
            "PoB</b> on a trade listing (the browser extension's button): this tool writes "
            "that one listing's item text, made from the data the trade page loaded, once "
            "per click. And when you click <b>Copy</b> under Settings → Unknown areas: that "
            "list, once per click.")
         + _p("The tool then does nothing else: it never pastes or types it into the game (you "
              "paste it yourself, Ctrl+V in a search box), and neither the picker nor the "
              "builders read the clipboard. A regex longer than the game's search box limit "
              "(250 characters) can't be copied (greyed out in the picker, Copy disabled in the "
              "builder and on the card). Nothing else in this tool writes to the clipboard.")),
        ("Network", "On your press or click, and the update check", True,
         _p("Only one thing is asked for by itself: whether there is a new version, on GitHub, "
            "at start and every 10 minutes; you can turn it off (<b>Check for updates</b>, "
            "below).")
         + _p("All other requests happen only right after you press the price-check or currency "
            "exchange "
            "hotkey or click <b>Search</b>, <b>Update trade data</b>, <b>Update item names</b>, "
            "<b>Update item data</b>, <b>Update now</b> or <b>Load pictures</b>, or log a unique or click <b>Price it</b> "
            "or <b>Load N pictures</b> in loot mode, never in the background, never repeated "
            "or retried by themselves. Price checks contact GGG's two hosts; the list of an "
            "unidentified unique also loads its pictures from <b>repoe-fork.github.io</b>.")
         + _p("<b>web.poecdn.com</b> (GGG's public Currency Exchange prices, one file per past "
              "hour, and GGG's image server):")
         + _ul("<b>Price check</b> of a Currency Exchange item (currency, runes, omens, …): the "
               "last full hour is downloaded unless it is already saved; if the item didn't "
               "trade in that hour, that same press goes back one hour at a time (at most one "
               "download every 2 s, at most 24 hours) until it finds a trade. Each hour is "
               "downloaded once and kept in <i>userdata/price_cache</i> for 24 hours.",
               "<b>Currency exchange</b> hotkey: the last full hour, only if it isn't saved yet "
               "(one file, no look-back: earlier hours are used only when a price check already "
               "saved them); it sends nothing while the window is open.",
               "<b>Item icons:</b> when you hover a search result, its picture is loaded, one "
               "at a time and only for the row you hover, then kept in <i>userdata/icon_cache"
               "</i> (at most 20 MB; the least recently used are deleted), so hovering it again "
               "sends nothing.",
               "<b>Build page pictures:</b> a Search remembers each listed item's picture link "
               "(only the link and the unique's name or the base type) so the Build page can "
               "show your items' pictures from that cache; a known picture that isn't cached "
               "yet is downloaded only when you click <b>Load pictures</b> there, one at a time. "
               "Opening the page sends nothing. Pictures no Search has shown come from "
               "<b>repoe-fork.github.io</b> (below), also only on that click.")
         + _p("<b>www.pathofexile.com</b> (the official trade site). " + TRADE_SITE_NOTE
              + " The trade site's search isn't one of GGG's documented APIs; searches send "
              "no login cookie.")
         + _ul("<b>Search:</b> one search and one fetch of the 10 cheapest listings, nothing "
               "more (the same search within 5 minutes is answered from memory); the "
               "prices are converted with the saved exchange hour, downloading it only if it "
               "isn't saved yet. Clicking <b>Load 10 more</b> at the end of the listings fetches "
               "the next 10 of the same search, one fetch per click, waiting for the limit "
               "like a Search; scrolling never loads anything, and nothing loads by itself. With <b>Collapse "
               "listings by account</b> (Settings, on) the search asks the site for one listing "
               "per seller.",
               "<b>An unidentified unique</b> whose base has several uniques (a Diamond has "
               "eight) shows the possible uniques first, from the item list Update trade data "
               "saved: opening that list sends nothing to the trade site. A click on one is one "
               "search and one fetch for that unique's unidentified copies; <b>Choose "
               "another</b> and a second click is a second search.",
               "<b>Loot mode:</b> a unique you log with Ctrl+Alt+C is priced by one search and "
               "one fetch for its name, right after that press, only when no other search or "
               "update is running, and not again for the same name within an hour; another "
               "item only when you click <b>Price it</b> in the loot window. A unique you "
               "paste into a run's <b>Add item</b> is priced the same way, right after the "
               "paste. Loot values use "
               "the exchange hours already saved: logging loot never downloads exchange "
               "prices. A failed search leaves the item without a price; nothing is retried.",
               "<b>Update trade data</b> (Settings): one request each for the trade site's "
               "five public lists (filters, stats, item types, exchange items, leagues), at its "
               "rate limit.",
               "<b>Find upgrades</b> (Build page): its <b>Search</b> is one search and one "
               "fetch of the 10 cheapest listings, like the price check's (the same limit, "
               "pause and memory); <b>Load 10 more</b> is one fetch of the next 10. Opening "
               "the panel, measuring the stats, changing a filter or the goal and sorting "
               "send nothing; nothing is searched again by itself. Its <b>Best mix</b> is the "
               "same one search and one fetch, with the stats weighted (the 10 with the "
               "highest weighted sum); if the site refuses it, nothing is retried. "
               "Its <b>Mixes</b> table keeps each search's listings in memory until the app "
               "closes: showing an older mix again or copying its settings back sends "
               "nothing. "
               "<b>Open this search on the trade site</b> only opens the search in your "
               "browser, which then sends it (counted for your address like any browser "
               "search).")
         + _p("<b>Update item names</b> (Settings, or <b>Update now</b> in the price window "
              "when an exchange item's name isn't known), in this order:")
         + _ul("<b>web.poecdn.com:</b> the Currency Exchange hours of the last 7 days not "
               "downloaded before (one every 2 s, at most 28);",
               "<b>www.poe2wiki.net</b>, the community wiki: its public item database, a few "
               "requests, one every 2 s;",
               "<b>repoe-fork.github.io</b>: one download of its PoE2 item list, about 8 MB, and "
               "one of its uniques list (about 170 kB) for the pictures' paths (kept in "
               "<i>userdata/item_pictures.json</i>: names and paths only).")
         + _p("These two are community data sites. The wiki is contacted only by this button, "
              "repoe-fork.github.io also for the next button and the pictures below.")
         + _p("<b>Update everything</b> (Settings, and the setup): Update trade data, Update item "
              "names and Update item data, one after the other, each as described here.")
         + _p("<b>Update item data</b> (Settings, for the Ritual window): one request for the "
              "trade site's list of exchange items (<b>www.pathofexile.com</b>), one for the "
              "list of uniques (<b>repoe-fork.github.io</b>), then one for each picture of an "
              "item that is new or has another picture, one at a time with a pause of 0.3 s. "
              "The pictures are turned into fingerprints (patterns of light and dark) on this "
              "PC and not kept; the fingerprints go to <i>userdata/item_data.json</i>. Only the "
              "tool's name, version and a contact are sent (which one: below).")
         + _p("<b>poe.ninja</b>, only with <b>Read the Ritual window</b> on: its published "
              "prices of uniques, when your press of the price key found Ritual's Favours "
              "window with a unique in it and the saved prices of your league are over an hour "
              "old. Six requests (weapons, armour, accessories, flasks, charms, jewels), one at "
              "a time, with your league's name, the tool's name and version and the project's "
              "page as the contact; "
              "nothing about you or your items. Unchanged lists aren't downloaded again; after an "
              "error it isn't asked for at least an hour. The prices are kept in "
              "<i>userdata/ritual_prices</i>. Never at start, on a timer or by itself.")
         + _p("<b>Load N pictures</b> (a run's loot on the Runs page) works the same way for "
              "the logged items' pictures, only on that click. Logging an item never downloads "
              "its picture.")
         + _p("<b>Load pictures</b> (Build page): the pictures of your build's items and their "
              "runes that aren't in <i>userdata/icon_cache</i> yet, one at a time: from "
              "web.poecdn.com when a Search showed the item, otherwise from "
              "<b>repoe-fork.github.io</b> (its PoE2 pictures, with a pause of 0.3 s "
              "between two). If it answers that it is busy or gets too many requests "
              "(429 or 503), the downloads stop, the page says so, and nothing is sent to it "
              "before the time it asks for. Each picture shows as soon as it arrives. "
              "Nothing else is sent to it.")
         + _p("<b>An unidentified unique's list</b> (price window): the pictures of the "
              "uniques it can be, the same way and with the same pause, only while that list "
              "is shown (a list closed or replaced gets no more); a picture that is missing "
              "or fails leaves the name alone. They are kept in <i>userdata/icon_cache</i>, "
              "so the next time sends nothing.")
         + _p("<b>Check for updates</b> (About page); at start and then every 10 minutes "
              "while this tool runs, while \"Check for updates every 10 minutes\" is ticked "
              "there (on normally; the unchanged answer is GitHub's tiny \"not modified\", "
              "and a refusal's wait is kept); untick it and only the check at start remains, "
              "once a day while \"Check for updates once a day at start\" is ticked (untick "
              "both and nothing is checked but on the click): each time one request to "
              "<b>api.github.com</b> for the latest release of the repository set on the "
              "About page (normally the project's public repository on GitHub, whose "
              "releases are the signed installers). Only when a newer version is found and you click "
              "<b>Download and install</b> (installed copy only): its signed manifest, "
              "signature and installer from <b>github.com</b> and GitHub's file hosts "
              "(<b>objects.githubusercontent.com</b>, "
              "<b>release-assets.githubusercontent.com</b>). The installer runs only after its "
              "Ed25519 signature and SHA-256 match; then this tool closes and the installer "
              "starts it again. Nothing else is sent to GitHub.")
         + _p("<b>Every request</b> names this tool, its version and a contact. GGG's two hosts "
              "get the contact set in Settings (the project owner's GitHub profile unless you "
              "set another); the wiki, RePoE-fork, poe.ninja and GitHub always get the "
              "project's page, never yours. It follows the sites' rate limits (when limited, the window says when "
              "to try again). How close it goes to the trade site's limits is <b>Trade "
              "pacing</b> in Settings: <b>Standard</b>, the normal choice, keeps to the limits "
              "the trade site publishes in its answers, always one request under each; "
              "<b>Careful</b> also spaces searches out and sends at most 30 requests in any 10 "
              "minutes (searches, listing fetches and data lists together). "
              "Every connection is encrypted (HTTPS), and the site's "
              "certificate is checked by <b>Windows itself</b>, as your browser's is: what "
              "Windows trusts, this tool trusts, nothing more and nothing less (while checking, "
              "Windows may fetch a missing certificate authority from Microsoft, as it does for "
              "browsers). No login, no cookies, never your session id. A result's seller "
              "name is kept only in memory, for its <b>↗</b> button: never shown, stored or "
              "written to a log, and gone with the results.")
         + _p("<b>Not sent by this tool:</b>")
         + _ul("The <b>Trade ↗</b> / <b>Exchange ↗</b> button opens the search in your web "
               "browser: your browser, not this tool, then loads the trade site; the same for "
               "the links on the About page and in the Regex builder, only when you click "
               "them.",
               "A result row's <b>↗</b> (or <b>Open on trade site</b> in its right-click menu, "
               "or the ↗ of a comparison window opened from a result) opens one search in your "
               "browser that finds only that listing: the seller's account name, base type, "
               "unique name, item level, corrupted state and exact stat values, written into "
               "the address itself. Only on your click, once per click; a plain click on a row "
               "opens nothing. The trade site counts that search against your IP address's "
               "limit, as it does for the Trade ↗ button.",
               "The <b>Regex builders</b> send nothing: their data ships with this tool "
               "(<i>data/regex_own</i>, built by a tool from RePoE-fork's data), and the app "
               "never contacts RePoE-fork for it.",
               "The <b>browser extension</b> (if you installed it) sends nothing either: it "
               "only passes on what your trade page already loaded, through Chrome's native "
               "messaging and this tool's local pipe, never over the network.")),
        ("Files written", "This tool's folder only", True,
         _p("In this tool's <i>userdata</i> folder (the installed copy keeps it in "
            f"<i>%LOCALAPPDATA%\\{escape(APP_NAME)}</i>; run from its source folder, in "
            "<i>userdata</i> there):")
         + _ul("windhover.db (your sessions and runs, and the loot you log: each item's "
               "copied text, amount, price, the exchange rates of that moment and its value, "
               "and a map's waystone and tablets costs), settings.json (including where you "
               "put the overlay, price window and exchange window, and the exchange window's "
               "last two items and favourite pairs), its second copy settings.full.json and "
               "app.lock;",
               "copies of the settings and saved regexes in <i>userdata/backups</i> before "
               "this tool first saves them in a newer form; a settings file that can't be read "
               "is kept beside them with <i>.broken</i> in its name;",
               "the Regex builders' prepared texts in <i>userdata/cache/regex_engine</i>, so "
               "they open faster (made from this tool's own data);",
               "your build's items equipped here in <i>userdata/pob</i> (Path of Building, "
               "above), and, only with Save panel pictures on, Runeshape panel and "
               "Ritual window pictures "
               "in <i>userdata/ocr_debug</i> (Screen, above);",
               "a database copy in <i>userdata/backups</i> before each history import, "
               "Rebuild's Apply, a catch-up at start that adds runs, and database upgrade "
               "(the newest 5 are kept), and one before an Undo of a catch-up;",
               "Currency Exchange prices of your league in <i>userdata/price_cache</i> (deleted "
               "after 24 hours);",
               "item icons in <i>userdata/icon_cache</i> (at most 20 MB), and picture links "
               "from Search results in <i>userdata/icon_links.json</i> (a unique's name or a "
               "base type and its picture link, at most 600 of each; no seller, price or other "
               "item data); RePoE-fork's picture paths in <i>userdata/item_pictures.json</i> "
               "(written by Update item names);",
               "<i>trade_rate_limits.log</i> (the trade site's rate-limit answers of the last "
               "2000 requests, and those from 2 minutes around a refusal, at most 3000: when, which kind of request (search, fetch or list, without its "
               "league, ids or query) and which of your clicks or key presses sent it, "
               "whether it got an answer, limits, hit counts and wait times, whether the "
               "connection used IPv4 or IPv6 (never the address) and, for a refused request, "
               "which server answered, the names of the headers it sent (never their values "
               "or any cookie), the site's whole error answer (its code and message) and how "
               "long the site made this tool wait, how many filters a search had, and for a "
               "fetch how many listings it asked for and how many came back; no "
               "queries, items, prices or sellers);",
               "<i>trade_rate_state.json</i> (when this tool's last trade requests went out and "
               "any wait the site imposed, so a restart keeps to the limits; times only);",
               "the trade site's lists in <i>userdata/trade_data</i> when you click Update "
               "trade data (read on the first price check, to match the item's lines to the "
               "trade site's), and the list each one replaced (<i>.prev.json</i>);",
               "after Update item names, the names in <i>userdata/currency_names.json</i> plus, "
               "in <i>userdata/name_update</i>, which item ids traded in each exchange hour (ids "
               "only, no prices), so the next update downloads only new hours;",
               "your saved regexes (name, note, regex) in <i>userdata/regex.json</i>;",
               "only when you click Install in Settings → Browser extension: the helper's "
               "start file and Chrome's description of it in <i>userdata/browser_host</i> "
               "(Remove deletes them), and <i>browser_host.log</i>: fixed lines when the "
               "helper refused a caller or dropped a message, never what a message held, at "
               "most about 64 KB;",
               "item lines you match to a trade stat by hand in the price window (the line's "
               "text with numbers as #, the stat id) in <i>userdata/stat_matches.json</i>;",
               "areas the log shows that this tool can't place yet (area id, name and level "
               "from the game's lines, when first seen, how often; never chat or player names) "
               "in <i>userdata/unknown_areas.json</i>;",
               "<i>error.log</i>: this tool's own error messages (why it couldn't start, a "
               "setting that was reset to its default, tracking errors, and once per run a "
               "report of which part of this tool was busy if it used more than half a CPU "
               "core for 30 seconds, with the main window's page, tab, theme, size and state), "
               "at most about 200 KB; no chat, clipboard or network data;",
               "<i>crash.log</i>: if this tool itself crashes, the date, its version and "
               "where in its own code each of its threads was (file names, line numbers and "
               "function names only), written by Python's fault handler; the run's start line "
               "is removed again when it ends normally; at most about 200 KB; never item, "
               "clipboard, chat or network text;",
               "<i>updates</i>: an installer you chose to download from the About page, until "
               "the next check removes it after the update;",
               "<i>moved.json</i>: once, when the installed copy first starts, which folder its "
               "data was copied from (a copy: the old folder is never changed or deleted), "
               "after a backup in <i>backups</i>.")
         + _p("In <i>samples</i>, only on your choice:")
         + _ul("Only if you turn on Settings → Format check (off normally): each Search's "
               "listings (item data, price, listed time, buyout fee; no seller names, whispers, "
               "stash names or notes) in <i>samples/trade_fetch</i>, the newest 100 kept.",
               "Only when you click Save item text in the price window (shown when an item has "
               "text this tool doesn't recognise): that item's copied text, as already read on "
               "the key press, in <i>samples/items/unrecognised</i>.")),
        ("Start with Windows", "Off unless ticked", True,
         f"Off unless you tick it in Settings. Then one entry, <i>{escape(APP_NAME)}</i>, is "
         "added to your user's startup list (registry: "
         "HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run) that starts the "
         "installed program (or, from source, Python with this tool); unticking removes it, "
         "and so does the uninstaller."),
        ("Browser extension helper", "Only when you click Install", True,
         "Only when you click Install in Settings → Browser extension: one registry entry per "
         "browser for your Windows user, naming the helper's description in "
         "<i>userdata/browser_host</i> (HKCU\\Software\\Google\\Chrome\\NativeMessagingHosts"
         "\\windhover.trade_bridge and HKCU\\Software\\Microsoft\\Edge\\NativeMessagingHosts"
         "\\windhover.trade_bridge; Brave reads Chrome's). No administrator rights; Remove "
         "deletes both, and so "
         "does the uninstaller. With Start with Windows, these are the only registry entries "
         "this tool writes."),
        ("Discord status", "Only if you turn it on", True,
         _p("Off by default (Settings → Discord). Turned on, this tool shows your game in your "
            "Discord status: the parts you tick: the level and class of the character you "
            "play, from its last level-up line (only the names in My characters; which one "
            "you play is the last of them a level-up, a death or your own local chat line "
            "names, only the speaker's name is looked at, never the text; or your pick in the "
            "tray menu's Playing as), the "
            "area's name from its loading screen (in a map with its area level from the log, "
            "and, if you tick it, this session's map count), how long the play session has "
            "run (Discord "
            "counts the time itself from its start) and a link button to this tool's "
            "releases page.")
         + _p("It talks only to the Discord app on this PC, through Discord's local named pipe "
              "(<i>discord-ipc</i>; no network, no account, no password), and uses only what "
              "this tool already reads from Client.txt: nothing more is read for it, and "
              "nothing is ever sent to the game. It is updated only when that changes (an "
              "area change, a level-up or a new map), never on a timer, and cleared when you turn it "
              "off, when the game closes and when this tool quits. If Discord isn't running "
              "nothing happens: it is tried again at the next change, with no message.")),
        ("Only one copy", "This PC only", True,
         "A lock file in <i>userdata</i> and a local named pipe (this PC and your Windows user "
         "only, no network) make sure only one copy runs; starting it again opens this window "
         "instead. The browser extension's helper writes its messages to the same pipe, and "
         "the installer and uninstaller ask a running copy through it to close before they "
         "change its files; anything else written to it closes the connection."),
    )),
)

SUMMARIES = {
    # one sentence per entry, shown first; the full text above stays behind "Details" (v0.34.2)
    "Game log (Client.txt)":
        "Read continuously and read-only, to track maps, time, deaths and level-ups. Chat and "
        "server IP addresses are never stored; of other players only the names in level-up "
        "lines, so you can find your own characters.",
    "Windows":
        "Only the front window's title and type, every 0.25 s, to know whether the game is in "
        "front, and whether the taskbar is light or dark, for the tray icon; the game window "
        "and process are never touched.",
    "Keyboard":
        "A hook only while the game is in front that reacts to this tool's hotkeys alone; and "
        "while the Runeshape prices or the Ritual prices are shown, any new key press closes them: Windows sends the "
        "tool every key for that, and none is ever recorded.",
    "Mouse":
        "Only whether the left button was pressed, while one of this tool's small windows is "
        "open, so a click outside closes it; and, while the Runeshape prices or the Ritual prices are shown, the "
        "mouse position and whether a button was pressed.",
    "Clipboard (read)":
        "Read exactly once per press of the price check or build comparison key, or of "
        "Ctrl+Alt+C while loot mode is on; never in the background.",
    "Path of Building":
        "Your builds folder is read when the Build page needs it; PoB runs only for a "
        "comparison or Recalculate, with its writes, network and updater switched off.",
    "Input to the game":
        "One action per hotkey press while the game is in front: /hideout or one item copy "
        "(also Ctrl+Alt+C in loot mode); never from a timer or the log.",
    "Clipboard (written)":
        "A regex or the Unknown areas list goes on the clipboard only when you click it or "
        "Copy, an item's text only when you click Copy for PoB on a trade listing; never "
        "pasted or typed into the game.",
    "Network":
        "Right after your press or click: GGG's trade site (its own search, as other "
        "price-check tools use; not an official API) and price files, and the community sites "
        "for item names and pictures. By itself only the update check on GitHub, at start and "
        "every 10 minutes; you can turn it off in About.",
    "Files written":
        "Only in this tool's userdata folder, plus samples/ when you turn on Format check or "
        "click Save item text.",
    "Start with Windows":
        "One entry in your user's startup list, only while you have it ticked.",
    "Browser extension":
        "Only if you install it: listings of a search this tool opened, and the one listing "
        "whose Compare or Copy for PoB button you click; it sends no request, never clicks "
        "the site and never reads cookies.",
    "Browser extension helper":
        "Two registry entries for your user (Chrome's, which Brave also reads, and Edge's), "
        "only after you click Install.",
    "Discord status":
        "Only if you turn it on: the level, class, area (and map level and count) and play "
        "time you tick, to the Discord "
        "app on this PC through its local connection, when they change; never to the game.",
    "Only one copy":
        "A lock file and a local named pipe keep a second copy from starting.",
}

GLANCE = (   # the strip on top: what, verdict, active
    ("Game log", "Read-only", True),
    ("Clipboard", "Once per key press", True),
    ("Screen", "Runeshape and Ritual checks only", False),
    ("Network", "Your clicks, and the update check", True),
    ("Input to the game", "Only on your key press", True),
)

TITLE_WIDTH = 200
TEXT_WIDTH = 980


class _Entry(QWidget):
    """One entry: its name and verdict on the left; on the right a sentence and, behind
    Details, the full text."""

    def __init__(self, what: str, verdict: str, active: bool, text: str):
        super().__init__()
        self.what = what
        self.title = title = kit.text(what, "", "strong", wrap=True)
        verdict_label = kit.text(verdict, "accent" if active else "muted", "small", wrap=True)
        left = QWidget()
        left.setFixedWidth(TITLE_WIDTH)
        left.setLayout(kit.vbox(title, verdict_label, None, spacing=4))
        summary = SUMMARIES.get(what, "")
        self.summary = kit.text(summary or text, "", "body", wrap=True)
        self.summary.setTextFormat(Qt.TextFormat.RichText if not summary else Qt.TextFormat.PlainText)
        self.details = kit.text(text, "help", "small", wrap=True)
        self.details.setTextFormat(Qt.TextFormat.RichText)
        self.details.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.details.hide()
        self.toggle = kit.button("Details ▸", "link")
        self.toggle.clicked.connect(lambda: self.set_open(not self.is_open()))
        if not summary:   # (showing it before it has a parent would flash a window)
            self.toggle.hide()
        right = kit.vbox(self.summary, kit.hbox(self.toggle, None), self.details, None,
                         spacing=6)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(24)
        row.addWidget(left, 0, Qt.AlignmentFlag.AlignTop)
        row.addLayout(right, 1)

    def event(self, event) -> bool:
        # the name and the sentence on one baseline (different fonts)
        if event.type() in (QEvent.Type.Polish, QEvent.Type.StyleChange, QEvent.Type.Show):
            kit.align_baselines([self.title, self.summary])
        return super().event(event)

    def is_open(self) -> bool:
        return not self.details.isHidden()

    def set_open(self, shown: bool) -> None:
        if self.toggle.isHidden():   # no summary: the full text is the entry
            return
        self.details.setVisible(shown)
        self.toggle.setText("Hide details ▾" if shown else "Details ▸")


class ReadsPage(QWidget):
    live = False

    def __init__(self, app=None):
        super().__init__()
        self.all_details = kit.button("Show all details", "quiet")
        self.all_details.clicked.connect(self._toggle_all)
        header = kit.PageHeader("What this tool reads")
        header.add_right(self.all_details)

        tiles = []
        for what, verdict, active in GLANCE:
            tile, col = kit.panel(kit.text(what, "muted", "label"),
                                  kit.text(verdict, "accent" if active else "", "strong"),
                                  spacing=4)
            tile.setMinimumWidth(150)
            tiles.append(tile)
        intro = kit.text("Everything this tool looks at, sends or writes, and when. Each entry "
                         "says it in one sentence; Details has the full text.", "help", "body",
                         wrap=True)

        body = QWidget()
        body.setMaximumWidth(TEXT_WIDTH)
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 10, 0)
        col.setSpacing(16)
        col.addWidget(intro)
        col.addWidget(kit.FlowBox(*tiles, spacing=12, line_spacing=12))
        self.entries: list[_Entry] = []
        for section, items in READS:
            inner = QVBoxLayout()
            inner.setSpacing(14)
            inner.addWidget(kit.Heading(section))
            for i, (what, verdict, active, text) in enumerate(items):
                if i:
                    inner.addWidget(kit.divider())
                entry = _Entry(what, verdict, active, text)
                self.entries.append(entry)
                inner.addWidget(entry)
            col.addWidget(kit.Panel(inner))
        self.credit = kit.LinkText(regex_credit())
        col.addWidget(self.credit)
        col.addWidget(kit.text(NOT_AFFILIATED, "help", "small", wrap=True))
        col.addStretch(1)
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(body, 1)
        row.addStretch(0)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        page_column(self, header).addWidget(scroll, 1)

    def _toggle_all(self) -> None:
        shown = not all(e.is_open() for e in self.entries if not e.toggle.isHidden())
        for entry in self.entries:
            entry.set_open(shown)
        self.all_details.setText("Hide all details" if shown else "Show all details")

    def refresh(self) -> None:
        pass
