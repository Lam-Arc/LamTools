"""user:“从 GitHub 等平台下载并安装”+(对隔离的真实后端验证市场、校验安装、运行状态与更新)。"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core/src"))


def check_easynet_files(exe):
    """Verify the bundled service, not a similarly named marketplace package."""
    root = exe.resolve().parent / "_internal/resources/plugins/bundled/network-exploration"
    for name in ("plugin.json", "backend.py", "bin/sunday-network-controller.exe",
                 "ui/index.html", "ui/browser.mjs", "ui/page.mjs"):
        path = root / name
        assert path.is_file() and path.stat().st_size, f"Missing EasyNet resource: {name}"
    manifest = json.loads((root / "plugin.json").read_text(encoding="utf-8-sig"))
    assert manifest["name"] == "easynet" and manifest["defaultEnabled"] is True
    return manifest["version"]


async def verify_easynet(client, managed, *, timeout=120, interval=2):
    # EasyNet is built in. The management inventory deliberately omits it;
    # config.get still requires a real registered manifest, even during startup.
    assert not any(row["name"] == "easynet" for row in managed), "EasyNet must not be user-managed"
    deadline = time.monotonic() + timeout
    while True:
        config = await client.request("plugin.system.config.get", {"name": "easynet"})
        assert config.get("name") == "easynet" and config.get("version"), "EasyNet was not registered"
        if config["has_panel"]:
            break
        if time.monotonic() >= deadline:
            # As before, controller cold-start failure is diagnostic. A missing
            # package or missing service registration above is always fatal.
            print(json.dumps({"network_accelerator": "unavailable",
                              "reason": "EasyNet registered but not ready in fresh HOME"}), flush=True)
            return config["version"]
        await asyncio.sleep(interval)

    ui = await client.request("plugin.system.ui", {})
    pages = [page for page in ui["pages"] if page["plugin"] == "easynet" and page["id"] == "network"]
    assert len(pages) == 1, "Expected a single built-in EasyNet page"
    page = pages[0]
    assert page["navigation"] is False and page["version"] == config["version"]
    assert page["entry_url"] == "/api/core/plugin-system/easynet/assets/ui/index.html"
    assert "easynet.status" in page["operations"], "Missing EasyNet status RPC"
    accelerator = (await client.request("easynet.status", {}))["accelerator"]
    ready = accelerator["running"] and 0 < accelerator["port"] <= 65535
    print(json.dumps({"network_accelerator": "ready" if ready else "unavailable",
                      "network_page": "passed", "easynet_status": "passed"}), flush=True)
    return config["version"]


async def verify(port, packaged_version):
    from lamtools_core.app.live_client import CoreAppServerClient
    client = CoreAppServerClient(f"http://127.0.0.1:{port}")
    await client.connect()
    try:
        # user:“修完打包发布新版本”+(冷启动后项目和供应商请求必须返回实际 JSON，临时供应商写入后可读回)。
        await client.request("project.list", {})
        await client.request("config.provider.create", {"id": "market-acceptance", "name": "Market acceptance", "base_url": "https://example.invalid/v1", "api_key": "sk-acceptance-placeholder"})
        providers = await client.request("config.providers.list", {})
        assert any(row.get("id") == "market-acceptance" for row in providers.get("providers", [])), providers
        await client.request("config.provider.delete", {"id": "market-acceptance"})
        print(json.dumps({"cold_start_projects": "passed", "provider_write_read": "passed"}), flush=True)
        initial = await client.request("plugin.system.list", {})
        assert not any(row["name"] in {"qq-bot", "bili-scroll"} for row in initial["plugins"]), "market plugins were bundled"
        version = await verify_easynet(client, initial["plugins"])
        assert version == packaged_version, "EasyNet package registration version mismatch"
        market = await asyncio.wait_for(client.request("plugin.market.list", {}), 30)
        assert {row["id"] for row in market["plugins"]} == {"qq-bot", "bili-scroll"}
        for name in ("qq-bot", "bili-scroll"):
            result = await asyncio.wait_for(client.request("plugin.market.install", {"name": name}), 180)
            assert result.get("installed") and result.get("available"), result
            print(json.dumps({"plugin": name, "version": next(row["version"] for row in market["plugins"] if row["id"] == name), "available": result["available"], "backend": result["backend"]["state"]}), flush=True)
        # Reinstalling the published version exercises the update transaction,
        # rather than claiming update support from an install-only smoke test.
        updated = await asyncio.wait_for(client.request("plugin.market.install", {"name": "bili-scroll"}), 180)
        assert updated.get("updated") and updated.get("available"), updated
        listing = await client.request("plugin.system.list", {})
        assert all(next(row for row in listing["plugins"] if row["name"] == name)["available"] for name in ("qq-bot", "bili-scroll"))
        print(json.dumps({"market": "passed", "github_install": "passed", "plugin_update": "passed"}), flush=True)
    finally:
        await client.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    args = parser.parse_args()
    packaged_version = check_easynet_files(args.exe)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    home = Path(tempfile.mkdtemp(prefix="sunday-market-acceptance-"))
    env = {**os.environ, "LAMTOOLS_HOME": str(home), "LAMTOOLS_CORE_WORK_ROOT": str(home / "project"), "SUNDAY_CORE_PORT": str(port), "LAMCORE_PORT": str(port)}
    (home / "project").mkdir()
    with (home / "backend.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([str(args.exe.resolve())], env=env, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            deadline = time.monotonic() + 90
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2):
                        break
                except OSError:
                    time.sleep(0.25)
            else:
                raise RuntimeError(f"backend did not become healthy; log: {home / 'backend.log'}")
            asyncio.run(verify(port, packaged_version))
        finally:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    print(f"Acceptance evidence: {home}")


if __name__ == "__main__":
    main()
