"""Discord Rich Presence (feature/discord-presence; docs/discord-presence.md): the local pipe
protocol against a fake Discord, the payload for every combination of switches, sending only
on changes, clearing (off, quit, the game closed) and Discord missing. No test reaches the
real Discord: tests/__init__.py points the pipe name at a prefix nobody serves."""
import itertools
import json
import os
import struct
import sys
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import system_fakes
from windhover import REPOSITORY_URL
from windhover.discord_presence import ipc
from windhover.discord_presence.ipc import (
    OP_CLOSE, OP_FRAME, OP_HANDSHAKE, OP_PING, OP_PONG, Connection, IpcError, PresenceLink,
)
from windhover.discord_presence.presence import (
    BUTTON_LABEL, BUTTON_URL, AreaShown, Config, DiscordPresence, Facts, NO_ID, Parts, activity,
    area_line,
)
from windhover.tracker.summary import summarize

START = datetime(2026, 12, 17, 20, 0, 0)
CONFIG = Config("123456789012345678", "windhover")


class FakeDiscord:
    """The Discord app's side of one pipe, in memory: reads our frames as Discord would and
    answers READY and each command's nonce. `frames`: every (op, payload) we sent."""

    def __init__(self, *, ready=True, error=None, ping_first=False, closed=False):
        self.frames: list[tuple[int, dict]] = []
        self._out = b""
        self.ready, self.error, self.ping_first, self.closed = ready, error, ping_first, closed
        self.is_closed = False
        self._in = b""

    # the stream the client sees
    def write(self, data: bytes) -> int:
        if self.closed or self.is_closed:
            raise BrokenPipeError("the pipe is gone")
        self._in += data
        while len(self._in) >= 8:
            op, length = struct.unpack("<II", self._in[:8])
            if len(self._in) < 8 + length:
                break
            payload = json.loads(self._in[8:8 + length] or b"{}")
            self._in = self._in[8 + length:]
            self.frames.append((op, payload))
            self._answer(op, payload)
        return len(data)

    def read(self, size: int) -> bytes:
        part, self._out = self._out[:size], self._out[size:]
        return part

    def close(self) -> None:
        self.is_closed = True

    def _send(self, op, payload):
        body = json.dumps(payload).encode()
        self._out += struct.pack("<II", op, len(body)) + body

    def _answer(self, op, payload):
        if op == OP_HANDSHAKE:
            if self.ready:
                self._send(OP_FRAME, {"cmd": "DISPATCH", "evt": "READY", "data": {"v": 1}})
            else:
                self._send(OP_CLOSE, {"code": 4000, "message": "Invalid Client ID"})
        elif op == OP_FRAME:
            if self.ping_first:
                self._send(OP_PING, {"x": 1})
            if self.error:
                self._send(OP_FRAME, {"cmd": payload["cmd"], "evt": "ERROR",
                                      "nonce": payload["nonce"],
                                      "data": {"code": 4000, "message": self.error}})
            else:
                self._send(OP_FRAME, {"cmd": payload["cmd"], "evt": None,
                                      "nonce": payload["nonce"], "data": {}})

    def activities(self) -> list:
        """What each SET_ACTIVITY asked for (None: cleared)."""
        return [p["args"].get("activity") for op, p in self.frames
                if op == OP_FRAME and p.get("cmd") == "SET_ACTIVITY"]


class Opener:
    """Stands in for open_pipe: hands out FakeDiscords, or None while Discord is missing."""

    def __init__(self, running=True, **kwargs):
        self.running, self.kwargs = running, kwargs
        self.opened: list[FakeDiscord] = []
        self.tries = 0

    def __call__(self):
        self.tries += 1
        if not self.running:
            return None
        self.opened.append(FakeDiscord(**self.kwargs))
        return self.opened[-1]


def facts(**kw) -> Facts:
    base = dict(playing=True, session_start=START, in_area=True, area_category="hideout",
                area_name="Frozen Lake Hideout", level=94, char_class="Spirit Walker")
    base.update(kw)
    return Facts(**base)


class ProtocolTests(unittest.TestCase):
    def test_hello_then_the_activity_with_our_process_id(self):
        d = FakeDiscord()
        conn = Connection(d, "42", pid=777)
        conn.set_activity({"details": "x"})
        self.assertEqual(d.frames[0], (OP_HANDSHAKE, {"v": 1, "client_id": "42"}))
        op, payload = d.frames[1]
        self.assertEqual((op, payload["cmd"], payload["args"]),
                         (OP_FRAME, "SET_ACTIVITY", {"pid": 777, "activity": {"details": "x"}}))
        conn.set_activity(None)   # clearing: no activity at all
        self.assertEqual(d.frames[2][1]["args"], {"pid": 777})

    def test_frames_are_little_endian_opcode_and_length(self):
        frame = ipc.encode(OP_FRAME, {"a": "é"})
        op, length = struct.unpack("<II", frame[:8])
        self.assertEqual((op, length, json.loads(frame[8:].decode())), (1, len(frame) - 8, {"a": "é"}))

    def test_a_ping_is_answered_with_a_pong(self):
        d = FakeDiscord(ping_first=True)
        Connection(d, "42", pid=1).set_activity({"details": "x"})
        self.assertIn((OP_PONG, {"x": 1}), d.frames)

    def test_an_unknown_application_id_is_refused_with_discords_words(self):
        with self.assertRaises(IpcError) as caught:
            Connection(FakeDiscord(ready=False), "42", pid=1)
        self.assertIn("Invalid Client ID", str(caught.exception))

    def test_discords_error_answer_is_raised(self):
        conn = Connection(FakeDiscord(error="bad activity"), "42", pid=1)
        with self.assertRaises(IpcError):
            conn.set_activity({"details": "x"})

    def test_an_oversized_frame_is_refused(self):
        class Big:
            def read(self, size):
                return struct.pack("<II", 1, ipc.MAX_FRAME + 1)[:size]
        with self.assertRaises(IpcError):
            ipc.read_frame(Big())

    def test_long_texts_are_cut_to_discords_limit(self):
        self.assertEqual(len(ipc.clip("x" * 300)), ipc.TEXT_MAX)

    def test_a_system_without_the_part_never_connects(self):
        system_fakes.use(self, "discord")
        self.assertIsNone(ipc.open_pipe())

    def test_no_pipe_opens_when_nobody_serves_it(self):
        self.assertTrue(ipc.pipe_prefix().startswith("\\\\?\\pipe\\windhover-test-"))
        self.assertIsNone(ipc.open_pipe())


class PayloadTests(unittest.TestCase):
    def test_every_combination_of_switches(self):
        for time_, char, area, button in itertools.product((False, True), repeat=4):
            parts = Parts(session_time=time_, character=char, area=area, button=button)
            with self.subTest(parts=parts):
                got = activity(facts(), parts, "windhover", "Windhover", "Frozen Lake Hideout")
                if not (time_ or char or area):
                    self.assertIsNone(got)   # the button alone shows nothing
                    continue
                expect = {"assets": {"large_image": "windhover", "large_text": "Windhover"},
                          "instance": False}
                if char:
                    expect["details"] = "Level 94 Spirit Walker"
                if area:
                    expect["state"] = "Frozen Lake Hideout"
                if time_:
                    expect["timestamps"] = {"start": int(START.timestamp())}
                if button:
                    expect["buttons"] = [{"label": BUTTON_LABEL, "url": BUTTON_URL}]
                self.assertEqual(got, expect)

    def test_the_button_points_to_the_public_releases(self):
        self.assertEqual(BUTTON_LABEL, "Get Windhover")
        self.assertEqual(BUTTON_URL, REPOSITORY_URL + "/releases")

    def test_no_level_up_known_leaves_that_part_out(self):
        got = activity(facts(level=None, char_class=None), Parts(True, True, True, False),
                       "w", "W", "Frozen Lake Hideout")
        self.assertNotIn("details", got)
        self.assertEqual(got["state"], "Frozen Lake Hideout")

    def test_a_class_without_a_level_shows_the_class(self):
        got = activity(facts(level=None, char_class="Witch"), Parts(False, True, False, False),
                       "w", "W", None)
        self.assertEqual(got["details"], "Witch")

    def test_nothing_while_not_playing(self):
        self.assertIsNone(activity(facts(playing=False), Parts(True, True, True), "w", "W", "A"))


class Recorder:
    """A PresenceLink stand-in that records what it was asked."""

    def __init__(self):
        self.shown, self.closed, self.state = [], 0, ""

    def show(self, a):
        self.shown.append(a)

    def close(self, wait=0.5):
        self.closed += 1

    def wait_idle(self, timeout=2.0):
        return True


class ChangeTests(unittest.TestCase):
    def setUp(self):
        self.links = []
        self.p = DiscordPresence(CONFIG, "Windhover", link_factory=self._link)
        self.all = Parts(True, True, True, True)

    def _link(self):
        self.links.append(Recorder())
        return self.links[-1]

    def test_sent_once_then_only_on_a_change(self):
        for _ in range(5):
            self.p.refresh(facts(), self.all)
        self.assertEqual(self.p.sends, 1)
        self.p.refresh(facts(area_category="map", area_name="Alpine Ridge"), self.all)   # an area change
        self.p.refresh(facts(area_category="map", area_name="Alpine Ridge"), self.all)
        self.p.refresh(facts(area_category="map", area_name="Alpine Ridge", level=95), self.all)   # level-up
        self.assertEqual(self.p.sends, 3)
        shown = self.links[0].shown
        self.assertEqual([a["state"] for a in shown], ["Frozen Lake Hideout", "Alpine Ridge", "Alpine Ridge"])
        self.assertEqual(shown[-1]["details"], "Level 95 Spirit Walker")

    def test_a_new_area_waits_for_its_name(self):
        """The loading screen's line names the area a few seconds after it is entered: the
        last area stays until then, so one area change is one update."""
        self.p.refresh(facts(), self.all)
        self.p.refresh(facts(area_category="map", area_name=None), self.all)
        self.assertEqual(self.p.sends, 1)
        self.p.refresh(facts(area_category="map", area_name="Alpine Ridge"), self.all)
        self.assertEqual(self.p.sends, 2)

    def test_the_game_closing_clears_it(self):
        self.p.refresh(facts(), self.all)
        self.p.refresh(facts(playing=False), self.all)
        self.assertEqual(self.links[0].shown, [self.links[0].shown[0], None])
        self.p.refresh(facts(playing=False), self.all)
        self.assertEqual(self.p.sends, 2)

    def test_nothing_is_sent_before_anything_was_shown(self):
        self.p.refresh(facts(playing=False), self.all)
        self.assertEqual((self.p.sends, self.links), (0, []))

    def test_stop_clears_and_lets_go(self):
        self.p.refresh(facts(), self.all)
        self.p.stop()
        self.assertEqual((self.links[0].shown[-1], self.links[0].closed), (None, 1))
        self.p.refresh(facts(), self.all)   # on again: shown again, a fresh link
        self.assertEqual(len(self.links), 2)

    def test_a_switch_change_is_a_change(self):
        self.p.refresh(facts(), self.all)
        self.p.refresh(facts(), Parts(True, True, False, True))
        self.assertNotIn("state", self.links[0].shown[-1])

    def test_no_application_id_sends_nothing(self):
        p = DiscordPresence(Config("PUT-THE-DISCORD-APPLICATION-ID-HERE", "w"), "W",
                            link_factory=self._link)
        self.assertFalse(p.refresh(facts(), self.all))
        self.assertEqual((self.links, p.state), ([], NO_ID))

    def test_the_shipped_config_holds_the_placeholder_or_digits(self):
        config = Config.load()
        self.assertEqual(config.large_image, "windhover_logo")
        self.assertTrue(config.ready)   # the user's application (2026-12-17)
        self.assertEqual(config.application_id, "1583170424307449978")


class LinkTests(unittest.TestCase):
    """The worker thread over a fake Discord."""

    def make(self, opener):
        link = PresenceLink("42", opener=opener, pid=5)
        self.addCleanup(link.close)
        return link

    def test_shows_and_keeps_one_connection(self):
        opener = Opener()
        link = self.make(opener)
        link.show({"details": "a"})
        link.show({"details": "b"})
        self.assertTrue(link.wait_idle())
        self.assertEqual(len(opener.opened), 1)
        self.assertEqual(opener.opened[0].activities(), [{"details": "a"}, {"details": "b"}])
        self.assertEqual(link.state, ipc.SHOWN)

    def test_clearing_lets_go_of_the_pipe(self):
        opener = Opener()
        link = self.make(opener)
        link.show({"details": "a"})
        link.show(None)
        self.assertTrue(link.wait_idle())
        d = opener.opened[0]
        self.assertEqual(d.activities(), [{"details": "a"}, None])
        self.assertTrue(d.is_closed)
        self.assertEqual(d.frames[-1][0], OP_CLOSE)

    def test_close_clears_and_ends_the_thread(self):
        opener = Opener()
        link = self.make(opener)
        link.show({"details": "a"})
        link.wait_idle()
        thread = link._thread
        link.close(wait=2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(opener.opened[0].activities()[-1], None)

    def test_discord_missing_one_try_per_request_no_error(self):
        opener = Opener(running=False)
        link = self.make(opener)
        link.show({"details": "a"})
        self.assertTrue(link.wait_idle())
        self.assertEqual((opener.tries, link.state), (1, ipc.NOT_RUNNING))
        threading.Event().wait(0.2)   # nothing tries again by itself
        self.assertEqual(opener.tries, 1)
        opener.running = True        # Discord started: the next change shows it
        link.show({"details": "b"})
        self.assertTrue(link.wait_idle())
        self.assertEqual(opener.opened[0].activities(), [{"details": "b"}])

    def test_discord_quitting_reconnects_once_at_the_next_change(self):
        opener = Opener()
        link = self.make(opener)
        link.show({"details": "a"})
        link.wait_idle()
        opener.opened[0].closed = True   # Discord quit and came back
        link.show({"details": "b"})
        self.assertTrue(link.wait_idle())
        self.assertEqual(len(opener.opened), 2)
        self.assertEqual(opener.opened[1].activities(), [{"details": "b"}])

    def test_an_invalid_application_id_is_said_not_raised(self):
        link = self.make(Opener(ready=False))
        link.show({"details": "a"})
        self.assertTrue(link.wait_idle())
        self.assertIn("Invalid Client ID", link.state)


def logline(hms: str, text: str, day: str = "2026/12/17") -> str:
    """One made-up Client.txt line (fake names only)."""
    return f"{day} {hms} 1 a [INFO Client 1] {text}\n"


class LogStoreCase(unittest.TestCase):
    """A store and a made-up Client.txt in a temporary folder."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from windhover.storage import Store
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.folder = Path(self._dir.name)
        self.store = Store(self.folder / "test.db")
        self.addCleanup(self.store.close)

    def stored(self, *level_ups):
        from windhover.tracker.models import LevelUpRecord, Session
        session = Session(datetime(2026, 12, 1, 20, 0, 0), ended_at=datetime(2026, 12, 1, 22, 0))
        session.level_ups = [LevelUpRecord(t, name, cls, level, None)
                             for t, name, cls, level in level_ups]
        self.store.save_session(session)

    def live(self, lines: str = "", characters=("Osprey", "Kestrel"), current=None):
        from windhover.live import LiveTracking
        from windhover.logparser.areas import AreaClassifier
        from windhover.tracker import Tracker
        log = self.folder / "Client.txt"
        log.write_text(lines, encoding="utf-8")
        tracking = LiveTracking(log, Tracker(AreaClassifier.from_file(), characters), self.store,
                                current_character=current)
        self.addCleanup(lambda: tracking.close(close_store=False))
        return tracking

    def append(self, *lines):
        with (self.folder / "Client.txt").open("a", encoding="utf-8") as fh:
            fh.writelines(lines)

    def shown(self, tracking):
        current = tracking.current_record()
        if current is None:
            return None
        name, record = current
        return (name, record.char_class, record.level) if record else (name, None, None)


class CurrentCharacterTests(LogStoreCase):
    """The character being played (docs/discord-presence.md "The character"): each of My
    characters' latest level-up, and the current one: the saved pick, else the latest stored
    level-up's; then whoever of My characters a newer level-up, death or own local chat line
    names. Whispers, party, guild, trade and global chat and other players never count."""

    def test_stored_history_per_own_character(self):
        self.stored((datetime(2026, 12, 1, 20, 10), "Osprey", "Huntress", 70),
                    (datetime(2026, 12, 1, 21, 0), "osprey", "Amazon", 71),
                    (datetime(2026, 12, 1, 21, 10), "Kestrel", "Witch", 30),
                    (datetime(2026, 12, 1, 21, 30), "Someone", "Witch", 90))
        last = self.store.last_level_ups(["OSPREY", "kestrel"])
        self.assertEqual(sorted(last), ["kestrel", "osprey"])
        self.assertEqual((last["osprey"].char_class, last["osprey"].level), ("Amazon", 71))
        self.assertEqual(self.store.last_level_ups([]), {})
        self.assertEqual(self.store.last_level_ups(["Nobody"]), {})
        tracking = self.live()   # before any line: the latest stored level-up's character
        self.assertEqual(self.shown(tracking), ("Kestrel", "Witch", 30))

    def test_a_level_up_switches_and_other_players_never_count(self):
        self.stored((datetime(2026, 12, 1, 21, 0), "Osprey", "Amazon", 71))
        tracking = self.live()
        self.append(logline("20:00:00", ": Kestrel (Stormweaver) is now level 52"),
                    logline("20:00:01", ": Other_Player (Witch) is now level 99"))
        tracking.poll()
        self.assertEqual(self.shown(tracking), ("Kestrel", "Stormweaver", 52))
        self.append(logline("20:05:00", ": Osprey (Spirit Walker) is now level 94"))
        tracking.poll()
        self.assertEqual(self.shown(tracking), ("Osprey", "Spirit Walker", 94))
        self.assertEqual(tracking.characters["kestrel"].level, 52)   # each kept apart

    def test_a_death_switches(self):
        self.stored((datetime(2026, 12, 1, 21, 0), "Osprey", "Amazon", 71),
                    (datetime(2026, 12, 1, 20, 0), "Kestrel", "Witch", 30))
        tracking = self.live()
        self.append(logline("20:00:00", ": Kestrel has been slain."))
        tracking.poll()
        self.assertEqual(self.shown(tracking), ("Kestrel", "Witch", 30))

    def test_own_local_chat_switches_with_or_without_a_guild_tag(self):
        self.stored((datetime(2026, 12, 1, 21, 0), "Osprey", "Amazon", 71),
                    (datetime(2026, 12, 1, 20, 0), "Kestrel", "Witch", 30))
        tracking = self.live()
        self.append(logline("20:00:00", "Kestrel: anyone selling a wand"))
        tracking.poll()
        self.assertEqual(self.shown(tracking)[0], "Kestrel")
        self.append(logline("20:01:00", "<FAKE> Osprey: hello"))
        tracking.poll()
        self.assertEqual(self.shown(tracking)[0], "Osprey")

    def test_whispers_party_guild_trade_global_and_others_never_count(self):
        self.stored((datetime(2026, 12, 1, 21, 0), "Osprey", "Amazon", 71),
                    (datetime(2026, 12, 1, 20, 0), "Kestrel", "Witch", 30))
        tracking = self.live()
        self.append(logline("20:00:00", "@From Kestrel: hi"),
                    logline("20:00:01", "@To Kestrel: hi"),
                    logline("20:00:02", "%Kestrel: party"),
                    logline("20:00:03", "&Kestrel: guild"),
                    logline("20:00:04", "$Kestrel: WTS"),
                    logline("20:00:05", "#Kestrel: global"),
                    logline("20:00:06", "Other_Player: Kestrel: is now level 99"),
                    logline("20:00:07", "<Kestrel> Other_Player: hi"),
                    logline("20:00:08", ": Kestrel_2 (Witch) is now level 99"),
                    logline("20:00:09", ": Other_Player has been slain."),
                    logline("20:00:10", "Kestrelx: hi"))
        tracking.poll()
        self.assertEqual(self.shown(tracking), ("Osprey", "Amazon", 71))

    def test_a_saved_pick_outlives_older_replayed_lines(self):
        """The tray's pick (saved) beats the start's replay of older lines; a newer one wins."""
        self.stored((datetime(2026, 12, 17, 19, 0), "Osprey", "Amazon", 71),
                    (datetime(2026, 12, 1, 20, 0), "Kestrel", "Witch", 30))
        tracking = self.live(logline("19:30:00", ": Osprey has been slain."),
                             current={"name": "Kestrel", "at": "2026-12-17T20:00:00"})
        tracking.poll()   # the start's replay: older than the pick
        self.assertEqual(self.shown(tracking)[0], "Kestrel")
        self.append(logline("20:10:00", ": Osprey (Amazon) is now level 72"))
        tracking.poll()
        self.assertEqual(self.shown(tracking), ("Osprey", "Amazon", 72))
        tracking.pick_character("Kestrel", datetime(2026, 12, 17, 20, 20))
        self.assertEqual(tracking.current.to_setting(),
                         {"name": "Kestrel", "at": "2026-12-17T20:20:00"})

    def test_a_pick_without_any_level_up_has_the_name_only(self):
        tracking = self.live(current={"name": "Kestrel", "at": "2026-12-17T20:00:00"})
        self.assertEqual(self.shown(tracking), ("Kestrel", None, None))

    def test_saved_name_no_longer_mine_or_garbled_is_dropped(self):
        self.assertIsNone(self.live(current={"name": "Gone", "at": "2026-12-17T20:00:00"})
                          .current)
        self.assertIsNone(self.live(current={"name": "Osprey", "at": "soon"}).current)

    def test_no_characters_nothing(self):
        tracking = self.live(logline("20:00:00", ": Osprey (Spirit Walker) is now level 94")
                             + logline("20:00:01", "Osprey: hi"), characters=())
        tracking.poll()
        self.assertIsNone(tracking.current_record())


class CharacterScanTests(unittest.TestCase):
    """The whole log's level and class per character (character_scan.py): only My
    characters, from the stored point on later, all of it again when the log changed."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.log = Path(self._dir.name) / "Client.txt"

    def write(self, *lines, mode="w"):
        with self.log.open(mode, encoding="utf-8", newline="") as fh:
            fh.write("".join(l.replace("\n", "\r\n") for l in lines))

    def scan(self, names=("Osprey", "Kestrel"), saved=None, after=None):
        """`after`: a previous result, whose point and chains' point this scan goes on from."""
        from windhover.character_scan import scan
        if after is not None:
            return scan(self.log, names, after.point, chain_point=after.chain_point)
        return scan(self.log, names, saved)

    def test_the_whole_log_only_my_characters(self):
        filler = logline("19:00:00", "[DEBUG Client 1] something long " + "x" * 200)
        self.write(logline("10:00:00", ": Kestrel (Witch) is now level 30", day="2026/12/12"),
                   logline("10:05:00", ": Kestrel (Witch) is now level 31", day="2026/12/12"),
                   *[filler] * 12000,   # about 3 MB: past the start's 2 MB replay
                   logline("20:00:00", ": Osprey (Spirit Walker) is now level 94"),
                   logline("20:00:01", ": Kestrel_2 (Witch) is now level 99"),
                   logline("20:00:02", ": Other_Player (Kestrel) is now level 50"),
                   logline("20:00:03", "@From Kestrel: hi"),
                   logline("20:00:04", "%Kestrel: party"),
                   logline("20:00:05", "Other_Player: Kestrel: hi"),
                   logline("20:00:06", ": Kestrel_2 has been slain."))
        result = self.scan()
        self.assertEqual(sorted(result.known), ["kestrel", "osprey"])
        k = result.known["kestrel"]
        self.assertEqual((k.level_up.level, k.level_up.char_class), (31, "Witch"))
        self.assertEqual(k.named_at, datetime(2026, 12, 12, 10, 5))   # nothing later counted
        self.assertEqual(result.known["osprey"].level_up.level, 94)
        self.assertEqual((result.start, result.point.offset), (0, self.log.stat().st_size))

    def test_names_in_any_case_also_with_accents(self):
        self.write(logline("20:00:00", ": KESTREL (Witch) is now level 31"),
                   logline("20:00:01", ": Ýrsa (Witch) is now level 12"),
                   logline("20:00:02", ": Ýrsa_Two (Witch) is now level 90"))
        known = self.scan(names=("kestrel", "ÿRSA")).known   # Ÿ: not the same letter
        self.assertEqual(sorted(known), ["kestrel"])
        known = self.scan(names=("kestrel", "ýRSA")).known
        self.assertEqual({k: v.level_up.level for k, v in known.items()},
                         {"kestrel": 31, "ýrsa": 12})

    def test_deaths_and_own_local_chat_name_a_character(self):
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 31"),
                   logline("20:10:00", ": Kestrel has been slain."),
                   logline("20:20:00", "<FAKE> Osprey: hello"))
        known = self.scan().known
        self.assertEqual(known["kestrel"].named_at, datetime(2026, 12, 17, 20, 10))
        self.assertEqual(known["kestrel"].level_up.level, 31)
        self.assertEqual((known["osprey"].named_at, known["osprey"].level_up),
                         (datetime(2026, 12, 17, 20, 20), None))

    def test_later_only_the_new_part(self):
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 31"))
        first = self.scan()
        self.write(logline("21:00:00", ": Kestrel (Witch) is now level 32"), mode="a")
        second = self.scan(after=first)
        self.assertEqual(second.start, first.point.offset)
        self.assertEqual(second.read_bytes, self.log.stat().st_size - first.point.offset)
        self.assertEqual(second.known["kestrel"].level_up.level, 32)
        third = self.scan(after=second)   # nothing new: nothing read
        self.assertEqual((third.read_bytes, third.known), (0, {}))
        # without the chains' point (1.0.6 moved the scan point alone): all of it again
        self.assertEqual(self.scan(saved=second.point).start, 0)

    def test_a_replaced_cut_or_other_log_reads_it_all(self):
        from dataclasses import replace

        from windhover.character_scan import scan
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 31"))
        first = self.scan()
        point, chains = first.point, first.chain_point
        other = replace(point, path=str(self.log) + "x")
        self.assertEqual(scan(self.log, ("Kestrel",), other, chain_point=chains).start, 0)
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 3"))   # shorter
        self.assertEqual(scan(self.log, ("Kestrel",), point, chain_point=chains).start, 0)
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 41"),
                   logline("20:00:01", "more"))   # same length at the point, other start
        self.assertEqual(scan(self.log, ("Kestrel",), point, chain_point=chains).start, 0)

    def test_a_new_name_reads_the_whole_log_for_it_only(self):
        """A name new to My characters (typed, or added from "Seen in your log"): the whole
        log for that name only, the rest from the point."""
        self.write(logline("19:00:00", ": Merlin (Monk) is now level 2"),
                   logline("19:30:00", ": Merlin has been slain."),
                   logline("20:00:00", ": Kestrel (Witch) is now level 31"))
        first = self.scan()
        self.write(logline("21:00:00", ": Merlin (Monk) is now level 3"), mode="a")
        second = self.scan(names=("Osprey", "Kestrel", "Merlin"), after=first)
        self.assertEqual((second.start, second.fresh), (first.point.offset, ("merlin",)))
        merlin = second.known["merlin"]
        self.assertEqual((merlin.level_up.level, merlin.named_at),
                         (3, datetime(2026, 12, 17, 21, 0)))
        self.assertEqual(second.chains["merlin"].levels, {2, 3})   # whole, counted once
        self.assertNotIn("kestrel", second.known)   # its old lines aren't read again
        self.assertEqual(second.point.names, ("kestrel", "merlin", "osprey"))

    def test_a_half_written_last_line_waits_for_the_next_scan(self):
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 31"))
        whole = self.log.stat().st_size
        with self.log.open("a", encoding="utf-8") as fh:
            fh.write("2026/12/17 20:00:01 1 a [INFO Client 1] : Kestrel (Witch) is now lev")
        result = self.scan()
        self.assertEqual(result.point.offset, whole)
        self.assertEqual(result.known["kestrel"].level_up.level, 31)

    def test_no_names_only_the_level_chains(self):
        """With My characters empty the scan still notes level-up names ("Seen in your
        log"), and nobody's deaths or chat."""
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 31"),
                   logline("20:00:01", ": Kestrel has been slain."))
        result = self.scan(names=())
        self.assertEqual(result.known, {})
        self.assertEqual(list(result.chains), ["kestrel"])
        self.assertEqual(result.point.offset, self.log.stat().st_size)

    def test_cancelled_gives_no_point(self):
        import threading
        from windhover.character_scan import scan
        self.write(logline("20:00:00", ": Kestrel (Witch) is now level 31"))
        cancel = threading.Event()
        cancel.set()
        self.assertIsNone(scan(self.log, ["Kestrel"], None, cancel).point)


class StoredScanTests(LogStoreCase):
    """The scan's result in the database: two tables made like the loot tables (a backup
    of an existing file first, no schema step), merged with what is stored, read back at
    the next start."""

    def known(self, **levels):
        from windhover.character_scan import Known
        from windhover.tracker.models import LevelUpRecord
        return {k.casefold(): Known(k, LevelUpRecord(datetime(2026, 12, 12, 10, lvl), k,
                                                     "Witch", lvl, None),
                                    datetime(2026, 12, 12, 10, lvl))
                for k, lvl in levels.items()}

    def test_saved_merged_and_read_back(self):
        from windhover.character_scan import ScanPoint
        point = ScanPoint("C:/x/Client.txt", 123, "abc", ("kestrel", "osprey"))
        self.store.save_character_scan(self.known(Kestrel=31), point)
        self.store.save_character_scan(self.known(Kestrel=20, Osprey=5), point)   # older 20
        got = self.store.known_characters(["KESTREL", "osprey", "Merlin"])
        self.assertEqual({k: v.level_up.level for k, v in got.items()},
                         {"kestrel": 31, "osprey": 5})
        self.assertEqual(self.store.known_characters(["Merlin"]), {})
        self.assertEqual(self.store.scan_point(), point)

    def test_live_tracking_knows_them_at_start(self):
        self.store.save_character_scan(self.known(Kestrel=31), None)
        tracking = self.live()
        self.assertEqual(tracking.characters["kestrel"].level, 31)
        self.assertEqual(self.shown(tracking), ("Kestrel", "Witch", 31))   # the last named

    def test_add_known_fills_in_and_a_pick_stays(self):
        tracking = self.live(current={"name": "Osprey", "at": "2026-12-17T20:00:00"})
        tracking.add_known(self.known(Kestrel=31))   # older than the pick
        self.assertEqual(tracking.characters["kestrel"].level, 31)
        self.assertEqual(tracking.current.name, "Osprey")
        tracking.pick_character("Kestrel", datetime(2026, 12, 17, 20, 30))
        self.assertEqual(self.shown(tracking), ("Kestrel", "Witch", 31))

    def test_tables_added_after_a_backup_without_a_schema_step(self):
        import sqlite3
        from windhover.storage import Store
        path = self.folder / "old.db"
        Store(path).close()
        db = sqlite3.connect(path)
        db.executescript("DROP TABLE character_levels; DROP TABLE log_scan;")
        db.close()
        store = Store(path)
        self.addCleanup(store.close)
        self.assertTrue(store.character_tables_added)
        self.assertEqual(len(list((self.folder / "backups").glob("windhover-*.db"))), 1)
        self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 3)
        store.close()
        again = Store(path)
        self.addCleanup(again.close)
        self.assertFalse(again.character_tables_added)
        self.assertEqual(len(list((self.folder / "backups").glob("windhover-*.db"))), 1)


@unittest.skipUnless(sys.platform == "win32", "Windows named pipes")
class RealPipeTests(unittest.TestCase):
    """The real pipe code against a named pipe served by this test (its own name, never
    Discord's)."""

    def test_open_pipe_reaches_a_served_pipe_and_speaks_the_protocol(self):
        import _winapi
        import os
        prefix = f"\\\\?\\pipe\\windhover-test-served-{os.getpid()}-"
        name = prefix + "0"
        server = _winapi.CreateNamedPipe(
            name, _winapi.PIPE_ACCESS_DUPLEX,
            _winapi.PIPE_WAIT,   # byte type and read mode: both 0
            1, 65536, 65536, 0, _winapi.NULL)
        got = {}

        def serve():
            try:
                _winapi.ConnectNamedPipe(server, False)
            except OSError as exc:   # ERROR_PIPE_CONNECTED: the client was quicker (it hung
                if exc.winerror != 535:   # this test once: the server ended, the read waited)
                    raise
            fake = FakeDiscord()

            def read_exact(n):
                data = b""
                while len(data) < n:
                    data += _winapi.ReadFile(server, n - len(data))[0]
                return data
            for _ in range(2):   # the hello and one SET_ACTIVITY
                head = read_exact(8)
                body = read_exact(struct.unpack("<II", head)[1])
                fake.write(head + body)
                _winapi.WriteFile(server, fake.read(65536))
            got["activities"] = fake.activities()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            stream = ipc.open_pipe(prefix)
            self.assertIsNotNone(stream)
            conn = Connection(stream, "42", pid=3)
            conn.set_activity({"details": "Level 94 Spirit Walker"})
            thread.join(5)
            conn.stream.close()
        finally:
            _winapi.CloseHandle(server)
        self.assertEqual(got["activities"], [{"details": "Level 94 Spirit Walker"}])


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux' sockets")
class RealSocketTests(unittest.TestCase):
    """Linux' part against sockets served by this test (never the real Discord's)."""

    def setUp(self):
        import tempfile
        from windhover.system.linux import discord
        self.part = discord
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        environ = mock.patch.dict("os.environ", XDG_RUNTIME_DIR=folder.name)
        environ.start()
        self.addCleanup(environ.stop)

    def serve(self, name, listen=True):
        import socket
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(server.close)
        server.bind(str(path))
        if listen:
            server.listen(1)
        return server

    def test_speaks_the_protocol_with_the_first_that_answers(self):
        self.serve("discord-ipc-0", listen=False)   # left over from a Discord that crashed
        server = self.serve("app/com.discordapp.Discord/discord-ipc-1")
        fake = FakeDiscord()

        def answer():
            client, _ = server.accept()
            with client, client.makefile("rb") as stream:
                for _ in range(2):   # the hello and one SET_ACTIVITY
                    head = stream.read(8)
                    fake.write(head + stream.read(struct.unpack("<II", head)[1]))
                    client.sendall(fake.read(65536))
                self.end = stream.read()
        thread = threading.Thread(target=answer, daemon=True)
        thread.start()
        stream = self.part.open_pipe()
        self.assertIsNotNone(stream)
        Connection(stream, "42", pid=3).set_activity({"details": "Level 94 Spirit Walker"})
        stream.close()
        thread.join(5)
        self.assertEqual(self.end, b"")   # closed for Discord too, which clears the presence
        self.assertEqual(fake.activities(), [{"details": "Level 94 Spirit Walker"}])

    def test_nothing_there(self):
        self.assertIsNone(self.part.open_pipe())
        with mock.patch.dict("os.environ"):
            del os.environ["XDG_RUNTIME_DIR"]
            self.assertIsNone(self.part.open_pipe())


if __name__ == "__main__":
    unittest.main()


try:
    from tests.test_ui import UiTestCase
except ImportError:   # no PySide6
    UiTestCase = unittest.TestCase


class AppPresenceTests(UiTestCase):
    """The app's tick: off by default; on, sent on changes only; cleared when the game
    closes (its log line, or its window gone), when turned off and at quit."""

    def setUp(self):
        if UiTestCase is unittest.TestCase:
            self.skipTest("PySide6 not installed")
        super().setUp()
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.my_characters = ["Osprey"]
        s.save(self.settings_path)
        self.line("[INFO Client 1] : Osprey (Spirit Walker) is now level 94")
        self.line('[DEBUG Client 1] Generating level 65 area "HideoutFrozenLake" with seed 1')
        self.line("[INFO Client 1] [LOADING SCREEN] (Frozen Lake Hideout) Duration = 3.0 seconds")
        self.links = []

    def line(self, text):
        now = datetime.now()
        with self.log.open("ab") as fh:
            fh.write(f"{now:%Y/%m/%d %H:%M:%S} 1 a {text}\r\n".encode())

    def _link(self):
        self.links.append(Recorder())
        return self.links[-1]

    def start(self, **parts):
        app = self.make_app()
        self.backend.game_running = True   # the PoE2 window is open (seen at the next tick)
        app.refresh()
        app.discord = DiscordPresence(CONFIG, "Windhover", link_factory=self._link)
        app.set_discord(discord_presence=True, **parts)
        return app

    def test_off_by_default_nothing_made(self):
        app = self.make_app()
        self.backend.game_running = True
        for _ in range(3):
            app.refresh()
        self.assertFalse(app.settings.discord_presence)
        self.assertIsNone(app.discord)
        for key in ("discord_show_time", "discord_show_character", "discord_show_area"):
            self.assertFalse(getattr(app.settings, key), key)
        self.assertTrue(app.settings.discord_show_button)   # only once the presence is on

    def test_shown_once_then_on_an_area_change_and_a_level_up(self):
        app = self.start(discord_show_time=True, discord_show_character=True,
                         discord_show_area=True)
        for _ in range(5):
            app.refresh()
        shown = self.links[0].shown
        self.assertEqual(len(shown), 1)
        self.assertEqual((shown[0]["details"], shown[0]["state"]),
                         ("Level 94 Spirit Walker", "Frozen Lake Hideout"))
        self.assertEqual(shown[0]["timestamps"]["start"],
                         int(app.tracker.session.started_at.timestamp()))
        self.assertEqual(shown[0]["assets"]["large_image"], "windhover")
        self.line('[DEBUG Client 1] Generating level 80 area "MapAlpineRidge" with seed 9')
        app.refresh()
        self.assertEqual(len(shown), 1)   # the name isn't logged yet
        self.line("[INFO Client 1] [LOADING SCREEN] (Alpine Ridge) Duration = 3.0 seconds")
        app.refresh()
        app.refresh()
        self.line("[INFO Client 1] : Osprey (Spirit Walker) is now level 95")
        app.refresh()
        self.assertEqual([(a["details"], a["state"]) for a in shown[1:]],
                         [("Level 94 Spirit Walker", "Alpine Ridge · Area level 80"),
                          ("Level 95 Spirit Walker", "Alpine Ridge · Area level 80")])

    def test_the_map_line_from_the_log(self):
        app = self.start(discord_show_area=True, discord_show_map_count=True)
        shown = self.links[0].shown
        # the test log's first area is a map (Crypt): this session has 1 map so far
        self.assertEqual(shown[-1]["state"], "Frozen Lake Hideout · 1 map")
        self.line('[DEBUG Client 1] Generating level 79 area "MapBurialChambers" with seed 7')
        self.line("[INFO Client 1] [LOADING SCREEN] (Burial Chambers) Duration = 3.0 seconds")
        app.refresh()
        self.assertEqual(shown[-1]["state"], "Burial Chambers · Area level 79 · 2 maps")
        self.line('[DEBUG Client 1] Generating level 65 area "HideoutFrozenLake" with seed 1')
        self.line("[INFO Client 1] [LOADING SCREEN] (Frozen Lake Hideout) Duration = 3.0 seconds")
        app.refresh()
        self.assertEqual(shown[-1]["state"], "Frozen Lake Hideout · 2 maps")
        sends = len(shown)
        for _ in range(3):
            app.refresh()
        self.assertEqual(len(shown), sends)   # nothing while nothing changes
        # Restart session: the open map moves whole into the new session, Crypt stays behind
        self.assertTrue(app.restart_session())
        self.assertEqual(shown[-1]["state"], "Frozen Lake Hideout · 1 map")
        self.assertEqual(app.discord_facts().maps,
                         summarize(app.tracker.session, datetime.now()).maps)

    def test_off_by_default_the_count_and_on_the_level(self):
        app = self.start(discord_show_area=True)
        self.line('[DEBUG Client 1] Generating level 79 area "MapBurialChambers" with seed 7')
        self.line("[INFO Client 1] [LOADING SCREEN] (Burial Chambers) Duration = 3.0 seconds")
        app.refresh()
        self.assertEqual(self.links[0].shown[-1]["state"], "Burial Chambers · Area level 79")

    def test_cleared_when_the_game_logs_its_close(self):
        app = self.start(discord_show_area=True)
        app.refresh()
        self.line("[INFO Client 1] Closing game gracefully")
        app.refresh()
        app.refresh()
        self.assertEqual(self.links[0].shown[1:], [None])

    def test_cleared_when_the_game_window_is_gone(self):
        """A crash writes no line: the tick's window lookup (no new timer) says it closed."""
        app = self.start(discord_show_area=True)
        app.refresh()
        self.backend.game_running = False
        app.refresh()
        self.assertEqual(self.links[0].shown[1:], [None])
        self.backend.game_running = True   # started again: shown again
        app.refresh()
        self.assertEqual(self.links[0].shown[-1]["state"], "Frozen Lake Hideout")

    def test_cleared_when_turned_off_and_at_quit(self):
        app = self.start(discord_show_area=True)
        app.set_discord(discord_presence=False)
        self.assertEqual((self.links[0].shown[-1], self.links[0].closed), (None, 1))
        self.assertIsNone(app.discord)
        self.assertFalse(self.saved().discord_presence)
        app.set_discord(discord_presence=True)   # a real link: tests' pipe has no Discord
        app.discord.wait_idle()
        app.discord = DiscordPresence(CONFIG, "Windhover", link_factory=self._link)
        app.refresh()
        app.quit()
        self.app = None
        self.assertEqual((self.links[-1].shown[-1], self.links[-1].closed), (None, 1))

    def test_discord_missing_says_so_and_tracking_goes_on(self):
        from windhover.discord_presence import ipc
        from windhover.discord_presence.presence import Config
        app = self.make_app()
        self.backend.game_running = True
        app.refresh()
        app.discord = DiscordPresence(CONFIG, "Windhover")   # the real link and pipe code
        app.set_discord(discord_presence=True, discord_show_area=True)
        self.assertEqual(app.discord.state, ipc.NOT_RUNNING)
        if not Config.load().ready:   # the shipped placeholder: Settings says that first
            self.assertIn("application id", app.discord_state())
        connects = app.discord._link.connects
        for _ in range(3):
            app.refresh()   # no change: no new try
        app.discord.wait_idle()
        self.assertEqual(app.discord._link.connects, connects)
        self.assertIsNotNone(app.tracker.session)

    def test_switching_character_by_its_local_chat_and_kept_across_a_restart(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.my_characters = ["Osprey", "Kestrel"]
        s.save(self.settings_path)
        app = self.start(discord_show_character=True, discord_show_area=True)
        app.refresh()
        self.line("[INFO Client 1] : Kestrel (Stormweaver) is now level 52")
        self.line("[INFO Client 1] Osprey: back again")   # switched back: own local chat
        app.refresh()
        self.assertEqual(self.links[0].shown[-1]["details"], "Level 94 Spirit Walker")
        self.line("[INFO Client 1] Kestrel: hi")
        app.refresh()
        self.assertEqual(self.links[0].shown[-1]["details"], "Level 52 Stormweaver")
        self.assertEqual(self.saved().playing_as["name"], "Kestrel")
        app.start_tracking()   # as at the next start: the saved one, not the newest level-up
        self.assertEqual(app.live.current.name, "Kestrel")

    def two_characters(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.my_characters = ["Osprey", "Kestrel"]
        s.save(self.settings_path)

    def test_playing_as_in_the_tray(self):
        self.two_characters()
        app = self.start(discord_show_area=True, discord_show_character=True)
        app.tray.menu_opening.emit()
        self.assertTrue(app.tray.characters_action.isVisible())
        entries = app.tray.characters_menu.actions()
        self.assertEqual([(a.text(), a.isChecked()) for a in entries],
                         [("Osprey · Level 94 Spirit Walker", True),
                          ("Kestrel · level unknown", False)])
        window, reads, sent = self.backend.window, self.backend.reads, len(self.backend.sent)
        entries[1].trigger()   # a pick: at once; no input, no clipboard, no window change
        self.assertEqual((self.backend.window, self.backend.reads, len(self.backend.sent)),
                         (window, reads, sent))
        self.assertEqual(self.links[0].shown[-1].get("details"), None)   # no level known yet
        self.assertEqual(self.links[0].shown[-1]["state"], "Frozen Lake Hideout")
        self.assertEqual(self.saved().playing_as["name"], "Kestrel")
        app.tray.menu_opening.emit()
        self.assertEqual([a.isChecked() for a in app.tray.characters_menu.actions()],
                         [False, True])
        self.line("[INFO Client 1] : Osprey has been slain.")   # a newer line wins again
        app.refresh()
        self.assertEqual(self.links[0].shown[-1]["details"], "Level 94 Spirit Walker")

    def test_session_page_tray_and_presence_show_one_choice(self):
        self.two_characters()
        app = self.start(discord_show_area=True, discord_show_character=True)
        app.open_main_window()
        page = app.main_window.session_page
        app.main_window.show_page("Session")
        page.refresh()
        box = page.playing
        self.assertTrue(box.isVisible())
        self.assertFalse(page.add_characters.isVisible())
        self.assertEqual([box.itemText(i) for i in range(box.count())],
                         ["Osprey · Level 94 Spirit Walker", "Kestrel · level unknown",
                          "Add a character…"])   # the last: Settings → Tracking's list
        self.assertEqual(box.currentText(), "Osprey · Level 94 Spirit Walker")
        box.activated.emit(1)   # picked on the Session page
        self.assertEqual(box.currentText(), "Kestrel · level unknown")
        self.assertNotIn("details", self.links[0].shown[-1])   # Discord at once
        app.tray.menu_opening.emit()   # the tray shows the same
        self.assertEqual([a.isChecked() for a in app.tray.characters_menu.actions()],
                         [False, True])
        app.tray.characters_menu.actions()[0].trigger()   # picked in the tray
        self.assertEqual(box.currentText(), "Osprey · Level 94 Spirit Walker")
        self.assertEqual(self.links[0].shown[-1]["details"], "Level 94 Spirit Walker")
        self.line("[INFO Client 1] : Kestrel (Smith of Kitava) is now level 31")
        app.refresh()
        page.refresh()   # a log line: both follow on the tick
        self.assertEqual(box.currentText(), "Kestrel · Level 31 Smith of Kitava")
        self.assertEqual(self.links[0].shown[-1]["details"], "Level 31 Smith of Kitava")
        self.assertEqual(self.saved().playing_as["name"], "Kestrel")

    def wait_scan(self, app):
        import time
        end = time.monotonic() + 30
        while app.character_scan_job is not None and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.005)
        self.qt.processEvents()
        self.assertIsNone(app.character_scan_job)

    def test_an_old_level_up_from_the_whole_log_once_then_stored(self):
        """The user's report: a character last levelled days ago (its line far past the
        start's 2 MB replay) showed no level. The start's scan reads the whole log once."""
        old = self.log.read_bytes()
        when = datetime(2026, 12, 12, 10, 5)
        filler = f"{when:%Y/%m/%d %H:%M:%S} 1 a [DEBUG Client 1] {'x' * 240}\r\n" * 11000
        self.log.write_bytes(
            f"{when:%Y/%m/%d %H:%M:%S} 1 a [INFO Client 1] : Kestrel (Smith of Kitava) is now "
            f"level 31\r\n".encode() + filler.encode() + old)
        self.two_characters()
        app = self.start(discord_show_area=True, discord_show_character=True)
        self.wait_scan(app)
        self.assertIsNotNone(app.character_scan_seconds)
        self.assertEqual(app.live.characters["kestrel"].level, 31)
        self.assertEqual(app.character_choices()[1][1], "Kestrel · Level 31 Smith of Kitava")
        app.tray.menu_opening.emit()
        app.tray.characters_menu.actions()[1].trigger()
        self.assertEqual(self.links[0].shown[-1]["details"], "Level 31 Smith of Kitava")
        point = app.store.scan_point()
        self.assertEqual(point.offset, self.log.stat().st_size)
        self.line("[INFO Client 1] : Osprey (Spirit Walker) is now level 95")
        app.start_tracking()   # as a later start: only the new part is read
        job = app.character_scan_job
        self.wait_scan(app)
        self.assertEqual(job.result.start, point.offset)
        self.assertLess(job.result.read_bytes, 200)

    def test_a_pick_is_kept_with_the_presence_off(self):
        self.two_characters()
        app = self.make_app()
        app.tray.menu_opening.emit()
        app.tray.characters_menu.actions()[1].trigger()
        self.assertEqual(self.saved().playing_as["name"], "Kestrel")
        self.assertIsNone(app.discord)   # nothing made or sent for it
        app.start_tracking()   # as at the next start
        self.assertEqual(app.live.current.name, "Kestrel")

    def test_session_page_with_no_characters_links_to_tracking(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.my_characters = []
        s.save(self.settings_path)
        app = self.start(discord_show_area=True, discord_show_character=True)
        app.open_main_window()
        window = app.main_window
        window.show_page("Session")
        page = window.session_page
        page.refresh()
        self.assertFalse(page.playing.isVisible())
        self.assertTrue(page.add_characters.isVisible())
        self.assertIn("Settings → Tracking", page.add_characters.text())
        app.tray.menu_opening.emit()
        self.assertFalse(app.tray.characters_action.isVisible())
        self.assertNotIn("details", self.links[0].shown[-1])
        page.add_characters.linkActivated.emit("tracking")
        from windhover.ui.pages.settings import TRACKING
        self.assertTrue(window.settings_page.isVisibleTo(window))
        self.assertFalse(page.isVisibleTo(window))
        self.assertEqual(window.settings_page.section_title.text(), TRACKING)

    def test_no_characters_no_level_part(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.my_characters = []
        s.save(self.settings_path)
        app = self.start(discord_show_character=True, discord_show_area=True)
        app.refresh()
        self.assertNotIn("details", self.links[0].shown[0])


class NoDiscordHereTests(UiTestCase):
    def test_settings_say_so_and_the_switch_is_off(self):
        system_fakes.use(self, "discord")
        app = self.make_app()
        app.open_main_window()
        page = app.main_window.settings_page
        page.sync_immediate()
        self.assertFalse(page.discord_on.isEnabled())
        self.assertEqual(page.discord_status.text(), system_fakes.system.NOT_HERE)


class SettingsSectionTests(UiTestCase):
    def setUp(self):
        if UiTestCase is unittest.TestCase:
            self.skipTest("PySide6 not installed")
        super().setUp()

    def page(self):
        app = self.make_app()
        app.open_main_window()
        page = app.main_window.settings_page
        page.show_section("Discord")
        page.sync_immediate()
        return app, page

    def test_everything_off_and_the_parts_greyed_until_switched_on(self):
        from windhover.discord_presence.presence import OFF
        app, page = self.page()
        self.assertFalse(page.discord_on.isChecked())
        self.assertEqual({k: b.isChecked() for k, b in page.discord_boxes.items()},
                         {"discord_show_character": False, "discord_show_area": False,
                          "discord_show_area_level": True,   # 1.0.8.3: shown with the area
                          "discord_show_map_count": False,
                          "discord_show_time": False,
                          "discord_show_button": True})   # the button: on once the presence is
        self.assertFalse(any(b.isEnabled() for b in page.discord_boxes.values()))
        self.assertEqual(page.discord_status.text(), OFF)   # the id is set: no red line

    def test_the_two_options_need_the_area(self):
        app, page = self.page()
        app.discord = DiscordPresence(CONFIG, "Windhover", link_factory=Recorder)
        page.discord_on.setChecked(True)   # the first turn-on ticks the area
        level = page.discord_boxes["discord_show_area_level"]
        count = page.discord_boxes["discord_show_map_count"]
        self.assertTrue(level.isEnabled() and count.isEnabled())
        self.assertEqual((level.isChecked(), count.isChecked()), (True, False))
        count.setChecked(True)
        level.setChecked(False)
        saved = self.saved()
        self.assertEqual((saved.discord_show_area_level, saved.discord_show_map_count),
                         (False, True))
        page.discord_boxes["discord_show_area"].setChecked(False)
        self.assertFalse(level.isEnabled() or count.isEnabled())
        self.assertEqual((level.isChecked(), count.isChecked()), (False, True))   # kept

    def test_ticking_saves_at_once_and_warns_without_characters(self):
        from windhover.ui.pages.settings import NO_CHARACTERS
        app, page = self.page()
        app.discord = DiscordPresence(CONFIG, "Windhover", link_factory=Recorder)
        page.discord_on.setChecked(True)
        self.assertTrue(all(b.isEnabled() for b in page.discord_boxes.values()))
        page.discord_boxes["discord_show_character"].setChecked(True)
        saved = self.saved()
        self.assertTrue(saved.discord_presence and saved.discord_show_character)
        page.discord_boxes["discord_show_area"].setChecked(False)
        self.assertFalse(self.saved().discord_show_area)
        self.assertEqual(page.discord_no_characters.text(), NO_CHARACTERS)
        page.discord_on.setChecked(False)
        self.assertFalse(self.saved().discord_presence)
        self.assertIsNone(app.discord)
        self.assertEqual(page.discord_no_characters.text(), "")


class AreaLineTests(unittest.TestCase):
    """1.0.8.3: "Map name and area level" and "Maps this session" on the area line."""

    def line(self, name="Burial Chambers", category="map", level=79, maps=12, **parts):
        return area_line(AreaShown(name, category, level, maps),
                         Parts(area=True, **{"area_level": True, "map_count": True, **parts}))

    def test_a_map_with_its_level_and_count(self):
        self.assertEqual(self.line(), "Burial Chambers · Area level 79 · 12 maps")
        self.assertEqual(self.line(maps=1), "Burial Chambers · Area level 79 · 1 map")
        self.assertEqual(self.line(maps=0), "Burial Chambers · Area level 79")   # nothing for 0
        self.assertEqual(self.line(map_count=False), "Burial Chambers · Area level 79")
        self.assertEqual(self.line(area_level=False), "Burial Chambers · 12 maps")
        self.assertEqual(self.line(area_level=False, map_count=False), "Burial Chambers")
        self.assertEqual(self.line(category="boss", name="The Arbiter's Arena", maps=0),
                         "The Arbiter's Arena · Area level 79")

    def test_towns_hideouts_and_campaign_keep_the_plain_name(self):
        for category, name in (("town", "The Ziggurat Refuge"), ("hideout", "Frozen Lake Hideout"),
                               ("campaign", "Clearfell"), ("league", "Abyssal Depths"),
                               ("unknown", "Somewhere New")):
            self.assertEqual(self.line(name=name, category=category, maps=0), name, category)
            self.assertEqual(self.line(name=name, category=category), f"{name} · 12 maps")

    def test_no_level_logged_no_level_guessed(self):
        self.assertEqual(self.line(level=None, maps=0), "Burial Chambers")

    def test_within_discords_limit_the_count_goes_first_then_the_name_is_shortened(self):
        long = "A" * 103
        got = self.line(name=long)   # 103 + 16 + 10 > 128: the count goes
        self.assertEqual(got, long + " · Area level 79")
        longer = "B" * 125
        got = self.line(name=longer)
        self.assertEqual(len(got), 128)
        self.assertTrue(got.endswith("…" + " · Area level 79"))
        self.assertEqual(self.line(name=longer, area_level=False, map_count=False), longer)
        self.assertEqual(len(self.line(name="D" * 140, area_level=False)), 128)   # clipped alone
        fits = "C" * 102   # 102 + 16 + 10 == 128: everything stays
        self.assertEqual(self.line(name=fits), fits + " · Area level 79 · 12 maps")


class AreaUpdateTests(unittest.TestCase):
    """Sent only on a change: a new map's level and count wait with its name."""

    def setUp(self):
        self.links = []
        self.p = DiscordPresence(CONFIG, "Windhover",
                                 link_factory=lambda: self.links.append(Recorder()) or self.links[-1])
        self.parts = Parts(area=True, area_level=True, map_count=True)

    def test_a_new_map_is_one_update(self):
        hideout = facts(area_level=65, maps=3)
        for _ in range(3):
            self.p.refresh(hideout, self.parts)
        self.p.refresh(facts(area_category="map", area_name=None, area_level=79, maps=4), self.parts)
        self.p.refresh(facts(area_category="map", area_name="Burial Chambers", area_level=79,
                             maps=4), self.parts)
        self.p.refresh(facts(area_category="map", area_name="Burial Chambers", area_level=79,
                             maps=4), self.parts)
        self.assertEqual([a["state"] for a in self.links[0].shown],
                         ["Frozen Lake Hideout · 3 maps",
                          "Burial Chambers · Area level 79 · 4 maps"])

    def test_restart_session_resets_the_count(self):
        self.p.refresh(facts(maps=12), self.parts)
        self.p.refresh(facts(maps=0), self.parts)   # Restart session: a new session
        self.assertEqual([a["state"] for a in self.links[0].shown],
                         ["Frozen Lake Hideout · 12 maps", "Frozen Lake Hideout"])

    def test_the_switches_off_send_the_plain_name(self):
        self.p.refresh(facts(area_category="map", area_name="Burial Chambers", area_level=79,
                             maps=4), Parts(area=True, area_level=False))
        self.assertEqual(self.links[0].shown[-1]["state"], "Burial Chambers")


class FirstTimeDefaultsTests(UiTestCase):
    """The first turn-on ticks the area, the timer and the button (not the character line);
    after that the parts stay as the user set them (the user's choice of 2026-12-17)."""

    def setUp(self):
        if UiTestCase is unittest.TestCase:
            self.skipTest("PySide6 not installed")
        super().setUp()

    def parts(self, settings):
        return {k: getattr(settings, k) for k in ("discord_show_character", "discord_show_area",
                                                   "discord_show_time", "discord_show_button")}

    def page(self):
        app = self.make_app()
        app.open_main_window()
        page = app.main_window.settings_page
        page.show_section("Discord")
        page.sync_immediate()
        app.discord = DiscordPresence(CONFIG, "Windhover", link_factory=Recorder)
        return app, page

    def test_the_first_turn_on_ticks_area_timer_and_button(self):
        app, page = self.page()
        self.assertFalse(self.saved().discord_defaults_given)
        page.discord_on.setChecked(True)
        expect = {"discord_show_character": False, "discord_show_area": True,
                  "discord_show_time": True, "discord_show_button": True}
        self.assertEqual(self.parts(self.saved()), expect)
        self.assertTrue(self.saved().discord_defaults_given)
        self.assertEqual({k: page.discord_boxes[k].isChecked() for k in expect}, expect)
        self.assertEqual((self.saved().discord_show_area_level,
                          self.saved().discord_show_map_count), (True, False))

    def test_after_that_the_users_choices_stay(self):
        app, page = self.page()
        page.discord_on.setChecked(True)
        page.discord_boxes["discord_show_area"].setChecked(False)
        page.discord_boxes["discord_show_button"].setChecked(False)
        page.discord_boxes["discord_show_character"].setChecked(True)
        page.discord_on.setChecked(False)
        page.discord_on.setChecked(True)   # on again: nothing ticked or unticked by itself
        expect = {"discord_show_character": True, "discord_show_area": False,
                  "discord_show_time": True, "discord_show_button": False}
        self.assertEqual(self.parts(self.saved()), expect)

    def test_remembered_across_a_restart(self):
        app, page = self.page()
        page.discord_on.setChecked(True)
        page.discord_boxes["discord_show_time"].setChecked(False)
        page.discord_on.setChecked(False)
        app.quit()
        self.app = None
        app, page = self.page()   # a new start, the same settings file
        page.discord_on.setChecked(True)
        self.assertFalse(self.saved().discord_show_time)

    def test_turning_it_off_first_gives_no_defaults(self):
        app = self.make_app()
        app.set_discord(discord_presence=False)
        self.assertFalse(self.saved().discord_defaults_given)
        self.assertFalse(self.saved().discord_show_area)
