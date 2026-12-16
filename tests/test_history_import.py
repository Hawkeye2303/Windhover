"""History import: the full-log replay (Store.import_sessions is tested in test_storage)."""
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

from tests import FIXTURES
from tests.test_tracker import CLASSIFIER
from windhover.history_import import ImportCancelled, replay_history


def line(day: int, time: str, msg: str) -> bytes:
    return f"2026/09/{day:02d} {time} 1000 abcd [INFO Client 1] {msg}\r\n".encode()


def opening(day: int, time: str) -> bytes:
    return f"2026/09/{day:02d} {time} ***** LOG FILE OPENING *****\r\n".encode()


class ReplayHistoryTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.log = Path(self._dir.name) / "Client.txt"
        self.log.write_bytes(b"".join([
            opening(20, "18:00:00"),
            line(20, "18:00:10", 'Generating level 80 area "MapCrypt" with seed 1'),
            line(20, "18:02:00", 'Generating level 65 area "HideoutCanal" with seed 1'),
            line(20, "18:03:00", 'Generating level 81 area "MapCrypt" with seed 2'),
            line(20, "18:09:00", "Closing game gracefully"),
            opening(21, "20:00:00"),
            line(21, "20:00:10", 'Generating level 80 area "MapBluff" with seed 3'),
            line(21, "20:05:00", "Closing game gracefully"),
        ]))

    def tearDown(self):
        self._dir.cleanup()

    def replay(self, **kw):
        return replay_history(self.log, CLASSIFIER, ["TestHero"], timedelta(minutes=10), **kw)

    def test_every_session_oldest_first_with_links(self):
        progress = []
        sessions = self.replay(progress=progress.append, step=64)
        self.assertEqual([len(s.runs) for s in sessions], [2, 1])
        self.assertEqual([str(s.end_reason) for s in sessions], ["game_closed", "game_closed"])
        setup, follow_up = sessions[0].runs
        self.assertEqual(follow_up.follows_run_id, setup.run_id)
        self.assertGreater(len(progress), 2)
        self.assertEqual(progress[-1], 1.0)

    def test_runs_are_tagged_by_start_date(self):
        def league_at(t):
            return "Forbidden Rites" if t.day >= 21 else None
        sessions = self.replay(league_at=league_at)
        self.assertEqual([r.league for s in sessions for r in s.runs],
                         [None, None, "Forbidden Rites"])

    def test_reads_only_up_to_the_given_size(self):
        size = self.log.stat().st_size
        with open(self.log, "ab") as fh:              # written by the game during the import
            fh.write(opening(22, "10:00:00"))
        self.assertEqual(len(self.replay(until=size)), 2)
        self.assertEqual(len(self.replay()), 3)

    def test_cancel_stops_without_a_result(self):
        with self.assertRaises(ImportCancelled):
            self.replay(cancelled=lambda: True)
        calls = []
        with self.assertRaises(ImportCancelled):     # also mid-file
            self.replay(cancelled=lambda: calls.append(1) or len(calls) > 2, step=64)

    def test_fixture_log(self):
        sessions = replay_history(FIXTURES / "client_sample.txt", CLASSIFIER, ["TestHero"],
                                  timedelta(minutes=10))
        self.assertTrue(sessions and all(s.started_at for s in sessions))


if __name__ == "__main__":
    unittest.main()
