"""user:“目前市场就提供一个 QQ robot 和哔哩哔哩那个插件”+(固定官方目录、独立 GitHub 发布、宿主校验安装身份)。"""
from __future__ import annotations

import asyncio
import json
import re
import tempfile
import httpx
from pathlib import Path
from urllib.parse import urlsplit

from lamtools_core.distribution import get_json
from lamtools_core.update.checker import compare_versions

REPOSITORY = "Lam-Arc/Sunday-Plugins"
CATALOG_URL = f"https://github.com/{REPOSITORY}/releases/latest/download/catalog.json"
DESCRIPTIONS = {
    "qq-bot": {"title": "QQ robot", "category": "消息与协作", "description": "把 Sunday 接入 QQ 私聊与群聊，保留会话、审批续跑与文件投递。", "capabilities": ["QQ 私聊与群聊", "持久会话", "审批与文件投递"]},
    "bili-scroll": {"title": "刷B站", "category": "内容与信息", "description": "读取视频字幕、整理值得看的内容，生成日报并发送提醒。", "capabilities": ["视频与字幕检索", "每日内容简报", "消息提醒"]},
}


def validate_catalog(data):
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("plugins"), list):
        raise ValueError("插件市场目录格式无效")
    seen = set()
    for row in data["plugins"]:
        if not isinstance(row, dict) or row.get("id") not in DESCRIPTIONS or row["id"] in seen:
            raise ValueError("插件市场包含未知或重复插件")
        seen.add(row["id"])
        parsed = urlsplit(str(row.get("url") or ""))
        if parsed.scheme != "https" or parsed.netloc != "github.com" or not parsed.path.startswith(f"/{REPOSITORY}/releases/download/") or not parsed.path.endswith(".zip"):
            raise ValueError("插件安装包必须来自官方插件 GitHub Release")
        if not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256") or "")) or not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", str(row.get("version") or "")):
            raise ValueError("插件版本或摘要无效")
        # user:“注意一下插件市场，如果没有或者没做好的话给它做好”+(拒绝异常包大小，避免把无效发布项显示为可安装)。
        if type(row.get("size")) is not int or not 0 < row["size"] <= 256 * 1024 * 1024:
            raise ValueError("插件安装包大小无效")
    return data


def load_catalog():
    # user:“从 GitHub 等平台下载并安装”+(API 资产入口避免依赖 github.com 主站连通性，仍以同一发布包摘要校验)。
    try:
        release = get_json(f"https://api.github.com/repos/{REPOSITORY}/releases/latest")
        assets = {row["name"]: row for row in release.get("assets", [])}
        catalog_asset = assets["catalog.json"]
        catalog = validate_catalog(get_json(catalog_asset["url"], headers={"Accept": "application/octet-stream"}))
        for row in catalog["plugins"]:
            asset = assets.get(row["url"].rsplit("/", 1)[-1], {})
            api_url = str(asset.get("url") or "")
            if api_url.startswith(f"https://api.github.com/repos/{REPOSITORY}/releases/assets/"):
                row["api_url"] = api_url
        return catalog
    except (OSError, ValueError, KeyError, httpx.HTTPError):
        return validate_catalog(get_json(CATALOG_URL))


async def list_market(host):
    error = ""
    source = "github"
    cache = Path(host.state.path).parent / "plugin-market-cache.json"
    try:
        data = await asyncio.to_thread(load_catalog)
    except Exception as exc:
        error = str(exc)
        source = "cache"
        try:
            data = validate_catalog(json.loads(cache.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            data = {"plugins": []}
            source = "unavailable"
    else:
        # user:“注意一下插件市场，如果没有或者没做好的话给它做好”+(缓存是尽力保存；磁盘失败不能丢弃新目录，并发请求使用各自临时文件)。
        temporary = None
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache.parent, prefix="plugin-market-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, ensure_ascii=False)
            temporary.replace(cache)
        except OSError:
            pass
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    releases = {row["id"]: row for row in data["plugins"]}
    items = []
    for name, description in DESCRIPTIONS.items():
        installed = host.get(name)
        release = releases.get(name, {})
        version = release.get("version", "")
        items.append({**description, "id": name, "version": version, "installed_version": installed.version if installed else "",
                      "update_available": bool(installed and version and compare_versions(version, installed.version) > 0),
                      "installable": bool(release), "repository_url": f"https://github.com/{REPOSITORY}",
                      "release_url": f"https://github.com/{REPOSITORY}/releases/latest", "source": "GitHub"})
    return {"plugins": items, "source": source, "error": error}


async def _market_archive(host, row, transfers):
    from lamtools_core.distribution_tasks import fetch_distribution_asset, verified_asset

    digest, size = row["sha256"], row["size"]
    target = Path(host.state.path).parent.resolve() / "plugin-market-downloads" / digest / "package.zip"

    async def download(report):
        return await fetch_distribution_asset(
            row.get("api_url") or row["url"], target, digest, size, report,
            headers={"Accept": "application/octet-stream"},
            fallback_urls=(row["url"],) if row.get("api_url") else (),
        )

    path = await transfers.transfer({
        "source": "plugin", "kind": "market-package", "key": f"{row['id']}:{row['version']}",
        "title": f"{DESCRIPTIONS[row['id']]['title']} {row['version']}",
        "destination": str(target), "sha256": digest, "expected_bytes": size, "max_bytes": size,
    }, download)
    # A persisted "complete" row does not authorize unpacking a replaced file.
    if Path(path) != target or not await asyncio.to_thread(verified_asset, target, digest, size):
        raise ValueError("插件安装包校验失败，请重试下载。")
    return target


async def install_market_plugin(host, name, *, transfers=None):
    from .management import install_or_update
    if name not in DESCRIPTIONS:
        raise ValueError("市场未收录此插件")
    # Each action reloads the authoritative catalog; renderer-supplied URLs,
    # versions and checksums are never trusted.
    data = await asyncio.to_thread(load_catalog)
    row = next((row for row in data["plugins"] if row["id"] == name), None)
    if row is None:
        raise ValueError("暂时无法获取该插件的发布包，请刷新后重试")
    # user:“注意一下插件市场，如果没有或者没做好的话给它做好”+(旧目录不得降级用户已经安装的较新版本)。
    installed = host.get(name)
    if installed and compare_versions(row["version"], installed.version) < 0:
        raise ValueError("已安装的插件版本更新，无需降级；请刷新市场目录")
    if transfers is None:
        source = {"source": "url", "url": row.get("api_url") or row["url"],
                  "fallback_url": row["url"] if row.get("api_url") else "", "sha256": row["sha256"]}
    else:
        source = {"source": "zip", "path": str(await _market_archive(host, row, transfers))}
    return await install_or_update(host, {**source, "expected_name": name,
                                         "expected_version": row["version"], "no_downgrade": True},
                                   update=installed is not None)


def register_market_operations(catalog, host, *, transfers=None):
    from lamtools_core.app import OperationResult
    async def listing(request):
        return OperationResult(name=request.name, payload=await list_market(host))
    async def install(request):
        try:
            manager = transfers() if transfers else None
            result = await install_market_plugin(host, str(request.payload.get("name") or ""), transfers=manager)
            return OperationResult(name=request.name, payload=result)
        except Exception as exc:
            return OperationResult(name=request.name, status="error", payload={"error": str(exc)})
    catalog.register("plugin.market.list", listing, owner="plugin-system")
    catalog.register("plugin.market.install", install, owner="plugin-system")
