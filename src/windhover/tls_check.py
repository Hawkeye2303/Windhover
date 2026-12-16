"""One TLS handshake through the app's own context, for checking a build (1.0.0.2).

    <APP_NAME>.exe --tls-check <host>[:<port>] --out <file>

Connects to one of the app's own hosts (or localhost, for tests), does the TLS handshake
with `http.tls_context()` exactly as every request does, sends nothing over it, and writes
one JSON object to <file> (the windowed exe has no console; without --out it is printed):
the version, whether it runs frozen, the context's type, its verify mode and name check,
and the result: "ok" (detail: the TLS version), "refused" (the certificate was not trusted,
with Windows' reason) or "network" (no connection). The handshake itself is
`http.tls_handshake`: only pricing/http.py opens connections (tests/test_pricing_rules.py).
tests/test_tls_frozen.py runs it on the built exe. Exit code 0 for ok, 1 refused,
2 network, 3 a wrong call. Never a request, never the game.
"""
import json
import sys

from . import APP_VERSION
from .config.paths import FROZEN
from .pricing.http import tls_context, tls_handshake

EXIT = {"ok": 0, "refused": 1, "network": 2}


def check(host: str, port: int = 443) -> dict:
    """The handshake's report (see the module text). ValueError for a host not the app's."""
    context = tls_context()
    report = {"version": APP_VERSION, "frozen": FROZEN,
              "context": f"{type(context).__module__}.{type(context).__qualname__}",
              "verify_mode": context.verify_mode.name, "check_hostname": context.check_hostname,
              "host": host, "port": port}
    result, detail = tls_handshake(host, port)
    report.update(result=result, detail=detail)
    return report


def main(args: list[str]) -> int:
    out = None
    if "--out" in args:
        i = args.index("--out")
        out = args[i + 1] if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:]
    host, _, port = (args[0] if args else "").partition(":")
    try:
        if port and not port.isdigit():
            raise ValueError(f"not a port: {port}")
        report = check(host, int(port or 443))
        code = EXIT[report["result"]]
    except ValueError as exc:
        report, code = {"result": "usage", "detail": str(exc)}, 3
    text = json.dumps(report, ensure_ascii=False)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
    elif sys.stdout is not None:
        print(text)
    return code
