"""Every HTTPS request's certificate is checked by Windows itself (1.0.0.2; docs/pricing.md
4c "Certificates"): one shared truststore context, never with verification off."""
import importlib
import json
import re
import socket
import ssl
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
import truststore
from tests.tls_server import LoopbackServer, root_certificate
from windhover.pricing.http import project_agent
from windhover import tls_check, updater
from windhover.pricing import http, names_update

ROOT = Path(tests.__file__).resolve().parents[1]
SRC = ROOT / "src" / "windhover"
TRUSTSTORE_API = importlib.import_module("truststore._api")     # truststore hides the names
REAL_WINDOWS_CHECK = (importlib.import_module("truststore._windows")._verify_peercerts_impl
                      if sys.platform == "win32" else None)


def windows_also_trusting(root_pem: Path):
    """Windows trusting one more root, the way an antivirus, a VPN or a network accelerator
    adds its own: Windows' real chain check (CertGetCertificateChain), given the test root as
    if it were in Windows' store. Python's and OpenSSL's own lists don't have it."""
    def check(context, chain, server_hostname=None):
        simulated = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        simulated.load_verify_locations(root_pem)
        REAL_WINDOWS_CHECK(simulated, chain, server_hostname=server_hostname)
    return mock.patch.object(TRUSTSTORE_API, "_verify_peercerts_impl", check)


def handshake(context: ssl.SSLContext, port: int, name: str = "localhost") -> None:
    with socket.create_connection(("127.0.0.1", port), timeout=30) as sock:
        with context.wrap_socket(sock, server_hostname=name):
            pass


class ContextTests(unittest.TestCase):
    def test_every_transport_uses_the_one_windows_context(self):
        transports = {"price and trade": http.UrllibTransport(),
                      "item names": names_update.names_transport(),
                      "pictures": names_update.pictures_transport(),
                      "updates": updater.transport()}
        for name, transport in transports.items():
            with self.subTest(name):
                handlers = [h for h in transport._opener.handlers
                            if isinstance(h, urllib.request.HTTPSHandler)]
                self.assertEqual(len(handlers), 1)
                self.assertIs(handlers[0]._context, http.tls_context())

    def test_the_context_asks_windows_and_checks_everything(self):
        context = http.tls_context()
        self.assertIsInstance(context, truststore.SSLContext)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)

    def test_nothing_turns_verification_off_or_makes_its_own_context(self):
        rules = {r"CERT_NONE|CERT_OPTIONAL": "verification off",
                 r"_create_unverified_context|check_hostname\s*=\s*False": "verification off",
                 r"\bcertifi\b": "a bundled certificate list",
                 r"create_default_context|SSLContext\(|load_verify_locations": "its own context",
                 r"HTTPSConnection\(|urlopen\(|QNetworkAccessManager|QSsl": "HTTPS outside http.py"}
        found = []
        for path in SRC.rglob("*.py"):
            rel = path.relative_to(SRC).as_posix()
            text = path.read_text(encoding="utf-8")
            for pattern, what in rules.items():
                for match in re.finditer(pattern, text):
                    if rel == "pricing/http.py" and match.group() == "SSLContext(":
                        continue          # tls_context() itself
                    found.append(f"{rel}: {match.group()} ({what})")
        self.assertEqual(found, [])


@unittest.skipUnless(sys.platform == "win32", "Windows' own certificate check")
class LoopbackTests(unittest.TestCase):
    """A local server whose root only the test makes Windows trust."""

    def setUp(self):
        self.server = LoopbackServer()
        self.addCleanup(self.server.close)
        self.url = f"https://localhost:{self.server.port}/"
        self.transport = http.UrllibTransport(allowed=frozenset({"localhost"}))

    def get(self):
        return self.transport.send("GET", self.url, {"User-Agent": project_agent()}, None)

    def test_a_root_windows_does_not_trust_is_refused(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            handshake(http.tls_context(), self.server.port)
        with self.assertRaises(http.HttpError) as caught:
            self.get()
        self.assertIsInstance(caught.exception.__cause__.reason, ssl.SSLCertVerificationError)
        self.assertIn("network error: the certificate isn't trusted by Windows: ",
                      str(caught.exception))
        self.assertNotIn("('", str(caught.exception))

    def test_an_extra_root_only_windows_trusts_is_accepted(self):
        with windows_also_trusting(root_certificate()):
            response = self.get()
            # Python's own check (1.0.0.1 and before) never asks Windows: refused.
            with self.assertRaises(ssl.SSLCertVerificationError):
                handshake(ssl.create_default_context(), self.server.port)
        self.assertEqual((response.status, response.body), (200, b"ok"))

    def test_the_extra_root_still_needs_the_right_name(self):
        with windows_also_trusting(root_certificate()), self.assertRaises(ssl.SSLCertVerificationError):
            handshake(http.tls_context(), self.server.port, name="wrong.example")


    def test_the_tls_check_reports_the_context_and_the_refusal(self):
        out = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tls.json"
        code = tls_check.main([f"localhost:{self.server.port}", "--out", str(out)])
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual((code, report["result"]), (1, "refused"))
        self.assertEqual(report["context"], "truststore._api.SSLContext")
        self.assertEqual((report["verify_mode"], report["check_hostname"]), ("CERT_REQUIRED", True))
        self.assertFalse(report["frozen"])

    def test_the_tls_check_reaches_only_the_apps_hosts(self):
        out = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tls.json"
        self.assertEqual(tls_check.main(["example.com", "--out", str(out)]), 3)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["result"], "usage")


if __name__ == "__main__":
    unittest.main()
