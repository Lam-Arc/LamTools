from pathlib import Path

from lamtools_core.app import OperationCatalog, OperationResult
from lamtools_core.plugin_system import PluginHost
from lamtools_core.plugin_system.assets import plugin_document_security_headers
from lamtools_core.plugin_system.manifest import load_manifest
from lamtools_core.plugin_system.operations import register_plugin_system_operations
from lamtools_core.plugin_system.ui import assemble_ui

EASYNET = Path(__file__).resolve().parents[1] / "src/lamtools_core/plugins/bundled/network-exploration"


# user:“包括内置的easy net插件页面”+(随包 EasyNet 声明 HTML，且文档资源与宿主 API 隔离)。
def test_easynet_declares_an_isolated_browser_document():
    manifest = load_manifest(EASYNET / "plugin.json")
    pages = assemble_ui([manifest]).pages
    assert any(page.entry == EASYNET / "ui/index.html" for page in pages)
    headers = plugin_document_security_headers("http://127.0.0.1:5298", "easynet")
    policy = headers["Content-Security-Policy"]
    assert "sandbox allow-scripts allow-downloads" in policy
    assert "allow-same-origin" not in policy
    assert "connect-src http://127.0.0.1:5298/api/core/plugin-system/easynet/assets/" in policy
    assert "form-action 'none'" in policy


async def test_html_document_catalog_only_exposes_operations_owned_by_easynet(tmp_path, monkeypatch):
    host = PluginHost(roots=[EASYNET.parent], state_path=tmp_path / "ledger.json")
    monkeypatch.setattr(host, "available", lambda name: name == "easynet")
    catalog = OperationCatalog()
    catalog.register("plugin-fixture.other", lambda req: OperationResult(name=req.name), owner="plugin:other")
    register_plugin_system_operations(catalog, host)
    result = await catalog.execute("plugin.system.ui", {})
    page = next(page for page in result.payload["pages"] if page["plugin"] == "easynet")
    assert page["entry_url"].endswith("/ui/index.html")
    assert "easynet.status" in page["operations"]
    assert "easynet.transfer.list" in page["operations"]
    assert "plugin-fixture.other" not in page["operations"]
    assert "plugin.system.operation.respond" not in page["operations"]
