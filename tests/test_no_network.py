"""v0.46.2 (review R-1): the suite can't reach the network. tests/__init__.py blocks every
outside socket; loopback stays allowed; a test that tries fails even when the app's code
swallows the error."""
import socket
import unittest
import urllib.error
import urllib.request

import tests

DOC_ADDRESS = "192.0.2.1"
"""TEST-NET-1 (RFC 5737): reserved for documentation, never a real host, so even a broken
block would send nothing to a website."""


class NoNetworkTests(unittest.TestCase):
    def take_blocked(self, start):
        tried = tests.BLOCKED[start:]
        del tests.BLOCKED[start:]   # expected here: don't fail this test for them
        return tried

    def test_a_request_to_the_outside_is_blocked(self):
        start = len(tests.BLOCKED)
        with self.assertRaises(urllib.error.URLError) as caught:
            urllib.request.urlopen(f"https://{DOC_ADDRESS}/", timeout=1)
        self.assertIn("must not reach the network", str(caught.exception.reason))
        self.assertEqual(self.take_blocked(start), [f"{DOC_ADDRESS}:443"])

    def test_name_lookups_and_datagrams_are_blocked(self):
        start = len(tests.BLOCKED)
        with self.assertRaises(OSError):
            socket.getaddrinfo("web.poecdn.com", 443)
        with self.assertRaises(OSError):
            socket.create_connection(("www.pathofexile.com", 443), timeout=1)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            with self.assertRaises(OSError):
                udp.sendto(b"x", (DOC_ADDRESS, 53))
        finally:
            udp.close()
        self.assertEqual(self.take_blocked(start), ["web.poecdn.com:443",
                                                    "www.pathofexile.com:443",
                                                    f"{DOC_ADDRESS}:53"])

    def test_loopback_still_works(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        try:
            client = socket.create_connection(("localhost", server.getsockname()[1]), timeout=2)
            client.close()
        finally:
            server.close()

    def test_a_swallowed_attempt_still_fails_the_test(self):
        class Swallows(unittest.TestCase):
            def runTest(self):
                try:
                    socket.create_connection((DOC_ADDRESS, 443), timeout=1)
                except OSError:
                    pass   # like the app: a network error becomes "offline"
        start = len(tests.BLOCKED)
        result = unittest.TestResult()
        Swallows().run(result)
        self.take_blocked(start)
        self.assertEqual(len(result.failures), 1)
        self.assertIn("tried to reach the network", result.failures[0][1])


if __name__ == "__main__":
    unittest.main()
