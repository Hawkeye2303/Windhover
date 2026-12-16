"""A TLS server on loopback for the certificate tests (1.0.0.2): its certificate is for
"localhost", signed by a root made for these tests and trusted nowhere. Each connection gets
one small HTTP reply, "ok".

Since 1.0.1.41 nothing of it is committed: the root and the server certificate are made at
test time with OpenSSL (on PATH, or the one Git for Windows ships), once per test run, into a
temporary folder that is deleted at exit. The root's private key is deleted as soon as it has
signed the server certificate. Without OpenSSL the tests that need them are skipped, with
the reason."""
import atexit
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

REPLY = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
NO_OPENSSL = ("OpenSSL not found (neither on PATH nor in Git for Windows' usr\\bin): "
              "the loopback certificate tests need it to make their throwaway certificates")

_CONFIG = """[req]
distinguished_name = dn
prompt = no
[dn]
CN = unused
[server]
basicConstraints = critical,CA:FALSE
keyUsage = critical,digitalSignature
extendedKeyUsage = serverAuth
subjectAltName = DNS:localhost
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid
"""
_made: tuple[Path, Path] | None = None


def find_openssl() -> str | None:
    """openssl on PATH, else the one beside Git for Windows' git.exe (<Git>\\usr\\bin)."""
    found = shutil.which("openssl")
    if found:
        return found
    git = shutil.which("git")
    if git:
        root = Path(git).resolve().parents[1]
        for candidate in (root / "usr" / "bin" / "openssl.exe",
                          root / "mingw64" / "bin" / "openssl.exe"):
            if candidate.is_file():
                return str(candidate)
    return None


def make_certificates(folder: Path, openssl: str) -> tuple[Path, Path]:
    """A test root (CA) and a "localhost" server certificate it signed, both EC P-256 and
    valid for 30 days. Returns (root.pem, server.pem); server.pem holds the certificate and
    its key, as `load_cert_chain` reads them. The root's key is deleted at once."""
    config = folder / "openssl.cnf"
    config.write_text(_CONFIG, encoding="ascii")
    root_key, root = folder / "root-key.pem", folder / "root.pem"
    key, request, cert = folder / "key.pem", folder / "request.pem", folder / "cert.pem"

    def run(*args):
        subprocess.run([openssl, *map(str, args)], check=True, capture_output=True,
                       timeout=60, stdin=subprocess.DEVNULL)

    try:
        for k in (root_key, key):
            run("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-out", k)
        run("req", "-config", config, "-x509", "-new", "-key", root_key, "-days", "30",
            "-subj", "/O=Test/CN=Test root for loopback tests only",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-out", root)
        run("req", "-config", config, "-new", "-key", key, "-subj", "/CN=localhost",
            "-out", request)
        run("x509", "-req", "-in", request, "-CA", root, "-CAkey", root_key,
            "-set_serial", "1", "-days", "30", "-extfile", config, "-extensions", "server",
            "-out", cert)
    finally:
        root_key.unlink(missing_ok=True)        # trusted nowhere, and now signs nothing else
    server = folder / "server.pem"
    server.write_bytes(cert.read_bytes() + key.read_bytes())
    return root, server


def certificates() -> tuple[Path, Path]:
    """(the test root, the server certificate with its key), made once per test run;
    unittest.SkipTest when OpenSSL isn't there or fails."""
    global _made
    if _made is None:
        openssl = find_openssl()
        if openssl is None:
            raise unittest.SkipTest(NO_OPENSSL)
        folder = Path(tempfile.mkdtemp(prefix="windhover-tls-"))
        atexit.register(shutil.rmtree, folder, True)
        try:
            _made = make_certificates(folder, openssl)
        except (OSError, subprocess.SubprocessError) as e:
            raise unittest.SkipTest(f"OpenSSL ({openssl}) couldn't make the test "
                                    f"certificates: {e}") from None
    return _made


def root_certificate() -> Path:
    return certificates()[0]


class LoopbackServer:
    def __init__(self):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(certificates()[1])
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except (TimeoutError, OSError):
                continue
            conn.settimeout(30)
            try:
                with self.context.wrap_socket(conn, server_side=True) as tls:
                    if tls.recv(4096):
                        tls.sendall(REPLY)
            except (OSError, ssl.SSLError):
                pass            # the client refused the certificate and hung up
            finally:
                conn.close()

    def close(self):
        self._stop.set()
        self._thread.join(5)
        self.sock.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
