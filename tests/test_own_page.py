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

import aiohttp

HERE = Path(__file__).resolve().parent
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
                        f"{socket.gethostname()}:{s.port}", f"{NAME}:{s.port}",
                        "100.64.0.7:8080", "[fd7a:115c:a1e0::7]:8080"):
            with self.subTest(address):
                self.assertEqual(s.connect(f"{s.scheme}://{address.lower()}", address), (101, "init"))

    def test_own_page_reads_status(self):
        for path in ("/", "/diag", "/healthz"):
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

    def test_name_pointed_here_by_a_stranger_is_refused(self):
        address = f"strange-website.example:{self.server.port}"
        self.refused(f"{self.scheme}://{address}", address)
        self.assertEqual(self.server.get("/diag", Host=address)[0], 403)

    def test_status_is_closed_to_other_websites(self):
        for path in ("/diag", "/healthz"):
            with self.subTest(path):
                self.assertIsNone(self.server.get(path)[1].get("Access-Control-Allow-Origin"))
                status, _, text = self.server.get(path, Origin=STRANGE)
                self.assertEqual(status, 403)
                self.assertNotIn("uptime_sec", text)

    def test_page_cannot_be_framed(self):
        self.assertIn("frame-ancestors 'none'",
                      self.server.get("/")[1].get("Content-Security-Policy", ""))


class HostHttp(OwnPage, unittest.TestCase):
    folder, scheme = "host", "http"

    def test_proxy_that_ends_tls_connects(self):
        self.assertEqual(self.server.connect(f"https://{NAME}", NAME), (101, "init"))


class HostHttps(OwnPage, unittest.TestCase):
    folder, scheme = "host", "https"

    def test_plain_http_page_is_refused(self):
        self.refused(f"http://127.0.0.1:{self.server.port}")


class GstHttp(OwnPage, unittest.TestCase):
    folder, scheme = "host_gst", "http"


class GstHttps(OwnPage, unittest.TestCase):
    folder, scheme = "host_gst", "https"


if __name__ == "__main__":
    unittest.main()
