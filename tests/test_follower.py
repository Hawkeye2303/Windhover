import os
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.logparser.follower import LogFollower


class LogFollowerTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "Client.txt"

    def tearDown(self):
        self._dir.cleanup()

    def append(self, data: bytes):
        with open(self.path, "ab") as fh:
            fh.write(data)

    def test_starts_at_end_and_follows_new_lines_only(self):
        self.append(b"old line 1\r\nold line 2\r\n")
        f = LogFollower(self.path)
        self.assertEqual(f.poll(), [])
        self.append(b"new 1\r\nnew 2\r\n")
        self.assertEqual(f.poll(), ["new 1", "new 2"])
        self.assertEqual(f.poll(), [])

    def test_from_start_reads_history(self):
        self.append(b"a\nb\n")
        self.assertEqual(LogFollower(self.path, from_start=True).poll(), ["a", "b"])

    def test_partial_line_waits_for_newline(self):
        self.append(b"")
        f = LogFollower(self.path)
        self.append(b"half a li")
        self.assertEqual(f.poll(), [])
        self.append(b"ne\r\nnext")
        self.assertEqual(f.poll(), ["half a line"])
        self.append(b"\n")
        self.assertEqual(f.poll(), ["next"])

    def test_starting_mid_line_skips_the_fragment(self):
        self.append(b"complete\nbeing writ")
        f = LogFollower(self.path)
        self.append(b"ten\nfresh\n")
        self.assertEqual(f.poll(), ["fresh"])

    def test_utf8_split_across_polls_and_invalid_bytes(self):
        f = LogFollower(self.path)
        name = "猫狗猫".encode()
        self.append(name[:4])
        self.assertEqual(f.poll(), [])
        self.append(name[4:] + b"\n\x00\xff junk\n")
        self.assertEqual(f.poll(), ["猫狗猫", "\x00� junk"])

    def test_truncated_file_is_read_from_the_start(self):
        self.append(b"x" * 100 + b"\n")
        f = LogFollower(self.path)
        with open(self.path, "wb") as fh:
            fh.write(b"after truncate\n")
        self.assertEqual(f.poll(), ["after truncate"])

    def test_replaced_file_is_read_from_the_start(self):
        self.append(b"short\n")
        f = LogFollower(self.path)
        replacement = self.path.with_name("new.txt")
        replacement.write_bytes(b"replaced file, longer than before\n")
        os.replace(replacement, self.path)
        self.assertEqual(f.poll(), ["replaced file, longer than before"])

    def test_startup_backlog_returns_tail_then_follows(self):
        self.append(b"".join(b"line %03d\n" % i for i in range(100)))  # 9 bytes per line
        f = LogFollower(self.path, backlog_bytes=40)                   # lands mid-line
        self.assertEqual(f.poll(), ["line 096", "line 097", "line 098", "line 099"])
        self.append(b"line 100\n")
        self.assertEqual(f.poll(), ["line 100"])

    def test_startup_backlog_on_line_boundary_and_larger_than_file(self):
        self.append(b"aaaa\nbbbb\n")
        self.assertEqual(LogFollower(self.path, backlog_bytes=5).poll(), ["bbbb"])
        self.assertEqual(LogFollower(self.path, backlog_bytes=10_000).poll(), ["aaaa", "bbbb"])

    def test_missing_file_then_created(self):
        f = LogFollower(self.path)
        self.assertEqual(f.poll(), [])
        self.append(b"first\n")
        self.assertEqual(f.poll(), ["first"])


if __name__ == "__main__":
    unittest.main()
