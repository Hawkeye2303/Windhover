"""Numbers as text never in exponent form (v0.68.2, the maintainer's in-game test of Find upgrades,
point 9: "about 2.14312e+06 ex" must read "about 2,143,120 ex")."""
import unittest

import tests  # noqa: F401
from windhover.number_format import grouped, plain


class NumberFormatTests(unittest.TestCase):
    def test_grouped(self):
        self.assertEqual(grouped(2143120.0), "2,143,120")
        self.assertEqual(grouped(2143120.4, 6), "2,143,120")
        self.assertEqual(grouped(12345.6789), "12,346")        # ".4g" made it 1.235e+04
        self.assertEqual(grouped(1660), "1,660")
        self.assertEqual(grouped(99.96), "100")
        self.assertEqual(grouped(48.5), "48.5")
        self.assertEqual(grouped(48.0), "48")
        self.assertEqual(grouped(0.0123456, 2), "0.012")
        self.assertEqual(grouped(0.00001234, 2), "0.000012")   # ".2g" made it 1.2e-05
        self.assertEqual(grouped(0), "0")
        self.assertEqual(grouped(-1234567), "-1,234,567")
        self.assertEqual(grouped(None), "")

    def test_plain(self):
        self.assertEqual(plain(2e6), "2000000")
        self.assertEqual(plain(2143120.5), "2143120.5")
        self.assertEqual(plain(0.25), "0.25")
        self.assertEqual(plain(7), "7")
        self.assertEqual(plain(7.0), "7")
        self.assertEqual(plain(None), "")

    def test_no_exponent_anywhere(self):
        for v in (1e6, 2.14312e6, 1e9 + 0.5, 1.5e-5, 123456789.0, 1e-9):
            for text in (grouped(v), grouped(v, 2), grouped(v, 6), plain(v)):
                self.assertNotIn("e", text.lower(), (v, text))

    def test_money_and_the_number_fields(self):
        from windhover.pricing import money
        self.assertEqual(money._number(0.0000123, False), "0.000012")
        try:
            from windhover.ui.number_field import number_text
        except ImportError:   # PySide6 not installed
            return
        self.assertEqual(number_text(2e6), "2000000")
        self.assertEqual(number_text(2143120.5), "2143120.5")

if __name__ == "__main__":
    unittest.main()
