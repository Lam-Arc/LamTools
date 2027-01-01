"""Internal Agent discovery uses its running instance, without user setup."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi import FastAPI

from lamtools_core.app.operation_catalog import OperationCatalog
from lamtools_core.app.sunday_api import SundayApiKey, bind_shell_manifest, create_sunday_router
from lamtools_core.config.network import subprocess_env
from lamtools_core.tool.command_runner import CommandShell


def test_internal_child_uses_running_instance_and_existing_api(tmp_path, monkeypatch):
    root = tmp_path / "Dev Installation"
    key = SundayApiKey(root / "sunday-api.key")
    inherited = str(tmp_path / "Constant" / "sunday-api.json")
    monkeypatch.setenv("SUNDAY_API_MANIFEST", inherited)
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(root))
    context = SimpleNamespace(operations=OperationCatalog(), host=SimpleNamespace())
    app = FastAPI()
    app.include_router(create_sunday_router(key=key, context=lambda: context))
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.started
        with bind_shell_manifest(key, url):
            manifest_path = root / "sunday-api.json"
            assert os.environ["SUNDAY_API_MANIFEST"] == str(manifest_path)
            manifest = json.loads(manifest_path.read_text())
            assert manifest["base_url"] == url
            assert key.read() not in manifest_path.read_text()
            # Simulate a normal fresh shell child, using the same environment
            # projection the command tool uses; no manual connection or secret
            # on the command line. Only a non-secret success marker is emitted.
            script = """
import json,os,pathlib,urllib.request
manifest=json.loads(pathlib.Path(os.environ['SUNDAY_API_MANIFEST']).read_text())
key=pathlib.Path(manifest['key_file']).read_text().strip()
request=urllib.request.Request(manifest['capability_base_url']+'/capabilities',headers={'Authorization':'Bearer '+key})
with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=5) as response:
    assert response.status==200
    assert 'operations' in json.load(response)
print('connected')
"""
            env = subprocess_env()
            assert key.read() not in env.values()
            result = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=10)
            assert result.returncode == 0, result.stderr
            assert result.stdout.strip() == "connected"
            # The WSL path forwards only the manifest name, not a key. The
            # actual Windows interop execution still requires Windows QA.
            wsl_env = CommandShell("WSL", "wsl.exe", "wsl").prepare_environment(
                forward_names=("SUNDAY_API_MANIFEST",)
            )
            assert wsl_env["SUNDAY_API_MANIFEST"] == str(manifest_path)
            assert "SUNDAY_API_MANIFEST" in wsl_env["WSLENV"].split(":")
            assert key.read() not in wsl_env.values()
        assert os.environ["SUNDAY_API_MANIFEST"] == inherited
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        sock.close()
    assert not thread.is_alive()


def test_unpublished_or_failed_manifest_never_inherits_another_instance(tmp_path, monkeypatch):
    inherited = "another-installation"
    monkeypatch.setenv("SUNDAY_API_MANIFEST", inherited)
    key = SundayApiKey(tmp_path / "hidden" / "sunday-api.key")
    with bind_shell_manifest(key, ""):
        assert "SUNDAY_API_MANIFEST" not in os.environ
    assert os.environ["SUNDAY_API_MANIFEST"] == inherited

    def fail(_url, *, requires_core_bearer=False):
        raise OSError("unwritable")

    monkeypatch.setattr(key, "publish", fail)
    with bind_shell_manifest(key, "http://127.0.0.1:12345"):
        assert "SUNDAY_API_MANIFEST" not in os.environ
    assert os.environ["SUNDAY_API_MANIFEST"] == inherited


def test_manifest_is_bound_only_for_the_live_host_lifetime(tmp_path, monkeypatch):
    monkeypatch.delenv("SUNDAY_API_MANIFEST", raising=False)
    key = SundayApiKey(tmp_path / "sunday-api.key")
    with pytest.raises(RuntimeError, match="startup failed"):
        with bind_shell_manifest(key, "http://127.0.0.1:12345"):
            assert os.environ["SUNDAY_API_MANIFEST"] == str(tmp_path / "sunday-api.json")
            raise RuntimeError("startup failed")
    assert "SUNDAY_API_MANIFEST" not in os.environ
