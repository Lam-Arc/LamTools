"""Run with: python -B scripts/test_windows_update_ui_feed.py"""
from contextlib import contextmanager
import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

FEED = Path(__file__).with_name("windows-update-ui-feed.py")
DATA = bytes(range(256)) * 10
FIXTURE_ID = "0" * 32


@contextmanager
def fixture(*, corrupt=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        setup = root / "Sunday_0.4.2_x64-setup.exe"
        setup.write_bytes(DATA)
        manifest = root / "manifest.json"
        manifest.write_text(json.dumps({
            "version": "0.4.2", "size": len(DATA),
            "sha256": ("0" * 64 if corrupt else hashlib.sha256(DATA).hexdigest()),
            "download_url": "https://example.invalid/exact-release.exe",
        }))
        port = root / "port"
        with subprocess.Popen([sys.executable, str(FEED), "--installer", str(setup),
                               "--manifest", str(manifest), "--port", str(port),
                               "--fixture-id", FIXTURE_ID],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as p:
            try:
                yield p, port, setup.name
            finally:
                if p.poll() is None:
                    p.terminate()
                p.communicate(timeout=8)


class FeedTests(unittest.TestCase):
    def test_mismatched_pack_does_not_advertise(self):
        with fixture(corrupt=True) as (process, port, _):
            self.assertNotEqual(0, process.wait(timeout=10))
            self.assertFalse(port.exists())

    def test_loopback_manifest_ranges_and_proxy_refusal(self):
        with fixture() as (process, port, name):
            deadline = time.monotonic() + 10
            while not port.is_file() or not port.stat().st_size:
                self.assertIsNone(process.poll())
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.03)
            p = int(port.read_text())

            def request(method, path, headers=None):
                conn = HTTPConnection("127.0.0.1", p, timeout=2)
                try:
                    conn.request(method, path, headers=headers or {})
                    response = conn.getresponse()
                    return response.status, response.getheaders(), response.read()
                finally:
                    conn.close()

            status, _, raw = request("GET", "/desktop-update.json")
            self.assertEqual(200, status)
            manifest = json.loads(raw)
            self.assertEqual(f"http://127.0.0.1:{p}/{name}", manifest["download_url"])
            self.assertEqual(hashlib.sha256(DATA).hexdigest(), manifest["sha256"])
            self.assertEqual(f"Sunday release fixture {FIXTURE_ID}", manifest["release_notes"])
            status, headers, body = request("HEAD", "/" + name)
            self.assertEqual((200, str(len(DATA)), b""), (status, dict(headers)["Content-Length"], body))
            status, headers, body = request("GET", "/" + name, {"Range": "bytes=512-1023"})
            self.assertEqual((206, f"bytes 512-1023/{len(DATA)}", DATA[512:1024]),
                             (status, dict(headers)["Content-Range"], body))
            self.assertEqual(416, request("GET", "/" + name, {"Range": "bytes=9999-"})[0])
            self.assertEqual(403, request("CONNECT", "api.github.com:443")[0])
            self.assertEqual(403, request("GET", "http://example.invalid/desktop-update.json")[0])
            self.assertEqual(403, request("GET", "/desktop-update.json", {"Host": "example.invalid"})[0])
            self.assertEqual(404, request("GET", "/not-in-this-release")[0])


if __name__ == "__main__":
    unittest.main()
