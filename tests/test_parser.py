import unittest
from datetime import datetime

from tests import FIXTURES
from windhover.logparser import events as ev
from windhover.logparser.parser import parse_line

P = "2026/09/22 21:50:33 23828250 2caa229f [INFO Client 1234] "


class ParseLineTests(unittest.TestCase):
    def test_area_entered(self):
        e = parse_line('2026/09/22 21:50:33 23828250 2caa229f [DEBUG Client 1234] '
                       'Generating level 80 area "MapAlpineRidge" with seed 1968127988')
        self.assertEqual(
            e, ev.AreaEntered(datetime(2026, 9, 22, 21, 50, 33), 23828250,
                              "MapAlpineRidge", 80, 1968127988))

    def test_loading_screen(self):
        e = parse_line(P + "[LOADING SCREEN] (The Dreadnought Hideout) Duration = 4.72968 seconds")
        self.assertIsInstance(e, ev.LoadingScreenFinished)
        self.assertEqual((e.area_name, e.seconds), ("The Dreadnought Hideout", 4.72968))

    def test_death_and_suicide(self):
        e = parse_line(P + ": TestHero has been slain.")
        self.assertEqual((type(e), e.name, e.suicide), (ev.PlayerDied, "TestHero", False))
        e = parse_line(P + ": ___Test___ has committed suicide.")
        self.assertEqual((e.name, e.suicide), ("___Test___", True))

    def test_level_up_with_multiword_class(self):
        e = parse_line(P + ": Other_Player (Gemling Legionnaire) is now level 25")
        self.assertEqual((e.name, e.char_class, e.level), ("Other_Player", "Gemling Legionnaire", 25))

    def test_non_latin_name(self):
        e = parse_line(P + ": 猫狗猫 has been slain.")
        self.assertEqual(e.name, "猫狗猫")

    def test_focus_and_afk(self):
        self.assertEqual(parse_line(P + "[WINDOW] Gained focus").focused, True)
        self.assertEqual(parse_line(P + "[WINDOW] Lost focus").focused, False)
        self.assertEqual(parse_line(P + ': AFK mode is now ON. Autoreply "This player is AFK."').afk, True)
        self.assertEqual(parse_line(P + ": AFK mode is now OFF.").afk, False)

    def test_game_start_and_close(self):
        e = parse_line("2026/08/23 18:24:34 ***** LOG FILE OPENING *****")
        self.assertEqual(e, ev.GameStarted(datetime(2026, 8, 23, 18, 24, 34), None))
        self.assertIsInstance(parse_line(P + "Closing game gracefully"), ev.GameClosed)

    def test_disconnect(self):
        e = parse_line(P + "Abnormal disconnect: Connection lost.")
        self.assertEqual(e.reason, "Connection lost.")

    def test_trailing_whitespace_and_crlf(self):
        e = parse_line(P + ": TestHero has been slain.  \r\n")
        self.assertEqual(e.name, "TestHero")

    def test_kulemaks_fight_lines_and_nothing_else(self):
        """1.0.1.17: a fight boss's line (data/areas.json "fight") is an event with the
        speaker only; his greeting, other speakers and chat are not."""
        prefix = "2026/12/15 23:23:22 50681125 3ef23181 [INFO Client 15556] "
        event = parse_line(prefix + "Kulemak: Closer... come...")
        self.assertIsInstance(event, ev.BossFightLine)
        self.assertEqual((event.speaker, event.time, event.tick_ms),
                         ("Kulemak", datetime(2026, 12, 15, 23, 23, 22), 50681125))
        self.assertFalse(hasattr(event, "text"))
        for msg in ("Kulemak: You enter... my Well of Souls... You are no Lich...",
                    "Lurking Creature: A desecration!", "#Kulemak: Closer... come...",
                    "$Kulemak: wts", "@From Kulemak: hi", "Kulemaks: Closer... come...",
                    ": You have received 3 Abyss Atlas Skill Points."):
            with self.subTest(msg=msg):
                self.assertIsNone(parse_line(prefix + msg))

    def test_chat_never_parsed_even_if_it_imitates_game_lines(self):
        for sigil in ["#ChatPerson: ", "$Seller: ", "%Friend: ", "&Guild: ",
                      "@From ChatPerson: ", "@To ChatPerson: "]:
            for fake in [": TestHero has been slain.", "TestHero has been slain.",
                         'Generating level 80 area "MapFake" with seed 1',
                         ": AFK mode is now ON."]:
                with self.subTest(line=sigil + fake):
                    self.assertIsNone(parse_line(P + sigil + fake))

    def test_ignored_lines(self):
        for msg in [
            "Connecting to instance server at 192.0.2.10:21360 ",  # never keep IPs
            ": OtherPlayer has joined the area.",
            "The King in the Mists: You've returned... to me...",
            "[SCENE] Set Source [Atlas]",
            ": 9 Items identified",
            "",
        ]:
            with self.subTest(msg=msg):
                self.assertIsNone(parse_line(P + msg))

    def test_garbage_lines(self):
        for line in ["", "skill_instance_id: 1073741837", "\x00\x00�",
                     "2026/09/22 21:50:33 not a real line"]:
            with self.subTest(line=line):
                self.assertIsNone(parse_line(line))

    def test_fixture_file_event_sequence(self):
        lines = (FIXTURES / "client_sample.txt").read_text(encoding="utf-8").splitlines()
        events = [e for e in map(parse_line, lines) if e is not None]
        self.assertEqual([type(e).__name__ for e in events], [
            "GameStarted", "FocusChanged", "AreaEntered", "LoadingScreenFinished",
            "AreaEntered", "LoadingScreenFinished", "PlayerDied", "PlayerDied",
            "LevelUp", "LevelUp", "FocusChanged", "AreaEntered", "AreaEntered",
            "AfkChanged", "AfkChanged", "Disconnected", "GameClosed",
        ])
        # No event may carry the IP address or chat text.
        dump = repr(events)
        self.assertNotIn("192.0.2.10", dump)
        self.assertNotIn("ChatPerson", dump)
        self.assertNotIn("MapFake", dump)


if __name__ == "__main__":
    unittest.main()
