"""tools/decode_trade_link.py: offline decoding of trade-site links."""
import base64
import gzip
import importlib.util
import json
import unittest
from pathlib import Path
from urllib.parse import quote

import tests

ROOT = Path(tests.__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("decode_trade_link",
                                               ROOT / "tools" / "decode_trade_link.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)

QUERY = {"query": {"status": {"option": "available"}, "type": "Utility Belt",
                   "stats": [{"type": "and", "filters": []}]}}


class DecodeTests(unittest.TestCase):
    def test_search_id_link(self):
        packed = base64.urlsafe_b64encode(gzip.compress(json.dumps(QUERY).encode())).decode()
        link = ("https://www.pathofexile.com/trade2/search/poe2/Forbidden%20Rites/"
                + quote(packed.rstrip("="), safe=""))
        query = tool.decode(link)
        self.assertEqual(query, QUERY)
        self.assertEqual(tool.status_of(query), "query.status = {'option': 'available'}")

    def test_q_link_and_status_filters(self):
        q = {"query": {"filters": {"status_filters": {"filters": {"status": {"option": "any"}}}}}}
        link = "https://www.pathofexile.com/trade2/search/poe2/Standard?q=" + quote(json.dumps(q))
        self.assertIn("status_filters", tool.status_of(tool.decode(link)))

    def test_not_a_query(self):
        with self.assertRaises(ValueError):
            tool.decode("https://www.pathofexile.com/trade2/search/poe2/Standard/abc123")


if __name__ == "__main__":
    unittest.main()
