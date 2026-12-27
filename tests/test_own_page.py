"""
Only the page the server serves may use it. Both servers, started for real with
stand-ins for screen, keyboard and sound (see stand_in.py).

    venv\\Scripts\\python -m unittest discover tests -v
"""
import asyncio
import os
import socket
import ssl
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import aiohttp

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent / "shared"))
NAME = "my-host.tailnet.example"
STRANGE = "https://strange-website.example"
ANY_CERT = ssl.create_default_context()
ANY_CERT.check_hostname = False
ANY_CERT.verify_mode = ssl.CERT_NONE


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, folder, scheme):
        self.port, self.scheme = free_port(), scheme
        self.base = f"{scheme}://127.0.0.1:{self.port}"
        args = [sys.executable, str(HERE / "stand_in.py"), folder, "--port", str(self.port)]
        if scheme == "http":
            args.append("--no-https")
        self.process = subprocess.Popen(
            args, env={**os.environ, "KELED_REMOTE_HOST": NAME},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 60
        while time.time() < end:
            if self.process.poll() is not None:
                raise RuntimeError(f"{folder}/server.py ended with {self.process.returncode}")
            try:
                if self.get("/healthz")[0] == 200:
                    return
            except OSError:
                time.sleep(0.2)
        self.stop()
        raise RuntimeError(f"{folder}/server.py did not answer within 60 s")

    def stop(self):
        self.process.kill()
        self.process.wait()

    def get(self, path, **headers):
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10, context=ANY_CERT) as r:
                return r.status, r.headers, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read().decode()

    def connect(self, origin, host=None):
        """The status of the handshake, and the first message when it was accepted."""
        async def go():
            headers = {} if origin is None else {"Origin": origin}
            if host:
                headers["Host"] = host
            async with aiohttp.ClientSession() as session:
                try:
                    async with session.ws_connect(self.base + "/ws", headers=headers, ssl=ANY_CERT) as ws:
                        first = await asyncio.wait_for(ws.receive_json(), 10)
                        return 101, first["type"]
                except aiohttp.WSServerHandshakeError as e:
                    return e.status, None
        return asyncio.run(go())


class OwnPage:
    folder = scheme = None

    @classmethod
    def setUpClass(cls):
        cls.server = Server(cls.folder, cls.scheme)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def refused(self, origin, host=None):
        self.assertEqual(self.server.connect(origin, host), (403, None))

    # ── what has to keep working ──────────────────────────────────────

    def test_own_page_connects(self):
        s = self.server
        for address in (f"127.0.0.1:{s.port}", f"localhost:{s.port}",
                        f"{socket.gethostname()}:{s.port}",
                        f"{socket.gethostname()}.local:{s.port}", f"{NAME}:{s.port}",
                        "100.64.0.7:8080", "[fd7a:115c:a1e0::7]:8080"):
            with self.subTest(address):
                self.assertEqual(s.connect(f"{s.scheme}://{address.lower()}", address), (101, "init"))

    def test_own_page_reads_status(self):
        for path in ("/", "/index.html", "/diag", "/healthz"):
            with self.subTest(path):
                self.assertEqual(self.server.get(path)[0], 200)

    # ── what must not get through ─────────────────────────────────────

    def test_strange_page_is_refused(self):
        self.refused(STRANGE)

    def test_other_server_on_this_machine_is_refused(self):
        self.refused(f"{self.scheme}://127.0.0.1:{self.server.port + 1}")

    def test_page_without_an_address_is_refused(self):
        self.refused("null")
        self.refused(None)
        self.assertEqual(self.server.get("/%77s")[0], 403)

    def test_name_pointed_here_by_a_stranger_is_refused(self):
        for name in ("strange-website.example", f"{NAME}.strange-website.example",
                     "localhost.strange-website.example"):
            address = f"{name}:{self.server.port}"
            with self.subTest(name):
                self.refused(f"{self.scheme}://{address}", address)
                for path in ("/", "/index.html", "/diag", "/healthz"):
                    status, _, text = self.server.get(path, Host=address)
                    self.assertEqual(status, 403)
                    self.assertIn("KELED_REMOTE_HOST", text)

    def test_server_is_closed_to_other_websites(self):
        for path in ("/", "/index.html", "/diag", "/healthz"):
            with self.subTest(path):
                self.assertIsNone(self.server.get(path)[1].get("Access-Control-Allow-Origin"))
                status, _, text = self.server.get(path, Origin=STRANGE)
                self.assertEqual(status, 403)
                self.assertNotIn("uptime_sec", text)

    def test_page_cannot_be_framed(self):
        for path in ("/", "/index.html", "/diag", "/healthz"):
            with self.subTest(path):
                self.assertIn("frame-ancestors 'none'",
                              self.server.get(path)[1].get("Content-Security-Policy", ""))


class HostHttp(OwnPage, unittest.TestCase):
    folder, scheme = "host", "http"

    def test_proxy_that_ends_tls_connects(self):
        self.assertEqual(self.server.connect(f"https://{NAME}", NAME), (101, "init"))

    def test_https_server_on_this_machine_is_refused(self):
        for name in ("localhost", "127.0.0.1", socket.gethostname().lower()):
            with self.subTest(name):
                self.refused(f"https://{name}", name)


class HostHttps(OwnPage, unittest.TestCase):
    folder, scheme = "host", "https"

    def test_plain_http_page_is_refused(self):
        self.refused(f"http://127.0.0.1:{self.server.port}")


class GstHttp(OwnPage, unittest.TestCase):
    folder, scheme = "host_gst", "http"


class GstHttps(OwnPage, unittest.TestCase):
    folder, scheme = "host_gst", "https"


class Names(unittest.TestCase):
    """The names a server may be opened by, without starting one."""

    def known(self, host, machine="my-pc", remote=""):
        import own_page
        with mock.patch.dict(os.environ, KELED_REMOTE_HOST=remote), \
                mock.patch("socket.gethostname", return_value=machine):
            return own_page.is_known_host(host)

    def test_known(self):
        for host in ("127.0.0.1:8080", "[::1]:8080", "[fe80::1%eth0]", "localhost",
                     "LOCALHOST.:8080", "my-pc", "My-PC.local:8080"):
            with self.subTest(host):
                self.assertTrue(self.known(host))

    def test_not_known(self):
        for host in ("", ":8080", "[", "my-pc.strange-website.example", "xmy-pc", "desk"):
            with self.subTest(host):
                self.assertFalse(self.known(host))

    def test_umlaut(self):
        self.assertTrue(self.known("xn--bro-pc-3ya:8080", machine="BÜRO-PC"))

    def test_set_name_as_a_person_types_it(self):
        for typed in ("desk.example", "Desk.Example.", "https://desk.example:8080/", " desk.example "):
            with self.subTest(typed):
                self.assertTrue(self.known("desk.example:8080", remote=typed))
                self.assertFalse(self.known("other.example:8080", remote=typed))

    def test_start_bat_name_opens_nothing_more(self):
        import own_page
        for remote in ("localhost", "127.0.0.1"):
            with self.subTest(remote), mock.patch.dict(os.environ, KELED_REMOTE_HOST=remote):
                self.assertFalse(own_page.is_own_page(f"https://{remote}", remote, "http"))


if __name__ == "__main__":
    unittest.main()
