"""No file of ours starts with a byte order mark (v0.24.2, the maintainer's rule of 2026-12-07).

Windows PowerShell 5.1's Out-File, Set-Content and '>' write UTF-8 with a BOM (or UTF-16),
which breaks JSON loaders, shebangs and diffs; CLAUDE.md section 6 forbids writing source or
data files with them. This test catches a file written that way anyway. Unmodified
third-party copies, if any are ever added, are left as they came (SKIP)."""
import tempfile
import unittest
from pathlib import Path

import tests

ROOT = tests.FIXTURES.parents[1]
FOLDERS = ("src", "tests", "tools", "data", "extension")
SKIP: tuple[str, ...] = ()
"""Unmodified copies of third-party files: never rewritten by us, so never checked (none
since v0.58.0)."""
BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")   # UTF-8, UTF-16 LE, UTF-16 BE


def files_with_bom(root: Path, folders=FOLDERS, skip=SKIP) -> list[str]:
    found = []
    for folder in folders:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            rel = path.relative_to(root).as_posix()
            if not path.is_file() or "__pycache__" in path.parts or \
                    any(rel == s or rel.startswith(s + "/") for s in skip):
                continue
            with path.open("rb") as f:
                head = f.read(3)
            if any(head.startswith(bom) for bom in BOMS):
                found.append(rel)
    return sorted(found)


class FileEncodingTests(unittest.TestCase):
    def test_no_file_starts_with_a_byte_order_mark(self):
        self.assertEqual(files_with_bom(ROOT), [],
                         "written with a BOM (Windows PowerShell's Out-File, Set-Content or "
                         "'>'?): save it as UTF-8 without a BOM")

    def test_the_check_finds_one_and_skips_third_party_copies(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "src" / "pkg").mkdir(parents=True)
            (root / "data" / "copied").mkdir(parents=True)
            (root / "src" / "pkg" / "ok.py").write_bytes(b"x = 1\r\n")
            (root / "src" / "pkg" / "bad.py").write_bytes(b"\xef\xbb\xbfx = 1\r\n")
            (root / "data" / "utf16.json").write_bytes("{}".encode("utf-16"))
            (root / "data" / "copied" / "copy.json").write_bytes(b"\xef\xbb\xbf{}")
            self.assertEqual(files_with_bom(root, skip=("data/copied",)),
                             ["data/utf16.json", "src/pkg/bad.py"])


if __name__ == "__main__":
    unittest.main()
