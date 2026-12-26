"""Our own regex data (CLAUDE.md section 4e, docs/regex.md "Own regex data"):
tools/build_regex_data.py and regex_builder/generator.py, and the committed data/regex_own/.

- The generator on a small set of made-up mods in RePoE-fork's format
  (tests/fixtures/regex_own/, not game data): the same input gives the same files, with one
  process or several; each regex matches its own mod in both number forms and no other line;
  tiers worded differently stay one mod, mods sharing a mod type but not their words don't.
- The committed data: every regex the builders search with matches its own lines (with and
  without roll ranges) and hits no other line a search box can meet: the trade site's texts,
  data/regex_check.json, the item copies and every line RePoE lists for these item kinds
  (data/regex_own/lines.json), all tiers, not only the ones the builders show. The only
  exceptions are the ones the data lists itself ("remaining", source.json "partial").
- Length: no single regex is longer than the generator's limit, and excluding every waystone
  mod at once fits the game's 250-character search box.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.regex_builder import collisions as C
from windhover.regex_builder import generator as G
from windhover.regex_builder import sources
from windhover.regex_builder.ranges import range_tolerant
from windhover.regex_engine import item, relic, tablet, waystone
from windhover.regex_store import search_box_limit

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "tests" / "fixtures" / "regex" / "trade_texts.json"
TRADE_DIR = ROOT / "userdata" / "trade_data"

FIXTURE = ROOT / "tests" / "fixtures" / "regex_own"
OWN_DIR = ROOT / "data" / "regex_own"


def fixture_build(workers: int = 1) -> dict[str, str]:
    raw = G.Raw.load(FIXTURE)
    extra = json.loads((FIXTURE / "corpus.json").read_text(encoding="utf-8"))
    corpus = C.build_corpus(stat_text_list=extra["other_lines"], names=[], rules={})
    built = G.build(raw, G.load_config(), corpus, rules={}, workers=workers)
    return G.outputs(built, {"fixture": True, "inputs": raw.checksums})


def load_built(folder: Path) -> dict:
    """The files the generator wrote into a folder, as the mods the regex builder makes of
    them (its mod classes, without the catalogues' line indexes: the collision check needs
    only the mods)."""
    from types import SimpleNamespace
    from windhover.regex_engine.common import mod_text
    from windhover.regex_engine.mods import search_pattern

    def read(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    ways, tabs = [], []
    for t in read("Waystone.json")["tokens"]:
        o = t.get("options", {})
        ways.append(waystone.WaystoneMod(t["id"], mod_text(t["rawText"]), t["rawText"],
                                         bool(o.get("prefix")), o.get("name", ""),
                                         *search_pattern(t["regex"]), tuple(o.get("tags", ()))))
    for t in read("Tablet.json")["tokens"]:
        o = t.get("options", {})
        tabs.append(tablet.TabletMod(t["id"], mod_text(t["rawText"]), t["rawText"],
                                     o.get("prefix"), [], *search_pattern(t["regex"]),
                                     tuple(o.get("tags", ()))))
    relics = [relic.RelicMod(i, e["name"], e.get("affix") == "PREFIX",
                             [tuple(r) for r in e.get("ranges", [])], *search_pattern(e["regex"]))
              for i, e in enumerate(read("Relic.json"))]
    classes = {}
    for entry in read("Item.json"):
        mods = [item.ItemMod(cat["category"], m) for cat in entry["categoryRegex"]
                for m in cat["modifiers"]]
        classes[entry["basetype"]] = SimpleNamespace(name=entry["basetype"], mods=mods)
    return dict(waystone=SimpleNamespace(mods=ways), tablet=SimpleNamespace(mods=tabs),
                relic=SimpleNamespace(mods=relics), item=SimpleNamespace(classes=classes))


def own_shapes(target) -> set[str]:
    return {G.shape(line) for line in target.lines}


def other_hits(corpus: C.Corpus, target) -> set[str]:
    """Lines the target's regex hits that aren't its own (the same mod's other wording,
    "An additional Room is revealed" beside "# additional Rooms are revealed", is its own)."""
    shapes = own_shapes(target)
    return {line for line, _ in corpus.hits(target.regex, target.own_keys)
            if G.shape(line) not in shapes}


def matches_own_line(target) -> bool:
    """The regex matches one of the mod's lines (a hybrid's regex is on one line) in both
    forms: with the roll range the game's search sees and as a plain number."""
    pattern = re.compile(target.regex, re.I)
    for line in target.lines:
        forms = C.render(line)
        plain, ranged = forms[0], forms[min(1, len(forms) - 1)]
        if pattern.search(plain) and pattern.search(ranged):
            return True
    return False


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = fixture_build()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.folder = Path(cls.tmp.name)
        for name, text in cls.files.items():
            (cls.folder / name).write_text(text, encoding="utf-8", newline="\n")
        cls.data = load_built(cls.folder)
        extra = json.loads((FIXTURE / "corpus.json").read_text(encoding="utf-8"))
        cls.corpus = C.build_corpus(stat_text_list=extra["other_lines"], names=[], rules={})
        lines = json.loads(cls.files["lines.json"])
        G.add_lines(cls.corpus, lines["lines"], lines["names"], {})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_same_input_same_files(self):
        self.assertEqual(fixture_build(), self.files)

    def test_several_processes_give_the_same_files(self):
        self.assertEqual(fixture_build(workers=2), self.files)

    def test_every_file_is_written(self):
        self.assertEqual(sorted(self.files), ["Basetypes.json", "Item.json", "Relic.json",
                                              "Tablet.json", "Waystone.json", "lines.json",
                                              "source.json"])
        for text in self.files.values():
            self.assertTrue(text.endswith("\n"))
            self.assertNotIn("\r", text)

    def test_every_regex_matches_its_mod_and_no_other_line(self):
        targets = C.targets(fixed=True, **self.data)
        self.assertGreater(len(targets), 15)
        for target in targets:
            self.assertTrue(matches_own_line(target), (target.regex, target.lines))
            self.assertEqual(other_hits(self.corpus, target), set(), target.regex)
        self.assertEqual(json.loads(self.files["source.json"])["partial"], [])

    def test_hidden_waystone_lines_left_out(self):
        texts = [m.text for m in self.data["waystone"].mods]
        self.assertFalse(any("Pack size" in t for t in texts), texts)

    def test_tiers_worded_differently_stay_one_mod(self):
        glades = [m for m in self.data["tablet"].mods if "Glade" in m.text]
        self.assertEqual(len(glades), 1)
        self.assertRegex("An additional Glade is revealed in Map", re.compile(
            glades[0].search_regex, re.I))

    def test_mods_of_one_type_with_other_words_are_split(self):
        rings = self.data["item"].classes["Fake Rings"]
        radius = sorted(m.desc for m in rings.mods if "Radius" in m.desc)
        self.assertEqual(radius, ["Upgrades Glow Radius to Large",
                                  "Upgrades Glow Radius to Medium"])

    def test_unrendered_text_left_out(self):
        rings = self.data["item"].classes["Fake Rings"]
        self.assertFalse(any("[]" in m.desc for m in rings.mods))

    def test_tablet_tags(self):
        tags = {m.text: m.tags for m in self.data["tablet"].mods}
        self.assertEqual(tags["Map contains # additional Breach Hands"], ("breach",))
        self.assertEqual(tags["#% increased Glimmer in Map"], ("default",))

    def test_wording_shape(self):
        self.assertEqual(G.shape("An additional Room is revealed on the Trial Map"),
                         G.shape("3(2-4) additional Rooms are revealed on the Trial Map"))
        self.assertEqual(G.shape("Area contains an additional Breach"),
                         G.shape("Area contains 2 additional Breaches"))
        self.assertNotEqual(G.shape("Upgrades Radius to Large"),
                            G.shape("Upgrades Radius to Medium"))


@unittest.skipUnless((OWN_DIR / "Item.json").exists(), "no data/regex_own/")
class OwnDataTests(unittest.TestCase):
    """The committed data/regex_own/ against every text a search box can meet."""

    FLAVOUR_HITS = {"g from": {'In running from death, you may forget to live."'}}
    """Known hits on a unique's flavour text (Seven-League Step, the fixture of 1.0.15.55): the
    generator doesn't know flavour texts. Take an entry out when the data is built again."""

    @classmethod
    def setUpClass(cls):
        snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        stats, names = list(snap["stats"]), list(snap["names"])
        if (TRADE_DIR / "stats.json").exists() and (TRADE_DIR / "items.json").exists():
            stats += C.stat_texts(json.loads((TRADE_DIR / "stats.json").read_text(
                encoding="utf-8")))
            names += C.item_names(json.loads((TRADE_DIR / "items.json").read_text(
                encoding="utf-8")))
        samples = sorted((ROOT / "tests" / "fixtures" / "items").rglob("*.txt"))
        if (ROOT / "samples" / "items").exists():
            samples += sorted((ROOT / "samples" / "items").rglob("*.txt"))
        cls.data = dict(waystone=waystone.load(), tablet=tablet.load(), relic=relic.load(),
                        item=item.load())
        cls.corpus = C.build_corpus(stat_text_list=stats, names=names, sample_files=samples,
                                    **cls.data)
        lines = json.loads((OWN_DIR / "lines.json").read_text(encoding="utf-8"))
        G.add_lines(cls.corpus, lines["lines"], lines["names"], C.load_check_rules())
        cls.source = json.loads((OWN_DIR / "source.json").read_text(encoding="utf-8"))
        cls.allowed = {}
        for entry in cls.source["partial"]:
            cls.allowed.setdefault(entry["regex"], set()).update(entry["remaining"])

    def test_source_names_the_export(self):
        self.assertTrue(self.source["repoe_version"])
        self.assertEqual(sources.data_date()[:4], "2026")
        self.assertEqual(self.source["generator_version"], G.GENERATOR_VERSION)

    def test_no_fixes_needed(self):
        for target in C.targets(fixed=True, **self.data):
            self.assertEqual(target.regex, range_tolerant(target.regex), target.label)

    def test_every_regex_matches_its_own_line_in_both_forms(self):
        targets = C.targets(fixed=True, **self.data)
        self.assertGreater(len(targets), 600)
        bad = [(t.builder, t.label, t.regex) for t in targets if not matches_own_line(t)]
        self.assertEqual(bad, [])

    def test_no_regex_hits_another_line(self):
        """Against all lines of the item kinds (lines.json: every tier RePoE lists), not only
        the ones the builders show."""
        found = []
        for target in C.targets(fixed=True, **self.data):
            extra = (other_hits(self.corpus, target) - self.allowed.get(target.regex, set())
                     - self.FLAVOUR_HITS.get(target.regex, set()))
            if extra:
                found.append((target.builder, target.label, target.regex, sorted(extra)[:3]))
        self.assertEqual(found, [], "Run tools/build_regex_data.py again. "
                         + tests.GAME_DATA_CHANGED)

    def test_few_partial_mods(self):
        """The mods no regex makes unique (listed in source.json), each with what it hits."""
        self.assertLessEqual(len(self.source["partial"]), 5)
        for entry in self.source["partial"]:
            self.assertTrue(entry["remaining"], entry["text"])

    def test_lengths(self):
        longest = G.load_config()["search"]["longest"]
        for target in C.targets(fixed=True, **self.data):
            self.assertLessEqual(len(target.regex), longest, target.label)
        data = self.data["waystone"]
        every = waystone.Picks(unwanted=[m.id for m in data.mods])
        self.assertLessEqual(len(waystone.build(every, data)), search_box_limit())

    def test_same_mod_count_as_the_tabs_need(self):
        counts = self.source["counts"]
        self.assertGreaterEqual(counts["waystone"], 30)
        self.assertGreaterEqual(counts["tablet"], 80)
        self.assertGreaterEqual(counts["relic"], 30)
        self.assertGreaterEqual(counts["item_classes"], 40)


@tests.needs_regex_data
class SourceTests(unittest.TestCase):
    def test_the_data_files_and_their_origin(self):
        for name in ("Waystone.json", "Tablet.json", "Relic.json", "Item.json",
                     "Basetypes.json", "source.json", "lines.json"):
            self.assertTrue((sources.FOLDER / name).exists(), name)
        self.assertTrue(sources.version())


if __name__ == "__main__":
    unittest.main()
