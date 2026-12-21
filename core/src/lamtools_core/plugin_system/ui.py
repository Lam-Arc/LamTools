"""UI declarations: styles, regions and the optional script entry.

user:“界面四档全开”+第 3 步只处理声明式的部分：样式文件、区域里的块和
按钮、可选的脚本入口。自绘入口和模块替换留到后面的步骤。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from pathlib import Path
from typing import Any

from .capabilities import CapabilityError
from .manifest import PluginManifest

VALID_REGIONS = (
    "appRail",
    "left",
    "titlebar",
    "main",
    "right",
    "composer",
    "composerSide",
    "message",
    "settings",
)

VALID_BLOCK_TYPES = ("text", "status", "metric", "list", "progress")


@dataclass(frozen=True)
class PluginUIAction:
    id: str
    title: str
    operation: str
    input_schema: dict[str, Any] = field(default_factory=dict)
    dangerous: bool = False
    mutates: bool = False
    plugin: str = ""


@dataclass(frozen=True)
class PluginUIBlock:
    type: str
    label: str = ""
    value: Any = None
    text: str = ""
    state: str = ""
    items: tuple[Any, ...] = ()
    detail: str = ""
    max: float | None = None


@dataclass(frozen=True)
class PluginUIRegion:
    region: str
    order: int = 50
    mode: str = ""
    replace: bool = False
    blocks: tuple[PluginUIBlock, ...] = ()
    actions: tuple[PluginUIAction, ...] = ()
    entry: Path | None = None
    plugin: str = ""


@dataclass(frozen=True)
class PluginUIMode:
    """A full-page mode: the host swaps the main surface for this plugin.

    user:“注册到模式切换，类似 study 和 workflow”+模式是插件声明的界面，
    组件本身仍由前端随包编译，后端只发描述。
    """

    id: str
    title: str
    entry: Path | None = None
    icon: str = ""
    order: int = 50
    capabilities: tuple[str, ...] | None = None
    tools: tuple[str, ...] = ()
    exclusive_tools: bool = False
    plugin: str = ""


@dataclass(frozen=True)
class PluginUIPage:
    """user:“支持一下”+(独立自绘页面可在分屏挂载，不接管主聊天模式)。"""
    id: str
    title: str
    entry: Path
    plugin: str
    order: int = 50
    navigation: bool = False
    file_extensions: tuple[str, ...] = ()


@dataclass(frozen=True)
class PluginWindowSpec:
    id: str
    title: str
    entry: Path
    width: int = 420
    height: int = 620
    plugin: str = ""
    root: Path | None = None


@dataclass(frozen=True)
class PluginUISpec:
    plugin: str
    styles: list["PluginAssetSpec"] = field(default_factory=list)
    regions: list[PluginUIRegion] = field(default_factory=list)
    script: "PluginAssetSpec | None" = None
    windows: list[PluginWindowSpec] = field(default_factory=list)
    modes: list[PluginUIMode] = field(default_factory=list)
    pages: list[PluginUIPage] = field(default_factory=list)


@dataclass(frozen=True)
class PluginAssetSpec:
    plugin: str
    root: Path
    path: Path


@dataclass
class UIAssembly:
    specs: dict[str, PluginUISpec] = field(default_factory=dict)
    regions: list[PluginUIRegion] = field(default_factory=list)
    styles: list[PluginAssetSpec] = field(default_factory=list)
    scripts: list[PluginAssetSpec] = field(default_factory=list)
    windows: list[PluginWindowSpec] = field(default_factory=list)
    modes: list[PluginUIMode] = field(default_factory=list)
    pages: list[PluginUIPage] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


def _asset(
    manifest: PluginManifest,
    value: Any,
    *,
    key: str,
    suffixes: tuple[str, ...],
) -> PluginAssetSpec:
    text = str(value or "").strip()
    if not text:
        raise CapabilityError(manifest.name, f"{key} path is empty")
    if not text.startswith("./"):
        raise CapabilityError(manifest.name, f"{key} path must start with './': {text}")
    candidate = (manifest.root / text[2:]).resolve()
    if not candidate.is_relative_to(manifest.root):
        raise CapabilityError(manifest.name, f"{key} path is outside the plugin root: {text}")
    if candidate.suffix.lower() not in suffixes:
        raise CapabilityError(
            manifest.name,
            f"{key} path must end with {' or '.join(suffixes)}: {text}",
        )
    if not candidate.is_file():
        raise CapabilityError(manifest.name, f"{key} file is missing: {text}")
    return PluginAssetSpec(plugin=manifest.name, root=manifest.root, path=candidate)


def _parse_block(raw: Any, plugin: str) -> PluginUIBlock:
    if not isinstance(raw, dict):
        raise CapabilityError(plugin, "ui block must be an object")
    block_type = str(raw.get("type") or "").strip()
    if block_type not in VALID_BLOCK_TYPES:
        raise CapabilityError(plugin, f"ui block type is not supported: {block_type or '(missing)'}")
    items_raw = raw.get("items")
    items: tuple[Any, ...] = ()
    if isinstance(items_raw, list):
        items = tuple(
            item
            for item in items_raw
            if isinstance(item, str) or isinstance(item, dict)
        )
    max_raw = raw.get("max")
    maximum: float | None = None
    if isinstance(max_raw, (int, float)) and not isinstance(max_raw, bool):
        maximum = float(max_raw)
    return PluginUIBlock(
        type=block_type,
        label=str(raw.get("label") or ""),
        value=raw.get("value"),
        text=str(raw.get("text") or ""),
        state=str(raw.get("state") or ""),
        items=items,
        detail=str(raw.get("detail") or ""),
        max=maximum,
    )


def _parse_action(raw: Any, plugin: str) -> PluginUIAction:
    if not isinstance(raw, dict):
        raise CapabilityError(plugin, "ui action must be an object")
    action_id = str(raw.get("id") or "").strip()
    operation = str(raw.get("operation") or "").strip()
    if not action_id:
        raise CapabilityError(plugin, "ui action is missing id")
    if not operation:
        raise CapabilityError(plugin, f"ui action '{action_id}' is missing operation")
    return PluginUIAction(
        id=action_id,
        title=str(raw.get("title") or action_id),
        operation=operation,
        input_schema=(
            raw.get("inputSchema")
            if isinstance(raw.get("inputSchema"), dict)
            else raw.get("input_schema")
            if isinstance(raw.get("input_schema"), dict)
            else {}
        ),
        dangerous=bool(raw.get("dangerous", False)),
        mutates=bool(raw.get("mutates", False)),
        plugin=plugin,
    )


def _parse_region(manifest: PluginManifest, raw: Any) -> PluginUIRegion:
    if not isinstance(raw, dict):
        raise CapabilityError(manifest.name, "ui region must be an object")
    region = str(raw.get("region") or "").strip()
    if region not in VALID_REGIONS:
        raise CapabilityError(
            manifest.name,
            f"ui region is not supported: {region or '(missing)'}",
        )
    order_raw = raw.get("order", 50)
    if isinstance(order_raw, bool) or not isinstance(order_raw, int):
        raise CapabilityError(manifest.name, f"ui region '{region}' order must be an integer")
    blocks_raw = raw.get("blocks")
    if blocks_raw is not None and not isinstance(blocks_raw, list):
        raise CapabilityError(manifest.name, f"ui region '{region}' blocks must be an array")
    actions_raw = raw.get("actions")
    if actions_raw is not None and not isinstance(actions_raw, list):
        raise CapabilityError(manifest.name, f"ui region '{region}' actions must be an array")
    entry: Path | None = None
    entry_raw = raw.get("entry")
    if entry_raw is not None:
        entry = _asset(
            manifest,
            entry_raw,
            key="ui region entry",
            suffixes=(".js", ".mjs", ".html"),
        ).path
    return PluginUIRegion(
        region=region,
        order=order_raw,
        mode=str(raw.get("mode") or "").strip(),
        replace=bool(raw.get("replace", False)),
        blocks=tuple(_parse_block(item, manifest.name) for item in (blocks_raw or [])),
        actions=tuple(_parse_action(item, manifest.name) for item in (actions_raw or [])),
        entry=entry,
        plugin=manifest.name,
    )


def _positive_int(plugin: str, value: Any, *, key: str, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise CapabilityError(plugin, f"ui window {key} must be a positive integer")
    return value


def _parse_mode(manifest: PluginManifest, raw: Any) -> PluginUIMode:
    if not isinstance(raw, dict):
        raise CapabilityError(manifest.name, "ui mode must be an object")
    mode_id = str(raw.get("id") or "").strip()
    if not mode_id or any(character.isspace() for character in mode_id):
        raise CapabilityError(manifest.name, "ui mode id must be one token")
    entry: Path | None = None
    if raw.get("entry") is not None:
        entry = _asset(
            manifest,
            raw.get("entry"),
            key=f"ui mode '{mode_id}' entry",
            suffixes=(".ts", ".tsx", ".js", ".mjs", ".vue", ".html"),
        ).path
    capabilities_raw = raw.get("capabilities")
    capabilities: tuple[str, ...] | None = None
    if isinstance(capabilities_raw, list):
        capabilities = tuple(
            str(item).strip() for item in capabilities_raw if str(item).strip()
        )
    tools_raw = raw.get("tools")
    tools = (
        tuple(str(item).strip() for item in tools_raw if str(item).strip())
        if isinstance(tools_raw, list)
        else ()
    )
    order_raw = raw.get("order", 50)
    if isinstance(order_raw, bool) or not isinstance(order_raw, int):
        raise CapabilityError(manifest.name, f"ui mode '{mode_id}' order must be an integer")
    return PluginUIMode(
        id=mode_id,
        title=str(raw.get("title") or mode_id),
        entry=entry,
        icon=str(raw.get("icon") or ""),
        order=order_raw,
        capabilities=capabilities,
        tools=tools,
        exclusive_tools=bool(raw.get("exclusiveTools", False)),
        plugin=manifest.name,
    )


def _parse_window(manifest: PluginManifest, raw: Any) -> PluginWindowSpec:
    if not isinstance(raw, dict):
        raise CapabilityError(manifest.name, "ui window must be an object")
    window_id = str(raw.get("id") or "").strip()
    if not window_id or any(character.isspace() for character in window_id):
        raise CapabilityError(manifest.name, "ui window id must be one token")
    entry = _asset(
        manifest,
        raw.get("entry"),
        key="ui window entry",
        suffixes=(".html",),
    ).path
    return PluginWindowSpec(
        id=window_id,
        title=str(raw.get("title") or window_id),
        entry=entry,
        width=_positive_int(manifest.name, raw.get("width"), key="width", default=420),
        height=_positive_int(manifest.name, raw.get("height"), key="height", default=620),
        plugin=manifest.name,
        root=manifest.root,
    )


def read_ui(manifest: PluginManifest) -> PluginUISpec:
    """Read the optional ``ui`` declaration; a missing section is an empty spec."""
    raw = manifest.raw.get("ui")
    if raw is None:
        return PluginUISpec(plugin=manifest.name)
    if not isinstance(raw, dict):
        raise CapabilityError(manifest.name, "ui must be an object")

    styles_raw = raw.get("styles")
    if styles_raw is not None and not isinstance(styles_raw, list):
        raise CapabilityError(manifest.name, "ui.styles must be an array")
    styles = [
        _asset(manifest, item, key="ui style", suffixes=(".css",))
        for item in (styles_raw or [])
    ]

    script: PluginAssetSpec | None = None
    if raw.get("script") is not None:
        script = _asset(
            manifest,
            raw.get("script"),
            key="ui script",
            suffixes=(".js", ".mjs"),
        )

    regions_raw = raw.get("regions")
    if regions_raw is not None and not isinstance(regions_raw, list):
        raise CapabilityError(manifest.name, "ui.regions must be an array")
    regions = [_parse_region(manifest, item) for item in (regions_raw or [])]

    windows_raw = raw.get("windows")
    if windows_raw is not None and not isinstance(windows_raw, list):
        raise CapabilityError(manifest.name, "ui.windows must be an array")
    windows = [_parse_window(manifest, item) for item in (windows_raw or [])]

    modes_raw = raw.get("modes")
    if modes_raw is not None and not isinstance(modes_raw, list):
        raise CapabilityError(manifest.name, "ui.modes must be an array")
    modes = [_parse_mode(manifest, item) for item in (modes_raw or [])]

    pages_raw = raw.get("pages", [])
    if not isinstance(pages_raw, list):
        raise CapabilityError(manifest.name, "ui.pages must be an array")
    pages = []
    ids: set[str] = set()
    for item in pages_raw:
        if not isinstance(item, dict):
            raise CapabilityError(manifest.name, "ui page must be an object")
        page_id = str(item.get("id") or "").strip()
        if not page_id or any(char.isspace() for char in page_id) or page_id in ids:
            raise CapabilityError(manifest.name, "ui page id must be a unique non-empty token")
        ids.add(page_id)
        order = item.get("order", 50)
        if isinstance(order, bool) or not isinstance(order, int):
            raise CapabilityError(manifest.name, "ui page order must be an integer")
        # user:“浏览器直接渲染”+(插件可提供文档入口，已有模块入口继续有效)。
        entry = _asset(manifest, item.get("entry"), key=f"ui page '{page_id}' entry", suffixes=(".js", ".mjs", ".html"))
        # user:“该修就修，不用停下”+(插件声明可打开的文件后缀；只接受后缀，不能包含路径)。
        extensions = item.get("fileExtensions", [])
        if (not isinstance(extensions, list) or len(extensions) > 32 or any(
            not isinstance(value, str) or not re.fullmatch(r"\.[a-zA-Z0-9][a-zA-Z0-9._+-]{0,63}", value)
            for value in extensions
        ) or len({value.lower() for value in extensions}) != len(extensions)):
            raise CapabilityError(manifest.name, f"ui page '{page_id}' fileExtensions must contain unique file suffixes")
        pages.append(PluginUIPage(id=page_id, title=str(item.get("title") or page_id), entry=entry.path,
                                  plugin=manifest.name, order=order, navigation=item.get("navigation") is True,
                                  file_extensions=tuple(value.lower() for value in extensions)))

    return PluginUISpec(
        plugin=manifest.name,
        styles=styles,
        regions=regions,
        script=script,
        windows=windows,
        modes=modes,
        pages=pages,
    )


def assemble_ui(manifests: list[PluginManifest]) -> UIAssembly:
    """Flatten enabled plugins' UI declarations with explicit errors."""
    assembly = UIAssembly()
    replaced: dict[str, str] = {}
    # user:“窗口 id 按插件命名空间”+两颗插件可以都叫 "main"，与模式 id 同规。
    window_owners: dict[tuple[str, str], str] = {}
    for manifest in manifests:
        if not manifest.enabled:
            continue
        try:
            spec = read_ui(manifest)
        except CapabilityError as exc:
            assembly.errors.append({"plugin": manifest.name, "error": exc.message})
            continue
        assembly.specs[manifest.name] = spec
        assembly.styles.extend(spec.styles)
        if spec.script is not None:
            assembly.scripts.append(spec.script)
        # Modes are keyed by plugin:id, so two plugins may both call their mode
        # "main" without a conflict.
        assembly.modes.extend(spec.modes)
        assembly.pages.extend(spec.pages)
        for region in spec.regions:
            if region.replace:
                owner = replaced.get(region.region)
                if owner is not None:
                    assembly.errors.append(
                        {
                            "plugin": manifest.name,
                            "error": f"region '{region.region}' is already replaced by plugin '{owner}'",
                        }
                    )
                    continue
                replaced[region.region] = manifest.name
            assembly.regions.append(region)
        for window in spec.windows:
            owner = window_owners.get((manifest.name, window.id))
            if owner is not None:
                assembly.errors.append(
                    {
                        "plugin": manifest.name,
                        "error": f"window '{window.id}' is already declared by plugin '{owner}'",
                    }
                )
                continue
            window_owners[(manifest.name, window.id)] = manifest.name
            assembly.windows.append(window)
    assembly.regions.sort(key=lambda item: (item.order, item.plugin, item.region))
    assembly.modes.sort(key=lambda item: (item.order, item.plugin, item.id))
    assembly.pages.sort(key=lambda item: (item.order, item.plugin, item.id))
    return assembly


__all__ = [
    "VALID_BLOCK_TYPES",
    "VALID_REGIONS",
    "PluginAssetSpec",
    "PluginUIAction",
    "PluginUIBlock",
    "PluginUIMode",
    "PluginUIPage",
    "PluginUIRegion",
    "PluginUISpec",
    "PluginWindowSpec",
    "UIAssembly",
    "assemble_ui",
    "read_ui",
]
