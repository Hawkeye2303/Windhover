"""tools/generate_game_data.py (1.0.1.46): it makes the game data a source copy may lack,
does nothing when the data is there, asks before downloading, and needs a contact. Nothing
here downloads anything (tests can't reach the network; the tool runs are replaced)."""
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import tests
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.prices import PricingConfig

ROOT = Path(__file__).resolve().parent.parent
_SPEC = importlib.util.spec_from_file_location("generate_game_data",
                                               ROOT / "tools" / "generate_game_data.py")
gen = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(gen)


def fake_root(regex: bool, names: bool) -> Path:
    root = Path(tempfile.mkdtemp(prefix="windhover-gamedata-"))
    if regex:
        (root / gen.REGEX_DIR).mkdir(parents=True)
        for name in gen.REGEX_FILES:
            (root / gen.REGEX_DIR / name).write_text("{}", encoding="utf-8")
    if names:
        (root / gen.NAMES_FILE).parent.mkdir(parents=True, exist_ok=True)
        (root / gen.NAMES_FILE).write_text('{"names": {}}', encoding="utf-8")
    return root


class MissingTests(unittest.TestCase):
    def test_the_parts_missing(self):
        self.assertEqual(gen.missing(fake_root(True, True)), [])
        self.assertEqual(gen.missing(fake_root(False, True)), ["regex"])
        self.assertEqual(gen.missing(fake_root(True, False)), ["names"])
        self.assertEqual(gen.missing(fake_root(False, False)), ["regex", "names"])

    def test_one_regex_file_missing_counts(self):
        root = fake_root(True, True)
        (root / gen.REGEX_DIR / "Relic.json").unlink()
        self.assertEqual(gen.missing(root), ["regex"])

    @unittest.skipUnless(tests.HAVE_REGEX_DATA, tests.NO_REGEX_DATA)
    def test_the_list_is_what_the_regex_build_writes(self):
        written = sorted(p.name for p in (ROOT / gen.REGEX_DIR).iterdir() if p.is_file())
        self.assertEqual(sorted(gen.REGEX_FILES), written)
        self.assertEqual(tests.REGEX_FILES, gen.REGEX_FILES)


class CommandTests(unittest.TestCase):
    def test_regex_downloads_only_without_the_export(self):
        runs = gen.commands(["regex"], "me@example.org", raw_complete=False, python="py")
        self.assertEqual(len(runs), 1)
        self.assertTrue(runs[0][1].endswith("build_regex_data.py"))
        self.assertEqual(runs[0][2:], ["--download", "--yes", "--contact", "me@example.org"])
        runs = gen.commands(["regex"], "me@example.org", raw_complete=True, python="py")
        self.assertEqual(runs[0][2:], [])

    def test_names_with_the_contact(self):
        runs = gen.commands(["names"], "me@example.org", raw_complete=False, python="py")
        self.assertTrue(runs[0][1].endswith("update_currency_names.py"))
        self.assertEqual(runs[0][2:], ["--fetch-days", "7", "--contact", "me@example.org"])


class MainTests(unittest.TestCase):
    def run_main(self, parts, argv, answers=(), env_contact=""):
        out = io.StringIO()
        replies = iter(answers)
        with mock.patch.object(gen, "missing", return_value=list(parts)), \
                mock.patch.object(gen, "raw_export_complete", return_value=False), \
                mock.patch.object(gen.subprocess, "run") as run, \
                mock.patch.dict(gen.os.environ, {gen.CONTACT_ENV: env_contact}), \
                mock.patch("builtins.input", side_effect=lambda q: next(replies)), \
                redirect_stdout(out):
            code = gen.main(argv)
        return code, run, out.getvalue()

    def test_nothing_to_do_when_present(self):
        code, run, out = self.run_main([], [])
        self.assertEqual(code, 0)
        run.assert_not_called()
        self.assertIn("nothing to do", out)

    def test_check_only_says(self):
        code, run, out = self.run_main(["regex", "names"], ["--check"])
        self.assertEqual(code, 1)
        run.assert_not_called()
        self.assertIn("data/regex_own/", out)
        self.assertIn("data/currency_names.json", out)

    def test_asks_before_downloading_and_lists_the_hosts(self):
        code, run, out = self.run_main(["names"], [], answers=["me@example.org", "n"])
        self.assertEqual(code, 1)
        run.assert_not_called()
        for host in ("web.poecdn.com", "www.poe2wiki.net", "repoe-fork.github.io"):
            self.assertIn(host, out)
        self.assertIn("Nothing downloaded", out)

    def test_no_contact_no_download(self):
        code, run, out = self.run_main(["regex"], ["--yes"])
        self.assertEqual(code, 1)
        run.assert_not_called()
        self.assertIn(gen.CONTACT_ENV, out)

    def test_a_contact_with_parentheses_is_refused(self):
        code, run, _ = self.run_main(["regex"], ["--yes", "--contact", "me (x)"])
        self.assertEqual(code, 1)
        run.assert_not_called()

    def test_yes_runs_the_tools_with_the_contact(self):
        with mock.patch.object(gen, "missing", side_effect=[["regex", "names"], []]), \
                mock.patch.object(gen, "raw_export_complete", return_value=False), \
                mock.patch.object(gen.subprocess, "run") as run, \
                redirect_stdout(io.StringIO()):
            run.return_value.returncode = 0
            code = gen.main(["--yes", "--contact", "me@example.org"])
        self.assertEqual(code, 0)
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertIn("me@example.org", call.args[0])


class MissingNamesFileTests(unittest.TestCase):
    """A source copy without data/currency_names.json still starts: no names, no crash (the
    installed app always has the file)."""

    def pricing_copy(self) -> Path:
        folder = Path(tempfile.mkdtemp(prefix="windhover-pricing-"))
        data = json.loads((ROOT / "data" / "pricing.json").read_text(encoding="utf-8"))
        (folder / "pricing.json").write_text(json.dumps(data), encoding="utf-8")
        return folder / "pricing.json"

    def test_pricing_config_without_names(self):
        self.assertEqual(PricingConfig.from_file(self.pricing_copy()).cx_names, {})

    def test_exchange_ids_without_names(self):
        ids = ExchangeIds.from_file(self.pricing_copy())
        self.assertIsNotNone(ids)


if __name__ == "__main__":
    unittest.main()
