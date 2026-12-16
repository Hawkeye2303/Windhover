"""The installer's wizard pictures (v0.79.25, the maintainer's retest of 0.79.21: a few blurry
pixels on a teal square): one image per display scaling at Inno Setup 6.6+'s exact sizes,
listed in packaging/windhover.iss from 100 % to 200 %, made by tools/logo/installer_images.py."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ISS = ROOT / "packaging" / "windhover.iss"
IMAGES = ROOT / "packaging" / "images"
LARGE = ((202, 386), (269, 515), (336, 643), (403, 772), (430, 824))
SMALL = (58, 77, 97, 116, 124)

try:
    from PySide6.QtGui import QColor, QImage
except ImportError:   # pragma: no cover
    QImage = None


def listed(key: str) -> list[str]:
    match = re.search(rf"^{key}=(.+)$", ISS.read_text(encoding="utf-8"), re.MULTILINE)
    assert match, key
    return [part.strip() for part in match.group(1).split(",")]


class InstallerImageTests(unittest.TestCase):
    def test_the_generator_makes_these_sizes(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "installer_images", ROOT / "tools" / "logo" / "installer_images.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.LARGE, LARGE)
        self.assertEqual(module.SMALL, SMALL)

    def test_every_scaling_is_listed_in_order(self):
        self.assertEqual(listed("WizardImageFile"),
                         [f"images\\wizard-{w}x{h}.png" for w, h in LARGE])
        self.assertEqual(listed("WizardSmallImageFile"),
                         [f"images\\wizard-small-{n}.png" for n in SMALL])
        for name in listed("WizardImageFile") + listed("WizardSmallImageFile"):
            self.assertTrue((ISS.parent / name.replace("\\", "/")).is_file(), name)

    @unittest.skipIf(QImage is None, "PySide6 not installed (use the .venv interpreter)")
    def test_each_image_has_its_exact_size_and_the_gold_logo(self):
        from windhover.ui import themes
        t = themes.get("gold")
        gold = QColor(t.accent)
        files = [(IMAGES / f"wizard-{w}x{h}.png", (w, h)) for w, h in LARGE]
        files += [(IMAGES / f"wizard-small-{n}.png", (n, n)) for n in SMALL]
        for path, (w, h) in files:
            with self.subTest(path.name):
                img = QImage(str(path))
                self.assertEqual((img.width(), img.height()), (w, h))
                self.assertFalse(img.hasAlphaChannel())            # opaque, nothing see-through
                corner = img.pixelColor(w - 1, h - 1)
                self.assertEqual(corner.name(), QColor(t.bg).name())   # the Gold background
                golden = sum(1 for x in range(0, w, 2) for y in range(0, h, 2)
                             if img.pixelColor(x, y).name() == gold.name())
                self.assertGreater(golden, (w * h / 4) * 0.03)     # the logo, solid gold


if __name__ == "__main__":
    unittest.main()
