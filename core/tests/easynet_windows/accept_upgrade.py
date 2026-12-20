"""Round trip b376837 and interrupt a real loopback accelerator during a pinned transfer."""
import hashlib
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import accept_routes as routes
from lamtools_core import distribution

OLD = Path(__file__).resolve().parents[3] / ".build/baseline-target/debug/sunday-network-controller.exe"
NEW = routes.ROOT / "bin/sunday-network-controller.exe"


class Upgrade(unittest.TestCase):
    start = routes.Routes.start
    call = routes.Routes.call
    close = staticmethod(routes.Routes.close)

    def setUp(self):
        binary = patch.object(routes, "BINARY", NEW)
        binary.start()
        self.addCleanup(binary.stop)
        routes.Routes.setUp(self)

    def restart(self, binary):
        self.close(self.proc)
        routes.BINARY = binary
        self.start()

    def test_rollback(self):
        self.restart(OLD)
        self.call("settings.update", revision=self.call("status")["revision"],
                  settings={"sample_seconds": 7, "download": {"concurrency": 3}})
        self.restart(NEW)
        self.call("routes.restore")
        self.assertEqual(self.call("status")["settings"]["sample_seconds"], 7)
        self.call("accelerator.stop")
        self.restart(OLD)
        self.call("settings.update", revision=self.call("status")["revision"],
                  settings={"sample_seconds": 8})
        self.restart(NEW)
        self.call("routes.restore")
        status = self.call("status")
        self.assertNotIn("_easynet_local_enabled", status["settings"])
        self.assertEqual(status["settings"]["sample_seconds"], 8)
        self.assertEqual(status["settings"]["download"]["concurrency"], 3)
        self.assertIsNone(status["routes"]["distribution"])

    def test_interrupted(self):
        data = bytes(range(256)) * 8192
        starts, trace = [], []

        class Sample(BaseHTTPRequestHandler):
            def do_GET(self):
                offset = int(self.headers.get("Range", "bytes=0-")[6:].split("-")[0])
                starts.append(offset)
                self.send_response(206 if offset else 200)
                if offset:
                    self.send_header("Content-Range", f"bytes {offset}-{len(data)-1}/{len(data)}")
                self.send_header("Content-Length", str(len(data)-offset))
                self.end_headers()
                try:
                    for i in range(offset, len(data), 16384):
                        self.wfile.write(data[i:i+16384])
                        time.sleep(.01)
                except ConnectionError:
                    pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Sample)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/sample"
        local = "http://127.0.0.1:" + str(self.call("accelerator.start")["port"])
        distribution.register_local_route(self, local)
        self.addCleanup(distribution.clear_local_route, self)
        part = self.data / "fixture.part"
        part.touch()
        dropped = False

        def interrupt(received, size):
            nonlocal dropped
            if not dropped and received >= 65536:
                dropped = True
                self.call("accelerator.stop")

        # user:“尤其是代理、加速和下载的关系”+(仅在夹具中强制首跳，生产路由仍绕过回环)
        distribution._download_resumable(
            [(url, {"proxy": local, "trust_env": False}), (url, {"trust_env": False})],
            part, hashlib.sha256(data).hexdigest(), len(data), timeout=5,
            headers={}, progress=interrupt, cancel=None, on_route=trace.append)
        print(trace, starts)
        self.assertEqual(trace, ["accelerator", "direct"])
        self.assertEqual(len(starts), 2)
        self.assertGreater(starts[1], 0)
        self.assertEqual(part.read_bytes(), data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
