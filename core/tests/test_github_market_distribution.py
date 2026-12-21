"""user:“目前市场就提供一个 QQ robot 和哔哩哔哩…自动通过网络拓展加速”+(宿主校验市场身份并共用可信下载路由)。"""
import json
import hashlib
from unittest.mock import AsyncMock

import pytest


def test_download_routes_prefer_the_easynet_route(monkeypatch):
    # user:“sunday更新 可以优先 easy net 吗？这样更新的速度会快一些”+(安装包、官网清单、插件包都先走 EasyNet，直连永远排在第二)。
    from lamtools_core import distribution as dist
    monkeypatch.setattr(dist, "httpx_client_kwargs", lambda url: {"trust_env": False})
    owner = object()
    dist.register_local_route(owner, "http://127.0.0.1:12345", kind="accelerator")
    try:
        assert dist.route_candidates("https://api.github.com/repos/a/b")[0]["proxy"] == "http://127.0.0.1:12345"
        assert dist.route_candidates("https://ainarit.com/downloads/desktop-update.json")[0]["proxy"] == "http://127.0.0.1:12345"
        routes = dist.route_candidates("https://github.com/a/b")
        assert len(routes) == 2 and "proxy" not in routes[1]
        # 本机回环不经代理；不是自己注册的路由，别人清不掉。
        assert "proxy" not in dist.route_candidates("http://127.0.0.1:8787/file")[0]
        dist.clear_local_route(object())
        assert "proxy" in dist.route_candidates("https://github.com")[0]
    finally:
        dist.clear_local_route(owner)
    assert "proxy" not in dist.route_candidates("https://github.com")[0]


def test_download_routes_preserve_explicit_proxy(monkeypatch):
    from lamtools_core import distribution as dist
    monkeypatch.setattr(dist, "httpx_client_kwargs", lambda url: {"trust_env": False, "proxy": "http://configured:8000"})
    assert dist.route_candidates("https://github.com") == [{"trust_env": False, "proxy": "http://configured:8000"}]


@pytest.mark.asyncio
async def test_market_install_uses_trusted_release_and_verifies_identity(tmp_path, monkeypatch):
    from lamtools_core.plugin_system import market, management, PluginHost
    row = {"id": "qq-bot", "version": "0.1.0", "url": "https://github.com/Lam-Arc/Sunday-Plugins/releases/download/plugins-1/qq-bot.zip", "sha256": "a"*64}
    monkeypatch.setattr(market, "load_catalog", lambda: {"plugins": [row]})
    install = AsyncMock(return_value={"installed": True, "name": "qq-bot"})
    monkeypatch.setattr(management, "install_or_update", install)
    host = PluginHost(roots=[tmp_path / "plugins"], state_path=tmp_path / "state.json")
    await market.install_market_plugin(host, "qq-bot")
    payload = install.call_args.args[1]
    assert payload["sha256"] == "a"*64
    assert payload["expected_name"] == "qq-bot"
    assert payload["expected_version"] == "0.1.0"
    with pytest.raises(ValueError):
        await market.install_market_plugin(host, "unknown")


@pytest.mark.parametrize("change", [{"id": "evil"}, {"url": "https://evil.test/plugin.zip"}, {"sha256": ""}, {"version": ""}])
def test_market_rejects_untrusted_catalog_entries(change):
    from lamtools_core.plugin_system.market import validate_catalog
    row = {"id": "qq-bot", "version": "0.1.0", "url": "https://github.com/Lam-Arc/Sunday-Plugins/releases/download/plugins-1/qq-bot.zip", "sha256": "a"*64, **change}
    with pytest.raises(ValueError):
        validate_catalog({"format": 1, "plugins": [row]})


def test_app_update_checks_github_before_site(monkeypatch):
    from lamtools_core.update import checker
    monkeypatch.setattr(checker, "_site_candidate", lambda: pytest.fail("site should not be required"))
    monkeypatch.setattr(checker, "_github_candidate", lambda: {"version": "99.0.0", "download_url": "https://github.com/a.exe", "release_url": "https://github.com", "release_notes": "", "published_at": "", "sha256": "a"*64})
    assert checker.check_update()["source"] == "github"


def test_mid_download_failure_retries_without_appending_partial_bytes(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import httpx
    from lamtools_core import distribution as dist
    monkeypatch.setattr(dist, "route_candidates", lambda url: [{"proxy": "http://127.0.0.1:12345"}, {"trust_env": False}])
    attempts = []
    @contextmanager
    def stream(url, **kwargs):
        attempts.append(kwargs)
        class Response:
            headers = {"content-length": "8"}
            def iter_bytes(self, *args):
                if len(attempts) == 1:
                    yield b"partial"
                    raise httpx.ReadTimeout("connection reset")
                yield b"complete"
        yield Response()
    monkeypatch.setattr(dist, "stream_get", stream)
    target = tmp_path / "package.part"
    digest = hashlib.sha256(b"complete").hexdigest()
    result = dist.download_file("https://github.com/a.zip", target, expected_sha256=digest, max_bytes=100)
    assert target.read_bytes() == b"complete"
    assert result["sha256"] == digest
    assert len(attempts) == 2


def test_update_api_asset_keeps_installer_name_and_checksum(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from lamtools_core import distribution as dist
    from lamtools_core.update import installer
    payload = b"verified test installer bytes"
    @contextmanager
    def stream(url, **kwargs):
        class Response:
            headers = {"content-length": str(len(payload))}
            def iter_bytes(self, *args): yield payload
        yield Response()
    monkeypatch.setattr(dist, "stream_get", stream)
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))
    installer._CANCEL.clear()
    result = installer.download_update("https://api.github.com/repos/Lam-Arc/LamTools/releases/assets/123", hashlib.sha256(payload).hexdigest(), "Sunday_0.3.23_x64-setup.exe")
    assert result["name"] == "Sunday_0.3.23_x64-setup.exe"
    assert result["bytes"] == len(payload)
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize("valid_fallback", [True, False])
def test_update_retries_browser_url_when_github_asset_api_returns_metadata(tmp_path, monkeypatch, valid_fallback):
    # user:“用户说无法自动更新”+(GitHub 返回资产介绍而非安装包时，转备用地址；只接受校验通过的内容。)
    from contextlib import contextmanager
    from lamtools_core import distribution as dist
    from lamtools_core.update import installer

    api = "https://api.github.com/repos/Lam-Arc/LamTools/releases/assets/123"
    browser = "https://github.com/Lam-Arc/LamTools/releases/download/v1/Sunday_1.0.0_x64-setup.exe"
    payload = b"verified installer"
    attempts = []

    @contextmanager
    def stream(url, **kwargs):
        attempts.append(url)
        assert kwargs["timeout"] <= 30, "an unresponsive route must release the download worker"
        content = payload if url == browser and valid_fallback else b'{"name":"installer"}'

        class Response:
            headers = {"content-length": str(len(content))}

            def iter_bytes(self, *args):
                yield content

        yield Response()

    monkeypatch.setattr(dist, "route_candidates", lambda url: [{}])
    monkeypatch.setattr(dist, "stream_get", stream)
    monkeypatch.setenv("LAMTOOLS_UPDATE_DIR", str(tmp_path))
    monkeypatch.setattr(installer, "DEFAULT_CONNECTIONS", 1)
    monkeypatch.setattr(installer, "_VERIFIED", {})
    filename = "Sunday_1.0.0_x64-setup.exe"
    args = (api, hashlib.sha256(payload).hexdigest(), filename, browser)
    if valid_fallback:
        installer.download_update(*args)
        assert (tmp_path / filename).read_bytes() == payload
    else:
        with pytest.raises(installer.UpdateInstallError, match="摘要不一致"):
            installer.download_update(*args)
        assert not (tmp_path / filename).exists()
    assert attempts == [api, browser]
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.asyncio
async def test_update_download_prefers_the_public_binary_url(monkeypatch):
    # user:“用户说无法自动更新”+(匿名下载先直达公开安装包，API 下载地址仍可回退。)
    from unittest.mock import Mock
    from lamtools_core.update import operations

    browser = "https://github.com/Lam-Arc/LamTools/releases/download/v1/Sunday_1.0.0_x64-setup.exe"
    api = "https://api.github.com/repos/Lam-Arc/LamTools/releases/assets/123"
    checksum = "a" * 64
    monkeypatch.setattr(operations, "check_update", lambda: {
        "status": "update_available", "sha256": checksum,
        "download_url": browser, "api_download_url": api, "file_name": "Sunday_1.0.0_x64-setup.exe",
    })
    monkeypatch.setattr(operations, "progress_snapshot", lambda: {"state": "idle"})
    start = Mock(return_value={"state": "downloading"})
    monkeypatch.setattr(operations, "start_download", start)

    result = await operations.build_update_operation_catalog().execute("update.download", {})
    assert result.payload["ok"]
    start.assert_called_once_with(browser, checksum, "Sunday_1.0.0_x64-setup.exe", api)
