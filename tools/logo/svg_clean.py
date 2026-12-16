"""Clean SVG paths for the final logo: real curves instead of the short line segments that Qt's
boolean operations leave.

- The boolean operations (gem minus bird) are done at 50x scale, so the flattened outline is
  dense and accurate; each subpath is then split at its real corners (gem points, beak tip,
  armpits, wing exits) and every run between corners becomes a line (if straight) or cubic
  Beziers fitted to it (Schneider's algorithm, max error 0.02 units of the 120 box).
- The eye is built analytically: circular arcs as cubic Beziers plus the straight brow chord.

    .venv\\Scripts\\python tools\\logo\\svg_clean.py      (writes the SVGs, compares at 1024 px)
"""
import math

from geom import ASSETS, SHEETS, CUT, P, U, QColor, QImage, QPainter, QRectF, QTransform, Qt, draw, mirror, poly
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QPainterPath
from PySide6.QtSvg import QSvgRenderer

import final
import logos_b

SCALE = 50.0
TOL = 0.02          # max fitting error, in units of the drawing box
CORNER_DEG = 30.0   # a turn sharper than this between two flattened segments is a real corner


# ---- dense boolean result ------------------------------------------------------------------
def up(path, s=SCALE):
    return QTransform().scale(s, s).map(path)


def dense_full_logo_without_eye():
    gem = up(logos_b.GEM)
    half = up(logos_b.wing_gap(**logos_b.WING_V9))
    bird = U(half, mirror(half, 60 * SCALE), up(P(final.HEAD_V8)))
    return CUT(gem, bird)


def dense_small_head_without_eye(n=24):
    f = n / 24
    return CUT(up(final.gem(n)), up(QTransform().scale(f, f).map(P(final.HEAD24))))


def subpaths(path, s=SCALE):
    """Polylines of a (flattened) path, in drawing units, duplicates removed."""
    out, cur = [], []
    for i in range(path.elementCount()):
        e = path.elementAt(i)
        pt = (e.x / s, e.y / s)
        if e.type == QPainterPath.ElementType.MoveToElement:
            if cur:
                out.append(cur)
            cur = [pt]
        else:
            if e.type != QPainterPath.ElementType.LineToElement:
                raise ValueError("expected a flattened path")
            if math.dist(pt, cur[-1]) > 1e-4:
                cur.append(pt)
    if cur:
        out.append(cur)
    for c in out:
        if math.dist(c[0], c[-1]) < 1e-4:
            c.pop()
    return out


# ---- Bezier fitting (Schneider, Graphics Gems 1990) ---------------------------------------
def _sub(a, b): return (a[0] - b[0], a[1] - b[1])
def _add(a, b): return (a[0] + b[0], a[1] + b[1])
def _mul(a, k): return (a[0] * k, a[1] * k)
def _dot(a, b): return a[0] * b[0] + a[1] * b[1]


def _norm(a):
    n = math.hypot(*a)
    return (a[0] / n, a[1] / n) if n else (0.0, 0.0)


def _bez(b, t):
    mt = 1 - t
    return (mt ** 3 * b[0][0] + 3 * mt * mt * t * b[1][0] + 3 * mt * t * t * b[2][0] + t ** 3 * b[3][0],
            mt ** 3 * b[0][1] + 3 * mt * mt * t * b[1][1] + 3 * mt * t * t * b[2][1] + t ** 3 * b[3][1])


def _bez_d(b, t):
    mt = 1 - t
    return (3 * mt * mt * (b[1][0] - b[0][0]) + 6 * mt * t * (b[2][0] - b[1][0]) + 3 * t * t * (b[3][0] - b[2][0]),
            3 * mt * mt * (b[1][1] - b[0][1]) + 6 * mt * t * (b[2][1] - b[1][1]) + 3 * t * t * (b[3][1] - b[2][1]))


def _bez_dd(b, t):
    mt = 1 - t
    return (6 * mt * (b[2][0] - 2 * b[1][0] + b[0][0]) + 6 * t * (b[3][0] - 2 * b[2][0] + b[1][0]),
            6 * mt * (b[2][1] - 2 * b[1][1] + b[0][1]) + 6 * t * (b[3][1] - 2 * b[2][1] + b[1][1]))


def _chord_params(pts):
    u = [0.0]
    for i in range(1, len(pts)):
        u.append(u[-1] + math.dist(pts[i], pts[i - 1]))
    return [x / u[-1] for x in u]


def _generate(pts, u, t1, t2):
    first, last = pts[0], pts[-1]
    c00 = c01 = c11 = x0 = x1 = 0.0
    for p, t in zip(pts, u):
        mt = 1 - t
        a1, a2 = _mul(t1, 3 * mt * mt * t), _mul(t2, 3 * mt * t * t)
        c00 += _dot(a1, a1); c01 += _dot(a1, a2); c11 += _dot(a2, a2)
        tmp = _sub(p, _add(_mul(first, mt ** 3 + 3 * mt * mt * t), _mul(last, 3 * mt * t * t + t ** 3)))
        x0 += _dot(a1, tmp); x1 += _dot(a2, tmp)
    det = c00 * c11 - c01 * c01
    seg = math.dist(first, last)
    if abs(det) > 1e-12:
        al1, al2 = (x0 * c11 - x1 * c01) / det, (c00 * x1 - c01 * x0) / det
    else:
        al1 = al2 = seg / 3
    if al1 < 1e-6 * seg or al2 < 1e-6 * seg:
        al1 = al2 = seg / 3
    return [first, _add(first, _mul(t1, al1)), _add(last, _mul(t2, al2)), last]


def _max_err(pts, b, u):
    worst, split = 0.0, len(pts) // 2
    for i in range(1, len(pts) - 1):
        d = math.dist(_bez(b, u[i]), pts[i])
        if d > worst:
            worst, split = d, i
    # also check between the samples (the polyline's midpoints)
    return worst, split


def _reparam(pts, b, u):
    out = []
    for p, t in zip(pts, u):
        q, q1, q2 = _sub(_bez(b, t), p), _bez_d(b, t), _bez_dd(b, t)
        den = _dot(q1, q1) + _dot(q, q2)
        out.append(min(max(t - _dot(q, q1) / den, 0.0), 1.0) if den else t)
    return out


def fit(pts, t1, t2, tol):
    if len(pts) == 2:
        d = math.dist(*pts) / 3
        return [[pts[0], _add(pts[0], _mul(t1, d)), _add(pts[1], _mul(t2, d)), pts[1]]]
    u = _chord_params(pts)
    b = _generate(pts, u, t1, t2)
    err, split = _max_err(pts, b, u)
    if err < tol:
        return [b]
    if err < tol * 8:
        for _ in range(30):
            u = _reparam(pts, b, u)
            b = _generate(pts, u, t1, t2)
            err, split = _max_err(pts, b, u)
            if err < tol:
                return [b]
    tc = _norm(_sub(pts[split - 1], pts[split + 1]))
    return fit(pts[:split + 1], t1, tc, tol) + fit(pts[split:], _mul(tc, -1), t2, tol)


def _end_tangent(run, at_start):
    """Tangent at a run's end from the first couple of flattened segments (into the run)."""
    if at_start:
        a, b = run[0], run[min(2, len(run) - 1)]
        return _norm(_sub(b if len(run) > 3 else run[1], a))
    a, b = run[-1], run[max(-3, -len(run))]
    return _norm(_sub(b if len(run) > 3 else run[-2], a))


def clean_subpath(pts, tol=TOL, corner_deg=CORNER_DEG):
    """Closed polyline -> list of segments ('L', p) or ('C', c1, c2, p), starting at a corner."""
    n = len(pts)
    def turn(i):
        a, b, c = pts[i - 1], pts[i], pts[(i + 1) % n]
        d1, d2 = _norm(_sub(b, a)), _norm(_sub(c, b))
        return math.degrees(math.acos(max(-1.0, min(1.0, _dot(d1, d2)))))
    corners = [i for i in range(n) if turn(i) > corner_deg]
    # a long straight segment ends at real corners too (gem edges meeting curves)
    for i in range(n):
        if math.dist(pts[i], pts[(i + 1) % n]) > 4.0 * (1 if tol >= TOL else 1):
            corners += [i, (i + 1) % n]
    for i in range(n):
        j = (i + 1) % n
        if math.dist(pts[i], pts[j]) > 0.8 * (1 if tol < TOL else 5):
            corners += [i, j]
    corners = sorted(set(corners))
    if not corners:
        corners = [0]
    start = corners[0]
    order = pts[start:] + pts[:start]
    cidx = sorted((c - start) % n for c in corners) + [n]
    order.append(order[0])
    segs, first = [], order[0]
    for a, b in zip(cidx, cidx[1:]):
        run = order[a:b + 1]
        chord = _norm(_sub(run[-1], run[0]))
        straight = all(abs((p[0] - run[0][0]) * chord[1] - (p[1] - run[0][1]) * chord[0]) < tol * 0.5
                       for p in run)
        if straight or len(run) == 2:
            segs.append(("L", run[-1]))
        else:
            for bz in fit(run, _end_tangent(run, True), _end_tangent(run, False), tol):
                segs.append(("C", bz[1], bz[2], bz[3]))
    return first, segs


# ---- the eye: circle arcs as Beziers plus the brow chord ----------------------------------
def brow_line(cx, cy, r, back, front):
    """The same line final.brow_eye cuts with (two points on it)."""
    s = (front - back) / (2 * r)
    return (cx - r - 1, cy - r + back - s), (cx + r + 1, cy - r + front + s)


def eye_subpath(cx, cy, r, back, front):
    (x1, y1), (x2, y2) = brow_line(cx, cy, r, back, front)
    dx, dy = x2 - x1, y2 - y1
    fx, fy = x1 - cx, y1 - cy
    a, b, c = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - r * r
    disc = math.sqrt(b * b - 4 * a * c)
    ta, tb = (-b - disc) / (2 * a), (-b + disc) / (2 * a)
    A = (x1 + dx * ta, y1 + dy * ta)          # back (left) end of the chord
    B = (x1 + dx * tb, y1 + dy * tb)          # front (right) end
    th_b = math.atan2(B[1] - cy, B[0] - cx)
    th_a = math.atan2(A[1] - cy, A[0] - cx)
    while th_a < th_b:
        th_a += 2 * math.pi                   # from B clockwise on screen (through the bottom) to A
    span = th_a - th_b
    k = max(1, math.ceil(span / (math.pi / 2)))
    step = span / k
    h = 4 / 3 * math.tan(step / 4) * r
    segs = []
    for i in range(k):
        t0, t1 = th_b + i * step, th_b + (i + 1) * step
        p0 = (cx + r * math.cos(t0), cy + r * math.sin(t0))
        p1 = (cx + r * math.cos(t1), cy + r * math.sin(t1))
        c1 = (p0[0] - h * math.sin(t0), p0[1] + h * math.cos(t0))
        c2 = (p1[0] + h * math.sin(t1), p1[1] - h * math.cos(t1))
        segs.append(("C", c1, c2, p1))
    segs.append(("L", B))                     # the brow chord, back to the start
    return B, segs


# ---- assemble --------------------------------------------------------------------------------
DECIMALS = {"v": 2}


def fmt(v):
    s = f"{v:.{DECIMALS['v']}f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


def to_d(subs):
    out = []
    for first, segs in subs:
        out.append(f"M{fmt(first[0])} {fmt(first[1])}")
        for s in segs:
            if s[0] == "L":
                out.append(f"L{fmt(s[1][0])} {fmt(s[1][1])}")
            else:
                out.append("C" + " ".join(f"{fmt(p[0])} {fmt(p[1])}" for p in s[1:]))
        out.append("Z")
    return "".join(out)


def to_path(subs):
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for first, segs in subs:
        path.moveTo(*first)
        for s in segs:
            if s[0] == "L":
                path.lineTo(*s[1])
            else:
                path.cubicTo(*s[1], *s[2], *s[3])
        path.closeSubpath()
    return path


def clean_logo():
    subs = [clean_subpath(p) for p in subpaths(dense_full_logo_without_eye())]
    cx, cy, r = final.EYE
    subs.append(eye_subpath(cx, cy, r, 0.25, 1.5))
    return subs


def clean_small_head(n=24):
    f = n / 24
    subs = [clean_subpath(p, tol=TOL * n / 120) for p in subpaths(dense_small_head_without_eye(n))]
    if n >= 20:
        cx, cy, r = final.EYE24
        subs.append(eye_subpath(cx * f, cy * f, r * f + (0.15 if n == 20 else 0), 0.2 * f, 0.9 * f))
    return subs


def svg(d, box, colour="#d6b275"):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {box:g} {box:g}">'
            f'<path fill="{colour}" fill-rule="evenodd" d="{d}"/></svg>\n')


def render_svg(doc, size):
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(doc.encode())).render(p, QRectF(0, 0, size, size))
    p.end()
    return img


def render_truth(path, box, size, eye=None):
    """The reference: the dense boolean result (and the exact eye shape) at `size`."""
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / (box * SCALE), size / (box * SCALE))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#d6b275"))
    full = path
    if eye is not None:          # (cx, cy, r, back, front), built at the dense scale
        cx, cy, r, back, front = eye
        full = U(path, final.brow_eye(cx * SCALE, cy * SCALE, r * SCALE, back * SCALE, front * SCALE))
    p.drawPath(full)
    p.end()
    return img


def diff(a, b, thr=128):
    n, worst = 0, 0
    for y in range(a.height()):
        for x in range(a.width()):
            d = abs(a.pixelColor(x, y).alpha() - b.pixelColor(x, y).alpha())
            worst = max(worst, d)
            n += d > thr
    return n, worst


def main():
    old = {name: (ASSETS / name).read_text(encoding="utf-8") for name in ("logo.svg", "logo-small-head.svg")}
    results = {}
    subs = clean_logo()
    results["logo.svg"] = (svg(to_d(subs), 120), dense_full_logo_without_eye(), 120,
                           (*final.EYE, 0.25, 1.5))
    subs_h = clean_small_head(24)
    DECIMALS["v"] = 3
    results["logo-small-head.svg"] = (svg(to_d(subs_h), 24), dense_small_head_without_eye(24), 24,
                                      (*final.EYE24, 0.2, 0.9))
    for name, (doc, dense, box, eye) in results.items():
        new_img = render_svg(doc, 1024)
        truth = render_truth(dense, box, 1024, eye)
        n, worst = diff(new_img, truth)
        dimg = QImage(1024, 1024, QImage.Format.Format_ARGB32_Premultiplied)
        dimg.fill(QColor("#12100e"))
        for y in range(1024):
            for x in range(1024):
                a, b = new_img.pixelColor(x, y).alpha(), truth.pixelColor(x, y).alpha()
                if abs(a - b) > 64:
                    dimg.setPixelColor(x, y, QColor("#ff3030"))
                elif a > 128:
                    dimg.setPixelColor(x, y, QColor("#4a4030"))
        (SHEETS / "iterations").mkdir(parents=True, exist_ok=True)
        dimg.save(str(SHEETS / "iterations" / f"diff_{name.replace('.svg', '')}.png"))
        d_old = old[name].split(' d="')[1].split('"')[0]
        d_new = doc.split(' d="')[1].split('"')[0]
        print(f"{name}: segments before L{d_old.count('L')} C{d_old.count('C')}, "
              f"after L{d_new.count('L')} C{d_new.count('C')}; at 1024 px vs the exact shape: "
              f"{n} pixels differ by more than half, largest alpha difference {worst}")
        (ASSETS / name).write_text(doc, encoding="utf-8")
    return results


if __name__ == "__main__":
    main()
