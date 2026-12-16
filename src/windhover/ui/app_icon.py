"""The app's logo, and how the app shows itself in Windows (v0.40.0, docs/ui.md "Logo").

The logo is a gem split by a hovering kestrel whose raised wings and head form a W. Its files
are in ui/assets, made by tools/logo (never edited by hand), each one colour:
- logo.svg: the full logo, used from FULL_FROM (32) device pixels up;
- logo-small-head.svg: the small head icon (a solid gem with the head cut out), 20-31 px;
- logo-small-head-16.png: the same head set pixel by pixel for 16 px, used below 20 px;
- logo-mark-16/20/24.png (v0.79.26): Windows' icons only (the .ico, the tray, the title bar and
  the taskbar) at exactly 16, 20 and 24 px: the gem's diamond with one eye, set by hand on the
  pixel grid with a 1 px dark outline (tools/logo/small_marks.py; `icon_image`).
Each place colours it: inside our windows the window theme's accent; on Windows' taskbar and
tray the main window theme's accent on a dark taskbar and its darker `logo_ink` on a light one
(the shades from the logo work). The .ico (ICO_FILE, 16-256 px, the logo's own gold) is for a
later .exe; the app itself draws its icons from the files above.

Windows: `set_app_user_model_id` gives the process our own AppUserModelID, so the taskbar
shows our window icon instead of Python's and doesn't group us with other Python programs.
`taskbar_is_light` reads one Windows setting (read-only), to pick the tray icon's shade.
"""
import re
import struct
import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

from .. import APP_NAME

ASSETS = Path(__file__).with_name("assets")
FULL = "logo.svg"
HEAD = "logo-small-head.svg"
PIXEL16 = "logo-small-head-16.png"
ICO_COLOUR = "#d6b275"
"""The logo's own gold (the files' colour, the Gold theme's accent): the .ico's colour."""

HEAD_FROM = 20
FULL_FROM = 32
ICON_SIZES = (16, 20, 24, 28, 30, 32, 36, 40, 42, 48, 64, 128, 256)
"""The app's own icon (tray, title bar, taskbar, Alt+Tab), each size drawn from the logo, so
Windows never scales one (v0.79.25): the tray and title bar ask for 16, 20, 24, 28 and 32 px at
100-200 %, the taskbar for 24, 30, 36, 42 and 48, Alt+Tab and Explorer for 32-256."""
MARK_SIZES = (16, 20, 24)
"""Windows' icons at these sizes use the hand-drawn mark (v0.79.26, the user's choice)."""
MARK_INK = "#12100e"
"""The mark's outline, kept in every colour (the Gold theme's background)."""
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
"""The .ico's sizes (the exe, the setup file, the Start menu, the Apps list): the standard
ones, 40 px included since v0.79.25 (Windows scaled the 48 px one down, blurred)."""

PERSONALIZE_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
TASKBAR_LIGHT_VALUE = "SystemUsesLightTheme"
"""Settings > Personalisation > Colours > "Choose your default Windows mode": the taskbar's and
the tray's light or dark background (apps have their own setting, AppsUseLightTheme)."""


def variant(px: int) -> str:
    """The file drawn at `px` device pixels: 16 px drawing, small head or full logo."""
    return PIXEL16 if px < HEAD_FROM else HEAD if px < FULL_FROM else FULL


@lru_cache(maxsize=8)
def _source(name: str) -> bytes:
    return (ASSETS / name).read_bytes()


@lru_cache(maxsize=64)
def image(px: int, colour: str) -> QImage:
    """The logo as a px x px image in `colour` on transparent, from the file for that size.
    Cached (64 entries: a few sizes in a few colours); the result is shared, so copy it
    before changing it."""
    px = max(1, int(px))
    img = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    name = variant(px)
    if name == PIXEL16:
        drawing = QImage.fromData(_source(name))
        if drawing.width() == px:
            p.drawImage(0, 0, drawing)
        else:   # 17-19 px (e.g. 16 px at 110 %): the drawing scaled, still crisper than the SVG
            p.drawImage(QRectF(0, 0, px, px), drawing)
    else:
        from PySide6.QtSvg import QSvgRenderer
        QSvgRenderer(QByteArray(_source(name))).render(p, QRectF(0, 0, px, px))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(img.rect(), QColor(colour))   # one colour: keep the shape's alpha, take ours
    p.end()
    return img


def pixmap(size: int, colour: str, dpr: float = 1.0) -> QPixmap:
    """The logo for `size` logical pixels on a screen of `dpr`, drawn at its device pixels."""
    px = max(1, round(size * dpr))
    pm = QPixmap.fromImage(image(px, colour))
    pm.setDevicePixelRatio(px / size)
    return pm


def draw(p: QPainter, rect: QRectF, colour: str) -> None:
    """Draw the logo into the square `rect`, picking the file by the device pixels it covers
    (a 24 px mark at 150 % is 36 device pixels: the full logo)."""
    device = p.device()
    dpr = device.devicePixelRatioF() if device is not None else 1.0
    px = max(1, round(rect.width() * dpr))
    p.drawImage(rect, image(px, colour))


HAT_ROOM = 0.25
"""The Santa hat stands this share of the logo's side above the logo (it sits ON the diamond's
top point): a place that draws the logo with its hat leaves that room above it (`hat_logo_rect`)."""

HAT_APEX = (0.5, 0.017)
"""The diamond's top point in shares of the logo's side (measured from logo.svg): the hat's
own frame starts there, so the brim is centred on it."""

HAT_SIMPLE_BELOW = 28
"""Logo sides (device pixels) below which the hat is drawn plain: flat red and white, without
fur tufts, shading or the outline."""

HAT_ARCH = 2.0
"""The brim's curve, following the gem's top edges: its middle line lies at
0.035 + HAT_ARCH * x^2 below the top point (x from the point, in shares of the side)."""

HAT_BRIM_HALF = 0.22
HAT_BRIM_THICK = 0.045
HAT_POMPOM = (0.33, 0.125, 0.055)
"""The pompom (x, y from the top point, radius): hanging beside the gem's right shoulder."""


def hat_logo_rect(box: QRectF) -> QRectF:
    """The logo's square inside `box` when it wears the hat: as large as fits with the hat's
    room above it, at the bottom of the box and centred across."""
    side = min(box.width(), box.height() / (1 + HAT_ROOM))
    return QRectF(box.center().x() - side / 2, box.bottom() - side, side, side)


def _hat_brim(fluffy: bool):
    """The brim in the hat's frame: a band curved over the gem's top point (its ends rest on
    the gem's top edges, so no gap shows anywhere), fluffy with tufts along both edges."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath
    top, bottom, n = [], [], 16
    for i in range(n + 1):
        x = -HAT_BRIM_HALF + 2 * HAT_BRIM_HALF * i / n
        mid = 0.035 + HAT_ARCH * x * x
        top.append(QPointF(x, mid - HAT_BRIM_THICK))
        bottom.append(QPointF(x, mid + HAT_BRIM_THICK))
    band = QPainterPath(top[0])
    for q in top[1:] + bottom[::-1]:
        band.lineTo(q)
    band.closeSubpath()
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)   # overlaps stay filled
    path.addPath(band)
    for x in (-HAT_BRIM_HALF, HAT_BRIM_HALF):   # rounded ends
        path.addEllipse(QPointF(x, 0.035 + HAT_ARCH * x * x), HAT_BRIM_THICK, HAT_BRIM_THICK)
    if fluffy:
        for i, x in enumerate((-0.17, -0.085, 0.0, 0.085, 0.17)):
            path.addEllipse(QPointF(x, 0.035 + HAT_ARCH * x * x - HAT_BRIM_THICK
                                    + 0.006 * (i % 2)), 0.05, 0.026)
            xb = x + 0.04
            if abs(xb) < HAT_BRIM_HALF:
                path.addEllipse(QPointF(xb, 0.035 + HAT_ARCH * xb * xb + HAT_BRIM_THICK
                                        - 0.006 * (i % 2)), 0.048, 0.024)
    return path.simplified()


def _hat_cone():
    """The cone in the hat's frame: rising from behind the brim, leaning a little to the right
    and flopping down over the gem's right shoulder."""
    from PySide6.QtCore import QPointF as P
    from PySide6.QtGui import QPainterPath
    c = QPainterPath(P(-0.165, 0.05))
    c.cubicTo(P(-0.17, -0.03), P(-0.15, -0.09), P(-0.12, -0.13))
    c.cubicTo(P(-0.07, -0.20), P(0.03, -0.245), P(0.10, -0.235))
    c.cubicTo(P(0.20, -0.22), P(0.31, -0.08), P(0.33, 0.11))
    c.cubicTo(P(0.29, 0.06), P(0.24, -0.03), P(0.19, -0.06))
    c.cubicTo(P(0.15, -0.04), P(0.16, 0.0), P(0.165, 0.05))
    c.closeSubpath()
    return c


def draw_hat(p: QPainter, rect: QRectF, red: str, white: str) -> None:
    """A Santa hat worn by the logo in `rect` (the Yule theme's decorations, 1.0.0.44; worn,
    not floating, since 1.0.0.45): the brim centred on the diamond's top point and curved over
    it, so the point disappears inside it, its ends resting on the gem's top edges; the cone
    leaning a little to the right and flopping down over the right shoulder, the pompom
    hanging beside the shoulder; the red shaded and edged in a darker red, so it reads also on
    the sidebar's velvet. It stands `HAT_ROOM` of the logo's side above `rect` and never
    reaches the kestrel's eye. One drawing for every size, scaled to `rect`, vector, so sharp
    at each; small logos get it plain (`HAT_SIMPLE_BELOW`), the 16, 20 and 24 px icons a
    hand-drawn one (`HAT_PIXELS`)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QLinearGradient, QPainterPath, QPen
    s = rect.width()
    device = p.device()
    dpr = device.devicePixelRatioF() if device is not None else 1.0
    simple = s * dpr < HAT_SIMPLE_BELOW
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.left() + HAT_APEX[0] * s, rect.top() + HAT_APEX[1] * s)
    p.scale(s, s)
    base = QColor(red)
    dark = base.darker(185)
    if simple:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(base)
    else:
        shade = QLinearGradient(QPointF(-0.15, -0.2), QPointF(0.25, 0.0))
        shade.setColorAt(0, base.lighter(118))
        shade.setColorAt(0.55, base)
        shade.setColorAt(1, base.darker(145))
        p.setBrush(shade)
        p.setPen(QPen(dark, 0.016))
    p.drawPath(_hat_cone())
    if not simple:   # the crease where it flops over
        p.setPen(QPen(dark, 0.012))
        p.setBrush(Qt.BrushStyle.NoBrush)
        fold = QPainterPath(QPointF(0.09, -0.215))
        fold.cubicTo(QPointF(0.15, -0.17), QPointF(0.18, -0.11), QPointF(0.19, -0.06))
        p.drawPath(fold)
    fur = QColor(white)
    edge = QColor(white).darker(135)
    x, y, r = HAT_POMPOM
    if simple:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fur)
        p.drawPath(_hat_brim(False))
        p.drawEllipse(QPointF(x, y), r, r)
        p.restore()
        return
    soft = QLinearGradient(QPointF(0, -0.03), QPointF(0, 0.16))   # a little shade below
    soft.setColorAt(0, fur)
    soft.setColorAt(0.5, fur)
    soft.setColorAt(1, edge)
    p.setPen(QPen(edge, 0.008))
    p.setBrush(soft)
    p.drawPath(_hat_brim(True))
    p.setPen(QPen(edge, 0.010))   # the pompom, tufted
    p.setBrush(fur)
    p.drawEllipse(QPointF(x, y), r, r)
    p.setPen(Qt.PenStyle.NoPen)
    for dx, dy in ((-0.03, -0.028), (0.034, -0.022), (0.03, 0.03), (-0.026, 0.03)):
        p.drawEllipse(QPointF(x + dx, y + dy), 0.026, 0.026)
    p.restore()


def mark_name(px: int) -> str:
    return f"logo-mark-{px}.png"


HAT_PIXELS = {
    16: ("......ooRRWo....",
         "....oooRRRoo....",
         "...ooRRRRRooo...",
         "...oWWWWWWWWo...",
         "..oooooooooooo.."),
    20: (".........ooRRWo.....",
         ".......oooRRRoo.....",
         "......ooRRRRRo......",
         "....oooRRRRRRooo....",
         "....oWWWWWWWWWWo....",
         "...oooooooooooooo..."),
    24: ("...........ooRRWo.......",
         ".........oooRRRoo.......",
         "........ooRRRRRo........",
         ".......ooRRRRRRo........",
         ".....oooRRRRRRRoooo.....",
         ".....oWWWWWWWWWWWWo.....",
         "....oooooooooooooooo...."),
}
"""The Yule hat on the 16, 20 and 24 px marks, set by hand pixel by pixel like the marks (the
user's requests of 2026-12-15: a drawn hat was a pink smudge at 16 px and blurry at 24): these
rows replace the mark's top rows. R the hat's red: a flat cone leaning to the right; W its
white: one straight row of brim on the diamond's top corner and one pixel of pompom at the tip;
o the marks' dark ink (`MARK_INK`): a 1 px outline round the whole hat, as round the diamond, so
the white reads on a light taskbar too; # the mark's gold; . clear. No shading, no
anti-aliasing. Drawn as the shapes, then the ink set round them, and kept as written."""


@lru_cache(maxsize=32)
def icon_image(px: int, colour: str, hat: tuple[str, str] | None = None) -> QImage:
    """The picture for Windows' icons (the .ico, the tray, the title bar, the taskbar) at `px`:
    at 16, 20 and 24 px the hand-drawn mark, its gold in `colour` and its dark outline kept, set
    pixel for pixel (v0.79.26); at other sizes `image`. With `hat` (red, white: the Yule theme,
    1.0.0.44) the logo wears the Santa hat: hand-drawn at 16, 20 and 24 px (`HAT_PIXELS`), and
    from 25 px the shared drawing with the logo a little smaller to make room above it
    (`hat_logo_rect`). Cached and shared: copy to change."""
    if hat is not None and px not in MARK_SIZES:
        out = QImage(px, px, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        logo = hat_logo_rect(QRectF(0, 0, px, px))
        draw(p, logo, colour)
        draw_hat(p, logo, *hat)
        p.end()
        return out
    if px not in MARK_SIZES:
        return image(px, colour)
    src = QImage.fromData(_source(mark_name(px))).convertToFormat(QImage.Format.Format_ARGB32)
    out = src.copy()
    gold, want = QColor(ICO_COLOUR).rgb(), QColor(colour)
    for y in range(px):
        for x in range(px):
            c = src.pixelColor(x, y)
            if c.alpha() == 255 and c.rgb() == gold:
                out.setPixelColor(x, y, want)
    if hat is not None:
        paint = {"R": QColor(hat[0]), "W": QColor(hat[1]), "o": QColor(MARK_INK),
                 "#": want, ".": QColor(0, 0, 0, 0)}
        for y, row in enumerate(HAT_PIXELS[px]):
            for x, ch in enumerate(row):
                out.setPixelColor(x, y, paint[ch])
    return out


def icon(colour: str, sizes=ICON_SIZES, hat: tuple[str, str] | None = None) -> QIcon:
    """A QIcon with the logo at each size (Windows picks the one it needs); `hat` as in
    `icon_image` (never in the .ico: it is made without one)."""
    result = QIcon()
    for n in sizes:
        result.addPixmap(QPixmap.fromImage(icon_image(n, colour, hat)))
    return result


# ---- Windows: the taskbar's shade and the AppUserModelID ----------------------------------

def taskbar_is_light() -> bool:
    """True when Windows' taskbar and tray are light. Read-only; False (dark, Windows'
    default) when it can't be read or off Windows."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, PERSONALIZE_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, TASKBAR_LIGHT_VALUE)
        return bool(value)
    except (OSError, TypeError, ValueError):
        return False


def taskbar_colour(t, light: bool) -> str:
    """The logo's colour on the taskbar and in the tray: the theme's logo colour (its accent,
    or Yule's gold) on a dark taskbar, its darker ink on a light one (both at least 3:1 there,
    tests/test_app_icon.py)."""
    return t.logo_ink if light else (t.logo or t.accent)


def app_user_model_id() -> str:
    """APP_NAME without spaces or punctuation. Windows may show it where it names the app
    (it isn't registered anywhere), so it is the plain name."""
    return re.sub(r"[^A-Za-z0-9.]", "", APP_NAME)


ICO_FILE = ASSETS / f"{app_user_model_id().lower()}.ico"
"""For a later .exe (PyInstaller's --icon), named after the app; written by
tools/logo/make_ico.py."""


def set_app_user_model_id() -> bool:
    """Give this process our own AppUserModelID (before any window is shown), so the taskbar
    button shows our window icon, not Python's. Changes nothing outside this process."""
    if sys.platform != "win32":
        return False
    import ctypes
    try:
        fn = ctypes.WinDLL("shell32").SetCurrentProcessExplicitAppUserModelID
    except (OSError, AttributeError):
        return False
    fn.argtypes = (ctypes.c_wchar_p,)
    fn.restype = ctypes.c_long   # HRESULT
    return fn(app_user_model_id()) == 0


# ---- the .ico for a later .exe --------------------------------------------------------------

def _png(img: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


def _dib(img: QImage) -> bytes:
    """A 32-bit icon bitmap: header (height doubled for the mask), BGRA rows bottom-up, then
    the 1-bit AND mask (set where the pixel is fully transparent), rows padded to 4 bytes."""
    n = img.width()
    img = img.convertToFormat(QImage.Format.Format_ARGB32)   # BGRA in memory, not premultiplied
    rows = [bytes(img.constScanLine(y))[:n * 4] for y in range(n)]
    mask_stride = ((n + 31) // 32) * 4
    mask = bytearray()
    for y in reversed(range(n)):
        row = bytearray(mask_stride)
        for x in range(n):
            if rows[y][x * 4 + 3] == 0:
                row[x // 8] |= 0x80 >> (x % 8)
        mask += row
    pixels = b"".join(reversed(rows))
    header = struct.pack("<IiiHHIIiiII", 40, n, 2 * n, 1, 32, 0, len(pixels) + len(mask),
                         0, 0, 0, 0)
    return header + pixels + bytes(mask)


def ico_bytes(colour: str = ICO_COLOUR, sizes=ICO_SIZES) -> bytes:
    """A Windows .ico with the logo at every size: bitmaps below 256 px (read everywhere),
    PNG at 256 px (as Windows' own icons do)."""
    images = [(n, _png(icon_image(n, colour)) if n >= 256 else _dib(icon_image(n, colour)))
              for n in sizes]
    out = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    for n, data in images:
        out += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(data for _n, data in images)


def write_ico(path: Path | None = None, colour: str = ICO_COLOUR) -> Path:
    path = path or ICO_FILE
    path.write_bytes(ico_bytes(colour))
    return path
