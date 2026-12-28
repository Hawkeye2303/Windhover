"""The look (v0.33.0, docs/ui.md): three themes from tokens, two settings (the main window and
the in-game windows), no theme checks in pages, contrast of every text token, and a switch
that keeps everything typed, picked and scrolled. Offscreen; sends nothing."""
import ast
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import QApplication, UiTestCase

PAGES = Path(__file__).resolve().parents[1] / "src" / "windhover" / "ui" / "pages"
KEYS = ("gold", "blue", "violet", "yule", "breach", "cyberpunk")
# tokens that name a theme's style: a page reading one to decide what to show is a theme check
STYLE_TOKENS = {"key", "name", "panel", "nav", "tabs", "heading", "mark", "backdrop",
                "header_rule", "chart_gradient", "frame_art", "voice", "stone_light", "cyber"}


def _theme_like(node: ast.Attribute) -> bool:
    """`theme`, `self.theme`, `theme_of(self)`, `self.window_theme`, ...; a bare `t` too, for
    the style tokens (`key` and `name` are common names: a tier's or a tablet type's)."""
    source = ast.unparse(node.value)
    return "theme" in source.lower() or (source == "t" and node.attr not in ("key", "name"))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class ThemeTokenTests(unittest.TestCase):
    def test_every_text_token_has_enough_contrast_on_every_surface(self):
        """At least 4.5:1, help texts and the tinted want/exclude rows included (only the
        disabled colour is exempt, as WCAG allows)."""
        from windhover.ui import themes
        for key in KEYS:
            t = themes.THEMES[key]
            for name, colour, surface, behind in themes.text_pairs(t):
                with self.subTest(theme=key, text=name, surface=surface):
                    self.assertGreaterEqual(themes.contrast(colour, behind), 4.5)

    def test_in_game_meaning_colours_are_readable_in_every_theme(self):
        """v0.35.x: rarities, mod kinds, item flags and the 'Fractured Only' pill, on the
        in-game windows' fill, on their inner panels (the estimate) and on a kind badge's
        tint of its own colour: at least 4.5:1."""
        from windhover.ui import ingame, themes
        for key in KEYS:
            t = themes.THEMES[key]
            colours = {**{f"rarity {k}": v for k, v in ingame.RARITY.items()},
                       **{f"mod {k}": ingame.mod_colour(k, t)
                          for k in [*ingame.MODS, "property", "corruption"]},
                       **{f"flag {k}": ingame.flag_colour(k, t)
                          for k in [*ingame.FLAGS, "Corrupted"]},
                       # v0.36.0: the tooltip's kind words and value tones
                       **{f"kind {k}": ingame.kind_word_colour(k, t)
                          for k in ingame.KIND_WORDS},
                       **{f"tone {k}": ingame.tone_colour(k, t)
                          for k in ("label", "value", "augmented", "bad", "fire", "cold",
                                    "lightning", "chaos")}}
            for name, colour in colours.items():
                behind = {"fill": t.panel_fill, "surface": t.surface}
                if name in ("mod fractured", "mod crafted", "mod desecrated"):   # badged
                    behind["badge"] = themes.mix(t.panel_fill, colour, 0.16)
                for where, back in behind.items():
                    with self.subTest(theme=key, colour=name, on=where):
                        self.assertGreaterEqual(themes.contrast(colour, back), 4.5)

    def test_chart_colours_stand_out_from_the_panels(self):
        """Bars, the time colours and the graphic accent: at least 3:1 against the panel."""
        from windhover.ui import themes
        for key in KEYS:
            t = themes.THEMES[key]
            # the accent of lines and bars (Yule: its gold; its red only fills buttons)
            for name, colour in [("series", t.series), ("graphic", t.graphic),
                                 *t.time_colors.items()]:
                with self.subTest(theme=key, colour=name):
                    self.assertGreaterEqual(themes.contrast(colour, t.surface), 3.0)

    def test_green_and_red_only_mean_good_and_bad(self):
        """No accent, series or time colour is the good or bad colour of its theme."""
        from windhover.ui import themes
        for key in KEYS:
            t = themes.THEMES[key]
            others = {t.accent, t.accent_hi, t.graphic, t.series, *t.time_colors.values()}
            self.assertNotIn(t.good, others, key)
            self.assertNotIn(t.bad, others, key)

    def test_defaults_and_each_theme_has_its_menu_and_panels(self):
        from windhover.config.settings import Settings
        from windhover.ui import themes
        # v0.79.13 (the first-install test): Gold for both on a fresh install
        self.assertEqual((Settings().theme_main, Settings().theme_ingame), ("gold", "gold"))
        self.assertEqual([themes.THEMES[k].nav for k in KEYS],
                         ["sidebar", "rail", "topbar", "sidebar", "sidebar", "rail"])
        self.assertEqual([themes.THEMES[k].panel for k in KEYS], ["open", "card", "plate"] + ["card"] * 3)

    def test_only_windows_fonts(self):
        """Every font role names Windows fonts, or one of the app's own (themes.BUNDLED), and
        has a Windows font after its first choice."""
        from windhover.ui import themes
        windows = {"Segoe UI Variable", "Segoe UI", "Sitka", "Palatino Linotype", "Georgia",
                   "Bahnschrift SemiCondensed",   # Bahnschrift's own narrower width (Breach)
                   "Bahnschrift", "Cascadia Mono", "Consolas"}
        for key in KEYS:
            for role, spec in themes.THEMES[key].fonts.items():
                with self.subTest(theme=key, role=role):
                    self.assertLessEqual(set(spec.families), windows | set(themes.BUNDLED))
                    self.assertIn(spec.families[-1], windows)
                    self.assertGreaterEqual(len(spec.families), 2)


class NoThemeChecksInPagesTests(unittest.TestCase):
    def test_pages_never_ask_which_theme_is_on(self):
        """Pages use tokens and shared components only (docs/ui.md): no theme keys or theme
        objects named, no comparison or condition on a theme's key, name or style."""
        problems = []
        for path in sorted(PAGES.glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                where = f"{path.name}:{getattr(node, 'lineno', 0)}"
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and node.value.lower() in KEYS:
                    problems.append(f"{where} theme key {node.value!r}")
                if isinstance(node, (ast.Name, ast.Attribute)):
                    name = node.id if isinstance(node, ast.Name) else node.attr
                    if name in ("GOLD", "BLUE", "VIOLET", "YULE", "BREACH", "CYBERPUNK",
                                "LEGACY", "DEFAULT_MAIN",
                                "DEFAULT_INGAME"):
                        problems.append(f"{where} names the theme {name}")
                tests_ = []
                if isinstance(node, ast.Compare):
                    tests_ = [node.left, *node.comparators]
                elif isinstance(node, (ast.If, ast.IfExp, ast.While)):
                    tests_ = [node.test]
                elif isinstance(node, ast.BoolOp):
                    tests_ = list(node.values)
                for part in tests_:
                    if isinstance(part, ast.Attribute) and part.attr in STYLE_TOKENS \
                            and _theme_like(part):
                        problems.append(f"{where} checks {ast.unparse(part)}")
                if isinstance(node, ast.Subscript) and ast.unparse(node.value).endswith("THEMES"):
                    problems.append(f"{where} picks {ast.unparse(node)}")
        self.assertEqual(problems, [])


class ThemeSwitchTests(UiTestCase):
    def _picker(self, app):
        """The regex picker, built as its hotkey builds it, then closed again."""
        app.toggle_regex_picker()
        if app.regex_picker.isVisible():
            app.regex_picker.close_picker()
        return app.regex_picker

    def _open(self):
        app = self.make_app()
        app.open_main_window()
        self.qt.processEvents()
        return app, app.main_window

    def test_defaults_gold_for_both(self):
        # v0.79.13 (the first-install test; blue and violet before)
        app, w = self._open()
        self.assertEqual(w.window_theme.key, "gold")
        self.assertEqual(app.window.window_theme.key, "gold")
        self.assertEqual(self._picker(app).window_theme.key, "gold")

    @tests.needs_regex_data
    def test_switching_the_main_window_keeps_everything_and_leaves_the_ingame_look(self):
        from windhover.ui.pages.regex_builder import WANT
        app, w = self._open()
        w.show_page("Regex")
        page = w.current_page()
        page.show_view("tablet")
        self.qt.processEvents()
        builder = page.builders["tablet"]
        key = builder.mods.order_keys()[0] if hasattr(builder.mods, "order_keys") \
            else next(iter(builder.mods.rows))
        builder.mods.set_state(key, WANT)
        builder.filter.setText("a")
        builder.name.setText("My tablets")
        builder.name.setCursorPosition(3)
        self.qt.processEvents()
        bar = builder.mods.verticalScrollBar()
        bar.setValue(bar.maximum() // 2)
        before = dict(size=w.size().toTuple(), regex=builder.result.toPlainText(),
                      scroll=bar.value(), wanted=builder.mods.wanted())
        ingame = app.window.window_theme
        for theme_key in ("gold", "violet", "blue"):
            app.set_theme("main", theme_key)
            self.qt.processEvents()
            with self.subTest(theme=theme_key):
                self.assertEqual(w.window_theme.key, theme_key)
                self.assertIs(w.current_page(), page)
                self.assertIs(page.views.currentWidget(), builder)
                self.assertEqual(builder.filter.text(), "a")
                self.assertEqual(builder.name.text(), "My tablets")
                self.assertEqual(builder.mods.wanted(), before["wanted"])
                self.assertEqual(builder.result.toPlainText(), before["regex"])
                self.assertEqual(bar.value(), before["scroll"])
                self.assertEqual(w.size().toTuple(), before["size"])
                self.assertIs(app.window.window_theme, ingame)          # the other setting
                self.assertEqual(self.saved().theme_main, theme_key)  # saved at once
                self.assertEqual(self.saved().theme_ingame, "gold")

    def test_switching_the_ingame_look_leaves_the_main_window(self):
        app, w = self._open()
        picker = self._picker(app)
        price = app.price_window_widget()   # built once: follows from then on
        self.assertEqual(price.window_theme.key, app.settings.theme_ingame)
        main = w.window_theme
        opacity = app.window.opacity
        for theme_key in KEYS:
            app.set_theme("ingame", theme_key)
            with self.subTest(theme=theme_key):
                self.assertEqual(app.window.window_theme.key, theme_key)
                self.assertEqual(picker.window_theme.key, theme_key)
                self.assertEqual(price.window_theme.key, theme_key)
                self.assertEqual(price.results.tooltip.window_theme.key, theme_key)
                self.assertIs(w.window_theme, main)
                self.assertEqual(app.window.opacity, opacity)
                self.assertEqual(self.saved().theme_ingame, theme_key)
                self.assertEqual(self.saved().theme_main, "gold")

    def test_typed_settings_survive_a_switch(self):
        app, w = self._open()
        w.show_page("Settings")
        page = w.current_page()
        page.client_txt.setText("D:/typed/not saved/Client.txt")
        self.qt.processEvents()
        app.set_theme("main", "violet")
        self.qt.processEvents()
        self.assertIs(w.current_page(), page)
        self.assertEqual(page.client_txt.text(), "D:/typed/not saved/Client.txt")

    def test_appearance_previews_switch_and_show_the_choice(self):
        app, w = self._open()
        w.show_page("Settings")
        page = w.current_page()
        page.refresh()
        checked = {which: [b.key for b in buttons if b.isChecked()]
                   for which, buttons in page.theme_buttons.items()}
        self.assertEqual(checked, {"main": ["gold"], "ingame": ["gold"]})
        violet = next(b for b in page.theme_buttons["main"] if b.key == "violet")
        violet.click()
        self.qt.processEvents()
        self.assertEqual(w.window_theme.key, "violet")
        self.assertEqual(self.saved().theme_main, "violet")
        self.assertEqual(app.window.window_theme.key, "gold")
        self.assertTrue(violet.isChecked())
        blue = next(b for b in page.theme_buttons["ingame"] if b.key == "blue")
        blue.click()
        self.assertEqual(app.window.window_theme.key, "blue")
        self.assertEqual(w.window_theme.key, "violet")
        self.assertEqual(self.saved().theme_ingame, "blue")
        # each row is its own choice: the main row still shows violet
        self.assertEqual([b.key for b in page.theme_buttons["main"] if b.isChecked()], ["violet"])

    def test_a_saved_choice_is_used_on_the_next_start(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.theme_main, s.theme_ingame = "violet", "gold"
        s.save(self.settings_path)
        app, w = self._open()
        self.assertEqual(w.window_theme.key, "violet")
        self.assertEqual(app.window.window_theme.key, "gold")

    def test_an_existing_users_choice_is_kept(self):
        """v0.79.13: the new default is only for a fresh install; a settings file of before,
        which always holds both keys (the old defaults blue and violet included), keeps them."""
        import json
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.save(self.settings_path)
        data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        data.update(theme_main="blue", theme_ingame="violet")
        self.settings_path.write_text(json.dumps(data), encoding="utf-8")
        loaded = Settings.load(self.settings_path)
        self.assertEqual((loaded.theme_main, loaded.theme_ingame), ("blue", "violet"))

    def test_an_unknown_saved_theme_falls_back_to_the_default(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.theme_main, s.theme_ingame = "pink", ""
        s.save(self.settings_path)
        loaded = Settings.load(self.settings_path)
        self.assertEqual((loaded.theme_main, loaded.theme_ingame), ("gold", "gold"))

    def test_every_page_builds_in_every_theme(self):
        """Every page and Regex view is shown in each theme without an error and the window
        keeps its size (the cut-text check per size and scale is in test_ui's layout test)."""
        from windhover.ui.pages.regex import VIEWS
        app, w = self._open()
        size = w.size().toTuple()
        for theme_key in KEYS:
            app.set_theme("main", theme_key)
            for name, _, page in w.pages:
                w.show_page(name)
                if name == "Regex":
                    for key, _, _ in VIEWS:
                        page.show_view(key)
                        self.qt.processEvents()
                self.qt.processEvents()
                self.assertEqual(w.size().toTuple(), size, (theme_key, name))

    @tests.needs_regex_data
    def test_every_regex_view_builds_with_our_own_engine(self):
        """Every Regex view in every theme runs our engine (regex_engine/) on our data, and
        its footer names it (the only builders since v0.58.0)."""
        from windhover import APP_NAME
        from windhover.ui.pages.regex import VIEWS
        app, w = self._open()
        page = w.regex_page
        w.show_page("Regex")
        for theme_key in KEYS:
            app.set_theme("main", theme_key)
            for key, _, _ in VIEWS:
                page.show_view(key)
                self.qt.processEvents()
                if key != "saved":
                    builder = page.builders[key]
                    self.assertEqual(builder.load_error, "", key)
                    self.assertIn(f"{APP_NAME}'s own regex builder", builder.credit.text())
                    self.assertTrue(type(builder.data).__module__.startswith(
                        "windhover.regex_engine"), key)
                    self.assertEqual(builder.regex(), "", key)
        # used like the user does: two mods wanted (a minimum where offered), one excluded;
        # the field shows the engine's answer for exactly what the page reads
        from windhover.ui.pages.regex_builder import EXCLUDE, WANT
        for key in ("waystone", "tablet", "relic", "item"):
            page.show_view(key)
            self.qt.processEvents()
            builder = page.builders[key]
            for magic in ((False, True) if key == "item" else (False,)):
                if magic:
                    builder.rarity.button("magic").click()
                    self.qt.processEvents()
                keys = list(builder.mods.rows)
                for k in keys[:2]:
                    builder.mods.set_state(k, WANT)
                    if builder.mods.rows[k].value_edit is not None:
                        builder.mods.set_value(k, 1)
                builder.mods.set_state(keys[2], EXCLUDE)
                builder.update_result()
                shown = builder.result.toPlainText()
                self.assertTrue(shown, (key, magic))
                self.assertEqual(shown, builder.engine.build(builder.read_choices(),
                                                             builder.data), (key, magic))
                self.assertIn("!", shown, (key, magic))
                name, note = builder.describe()
                self.assertTrue(name and note, (key, magic))


if __name__ == "__main__":
    unittest.main()
