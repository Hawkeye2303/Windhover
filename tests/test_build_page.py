"""The Build page's inventory (v0.34.0, docs/pob-compare.md 4g "Build page"): gear arranged
like a character's inventory for empty, full, two-handed, three-ring and 17-jewel builds; our
item tooltip beside the hovered item; the weapon sets; item pictures only from the cache or on
the "Load pictures" click; picture links remembered without any seller data."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.real_screen import on_a_normal_screen
from tests.test_pob import HAVE_POB_ENGINE
from tests.test_ui import QApplication, UiTestCase, _wait_for

ICON = "https://web.poecdn.com/gen/image/{}/item.png"

GEAR = {   # slot: (rarity, name, base, mods)
    "Weapon 1": ("RARE", "Storm Song", "Withered Wand", "Adds 3 to 41 Lightning Damage"),
    "Weapon 2": ("MAGIC", "Hale Twig Focus", "Twig Focus", "+20 to maximum Energy Shield"),
    "Weapon 1 Swap": ("UNIQUE", "Widowhail", "Crude Bow", "+50% increased bonuses gained from Equipped Quiver"),
    "Weapon 2 Swap": ("RARE", "Doom Barb", "Penetrating Quiver", "+20% to Fire Resistance"),
    "Helmet": ("RARE", "Grim Visage", "Twig Circlet", "+60 to maximum Energy Shield"),
    "Body Armour": ("UNIQUE", "Sacrosanctum", "Silk Robe", "+120 to maximum Energy Shield"),
    "Gloves": ("RARE", "Rift Grip", "Silk Gloves", "+12% to Cold Resistance"),
    "Boots": ("RARE", "Dusk Stride", "Silk Slippers", "30% increased Movement Speed"),
    "Amulet": ("RARE", "Vortex Charm", "Lapis Amulet", "+1 to Level of all Spell Skills"),
    "Ring 1": ("RARE", "Doom Loop", "Amethyst Ring", "+30 to maximum Life"),
    "Ring 2": ("MAGIC", "Hale Ring", "Ruby Ring", "+20% to Fire Resistance"),
    "Belt": ("UNIQUE", "Headhunter", "Heavy Belt", "+40 to maximum Life"),
    "Flask 1": ("NORMAL", "Ultimate Life Flask", "Ultimate Life Flask", ""),
    "Flask 2": ("NORMAL", "Ultimate Mana Flask", "Ultimate Mana Flask", ""),
    "Charm 1": ("MAGIC", "Thawing Charm", "Thawing Charm", ""),
    "Charm 2": ("MAGIC", "Staunching Charm", "Staunching Charm", ""),
    "Charm 3": ("MAGIC", "Golden Charm", "Golden Charm", ""),
}


def gear_build(*, empty=False, two_handed=False, ring3=False, jewels=0, second_set=False) -> str:
    """A PoE2 build file: every slot of GEAR filled (or none), optionally a bow with an empty
    off-hand, a third ring and `jewels` allocated jewel sockets."""
    items, slots = [], []
    gear = {} if empty else dict(GEAR)
    if two_handed:
        gear["Weapon 1"] = ("RARE", "Grim Song", "Crude Bow", "Adds 5 to 12 Physical Damage")
        gear.pop("Weapon 2", None)
    if ring3:
        gear["Ring 3"] = ("RARE", "Third Loop", "Sapphire Ring", "+25% to Cold Resistance")
    for n, (slot, (rarity, name, base, mod)) in enumerate(gear.items(), 1):
        lines = [f"Rarity: {rarity}", name] + ([base] if rarity in ("RARE", "UNIQUE") else [])
        lines += ["Requires Level 40"] + ([mod] if mod else [])
        items.append(f'<Item id="{n}">\n' + "\n".join(lines) + "\n</Item>")
        slots.append(f'<Slot name="{slot}" itemId="{n}"/>')
    sockets, nodes = [], ["1", "2"]
    for j in range(jewels):
        n = 100 + j
        node = str(50000 + j)
        nodes.append(node)
        kind = ("Emerald", "Sapphire", "Ruby")[j % 3]
        items.append(f'<Item id="{n}">\nRarity: RARE\nJewel {j + 1} Shine\n{kind}\n'
                     f"+{j + 5} to Dexterity\n</Item>")
        sockets.append(f'<Socket nodeId="{node}" itemId="{n}"/>')
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
<Build className="Witch" targetVersion="0_1" level="92" ascendClassName="Infernalist" mainSocketGroup="1">
<PlayerStat stat="CombinedDPS" value="1915074.4"/><PlayerStat stat="Life" value="2079"/>
<PlayerStat stat="EnergyShield" value="3120"/><PlayerStat stat="Mana" value="845"/>
<PlayerStat stat="TotalEHP" value="189219.1"/><PlayerStat stat="FireResist" value="75"/>
<PlayerStat stat="ColdResist" value="75"/><PlayerStat stat="LightningResist" value="75"/>
<PlayerStat stat="ChaosResist" value="-3"/>
</Build>
<Tree activeSpec="1"><Spec title="Endgame" treeVersion="0_5" nodes="{",".join(nodes)}">
<Sockets>{"".join(sockets)}</Sockets></Spec></Tree>
<Skills activeSkillSet="1"><SkillSet id="1" title="Mapping">
<Skill mainActiveSkill="1" label="" enabled="true">
<Gem skillId="FireballPlayer" gemId="Metadata/Items/Gem/SkillGemFireball" nameSpec="Fireball"/>
</Skill></SkillSet></Skills>
<Items activeItemSet="1">
{chr(10).join(items)}
<ItemSet useSecondWeaponSet="{"true" if second_set else "false"}" title="Main" id="1">{"".join(slots)}</ItemSet>
</Items>
</PathOfBuilding2>
"""


def png_bytes(colour="#c08040") -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QPixmap
    pm = QPixmap(12, 12)
    pm.fill(QColor(colour))
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(data)


class FakeIcons:
    """The icon loader: a cache dict and a record of downloads (nothing is sent)."""

    _virtual_pacing = True   # no limiter to put on the tests' virtual clock

    def __init__(self, cached=None):
        self.store = dict(cached or {})
        self.downloads = []

    def cached(self, url, pictures=False):
        from windhover.pricing.icons import IconConfig, check_icon_url
        check_icon_url(url, IconConfig(), pictures)
        return self.store.get(url)

    def download(self, url, pictures=False):
        from windhover.pricing.icons import IconConfig, check_icon_url
        check_icon_url(url, IconConfig(), pictures)
        self.downloads.append(url)
        self.store[url] = png_bytes("#4080c0")
        return self.store[url]


class GatedIcons(FakeIcons):
    """The second download waits for `gate` (so a test sees the progress between two); with
    stop_at, that download answers like a 429 instead."""

    def __init__(self, stop_at=None):
        import threading
        super().__init__()
        self.gate = threading.Event()
        self.stop_at = stop_at

    def download(self, url, pictures=False):
        from windhover.pricing.ratelimit import RateLimited
        if len(self.downloads) == 1:
            self.gate.wait(10)
        if len(self.downloads) == self.stop_at:
            self.downloads.append(url)
            raise RateLimited(42, "pictures stopped: repoe-fork.github.io answered 429 "
                                  "(too many requests); retry in 42s")
        return super().download(url, pictures)


class InventoryTests(UiTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def page_for(self, text: str, size=(1280, 800), icons=None, links=None):
        path = self.builds_dir / "Test.xml"
        path.write_text(text, encoding="utf-8")
        app = self.make_app()
        app._icons = icons or FakeIcons()
        if links:
            for item in links:
                app.icon_links().remember_item(item)
        app.set_pob(pob_build=str(path))
        app.open_main_window()
        window = app.main_window
        window.resize(*size)
        window.show_page("Build")
        self.qt.processEvents()
        return window.build_page

    def slots(self, page):
        return page.inventory.slots

    def test_an_empty_build_shows_empty_slots_and_no_jewel_row(self):
        page = self.page_for(gear_build(empty=True))
        for name in ("Weapon", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1",
                     "Ring 2", "Belt", "Offhand"):
            slot = self.slots(page)[name]
            self.assertTrue(slot.isVisibleTo(page), name)
            self.assertEqual(slot.text(), "empty")
        self.assertFalse(self.slots(page)["Ring 3"].isVisibleTo(page))   # no third ring
        self.assertEqual(len(page.flasks.slots), 5)                        # 2 flasks, 3 charms
        self.assertFalse(page.jewels.isVisibleTo(page))
        self.assertFalse(page.load_pictures.isVisibleTo(page))
        self.assertIn("0 of 0 items", page.pictures_line.text())
        self.assertEqual(self.slots(page)["Helmet"].kind, "helmet")       # the empty slot's symbol
        self.assertIsNone(self.app._pob)                                    # PoB never started

    def test_a_skill_without_dps_asks_to_pick_one_and_a_staff_has_its_symbol(self):
        """v0.34.4: DPS 0 (an aura or movement skill as PoB's main skill) shows "Pick a skill"
        instead of 0; a staff gets the upright staff symbol (it looked like a pin)."""
        from windhover.ui.pages.build import NO_DPS
        text = gear_build(two_handed=True).replace('value="1915074.4"', 'value="0"')
        page = self.page_for(text.replace("Crude Bow", "Ashen Staff", 1))
        tile = page.tiles["dps"]
        self.assertEqual(tile.value.text(), NO_DPS)
        self.assertIn("DPS skill", tile.value.toolTip())
        self.assertEqual(self.slots(page)["Weapon"].kind, "staff")

    def test_another_dps_skill_without_stored_dps_asks_to_recalculate(self):
        """v0.44.1: Frostbolt chosen, the file stores no DPS (its number is for the build as
        saved): "Recalculate for DPS", not "Pick a skill" (only for a skill PoB calculated
        to no damage)."""
        from windhover.ui.pages.build import NO_DPS, RECALC_DPS
        text = gear_build().replace('value="1915074.4"', 'value="0"')
        page = self.page_for(text)
        self.assertEqual(page.tiles["dps"].value.text(), NO_DPS)      # the saved skill: none
        self.app.set_pob_dps_skill({"skill": "Frostbolt"})
        page.refresh()
        tile = page.tiles["dps"]
        self.assertEqual(tile.value.text(), RECALC_DPS)
        self.assertIn("Frostbolt", tile.value.toolTip())
        self.assertIn("Recalculate", tile.value.toolTip())
        self.assertTrue(page.recalculate.isVisible())
        self.assertIsNone(self.app._pob)                                # nothing started

    def test_the_page_grows_with_the_window(self):
        """v0.44.1: larger slots and right-column text in a large window; jewels spread
        evenly over their lines; the build names before the class and level."""
        from windhover.ui import kit
        from windhover.ui.inventory import UNIT_MAX
        sizes = {}
        for size in ((1280, 800), (1920, 1080)):
            if self.app is not None:
                self.app.quit()
            page = self.page_for(gear_build(jewels=11), size=size)
            self.qt.processEvents()
            sizes[size] = (page.inventory.unit, kit.font_scale_of(page.overview_card),
                           page.overview_card.width())
            lines: dict[int, int] = {}
            for slot in page.jewels.slots:
                lines[slot.y()] = lines.get(slot.y(), 0) + 1
            with self.subTest(size=size):
                self.assertLessEqual(max(lines.values()) - min(lines.values()), 1, lines)
                view = page.scroll.viewport()   # the gear itself never needs scrolling
                gear = page.gear_card
                self.assertLessEqual(gear.layout().heightForWidth(gear.width()), view.height())
        small, large = sizes[(1280, 800)], sizes[(1920, 1080)]
        self.assertGreaterEqual(small[0], UNIT_MAX)
        self.assertGreater(large[0], small[0] + 20)          # the gear grows
        self.assertEqual(small[1], 1.0)
        self.assertGreater(large[1], 1.0)                   # and the right column's text
        self.assertGreater(large[2], small[2])

    def test_the_sizes_come_from_the_page_room_not_from_the_layout(self):
        """v0.44.2 (the maintainer's report: maximised, the jewels flickered without end; once the
        app crashed): the scroll bar came when the grown gear overflowed, narrowed the
        viewport, the page sized itself again from that width, the gear shrank, the bar went:
        again and again. Now one calculation from the scroll area's own size and the
        content; the scroll bar's room is always kept free."""
        from PySide6.QtCore import Qt
        page = self.page_for(gear_build(jewels=11), size=(1920, 1080))
        plan = page.last_plan
        self.assertEqual(page.plan(), plan)          # the same result twice in a row
        self.assertEqual(page.plan(), plan)
        page._apply(plan)
        bar = page.scroll.verticalScrollBar()
        self.assertEqual(plan.content, page.scroll.width() - bar.sizeHint().width())
        self.assertEqual(page.content.width(), plan.content)
        # the scroll bar coming or going changes nothing
        calls = []
        original = page.plan
        page.plan = lambda: calls.append(1) or original()
        try:
            for policy in (Qt.ScrollBarPolicy.ScrollBarAlwaysOn,
                           Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
                           Qt.ScrollBarPolicy.ScrollBarAsNeeded):
                page.scroll.setVerticalScrollBarPolicy(policy)
                for _ in range(8):
                    self.qt.processEvents()
                self.assertEqual(calls, [], policy)
                self.assertEqual(page.content.width(), plan.content)
                self.assertEqual(page.gear_card.width(), plan.gear)
        finally:
            del page.plan
        # one resize, one calculation
        page.plan = lambda: calls.append(1) or original()
        try:
            self.app.main_window.resize(1700, 1000)
            for _ in range(8):
                self.qt.processEvents()
            self.assertEqual(len(calls), 1)
        finally:
            del page.plan

    def test_every_size_settles_in_one_calculation(self):
        """A sample of tests/build_page_sweep.py (run by hand: every 8 px from 1024 to the
        screen's width, heights every 40 px, 100 to 175 % scaling, 0 to 20 jewels)."""
        from tests.build_page_sweep import run
        for scale in (1.0, 1.75):
            with self.subTest(scale=scale):
                result = run(scale, step=384, jewels=(0, 11, 20), heights_step=480, timeout=300)
                self.assertEqual(result["problems"], [])
                self.assertGreater(result["checked"], 10)
                self.assertEqual(result["most_calculations_per_resize"], 1)

    def test_a_build_name_comes_before_its_class(self):
        from windhover.ui.pages.build import _BuildRow
        row = _BuildRow()
        self.addCleanup(row.deleteLater)
        entry = type("E", (), dict(path="x.xml", title="Twister Gemling FR",
                                   # longer than any class: cut in every font
                                   who="Gemling Legionnaire of the Long Name", level=97, problem="",
                                   mtime=0))()
        row.resize(330, 30)
        row.show_entry(entry, False, 86400 * 30)
        row._fit()
        self.assertEqual(row.name.text(), "Twister Gemling FR")
        name_needed = row.name.fontMetrics().horizontalAdvance("Twister Gemling FR")
        room = 330 - 20 - 20 - row.age.sizeHint().width()
        shown = row.who.fontMetrics().horizontalAdvance(row.who.text())
        self.assertLessEqual(name_needed + shown, room + 4)
        self.assertTrue(row.who.text().endswith("…"))
        self.assertIn("Gemling Legionnaire of the Long Name 97", row.who.toolTip())

    def test_a_full_build_fills_every_slot_with_its_symbol(self):
        page = self.page_for(gear_build())
        kinds = {"Weapon": "wand", "Offhand": "focus", "Helmet": "helmet", "Body Armour": "body",
                 "Gloves": "gloves", "Boots": "boots", "Amulet": "amulet", "Ring 1": "ring",
                 "Ring 2": "ring", "Belt": "belt", "Weapon Swap": "bow", "Offhand Swap": "quiver"}
        for name, kind in kinds.items():
            self.assertEqual(self.slots(page)[name].kind, kind, name)
            self.assertNotEqual(self.slots(page)[name].text(), "empty", name)
        self.assertEqual([s.kind for s in page.flasks.slots],
                         ["flask_life", "flask_mana", "charm", "charm", "charm"])
        self.assertEqual(self.slots(page)["Belt"].colour, "#d08a4f")      # unique
        self.assertEqual(self.slots(page)["Ring 2"].colour, "#8fa6d9")    # magic
        # the visible slots never overlap and stay inside the inventory
        shown = [s for s in self.slots(page).values() if s.isVisibleTo(page)]
        for i, a in enumerate(shown):
            self.assertTrue(page.inventory.rect().contains(a.geometry()), a.slot)
            for b in shown[i + 1:]:
                self.assertFalse(a.geometry().intersects(b.geometry()), (a.slot, b.slot))
        self.assertEqual(len(page.gear_rows), 17)

    def test_weapon_sets_switch_and_are_remembered(self):
        page = self.page_for(gear_build())
        self.assertEqual(page.weapon_sets.value(), "1")                  # the PoB file's
        self.assertFalse(page.weapon_sets.button("3").isVisibleTo(page))   # no third set
        self.assertTrue(self.slots(page)["Weapon"].isVisibleTo(page))
        self.assertFalse(self.slots(page)["Weapon Swap"].isVisibleTo(page))
        page.weapon_sets.button("2").click()
        self.assertTrue(self.slots(page)["Weapon Swap"].isVisibleTo(page))
        self.assertFalse(self.slots(page)["Weapon"].isVisibleTo(page))
        self.assertEqual(self.slots(page)["Weapon Swap"].geometry(),
                         self.slots(page)["Weapon"].geometry())            # the same place
        self.assertEqual(self.saved().build_weapon_set, 2)
        page.refresh()
        self.assertEqual(page.weapon_sets.value(), "2")

    def test_the_second_set_shows_first_when_the_file_uses_it(self):
        page = self.page_for(gear_build(second_set=True))
        self.assertEqual(page.weapon_sets.value(), "2")
        self.assertIn("active in the PoB file", page.weapon_sets.button("2").toolTip())

    def test_a_third_weapon_set_from_pob_0_25(self):
        """v0.79.12: a build with PoB 0.25.0's third weapon set active, a sword in its main
        hand: Weapon set III is offered and shown first, in the first set's places; a build
        without one has only I and II."""
        text = gear_build().replace('<ItemSet useSecondWeaponSet="false"', '<ItemSet weaponSet="3"')
        text = text.replace("</Items>", '<Item id="90">\nRarity: RARE\nThird Edge\nShortsword\n'
                            'Requires Level 40\n</Item>\n</Items>').replace(
            '</ItemSet>', '<Slot name="Weapon 1 Set 3" itemId="90"/><Slot name="Weapon 2 Set 3" '
                          'itemId="0"/></ItemSet>')
        page = self.page_for(text)
        self.assertTrue(page.weapon_sets.button("3").isVisibleTo(page))
        self.assertEqual(page.weapon_sets.value(), "3")                  # the PoB file's
        self.assertIn("active in the PoB file", page.weapon_sets.button("3").toolTip())
        slots = self.slots(page)
        self.assertTrue(slots["Weapon Set 3"].isVisibleTo(page))
        self.assertFalse(slots["Weapon"].isVisibleTo(page))
        self.assertFalse(slots["Weapon Swap"].isVisibleTo(page))
        self.assertEqual(slots["Weapon Set 3"].geometry(), slots["Weapon"].geometry())
        self.assertNotEqual(slots["Weapon Set 3"].text(), "empty")
        self.assertEqual(slots["Offhand Set 3"].text(), "empty")
        page.weapon_sets.button("1").click()
        self.assertTrue(slots["Weapon"].isVisibleTo(page))
        self.assertFalse(slots["Weapon Set 3"].isVisibleTo(page))
        self.assertEqual(self.saved().build_weapon_set, 1)

    def test_a_two_handed_weapon_shows_in_the_empty_off_hand(self):
        page = self.page_for(gear_build(two_handed=True))
        main, off = self.slots(page)["Weapon"], self.slots(page)["Offhand"]
        self.assertEqual(main.kind, "bow")
        self.assertEqual(off.text(), "empty")
        self.assertEqual(off.ghost, "Grim Song")
        self.assertEqual(off.kind, "bow")
        page._hovered(off)
        self.assertIn("Grim Song is two-handed", " ".join(page.tip.lines()))

    def test_a_third_ring_gets_its_own_slot(self):
        page = self.page_for(gear_build(ring3=True))
        ring = self.slots(page)["Ring 3"]
        self.assertTrue(ring.isVisibleTo(page))
        self.assertEqual(ring.text(), "Third Loop")
        self.assertIn("Ring 3", page.gear_rows)

    def test_seventeen_jewels_all_fit_at_every_size(self):
        from tests.layout_check import squeezed
        for size in ((1024, 640), (1280, 800), (1920, 1080)):
            with self.subTest(size=size):
                if self.app is not None:
                    self.app.quit()
                page = self.page_for(gear_build(jewels=17), size=size)
                self.assertEqual(self.app.main_window.size().toTuple(), size)
                jewels = page.jewels.slots
                self.assertEqual(len(jewels), 17)
                self.assertEqual(jewels[0].text(), "Jewel 1 Shine · Emerald")
                for i, a in enumerate(jewels):
                    self.assertTrue(a.isVisibleTo(page))
                    self.assertTrue(page.jewels.rect().contains(a.geometry()), a.slot)
                    for b in jewels[i + 1:]:
                        self.assertFalse(a.geometry().intersects(b.geometry()))
                self.assertEqual(squeezed(page), [])

    def test_nothing_important_scrolls_at_1280_by_800(self):
        page = self.page_for(gear_build(ring3=True, jewels=6))
        view = page.scroll.viewport()
        for widget in (page.inventory, page.flasks, page.jewels, page.tiles_box,
                       page.recalculate.parentWidget(), page.sets_box):
            from PySide6.QtCore import QPoint
            bottom = widget.mapTo(view, QPoint(0, widget.height())).y()
            self.assertLessEqual(bottom, view.height(), type(widget).__name__)

    @on_a_normal_screen   # the 1280 px window is wider than an 800 px one
    def test_the_tooltip_is_its_own_window_beside_the_item_on_the_screen(self):
        """v0.44.0: a focus-free window beside the slot, never covering it, fully on the
        screen (it may reach past the main window)."""
        from PySide6.QtCore import QPoint, QRect, Qt
        from PySide6.QtGui import QGuiApplication
        for size in ((1024, 640), (1280, 800)):
            if self.app is not None:
                self.app.quit()
            page = self.page_for(gear_build(jewels=17), size=size)
            screen = QGuiApplication.primaryScreen().availableGeometry()
            for slot in list(self.slots(page).values()) + page.flasks.slots + page.jewels.slots:
                if not slot.isVisibleTo(page):
                    continue
                with self.subTest(size=size, slot=slot.slot):
                    page._hovered(slot)
                    tip = page.tip
                    self.assertTrue(tip.isVisible())
                    self.assertTrue(tip.isWindow())
                    self.assertTrue(tip.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
                    self.assertTrue(tip.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
                    anchor = QRect(slot.mapToGlobal(QPoint(0, 0)), slot.size())
                    self.assertFalse(tip.geometry().intersects(anchor))
                    self.assertTrue(screen.contains(tip.geometry()))
                    self.assertLessEqual(tip.width(), 440)
                    self.assertGreaterEqual(tip.width(), 380)
        page._hovered(None)
        self.assertFalse(page.tip.isVisible())

    @unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
    def test_the_build_tooltip_has_no_item_picture_and_centred_values(self):
        """v0.44.4 (the maintainer's wish): the page shows the item's picture large right beside
        the tooltip, so the tooltip leaves its small one out (the trade results keep it) and
        centres the values; even when the picture is loaded."""
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QLabel
        page = self.page_for(gear_build())
        slot = self.slots(page)["Helmet"]
        view, _pictures = page._tip_view(slot)
        view.icon = "https://web.poecdn.com/gen/image/x/Helmet.png"
        picture = QPixmap(40, 40)
        page.tip.show_for(slot, None, view, {view.icon: picture})
        card = page.tip.card
        self.assertIsNone(card.picture)
        values = card.findChildren(QLabel, "tipProperty")
        self.assertTrue(values)
        middle = card.width() / 2
        for label in values:
            centre = label.mapTo(card, QPoint(0, 0)).x() + label.width() / 2
            self.assertLess(abs(centre - middle), 2, label.text())
        page._hovered(None)

    def test_place_beside_takes_the_roomier_side_and_stays_on_the_screen(self):
        from PySide6.QtCore import QRect, QSize
        from windhover.ui.item_card import place_beside
        screen = QRect(0, 0, 1920, 1080)
        size = QSize(420, 600)
        for anchor, side in ((QRect(300, 200, 100, 100), "right"),
                             (QRect(1500, 200, 100, 100), "left"),
                             (QRect(900, 900, 100, 100), "right")):
            with self.subTest(anchor=anchor):
                r = QRect(place_beside(anchor, size, screen), size)
                self.assertFalse(r.intersects(anchor))
                self.assertTrue(screen.contains(r))
                if side == "right":
                    self.assertGreater(r.left(), anchor.right())
                else:
                    self.assertLess(r.right(), anchor.left())

    def test_pictures_come_from_the_cache_and_downloads_only_on_the_click(self):
        cached_url, missing_url = ICON.format("aaa"), ICON.format("bbb")
        icons = FakeIcons({cached_url: png_bytes()})
        links = [{"rarity": "Unique", "name": "Headhunter", "icon": cached_url,
                  "baseType": "Heavy Belt"},
                 {"rarity": "Rare", "name": "x", "baseType": "Silk Robe", "icon": missing_url}]
        page = self.page_for(gear_build(), icons=icons, links=links)
        self.assertIsNotNone(self.slots(page)["Belt"].picture)          # from the cache
        self.assertIsNone(self.slots(page)["Body Armour"].picture)      # Sacrosanctum: unique,
        self.assertIsNone(self.slots(page)["Helmet"].picture)           # matched by name only
        self.assertIn("1 of 17 items with a picture", page.pictures_line.text())
        self.assertFalse(page.load_pictures.isVisibleTo(page))          # nothing more known
        self.assertEqual(icons.downloads, [])
        # a rare on a base a search has shown: known, not cached; only the click fetches it
        self.app.icon_links().remember_item({"rarity": "Rare", "baseType": "Twig Circlet",
                                             "icon": missing_url})
        page.refresh()
        self.assertTrue(page.load_pictures.isVisibleTo(page))
        self.assertEqual(page.load_pictures.text(), "Load 1 picture")
        for _ in range(3):
            page.refresh()
            self.qt.processEvents()
        self.assertEqual(icons.downloads, [])                            # never without it
        page.load_pictures.click()
        _wait_for(lambda: self.slots(page)["Helmet"].picture is not None, 10)
        self.assertEqual(icons.downloads, [missing_url])
        self.assertIsNotNone(self.slots(page)["Helmet"].picture)
        self.assertFalse(page.load_pictures.isVisibleTo(page))
        self.assertIn("2 of 17", page.pictures_line.text())

    def test_repoe_pictures_after_update_item_names_only_on_the_click(self):
        """v0.37.0: items no Search has shown get RePoE's picture (paths from Update item
        names); a trade link still wins; runes' pictures load with them."""
        import json
        from windhover.pricing.names_update import picture_url
        art = "Art/2DItems/{}.dds"
        (self.settings_path.parent / "item_pictures.json").write_text(json.dumps({
            "unique": {"Sacrosanctum": art.format("Armours/BodyArmours/Uniques/Sacrosanctum"),
                       "Headhunter": art.format("Belts/Uniques/Headhunter")},
            "base": {"Silk Gloves": art.format("Armours/Gloves/Basetypes/GlovesInt01"),
                     "Iron Rune": art.format("Currency/Runes/IronRune")}}),
            encoding="utf-8")
        trade = ICON.format("hh")
        icons = FakeIcons()
        text = gear_build().replace("+12% to Cold Resistance",
                                    "Sockets: S S\nRune: Iron Rune\nRune: Iron Rune\n"
                                    "Implicits: 0\n+12% to Cold Resistance")
        page = self.page_for(text, icons=icons,
                             links=[{"rarity": "Unique", "name": "Headhunter", "icon": trade}])
        sacro = picture_url(art.format("Armours/BodyArmours/Uniques/Sacrosanctum"))
        gloves = picture_url(art.format("Armours/Gloves/Basetypes/GlovesInt01"))
        rune = picture_url(art.format("Currency/Runes/IronRune"))
        self.assertEqual(sorted(page.missing_pictures()), sorted([trade, sacro, gloves, rune]))
        self.assertEqual(page.load_pictures.text(), "Load 4 pictures")
        self.assertEqual(icons.downloads, [])                            # nothing on its own
        page.load_pictures.click()
        _wait_for(lambda: len(icons.downloads) == 4, 10)
        self.assertEqual(sorted(icons.downloads), sorted([trade, sacro, gloves, rune]))
        _wait_for(lambda: page.missing_pictures() == [], 10)
        self.assertIsNotNone(self.slots(page)["Body Armour"].picture)
        self.assertIsNotNone(self.slots(page)["Gloves"].picture)

    def repoe_page(self, icons):
        import json
        art = "Art/2DItems/{}.dds"
        (self.settings_path.parent / "item_pictures.json").write_text(json.dumps({
            "unique": {"Sacrosanctum": art.format("Armours/BodyArmours/Uniques/Sacrosanctum"),
                       "Headhunter": art.format("Belts/Uniques/Headhunter")},
            "base": {"Silk Gloves": art.format("Armours/Gloves/Basetypes/GlovesInt01")}}),
            encoding="utf-8")
        return self.page_for(gear_build(), icons=icons)

    def test_each_picture_shows_as_it_arrives_with_the_progress(self):
        """v0.39.1: "Loading 1 of 3…" while the click's pictures come in, each shown at
        once."""
        icons = GatedIcons()
        page = self.repoe_page(icons)
        self.assertEqual(page.load_pictures.text(), "Load 3 pictures")
        page.load_pictures.click()
        _wait_for(lambda: len(page.missing_pictures()) == 2, 10)
        self.qt.processEvents()
        self.assertEqual(page.load_pictures.text(), "Loading 1 of 3…")
        self.assertFalse(page.load_pictures.isEnabled())
        shown = [s for s in ("Belt", "Body Armour", "Gloves") if self.slots(page)[s].picture]
        self.assertEqual(len(shown), 1)                       # the first, before the others
        icons.gate.set()
        _wait_for(lambda: page.missing_pictures() == [], 10)
        self.assertFalse(page.load_pictures.isVisibleTo(page))
        self.assertEqual(len(icons.downloads), 3)

    def test_a_429_stops_the_rest_and_says_so(self):
        """v0.39.1: the source answering 429 / 503 stops the click's batch (the rest is not
        sent) and the page says why and when to retry."""
        icons = GatedIcons(stop_at=1)
        icons.gate.set()
        page = self.repoe_page(icons)
        page.load_pictures.click()
        _wait_for(lambda: "Pictures stopped" in page.pictures_line.text(), 10)
        for _ in range(5):
            self.qt.processEvents()
        self.assertEqual(len(icons.downloads), 2)            # the third never sent
        self.assertIn("Pictures stopped: repoe-fork.github.io answered 429 (too many "
                      "requests); retry in 42s.", page.pictures_line.text())
        self.assertTrue(page.load_pictures.isEnabled())
        self.assertEqual(page.load_pictures.text(), "Load 2 pictures")
        icons.stop_at = None                                  # the next click starts again
        page.load_pictures.click()
        _wait_for(lambda: page.missing_pictures() == [], 10)
        self.assertNotIn("Pictures stopped", page.pictures_line.text())


class IconLinksTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = self.dir / "icon_links.json"

    def links(self, **kw):
        from windhover.pricing.icon_links import IconLinks
        return IconLinks(self.path, **kw)

    def test_only_the_name_and_link_are_kept_never_seller_data(self):
        listing_item = {"rarity": "Rare", "name": "Doom Loop", "baseType": "Amethyst Ring",
                        "icon": ICON.format("ring"), "id": "abc123", "note": "~price 5 divine",
                        "explicitMods": ["+30 to maximum Life"], "ilvl": 80}
        unique = {"frameType": 3, "rarity": "Unique", "name": "Headhunter",
                  "baseType": "Heavy Belt", "icon": ICON.format("hh")}
        links = self.links()
        self.assertEqual(links.remember([listing_item, unique]), 2)
        text = self.path.read_text(encoding="utf-8")
        for word in ("abc123", "price", "divine", "Doom Loop", "maximum Life", "seller",
                     "account", "ilvl"):
            self.assertNotIn(word, text)
        data = json.loads(text)
        self.assertEqual(data["base"], {"Amethyst Ring": ICON.format("ring")})
        self.assertEqual(data["unique"], {"Headhunter": ICON.format("hh")})
        again = self.links()
        self.assertEqual(again.link("Headhunter", "Heavy Belt", "Unique"), ICON.format("hh"))
        self.assertEqual(again.link("Other", "Amethyst Ring", "Rare"), ICON.format("ring"))
        self.assertEqual(again.link("Other", "Heavy Belt", "Unique"), "")   # by name only

    def test_links_on_other_hosts_or_paths_are_refused(self):
        links = self.links()
        for url in ("http://web.poecdn.com/gen/image/a/item.png",
                    "https://evil.example/gen/image/a/item.png",
                    "https://web.poecdn.com/other/a/item.png",
                    "https://web.poecdn.com/gen/image/a/item.gif", None, 5):
            self.assertFalse(links.remember_item({"baseType": "Silk Robe", "icon": url}), url)
        self.assertEqual(links.base, {})

    def test_the_file_is_size_limited_oldest_first(self):
        links = self.links(limit=3)
        for i in range(5):
            links.remember_item({"baseType": f"Base {i}", "icon": ICON.format(i)})
        self.assertEqual(list(links.base), ["Base 2", "Base 3", "Base 4"])

    def test_the_saved_fetches_are_read_once(self):
        folder = self.dir / "trade_fetch"
        folder.mkdir()
        (folder / "one.json").write_text(json.dumps({"result": [
            {"id": "x", "listing": {"account": {"name": "Someone"}, "price": {"amount": 1}},
             "item": {"rarity": "Unique", "name": "Widowhail", "baseType": "Crude Bow",
                      "icon": ICON.format("w")}}]}), encoding="utf-8")
        links = self.links()
        self.assertEqual(links.read_samples(folder), 1)
        self.assertNotIn("Someone", self.path.read_text(encoding="utf-8"))
        (folder / "two.json").write_text(json.dumps({"result": [
            {"item": {"baseType": "Silk Robe", "icon": ICON.format("s")}}]}), encoding="utf-8")
        self.assertEqual(self.links().read_samples(folder), 0)          # once only
        self.assertEqual(self.links().link("Widowhail", "", "Unique"), ICON.format("w"))

    def test_a_damaged_file_is_ignored(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.links().base, {})


if __name__ == "__main__":
    unittest.main()
