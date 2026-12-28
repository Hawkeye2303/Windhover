"""The browser extension (extension/, the maintainer's prompt of 2026-12-10): its manifest, that its
code makes no requests and touches no cookies, and its strict message format, run in Qt's
own JavaScript engine (QJSEngine; no Node.js needed). docs/tos-audit-trade-extension.md.
"""
import base64
import hashlib
import json
import re
import unittest
from pathlib import Path

from windhover.browser import messages
from windhover.pricing import trade

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "extension"
EXPECTED_ID = "effgooeklckonhfgdcfkcnaobadhgdld"
PAGE = "https://www.pathofexile.com/trade2/search/poe2/*"
MARKER = "Mk3r-_aZ09QwErTyUiOpAs"
"""A marker of the form the app issues (browser/inbox.py new_marker)."""

try:
    from PySide6.QtQml import QJSEngine
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover (the .venv has PySide6)
    QJSEngine = None


def manifest() -> dict:
    return json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))


def scripts() -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(EXT.glob("*.js"))}


def extension_id(key_b64: str) -> str:
    """Chrome's id of an extension with this public key: the SHA-256 of the key's DER bytes,
    its first 32 hex digits written with the letters a-p."""
    digest = hashlib.sha256(base64.b64decode(key_b64)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def format_spec() -> dict:
    text = (EXT / "clean.js").read_text(encoding="utf-8")
    start = text.index("export const FORMAT = ") + len("export const FORMAT = ")
    end = text.index("};", start) + 1
    return json.loads(text[start:end])


def code_of(line: str) -> str:
    """A line without its // comment (comments may name what the code never does); a line
    with an address keeps everything."""
    return line if "://" in line else line.split("//", 1)[0]


class ManifestTests(unittest.TestCase):
    def test_manifest_v3_with_only_two_permissions(self):
        m = manifest()
        self.assertEqual(m["manifest_version"], 3)
        self.assertEqual(sorted(m["permissions"]), ["nativeMessaging", "storage"])
        for key in ("host_permissions", "optional_permissions", "optional_host_permissions",
                    "externally_connectable", "web_accessible_resources", "content_security_policy"):
            self.assertNotIn(key, m)

    def test_runs_only_on_the_trade2_pages(self):
        scripts_ = manifest()["content_scripts"]
        self.assertEqual([s["matches"] for s in scripts_], [[PAGE], [PAGE]])
        page, relay = scripts_
        self.assertEqual(page["js"], ["page.js"])
        self.assertEqual(page["world"], "MAIN")
        self.assertEqual(page["run_at"], "document_start")
        self.assertEqual(relay["js"], ["buttons.js", "relay.js"])   # the buttons first
        self.assertNotIn("world", relay)
        self.assertTrue(all(s.get("all_frames") is False for s in scripts_))

    def test_nothing_on_any_other_site_or_trade_page(self):
        # v0.74.3: PoE1's /trade/, the PoE2 exchange and every other site get nothing.
        m = manifest()
        text = json.dumps(m)
        self.assertNotIn("<all_urls>", text)
        self.assertNotIn("/trade/", text)
        self.assertNotIn("exchange", text)
        matches = {p for s in m["content_scripts"] for p in s["matches"]}
        self.assertEqual(matches, {PAGE})
        for key in ("exclude_matches", "include_globs", "match_about_blank",
                    "match_origin_as_fallback"):
            self.assertTrue(all(key not in s for s in m["content_scripts"]), key)

    SIZES = (16, 24, 32, 48, 128)

    def test_the_toolbar_icon_is_grey_by_default(self):
        action = manifest()["action"]
        self.assertEqual(action["default_icon"],
                         {str(n): f"icons/icon-grey-{n}.png" for n in self.SIZES})
        self.assertIn("active only on the Path of Exile 2 trade site", action["default_title"])
        self.assertEqual(manifest()["icons"], {str(n): f"icons/icon-{n}.png" for n in self.SIZES})

    @unittest.skipIf(QJSEngine is None, "needs PySide6")
    def test_every_icon_is_the_logo_at_its_size_on_transparent(self):
        """1.0.8.5: every size is the app's full logo (the W of the kestrel), no longer the
        16 px diamond; tools/logo/extension_icons.py writes them. Each is n x n, transparent
        in its corners, gold (or grey) where drawn, and the gold and grey ones the same shape."""
        from PySide6.QtGui import QImage
        QApplication.instance() or QApplication([])
        for n in self.SIZES:
            gold = QImage(str(EXT / "icons" / f"icon-{n}.png"))
            grey = QImage(str(EXT / "icons" / f"icon-grey-{n}.png"))
            self.assertEqual((gold.width(), gold.height(), grey.width(), grey.height()), (n,) * 4)
            for x, y in ((0, 0), (n - 1, 0), (0, n - 1), (n - 1, n - 1)):
                self.assertEqual(gold.pixelColor(x, y).alpha(), 0, (n, x, y))
            drawn = [(x, y) for y in range(n) for x in range(n) if gold.pixelColor(x, y).alpha() > 200]
            self.assertTrue(drawn, n)
            c = gold.pixelColor(*drawn[0])
            for got, want in zip((c.red(), c.green(), c.blue()), (0xd6, 0xb2, 0x75)):
                self.assertLessEqual(abs(got - want), 2, n)   # the logo's gold
            self.assertEqual(drawn, [(x, y) for y in range(n) for x in range(n)
                                     if grey.pixelColor(x, y).alpha() > 200], n)
        # the W: the centre column is empty under the head and solid at the point (the old
        # diamond was solid across its middle)
        icon16 = QImage(str(EXT / "icons" / "icon-16.png"))
        self.assertEqual([icon16.pixelColor(x, 14).alpha() > 200 for x in (6, 7, 8, 9)],
                         [False, True, True, False])                    # the point
        self.assertEqual([icon16.pixelColor(x, 8).alpha() for x in range(5, 11)], [0] * 6)   # hollow

    def test_every_icon_file_is_used_and_every_used_icon_exists(self):
        """No old icon left behind (1.0.8.5): each file in icons/ is named by the manifest, the
        worker's toolbar switch, the popup's header or is the source of buttons.js's mark."""
        texts = "".join((EXT / n).read_text(encoding="utf-8")
                        for n in ("manifest.json", "background.js", "popup.html"))
        used = set(re.findall(r"icons/[\w.-]+", texts)) | {"icons/logo.svg", "icons/mark-14.png"}
        files = {f"icons/{p.name}" for p in (EXT / "icons").iterdir()}
        self.assertEqual(files, used)
        for n in self.SIZES:
            self.assertIn(f'{n}: "icons/icon-{n}.png"', texts)       # on a trade tab
            self.assertIn(f'{n}: "icons/icon-grey-{n}.png"', texts)  # elsewhere
        self.assertIn('src="icons/icon-24.png" srcset="icons/icon-24.png 1x, icons/icon-48.png 2x"',
                      texts)   # the popup's header: the same logo, sharp at 1x and 2x

    def test_the_key_gives_the_fixed_id(self):
        self.assertEqual(extension_id(manifest()["key"]), EXPECTED_ID)

    def test_no_private_key_in_the_repository(self):
        for path in EXT.rglob("*"):
            if path.is_file() and path.suffix in (".pem", ".key", ".crx"):
                self.fail(f"{path}: no key files in the extension folder")
            if path.is_file() and path.suffix in (".js", ".json", ".html", ".css"):
                self.assertNotIn("PRIVATE KEY", path.read_text(encoding="utf-8"))

    def test_the_description_fits_the_store_limit(self):
        self.assertLessEqual(len(manifest()["description"]), 132)


class NoRequestTests(unittest.TestCase):
    """The extension never sends a request, never clicks or loads anything, never reads
    cookies and never stores anything on disk."""

    FORBIDDEN = (
        (r"\bfetch\s*\(", "fetch()"),
        (r"new\s+XMLHttpRequest", "XMLHttpRequest"),
        (r"\.send\s*\(", "XMLHttpRequest.send"),
        (r"\.open\s*\(", "XMLHttpRequest.open / window.open"),
        (r"sendBeacon", "navigator.sendBeacon"),
        (r"\bWebSocket\b", "WebSocket"),
        (r"\bEventSource\b", "EventSource"),
        (r"importScripts", "importScripts"),
        (r"\bimport\s*\(", "dynamic import"),
        (r"\.click\s*\(", "a click"),
        (r"dispatchEvent", "a synthetic event"),
        (r"\.submit\s*\(", "a form submit"),
        (r"location\.(assign|replace|reload|href\s*=)", "navigation"),
        (r"document\.cookie", "cookies"),
        (r"chrome\.cookies", "cookies"),
        (r"chrome\.webRequest", "webRequest"),
        (r"chrome\.(scripting|windows|downloads|debugger|history)\b", "tab or page control"),
        (r"chrome\.tabs\.(?!query\()", "tab control (only the popup's tabs.query is read)"),
        (r"chrome\.storage\.(local|sync|managed)", "storage on disk"),
        (r"\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|\bcaches\b", "web storage"),
        (r"\beval\s*\(|new\s+Function\b", "eval"),
        (r"innerHTML|outerHTML|insertAdjacentHTML|document\.write", "HTML injection"),
        (r"createElement\s*\(", "new elements (images and scripts load things)"),
        (r"attachShadow|MutationObserver|querySelector|getAttribute",
         "the page's markup (only buttons.js, by the narrow rule: NarrowRuleTests)"),
        (r"setInterval\s*\(", "a repeating timer"),
        (r"\bhttp://", "plain http"),
    )
    PASS_THROUGH = {
        "      const answer = pageFetch.apply(this, arguments);   // the page's own call, unchanged",
        "    return pageOpen.apply(this, arguments);   // the page's own call, unchanged",
        "    return pageSend.apply(this, arguments);   // the page's own call, unchanged",
    }

    def test_no_request_making_or_page_changing_calls(self):
        found = []
        for name, source in scripts().items():
            for n, line in enumerate(source.splitlines(), 1):
                code = code_of(line)
                if (name, code.strip()) in NarrowRuleTests.MARKUP_LINES:
                    continue   # the narrow rule's own lines, checked one by one below
                for pattern, what in self.FORBIDDEN:
                    if re.search(pattern, code):
                        found.append(f"{name}:{n}: {what}: {line.strip()}")
        self.assertEqual(found, [])

    def test_the_only_tab_call_is_the_popups_active_tab_query(self):
        # v0.74.3: the popup reads the active tab's id (no address without the "tabs"
        # permission) to ask the service worker whether it is an open trade page.
        uses = [(name, code_of(line).strip()) for name, source in scripts().items()
                for line in source.splitlines() if "chrome.tabs" in code_of(line)]
        self.assertEqual(uses, [("popup.js", "chrome.tabs.query({ active: true, "
                                             "currentWindow: true }).then((tabs) => {")])

    def test_the_page_calls_are_only_passed_through(self):
        source = scripts()["page.js"]
        calls = [line for line in source.splitlines()
                 if ".apply(this, arguments)" in code_of(line)]
        self.assertEqual(set(calls), self.PASS_THROUGH)
        self.assertEqual(len(calls), 3)
        # the answers are read from a copy, after they arrived
        self.assertIn("response.clone().text()", source)
        self.assertIn('addEventListener("load"', source)

    def test_only_https_trade_site_addresses(self):
        for name, source in scripts().items():
            for url in re.findall(r"https?://[^\s\"'`)]+", source):
                self.assertTrue(url.startswith("https://www.pathofexile.com"), f"{name}: {url}")

    def test_modules_import_only_the_extensions_own_files(self):
        for name, source in scripts().items():
            for target in re.findall(r"^\s*import .* from \"([^\"]+)\"", source, re.M):
                self.assertTrue(target.startswith("./") and (EXT / target).is_file(),
                                f"{name} imports {target}")

    def test_the_popup_loads_nothing_from_outside(self):
        html = (EXT / "popup.html").read_text(encoding="utf-8")
        for ref in re.findall(r'(?:src|href)="([^"]+)"', html):
            self.assertFalse("//" in ref or ref.startswith("http"), ref)
            self.assertTrue((EXT / ref).is_file(), ref)

    def test_messages_are_only_accepted_from_the_page_and_the_popup(self):
        bg = scripts()["background.js"]
        self.assertIn("sender.id === chrome.runtime.id", bg)
        self.assertIn("sender.url.startsWith(PAGE_START)", bg)
        self.assertIn("sender.frameId === 0", bg)
        relay = scripts()["relay.js"]
        self.assertIn("event.source !== window", relay)
        self.assertIn("event.origin !== ORIGIN", relay)

    def test_live_search_pages_are_never_passed_on(self):
        self.assertIn("isLivePath(m.path)", scripts()["background.js"])
        self.assertIn("isLivePath(path)", scripts()["background.js"])   # nor clicked


class NarrowRuleTests(unittest.TestCase):
    """The narrow rule (CLAUDE.md section 1, the user's decision of 2026-12-18): "The extension
    may add its own small, clearly marked buttons to listing rows. It never clicks, submits or
    changes the site's own elements, and never reads item data from the page's markup: item
    data only comes from the JSON the page already loaded. It reads a row's listing id only
    to attach its buttons." Exactly these lines touch the page's markup, all in buttons.js;
    NoRequestTests forbids the same calls everywhere else."""

    MARKUP_LINES = {
        ("buttons.js", "const observer = new MutationObserver(() => schedule());"),
        ("buttons.js", 'for (const row of document.querySelectorAll("[" + ID_ATTR + "]")) {'),
        ("buttons.js", "const id = row.getAttribute(ID_ATTR);"),
        ("buttons.js", "const tools = document.createElement(TAG_NAME);"),
        ("buttons.js", 'const root = tools.attachShadow({ mode: "closed" });'),
        ("buttons.js", 'const style = document.createElement("style");'),
        ("buttons.js", 'const mark = document.createElement("span");'),
        ("buttons.js", 'const button = document.createElement("button");'),
        ("buttons.js", 'const label = document.createElement("span");'),
        ("buttons.js", 'const flash = document.createElement("span");'),
        ("buttons.js", 'const status = document.createElement("span");'),
        # 1.0.8.4: under the site's own buttons (which elements only)
        ("buttons.js", 'const own = row.querySelectorAll("button");'),
        ("buttons.js", "let line = last.parentNode;"),
        ("buttons.js", "while (line && line !== row && !line.contains(other)) line = line.parentNode;"),
        ("buttons.js", "if (line) line.after(tools);"),
        ("buttons.js", "else row.append(tools);"),
        ("buttons.js", "if (ours && row.contains(ours)) continue;"),
        ("buttons.js", "for (const tools of document.querySelectorAll(TAG_NAME)) tools.remove();"),
    }

    def source(self):
        return scripts()["buttons.js"]

    def code_lines(self):
        return [code_of(line).strip() for line in self.source().splitlines()
                if code_of(line).strip()]

    def test_every_markup_line_is_one_of_the_rules(self):
        for line in self.MARKUP_LINES:
            self.assertIn(line[1], self.code_lines(), line)
        self.assertIn('const ID_ATTR = "data-id";', self.code_lines())
        self.assertIn('const TAG_NAME = "windhover-tools";', self.code_lines())

    def test_a_row_is_only_read_for_its_id_and_given_our_element(self):
        """Its id, which of its elements are buttons (to put ours under them, 1.0.8.4),
        whether ours is still in it, and our element added."""
        uses = sorted(line for line in self.code_lines() if re.search(r"\brow\.", line))
        self.assertEqual(uses, ["const id = row.getAttribute(ID_ATTR);",
                                'const own = row.querySelectorAll("button");',
                                "else row.append(tools);",
                                "if (ours && row.contains(ours)) continue;"])

    def test_the_sites_buttons_are_only_located(self):
        """The site's buttons and the element around them: only where they are (parentNode,
        contains), never read further; the one write is ours inserted after that element."""
        site = ("own", "last", "other", "line")
        uses = sorted(line for line in self.code_lines()
                      if re.search(r"(?<!-)\b(%s)\b(?!-)" % "|".join(site), line))
        self.assertEqual(uses, sorted([
            'const own = row.querySelectorAll("button");',
            "if (own.length === 0) return null;",
            "const last = own[own.length - 1];",
            "const other = own.length > 1 ? own[own.length - 2] : last;",
            "let line = last.parentNode;",
            "while (line && line !== row && !line.contains(other)) line = line.parentNode;",
            "return line && line !== row ? line : null;",
            "const line = buttonLine(row);",
            "if (line) line.after(tools);"]))
        self.assertEqual(sorted(line for line in self.code_lines() if "parentNode" in line),
                         ["let line = last.parentNode;",
                          "while (line && line !== row && !line.contains(other)) line = line.parentNode;"])

    def test_nothing_of_the_page_is_read(self):
        reads = (r"\.textContent\b(?!\s*=)", r"innerText", r"\.value\b", r"dataset",
                 r"\.children\b|childNodes|firstChild|lastChild|nextSibling|previousSibling",
                 r"parentElement|closest\s*\(|getComputedStyle|getBoundingClientRect",
                 r"getSelection|navigator\.clipboard", r"\.src\b|\.href\b")
        for line in self.code_lines():
            for pattern in reads:
                self.assertIsNone(re.search(pattern, line), line)

    def test_only_our_own_elements_are_written(self):
        # setAttribute, textContent, className and disabled only on the elements made here
        ours = {"tools", "mark", "compare", "copy", "status", "style", "button", "label", "flash"}
        for line in self.code_lines():
            for m in re.finditer(r"(\w+)\.(setAttribute|textContent|className|disabled|"
                                 r"type|remove|append|after|before|prepend|replaceWith|"
                                 r"insertBefore|style)\b", line):
                if m.group(1) in ("row", "line"):
                    self.assertIn(line, ("else row.append(tools);", "if (line) line.after(tools);"))
                    continue   # our element added: the one write, checked above
                self.assertIn(m.group(1), ours | {"root"}, line)

    def test_a_click_stops_at_our_button(self):
        source = self.source()
        self.assertIn("event.preventDefault();", source)
        self.assertIn("event.stopPropagation();", source)
        listeners = re.findall(r"addEventListener\(\"(\w+)\"", source)
        self.assertEqual(listeners, ["click"])

    def test_the_mark_is_our_own_icon_and_loads_nothing(self):
        """1.0.8.4: the app's logo (the W of the kestrel), its own vector file bundled in the
        extension and written into the script: sharp at every screen scale, nothing loaded."""
        source = self.source()
        mark = re.search(r'const MARK = "data:image/svg\+xml;base64,([A-Za-z0-9+/=]+)";', source)
        self.assertIsNotNone(mark)
        logo = (EXT / "icons" / "logo.svg").read_bytes()
        # the script holds Windows' line ends; off Windows Git checks the file out without them
        self.assertEqual(base64.b64decode(mark.group(1)).replace(b"\r\n", b"\n"),
                         logo.replace(b"\r\n", b"\n"))
        # 1.0.8.5: at 1x the pixel-tuned 14 px drawing of the same logo
        mark1x = re.search(r'const MARK_1X = "data:image/png;base64,([A-Za-z0-9+/=]+)";', source)
        self.assertIsNotNone(mark1x)
        self.assertEqual(base64.b64decode(mark1x.group(1)), (EXT / "icons" / "mark-14.png").read_bytes())
        self.assertEqual(logo, (ROOT / "src" / "windhover" / "ui" / "assets" / "logo.svg").read_bytes())
        self.assertNotIn(b"href", logo)   # no link out of the drawing
        self.assertEqual(re.findall(r"url\(([^)]*)\)", source),
                         ['"${MARK}"', '"${MARK_1X}"', '"${MARK}"'])   # only our two embedded

    def test_only_single_shot_timers(self):
        """The pass after the page's changes, and a click's label returning (1.0.8.4)."""
        self.assertEqual(len(re.findall(r"setTimeout\s*\(", self.source())), 2)
        self.assertNotIn("setInterval", self.source())


class FormatTests(unittest.TestCase):
    def test_item_keys_are_the_apps_plus_the_weighted_sum(self):
        # veiledMods: only from the app's own searches (1.0.16.40)
        self.assertEqual(set(format_spec()["item_keys"]),
                         set(trade.ITEM_KEYS) - {"veiledMods"} | {"pseudoMods"})

    def test_socketed_keys_are_the_apps(self):
        self.assertEqual(set(format_spec()["socketed_keys"]), set(trade.SOCKETED_KEYS))
        self.assertEqual(set(format_spec()["granted_keys"]), set(trade.GRANTED_KEYS))

    def test_the_limits(self):
        f = format_spec()
        self.assertEqual(f["host"], "windhover.trade_bridge")
        self.assertEqual(f["origin"], "https://www.pathofexile.com")
        self.assertEqual(f["page_prefix"], "/trade2/search/poe2/")
        self.assertLessEqual(f["max_message"], 1 << 20)
        self.assertLessEqual(f["max_listings"], 20)


def fetch_entry(i: int = 0, **item) -> dict:
    """One fetch answer's entry with everything the site sends that must never leave."""
    return {
        "id": f"{i:064x}",
        "listing": {
            "method": "psapi", "indexed": "2026-12-10T10:00:00Z",
            "stash": {"name": "~b/o 1 div", "x": 3, "y": 4},
            "whisper": "@Seller Hi, I would like to buy your …",
            "whisper_token": "secret-token",
            "hideout_token": "eyJhbGciOiJIUzI1NiJ9.hideout-secret",
            "account": {"name": "Seller#1234", "lastCharacterName": "SomeChar",
                        "online": {"league": "Standard", "status": "afk"},
                        "language": "en_US", "realm": "poe2"},
            "price": {"type": "~b/o", "amount": 3, "currency": "divine"},
            "fee": 12,
        },
        "item": {"name": "Gale Grip", "typeLine": "Sirenscale Gloves", "baseType":
                 "Sirenscale Gloves", "rarity": "Rare", "ilvl": 80, "note": "~b/o 3 divine",
                 "verified": True, "id": "item-id", "league": "Standard",
                 "explicitMods": ["+57 to maximum Energy Shield"],
                 "pseudoMods": ["Sum: 123"], **item},
    }


GRANTED_GEM = {
    # A unique's granted skill gem as the site sends it in socketedItems (the first test's
    # spear, 2026-12-10): its description nests nine levels below the item.
    "realm": "poe2", "verified": True, "icon": "https://web.poecdn.com/gem.png",
    "league": "Standard", "name": "", "typeLine": "Some Throw", "baseType": "Some Throw",
    "frameType": 4, "secDescrText": "Hurl it.",
    "gemTabs": [{"name": "Some Throw", "pages": [
        {"skillName": "Some Throw"},
        {"properties": [{"name": "Attack Damage", "values": [["232%", 0]],
                         "displayMode": 0}],
         "stats": ["Explosion radius is 2 metres"], "skillName": "Explosion"}]}],
}
SOUL_CORE = {"icon": "https://web.poecdn.com/core.png", "typeLine": "Soul Core of Someone",
             "baseType": "Soul Core of Someone", "name": "", "frameType": 5, "socket": 0,
             "id": "core-id", "stackSize": 1, "socketedIcon": "https://web.poecdn.com/s.png",
             "explicitMods": [{"description": "Martial Weapon: 5% increased Attack Speed"}]}


def socketed_entry(i: int = 0) -> dict:
    return fetch_entry(i, rarity="Unique", sockets=[{"group": 0, "type": "rune"}],
                       socketedItems=[SOUL_CORE, GRANTED_GEM])


@unittest.skipIf(QJSEngine is None, "needs PySide6")
class CleanScriptTests(unittest.TestCase):
    """clean.js itself, run in Qt's JavaScript engine."""

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.engine = QJSEngine()
        ns = cls.engine.importModule(str(EXT / "clean.js"))
        assert not ns.isError(), ns.toString()
        cls.engine.globalObject().setProperty("clean", ns)

    def call(self, expression: str, **values):
        for name, value in values.items():
            self.engine.globalObject().setProperty(name, json.dumps(value))
        result = self.engine.evaluate(f"JSON.stringify({expression})")
        self.assertFalse(result.isError(), result.toString())
        text = result.toString()
        return None if text in ("undefined", "null") else json.loads(text)

    def listings(self, data, search_id="H4sIAAAA+/x=", league="Standard", marker=MARKER):
        return self.call("clean.buildListings(JSON.parse(data), JSON.parse(league), "
                         "JSON.parse(sid), JSON.parse(marker))", data=data, league=league,
                         sid=search_id, marker=marker)

    def test_only_listing_data_leaves(self):
        out = self.listings({"result": [fetch_entry()]})
        self.assertEqual(out["type"], "listings")
        self.assertEqual(out["v"], 1)
        listing = out["listings"][0]
        self.assertEqual(set(listing), {"id", "listing", "item"})
        self.assertEqual(listing["listing"], {
            "indexed": "2026-12-10T10:00:00Z",
            "price": {"type": "~b/o", "currency": "divine", "amount": 3},
            "fee": 12,
            "account": {"name": "Seller#1234", "online": {"status": "afk"}}})
        self.assertEqual(set(listing["item"]), {"name", "typeLine", "baseType", "rarity",
                                                "ilvl", "explicitMods", "pseudoMods"})
        text = json.dumps(out)
        for secret in ("whisper", "secret-token", "SomeChar", "stash", "note", "verified",
                       "language", "realm", "item-id", "hideout", "eyJhbGciOiJIUzI1NiJ9",
                       "method", "psapi", '"x"', '"y"'):
            self.assertNotIn(secret, text)

    def report(self, data, search_id="H4sIAAAA+/x=", league="Standard"):
        return self.call("(function () { var r = {}; clean.buildListings(JSON.parse(data), "
                         "JSON.parse(league), JSON.parse(sid), JSON.parse(marker), r); "
                         "return r; })()", data=data, league=league, sid=search_id,
                         marker=MARKER)

    def test_every_listing_left_out_has_a_reason(self):
        deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": 1}}}}}}}}
        entries = [fetch_entry(0), fetch_entry(1, properties=[deep]),
                   fetch_entry(2, name="x" * 2001), fetch_entry(3, explicitMods=["m"] * 201),
                   {"id": "bad id!", "item": {}}, {"id": "a" * 64}, {"gone": True},
                   fetch_entry(4)]
        self.assertEqual(self.report({"result": entries}), {
            "seen": 8, "passed": 2,
            "reasons": {"too_deep": 1, "text_too_long": 1, "list_too_long": 1, "no_id": 1,
                        "no_item": 1, "gone": 1}})
        self.assertEqual(self.report({"result": [fetch_entry(i) for i in range(23)]}),
                         {"seen": 23, "passed": 20, "reasons": {"over_count": 3}})
        self.assertEqual(self.report({"nothing": 1}),
                         {"seen": 0, "passed": 0, "reasons": {"no_result": 1}})

    def test_the_note_for_the_helper(self):
        note = self.call('clean.buildDropped("fetch", 10, 0, {too_deep: 10, "Seller#1": 3})')
        self.assertEqual(note, {"v": 1, "type": "dropped", "what": "fetch", "seen": 10,
                                "passed": 0, "reasons": {"too_deep": 10}})
        self.assertEqual(messages.clean(note), note)
        self.assertIsNone(self.call('clean.buildDropped("fetch", 3, 3, {})'))

    def test_a_unique_with_a_granted_gem_is_kept(self):
        # v0.74.2: the gem's gemTabs went past the nesting limit and dropped every listing.
        out = self.listings({"result": [socketed_entry(i) for i in range(3)]})
        self.assertIsNotNone(out)
        self.assertEqual(len(out["listings"]), 3)
        socketed = out["listings"][0]["item"]["socketedItems"]
        self.assertEqual(socketed, [
            {"socket": 0, "name": "", "typeLine": "Soul Core of Someone",
             "baseType": "Soul Core of Someone", "icon": "https://web.poecdn.com/core.png",
             "frameType": 5},
            {"name": "", "typeLine": "Some Throw", "baseType": "Some Throw",
             "icon": "https://web.poecdn.com/gem.png", "frameType": 4}])
        self.assertEqual(messages.clean(out), out)        # the host and the app take it
        self.assertEqual(trade._item_part(socketed_entry()["item"])["socketedItems"],
                         socketed)                         # as the app's own search keeps it

    def test_granted_skills_pass_with_only_their_words(self):
        """1.0.12.4: one skill, two, none; the icon, hash and anything nested stay behind."""
        def skill(text):
            return {"name": "Grants Skill", "values": [[text, 25]], "displayMode": 0,
                    "icon": "https://web.poecdn.com/skill.png", "domain": "skill",
                    "hash": "stat.skill.soulrend",
                    "gem": {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": 1}}}}}}}}}
        for texts in (["Level 18 Soulrend"], ["Level 18 Soulrend", "Shrapnel Trap"], []):
            with self.subTest(skills=texts):
                entry = fetch_entry(grantedSkills=[skill(t) for t in texts])
                out = self.listings({"result": [entry]})
                self.assertEqual(out["listings"][0]["item"]["grantedSkills"],
                                 [{"name": "Grants Skill", "values": [[t, 25]]} for t in texts])
                self.assertEqual(messages.clean(out), out)
                self.assertEqual(trade._item_part(entry["item"])["grantedSkills"],
                                 out["listings"][0]["item"]["grantedSkills"])
        for odd in (None, "text", 7, {"a": 1}):   # an odd field never costs the listing
            out = self.listings({"result": [fetch_entry(grantedSkills=odd)]})
            self.assertNotIn("grantedSkills", out["listings"][0]["item"])

    def test_the_app_reads_the_cleaned_listing_as_its_own(self):
        out = self.listings({"result": [fetch_entry()]})
        listing = trade.parse_listing(out["listings"][0])
        self.assertEqual(listing.amount, 3)
        self.assertEqual(listing.currency, "divine")
        self.assertTrue(listing.afk)
        self.assertTrue(listing.instant)
        self.assertEqual(listing.seller, "Seller#1234")
        self.assertEqual(listing.weight_sum, 123)
        self.assertEqual(listing.item_name, "Gale Grip")

    def test_odd_listings_stay_behind(self):
        huge = "x" * 2001
        deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": 1}}}}}}}}}
        data = {"result": [
            fetch_entry(1, descrText=huge),          # a string over the limit
            fetch_entry(2, properties=[deep]),       # too deep
            fetch_entry(3, explicitMods=["x"] * 201),  # too long a list
            {"id": "not hex!", "item": {}},          # a bad id
            {"gone": True},
            None,
            fetch_entry(4),
        ]}
        out = self.listings(data)
        self.assertEqual([l["id"] for l in out["listings"]], [f"{4:064x}"])

    def test_at_most_twenty_listings_and_one_megabyte(self):
        out = self.listings({"result": [fetch_entry(i) for i in range(30)]})
        self.assertEqual(len(out["listings"]), 20)
        big = {"result": [fetch_entry(i, flavourText="y" * 1990,
                                      explicitMods=["z" * 1990] * 200) for i in range(20)]}
        out = self.listings(big)
        self.assertLessEqual(len(json.dumps(out)), 1 << 20)
        self.assertLess(len(out["listings"]), 20)

    def test_a_bad_search_id_or_league_sends_nothing(self):
        data = {"result": [fetch_entry()]}
        self.assertIsNone(self.listings(data, search_id=""))
        self.assertIsNone(self.listings(data, search_id="bad id"))
        self.assertIsNone(self.listings(data, search_id=None))
        self.assertIsNone(self.listings(data, league=""))
        self.assertIsNone(self.listings(data, league="x" * 65))
        self.assertIsNone(self.listings({"no": "result"}))

    def test_a_search_answer(self):
        """Only its id and total, with the marker (feature/trade-site-compare: the page's
        ?q= and the query it sent no longer leave the browser)."""
        out = self.call(f"clean.buildSearch(JSON.parse(data), 'Standard', '{MARKER}')",
                        data={"id": "H4sIabc", "total": 42, "result": ["a"] * 100,
                              "inexact": False})
        self.assertEqual(out, {"v": 1, "type": "search", "league": "Standard",
                               "search_id": "H4sIabc", "total": 42, "marker": MARKER})
        self.assertIsNone(self.call(f"clean.buildSearch(JSON.parse(data), 'Standard', "
                                    f"'{MARKER}')", data={"id": "a b"}))
        self.assertIsNone(self.call("clean.buildSearch(JSON.parse(data), 'Standard', null)",
                                    data={"id": "H4sIabc", "total": 1}))

    def test_no_listings_without_a_marker(self):
        data = {"result": [fetch_entry()]}
        for marker in (None, "", "short", "x" * 65, "with space in it, oh no"):
            self.assertIsNone(self.listings(data, marker=marker), marker)
        self.assertEqual(self.report(data)["passed"], 1)

    def test_the_marker_in_the_address(self):
        key = format_spec()["marker_key"]
        self.assertEqual(key, "windhover-ask")
        for hash_, found in ((f"#{key}={MARKER}", MARKER), (f"#a=1&{key}={MARKER}", MARKER),
                             (f"{key}={MARKER}", MARKER), ("", None), ("#", None),
                             (f"#{key}=short", None), (f"#other={MARKER}", None),
                             (f"#{key}={MARKER}<script>", None)):
            self.assertEqual(self.call(f"clean.markerOf({json.dumps(hash_)})"), found, hash_)
        relay = scripts()["relay.js"]                 # relay.js reads it with the same rule
        self.assertIn(f'const MARKER_KEY = "{key}";', relay)
        self.assertIn("const MARKER = /^[A-Za-z0-9_-]{16,64}$/;", relay)
        self.assertEqual(format_spec()["marker_length"], [16, 64])

    def test_league_and_live_pages(self):
        self.assertEqual(self.call("clean.leagueOf('/trade2/search/poe2/Rise%20of%20X/H4sI')"),
                         "Rise of X")
        self.assertEqual(self.call("clean.leagueOf('/api/trade2/search/Standard')"), "Standard")
        self.assertEqual(self.call("clean.leagueOf('/api/trade2/search/poe2/HC%20X')"), "HC X")
        self.assertIsNone(self.call("clean.leagueOf('/trade2/exchange/poe2/Standard')"))
        self.assertTrue(self.call("clean.isLivePath('/trade2/search/poe2/S/abc/live')"))
        self.assertFalse(self.call("clean.isLivePath('/trade2/search/poe2/S/abc')"))


CHROME_STUB = """
var calls = [];
var chrome = {
  runtime: {
    id: "%s",
    getURL: function (p) { return "chrome-extension://%s/" + p; },
    onMessage: { addListener: function (f) { calls.push("listen"); } },
    onConnect: { addListener: function (f) { calls.push("listenConnect"); } },
    connectNative: function () { calls.push("connectNative"); throw new Error("no"); },
    sendMessage: function () { calls.push("sendMessage"); return Promise.resolve(); },
  },
  storage: { session: {
    get: function () { calls.push("session.get"); return Promise.resolve({}); },
    set: function () { calls.push("session.set"); return Promise.resolve(); } } },
  action: {
    setIcon: function () { calls.push("icon"); },
    setBadgeText: function () { calls.push("badge"); },
    setBadgeBackgroundColor: function () {},
    setTitle: function () {} },
};
var setTimeout = function () { return 0; };
var clearTimeout = function () {};
""" % (EXPECTED_ID, EXPECTED_ID)


class SocketedFormatTests(unittest.TestCase):
    def listings(self, socketed):
        entry = {"id": "a" * 64, "listing": {"account": {"name": "S#1", "online": None}},
                 "item": {"name": "X", "socketedItems": socketed}}
        return {"v": 1, "type": "listings", "league": "Standard", "search_id": "AbC",
                "marker": MARKER, "listings": [entry]}

    def test_only_the_apps_socketed_keys_pass(self):
        ok = self.listings([{"socket": 0, "typeLine": "Rune", "icon": "https://x/y.png"}])
        self.assertEqual(messages.clean(ok), ok)
        self.assertIsNone(messages.clean(self.listings([{"typeLine": "Gem", "gemTabs": []}])))
        self.assertIsNone(messages.clean(self.listings([{"id": "core-id"}])))
        self.assertIsNone(messages.clean(self.listings({"socket": 0})))
        self.assertIsNone(messages.clean(self.listings(["text"])))


@unittest.skipIf(QJSEngine is None, "needs PySide6")
class ServiceWorkerTests(unittest.TestCase):
    def test_it_loads_and_does_nothing_by_itself(self):
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        engine.installExtensions(QJSEngine.Extension.AllExtensions)
        stub = engine.evaluate(CHROME_STUB)
        self.assertFalse(stub.isError(), stub.toString())
        ns = engine.importModule(str(EXT / "background.js"))
        self.assertFalse(ns.isError(), ns.toString())
        calls = engine.evaluate("calls.join(',')").toString().split(",")
        # it listens and reads its memory-only state; it connects to nothing by itself
        self.assertIn("listen", calls)
        self.assertIn("session.get", calls)
        self.assertNotIn("connectNative", calls)
        self.assertNotIn("sendMessage", calls)

    def test_the_classic_scripts_parse(self):
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        for name in ("page.js", "buttons.js", "relay.js", "popup.js"):
            source = (EXT / name).read_text(encoding="utf-8")
            engine.globalObject().setProperty("src", source)
            result = engine.evaluate("new Function(src); 'ok'")
            self.assertEqual(result.toString(), "ok", f"{name}: {result.toString()}")


WORKER_STUB = """
var listener = null, connectListener = null, posted = [], replies = [], icons = [];
var natives = 0, closed = 0, helloAnswered = false;
var port = { onMessage: { addListener: function (f) { port.answer = f; } },
             onDisconnect: { addListener: function (f) { port.gone = f; } },
             postMessage: function (m) { posted.push(JSON.parse(JSON.stringify(m))); },
             disconnect: function () { closed += 1; } };
var chrome = {
  runtime: {
    id: "%s",
    getURL: function (p) { return "chrome-extension://%s/" + p; },
    onMessage: { addListener: function (f) { listener = f; } },
    onConnect: { addListener: function (f) { connectListener = f; } },
    connectNative: function (name) { natives += 1; port.name = name; return port; },
    getManifest: function () { return { version: "1.0.1.14" }; },
  },
  storage: { session: { get: function () { return Promise.resolve({}); },
                        set: function () { return Promise.resolve(); } } },
  action: { setBadgeText: function () {}, setBadgeBackgroundColor: function () {},
            setTitle: function () {},
            setIcon: function (d) { icons.push(d.tabId + " " + d.path[16]);
                                    return Promise.resolve(); } },
};
var setTimeout = function () { return 0; };
var clearTimeout = function () {};
var page = { id: "%s", tab: { id: 1 }, frameId: 0,
             url: "https://www.pathofexile.com/trade2/search/poe2/Standard/AbC123" };
var popup = { id: "%s", url: "chrome-extension://%s/popup.html" };
function openTab(id, url) {
  var p = { name: "trade-tab", listeners: [], refused: false, got: [],
            sender: { id: page.id, tab: { id: id }, frameId: 0, url: url || page.url },
            postMessage: function (m) { p.got.push(JSON.parse(JSON.stringify(m))); },
            onDisconnect: { addListener: function (f) { p.listeners.push(f); } },
            disconnect: function () { p.refused = true; } };
  connectListener(p);
  return p;
}
function closeTab(p) { p.listeners.forEach(function (f) { f(); }); }
""" % ((EXPECTED_ID,) * 5)


@unittest.skipIf(QJSEngine is None, "needs PySide6")
class WorkerDiagTests(unittest.TestCase):
    """background.js with a stand-in native port (v0.74.2): an answer like the first test's
    (uniques with a granted gem) reaches the port, and "What it saw" counts each step."""

    def worker(self, tab=True):
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        engine.installExtensions(QJSEngine.Extension.AllExtensions)
        self.assertFalse(engine.evaluate(WORKER_STUB).isError())
        ns = engine.importModule(str(EXT / "background.js"))
        self.assertFalse(ns.isError(), ns.toString())
        self.settle()
        if tab:                                   # the trade tab (id 1) is open
            engine.evaluate("var tab1 = openTab(1);")
            self.settle()
            engine.evaluate("posted.length = 0;")
        return engine

    def evaluate(self, engine, code):
        result = engine.evaluate(code)
        self.assertFalse(result.isError(), result.toString())
        self.settle()
        return result

    def posted(self, engine):
        return json.loads(engine.evaluate("JSON.stringify(posted)").toString())

    def test_the_version_is_told_once_and_only_when_the_helper_asks(self):
        """1.0.1.14: an older helper never asks ("ask_version"), so an older app never gets
        the version message; a helper that asks gets it once per connection."""
        engine = self.worker()
        self.evaluate(engine, 'port.answer({type: "status", app: true, accepted: 0});')
        self.assertEqual(self.posted(engine), [])                 # an older helper
        status = '{type: "status", app: true, accepted: 0, dropped: false, ask_version: true}'
        self.evaluate(engine, f"port.answer({status}); port.answer({status});")
        self.assertEqual(self.posted(engine),
                         [{"v": 1, "type": "version", "extension": "1.0.1.14"}])
        # the last trade tab goes (the connection closes), a new one opens: told again
        self.evaluate(engine, "closeTab(tab1); posted.length = 0;")
        self.evaluate(engine, "var fresh = {}; for (var k in port) fresh[k] = port[k]; "
                              "port = fresh; var tab2 = openTab(2);")
        self.evaluate(engine, "posted.length = 0;")   # its hello went out above
        self.evaluate(engine, f"port.answer({status});")
        self.assertEqual([m["type"] for m in self.posted(engine)], ["version"])

    def test_no_connection_without_a_trade_tab(self):
        # v0.74.3: connect when the first trade tab loads, disconnect when the last goes.
        engine = self.worker(tab=False)
        self.deliver(engine, {"popup": True, "ask": "check", "tabId": 7}, sender="popup")
        self.assertEqual(engine.evaluate("natives").toInt(), 0)
        self.assertEqual(self.popup(engine, tab=7),
                         {"trade": False, "text": "Active only on the Path of Exile 2 trade site"})
        self.evaluate(engine, "var a = openTab(1); var b = openTab(2);")
        self.assertEqual(engine.evaluate("natives").toInt(), 1)
        self.assertEqual([m["type"] for m in json.loads(
            engine.evaluate("JSON.stringify(posted)").toString())], ["hello", "hello"])
        self.assertEqual(json.loads(engine.evaluate("JSON.stringify(icons)").toString()),
                         ["1 icons/icon-16.png", "2 icons/icon-16.png"])
        self.assertTrue(self.popup(engine, tab=2)["trade"])
        self.evaluate(engine, "closeTab(a);")
        self.assertEqual(engine.evaluate("closed").toInt(), 0)   # tab 2 is still open
        self.evaluate(engine, "closeTab(b);")
        self.assertEqual(engine.evaluate("closed").toInt(), 1)   # the last one went
        self.assertEqual(json.loads(engine.evaluate("JSON.stringify(icons)").toString())[2:],
                         ["1 icons/icon-grey-16.png", "2 icons/icon-grey-16.png"])
        self.assertFalse(self.popup(engine, tab=2)["trade"])
        # a page answer arriving now connects to nothing
        self.deliver(engine, {"tag": "windhover-trade-bridge/1", "kind": "search",
                              "url": "/api/trade2/search/poe2/Standard",
                              "path": "/trade2/search/poe2/Standard",
                              "text": '{"id": "AbC", "total": 1}'})
        self.assertEqual(engine.evaluate("natives").toInt(), 1)

    def test_other_pages_cant_open_a_tab_port(self):
        engine = self.worker(tab=False)
        for url in ("https://www.pathofexile.com/trade/search/Standard",
                    "https://www.pathofexile.com/trade2/exchange/poe2/Standard",
                    "https://example.com/trade2/search/poe2/Standard"):
            self.evaluate(engine, f"var p = openTab(3, {json.dumps(url)});")
            self.assertTrue(engine.evaluate("p.refused").toBool(), url)
        self.assertEqual(engine.evaluate("natives").toInt(), 0)
        self.assertEqual(engine.evaluate("icons.length").toInt(), 0)

    @staticmethod
    def settle():
        for _ in range(5):
            QApplication.processEvents()

    def deliver(self, engine, message, sender="page"):
        engine.globalObject().setProperty("incoming", json.dumps(message))
        result = engine.evaluate(f"listener(JSON.parse(incoming), {sender}, "
                                 "function (a) { replies.push(JSON.parse(JSON.stringify(a))); })")
        self.assertFalse(result.isError(), result.toString())
        self.settle()

    def test_the_first_tests_answer_reaches_the_app(self):
        engine = self.worker()
        tag = "windhover-trade-bridge/1"
        self.deliver(engine, {"tag": tag, "kind": "diag",
                              "diag": {"kind": "seen", "api": "fetch", "how": "xhr",
                                       "status": 200, "type": ""}})
        answer = {"result": [socketed_entry(i) for i in range(10)]}
        self.deliver(engine, {"tag": tag, "kind": "fetch",
                              "url": "/api/trade2/fetch/" + ",".join(["a" * 64] * 10)
                                     + "?query=AbC123",
                              "path": "/trade2/search/poe2/Standard/AbC123",
                              "text": json.dumps(answer), "marker": MARKER})
        self.deliver(engine, {"tag": tag, "kind": "fetch", "url": "/api/trade2/fetch/a?query=X",
                              "path": "/trade2/search/poe2/", "text": "{}", "marker": MARKER})
        posted = json.loads(engine.evaluate("JSON.stringify(posted)").toString())
        self.assertEqual(engine.evaluate("port.name").toString(), "windhover.trade_bridge")
        self.assertEqual([m["type"] for m in posted], ["listings", "dropped"])
        self.assertEqual(len(posted[0]["listings"]), 10)
        self.assertEqual(posted[0]["marker"], MARKER)
        self.assertEqual(messages.clean(posted[0]), posted[0])
        self.assertEqual(posted[1], {"v": 1, "type": "dropped", "what": "fetch", "seen": 0,
                                     "passed": 0, "reasons": {"no_league": 1}})
        self.assertEqual(messages.clean(posted[1]), posted[1])
        reply = self.popup(engine)
        diag = reply["diag"]
        self.assertEqual(diag["seen"], {"fetch via xhr (200)": 1})
        self.assertEqual(diag["built"], {"listings": 1})
        self.assertEqual(diag["sent"], 1)
        self.assertEqual((diag["listingsSeen"], diag["listingsPassed"]), (10, 10))
        self.assertEqual(diag["dropped"], {"no_league": 1})
        self.assertEqual(reply["reasons"]["no_league"], "no league in the address")
        text = json.dumps(diag)
        self.assertNotIn("Seller#1234", text)            # counts and words only

    def popup(self, engine, tab=1):
        self.deliver(engine, {"popup": True, "ask": "get", "tabId": tab}, sender="popup")
        return json.loads(engine.evaluate("JSON.stringify(replies)").toString())[-1]

    def test_listings_left_out_are_shown_and_go_to_the_helpers_log(self):
        engine = self.worker()
        deep = {"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": 1}}}}}}}}
        answer = {"result": [fetch_entry(i, properties=[deep]) for i in range(10)]}
        self.deliver(engine, {"tag": "windhover-trade-bridge/1", "kind": "fetch",
                              "url": "/api/trade2/fetch/x?query=AbC123",
                              "path": "/trade2/search/poe2/Standard/AbC123",
                              "text": json.dumps(answer), "marker": MARKER})
        posted = json.loads(engine.evaluate("JSON.stringify(posted)").toString())
        self.assertEqual(posted, [{"v": 1, "type": "dropped", "what": "fetch", "seen": 10,
                                   "passed": 0, "reasons": {"too_deep": 10}}])
        engine.evaluate('port.answer({type: "status", app: true, accepted: 0, '
                        'dropped: false})')
        reply = self.popup(engine)
        self.assertEqual(reply["text"], "connected; 0 listings passed on; last answer: "
                                        "10 seen, 0 passed on: too deep (10)")
        self.assertEqual(reply["diag"]["last"], {"what": "fetch", "seen": 10, "passed": 0,
                                                 "reasons": {"too_deep": 10}})

    def test_off_and_live_tell_the_helper_nothing(self):
        engine = self.worker()
        page = {"tag": "windhover-trade-bridge/1", "kind": "fetch",
                "url": "/api/trade2/fetch/x?query=AbC123",
                "path": "/trade2/search/poe2/Standard/AbC123/live", "text": "{}",
                "marker": MARKER}
        self.deliver(engine, page)
        self.deliver(engine, {"popup": True, "ask": "set", "on": False, "tabId": 1},
                     sender="popup")
        self.deliver(engine, dict(page, path="/trade2/search/poe2/Standard/AbC123"))
        self.assertEqual([m["type"] for m in self.posted(engine)], ["hello"])   # no data
        self.assertEqual(engine.evaluate("closed").toInt(), 0)   # the buttons still use it
        self.assertEqual(self.popup(engine)["diag"]["dropped"], {"live": 1, "off": 1})
        self.deliver(engine, {"popup": True, "ask": "buttons", "on": False, "tabId": 1},
                     sender="popup")
        self.assertEqual(engine.evaluate("closed").toInt(), 1)   # both off: closed

    def test_a_page_windhover_didnt_ask_for_passes_nothing(self):
        """feature/trade-site-compare: an answer without a marker (relay.js's "unasked"
        count, or a page answer that came without one) reaches neither the helper nor its
        log; "What it saw" counts it."""
        engine = self.worker()
        tag = "windhover-trade-bridge/1"
        answer = json.dumps({"result": [fetch_entry(i) for i in range(4)]})
        self.deliver(engine, {"tag": tag, "kind": "unasked", "what": "fetch", "seen": 4})
        self.deliver(engine, {"tag": tag, "kind": "unasked", "what": "search", "seen": 0})
        self.deliver(engine, {"tag": tag, "kind": "fetch", "url": "/api/trade2/fetch/x?query=A",
                              "path": "/trade2/search/poe2/Standard/A", "text": answer})
        self.deliver(engine, {"tag": tag, "kind": "fetch", "url": "/api/trade2/fetch/x?query=A",
                              "path": "/trade2/search/poe2/Standard/A", "text": answer,
                              "marker": "forged marker!"})
        self.assertEqual(self.posted(engine), [])
        diag = self.popup(engine)["diag"]
        self.assertEqual(diag["dropped"], {"not_asked": 7})       # 4 + 1 + 1 + 1
        self.assertEqual((diag["listingsSeen"], diag["listingsPassed"]), (4, 0))

    def click(self, engine, action="compare", entry=None, sender="page"):
        """A row's button press (relay.js's message); the reply comes after the helper's
        answer to it. The helper's answer to the tab's hello comes first."""
        if not engine.evaluate("helloAnswered").toBool():
            self.evaluate(engine, 'helloAnswered = true; port.answer({type: "status", '
                                  'app: true, accepted: 0, dropped: false});')
        self.evaluate(engine, "replies.length = 0;")
        self.deliver(engine, {"tag": "windhover-trade-bridge/1", "kind": "click",
                              "action": action, "entry": entry or fetch_entry(0)},
                     sender=sender)

    def replies(self, engine):
        return json.loads(engine.evaluate("JSON.stringify(replies)").toString())

    def test_a_click_sends_that_one_listing_and_answers_after_the_helper(self):
        """feature/trade-site-compare: Compare and Copy for PoB send the clicked listing,
        cleaned like any other (no seller, no tokens), and the page's line beside the
        buttons follows the helper's answer to it. Clicks aren't "listings passed on"."""
        engine = self.worker()
        self.click(engine)
        posted = self.posted(engine)
        self.assertEqual([m["type"] for m in posted], ["compare"])
        self.assertEqual(posted[0]["league"], "Standard")
        self.assertEqual(messages.clean(posted[0]), posted[0])
        for secret in ("secret", "whisper", "stash", "SomeChar"):   # the seller's name stays
            self.assertNotIn(secret, json.dumps(posted[0]))      # (the app's memory only)
        self.assertEqual(self.replies(engine), [])                 # waits for the helper
        self.evaluate(engine, 'port.answer({type: "status", app: true, accepted: 1, '
                              'dropped: false});')
        self.assertEqual(self.replies(engine), [{"ok": True, "text": "Sent to Windhover"}])
        self.assertEqual(self.popup(engine)["passed"], 0)
        self.click(engine, "copy")
        self.evaluate(engine, 'port.answer({type: "status", app: false, accepted: 0, '
                              'dropped: false});')
        self.assertEqual(self.replies(engine), [{"ok": False, "text": "Windhover isn't running"}])
        self.click(engine, "copy")
        self.evaluate(engine, 'port.answer({type: "status", app: true, accepted: 1, '
                              'dropped: false});')
        self.assertEqual(self.replies(engine)[0]["text"], "Sent to Windhover: paste it into PoB")
        self.assertEqual(self.popup(engine)["diag"]["built"], {"compare": 1, "copy": 2})

    def test_answers_go_to_their_own_messages_in_order(self):
        engine = self.worker()
        self.click(engine)
        self.deliver(engine, {"tag": "windhover-trade-bridge/1", "kind": "fetch",
                              "url": "/api/trade2/fetch/x?query=AbC123",
                              "path": "/trade2/search/poe2/Standard/AbC123",
                              "text": json.dumps({"result": [fetch_entry(1)]}),
                              "marker": MARKER})
        self.evaluate(engine, 'port.answer({type: "status", app: true, accepted: 1});'
                              'port.answer({type: "status", app: true, accepted: 1});')
        self.assertEqual(self.replies(engine), [{"ok": True, "text": "Sent to Windhover"}])
        self.assertEqual(self.popup(engine)["passed"], 1)          # the listings' one

    def test_a_lost_connection_answers_the_waiting_clicks(self):
        engine = self.worker()
        self.click(engine)
        self.evaluate(engine, 'chrome.runtime.lastError = {message: "Native host has exited."};'
                              "port.gone(); chrome.runtime.lastError = undefined;")
        self.assertEqual(self.replies(engine), [{"ok": False,
                                                 "text": "The connection to Windhover failed"}])

    def test_no_click_when_switched_off_on_a_live_search_or_for_an_odd_listing(self):
        engine = self.worker()
        self.deliver(engine, {"popup": True, "ask": "buttons", "on": False, "tabId": 1},
                     sender="popup")
        self.assertEqual(self.value(engine, "tab1.got"), [{"buttons": True}, {"buttons": False}])
        self.evaluate(engine, "posted.length = 0;")
        self.click(engine)
        self.assertEqual(self.replies(engine), [{"ok": False,
                                                 "text": "The buttons are switched off"}])
        self.deliver(engine, {"popup": True, "ask": "buttons", "on": True, "tabId": 1},
                     sender="popup")
        self.evaluate(engine, "posted.length = 0; var livePage = {}; for (var k in page) "
                              "livePage[k] = page[k]; livePage.url = page.url + '/live';")
        self.click(engine, sender="livePage")
        self.assertEqual(self.replies(engine), [{"ok": False, "text": "Not on live searches"}])
        self.click(engine, entry={"id": "not an id!", "item": {}})
        self.assertFalse(self.replies(engine)[0]["ok"])
        self.assertTrue(self.replies(engine)[0]["text"].startswith("Not sent: "))
        self.click(engine, action="whisper")
        self.assertFalse(self.replies(engine)[0]["ok"])
        self.assertEqual(self.posted(engine), [])

    def test_the_buttons_are_on_by_default_and_told_to_each_tab(self):
        engine = self.worker()
        self.assertEqual(self.value(engine, "tab1.got"), [{"buttons": True}])
        self.assertTrue(self.popup(engine)["buttons"])

    def value(self, engine, code):
        return json.loads(engine.evaluate(f"JSON.stringify({code})").toString())


RELAY_STUB = """
var location = { hash: HASH, pathname: "/trade2/search/poe2/Standard/AbC123" };
var btn = { on: [], refreshes: 0 };
var windhoverButtons = { start: function (listing, click) {
  btn.listing = listing; btn.click = click;
  return { setOn: function (v) { btn.on.push(v); }, refresh: function () { btn.refreshes += 1; },
           isOn: function () { return false; } }; } };
var listener = null, sent = [], listeners = {}, ports = [];
var window = { addEventListener: function (n, f) { listeners[n] = f;
                                                    if (n === "message") listener = f; } };
var setTimeout = function () { return 0; };
var chrome = { runtime: {
  sendMessage: function (m) { sent.push(JSON.parse(JSON.stringify(m)));
                              return Promise.resolve(); },
  connect: function (o) { var p = { name: o.name, closed: false,
    onMessage: { addListener: function (f) { p.tell = f; } },
    onDisconnect: { addListener: function () {} },
    disconnect: function () { p.closed = true; } }; ports.push(p); return p; } } };
"""


@unittest.skipIf(QJSEngine is None, "needs PySide6")
class RelayTests(unittest.TestCase):
    def relay(self, hash_=""):
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        stub = RELAY_STUB.replace("HASH", json.dumps(hash_))
        for code in (stub, (EXT / "relay.js").read_text(encoding="utf-8")):
            result = engine.evaluate(code)
            self.assertFalse(result.isError(), result.toString())
        return engine

    def event(self, engine, data, source="window", origin="https://www.pathofexile.com"):
        engine.globalObject().setProperty("data", json.dumps(data))
        result = engine.evaluate(f"listener({{source: {source}, origin: {json.dumps(origin)}, "
                                 "data: JSON.parse(data)})")
        self.assertFalse(result.isError(), result.toString())
        return json.loads(engine.evaluate("JSON.stringify(sent)").toString())

    def test_the_tab_port_opens_with_the_page_and_closes_with_it(self):
        engine = self.relay()
        self.assertEqual(engine.evaluate("ports.length").toInt(), 1)
        self.assertEqual(engine.evaluate("ports[0].name").toString(), "trade-tab")
        engine.evaluate('listeners.pagehide({})')
        self.assertTrue(engine.evaluate("ports[0].closed").toBool())
        engine.evaluate('listeners.pageshow({persisted: true})')   # back from the cache
        self.assertEqual(engine.evaluate("ports.length").toInt(), 2)

    def test_notes_carry_only_words_and_counts(self):
        engine = self.relay()
        tag = "windhover-trade-bridge/1"
        sent = self.event(engine, {"tag": tag, "kind": "seen", "api": "fetch", "how": "xhr",
                                   "status": 200, "type": "", "text": "listing data",
                                   "url": "/api/trade2/fetch/x"})
        self.assertEqual(sent, [{"tag": tag, "kind": "diag", "diag": {
            "kind": "seen", "api": "fetch", "how": "xhr", "status": 200, "type": ""}}])
        sent = self.event(engine, {"tag": tag, "kind": "timing", "api": "search",
                                   "initiator": "xmlhttprequest", "status": 200})
        self.assertEqual(sent[-1]["diag"], {"kind": "timing", "api": "search",
                                            "how": "xmlhttprequest", "status": 200})
        sent = self.event(engine, {"tag": tag, "kind": "ready", "state": "Loading <b>",
                                   "before": -3, "fetchNative": "yes", "xhrNative": True})
        self.assertEqual(sent[-1]["diag"], {"kind": "ready", "state": "?", "before": 0,
                                            "fetchNative": False, "xhrNative": True,
                                            "openNative": False, "sendNative": False})
        self.assertEqual(len(sent), 3)
        # a note about another address, from another window or another site: nothing
        self.event(engine, {"tag": tag, "kind": "seen", "api": "stats", "status": 200})
        self.event(engine, {"tag": tag, "kind": "seen", "api": "fetch"}, source="{}")
        self.event(engine, {"tag": tag, "kind": "seen", "api": "fetch"},
                   origin="https://example.com")
        self.assertEqual(len(self.event(engine, {"tag": "other", "kind": "seen"})), 3)

    def answer(self, engine, kind, data, query="AbC123"):
        tag = "windhover-trade-bridge/1"
        url = ("/api/trade2/search/poe2/Standard" if kind == "search"
               else f"/api/trade2/fetch/aa?query={query}")
        return self.event(engine, {"tag": tag, "kind": kind, "url": url,
                                   "path": "/trade2/search/poe2/Standard/AbC123",
                                   "text": json.dumps(data)})[-1]

    def test_only_the_marked_pages_first_search_passes_on(self):
        engine = self.relay(f"#windhover-ask={MARKER}")
        sent = self.answer(engine, "search", {"id": "AbC123", "total": 3})
        self.assertEqual((sent["kind"], sent["marker"]), ("search", MARKER))
        fetch = {"result": [fetch_entry(i) for i in range(3)]}
        sent = self.answer(engine, "fetch", fetch)              # its listings, Load more too
        self.assertEqual((sent["kind"], sent["marker"]), ("fetch", MARKER))
        self.assertEqual(json.loads(sent["text"]), fetch)
        # another search on the same page (changed in the browser): nothing passes
        self.assertEqual(self.answer(engine, "search", {"id": "Other9", "total": 1}),
                         {"tag": "windhover-trade-bridge/1", "kind": "unasked",
                          "what": "search", "seen": 0})
        self.assertEqual(self.answer(engine, "fetch", fetch, query="Other9"),
                         {"tag": "windhover-trade-bridge/1", "kind": "unasked",
                          "what": "fetch", "seen": 3})
        self.assertEqual(self.answer(engine, "fetch", fetch)["kind"], "fetch")  # still its own

    def test_a_page_without_a_marker_passes_nothing(self):
        for hash_ in ("", "#windhover-ask=short", f"#other={MARKER}"):
            engine = self.relay(hash_)
            for kind, data in (("search", {"id": "AbC123", "total": 3}),
                               ("fetch", {"result": [fetch_entry(i) for i in range(2)]})):
                sent = self.answer(engine, kind, data)
                self.assertEqual(sent["kind"], "unasked", hash_)
                self.assertNotIn("text", sent)                  # never the answer itself

    def test_the_pages_listings_are_kept_for_the_buttons_on_every_page(self):
        """feature/trade-site-compare: the buttons work on any trade search page (only a
        click sends anything): the listings of the page's fetch answers stay in its memory,
        and a click sends exactly that entry, once."""
        engine = self.relay()                                   # no marker
        fetch = {"result": [fetch_entry(i) for i in range(3)]}
        self.answer(engine, "fetch", fetch)
        self.assertGreater(engine.evaluate("btn.refreshes").toInt(), 0)
        one = fetch_entry(1)["id"]
        listed = json.loads(engine.evaluate(f"JSON.stringify(btn.listing({json.dumps(one)}))")
                            .toString())
        self.assertEqual(listed, fetch["result"][1])
        self.assertTrue(engine.evaluate('btn.listing("unknown") === null').toBool())
        before = engine.evaluate("sent.length").toInt()
        engine.evaluate(f"btn.click('compare', {json.dumps(one)})")
        sent = json.loads(engine.evaluate("JSON.stringify(sent)").toString())
        self.assertEqual(len(sent), before + 1)
        self.assertEqual(sent[-1], {"tag": "windhover-trade-bridge/1", "kind": "click",
                                    "action": "compare", "entry": fetch["result"][1]})
        engine.evaluate("var answer = null; btn.click('copy', 'unknown')"
                        ".then(function (a) { answer = a; })")
        QApplication.processEvents()
        self.assertEqual(engine.evaluate("sent.length").toInt(), before + 1)   # nothing
        self.assertEqual(engine.evaluate("JSON.stringify(answer)").toString(),
                         '{"ok":false,"text":"Not on this page"}')

    def test_at_most_300_listings_are_kept(self):
        engine = self.relay()
        self.answer(engine, "fetch", {"result": [fetch_entry(i) for i in range(310)]})
        first, last = fetch_entry(0)["id"], fetch_entry(309)["id"]
        self.assertTrue(engine.evaluate(f"btn.listing({json.dumps(first)}) === null").toBool())
        self.assertFalse(engine.evaluate(f"btn.listing({json.dumps(last)}) === null").toBool())

    def test_nothing_is_kept_on_a_live_search(self):
        engine = self.relay()
        engine.evaluate('location.pathname = "/trade2/search/poe2/Standard/AbC123/live";')
        self.answer(engine, "fetch", {"result": [fetch_entry(0)]})
        self.assertTrue(engine.evaluate(
            f"btn.listing({json.dumps(fetch_entry(0)['id'])}) === null").toBool())

    def test_the_service_worker_switches_the_buttons(self):
        engine = self.relay()
        engine.evaluate("ports[0].tell({buttons: true}); ports[0].tell({buttons: false}); "
                        "ports[0].tell({buttons: 'yes'}); ports[0].tell(null);")
        self.assertEqual(json.loads(engine.evaluate("JSON.stringify(btn.on)").toString()),
                         [True, False])


BUTTONS_STUB = """
var made = [], timers = [], observers = [], rowReads = [], siteReads = [], rows = [], clicks = [];
var answer = { ok: true, text: "Sent to Windhover" };
function el(tag) {
  var e = { tag: tag, attrs: {}, kids: [], parentNode: null, textContent: "", className: "",
            disabled: false, type: "", listeners: {}, shadow: null, shadowMode: null,
            setAttribute: function (k, v) { e.attrs[k] = String(v); },
            attachShadow: function (o) { e.shadowMode = o.mode; e.shadow = el("#shadow");
                                         return e.shadow; },
            append: function () { for (var i = 0; i < arguments.length; i++) {
                                    arguments[i].parentNode = e; e.kids.push(arguments[i]); } },
            remove: function () { if (e.onRemove) e.onRemove(); e.parentNode = null; },
            addEventListener: function (n, f) { e.listeners[n] = f; } };
  made.push(e);
  return e;
}
// A listing row: every property the script reads is recorded; nothing can be written.
// An element of the site's (1.0.8.4): every property read is recorded in siteReads, nothing
// can be written; `after` (our element inserted after it) is recorded in its parent's kids.
function siteEl(name, parent, row) {
  var inner = { name: name, kids: [] };
  var proxy = new Proxy(inner, {
    get: function (t, k) {
      siteReads.push(name + "." + String(k));
      if (k === "parentNode") return parent;
      if (k === "contains") return function (x) {
        for (var n = x; n; n = n.parentNode) if (n === proxy) return true; return false; };
      if (k === "after") return function (x) {
        x.parentNode = parent; row.inner.placed.push(name + " then " + x.tag);
        x.onRemove = function () { row.inner.placed.length = 0; }; };
      return undefined; },
    set: function () { throw new Error("the site's " + name + " was written"); } });
  return proxy;
}
// A listing row: every property the script reads is recorded; nothing can be written.
// `buttons`: the site's own buttons, as their parent chains: "panel/line" (the right-hand
// panel's line of buttons), "box" (the item box's), or none.
function makeRow(id, buttons) {
  var inner = { kids: [], placed: [], buttons: [] };
  var row = { inner: inner };
  var proxy = new Proxy(inner, {
    get: function (t, k) {
      rowReads.push(String(k));
      if (k === "getAttribute") return function (a) { rowReads.push("attr " + a);
                                                      return a === "data-id" ? id : null; };
      if (k === "append") return function (x) {
        x.parentNode = proxy; inner.kids.push(x);
        x.onRemove = function () { inner.kids.splice(inner.kids.indexOf(x), 1); }; };
      if (k === "querySelectorAll") return function (sel) {
        if (sel !== "button") throw new Error("row selector " + sel);
        return inner.buttons; };
      if (k === "contains") return function (x) {
        for (var n = x; n; n = n.parentNode) if (n === proxy) return true; return false; };
      return undefined; },
    set: function () { throw new Error("a row was written"); } });
  row.proxy = proxy;
  var made_ = {};
  function chain(path) {   // "panel/line" -> the line inside the panel inside the row
    var parent = proxy, key = "";
    path.split("/").forEach(function (part) {
      key += "/" + part;
      if (!made_[key]) made_[key] = siteEl(part, parent, row);
      parent = made_[key]; });
    return parent;
  }
  (buttons || []).forEach(function (path, i) {
    inner.buttons.push(siteEl("button" + i, chain(path), row)); });
  rows.push(row);
  return proxy;
}
var document = {
  documentElement: {},
  createElement: function (t) { return el(t); },
  querySelectorAll: function (sel) {
    if (sel === "[data-id]") return rows.map(function (r) { return r.proxy; });
    if (sel === "windhover-tools") return made.filter(function (e) {
      return e.tag === "windhover-tools" && e.parentNode; });
    throw new Error("selector " + sel); } };
function MutationObserver(cb) {
  this.observe = function () { observers.push(cb); };
  this.disconnect = function () { observers.length = 0; }; }
var setTimeout = function (f, ms) { timers.push({ f: f, ms: ms }); return timers.length; };
var entries = { a: { id: "a", item: { name: "X", identified: true } },
                u: { id: "u", item: { typeLine: "Ring", identified: false } } };
"""


@unittest.skipIf(QJSEngine is None, "needs PySide6")
class ButtonsTests(unittest.TestCase):
    """buttons.js on a stand-in page: our element on the rows the page's JSON knows, nothing
    else of the page read or changed (the narrow rule), a click sends that listing once."""

    def buttons(self):
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        for code in (BUTTONS_STUB, (EXT / "buttons.js").read_text(encoding="utf-8"),
                     "makeRow('a'); makeRow('b'); makeRow('u');"
                     "var api = windhoverButtons.start(function (id) { return entries[id] || null; },"
                     " function (action, id) { clicks.push(action + ' ' + id);"
                     " return Promise.resolve(answer); }); 0;"):   # (a row's text never asked)
            result = engine.evaluate(code)
            self.assertFalse(result.isError(), result.toString())
        return engine

    def js(self, engine, code):
        result = engine.evaluate(code)
        self.assertFalse(result.isError(), result.toString())
        for _ in range(3):
            QApplication.processEvents()
        return result

    def value(self, engine, code):
        return json.loads(self.js(engine, f"JSON.stringify({code})").toString())

    def test_nothing_until_switched_on(self):
        engine = self.buttons()
        self.assertEqual(self.value(engine, "[made.length, rowReads.length, observers.length]"),
                         [0, 0, 0])

    def test_our_element_on_the_known_rows_only(self):
        engine = self.buttons()
        self.js(engine, "api.setOn(true);")
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.kids.length; })"),
                         [1, 0, 1])                             # b is not in the page's JSON
        tools = "rows[0].inner.kids[0]"
        self.assertEqual(self.value(engine, f"{tools}.tag"), "windhover-tools")
        self.assertEqual(self.value(engine, f"{tools}.shadowMode"), "closed")
        self.assertEqual(self.value(engine, f"{tools}.shadow.kids.map(function (k) "
                                            "{ return k.tag + ':' + (k.tag === 'button' ? "
                                            "k.kids[0].textContent : k.textContent.slice(0, 12)); })"),
                         ["style:\n    :host {", "span:", "button:Compare",
                          "button:Copy for PoB", "span:"])
        self.assertEqual(set(self.value(engine, "rowReads")),   # the id, its buttons (none
                         {"getAttribute", "attr data-id", "querySelectorAll", "append"})   # here), ours
        self.js(engine, "api.setOn(true); api.refresh(); timers.forEach(function (t) { t.f(); });")
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.kids.length; })"),
                         [1, 0, 1])                             # never twice

    def test_an_unidentified_item_cant_be_compared(self):
        engine = self.buttons()
        self.js(engine, "api.setOn(true);")
        kids = "rows[2].inner.kids[0].shadow.kids"
        self.assertEqual(self.value(engine, f"[{kids}[2].disabled, {kids}[3].disabled, "
                                            f"{kids}[4].textContent]"),
                         [True, True, "can't compare unidentified items"])
        self.assertFalse(self.value(engine, f"!!{kids}[2].listeners.click"))

    CLICK = ("var kids = rows[0].inner.kids[0].shadow.kids;"
             "var ev = { stopped: 0, prevented: 0,"
             " preventDefault: function () { ev.prevented += 1; },"
             " stopPropagation: function () { ev.stopped += 1; } };"
             "function face(i) { return [kids[i].className, kids[i].kids[0].textContent,"
             " kids[i].kids[1].textContent, kids[i].disabled]; }")

    def test_a_click_sends_that_listing_once_and_flashes_the_answer_on_its_button(self):
        """1.0.8.4: the label shows "Sending…", then "Sent" (Compare) or "Copied" (Copy for
        PoB) for 1.5 s, then returns; clicks in between send nothing."""
        engine = self.buttons()
        self.js(engine, "api.setOn(true);" + self.CLICK +
                        "kids[2].listeners.click(ev);"
                        "var during = face(2);"
                        "kids[2].listeners.click(ev); kids[3].listeners.click(ev);")  # while busy
        self.assertEqual(self.value(engine, "during"), ["flashing", "Compare", "Sending…", False])
        self.assertEqual(self.value(engine, "clicks"), ["compare a"])
        self.assertEqual(self.value(engine, "[ev.prevented, ev.stopped]"), [3, 3])
        self.assertEqual(self.value(engine, "face(2)"), ["flashing", "Compare", "Sent", False])
        self.assertEqual(self.value(engine, "timers.map(function (t) { return t.ms; })"), [1500])
        self.js(engine, "kids[3].listeners.click(ev);")
        self.assertEqual(self.value(engine, "clicks"), ["compare a"])   # still showing "Sent"
        self.js(engine, "timers.shift().f();")
        self.assertEqual(self.value(engine, "face(2)"), ["", "Compare", "", False])   # back
        self.js(engine, "kids[3].listeners.click(ev);")
        self.assertEqual(self.value(engine, "clicks"), ["compare a", "copy a"])
        self.assertEqual(self.value(engine, "face(3)"), ["flashing", "Copy for PoB", "Copied", False])

    def test_a_failed_click_shows_why_on_its_button_a_little_longer(self):
        engine = self.buttons()
        self.js(engine, "api.setOn(true);" + self.CLICK +
                        "answer = { ok: false, text: \"Windhover isn't running\" };"
                        "kids[3].listeners.click(ev);")
        self.assertEqual(self.value(engine, "face(3)"),
                         ["flashing bad", "Copy for PoB", "Windhover isn't running", False])
        self.assertEqual(self.value(engine, "timers.map(function (t) { return t.ms; })"), [4000])
        self.js(engine, "timers.shift().f();")
        self.assertEqual(self.value(engine, "face(3)"), ["", "Copy for PoB", "", False])

    def test_under_the_sites_own_buttons(self):
        """1.0.8.4: inserted after the element around the row's last two buttons (the right-
        hand panel's line); the site's elements are only located, never read or written."""
        engine = QJSEngine()
        QApplication.instance() or QApplication([])
        for code in (BUTTONS_STUB, (EXT / "buttons.js").read_text(encoding="utf-8"),
                     "entries.p = { id: 'p', item: {} }; entries.q = { id: 'q', item: {} };"
                     "entries.s = { id: 's', item: {} };"
                     "makeRow('a', ['panel/line', 'panel/line']);"            # Travel, Ignore
                     "makeRow('p', ['box', 'panel/price', 'panel/line', 'panel/line']);"
                     "makeRow('q', ['panel/line/one']);"                      # a lone button
                     "makeRow('s', ['box', 'panel']);"                        # no common line
                     "var api = windhoverButtons.start(function (id) { return entries[id] || null; },"
                     " function () { return Promise.resolve(answer); }); api.setOn(true); 0;"):
            result = engine.evaluate(code)
            self.assertFalse(result.isError(), result.toString())
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.placed; })"),
                         [["line then windhover-tools"], ["line then windhover-tools"],
                          ["one then windhover-tools"], []])
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.kids.length; })"),
                         [0, 0, 0, 1])   # the last: no line around both, so at the row's end
        reads = {r.split(".", 1)[1] for r in self.value(engine, "siteReads")}
        self.assertEqual(reads, {"parentNode", "contains", "after"})
        self.js(engine, "api.refresh(); timers.forEach(function (t) { t.f(); });")
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.placed.length; })"),
                         [1, 1, 1, 0])   # never twice: still in the row
        self.js(engine, "api.setOn(false);")
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.placed.length + "
                                            "r.inner.kids.length; })"), [0, 0, 0, 0])

    def test_new_rows_get_buttons_after_one_short_pass(self):
        engine = self.buttons()
        self.js(engine, "api.setOn(true); entries.c = { id: 'c', item: {} }; makeRow('c');"
                        "observers[0](); observers[0]();")      # the page added a row
        self.assertEqual(self.value(engine, "timers.map(function (t) { return t.ms; })"), [50])
        self.js(engine, "timers[0].f();")
        self.assertEqual(self.value(engine, "rows[3].inner.kids.length"), 1)

    def test_switched_off_only_our_elements_go(self):
        engine = self.buttons()
        self.js(engine, "api.setOn(true); api.setOn(false);")
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.kids.length; })"),
                         [0, 0, 0])
        self.assertEqual(self.value(engine, "observers.length"), 0)
        self.js(engine, "api.setOn(true);")                     # and back
        self.assertEqual(self.value(engine, "rows.map(function (r) { return r.inner.kids.length; })"),
                         [1, 0, 1])


PAGE_STUB = r"""
var posted = [], native = [], observers = [], docListeners = {};
var location = { origin: "https://www.pathofexile.com", pathname: "/trade2/search/poe2/Standard",
                 search: "?q=%7B%22query%22%3A%7B%7D%7D",
                 href: "https://www.pathofexile.com/trade2/search/poe2/Standard" };
function URL(u, base) {
  var s = String(u);
  if (s.charAt(0) === "/") { this.origin = "https://www.pathofexile.com"; this.pathname = s.split("?")[0]; return; }
  var m = /^(https?:\/\/[^\/]+)(\/[^?]*)/.exec(s);
  if (!m) throw new Error("bad url");
  this.origin = m[1]; this.pathname = m[2];
}
function URLSearchParams(s) {
  this.get = function (k) { var m = new RegExp("[?&]" + k + "=([^&]*)").exec(s); return m ? decodeURIComponent(m[1]) : null; };
}
var document = { readyState: "loading", addEventListener: function (n, f) { docListeners[n] = f; } };
var performance = { getEntriesByType: function () { return []; } };
function PerformanceObserver(cb) { this.observe = function () { observers.push(cb); }; }
function Request() {}
function TextDecoder() { this.decode = function () { return ""; }; }
function XMLHttpRequest() { this.listeners = {}; this.status = 0; this.responseType = ""; this.responseText = ""; }
XMLHttpRequest.prototype.open = function (m, u) { native.push("open " + m + " " + u); };
XMLHttpRequest.prototype.send = function (b) { native.push("send " + b); };
XMLHttpRequest.prototype.addEventListener = function (n, f) { (this.listeners[n] = this.listeners[n] || []).push(f); };
function fire(x, n) { (x.listeners[n] || []).forEach(function (f) { f.call(x); }); }
var answerText = '{"result":[]}';
var window = {
  XMLHttpRequest: XMLHttpRequest,
  fetch: function (input, init) {
    native.push("fetch " + input);
    return Promise.resolve({ ok: true, status: 200,
      clone: function () { return { text: function () { return Promise.resolve(answerText); } }; } });
  },
  postMessage: function (m, origin) { posted.push(JSON.parse(JSON.stringify(m))); },
};
"""


@unittest.skipIf(QJSEngine is None, "needs PySide6")
class PageHookTests(unittest.TestCase):
    """page.js against a stand-in page (v0.74.2, after the first test passed nothing on): a
    jQuery-style XMLHttpRequest search and a fetch() are both seen, each passed through once
    and unchanged, and the page's own timing list is reported."""

    def page(self, before=""):
        QApplication.instance() or QApplication([])
        engine = QJSEngine()
        for code in (PAGE_STUB, before, (EXT / "page.js").read_text(encoding="utf-8")):
            result = engine.evaluate(code)
            self.assertFalse(result.isError(), result.toString())
        return engine

    def posted(self, engine):
        return json.loads(engine.evaluate("JSON.stringify(posted)").toString())

    def native(self, engine):
        return json.loads(engine.evaluate("JSON.stringify(native)").toString())

    def xhr_search(self, engine, constructor="window.XMLHttpRequest"):
        result = engine.evaluate(f"""
            var x = new {constructor}();
            x.open("POST", "/api/trade2/search/poe2/Standard", true);
            x.send('{{"query":{{}}}}');
            x.status = 200;
            x.responseText = '{{"id":"AbC123","result":["aa"],"total":1}}';
            fire(x.inner || x, "load");""")
        self.assertFalse(result.isError(), result.toString())

    def test_a_jquery_style_xhr_search_is_seen_and_passed_through(self):
        engine = self.page()
        engine.evaluate('docListeners["DOMContentLoaded"]()')
        self.xhr_search(engine)
        self.assertEqual(self.native(engine), [
            "open POST /api/trade2/search/poe2/Standard", 'send {"query":{}}'])
        posted = self.posted(engine)
        kinds = [m["kind"] for m in posted]
        self.assertEqual(kinds, ["ready", "seen", "search"])
        ready, seen, search = posted
        self.assertEqual(ready["before"], 0)
        self.assertEqual((seen["api"], seen["how"], seen["status"]), ("search", "xhr", 200))
        self.assertNotIn("pageQ", search)     # feature/trade-site-compare: the marker says it
        self.assertNotIn("body", search)
        self.assertEqual(json.loads(search["text"])["id"], "AbC123")

    def test_a_fetch_is_seen_and_passed_through(self):
        engine = self.page()
        engine.evaluate('var got = null; window.fetch("/api/trade2/fetch/aa?query=AbC123")'
                        '.then(function (r) { got = r.status; });')
        for _ in range(5):              # Qt runs promise callbacks on event passes
            QApplication.processEvents()
        self.assertEqual(self.native(engine), ["fetch /api/trade2/fetch/aa?query=AbC123"])
        self.assertEqual(engine.evaluate("got").toInt(), 200)   # the page's answer, unchanged
        kinds = [(m["kind"], m.get("how")) for m in self.posted(engine)]
        self.assertEqual(kinds, [("seen", "fetch"), ("fetch", None)])

    def test_other_requests_are_left_alone(self):
        engine = self.page()
        engine.evaluate('window.fetch("/api/trade2/data/stats");'
                        'var y = new window.XMLHttpRequest(); y.open("GET", "/trade2/about");'
                        'y.send(null); y.status = 200; fire(y, "load");')
        self.assertEqual(self.posted(engine), [])
        self.assertEqual(len(self.native(engine)), 3)

    def test_the_pages_own_timing_list(self):
        engine = self.page()
        engine.evaluate('observers[0]({ getEntries: function () { return ['
                        '{ name: "https://www.pathofexile.com/api/trade2/search/poe2/Standard",'
                        '  initiatorType: "xmlhttprequest", responseStatus: 200 },'
                        '{ name: "https://web.poecdn.com/image/x.png", initiatorType: "img" }];'
                        '} })')
        self.assertEqual(self.posted(engine), [
            {"tag": "windhover-trade-bridge/1", "kind": "timing", "api": "search",
             "initiator": "xmlhttprequest", "status": 200}])

    def test_another_extensions_chained_hook_before_or_after_ours(self):
        chained = """
            (function () {
              var open = XMLHttpRequest.prototype.open, send = XMLHttpRequest.prototype.send;
              XMLHttpRequest.prototype.open = function () { native.push("other open"); return open.apply(this, arguments); };
              XMLHttpRequest.prototype.send = function () { return send.apply(this, arguments); };
            })();"""
        before = self.page(before=chained)
        self.xhr_search(before)
        after = self.page()
        after.evaluate(chained)
        self.xhr_search(after)
        for engine in (before, after):
            self.assertIn("search", [m["kind"] for m in self.posted(engine)])
            self.assertIn("other open", self.native(engine))

    def test_a_replaced_xhr_whose_instances_carry_their_own_methods(self):
        """A hook that replaces XMLHttpRequest before ours with objects carrying their own
        open/send around a saved native one (ajax-hook style) goes around page.js: nothing
        is seen. The popup shows it as "XMLHttpRequest was the browser's own: NO" and
        requests in the timing list without answers seen."""
        replaced = """
            (function () {
              var Native = XMLHttpRequest, open = Native.prototype.open, send = Native.prototype.send;
              window.XMLHttpRequest = XMLHttpRequest = function () {
                var inner = new Native();
                this.inner = inner;
                this.open = function () { return open.apply(inner, arguments); };
                this.send = function () { return send.apply(inner, arguments); };
                Object.defineProperty(this, "status", { set: function (v) { inner.status = v; } });
                Object.defineProperty(this, "responseText", { set: function (v) { inner.responseText = v; } });
              };
            })();"""
        engine = self.page(before=replaced)
        self.xhr_search(engine)
        self.assertEqual([m["kind"] for m in self.posted(engine)], [])


if __name__ == "__main__":
    unittest.main()
