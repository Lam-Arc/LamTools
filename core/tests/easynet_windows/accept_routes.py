# user:“让它把Easy Net 重构为 Rust ，尤其是代理、加速和下载的关系，UI 也一起重做，全部按照最高质量、最优秀的标准重做”+(从控制器协议入口验证迁移和重启，不使用用户目录)
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "src/lamtools_core/plugins/bundled/network-exploration"
BINARY = ROOT / "controller/target/debug/sunday-network-controller.exe"


class Routes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = Path(folder.name)
        self.start()

    def start(self):
        self.proc = subprocess.Popen([BINARY, self.data], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, encoding="utf8")
        self.addCleanup(self.close, self.proc)

    @staticmethod
    def close(proc):
        if proc.poll() is None:
            proc.stdin.close()
            proc.wait(15)
        proc.stdout.close()

    def call(self, method, **params):
        self.proc.stdin.write(json.dumps(dict(id=1, method=method, params=params)) + "\n")
        self.proc.stdin.flush()
        response = json.loads(self.proc.stdout.readline())
        self.assertNotIn("error", response)
        return response["result"]

    def test_routes(self):
        self.assertEqual(self.call("status")["routes"]["automatic"], "direct")
        port = self.call("accelerator.start")["port"]
        self.assertEqual(port, self.call("accelerator.start")["port"])
        self.assertEqual(self.call("status")["routes"]["distribution"]["port"], port)
        self.call("accelerator.stop")
        self.close(self.proc)
        self.start()
        self.call("routes.restore")
        self.assertIsNone(self.call("status")["routes"]["distribution"])

    def test_proxy_stop_preserves_task(self):
        self._aria_resume(True)

    def test_aria_resume(self):
        self._aria_resume(False)

    def _aria_resume(self, proxy):
        import hashlib, os, shutil, threading, time
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        src = Path(os.environ.get("EASYNET_TEST_ENGINES", ROOT / "resources/engines"))
        engine = self.data / "engines"
        engine.mkdir()
        receipt = ROOT / "resources/engines/aria2c.receipt.json"
        shutil.copy(receipt, engine)
        binary = src / "aria2c.exe"
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), json.loads(receipt.read_bytes())["binary_sha256"])
        shutil.copy(binary, engine)
        if proxy:
            import socket
            with socket.socket() as sock:
                try:
                    sock.bind(("127.0.0.1",17890))
                except OSError:
                    self.skipTest("Existing proxy owns 17890")
            shutil.copy(ROOT / "resources/engines/mihomo.receipt.json", engine)
            shutil.copy(src / "mihomo.exe", engine)
            self.call("proxy.config", content="mode: rule\nrules: ['MATCH,DIRECT']")
            self.call("proxy.start")
        payload = bytes(range(256)) * 8192
        offsets = []
        class File(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                start = int(self.headers.get("Range", "bytes=0-")[6:].split("-")[0])
                offsets.append(start)
                self.send_response(206 if start else 200)
                self.send_header("Accept-Ranges", "bytes")
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                self.send_header("Content-Length", str(len(payload)-start))
                self.end_headers()
                for i in range(start,len(payload),16384):
                    try:
                        self.wfile.write(payload[i:i+16384])
                    except OSError:
                        return
                    time.sleep(.018)
        server = ThreadingHTTPServer(("127.0.0.1",0),File)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/fixture.bin"
        if not proxy:
            from lamtools_core import distribution
            from lamtools_core.config import network
            from unittest.mock import patch
            with patch.object(network, "network_config", return_value=dict(proxy="",no_proxy="",ca_cert="")):
                partial=self.data/"update.part"
                partial.write_bytes(payload[:65536])
                distribution.download_file(url,partial,expected_sha256=hashlib.sha256(payload).hexdigest(),max_bytes=len(payload),resume_size=len(payload))
                self.assertEqual(partial.read_bytes(),payload)
                self.assertIn(65536,offsets)
                print("Update Range offsets",offsets)
                offsets.clear()
        self.call("accelerator.start")
        request = dict(url=url,source="browser",connections=1,sha256=hashlib.sha256(payload).hexdigest())
        if proxy: request["route"]="proxy"
        gid = self.call("transfer.add",**request)["gid"]
        self.assertEqual(self.call("transfer.add",**request)["gid"],gid)
        def until(check):
            for _ in range(100):
                rows = self.call("transfer.list")["tasks"]
                self.assertEqual([r["gid"] for r in rows],[gid])
                self.assertNotIn("protected_request", rows[0])
                if check(rows[0]): return
                time.sleep(.1)
            self.fail(str(rows))
        import psutil
        children = psutil.Process(self.proc.pid).children()
        self.assertTrue(children)
        self.proc.stdin.write(json.dumps(dict(id=2,method="transfer.add",params=dict(url=url,filename="FIXTURE.BIN"))) + "\n")
        self.proc.stdin.flush()
        self.assertIn("已有任务", json.loads(self.proc.stdout.readline())["error"])
        until(lambda r:int(r.get("completedLength") or 0)>160000)
        if proxy:
            self.call("proxy.stop")
        else:
            self.call("transfer.action",gid=gid,action="pause")
        until(lambda r:r["status"]=="paused")
        self.call("accelerator.stop")
        self.close(self.proc)
        self.start()
        self.assertFalse(any(p.is_running() for p in children))
        self.assertEqual(self.call("transfer.recover")["recovered"],1)
        self.assertEqual(self.call("transfer.recover")["recovered"],0)
        if proxy:
            self.proc.stdin.write(json.dumps(dict(id=3,method="transfer.action",params=dict(gid=gid,action="resume"))) + "\n")
            self.proc.stdin.flush()
            self.assertIn("请先启动代理", json.loads(self.proc.stdout.readline())["error"])
            self.call("proxy.start")
        self.call("transfer.action",gid=gid,action="resume")
        until(lambda r:r["status"]=="complete")
        self.assertTrue(self.call("transfer.verify",gid=gid)["verified"])
        self.assertTrue(any(offsets),offsets)
        print("Range offsets", offsets)
        if not proxy:
            # Only terminate the private child of this test's controller.
            aria, = [p for p in psutil.Process(self.proc.pid).children() if p.name().lower()=="aria2c.exe"]
            aria.terminate()
            aria.wait(5)
            self.assertEqual(self.call("status")["downloads"][0]["status"],"complete")

    def test_proxy_rules(self):
        import os, shutil, hashlib, psutil, socket
        with socket.socket() as port:
            try:
                port.bind(("127.0.0.1",17890))
            except OSError:
                self.skipTest("Existing proxy owns 17890")
        engines = self.data / "engines"
        engines.mkdir()
        receipt = ROOT / "resources/engines/mihomo.receipt.json"
        binary = Path(os.environ.get("EASYNET_TEST_ENGINES", receipt.parent)) / "mihomo.exe"
        self.assertEqual(hashlib.sha256(binary.read_bytes()).hexdigest(), json.loads(receipt.read_bytes())["binary_sha256"])
        shutil.copy(receipt, engines)
        shutil.copy(binary, engines)
        config = "mode: rule\nproxy-groups:\n  - name: Fixture\n    type: select\n    proxies: [DIRECT,REJECT]\nrules:\n  - DOMAIN-SUFFIX,github.com,REJECT\n  - MATCH,DIRECT\n"
        self.call("proxy.config", content=config)
        self.call("proxy.start")
        children = psutil.Process(self.proc.pid).children()
        self.assertTrue(children)
        routes = self.call("routes.current")
        self.assertEqual(routes["distribution"]["kind"],"proxy")
        self.assertEqual(routes["automatic"],"direct")
        self.assertEqual(self.call("accelerator.start")["fallback_proxy"],17890)
        self.assertEqual(self.call("routes.current")["distribution"]["kind"],"accelerator")
        rules = self.call("proxy.inspect")["rules"]
        self.assertEqual(rules[0]["proxy"],"REJECT",rules[:1])
        self.call("proxy.stop")
        self.assertIsNone(self.call("status")["accelerator"]["fallback_proxy"])
        self.assertFalse(any(p.is_running() for p in children))
        self.assertFalse((self.data/"runtime/mihomo.yaml").exists())

class HostRoutes(unittest.IsolatedAsyncioTestCase):
    async def test_distribution_and_speech(self):
        import hashlib
        import httpx
        from unittest.mock import patch
        from lamtools_core import distribution
        from lamtools_core.config import network
        from lamtools_core.local_models.speech_download import fetch_pinned
        from lamtools_core.local_models import voice_training_assets
        config = dict(proxy="", no_proxy="*.internal", ca_cert="")
        payload = b"verified voice fixture"
        digest = hashlib.sha256(payload).hexdigest()
        local = "http://127.0.0.1:45555"
        url = "https://files.pythonhosted.org/fixture"
        seen = []
        class Transport(httpx.AsyncBaseTransport):
            def __init__(self, **kwargs): self.proxy = kwargs.get("proxy")
            async def handle_async_request(self, request):
                seen.append(self.proxy)
                if self.proxy:
                    raise httpx.ProxyError("offline", request=request)
                self_range = request.headers.get("Range")
                if self_range:
                    start = int(self_range[6:-1])
                    return httpx.Response(206, headers={"Content-Range":f"bytes {start}-{len(payload)-1}/{len(payload)}"}, content=payload[start:])
                return httpx.Response(200,content=payload)
        distribution.register_local_route(self,local)
        self.addCleanup(distribution.clear_local_route,self)
        with patch.object(network,"network_config",return_value=config), patch.object(httpx,"AsyncHTTPTransport",Transport):
            routes = lambda url:[r.get("proxy") for r in distribution.route_candidates(url)]
            self.assertEqual(routes(url),[local,None])
            self.assertEqual(routes("https://host.internal"),[None])
            self.assertEqual(routes("http://127.0.0.1"),[None])
            config["proxy"]="http://explicit.invalid:3128"
            self.assertEqual(routes(url),[config["proxy"]])
            with self.assertRaises(httpx.ProxyError):
                async with distribution.asset_client(timeout=1) as client:
                    await client.get(url)
            self.assertEqual(seen,[config["proxy"]])
            config["proxy"]=""
            with tempfile.TemporaryDirectory() as folder:
                part = Path(folder)/"fixture.part"
                part.write_bytes(payload[:4])
                async with distribution.asset_client(timeout=1) as client:
                    await fetch_pinned(client,url,part,len(payload),digest,lambda address:True,lambda n:None)
                self.assertEqual(part.read_bytes(),payload)
                self.assertEqual(seen[-2:],[local,None])
                target = Path(folder)/"voice"
                await voice_training_assets._download(url,digest,len(payload),target,lambda *a:None,lambda:False,size=len(payload))
                self.assertEqual(target.read_bytes(),payload)
                self.assertEqual(seen[-2:],[local,None])

    async def test_runtime(self):
        import importlib, types, shutil
        from unittest.mock import patch
        from lamtools_core import distribution
        backend=importlib.import_module("lamtools_core.plugins.bundled.network-exploration.backend")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"bin").mkdir()
            shutil.copy(BINARY, root/"bin")
            ctx=types.SimpleNamespace(app_data_dir=root)
            with patch.object(backend,"ROOT",root):
                runtime=backend.NetworkRuntime(ctx)
                try:
                    await runtime.start(ctx)
                    self.assertEqual(distribution.local_route()[1],"accelerator")
                    await runtime.call("accelerator.stop",{})
                    self.assertIsNone(distribution.local_route())
                    await runtime.stop()
                    await runtime.start(ctx)
                    self.assertIsNone(distribution.local_route())
                finally:
                    await runtime.stop()
                self.assertIsNone(distribution.local_route())
