"""The logo, round 2: logos 5 + 1 combined, a solid gem with a hovering falcon cut out of it,
its raised wings and head forming a W. Variants A, B, C; earlier versions kept.
Each version returns {"L": path in a 120 box, optional "16"/"24": pixel-grid versions}."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainterPath, QPainterPathStroker

from geom import CUT, P, U, poly, sym


def head(cx, top, s=1.0):
    """A falcon head turned a little to the right: flat crown, strong brow, hooked beak."""
    def q(dx, dy):
        return f"{cx + dx * s:g} {top + dy * s:g}"
    return P(f"M{q(-7, 14)}L{q(-7, 6)}C{q(-7, 2)} {q(-3, 0)} {q(2, 0)}"
             f"C{q(6, 0)} {q(9, 2)} {q(10, 5)}L{q(12, 7)}C{q(13, 10)} {q(12, 13)} {q(10, 15)}"
             f"L{q(8, 11)}L{q(6, 14)}Z")


def stroke(points, width):
    path = QPainterPath()
    path.moveTo(*points[0])
    for pt in points[1:]:
        path.lineTo(*pt)
    st = QPainterPathStroker()
    st.setWidth(width)
    st.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    st.setMiterLimit(6)
    st.setCapStyle(Qt.PenCapStyle.FlatCap)
    return st.createStroke(path).simplified()


LOZ = poly((60, 2), (110, 56), (60, 118), (10, 56))


# ---- A: the falcon-W as a clean cut-out, touching no edge --------------------------------
def a_v1():
    half = P("M30 46C36 52 42 57 47 60L53 56L60 56L60 72L42 82C37 72 32 58 30 46Z")
    bird = U(sym(half, 60), head(60, 44))
    return {"L": CUT(LOZ, bird)}


# ---- B: the wings run out to the edges and split the gem into facets ---------------------
def b_v1():
    w = stroke([(6, 24), (40, 84), (60, 58), (80, 84), (114, 24)], 11)
    bird = U(w, head(60, 42))
    return {"L": CUT(LOZ, bird)}


# ---- C: a taller gem, facet lines, the upper half of the falcon --------------------------
HEX = poly((60, 2), (100, 24), (100, 62), (60, 118), (20, 62), (20, 24))


def c_v1():
    half = P("M32 30C38 38 43 44 47 48L53 46L60 46L60 66L40 58C34 50 32 40 32 30Z")
    facets = U(stroke([(42, 60), (60, 112)], 5), stroke([(78, 60), (60, 112)], 5))
    bird = U(sym(half, 60), head(60, 36))
    return {"L": CUT(HEX, bird, facets)}


# ---- v2 -----------------------------------------------------------------------------------
def head2(cx, top, s=1.0):
    """Smaller falcon head turned right: flat crown, brow corner, short hooked beak."""
    def q(dx, dy):
        return f"{cx + dx * s:g} {top + dy * s:g}"
    return P(f"M{q(-6, 13)}L{q(-6, 5)}C{q(-6, 1)} {q(-3, 0)} {q(1, 0)}L{q(5, 0)}"
             f"C{q(7, 0)} {q(8, 1)} {q(9, 3)}L{q(10, 4)}C{q(11, 7)} {q(10, 10)} {q(8, 11)}"
             f"L{q(7, 8)}L{q(6, 13)}Z")


LOZ2 = poly((60, 2), (110, 48), (60, 118), (10, 48))   # widest point higher: room for the wings


def a_v2():
    half = P("M34 36C40 46 45 51 50 55L54 53L60 53L60 70L49 86C44 70 38 52 34 36Z")
    bird = U(sym(half, 60), head2(60, 42))
    return {"L": CUT(LOZ2, bird)}


def b_v2():
    # tapered arms (broad at the shoulders, narrow where they leave through the upper edges)
    half = poly((20, 22), (46, 86), (60, 70), (60, 54), (54, 54), (50, 58), (33, 14))
    bird = U(sym(half, 60), head2(60, 42))
    return {"L": CUT(LOZ2, bird)}


HEX2 = poly((60, 2), (102, 22), (102, 58), (60, 118), (18, 58), (18, 22))


def c_v2():
    half = P("M30 28C38 40 45 47 50 51L54 49L60 49L60 70C52 70 44 66 37 59C33 50 31 40 30 28Z")
    girdle = stroke([(14, 60), (60, 84), (106, 60)], 6)
    bird = U(sym(half, 60), head2(60, 37))
    return {"L": CUT(HEX2, bird, girdle)}


# ---- v3: second improvement, with pixel-grid 16 px versions -------------------------------
LOZ3 = poly((60, 2), (112, 44), (60, 118), (8, 44))
GEM16 = poly((8, 0), (15, 6), (8, 16), (1, 6))


def head16(top):
    """2 px head with a 1 px brow-and-beak step to the right."""
    return poly((7, top + 2.4), (7, top), (9, top), (10, top + 1), (10, top + 2),
                (9, top + 1.6), (9, top + 2.4))


def a_v3():
    # broader wings: the outer edge bulges at the shoulders; the W sits lower in the gem
    half = P("M32 38C39 47 45 53 50 57L54 55L60 55L60 72L48 88C40 74 34 58 32 38Z")
    bird = U(sym(half, 60), head2(60, 43))
    s16 = CUT(GEM16, sym(poly((3.6, 4.2), (6.3, 7.6), (7, 7), (8, 7), (8, 10.2), (6, 12.6)), 8),
              head16(4.8))
    return {"L": CUT(LOZ3, bird), "16": s16}


def b_v3():
    # the wing gaps bow outward a little; their tips leave through the upper edges
    half = P("M17 22C24 44 34 68 46 88L60 70L60 55L54 55L50 59C44 42 38 28 32 12Z")
    bird = U(sym(half, 60), head2(60, 43))
    s16 = CUT(GEM16, sym(poly((1.6, 2.4), (6, 12.6), (8, 10.2), (8, 7), (7, 7), (6.6, 7.6),
                              (4.4, 1)), 8), head16(4.8))
    return {"L": CUT(LOZ3, bird), "16": s16}


HEX16 = poly((8, 0), (14.5, 3), (14.5, 8), (8, 16), (1.5, 8), (1.5, 3))


def c_v3():
    # separate pointed wing blades, broad shoulders, a short pointed chest; one chevron facet
    half = P("M30 26C37 38 44 46 50 51L54 49L60 49L60 70L50 61C46 62 42 62 38 60"
             "C33 50 31 38 30 26Z")
    girdle = stroke([(14, 62), (60, 86), (106, 62)], 6)
    bird = U(sym(half, 60), head2(60, 37))
    s16 = CUT(HEX16, sym(poly((3.4, 2.8), (6.3, 6.6), (7, 6), (8, 6), (8, 9.6), (6.6, 8.3),
                              (4.6, 8.3)), 8), head16(3.8), poly((2, 10), (14, 10), (14, 11), (2, 11)))
    return {"L": CUT(HEX2, bird, girdle), "16": s16}


VARIANTS = {
    "A": ("Clean cut-out", [a_v1, a_v2, a_v3]),
    "B": ("Wings split the gem", [b_v1, b_v2, b_v3]),
    "C": ("Tall gem, upper half", [c_v1, c_v2, c_v3]),
}
