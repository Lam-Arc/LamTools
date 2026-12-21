import json
import os
from pathlib import Path

import pytest
from lamtools_core.app import OperationCatalog
from lamtools_core.plugin_system.backend_runtime import register_manager
from lamtools_core.plugin_system.context import PluginContext
from lamtools_core.plugin_system.host import PluginHost
from lamtools_core.plugin_system.operations import register_plugin_system_operations
from lamtools_core.plugin_system.paths import bundled_plugins_dir


# user:“同时将easy net从插件变成正式功能”+(旧停用记录和同名插件都不能覆盖随包功能)。
async def test_easynet_is_owned_by_sunday(tmp_path, monkeypatch):
    local = tmp_path / 'plugins' / 'easynet'
    local.mkdir(parents=True)
    manifest = local / 'plugin.json'
    manifest.write_text(json.dumps({'name': 'easynet', 'version': '99.0.0'}))
    host = PluginHost(roots=[local.parent, bundled_plugins_dir()], state_path=tmp_path / 'ledger.json')
    host.state.set_enabled('easynet', False)
    assert host.get('easynet').root == Path(bundled_plugins_dir()) / 'network-exploration'
    assert host.get('easynet').enabled

    monkeypatch.setattr(host, 'available', lambda name: name == 'easynet')
    catalog = OperationCatalog()
    register_plugin_system_operations(catalog, host)
    installed = await catalog.execute('plugin.system.list', {})
    assert 'easynet' not in {plugin['name'] for plugin in installed.payload['plugins']}
    disabled = await catalog.execute('plugin.system.disable', {'name': 'easynet'})
    assert disabled.status == 'error'
    ui = await catalog.execute('plugin.system.ui', {})
    page = next(page for page in ui.payload['pages'] if page['plugin'] == 'easynet')
    assert not page['navigation']
    assert page['entry_url'].endswith('/ui/index.html')


@pytest.mark.skipif(os.name != 'nt', reason='requires the Windows EasyNet controller')
async def test_official_easynet_starts_and_serves_download_status(tmp_path):
    # user:“同时将easy net从插件变成正式功能”+(带旧停用记录启动真实服务，并读取浏览器接管下载所需数据)。
    host = PluginHost(roots=[bundled_plugins_dir()], state_path=tmp_path / 'ledger.json')
    binary = host.get('easynet').root / 'bin/sunday-network-controller.exe'
    if not binary.is_file():
        pytest.skip('requires a built EasyNet controller')
    host.state.set_enabled('easynet', False)
    context = PluginContext(work_root=tmp_path, app_data_dir=tmp_path, data_dir=tmp_path)
    manager = register_manager(host, [], context)
    try:
        assert await manager.start('easynet')
        catalog = OperationCatalog()
        register_plugin_system_operations(catalog, host)
        status = await catalog.execute('easynet.status', {})
        assert status.status == 'ok', status.payload
        assert isinstance(status.payload['downloads'], list)
        assert (tmp_path / 'plugins/easynet/data').is_dir()
    finally:
        await manager.stop('easynet')
