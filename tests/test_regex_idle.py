"""A builder tab that is shown is idle (fix/regex-cpu, the player's report of 2026-12-23: the
Regex page's Waystones, Tablets and Items tabs used a full processor core while open, also
minimised or behind the game; the high CPU log named regex_builder.py's layout).

1.0.14.2: OptionForm.set_across asked for a new layout on every call, also with nothing
changed, and a layout request makes the builder place its options, which calls it again.
1.0.14.3: the room the tight options save was worked out at the panel's outer width, so at a
few window sizes the options went tight and open again without end."""
import unittest
from unittest import mock

import tests
from tests.test_ui import UiTestCase

BUILDERS = ("waystone", "tablet", "relic", "item")


@tests.needs_regex_data
class BuilderIdleTests(UiTestCase):
    def open_regex(self):
        app = self.make_app(overlay=False)
        app.open_main_window()
        self.window = app.main_window
        self.window.show_page("Regex")
        return next(p for name, _, p in self.window.pages if name == "Regex")

    def placed_after_settling(self, passes=20) -> int:
        """How often a builder still places its options once it had time to settle."""
        from windhover.ui.pages.regex_builder import BuilderPage
        for _ in range(passes):
            self.qt.processEvents()
        real, placed = BuilderPage._place_options, []

        def counted(builder):
            placed.append(builder)
            real(builder)
        with mock.patch.object(BuilderPage, "_place_options", counted):
            for _ in range(passes):
                self.qt.processEvents()
        return len(placed)

    def test_a_shown_builder_stops_laying_itself_out_in_both_layouts(self):
        page = self.open_regex()
        for key in BUILDERS:
            page.show_view(key)
            builder = page.builders[key]
            for layout in ("expanded", "compact"):
                if layout == "compact":
                    if builder.options_panel is None:   # relics have no options: one layout
                        break
                    builder.toggle_layout()
                with self.subTest(builder=key, layout=layout):
                    self.assertEqual(self.placed_after_settling(), 0)

    def test_the_options_height_and_what_tight_saves_are_for_the_same_width(self):
        """What the tight options save is worked out inside the panel's margins, at the width
        its height was asked for: at another width the rows can take another number of lines,
        and then the choice between tight and open depends on its own result. The window
        sizes where that went on without end are checked with Windows' fonts
        (tests/idle_scan.py)."""
        page = self.open_regex()
        for theme in ("violet", "yule"):   # panels with side margins (Gold has none)
            self.window.set_theme(theme)
            for key in ("waystone", "tablet", "item"):
                page.show_view(key)
                builder = page.builders[key]
                form, panel = builder.options, builder.options_panel
                for layout in ("expanded", "compact"):
                    if builder.expanded != (layout == "expanded"):
                        builder.toggle_layout()
                    self.placed_after_settling(8)
                    with mock.patch.object(form, "tight_saves",
                                           side_effect=form.tight_saves) as saves, \
                            mock.patch.object(panel, "heightForWidth",
                                              side_effect=panel.heightForWidth) as height:
                        builder._place_options()
                    own = panel.contentsMargins()
                    with self.subTest(theme=theme, builder=key, layout=layout):
                        self.assertGreater(own.left() + own.right(), 0)
                        saves.assert_called_once_with(height.call_args_list[0].args[0]
                                                      - own.left() - own.right())
                        if layout == "expanded":
                            saves.assert_called_once_with(form.width())


if __name__ == "__main__":
    unittest.main()
