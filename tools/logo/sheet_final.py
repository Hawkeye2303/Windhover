"""The logo sheet (B3 final) and the logo files.

    .venv\\Scripts\\python tools\\logo\\sheet_final.py
writes logo.svg, logo-small-head.svg and logo-small-head-16.png (the 16 px icon, set pixel by
pixel) into src/windhover/ui/assets, and logo-sheet.png into samples/design/logo (never
committed). The W icon is drawn on the sheet only, for comparison: it wasn't chosen."""
from geom import ASSETS, SHEETS, QColor, QImage, QPainter, QRectF, Qt, svg_doc
from PySide6.QtCore import QByteArray, QPointF
from PySide6.QtGui import QFont, QFontDatabase, QLinearGradient, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer

import final
from windhover import APP_NAME

PAGE, LABEL, HEAD = "#1b1b1d", "#8f877a", "#efe7d8"
LIGHT, LIGHT_LABEL = "#f3f3f3", "#5f5f5f"
THEMES = {   # accent on its own dark background; ink: the colour for light backgrounds
    "Gold": dict(bg="#12100e", nav="#0d0b0a", raised="#25201b", text="#efe7d8",
                 muted="#b8ad98", accent="#d6b275", ink="#8a6526"),
    "Blue": dict(bg="#0f1115", nav="#0a0b0e", raised="#1f242c", text="#e8eaed",
                 muted="#a7afbb", accent="#5aa9ff", ink="#1f68c4"),
    "Violet": dict(bg="#0c0a10", nav="#0c0a10", raised="#241d30", text="#ece6f2",
                   muted="#b7abc6", accent="#b49cf2", ink="#6a4cc6"),
}
G = THEMES["Gold"]
W, H = 1800, 1800


def font(family, px, weight=None, style=None):
    f = QFontDatabase.font(family, style, 10) if style else QFont(family)
    f.setPixelSize(px)
    if weight is not None:
        f.setWeight(weight)
    return f


F_HEAD = font("Segoe UI", 15, QFont.Weight.DemiBold)
F_LABEL = font("Segoe UI", 12)
F_WM1 = font("Bahnschrift", 64, style="SemiBold SemiCondensed")
F_WM2 = font("Constantia", 60, QFont.Weight.Bold)


def tile(p, x, y, w, h, bg, radius=12):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(bg))
    p.drawRoundedRect(QRectF(x, y, w, h), radius, radius)


def text(p, x, y, s, f=F_LABEL, colour=LABEL, w=None, align=Qt.AlignmentFlag.AlignLeft):
    p.setFont(f)
    p.setPen(QColor(colour))
    if w is None:
        p.drawText(QPointF(x, y), s)
    else:
        p.drawText(QRectF(x, y - f.pixelSize(), w, f.pixelSize() * 1.6), align, s)


def icon(p, kind, size, x, y, colour):
    p.drawImage(int(x), int(y), final.render(kind, size, colour))


def section(p, x, y, s):
    text(p, x, y, s, F_HEAD, HEAD)


def sizes_row(p, x, y, w, h, bg, colour, label_colour, title):
    tile(p, x, y, w, h, bg)
    text(p, x + 20, y + 28, title, F_LABEL, label_colour)
    base = y + h - 62
    xx = x + 30
    for size in (16, 20, 24, 32, 48, 64, 96):
        icon(p, "logo", size, xx, base - size, colour)
        text(p, xx - 20, base + 24, f"{size}", F_LABEL, label_colour, w=size + 40,
             align=Qt.AlignmentFlag.AlignHCenter)
        xx += size + 46
    text(p, x + 30, base + 44, "16-24 px: the small head icon    32 px and up: the full logo",
         F_LABEL, label_colour)


def enlarged(p, kind, size, x, y, z, bg, colour, grid):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(bg))
    q = QPainter(img); q.drawImage(0, 0, final.render(kind, size, colour)); q.end()
    big = img.scaled(size * z, size * z, Qt.AspectRatioMode.IgnoreAspectRatio,
                     Qt.TransformationMode.FastTransformation)
    p.drawImage(int(x), int(y), big)
    p.setPen(QPen(QColor(grid), 1))
    for i in range(size + 1):
        p.drawLine(int(x + i * z), int(y), int(x + i * z), int(y + size * z))
        p.drawLine(int(x), int(y + i * z), int(x + size * z), int(y + i * z))


def enlarged_tile(p, x, y, w, h, bg, colour, label_colour, grid, title):
    tile(p, x, y, w, h, bg)
    text(p, x + 20, y + 28, title, F_LABEL, label_colour)
    xx = x + 24
    for kind, name in (("head", "head icon"), ("w", "W icon (compared)")):
        for size, z in ((16, 8), (20, 7)):
            yy = y + 50
            enlarged(p, kind, size, xx, yy, z, bg, colour, grid)
            text(p, xx, yy + size * z + 22, f"{name}, {size} px x{z}", F_LABEL, label_colour)
            # real size beside it
            icon(p, kind, size, xx + size * z + 10, yy + size * z - size, colour)
            xx += size * z + 10 + size + 26
    # real-size comparison at 24
    icon(p, "head", 24, x + w - 90, y + 60, colour)
    icon(p, "w", 24, x + w - 50, y + 60, colour)
    text(p, x + w - 100, y + 104, "24 px", F_LABEL, label_colour, w=80,
         align=Qt.AlignmentFlag.AlignHCenter)


def wordmark(p, x, y, w, h, f, name, tracking=0):
    tile(p, x, y, w, h, G["bg"])
    text(p, x + 20, y + 28, name, F_LABEL, LABEL)
    icon(p, "full", 96, x + 40, y + 48, G["accent"])
    f2 = QFont(f); f2.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 100 + tracking)
    text(p, x + 156, y + 120, APP_NAME, f2, G["text"])
    # light: smaller, ink
    ly = y + 168
    tile(p, x + 20, ly, w - 40, h - 188, LIGHT, 8)
    icon(p, "full", 48, x + 40, ly + (h - 188 - 48) / 2, G["ink"])
    f3 = QFont(f2); f3.setPixelSize(int(f.pixelSize() * 0.55))
    text(p, x + 100, ly + (h - 188) / 2 + f3.pixelSize() * 0.36, APP_NAME, f3, "#1e1a14")
    # small lock-up at header size
    icon(p, "head", 20, x + w - 260, ly + (h - 188 - 20) / 2, G["ink"])
    f4 = QFont(f2); f4.setPixelSize(17)
    text(p, x + w - 232, ly + (h - 188) / 2 + 6, APP_NAME, f4, "#1e1a14")


def glyph(p, kind, x, y, colour):
    """Generic stand-ins for other apps' and Windows' tray icons (not real logos)."""
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(colour))
    if kind == "dot":
        p.drawEllipse(QRectF(x + 2, y + 2, 12, 12))
    elif kind == "sq":
        p.drawRoundedRect(QRectF(x + 2, y + 2, 12, 12), 3, 3)
    elif kind == "wifi":
        p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor(colour), 1.6))
        for r in (3, 6, 9):
            p.drawArc(QRectF(x + 8 - r, y + 13 - r, 2 * r, 2 * r), 45 * 16, 90 * 16)
    elif kind == "vol":
        path = QPainterPath(); path.moveTo(x + 2, y + 6); path.lineTo(x + 5, y + 6)
        path.lineTo(x + 9, y + 2); path.lineTo(x + 9, y + 14); path.lineTo(x + 5, y + 10)
        path.lineTo(x + 2, y + 10); path.closeSubpath(); p.drawPath(path)
        p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor(colour), 1.4))
        p.drawArc(QRectF(x + 7, y + 4, 6, 8), -60 * 16, 120 * 16)
    elif kind == "chev":
        p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(QColor(colour), 1.6))
        p.drawPolyline([QPointF(x + 4, y + 10), QPointF(x + 8, y + 6), QPointF(x + 12, y + 10)])


def taskbar(p, x, y, w, dark):
    bg, fg, hover, pill = (("#1f1f1f", "#ffffff", "#2d2d2d", "#4cc2ff") if dark else
                           ("#eeeeee", "#1a1a1a", "#fbfbfb", "#005fb8"))
    ours = G["accent"] if dark else G["ink"]
    other = "#8a8a8a" if dark else "#7a7a7a"
    h = 48
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(bg)); p.drawRect(QRectF(x, y, w, h))
    # taskbar buttons (centred): generic apps, ours active
    bx = x + 150
    for i in range(5):
        if i == 3:
            p.setBrush(QColor(hover)); p.drawRoundedRect(QRectF(bx, y + 4, 40, 40), 4, 4)
            icon(p, "head", 24, bx + 8, y + 12, ours)
            p.setBrush(QColor(pill)); p.drawRoundedRect(QRectF(bx + 13, y + 42, 14, 3), 1.5, 1.5)
        else:
            p.setBrush(QColor(other)); p.drawRoundedRect(QRectF(bx + 9, y + 13, 22, 22), 5, 5)
        bx += 44
    # tray
    tx = x + w - 250
    glyph(p, "chev", tx, y + 16, fg)
    icon(p, "head", 16, tx + 30, y + 16, ours)
    glyph(p, "dot", tx + 58, y + 16, other)
    glyph(p, "wifi", tx + 104, y + 16, fg)
    glyph(p, "vol", tx + 128, y + 16, fg)
    f = font("Segoe UI", 12)
    text(p, tx + 158, y + 21, "21:00", f, fg, w=80, align=Qt.AlignmentFlag.AlignRight)
    text(p, tx + 158, y + 39, "11.12.2026", f, fg, w=80, align=Qt.AlignmentFlag.AlignRight)


def shortcut(p, x, y, w, h):
    g = QLinearGradient(x, y, x + w, y + h)
    g.setColorAt(0, QColor("#1d2b3a")); g.setColorAt(1, QColor("#3a2c44"))
    p.setPen(Qt.PenStyle.NoPen); p.setBrush(g); p.drawRoundedRect(QRectF(x, y, w, h), 12, 12)
    for i, (sel, dark_wall) in enumerate(((False, True), (True, True))):
        cx = x + 30 + i * 110
        if sel:
            p.setBrush(QColor(255, 255, 255, 46)); p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            p.drawRect(QRectF(cx - 4, y + 52, 84, 96))
        icon(p, "full", 48, cx + 14, y + 62, G["accent"])
        f = font("Segoe UI", 12)
        text(p, cx - 9, y + 131, APP_NAME, f, "#000000", w=92, align=Qt.AlignmentFlag.AlignHCenter)
        text(p, cx - 10, y + 130, APP_NAME, f, "#ffffff", w=92, align=Qt.AlignmentFlag.AlignHCenter)
    text(p, x + 20, y + 28, "Desktop shortcut, 48 px", F_LABEL, "#d0d0d0")


def header(p, x, y, w, h, name):
    t = THEMES[name]
    tile(p, x, y, w, h, t["nav"], 10)
    icon(p, "head", 24, x + 16, y + 18, t["accent"])
    text(p, x + 48, y + 36, APP_NAME, font("Segoe UI", 16, QFont.Weight.DemiBold), t["text"])
    text(p, x + 48, y + 54, "0.37.0", font("Segoe UI", 11), t["muted"])
    items = ("Session", "Runs", "Regex", "Build", "Settings")
    for i, item in enumerate(items):
        iy = y + 72 + i * 31
        if i == 0:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(t["raised"]))
            p.drawRoundedRect(QRectF(x + 10, iy, w - 20, 26), 5, 5)
            p.setBrush(QColor(t["accent"])); p.drawRoundedRect(QRectF(x + 10, iy + 6, 3, 14), 1.5, 1.5)
        text(p, x + 24, iy + 18, item, font("Segoe UI", 13),
             t["text"] if i == 0 else t["muted"])
    text(p, x + 12, y + h + 18, f"Main window menu, {name}", F_LABEL, LABEL)


def themes_row(p, x, y):
    tw = (W - 60 - 40) / 3
    for i, (name, t) in enumerate(THEMES.items()):
        tx = x + i * (tw + 20)
        tile(p, tx, y, tw, 120, t["bg"])
        tile(p, tx, y + 128, tw, 100, LIGHT)
        text(p, tx + 20, y + 26, f"{name}   accent {t['accent']}", F_LABEL, t["muted"])
        text(p, tx + 20, y + 152, f"on light: ink {t['ink']}", F_LABEL, LIGHT_LABEL)
        xx = tx + 24
        for size in (64, 32, 24, 20, 16):
            icon(p, "logo", size, xx, y + 108 - size, t["accent"])
            icon(p, "logo", size if size < 64 else 48, xx, y + 128 + 92 - (size if size < 64 else 48),
                 t["ink"])
            xx += max(size, 48 if size == 64 else size) + 22
        icon(p, "full", 96, tx + tw - 120, y + 12, t["accent"])


def build_sheet(out="logo-sheet.png"):
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(QColor(PAGE))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    text(p, 30, 42, APP_NAME, font("Segoe UI", 26, QFont.Weight.DemiBold), HEAD)
    text(p, 200, 42, "logo B3, final draft: a gem split by a hovering kestrel whose raised wings "
         "and head form a W. One colour; all sizes at real size.", F_LABEL, LABEL)

    # row 1: large, real sizes dark and light, 256
    tile(p, 30, 70, 440, 440, G["bg"])
    text(p, 50, 98, "Logo, large", F_LABEL, LABEL)
    p.drawImage(70, 110, final.render("full", 360, G["accent"]))
    sizes_row(p, 490, 70, 860, 210, G["bg"], G["accent"], LABEL, "Real size on dark (Gold)")
    sizes_row(p, 490, 300, 860, 210, LIGHT, G["ink"], LIGHT_LABEL, "Real size on light (Gold ink)")
    tile(p, 1370, 70, 400, 440, G["bg"])
    text(p, 1390, 98, "256 px", F_LABEL, LABEL)
    p.drawImage(1442, 160, final.render("full", 256, G["accent"]))

    # row 2: 16 and 20 px enlarged, head vs W, dark and light
    section(p, 30, 548, "Small icons, 16 and 20 px enlarged: the head icon (used) and the W icon (compared)")
    enlarged_tile(p, 30, 560, 860, 270, G["bg"], G["accent"], LABEL, "#2a2520", "On dark")
    enlarged_tile(p, 910, 560, 860, 270, LIGHT, G["ink"], LIGHT_LABEL, "#dcdcdc", "On light")

    # row 3: theme colours
    section(p, 30, 868, "Theme colours: accent on the theme's own background; ink on light")
    themes_row(p, 30, 880)

    # row 4: wordmarks
    section(p, 30, 1148, "The name beside it")
    wordmark(p, 30, 1160, 860, 300, F_WM1, "Bahnschrift SemiBold SemiCondensed", tracking=2)
    wordmark(p, 910, 1160, 860, 300, F_WM2, "Constantia Bold")

    # row 5: mock-ups
    section(p, 30, 1498, "Mock-ups at real size")
    taskbar(p, 30, 1512, 860, True)
    text(p, 30, 1580, "Windows taskbar, dark: taskbar button 24 px, tray 16 px (other icons are "
         "generic stand-ins)", F_LABEL, LABEL)
    taskbar(p, 30, 1594, 860, False)
    text(p, 30, 1662, "Windows taskbar, light (ink colour)", F_LABEL, LABEL)
    shortcut(p, 910, 1512, 250, 238)
    for i, name in enumerate(THEMES):
        header(p, 1180 + i * 200, 1512, 190, 238, name)
    p.end()
    SHEETS.mkdir(parents=True, exist_ok=True)
    img.save(str(SHEETS / out))
    print("saved", SHEETS / out)


def write_svgs():
    """One colour (Gold), centred in a square box. The W icon is only checked (not written)."""
    from geom import draw
    import svg_clean
    svg_clean.main()          # logo.svg and logo-small-head.svg, with real curves, checked at 1024 px
    shapes = {"logo-small-w.svg": (final.small_w(24), 24)}     # straight lines only
    for name, (path, box) in shapes.items():
        doc = svg_doc(path, box, "#d6b275")
        # check: the SVG renders like the shape
        a = QImage(240, 240, QImage.Format.Format_ARGB32_Premultiplied); a.fill(0)
        b = QImage(240, 240, QImage.Format.Format_ARGB32_Premultiplied); b.fill(0)
        qa = QPainter(a); draw(qa, path, box, 0, 0, 240, "#d6b275"); qa.end()
        qb = QPainter(b); QSvgRenderer(QByteArray(doc.encode())).render(qb, QRectF(0, 0, 240, 240)); qb.end()
        diff = sum(1 for yy in range(240) for xx in range(240)
                   if abs(a.pixelColor(xx, yy).alpha() - b.pixelColor(xx, yy).alpha()) > 40)
        r = path.boundingRect()
        print(f"{name}: {len(doc)} bytes, pixels differing {diff}, bounds "
              f"x {r.left():.1f}-{r.right():.1f}, y {r.top():.1f}-{r.bottom():.1f} in {box}")
    final.render("head", 16, "#d6b275").save(str(ASSETS / "logo-small-head-16.png"))


if __name__ == "__main__":
    write_svgs()
    build_sheet()
