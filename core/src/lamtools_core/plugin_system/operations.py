"""RPC operations for the redesigned plugin system.

user:“插件页能看到它”+先只暴露列表、启停和卸载，安装与能力装配在后续步骤接。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote

from lamtools_core.app import OperationCatalog, OperationRequest, OperationResult

from .agent import assemble_agents, resolve_agent_plan
from .capabilities import CapabilityError, assemble_capabilities
from .config_store import (
    ConfigError, read_config_snapshot, save_config_values,
)
from .host import EASYNET_ID, PluginHost
from .settings import read_config
from .ui import assemble_ui

OWNER = "plugin-system"


async def apply_plugin_enablement(
    host: PluginHost, name: str, enabled: bool
) -> tuple[bool, str]:
    """Flip the ledger, then start or stop the plugin backend."""
    from .management import set_enabled
    try:
        await set_enabled(host, name, enabled)
    except Exception as exc:
        return host.get(name) is not None, f"{type(exc).__name__}: {exc}"
    return True, ""



def _capability_summary(capabilities: Any) -> dict[str, list[str]]:
    if capabilities is None:
        return {
            "tools": [],
            "skills": [],
            "hooks": [],
            "mcp": [],
            "commands": [],
            "context": [],
        }
    return {
        "tools": [tool.name for tool in capabilities.tools],
        "skills": [skill.name for skill in capabilities.skills],
        "hooks": [f"{hook.event}:{hook.matcher}" for hook in capabilities.hooks],
        "mcp": [path.name for path in capabilities.mcp_files],
        "commands": [command.name for command in capabilities.commands],
        "context": [entry.file.name for entry in capabilities.context],
    }


def _plugin_payload(plugin: Any, assembly: Any = None) -> dict[str, Any]:
    payload = {
        "name": plugin.name,
        "version": plugin.version,
        "description": plugin.description,
        "enabled": plugin.enabled,
        "scope": plugin.scope,
        "root": str(plugin.root),
        "capabilities": _capability_summary(None),
    }
    if assembly is not None:
        capabilities = assembly.plugins.get(plugin.name)
        payload["capabilities"] = _capability_summary(capabilities)
        if capabilities is None:
            error = next(
                (
                    item["error"]
                    for item in assembly.errors
                    if item.get("plugin") == plugin.name
                ),
                "",
            )
            payload["capability_error"] = error
    return payload


def _asset_url(plugin: str, root: Path | None, path: Path | None) -> str:
    if root is None or path is None:
        return ""
    try:
        relative = path.relative_to(root).as_posix()
    except ValueError:
        return ""
    return (
        f"/api/core/plugin-system/{quote(plugin, safe='')}"
        f"/assets/{quote(relative, safe='/')}"
    )


def _block_payload(block: Any) -> dict[str, Any]:
    payload = {
        "type": block.type,
        "label": block.label,
        "value": block.value,
        "text": block.text,
        "state": block.state,
        "items": list(block.items),
        "detail": block.detail,
    }
    if block.max is not None:
        payload["max"] = block.max
    return payload


def _action_payload(action: Any) -> dict[str, Any]:
    return {
        "id": action.id,
        "title": action.title,
        "operation": action.operation,
        "input_schema": action.input_schema,
        "dangerous": action.dangerous,
        "mutates": action.mutates,
    }


def _region_payload(region: Any, roots: dict[str, Path]) -> dict[str, Any]:
    return {
        "plugin": region.plugin,
        "region": region.region,
        "order": region.order,
        "mode": region.mode,
        "replace": region.replace,
        "blocks": [_block_payload(block) for block in region.blocks],
        "actions": [_action_payload(action) for action in region.actions],
        "entry_url": _asset_url(region.plugin, roots.get(region.plugin), region.entry),
    }


def _agent_payload(agent: Any) -> dict[str, Any]:
    return {
        "plugin": agent.plugin,
        "scope": agent.scope,
        "mode": agent.mode,
        "prompt": agent.prompt_text,
        "tools": list(agent.tools) if agent.tools is not None else None,
        "approval": agent.approval,
        "context": [str(path) for path in agent.context],
        "exclusive_tools": agent.exclusive_tools,
    }


def register_plugin_system_operations(catalog: OperationCatalog, host: PluginHost) -> None:
    """Register the preview surface used by the plugin page."""
    # user:“插件页再加上插件市场的界面”+(市场和已安装插件共用宿主操作目录)。
    from .market import register_market_operations
    register_market_operations(
        catalog, host, transfers=lambda: getattr(host, "_pinned_transfer_manager", None),
    )

    async def list_plugins(request: OperationRequest) -> OperationResult:
        del request
        # user:“同时将easy net从插件变成正式功能”+(只在插件管理中列出可管理的插件)。
        plugins = [plugin for plugin in host.discover() if plugin.name != EASYNET_ID]
        assembly = assemble_capabilities(plugins)
        return OperationResult(
            name="plugin.system.list",
            payload={
                "plugins": [{**_plugin_payload(plugin, assembly), "id": plugin.name,
                             "available": host.available(plugin.name),
                             "backend": getattr(host, "backend_manager", None).status(plugin.name) if getattr(host, "backend_manager", None) else {"state": "not_loaded", "available": host.available(plugin.name)}} for plugin in plugins],
                "errors": list(host.errors),
                "capability_errors": list(assembly.errors),
            },
        )

    async def list_presets(request: OperationRequest) -> OperationResult:
        """List host-owned agent presets for settings UIs and tooling."""
        manager = getattr(host, "backend_manager", None)
        context = getattr(manager, "context", None)
        registry = context.service("agent_presets") if context is not None else None
        if registry is None:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "agent preset registry is not available"},
            )
        return OperationResult(
            name=request.name,
            payload={
                "default": registry.default_id,
                "presets": [
                    {
                        "id": preset.id,
                        "title": preset.title,
                        "description": preset.description,
                        "mode": preset.mode,
                        "tools": list(preset.tools),
                        "model": preset.model,
                        "plugin": preset.plugin,
                        "metadata": dict(preset.metadata),
                    }
                    for preset in registry.list()
                ],
            },
        )

    async def list_ui(request: OperationRequest) -> OperationResult:
        del request
        manifests = host.runtime_manifests()
        assembly = assemble_ui(manifests)
        roots = {manifest.name: manifest.root for manifest in manifests}
        # user:“浏览器直接渲染”+(HTML 页面只能通过宿主调用本插件已登记的操作)。
        page_operations: dict[str, list[str]] = {}
        if any(page.entry.suffix.lower() == ".html" for page in assembly.pages):
            for name in catalog.registered():
                owner = catalog.owner_of(name)
                if owner.startswith("plugin:"):
                    page_operations.setdefault(owner.removeprefix("plugin:"), []).append(name)
        return OperationResult(
            name="plugin.system.ui",
            payload={
                "styles": [
                    {"plugin": asset.plugin, "url": _asset_url(asset.plugin, asset.root, asset.path)}
                    for asset in assembly.styles
                ],
                "scripts": [
                    {"plugin": asset.plugin, "url": _asset_url(asset.plugin, asset.root, asset.path)}
                    for asset in assembly.scripts
                ],
                "regions": [_region_payload(region, roots) for region in assembly.regions],
                # user:“支持一下”+(只发布已启用插件的页面标识和受控资源地址)。
                "pages": [
                    {"plugin": page.plugin, "id": page.id, "title": page.title, "order": page.order, "navigation": page.navigation,
                     "version": next(manifest.version for manifest in manifests if manifest.name == page.plugin),
                     "entry_url": _asset_url(page.plugin, roots.get(page.plugin), page.entry), "file_extensions": list(page.file_extensions),
                     **({"operations": page_operations.get(page.plugin, [])} if page.entry.suffix.lower() == ".html" else {})}
                    for page in assembly.pages
                ],
                "windows": [
                    {
                        "plugin": window.plugin,
                        "id": window.id,
                        "title": window.title,
                        "url": _asset_url(window.plugin, window.root, window.entry),
                        "width": window.width,
                        "height": window.height,
                    }
                    for window in assembly.windows
                ],
                # user:“注册到模式切换，类似 study 和 workflow”+模式描述和旧
                # 插件同形，前端沿用同一张加载表，后端只负责声明。
                "modes": [
                    {
                        "pluginId": mode.plugin,
                        "plugin": mode.plugin,
                        "id": mode.id,
                        "title": mode.title,
                        "entry": str(mode.entry or ""),
                        "entry_url": _asset_url(
                            mode.plugin, roots.get(mode.plugin), mode.entry
                        ),
                        "icon": mode.icon,
                        "order": mode.order,
                        "tools": list(mode.tools),
                        "enabled": True,
                        **(
                            {"capabilities": list(mode.capabilities)}
                            if mode.capabilities is not None
                            else {}
                        ),
                    }
                    for mode in assembly.modes
                ],
                "errors": list(assembly.errors),
            },
        )

    async def get_agent(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        assembly = assemble_agents(host.runtime_manifests())
        plan = resolve_agent_plan(
            assembly.agents,
            active_mode=str(payload.get("active_mode") or ""),
            session_plugin=str(payload.get("session_plugin") or "") or None,
        )
        return OperationResult(
            name="plugin.system.agent",
            payload={
                "agents": [_agent_payload(agent) for agent in assembly.agents],
                "plan": (
                    {"source": plan.source, **_agent_payload(plan.agent)}
                    if plan is not None
                    else None
                ),
                "errors": list(assembly.errors),
            },
        )

    async def install_plugin(request: OperationRequest) -> OperationResult:
        from .management import install_or_update
        try:
            result = await install_or_update(host, request.payload)
            return OperationResult(name=request.name, payload=result)
        except Exception as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})

    async def update_plugin(request: OperationRequest) -> OperationResult:
        from .management import install_or_update
        try:
            result = await install_or_update(host, request.payload, update=True)
            return OperationResult(name=request.name, payload=result)
        except Exception as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})

    async def config_get(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        name = str(payload.get("name") or "").strip()
        if not name:
            return OperationResult(
                name=request.name, status="error", payload={"error": "name is required"}
            )
        manifest = host.get(name)
        if manifest is None:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": f"plugin '{name}' is not installed"},
            )
        try:
            spec = read_config(manifest)
        except CapabilityError as exc:
            return OperationResult(
                name=request.name, status="error", payload={"error": exc.message}
            )
        # user:“内置插件配置走共享数据目录”+打包态 bundled 目录只读，
        # 值落在 {data_dir}/plugins/<name>.jsonc（与核心读取方同一处）。
        # user:“宿主能力补齐和接口完善与文档更新”+(管理入口和插件读取同一快照/路径/修订，不把 JSONC 或坏文件当作空配置)。
        try:
            snapshot = read_config_snapshot(manifest, data_dir=Path(host.state.path).parent)
        except ConfigError as error:
            return OperationResult(name=request.name, status="error", payload={"error": str(error), "code": error.code})
        values, config_file = snapshot.values, snapshot.path
        return OperationResult(
            name=request.name,
            payload={
                "name": name,
                "version": manifest.version,
                "description": manifest.description,
                "config": values,
                "revision": snapshot.revision,
                "validation_level": snapshot.validation.level,
                "validation_problems": list(snapshot.validation.problems),
                # user:“缺一个方式告诉模型配置在哪”+路径随读取一起返回，
                # agent 不必再猜副本位置。
                "path": str(config_file),
                "schema": snapshot.schema,
                "has_schema": spec.schema is not None,
                # user:“每一个插件都应该有配置面板”+自定义面板按插件自己的脚本
                # 挂载，没有脚本时前端用默认表单；两种情况身份信息都由宿主补。
                # user:“该重建就重建”+(后端失败时仍能用默认表单修复配置)。
                "panel_url": _asset_url(name, manifest.root, spec.panel) if host.available(name) else None,
                "has_panel": spec.panel is not None and host.available(name),
            },
        )

    async def config_update(request: OperationRequest) -> OperationResult:
        payload = request.payload if isinstance(request.payload, dict) else {}
        name = str(payload.get("name") or "").strip()
        if not name:
            return OperationResult(
                name=request.name, status="error", payload={"error": "name is required"}
            )
        manifest = host.get(name)
        if manifest is None:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": f"plugin '{name}' is not installed"},
            )
        values = payload.get("config")
        if not isinstance(values, dict):
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": "config must be an object"},
            )
        try:
            saved = save_config_values(manifest, values, data_dir=Path(host.state.path).parent,
                                       expected_revision=payload.get("expected_revision"))
        except ConfigError as error:
            return OperationResult(name=request.name, status="error", payload={"error": str(error), "code": error.code})
        path = saved.snapshot.path
        return OperationResult(
            name=request.name,
            payload={"name": name, "saved": True, "path": str(path), "revision": saved.snapshot.revision,
                     "applied": False, "requires_reload": True},
        )

    async def set_enabled(request: OperationRequest, enabled: bool) -> OperationResult:
        name = str(request.payload.get("name") or "").strip()
        if not name:
            return OperationResult(
                name=request.name, status="error", payload={"error": "name is required"}
            )
        # user:“插件可以有自己的后端”+开关插件时同步启停后端，工具面和
        # 后台任务一起回来或一起消失。
        changed, backend_error = await apply_plugin_enablement(host, name, enabled)
        if not changed:
            return OperationResult(
                name=request.name,
                status="error",
                payload={"error": f"plugin {chr(39)}{name}{chr(39)} is not installed"},
            )
        payload_out: dict[str, Any] = {"name": name, "enabled": enabled}
        payload_out["available"] = host.available(name)
        # user:“该重建就重建”+(模块覆盖和界面脚本的开关需要提示重启边界)。
        manifest = host.get(name)
        payload_out["restart_required"] = bool(manifest and (manifest.raw.get("overrides") or manifest.raw.get("ui")))
        if backend_error:
            payload_out["backend_error"] = payload_out["error"] = backend_error
        manager = getattr(host, "backend_manager", None)
        if manager:
            payload_out["backend"] = manager.status(name)
        return OperationResult(name=request.name, status="error" if backend_error else "ok", payload=payload_out)

    async def enable_plugin(request: OperationRequest) -> OperationResult:
        return await set_enabled(request, True)

    async def disable_plugin(request: OperationRequest) -> OperationResult:
        return await set_enabled(request, False)

    async def uninstall_plugin(request: OperationRequest) -> OperationResult:
        name = str(request.payload.get("name") or "").strip()
        if not name:
            return OperationResult(
                name=request.name, status="error", payload={"error": "name is required"}
            )
        from .management import uninstall
        try:
            result = await uninstall(host, name, keep_data=bool(request.payload.get("keep_data", True)))
            return OperationResult(name=request.name, payload=result)
        except Exception as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})

    async def reload_plugin(request: OperationRequest) -> OperationResult:
        """Stop, unload and reload one plugin's code without restarting Core.

        user:“该做就做”+(改插件代码后显式重载；模块缓存、后端实例和操作
        目录一起换代，不要求用户重启整个应用)。
        """
        name = str(request.payload.get("name") or "").strip()
        if not name:
            return OperationResult(name=request.name, status="error", payload={"error": "name is required"})
        manifest = host.get(name)
        if manifest is None:
            return OperationResult(name=request.name, status="error", payload={"error": f"plugin '{name}' is not installed"})
        if not manifest.enabled:
            return OperationResult(name=request.name, status="error", payload={"error": f"plugin '{name}' is disabled"})
        manager = getattr(host, "backend_manager", None)
        if manager is None:
            return OperationResult(name=request.name, status="error", payload={"error": "plugin supervisor is not available"})

        # user:“该修修 如果是架构问题就重构”+(RPC 只负责结果转换，重载统一交给生命周期管理)。
        from .management import reload
        try:
            return OperationResult(name=request.name, payload=await reload(host, name))
        except Exception as exc:
            return OperationResult(name=request.name, status="error", payload={
                "error": f"{type(exc).__name__}: {exc}", "backend": manager.status(name),
            })

    catalog.register("plugin.system.list", list_plugins, owner=OWNER)
    catalog.register("plugin.system.ui", list_ui, owner=OWNER)
    catalog.register("plugin.system.agent", get_agent, owner=OWNER)
    catalog.register("plugin.system.install", install_plugin, owner=OWNER)
    catalog.register("plugin.system.update", update_plugin, owner=OWNER)
    catalog.register("plugin.system.config.get", config_get, owner=OWNER)
    catalog.register("plugin.system.config.update", config_update, owner=OWNER)
    catalog.register("plugin.system.enable", enable_plugin, owner=OWNER)
    catalog.register("plugin.system.disable", disable_plugin, owner=OWNER)
    catalog.register("plugin.system.reload", reload_plugin, owner=OWNER)
    catalog.register("plugin.system.presets.list", list_presets, owner=OWNER)
    catalog.register("plugin.system.uninstall", uninstall_plugin, owner=OWNER)

    async def behavior_table(request: OperationRequest) -> OperationResult:
        # user:“行为表插件页可查”+条目要么是可替换模块，要么是内核。
        payload_in = request.payload if isinstance(request.payload, dict) else {}
        from .behavior_table import build_behavior_table, query_behavior_table
        from .import_map import frontend_dir

        table = build_behavior_table(frontend_dir())
        term = str(payload_in.get("query") or "").strip()
        items = query_behavior_table(table, term) if term else []
        return OperationResult(
            name=request.name,
            payload={
                "counts": table["counts"],
                "entries": items[:100],
                "total_matches": len(items),
            },
        )

    catalog.register("plugin.system.behavior", behavior_table, owner=OWNER)
    # user:“插件自己也提供操作”+v2 插件在 operations.jsonc 里声明的 RPC 面
    # 在启动时挂进来，禁用插件后这些操作自动不可用。
    from .operation_bridge import register_plugin_operations

    register_plugin_operations(catalog, host)


__all__ = ["OWNER", "register_plugin_system_operations"]
