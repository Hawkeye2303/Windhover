"""Ed25519 signatures (RFC 8032), standard library only (v0.75.0, the updater).

The app only verifies: an update's release manifest must carry a signature made with the
release key, whose public half is built into the app (updater.RELEASE_PUBLIC_KEY).
tools/release.py also signs with it. Written for this project from the algorithm's
description in RFC 8032 section 5.1 (no code copied); checked against the RFC's test
vectors (tests/test_updater.py). Not constant-time: fine for verifying public data and for
signing a handful of releases on the owner's own machine, never for a server.

Points are kept in extended coordinates (X, Y, Z, T) with x = X/Z, y = Y/Z, x*y = T/Z.
"""
import hashlib

P = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
"""The order of the base point's group."""
D = -121665 * pow(121666, P - 2, P) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)


class BadSignature(ValueError):
    pass


def _sha512_int(*parts: bytes) -> int:
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little")


def _add(p, q):
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = 2 * t1 * t2 * D % P
    d = 2 * z1 * z2 % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _times(k: int, point):
    result = (0, 1, 1, 0)   # the neutral point
    while k:
        if k & 1:
            result = _add(result, point)
        point = _add(point, point)
        k >>= 1
    return result


def _same(p, q) -> bool:
    return (p[0] * q[2] - q[0] * p[2]) % P == 0 and (p[1] * q[2] - q[1] * p[2]) % P == 0


def _x_from_y(y: int, sign: int) -> int | None:
    u = (y * y - 1) % P
    v = (D * y * y + 1) % P
    x = u * pow(v, 3, P) * pow(u * pow(v, 7, P), (P - 5) // 8, P) % P
    if (v * x * x - u) % P != 0:
        if (v * x * x + u) % P != 0:
            return None
        x = x * SQRT_M1 % P
    if x == 0 and sign:
        return None
    if x & 1 != sign:
        x = P - x
    return x


def _encode(point) -> bytes:
    x, y, z, _ = point
    inv = pow(z, P - 2, P)
    x, y = x * inv % P, y * inv % P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def _decode(data: bytes):
    if len(data) != 32:
        return None
    n = int.from_bytes(data, "little")
    y, sign = n & ((1 << 255) - 1), n >> 255
    if y >= P:
        return None
    x = _x_from_y(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % P)


_BY = 4 * pow(5, P - 2, P) % P
BASE = (_x_from_y(_BY, 0), _BY, 1, _x_from_y(_BY, 0) * _BY % P)


def _secret(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("an Ed25519 private key is 32 bytes")
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_key(seed: bytes) -> bytes:
    return _encode(_times(_secret(seed)[0], BASE))


def sign(seed: bytes, message: bytes) -> bytes:
    a, prefix = _secret(seed)
    pub = _encode(_times(a, BASE))
    r = _sha512_int(prefix, message) % L
    big_r = _encode(_times(r, BASE))
    k = _sha512_int(big_r, pub, message) % L
    return big_r + ((r + k * a) % L).to_bytes(32, "little")


def verify(public: bytes, message: bytes, signature: bytes) -> None:
    """Raises BadSignature unless `signature` is `public`'s signature of `message`."""
    if len(public) != 32 or len(signature) != 64:
        raise BadSignature("wrong length")
    a = _decode(public)
    r = _decode(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if a is None or r is None or s >= L:
        raise BadSignature("not a valid point or scalar")
    k = _sha512_int(signature[:32], public, message) % L
    if not _same(_times(s, BASE), _add(r, _times(k, a))):
        raise BadSignature("signature does not match")


def is_valid(public: bytes, message: bytes, signature: bytes) -> bool:
    try:
        verify(public, message, signature)
    except BadSignature:
        return False
    return True
