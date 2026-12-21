"""Resolve a plugin asset path for the same-origin asset route.

user:“样式注入主界面”+插件目录里的 CSS 和图片要能以 URL 加载，但不能越出
插件根，也不能从一个已禁用的插件里取文件。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from .host import PluginHost

MEDIA_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}


def resolve_plugin_asset(
    host: PluginHost,
    plugin_name: str,
    asset_path: str,
) -> Path | None:
    """Return the file to serve, or ``None`` when the request must 404.

    The plugin must be installed and enabled in the new ledger; the resolved
    path must stay inside that plugin's root.
    """
    plugin = host.get(plugin_name)
    if plugin is None or not host.available(plugin_name):
        return None
    root = plugin.root.resolve()
    target = (root / asset_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        return None
    return target


def media_type_for(path: Path) -> str:
    return MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


# user:“插件页面的自由开发和使用（浏览器直接渲染）”+(HTML 可以加载同插件的资源，系统操作经宿主转发)。
def plugin_document_security_headers(origin: str, plugin_name: str) -> dict[str, str]:
    assets = f"{origin}/api/core/plugin-system/{quote(plugin_name, safe='')}/assets/"
    policy = (
        "sandbox allow-scripts allow-downloads; default-src 'none'; base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors http://127.0.0.1:* http://localhost:* tauri://localhost http://tauri.localhost; "
        f"script-src {assets} 'unsafe-inline'; style-src {assets} 'unsafe-inline'; "
        f"connect-src {assets}; img-src {assets} data: blob:; "
        f"media-src {assets} blob:; font-src {assets} data:; worker-src {assets} blob:"
    )
    return {"Content-Security-Policy": policy}


def headers_for_plugin_asset(
    host: PluginHost, plugin_name: str, path: Path, origin: str, *, document: bool = False,
) -> dict[str, str]:
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if path.suffix.lower() != ".html":
        return headers
    if not document:
        from .capabilities import CapabilityError
        from .ui import read_ui

        manifest = host.get(plugin_name)
        try:
            ui = read_ui(manifest) if manifest is not None else None
        except CapabilityError:
            ui = None
        if ui is not None and any(window.entry == path for window in ui.windows) and not any(
            page.entry == path for page in ui.pages
        ):
            # Retain the existing explicit native window contract. A document
            # must not become a trusted window merely by changing its URL.
            return headers
    headers.update(plugin_document_security_headers(origin, plugin_name))
    return headers


__all__ = ["MEDIA_TYPES", "headers_for_plugin_asset", "media_type_for", "plugin_document_security_headers", "resolve_plugin_asset"]
