"""Exercise production clients through an isolated localhost proxy and synthetic TLS origin."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import ssl
from threading import Thread
from types import SimpleNamespace

import pytest

from lamtools_core.config import network
from lamtools_core.config.settings_store import set_setting
from lamtools_core.llm.http_client import CoreHttpConnectionPool
from lamtools_core.local_models import hf_download
from lamtools_core.update.checker import _http_get_json

PAYLOAD = b"Sunday synthetic model bytes"
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
_read_static_windows_proxy = network._windows_static_proxy
MODEL = SimpleNamespace(repo="fixture/model", revision="a" * 40, filename="model.bin",
                        size=len(PAYLOAD), digest=DIGEST)


@pytest.fixture
def isolated_tls_proxy(tmp_path):
    pytest.importorskip("cryptography")
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    hosts = {"agent.example.test", "update.example.test", "models.example.test"}
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "Sunday isolated fixture")])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=1)).not_valid_after(now + timedelta(hours=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(h) for h in sorted(hosts)]), False)
            .sign(key, hashes.SHA256()))
    ca = tmp_path / "localhost-fixture.pem"
    ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    secret = tmp_path / "localhost-fixture-key.pem"
    secret.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(ca, secret)
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_CONNECT(self):
            # Accepted synthetic authorities terminate at this in-process origin;
            # no DNS or forwarding to any real network, website or TLS peer.
            if self.path not in {f"{h}:443" for h in hosts}:
                self.send_error(400)
                return
            requests.append(self.path)
            self.send_response_only(200)
            self.end_headers()
            self.wfile.flush()
            with context.wrap_socket(self.connection, server_side=True) as peer:
                peer.settimeout(3)
                with peer.makefile("rb") as request:
                    _method, path, _version = request.readline(65536).decode("ascii").split()
                    while request.readline(65536).strip():
                        pass
                if path.startswith("/api/models/"):
                    payload = json.dumps({
                        "id": MODEL.repo, "sha": MODEL.revision, "siblings": [{
                            "rfilename": MODEL.filename, "size": MODEL.size, "lfs": {"sha256": MODEL.digest},
                        }],
                    }).encode()
                elif path.startswith("/fixture/model/resolve/") or path == "/setup.exe":
                    payload = PAYLOAD
                else:
                    payload = b'{"ok":true}'
                peer.sendall(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: " +
                             str(len(payload)).encode() + b"\r\n\r\n" + payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, str(ca), requests
        finally:
            server.shutdown()
            thread.join(timeout=3)


def test_system_proxy_reaches_agent_update_model_probe_and_download(
    monkeypatch, tmp_path, isolated_tls_proxy,
):
    port, ca, requests = isolated_tls_proxy
    monkeypatch.setattr(network, "_windows_static_proxy", lambda: (f"https=127.0.0.1:{port}", "<local>"))
    set_setting(network.NETWORK_NAMESPACE, {"ca_cert": ca})
    monkeypatch.setattr(hf_download, "_HOST", "models.example.test")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")  # must not win
    model = tmp_path / "model.part"

    async def verify():
        async with CoreHttpConnectionPool() as pool:
            url = "https://agent.example.test/v1"
            async with pool.borrow(url) as client:
                assert (await client.get(url)).json() == {"ok": True}
        assert await hf_download.probe(False, MODEL) == "online"
        await hf_download._download(model, MODEL, False, lambda *_: None)

    asyncio.run(verify())
    assert model.read_bytes() == PAYLOAD
    assert _http_get_json("https://update.example.test/latest.json") == {"ok": True}
    from lamtools_core.update import installer
    monkeypatch.setattr(installer, "download_dir", lambda: tmp_path / "download")
    result = installer.download_update("https://update.example.test/setup.exe", DIGEST)
    assert Path(result["path"]).read_bytes() == PAYLOAD
    assert requests == [
        "agent.example.test:443", "models.example.test:443", "models.example.test:443",
        "update.example.test:443", "update.example.test:443", "update.example.test:443",
    ]


def test_wininet_reads_only_enabled_static_proxy(monkeypatch):
    from contextlib import nullcontext
    import os

    if os.name != "nt":
        pytest.skip("requires Python's Windows registry API")
    import winreg

    writes = []
    reads = []
    values = {"ProxyEnable": 0, "ProxyServer": "127.0.0.1:9089", "ProxyOverride": "<local>"}

    def read(_key, name):
        reads.append(name)
        return values[name], winreg.REG_SZ

    monkeypatch.setattr(winreg, "OpenKey", lambda _root, _path: nullcontext(object()))
    monkeypatch.setattr(winreg, "QueryValueEx", read)
    monkeypatch.setattr(winreg, "SetValueEx", lambda *_: writes.append(True))
    assert _read_static_windows_proxy() == ("", "")
    assert reads == ["ProxyEnable"]
    reads.clear()
    values["ProxyEnable"] = 1
    assert _read_static_windows_proxy() == ("127.0.0.1:9089", "<local>")
    assert reads == ["ProxyEnable", "ProxyServer", "ProxyOverride"]
    assert writes == []


def test_auto_precedence_and_bypass(monkeypatch):
    monkeypatch.setattr(network, "_windows_static_proxy",
                        lambda: ("http=127.0.0.1:9088;https=127.0.0.1:9089", "<local>;*.internal.test"))
    route = network.httpx_client_kwargs
    assert route("http://a.test")["proxy"] == "http://127.0.0.1:9088"
    assert route("https://a.test")["proxy"] == "http://127.0.0.1:9089"
    for url in ("https://printer/", "https://a.internal.test", "https://[::1]:80"):
        assert route(url) == {"trust_env": False}
    owner = object()
    try:
        network.register_easynet_routes(owner, proxy="http://127.0.0.1:7001", accelerator="http://127.0.0.1:7002")
        assert network.httpx_route_candidates("https://a.test", accelerate=True) == [
            {"trust_env": False, "proxy": "http://127.0.0.1:7001"},
        ]
        set_setting(network.NETWORK_NAMESPACE, {
            "proxy": "http://fixture:private-sentinel@127.0.0.1:7003",
            "no_proxy": "exact.test,.suffix.test",
        })
        assert route("https://a.test")["proxy"].endswith(":7003")
        assert route("https://sub.exact.test")["proxy"].endswith(":7003")
        assert route("https://exact.test") == {"trust_env": False}
        assert route("https://sub.suffix.test") == {"trust_env": False}
        from lamtools_core.distribution import route_kind
        assert route_kind(route("https://a.test")) == "configured"
    finally:
        network.clear_local_route(owner)


@pytest.mark.asyncio
async def test_easy_net_controller_and_real_aria2_use_auto_and_keep_explicit_choices(
    tmp_path, monkeypatch,
):
    import base64
    import os
    from urllib.parse import urlsplit

    from lamtools_core.app import OperationCatalog
    from lamtools_core.plugin_system.backend_runtime import register_manager
    from lamtools_core.plugin_system.context import PluginContext
    from lamtools_core.plugin_system.host import PluginHost
    from lamtools_core.plugin_system.operations import register_plugin_system_operations
    from lamtools_core.plugin_system.paths import bundled_plugins_dir

    root = Path(bundled_plugins_dir()) / "network-exploration"
    if os.name != "nt" or not (root / "bin/sunday-network-controller.exe").is_file() or not (
        root / "resources/engines/aria2c.exe"
    ).is_file():
        pytest.skip("requires the isolated, built Windows Easy Net controller and its pinned aria2")
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            seen.append((self.path, self.headers.get("Proxy-Authorization")))
            if urlsplit(self.path).hostname not in {None, "download.example.test"}:
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header("Content-Length", str(len(PAYLOAD)))
            self.end_headers()
            self.wfile.write(PAYLOAD)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as local:
        thread = Thread(target=local.serve_forever, daemon=True)
        thread.start()
        endpoint = f"127.0.0.1:{local.server_port}"
        monkeypatch.setattr(network, "_windows_static_proxy", lambda: (endpoint, "<local>"))
        host = PluginHost(roots=[bundled_plugins_dir()], state_path=tmp_path / "ledger.json")
        context = PluginContext(work_root=tmp_path, app_data_dir=tmp_path, data_dir=tmp_path)
        manager = register_manager(host, [], context)
        try:
            assert await manager.start("easynet")
            catalog = OperationCatalog()
            register_plugin_system_operations(catalog, host)

            async def download(url, name, mode):
                result = await catalog.execute("easynet.transfer.add", {
                    "url": url, "filename": name, "route": mode, "connections": 1, "sha256": DIGEST,
                })
                assert result.status == "ok", result.payload
                artifact = tmp_path / "plugins/easynet/data/downloads" / name
                for _ in range(60):
                    if artifact.exists() and artifact.read_bytes() == PAYLOAD:
                        break
                    await asyncio.sleep(0.1)
                assert artifact.read_bytes() == PAYLOAD

            await download("http://download.example.test/auto", "auto.bin", "auto")
            await download(f"http://{endpoint}/direct", "direct.bin", "direct")
            set_setting(network.NETWORK_NAMESPACE, {
                "proxy": f"http://fixture:never-persist-this@{endpoint}",
            })
            await download("http://download.example.test/explicit-override", "configured.bin", "auto")
            refused = await catalog.execute("easynet.transfer.add", {
                "url": "http://download.example.test/must-not-run", "filename": "not-run.bin",
                "route": "proxy", "connections": 1,
            })
            assert refused.status == "error"
            visible = await catalog.execute("easynet.transfer.list", {})
            state = tmp_path / "plugins/easynet/data/state.json"
            assert "never-persist-this" not in state.read_text(encoding="utf-8")
            assert "never-persist-this" not in str(visible.payload)
            auth = "Basic " + base64.b64encode(b"fixture:never-persist-this").decode()
            assert seen == [
                ("http://download.example.test/auto", None), ("/direct", None),
                ("http://download.example.test/explicit-override", auth),
            ]
        finally:
            await manager.stop("easynet")
            local.shutdown()
            thread.join(timeout=3)
