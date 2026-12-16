"""The logo, round 3: direction B. A solid gem split by a hovering kestrel cut out of it:
the wings run out to the gem's edges and the gaps form a W; a large kestrel head in profile,
looking right, sits in the top facet. Gold parts inside the cut (eye, streak, feather cuts)
are islands or extensions of the facets.

Each version returns {size key: (path, box)}: "L" (from 48 px), "32", "24", "16".
Earlier versions are kept to show the development."""
import math

from geom import CUT, P, U, circle, poly, sym

GEM = poly((60, 2), (112, 44), (60, 118), (8, 44))          # B's gem outline (LOZ3)


def _unit(dx, dy):
    n = math.hypot(dx, dy)
    return dx / n, dy / n


def feather_cuts(v, o, specs, inward_sign=1):
    """Gold wedges from a wing's outer edge (the line v -> o, from the valley to the exit),
    running along the wing towards its tip. specs: (distance from v, length, depth, width)."""
    ex, ey = _unit(o[0] - v[0], o[1] - v[1])
    nx, ny = ey * inward_sign, -ex * inward_sign        # into the wing band
    cuts = []
    for s, length, depth, width in specs:
        b0 = (v[0] + ex * s - nx * 3, v[1] + ey * s - ny * 3)            # start just outside
        b1 = (v[0] + ex * (s + width) - nx * 3, v[1] + ey * (s + width) - ny * 3)
        tip = (v[0] + ex * (s + length) + nx * depth, v[1] + ey * (s + length) + ny * depth)
        mid = (v[0] + ex * (s + length * 0.55) + nx * depth * 0.75,
               v[1] + ey * (s + length * 0.55) + ny * depth * 0.75)
        cuts.append(P(f"M{b0[0]:.2f} {b0[1]:.2f}Q{mid[0]:.2f} {mid[1]:.2f} {tip[0]:.2f} {tip[1]:.2f}"
                      f"L{b1[0]:.2f} {b1[1]:.2f}Z"))
    return cuts


# ---- v1 ----------------------------------------------------------------------------------
V1_WING = dict(I_out=(16, 22), A=(40, 62), V=(50, 88), O_out=(4, 28))


def w_half(I_out, A, V, O_out, notch=76):
    """Left half of the W gap: wing band from beyond the upper edge down to the valley,
    the body to the centre line."""
    return poly(I_out, A, (60, A[1]), (60, notch), V, O_out)


HEAD_V1 = ("M44 60C41 50 40 40 43 32C46 23 54 18 62 18C71 18 78 24 81 30"
           "C83 33 85 37 84 42C83.5 44 82 46 80 47C80.5 44 79 42 76 42"
           "C74 42 72 44 71 47C70 51 70 55 72 60Z")
EYE_V1 = (69, 28, 3.4)
STREAK_V1 = "M67.5 34C69 36 69.4 40 68 45C66.8 41 66.4 37 67.5 34Z"


def _small16_v1():
    gem = poly((8, 0), (15, 6), (8, 16), (1, 6))
    half = poly((2.8, 2.2), (5.4, 8.2), (8, 8.2), (8, 10.4), (5.6, 12.8), (0.4, 3.6))
    head = P("M6.2 8.4L6.2 5.6C6.2 4.2 7.2 3.2 8.6 3.2C9.8 3.2 10.6 4 10.9 5"
             "L11.2 6.4L10.2 6.2L9.8 8.4Z")
    return CUT(gem, sym(half, 8), head)


def _small24_v1():
    gem = poly((12, 0), (22.5, 9), (12, 24), (1.5, 9))
    half = poly((4, 3.4), (8, 12.2), (12, 12.2), (12, 15.4), (9.6, 18.8), (0.6, 5.4))
    head = P("M8.8 12.6C8.4 10.6 8.4 8.6 9.2 7.2C10 5.6 11.4 4.8 12.8 4.8C14.6 4.8 15.8 6 16.4 7.4"
             "L17.2 9.6L15.8 9.6C15.2 10.4 15 11.4 15.2 12.6Z")
    return CUT(gem, sym(half, 12), head)


def b1_v1():
    bird = U(sym(w_half(**V1_WING), 60), P(HEAD_V1))
    big = U(CUT(GEM, bird), circle(*EYE_V1))
    return {"L": (big, 120), "32": (big, 120), "24": (_small24_v1(), 24),
            "16": (_small16_v1(), 16)}


def _cuts_v1(specs):
    left = feather_cuts(V1_WING["V"], V1_WING["O_out"], specs, inward_sign=-1)
    from geom import mirror
    return [c for c in left] + [mirror(c, 60) for c in left]


def b2_v1():
    bird = U(sym(w_half(**V1_WING), 60), P(HEAD_V1))
    base = CUT(GEM, bird)
    cuts = _cuts_v1([(18, 10, 6, 4), (32, 14, 7, 4), (46, 18, 7, 4)])
    big = U(base, circle(*EYE_V1), P(STREAK_V1), *[c.intersected(GEM) for c in cuts])
    mid = U(base, circle(*EYE_V1), *[c.intersected(GEM) for c in
                                      _cuts_v1([(30, 14, 7, 4.5)])])
    return {"L": (big, 120), "32": (mid, 120), "24": (_small24_v1(), 24),
            "16": (_small16_v1(), 16)}


def b3_v1():
    # own take: two long feather cuts per wing, the streak as part of the eye's mark
    bird = U(sym(w_half(**V1_WING), 60), P(HEAD_V1))
    base = CUT(GEM, bird)
    cuts = _cuts_v1([(24, 16, 7, 5), (42, 22, 8, 5)])
    mark = U(circle(*EYE_V1), P("M66.4 30C68 33 69 38 67.6 44C66 39 65.2 34 66.4 30Z"))
    big = U(base, mark, *[c.intersected(GEM) for c in cuts])
    return {"L": (big, 120), "32": (U(base, circle(*EYE_V1)), 120),
            "24": (_small24_v1(), 24), "16": (_small16_v1(), 16)}


# ---- v2 ----------------------------------------------------------------------------------
from geom import mirror  # noqa: E402

# a rounder skull, wider than tall; the crown curves on into a short, strongly hooked beak
HEAD_V2 = ("M46 64C45 58 44 53 43 49C41 45 40.5 42 40.5 39C40.5 27 49 19 59 19"
           "C67 19 73 23 76 29C79 33 80.5 37 80 41C79.6 44 78.4 46.4 76.6 48"
           "C76.8 45.6 76 43.6 74 42.8C72.2 42.2 70.6 43 69.8 44.6"
           "C68.6 47.4 68.4 52 69.4 57C70 60 71 62 72 64Z")
EYE_V2 = (68.5, 31, 3.4)


def wing_gap(I_out, I_ctl, A, V, O_ctl, O_out, notch=76, neck=64):
    """Left half of the W gap with curved wing edges: inner edge I_out -> A (control I_ctl),
    shoulders across to the centre, the body down to the notch and valley, outer edge
    V -> O_out (control O_ctl)."""
    return P(f"M{I_out[0]} {I_out[1]}Q{I_ctl[0]} {I_ctl[1]} {A[0]} {A[1]}"
             f"C{A[0] + 4} {A[1] + 2} {56} {neck} {60} {neck}L60 {notch}"
             f"L{V[0]} {V[1]}Q{O_ctl[0]} {O_ctl[1]} {O_out[0]} {O_out[1]}Z")


WING_V2 = dict(I_out=(20, 17), I_ctl=(34, 44), A=(44, 64), V=(50, 89), O_ctl=(30, 64),
               O_out=(6, 34))


def gem_cut(wing, head, extra_dark=(), gold=()):
    half = wing_gap(**wing)
    bird = U(sym(half, 60), P(head), *extra_dark)
    out = CUT(GEM, bird)
    if gold:
        out = U(out, *[g.intersected(GEM) for g in gold])
    return out


def shingles(wing, specs):
    """Feather cuts along the wing's inner edge (cap side): gold notches deepest at their
    shoulder end, running out to a point towards the wing tip, so each dark feather ends in
    a point that follows the wing's curve. specs: (t of the feather tip on the edge, length
    along the edge in t, depth)."""
    I, C, A = wing["I_out"], wing["I_ctl"], wing["A"]

    def at(t):          # quadratic from A (t=0) to I_out (t=1)
        x = (1 - t) ** 2 * A[0] + 2 * (1 - t) * t * C[0] + t * t * I[0]
        y = (1 - t) ** 2 * A[1] + 2 * (1 - t) * t * C[1] + t * t * I[1]
        return x, y

    def normal(t):      # pointing into the wing band (to the left/down of A -> I)
        dx = 2 * (1 - t) * (C[0] - A[0]) + 2 * t * (I[0] - C[0])
        dy = 2 * (1 - t) * (C[1] - A[1]) + 2 * t * (I[1] - C[1])
        n = math.hypot(dx, dy)
        return -dy / n * -1, dx / n * -1

    out = []
    for t_tip, length, depth in specs:
        t0 = t_tip - length
        p_tip, p0 = at(t_tip), at(t0)
        n0 = normal(t0)
        nm = normal((t0 + t_tip) / 2)
        pm = at((t0 + t_tip) / 2)
        q0 = (p0[0] + n0[0] * depth, p0[1] + n0[1] * depth)
        qm = (pm[0] + nm[0] * depth * 0.55, pm[1] + nm[1] * depth * 0.55)
        o0 = (p0[0] - n0[0] * 4, p0[1] - n0[1] * 4)
        ot = (p_tip[0] - n0[0] * 4, p_tip[1] - n0[1] * 4)
        left = P(f"M{o0[0]:.2f} {o0[1]:.2f}L{q0[0]:.2f} {q0[1]:.2f}"
                 f"Q{qm[0]:.2f} {qm[1]:.2f} {p_tip[0]:.2f} {p_tip[1]:.2f}L{ot[0]:.2f} {ot[1]:.2f}Z")
        out += [left, mirror(left, 60)]
    return out


# small versions: gem, W and a simple head; gaps at least 15 units (2 px at 16 px)
WING_SMALL = dict(I_out=(22, 12), I_ctl=(33, 42), A=(42, 66), V=(49, 92), O_ctl=(24, 66),
                  O_out=(0, 34))
HEAD_SMALL = ("M45 68L43 50C40 44 40 38 41 33C43 24 50 18 59 18C68 18 75 23 79 31"
              "L84 44L74 44C71 48 71 56 74 68Z")


def b1_v2():
    big = U(gem_cut(WING_V2, HEAD_V2), circle(*EYE_V2))
    small = gem_cut(WING_SMALL, HEAD_SMALL, notch=None) if False else gem_cut(WING_SMALL, HEAD_SMALL)
    return {"L": (big, 120), "32": (big, 120), "24": (small, 120), "16": (small, 120)}


STREAK_V2 = "M66.2 35.6C67.6 37.6 67.8 41 66.4 45.6C65 42.6 64.6 39 66.2 35.6Z"


def b2_v2():
    cuts = shingles(WING_V2, [(0.93, 0.22, 7), (0.66, 0.2, 6.5), (0.42, 0.17, 5.5)])
    big = U(gem_cut(WING_V2, HEAD_V2, gold=cuts), circle(*EYE_V2), P(STREAK_V2))
    cuts32 = shingles(WING_V2, [(0.9, 0.28, 7.5), (0.56, 0.24, 6.5)])
    mid = U(gem_cut(WING_V2, HEAD_V2, gold=cuts32), circle(*EYE_V2))
    small = gem_cut(WING_SMALL, HEAD_SMALL)
    return {"L": (big, 120), "32": (mid, 120), "24": (small, 120), "16": (small, 120)}


def strips(wing, specs):
    """Gold slits splitting the wing band into staggered feathers: each slit runs along the
    band from the cap side and ends in a point; later (outer) feathers are longer."""
    return shingles(wing, specs)


def b3_v2():
    # own take: two long, deep shingle cuts per wing, eye only, a slightly larger head
    cuts = shingles(WING_V2, [(0.95, 0.34, 8.5), (0.58, 0.28, 7.5)])
    big = U(gem_cut(WING_V2, HEAD_V2, gold=cuts), circle(*EYE_V2))
    small = gem_cut(WING_SMALL, HEAD_SMALL)
    return {"L": (big, 120), "32": (big, 120), "24": (small, 120), "16": (small, 120)}


# ---- v3 ----------------------------------------------------------------------------------
# One curve from the crown over the forehead into the beak; short beak at mid-height with a
# strong hook and a shallow notch under it; the neck narrower than the head, sweeping out into
# the shoulders (the path runs on into both wing bands).
HEAD_V3 = ("M36 64C42 62 46.5 57 46.5 51C46.5 48 43.5 46 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C66 20 75 24 79 31C81 35 81 40 78.6 43.5"
           "C78.2 41.6 77.2 40.3 75.4 40L71.6 40.2C70 42 68.6 45 67.9 48.5"
           "C67.2 52 67.8 56.5 70.5 59.5C73 62 78 63.5 84 64L84 70L36 70Z")
EYE_V3 = (67.5, 31.2, 3.5)
STREAK_V3 = "M64.6 37.4C66.2 39.6 66.6 43.4 65.4 48.2C63.8 45.2 63.2 41 64.6 37.4Z"


def _band(wing):
    I, C, A = wing["I_out"], wing["I_ctl"], wing["A"]

    def at(t, d):       # t: 0 at the armpit, 1 at the exit; d: depth into the band
        x = (1 - t) ** 2 * A[0] + 2 * (1 - t) * t * C[0] + t * t * I[0]
        y = (1 - t) ** 2 * A[1] + 2 * (1 - t) * t * C[1] + t * t * I[1]
        dx = 2 * (1 - t) * (C[0] - A[0]) + 2 * t * (I[0] - C[0])
        dy = 2 * (1 - t) * (C[1] - A[1]) + 2 * t * (I[1] - C[1])
        n = math.hypot(dx, dy)
        nx, ny = dy / n, -dx / n          # into the band (outward, away from the cap)
        return x + nx * d, y + ny * d
    return at


def feathers(wing, specs, gap=2.4, steps=14):
    """Slits that free dark feathers along the wing's inner (cap) edge. specs, from the inner
    edge outward: (depth of the slit, t of the feather's tip, t where the slit ends).
    Each gold piece: the area beyond the feather's tip up to the slit's depth, plus the slit
    running down along the wing to a point. Mirrored for the right wing."""
    at = _band(wing)
    out, d_prev = [], -5.0
    for depth, t_tip, t_end in specs:
        pts = []
        # the feather's pointed tip: from (t_tip, d_prev) curving to the slit at t_tip - 0.08
        for i in range(steps + 1):
            u = i / steps
            t = t_tip - 0.08 * u
            d = max(d_prev, 0) + (depth - max(d_prev, 0)) * (u ** 0.6)
            pts.append(at(t, d))
        # the slit down to its point, and back up on its outer side
        for i in range(1, steps + 1):
            u = i / steps
            t = t_tip - 0.08 - (t_tip - 0.08 - t_end) * u
            pts.append(at(t, depth + gap * 0.5 * (1 - u) ** 0.5 * 0 + 0))
        for i in range(steps, -1, -1):
            u = i / steps
            t = t_tip - 0.08 - (t_tip - 0.08 - t_end) * u
            pts.append(at(t, depth + gap * (1 - u) ** 0.7))
        pts.append(at(1.3, depth + gap))
        pts.append(at(1.3, d_prev))
        piece = poly(*pts)
        out += [piece, mirror(piece, 60)]
        d_prev = depth + gap
    return out


def _small16_v3():
    gem = poly((8, 0), (15.5, 6.2), (8, 16), (0.5, 6.2))
    w = stroke_poly([(-1.5, 4.4), (5.2, 12.4), (8, 9.6), (10.8, 12.4), (17.5, 4.4)], 2.7)
    head = P("M6.3 10L6.2 7.2C5.6 6.4 5.4 5.4 5.8 4.4C6.3 3.3 7.2 2.7 8.3 2.7C9.5 2.7 10.4 3.4 10.8 4.5"
             "L11.3 6.4L10 6.1L9.8 10Z")
    return CUT(gem, w, head)


def _small24_v3():
    gem = poly((12, 0), (23, 9), (12, 24), (1, 9))
    w = stroke_poly([(-2, 6.4), (8, 18.6), (12, 14.4), (16, 18.6), (26, 6.4)], 3)
    head = P("M9.4 15L9.2 11C8.4 9.8 8 8.4 8.6 6.9C9.3 5.2 10.7 4.2 12.4 4.2C14.2 4.2 15.6 5.1 16.2 6.6"
             "C16.8 8 16.6 9.4 15.8 10.4L15 9.6L14.4 10L14.4 15Z")
    return CUT(gem, w, head)


def stroke_poly(points, width):
    from logos_gem import stroke
    return stroke(points, width)


WING_V3 = dict(I_out=(20, 17), I_ctl=(34, 44), A=(44, 64), V=(50, 89), O_ctl=(29, 64),
               O_out=(4, 34))


def b1_v3():
    big = U(gem_cut(WING_V3, HEAD_V3), circle(*EYE_V3))
    return {"L": (big, 120), "32": (big, 120), "24": (_small24_v3(), 24),
            "16": (_small16_v3(), 16)}


def b2_v3():
    cuts = feathers(WING_V3, [(4.2, 0.62, 0.36), (9.6, 0.82, 0.5)])
    big = U(gem_cut(WING_V3, HEAD_V3, gold=cuts), circle(*EYE_V3), P(STREAK_V3))
    mid = U(gem_cut(WING_V3, HEAD_V3, gold=feathers(WING_V3, [(5.5, 0.7, 0.4)], gap=3)),
            circle(*EYE_V3))
    return {"L": (big, 120), "32": (mid, 120), "24": (_small24_v3(), 24),
            "16": (_small16_v3(), 16)}


def b3_v3():
    # own take: one long feather slit per wing at 48+ (bold), eye only
    cuts = feathers(WING_V3, [(5.5, 0.72, 0.34)], gap=3)
    big = U(gem_cut(WING_V3, HEAD_V3, gold=cuts), circle(*EYE_V3))
    return {"L": (big, 120), "32": (big, 120), "24": (_small24_v3(), 24),
            "16": (_small16_v3(), 16)}


# ---- v4 ----------------------------------------------------------------------------------
# Shorter, kestrel-sized beak (it projects 6 units, not 9), a larger eye set forward, the crown
# still one curve into the beak.
HEAD_V4 = ("M36 64C42 62 46.5 57 46.5 51C46.5 48 43.5 46 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C65.5 20 72.5 23.6 76 29.4C78.2 33 78.4 37.4 76.4 41"
           "C76 39.6 75 38.6 73.6 38.4L70.6 38.6C69.4 41 68.4 44.6 67.9 48.5"
           "C67.2 52 67.8 56.5 70.5 59.5C73 62 78 63.5 84 64L84 70L36 70Z")
EYE_V4 = (66.6, 30.4, 4.1)
STREAK_V4 = "M64 37.2C65.8 39.8 66.2 44 64.8 49.4C63 46 62.4 41.4 64 37.2Z"
# 24 px: no eye; the beak a plain hooked point
HEAD_24 = ("M36 64C42 62 46.5 57 46.5 51C46.5 48 43.5 46 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C65.5 20 72.5 23.6 76 29.4C78.4 33.4 78.6 38 76.6 43"
           "L72 38.8L70.4 39C69.2 41.4 68.4 44.6 67.9 48.5"
           "C67.2 52 67.8 56.5 70.5 59.5C73 62 78 63.5 84 64L84 70L36 70Z")


def _small16_v4():
    """16 px on its own grid: the W a 2.4-3 px band that takes the side corners, the head
    on broad shoulders with its beak to the right."""
    gem = poly((8, 0), (15.5, 6.2), (8, 16), (0.5, 6.2))
    half = poly((0.6, 3.2), (5.2, 8.4), (8, 8.4), (8, 10.4), (5.6, 12.4), (-0.6, 6.4))
    head = P("M6.2 8.6L6.2 6.6C5.6 5.9 5.4 4.9 5.8 4.1C6.3 3.1 7.2 2.5 8.3 2.5"
             "C9.6 2.5 10.6 3.2 11 4.3L11.5 5.9L10.2 5.5L9.9 6.4L10 8.6Z")
    return CUT(gem, sym(half, 8), head)


def b1_v4():
    big = U(gem_cut(WING_V3, HEAD_V4), circle(*EYE_V4))
    return {"L": (big, 120), "32": (big, 120), "24": (gem_cut(WING_V3, HEAD_24), 120),
            "16": (_small16_v4(), 16)}


def b2_v4():
    cuts = feathers(WING_V3, [(5.0, 0.6, 0.3), (11.0, 0.8, 0.44)], gap=3.4)
    big = U(gem_cut(WING_V3, HEAD_V4, gold=cuts), circle(*EYE_V4), P(STREAK_V4))
    mid = U(gem_cut(WING_V3, HEAD_V4, gold=feathers(WING_V3, [(6.0, 0.7, 0.36)], gap=4)),
            circle(*EYE_V4))
    return {"L": (big, 120), "32": (mid, 120), "24": (gem_cut(WING_V3, HEAD_24), 120),
            "16": (_small16_v4(), 16)}


def b3_v4():
    cuts = feathers(WING_V3, [(6.0, 0.72, 0.3)], gap=4)
    big = U(gem_cut(WING_V3, HEAD_V4, gold=cuts), circle(*EYE_V4))
    return {"L": (big, 120), "32": (big, 120), "24": (gem_cut(WING_V3, HEAD_24), 120),
            "16": (_small16_v4(), 16)}


# ---- v5 ----------------------------------------------------------------------------------
# The neck runs straight into the armpits: the gold beside it ends in clean points.
HEAD_V5 = ("M36 66L44 64C45.2 57 44.2 49 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C65.5 20 72.5 23.6 76 29.4C78.2 33 78.4 37.4 76.4 41"
           "C76 39.6 75 38.6 73.6 38.4L70.6 38.6C69 42.4 69.4 52 76 64L84 66L84 70L36 70Z")
CHEEK_V5 = "M58.6 36.2C61 39 61.8 44.6 60.6 50.4C58.6 51.4 56.2 49.8 55.8 46.4C55.4 42.4 56.6 38.6 58.6 36.2Z"
HEAD_24_V5 = ("M36 66L44 64C45.2 57 44.2 49 42 42.5C40.5 39 40.5 35 41.5 31.5"
              "C44 24 50.5 20 57.5 20C65.5 20 72.5 23.6 76 29.4C78.4 33.4 78.6 38 76.6 43"
              "L72 38.8L70.6 39C69 42.4 69.4 52 76 64L84 66L84 70L36 70Z")

# 16 px drawn pixel by pixel: # gold, + half (edge smoothing), . dark
MAP16 = [
    ".......++.......",
    "......+##+......",
    ".....+####+.....",
    "....+##..##+....",
    "...+##.....#+...",
    "....##.....#....",
    ".+..##...###..+.",
    ".#+..........+#.",
    "..#..........#..",
    "..#+........+#..",
    "...#...++...#...",
    "....#..##..#....",
    "....#.+##+.#....",
    ".....######.....",
    "......####......",
    ".......++.......",
]


def feather_fan(wing, specs, tip_t=None, tip_depth=None):
    """Feather cuts that widen towards the wing tip: gold wedges starting in a point at
    t_start (depth d0) and opening to width w at the exit (centre depth d1), so the dark
    feathers between them taper to points and fan out a little. Optionally the innermost
    feather ends inside the gem at tip_t (gold beyond it, up to tip_depth)."""
    at = _band(wing)
    out = []
    for t_start, d0, d1, w in specs:
        n = 16
        upper = [at(t_start + (1.3 - t_start) * i / n,
                    d0 + (d1 - d0) * i / n - w / 2 * (i / n) ** 0.8) for i in range(n + 1)]
        lower = [at(t_start + (1.3 - t_start) * i / n,
                    d0 + (d1 - d0) * i / n + w / 2 * (i / n) ** 0.8) for i in range(n, 0, -1)]
        piece = poly(*(upper + lower))
        out += [piece, mirror(piece, 60)]
    if tip_t is not None:
        n = 12
        edge = [at(tip_t + 0.14 * (i / n), tip_depth * (i / n) ** 0.55) for i in range(n + 1)]
        piece = poly(at(tip_t, -6), *edge, at(1.3, tip_depth), at(1.3, -6))
        out += [piece, mirror(piece, 60)]
    return out


def _v5(head, extra_gold=(), cuts=()):
    return U(gem_cut(WING_V3, head, gold=list(cuts)), *extra_gold)


def b1_v5():
    big = _v5(HEAD_V5, [circle(*EYE_V4)])
    return {"L": (big, 120), "32": (big, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16, "map")}


def b2_v5():
    cuts = feather_fan(WING_V3, [(0.5, 4.6, 6.4, 3.6), (0.62, 9.4, 12.6, 3.2)],
                       tip_t=0.74, tip_depth=4.6)
    big = _v5(HEAD_V5, [circle(*EYE_V4), P(CHEEK_V5)], cuts)
    mid = _v5(HEAD_V5, [circle(*EYE_V4)], feather_fan(WING_V3, [(0.5, 6.4, 8, 4.4)]))
    return {"L": (big, 120), "32": (mid, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16, "map")}


def b3_v5():
    # own take: one bold fanned cut per wing and the inner feather ending in a point; eye only
    cuts = feather_fan(WING_V3, [(0.46, 6.2, 8.4, 4.6)], tip_t=0.7, tip_depth=6.2)
    big = _v5(HEAD_V5, [circle(*EYE_V4)], cuts)
    mid = _v5(HEAD_V5, [circle(*EYE_V4)], feather_fan(WING_V3, [(0.46, 6.4, 8.4, 4.6)]))
    return {"L": (big, 120), "32": (mid, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16, "map")}


# ---- v6 ----------------------------------------------------------------------------------
# A deeper hook; the rest as v5.
HEAD_V6 = ("M36 66L44 64C45.2 57 44.2 49 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C65.5 20 72.5 23.6 76 29.4C78.4 33.4 78.8 38.6 76.4 43.4"
           "C75.9 41.4 75 40 73.4 39.6L70.6 39.6C69 43 69.4 52 76 64L84 66L84 70L36 70Z")
STREAK_V6 = ("M63.3 33.6C64.4 34.6 65.6 34.9 66.8 34.8C66.6 39.4 65.6 44 63.6 48.6"
             "C62.6 44.2 62.6 38.6 63.3 33.6Z")

MAP16_V6 = [
    ".......++.......",
    "......+##+......",
    ".....+####+.....",
    "....+#...##+....",
    "...+##.....#+...",
    "....##....+#....",
    ".+..##...###..+.",
    ".#+..........+#.",
    "..#..........#..",
    "..#+........+#..",
    "...#...++...#...",
    "....#..##..#....",
    "....#.+##+.#....",
    ".....######.....",
    "......####......",
    ".......++.......",
]

# mid-wing base line of the feathers (left wing): Pi on the inner edge, Po on the outer edge
PI, PO = (37.2, 45.4), (19.6, 55.4)


def _leaf(b0, b1, tip, bow):
    """A dark feather from its base b0..b1 to a pointed tip; both sides bow the same way,
    so the feather curves with the wing."""
    tx, ty = tip[0] - (b0[0] + b1[0]) / 2, tip[1] - (b0[1] + b1[1]) / 2
    n = math.hypot(tx, ty)
    px, py = -ty / n * bow, tx / n * bow
    c0 = ((b0[0] + tip[0]) / 2 + px, (b0[1] + tip[1]) / 2 + py)
    c1 = ((b1[0] + tip[0]) / 2 + px, (b1[1] + tip[1]) / 2 + py)
    return P(f"M{b0[0]:.2f} {b0[1]:.2f}Q{c0[0]:.2f} {c0[1]:.2f} {tip[0]:.2f} {tip[1]:.2f}"
             f"Q{c1[0]:.2f} {c1[1]:.2f} {b1[0]:.2f} {b1[1]:.2f}Z")


def _base(t):
    return (PI[0] + (PO[0] - PI[0]) * t, PI[1] + (PO[1] - PI[1]) * t)


def wing_feathers(blades):
    """Gold to add back: the wing band beyond the base line, minus the dark feathers.
    blades: (base t0, base t1, tip, bow), t along PI -> PO."""
    beyond = poly((PI[0] + 2.4, PI[1] - 1.4), (PO[0] - 8, PO[1] + 4.6), (-10, 40), (2, -6),
                  (38.5, -6), (38.5, 40))
    leaves = [_leaf(_base(a), _base(b), tip, bow) for a, b, tip, bow in blades]
    left = CUT(beyond, *leaves).intersected(GEM)
    return [left, mirror(left, 60)]


FEATHERS_3 = [(0.0, 0.3, (31.6, 33.2), 1.6),        # inner, shortest
              (0.36, 0.64, (23.2, 34.6), 1.8),      # middle, ends just inside the edge
              (0.7, 1.12, (4, 30), 1.2)]            # outer, runs out through the edge
FEATHERS_2 = [(0.0, 0.42, (28.6, 33.6), 1.8),
              (0.5, 1.12, (4, 30), 1.2)]


def _v6(head, gold=(), feathers=None):
    base = gem_cut(WING_V3, head)
    extra = wing_feathers(feathers) if feathers else []
    return U(base, *extra, *gold)


def b1_v6():
    big = _v6(HEAD_V6, [circle(*EYE_V4)])
    return {"L": (big, 120), "32": (big, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16_V6, "map")}


def b2_v6():
    big = _v6(HEAD_V6, [circle(*EYE_V4), P(STREAK_V6)], FEATHERS_3)
    mid = _v6(HEAD_V6, [circle(*EYE_V4)], FEATHERS_2)
    return {"L": (big, 120), "32": (mid, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16_V6, "map")}


def b3_v6():
    big = _v6(HEAD_V6, [circle(*EYE_V4)], FEATHERS_2)
    return {"L": (big, 120), "32": (big, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16_V6, "map")}


# ---- v7 ----------------------------------------------------------------------------------
# A clearer raptor beak: the culmen runs on from the crown and the hook drops well below the gape.
HEAD_V7 = ("M36 66L44 64C45.2 57 44.2 49 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C65 20 71.5 22.8 75.5 27.6C78.6 31.2 80.8 35.4 80.6 39.6"
           "C80.4 42.4 79.2 44.6 77.4 46.4C77.2 44.2 76.2 42.8 74.4 42.4L71 42.4"
           "C69.4 45.6 69.6 53 76 64L84 66L84 70L36 70Z")
EYE_V7 = (67.4, 30.4, 4.0)
STREAK_V7 = ("M63.6 33.8C64.6 34.7 65.8 35 67 34.9C66.8 39.6 65.8 44.4 63.8 49"
             "C62.8 44.4 62.8 38.8 63.6 33.8Z")


def stern_eye(cx, cy, r):
    """The eye dot cut flat along a brow line that slopes down towards the beak."""
    return circle(cx, cy, r).intersected(poly((cx - 12, cy - r + 1.0), (cx + 8, cy - r + 4.2),
                                              (cx + 8, cy + 9), (cx - 12, cy + 9)))


def fan_cuts(specs):
    """Narrow gold wedges inside the wing band: each starts in a point low on the wing
    (t_start) and opens to width w at the gem's edge (t = 0.76), so the wing's end splits into
    tapered feathers that fan slightly. Optionally the innermost feather stops at t_tip."""
    at = _band(WING_V3)
    out = []
    for t_start, d0, d1, w in specs:
        n = 18
        t_exit = 0.76
        def side(sign):
            pts = []
            for i in range(n + 1):
                u = i / n
                t = t_start + (1.25 - t_start) * u
                k = min((t - t_start) / (t_exit - t_start), 1.6)
                pts.append(at(t, d0 + (d1 - d0) * min(k, 1.3) + sign * w / 2 * k ** 1.1))
            return pts
        piece = poly(*(side(-1) + side(+1)[::-1]))
        out += [piece, mirror(piece, 60)]
    return out


def _v7(head, gold=(), cuts=()):
    base = gem_cut(WING_V3, head)
    return U(base, *[c.intersected(GEM) for c in cuts], *gold)


def b1_v7():
    big = _v7(HEAD_V7, [circle(*EYE_V7)])
    return {"L": (big, 120), "32": (big, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16_V6, "map")}


def b2_v7():
    big = _v7(HEAD_V7, [circle(*EYE_V7), P(STREAK_V7)],
              fan_cuts([(0.18, 4.6, 4.2, 3.4), (0.3, 9.2, 9.6, 3.4)]))
    mid = _v7(HEAD_V7, [circle(*EYE_V7)], fan_cuts([(0.24, 6.8, 6.8, 4.2)]))
    return {"L": (big, 120), "32": (mid, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16_V6, "map")}


def b3_v7():
    big = _v7(HEAD_V7, [stern_eye(*EYE_V7)], fan_cuts([(0.24, 6.8, 6.8, 4.2)]))
    mid = _v7(HEAD_V7, [stern_eye(*EYE_V7)])
    return {"L": (big, 120), "32": (mid, 120), "24": (gem_cut(WING_V3, HEAD_24_V5), 120),
            "16": (MAP16_V6, "map")}


# ---- v8 ----------------------------------------------------------------------------------
# The gape a little higher (a shallower, less parrot-like beak); hook kept.
HEAD_V8 = ("M40 66L44 64C45.2 57 44.2 49 42 42.5C40.5 39 40.5 35 41.5 31.5"
           "C44 24 50.5 20 57.5 20C65 20 71.5 22.8 75.5 27.6C78.6 31.2 80.6 35.2 80.4 39.2"
           "C80.2 41.8 79.2 43.8 77.6 45.6C77.3 43.2 76.2 41.4 74.4 41L71 41"
           "C69.4 44.4 69.6 53 76 64L80 66L80 70L40 70Z")
HEAD_24_V8 = ("M40 66L44 64C45.2 57 44.2 49 42 42.5C40.5 39 40.5 35 41.5 31.5"
              "C44 24 50.5 20 57.5 20C65 20 71.5 22.8 75.5 27.6C78.6 31.2 80.6 35.2 80.4 39.2"
              "C80.2 42 79.2 44.4 77.2 46.8L72.4 41L71 41"
              "C69.4 44.4 69.6 53 76 64L80 66L80 70L40 70Z")
EYE_V8 = (67.2, 30.2, 4.0)
STREAK_V8 = "M64.4 37.2C65.8 39.6 66.2 43.4 64.8 48.2C63.4 44.8 63.2 40.8 64.4 37.2Z"


def _v8(head, gold=(), strands=None, gap=2.8):
    base = gem_cut(WING_V3, head, gold=feathers(WING_V3, strands, gap=gap) if strands else ())
    return U(base, *gold)


SMALL = {"24": (gem_cut(WING_V3, HEAD_24_V8), 120), "16": (MAP16_V6, "map")}


def b1_v8():
    big = _v8(HEAD_V8, [circle(*EYE_V8)])
    return {"L": (big, 120), "32": (big, 120), **SMALL}


def b2_v8():
    # two cuts per wing: the two inner feathers end inside the gem, staggered; the outer one
    # runs out through the edge (the W's gap)
    big = _v8(HEAD_V8, [circle(*EYE_V8), P(STREAK_V8)],
              [(5.4, 0.58, 0.26), (11.2, 0.74, 0.4)], gap=2.8)
    mid = _v8(HEAD_V8, [circle(*EYE_V8)], [(6.6, 0.64, 0.3)], gap=3.6)
    return {"L": (big, 120), "32": (mid, 120), **SMALL}


def b3_v8():
    # own best: the cleanest head, the eye with a slight brow, plain wings
    eye = circle(*EYE_V8).intersected(poly((50, 26.6), (80, 29.0), (80, 50), (50, 50)))
    big = _v8(HEAD_V8, [eye])
    return {"L": (big, 120), "32": (big, 120), **SMALL}


HEAD_ONLY = {k: [HEAD_V1, HEAD_V2, HEAD_V3, HEAD_V4, HEAD_V5, HEAD_V6, HEAD_V7, HEAD_V8, HEAD_V8]
             for k in ("B1", "B2", "B3")}

# ---- v9 (B3): pointed wings and the kestrel's eye-ring -------------------------------------
WING_V9 = dict(I_out=(20, 17), I_ctl=(34, 44), A=(44, 64), V=(50, 89), O_ctl=(31, 61),
               O_out=(11, 31))


def b3_v9():
    ring = CUT(circle(67.2, 30.2, 4.6), circle(67.2, 30.2, 2.1))
    big = U(gem_cut(WING_V9, HEAD_V8), ring)
    dot = U(gem_cut(WING_V9, HEAD_V8), circle(*EYE_V8))
    return {"L": (big, 120), "48": (dot, 120), "32": (dot, 120),
            "24": (gem_cut(WING_V9, HEAD_24_V8), 120), "16": (MAP16_V6, "map")}


VARIANTS = {
    "B1": ("Head with eye, plain wings", [b1_v1, b1_v2, b1_v3, b1_v4, b1_v5, b1_v6, b1_v7, b1_v8]),
    "B2": ("Eye and streak, feather cuts", [b2_v1, b2_v2, b2_v3, b2_v4, b2_v5, b2_v6, b2_v7, b2_v8]),
    "B3": ("Own best version", [b3_v1, b3_v2, b3_v3, b3_v4, b3_v5, b3_v6, b3_v7, b3_v8, b3_v9]),
}
