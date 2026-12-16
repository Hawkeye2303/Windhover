"""Item pictures scaled once, smoothly, straight to device pixels (v0.55.2, the maintainer's report:
grainy, blocky currency pictures; `ui/picture_fit.py`).

Every place that draws an item picture (the Runs page's and loot window's `LootPicture`, the
Build page's slots, the item card of the tooltips and the price window, a socket's rune) is
rendered into an image at 100, 125 and 150 % and compared with the picture scaled by Qt's
smooth scaling to the same device pixels: they must match. Also: a picture smaller than its
box is never enlarged, only centred; the transparent background stays; results are cached
per picture, size and scale."""
import unittest

try:
    from PySide6.QtCore import QRectF, QSize, QSizeF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover
    QApplication = None

SCALES = (1.0, 1.25, 1.5)
BORDER = 8


def pattern(side: int = 108, border: int = BORDER, fine: bool = False) -> "QPixmap":
    """Coarse coloured blocks with a gradient and a fine red / blue checkerboard (the hardest
    case for a poor scale) inside a transparent border, like a currency picture on its clear
    background."""
    image = QImage(side, side, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    half = side // 2
    for y in range(border, side - border):
        for x in range(border, side - border):
            if fine or (x >= half and y >= half):      # a fine checkerboard
                colour = QColor(220, 40, 30) if (x + y) % 2 else QColor(30, 60, 230)
            else:                            # coarse blocks and a gradient: edges to keep
                block = ((x // 9) + (y // 9)) % 3
                colour = QColor((40, 200, 90)[block], (x * 2) % 256, (y * 2) % 256)
            image.setPixelColor(x, y, colour)
    return QPixmap.fromImage(image)


def render(widget, dpr: float) -> "QImage":
    """The widget painted as Windows would at this display scale."""
    size = widget.size()
    image = QImage(round(size.width() * dpr), round(size.height() * dpr),
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(dpr)
    image.fill(QColor(0, 0, 0))
    widget.render(image)
    return image.convertToFormat(QImage.Format.Format_ARGB32)


def opaque_pixels(reference: "QImage"):
    """The reference's fully opaque pixels away from its edge (their colour doesn't depend on
    the background)."""
    for y in range(1, reference.height() - 1):
        for x in range(1, reference.width() - 1):
            if all(reference.pixelColor(x + dx, y + dy).alpha() == 255
                   for dx in (-1, 0, 1) for dy in (-1, 0, 1)):
                yield x, y


def colours(image: "QImage") -> list:
    return [[image.pixelColor(x, y).getRgb()[:3] for x in range(image.width())]
            for y in range(image.height())]


def best_match(image: "QImage", reference: "QImage") -> tuple[float, int, int]:
    """Where in the image the reference's opaque inside fits best, and how well: the mean
    difference per colour channel (0 to 255)."""
    inside = list(opaque_pixels(reference))
    ref, img = colours(reference), colours(image)
    best = (1e9, 0, 0)
    for top in range(0, image.height() - reference.height() + 1):
        for left in range(0, image.width() - reference.width() + 1):
            total = 0
            for x, y in inside:
                a, b = img[top + y][left + x], ref[y][x]
                total += abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])
                if total / (3 * len(inside)) >= best[0]:
                    break
            d = total / max(1, 3 * len(inside))
            if d < best[0]:
                best = (d, left, top)
    return best


def smooth_reference(source: "QPixmap", box_logical: "QSizeF", dpr: float) -> "QImage":
    """The picture smooth-scaled once to the box's device pixels, proportions kept."""
    target = QSize(int(box_logical.width() * dpr + 1e-6), int(box_logical.height() * dpr + 1e-6))
    size = source.size().scaled(target, Qt.AspectRatioMode.KeepAspectRatio)
    # premultiplied alpha, the right way to scale a picture with a transparent background
    image = source.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    if size.width() < source.width():
        image = image.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return image.convertToFormat(QImage.Format.Format_ARGB32)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PictureFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def check_widget(self, widget, box_logical: "QSizeF", source=None):
        source = source or pattern()
        for dpr in SCALES:
            with self.subTest(widget=type(widget).__name__, scale=f"{round(dpr * 100)} %"):
                image = render(widget, dpr)
                reference = smooth_reference(source, box_logical, dpr)
                d, left, top = best_match(image, reference)
                self.assertLess(d, 2.0, f"{d:.1f} of 255 away from the smooth reference")

    def test_the_loot_picture_matches_a_smooth_scale(self):
        from windhover.ui.loot_picture import LootPicture
        w = LootPicture(24)
        w.pixmap = pattern()
        self.check_widget(w, QSizeF(22, 22))

    def test_the_item_card_picture_matches_a_smooth_scale(self):
        from windhover.ui.item_card import ItemPicture
        w = ItemPicture((1, 1))
        w.set_pixmap(pattern())
        side = w.width() - 6
        self.check_widget(w, QSizeF(side, w.height() - 6))

    def test_a_build_slot_matches_a_smooth_scale(self):
        from types import SimpleNamespace
        from windhover.ui.inventory import ItemSlot
        w = ItemSlot("Ring")
        w.resize(52, 52)
        w.item = SimpleNamespace(empty=False, rarity="Rare")
        w.picture = pattern()
        self.check_widget(w, QSizeF(52 - 12, 52 - 12))

    def test_a_rune_matches_a_smooth_scale_inside_its_ring(self):
        from windhover.ui.item_card import RuneRing
        w = RuneRing(True, size=40)
        w.set_pixmap(pattern())
        inner = QRectF(w.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        for dpr in SCALES:
            with self.subTest(scale=f"{round(dpr * 100)} %"):
                image = render(w, dpr)
                reference = smooth_reference(pattern(), inner.size(), dpr)
                # only the middle of the ring (the clip cuts the corners)
                c = reference.height() // 2
                middle = reference.copy(c - 6, c - 6, 12, 12)
                d, _, _ = best_match(image, middle)
                self.assertLess(d, 2.0)

    def test_the_old_way_was_far_from_the_reference(self):
        """The cause, kept as a check: drawing the original into the box on each paint (a
        bilinear filter) is far from a smooth scale; the new way is not."""
        from windhover.ui import picture_fit
        source = pattern(fine=True)
        for dpr in SCALES:
            box = QRectF(0, 0, 22, 22)
            reference = smooth_reference(source, box.size(), dpr)
            for old in (True, False):
                image = QImage(round(22 * dpr), round(22 * dpr),
                               QImage.Format.Format_ARGB32_Premultiplied)
                image.setDevicePixelRatio(dpr)
                image.fill(QColor(0, 0, 0))
                p = QPainter(image)
                if old:
                    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    p.drawPixmap(box, source, QRectF(source.rect()))
                else:
                    picture_fit.draw_centred(p, source, box)
                p.end()
                d, _, _ = best_match(image.convertToFormat(QImage.Format.Format_ARGB32),
                                     reference)
                if old:
                    self.assertGreater(d, 10.0)
                else:
                    self.assertLess(d, 2.0)

    def test_a_small_picture_is_never_enlarged_only_centred(self):
        from windhover.ui import picture_fit
        small = pattern(20, 2)
        for dpr in SCALES:
            fit = picture_fit.fitted(small, QSizeF(40, 40), dpr)
            self.assertEqual((fit.width(), fit.height()), (20, 20))
            self.assertEqual(fit.devicePixelRatio(), dpr)
            image = QImage(round(40 * dpr), round(40 * dpr),
                           QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(dpr)
            image.fill(QColor(0, 0, 0))
            p = QPainter(image)
            where = picture_fit.draw_centred(p, small, QRectF(0, 0, 40, 40))
            p.end()
            self.assertAlmostEqual(where.center().x(), 20, delta=1 / dpr)
            self.assertAlmostEqual(where.center().y(), 20, delta=1 / dpr)
            reference = small.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            d, left, top = best_match(image.convertToFormat(QImage.Format.Format_ARGB32),
                                      reference)
            self.assertEqual(d, 0.0)                 # the original's own pixels, 1:1
            self.assertLessEqual(abs(left + 10 - image.width() / 2), 1)

    def test_proportions_are_kept(self):
        from windhover.ui import picture_fit
        tall = QPixmap(47, 94)
        tall.fill(QColor(200, 0, 0))
        fit = picture_fit.fitted(tall, QSizeF(40, 40), 1.5)
        self.assertEqual((fit.width(), fit.height()), (30, 60))

    def test_the_transparent_background_stays(self):
        from windhover.ui import picture_fit
        fit = picture_fit.fitted(pattern(), QSizeF(22, 22), 1.25).toImage()
        self.assertTrue(fit.hasAlphaChannel())
        self.assertEqual(fit.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(fit.pixelColor(fit.width() // 2, fit.height() // 2).alpha(), 255)

    def test_results_are_cached_per_picture_size_and_scale(self):
        from windhover.ui import picture_fit
        source = pattern()
        a = picture_fit.fitted(source, QSizeF(24, 24), 1.25)
        self.assertEqual(a.cacheKey(), picture_fit.fitted(source, QSizeF(24, 24), 1.25).cacheKey())
        self.assertNotEqual(a.cacheKey(), picture_fit.fitted(source, QSizeF(24, 24), 1.5).cacheKey())
        self.assertNotEqual(a.cacheKey(), picture_fit.fitted(source, QSizeF(30, 30), 1.25).cacheKey())
        for i in range(picture_fit.CACHE_MAX + 20):   # the cache keeps its limit
            picture_fit.fitted(source, QSizeF(10 + i % 90, 10 + i // 90), 1.0)
        self.assertLessEqual(picture_fit.cache_size(), picture_fit.CACHE_MAX)


if __name__ == "__main__":
    unittest.main()
