from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from lamtools_core.tool import ToolSpec
from lamtools_core.tool.mcp_tools import clean_mcp_arguments, format_mcp_result

from .client import MCPClient, encode_mcp_tool_name, safe_name
from .config import load_mcp_server_configs, unique_mcp_servers
from .schemas import MCPServerConfig, MCPTool

logger = logging.getLogger(__name__)

ConfigLoader = Callable[[str | Path], list[MCPServerConfig]]


@dataclass(frozen=True)
class _ServerBinding:
    config: MCPServerConfig
    owner: str | None
    generation: int
    declared_tools: dict[str, str]


class MCPToolRegistry:
    def __init__(
        self,
        work_root: str | Path,
        *,
        config_files: list[Path | str] | tuple[Path | str, ...] | None = None,
        config_loader: ConfigLoader | None = None,
        plugin_host: Any = None,
    ) -> None:
        self.work_root = Path(work_root)
        self.config_files = tuple(Path(item) for item in config_files or ())
        self.config_loader = config_loader
        self.plugin_host = plugin_host
        self._resource_closers = {}
        self._bindings: dict[str, _ServerBinding] | None = None
        self._declaration_errors: dict[str, str] = {}
        self._clients: dict[str, MCPClient] = {}
        self._tools_by_name: dict[str, MCPTool] = {}
        # user:“MCP 列表空”+(向调用方保留启动失败原因，区分未配置与连接失败)。
        self.load_errors: dict[str, str] = {}

    @property
    def server_names(self) -> list[str]:
        return list(self._clients.keys())

    @property
    def tools(self) -> list[MCPTool]:
        return list(self._tools_by_name.values())

    def tool_summary(self, server_name: str) -> str:
        tools = [t for t in self._tools_by_name.values() if t.server == server_name]
        if not tools:
            available = self.server_names
            return (
                f"MCP server '{server_name}' not found. "
                f"Available servers: {', '.join(available) if available else 'none'}"
            )
        lines = [f"[MCP:{server_name}] {len(tools)} tools available:"]
        for tool in tools:
            desc = str(tool.description or tool.name).strip()
            lines.append(f"  {tool.function_name} — {desc}")
        return "\n".join(lines)

    def _config_snapshot(self) -> dict[str, _ServerBinding]:
        if self._bindings is not None:
            return self._bindings
        configs = self.config_loader(self.work_root) if self.config_loader else load_mcp_server_configs(
            self.work_root, config_files=self.config_files,
        )
        admitted, errors = unique_mcp_servers(list(configs))
        manager = getattr(self.plugin_host, "backend_manager", None)
        manifests = sorted(self.plugin_host.discover(), key=lambda m: len(m.root.parts), reverse=True) if self.plugin_host is not None else []
        bindings: dict[str, _ServerBinding] = {}
        for key, config in admitted.items():
            config = config.model_copy(deep=True)
            source = Path(config.source_file) if config.source_file else None
            owner = next((m.name for m in manifests if source is not None and source.is_relative_to(m.root.resolve())), None)
            generation = manager.generation.get(owner, 0) if manager and owner else 0
            declared_tools = {encode_mcp_tool_name(config.name, raw): raw for raw in config.tool_levels}
            if len(declared_tools) != len(config.tool_levels) or any(not raw.strip() for raw in config.tool_levels):
                errors[key] = "同一服务器有名称冲突的工具权限声明"
                continue
            bindings[key] = _ServerBinding(config, owner, generation, declared_tools)
        self._declaration_errors = errors
        self._bindings = bindings
        return bindings

    def level_for_tool(self, name: str, arguments: dict[str, Any]) -> int:
        public = name.split("__", 2)
        if len(public) != 3 or public[0] != "mcp":
            return 3
        bindings = self._config_snapshot()
        if public[1] in self._declaration_errors:
            return 0
        binding = bindings.get(public[1])
        if binding is None:
            return 3
        tool = self.resolve(name)
        raw = tool.name if tool is not None else binding.declared_tools.get(name)
        return binding.config.level_for_tool(raw or "", arguments)

    def load_error_for(self, name: str) -> str | None:
        public = name.split("__", 2)
        if len(public) != 3 or public[0] != "mcp":
            return None
        self._config_snapshot()
        return self.load_errors.get(name) or self._declaration_errors.get(public[1]) or self.load_errors.get(public[1])

    async def load(self, *, server_names: set[str] | None = None) -> None:
        # Admission and execution deliberately share this immutable-by-convention snapshot.
        bindings = self._config_snapshot()
        await self._release_connections()
        self.load_errors.update(self._declaration_errors)
        manager = getattr(self.plugin_host, "backend_manager", None)
        for key, binding in bindings.items():
            config, owner = binding.config, binding.owner
            if server_names is not None and config.name not in server_names and key not in server_names:
                continue
            if owner and not self.plugin_host.available(owner):
                self.load_errors[key] = "所属插件当前不可用"
                continue
            client = MCPClient(config)

            async def register():
                if owner and manager and manager.generation.get(owner, 0) != binding.generation:
                    raise RuntimeError("插件已更新，需要重新打开 MCP 工具")
                await client.start()
                grouped: dict[str, list[MCPTool]] = {}
                for tool in await client.list_tools():
                    if tool.server == config.name and tool.function_name == encode_mcp_tool_name(config.name, tool.name):
                        grouped.setdefault(tool.function_name, []).append(tool)
                self._clients[config.name] = client
                for name, matches in grouped.items():
                    raw = binding.declared_tools.get(name)
                    if len(matches) != 1 or (raw is not None and raw != matches[0].name):
                        self.load_errors[name] = "工具名冲突或与权限声明的原名不一致"
                        continue
                    self._tools_by_name[name] = matches[0]
                if owner and manager:
                    close = self._resource_closers.setdefault(owner, partial(self.close_plugin, owner))
                    manager.own_resource(owner, close)

            try:
                if owner and manager:
                    async with manager.lease(owner):
                        await register()
                else:
                    await register()
            except BaseException as exc:
                # Keep an unconfirmed client available for this registry's shutdown retry.
                self._clients[config.name] = client
                self._tools_by_name = {name: tool for name, tool in self._tools_by_name.items() if tool.server != config.name}
                try:
                    await self._close_clients({config.name})
                except Exception:
                    if owner and manager:
                        close = self._resource_closers.setdefault(owner, partial(self.close_plugin, owner))
                        manager.own_resource(owner, close)
                if not isinstance(exc, Exception):
                    raise
                executable = Path(config.command).name or "configured executable"
                self.load_errors[key] = f"MCP server {config.name} could not start {executable} ({type(exc).__name__})"
                logger.warning("MCP server %s load failed (%s)", config.name, type(exc).__name__)

    async def close_plugin(self, plugin):
        names = {binding.config.name for binding in (self._bindings or {}).values() if binding.owner == plugin}
        self._tools_by_name = {key: tool for key, tool in self._tools_by_name.items() if tool.server not in names}
        await self._close_clients(names)

    async def _close_clients(self, names: set[str]) -> None:
        failed = []
        for name in sorted(names):
            client = self._clients.get(name)
            if client is None:
                continue
            try:
                await client.close()
            except Exception as exc:
                failed.append(name)
                logger.warning("MCP client shutdown not confirmed (%s)", type(exc).__name__)
            else:
                if self._clients.get(name) is client:
                    self._clients.pop(name, None)
        if failed:
            # A plugin owner can retry the original handle; do not report it gone.
            raise RuntimeError(f"{len(failed)} MCP connection(s) still need cleanup")

    async def _release_connections(self) -> None:
        self.load_errors.clear()
        self._tools_by_name.clear()
        await self._close_clients(set(self._clients))
        manager = getattr(self.plugin_host, "backend_manager", None)
        if manager:
            for owner, close in self._resource_closers.items():
                manager.resources.get(owner, set()).discard(close)

    async def close(self) -> None:
        await self._release_connections()
        self._bindings = None
        self._declaration_errors = {}


    def tool_specs(self) -> list[ToolSpec]:
        # Compatibility API for SDK consumers; model toolboxes no longer use these schemas.
        from lamtools_core.tool.default_toolbox import DEFAULT_OUTPUT_SCHEMA, strict_tool_schema
        specs: list[ToolSpec] = []
        for tool in self.tools:
            if tool.permission == "hard_block":
                continue
            schema = tool.input_schema or {"type": "object", "properties": {}}
            if schema.get("type") != "object":
                schema = {"type": "object", "properties": {}}
            specs.append(
                ToolSpec(
                    name=tool.function_name,
                    description=f"[MCP:{tool.server}] {tool.description or tool.name}",
                    input_schema=strict_tool_schema(schema),
                    output_schema=DEFAULT_OUTPUT_SCHEMA,
                    permission=tool.permission,
                    metadata={"category": "mcp", "display": {"card": "tool", "default_collapsed": True}},
                )
            )
        return specs

    def tool_definitions(self) -> list[dict[str, Any]]:
        definitions: list[dict[str, Any]] = []
        for spec in self.tool_specs():
            definitions.append(
                {
                    "type": "function",
                    "function": {
                        "name": spec.name,
                        "description": spec.description,
                        "strict": True,
                        "parameters": spec.input_schema,
                    },
                }
            )
        return definitions

    def resolve(self, tool_name: str) -> MCPTool | None:
        return self._tools_by_name.get(tool_name)

    async def call(self, tool_name: str, arguments: dict[str, Any]) -> str:
        tool = self.resolve(tool_name)
        if tool is None:
            return f"MCP TOOL ERROR: unknown tool {tool_name}"
        if tool.permission == "hard_block":
            return f"MCP TOOL ERROR: tool {tool_name} is hard-blocked"
        binding = self._config_snapshot().get(safe_name(tool.server))
        client = self._clients.get(tool.server)
        if binding is None or client is None or client.config is not binding.config:
            return f"MCP TOOL ERROR: server {tool.server} is not connected"
        if self.level_for_tool(tool_name, arguments) == 0:
            return f"MCP TOOL ERROR: operation {tool_name} is hard-blocked"
        clean_args = clean_mcp_arguments(arguments)
        params = {"name": tool.name, "arguments": clean_args}
        try:
            owner = binding.owner
            manager = getattr(self.plugin_host, "backend_manager", None)
            if owner and manager:
                async with manager.lease(owner):
                    if manager.generation.get(owner, 0) != binding.generation or self._clients.get(tool.server) is not client:
                        return "MCP TOOL ERROR: plugin was updated; reload this server"
                    result = await client.request_current("tools/call", params)
            else:
                result = await client.request_current("tools/call", params)
        except Exception as exc:
            return f"MCP TOOL ERROR: {tool.server}.{tool.name}: {exc}"
        return format_mcp_result(result)

