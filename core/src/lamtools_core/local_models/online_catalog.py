"""Live public model directory. No local catalogue, no inference from model names."""
from __future__ import annotations

import asyncio
import re
from pathlib import PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlsplit

import httpx

from lamtools_core.config.network import httpx_client_kwargs

HF = "https://huggingface.co"
MS = "https://modelscope.cn"
PROVIDERS = ("huggingface", "modelscope")


def _repo(value: str) -> str:
    parts = value.split("/") if isinstance(value, str) else []
    if len(parts) != 2 or not all(parts) or any(p in (".", "..") for p in parts):
        raise ValueError("请输入完整的发布者/模型仓库名。")
    return "/".join(quote(p, safe="") for p in parts)


def _format(path: str) -> str | None:
    suffix = PurePosixPath(path).suffix.lower()
    return {".gguf": "GGUF", ".strata": "Strata", ".safetensors": "Safetensors", ".onnx": "ONNX",
            ".bin": "BIN", ".pt": "PyTorch", ".pth": "PyTorch"}.get(suffix)


def file_role(path, kind):
    # Explicit ancillary conventions from GGUF and the Strata publisher;
    # arbitrary community formats remain visible even when deployability is unknown.
    name=PurePosixPath(path).name.lower()
    if kind=="Strata" and any(part in name for part in ("-mtp","-vision")):
        return "companion"
    if kind=="GGUF" and any(part in name for part in ("-ple-","mmproj")):
        return "companion"
    if kind:
        return "model"
    return "companion"


async def revisions(provider,repo):
    path=_repo(repo)
    if provider=="huggingface":
        doc,_=await _get(f"{HF}/api/models/{path}/refs")
        return [{"name":row["name"],"revision":row["targetCommit"],"kind":kind}
                for kind,key in (("branch","branches"),("tag","tags")) for row in (doc.get(key) or [])]
    if provider=="modelscope":
        doc,_=await _get(f"{MS}/api/v1/models/{path}/revisions")
        refs=doc["Data"]["RevisionMap"]
        return [{"name":row["Revision"],"revision":row["Sha"],"kind":kind}
                for kind,key in (("branch","Branches"),("tag","Tags")) for row in (refs.get(key) or [])]
    raise ValueError("不支持此模型目录来源。")


def _context(*values: object) -> int | None:
    for value in values:
        if not isinstance(value, dict):
            continue
        for obj in (value.get("text_config"), value):
            if not isinstance(obj, dict):
                continue
            for key in ("max_position_embeddings", "context_length", "max_sequence_length"):
                n = obj.get(key)
                if isinstance(n, int) and not isinstance(n, bool) and n > 0:
                    return n
    return None


def _row(provider: str, value: dict) -> dict:
    repo = value.get("id") or value.get("modelId")
    if not isinstance(repo, str) or "/" not in repo:
        raise ValueError("模型目录返回的仓库信息无效。")
    base = HF if provider == "huggingface" else MS + "/models"
    return {"provider": provider, "repo": repo, "name": repo.split("/", 1)[1],
            "url": f"{base}/{_repo(repo)}", "downloads": value.get("downloads"),
            "likes": value.get("likes"), "tags": value.get("tags") or [],
            "license": value.get("license") or (value.get("cardData") or {}).get("license"),
            "gated": value.get("gated"), "updated": value.get("lastModified") or value.get("last_modified"),
            "nativeContext": _context(value.get("config"), value.get("gguf")),
            "revision": value.get("sha")}


async def _get(url: str, params: dict | None = None) -> tuple[object, httpx.Response]:
    # Metadata uses the same route as Easy Net; no anonymous direct bypass.
    async with asyncio.timeout(11), httpx.AsyncClient(**httpx_client_kwargs(url), timeout=8, follow_redirects=True) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        return response.json(), response


def _hf_cursor(response: httpx.Response) -> str | None:
    next_url = (response.links.get("next") or {}).get("url")
    if not next_url:
        return None
    return parse_qs(urlsplit(next_url).query).get("cursor", [None])[0]


async def search(provider: str, query: str, cursor: str | int | None = None, *, limit: int = 24) -> dict:
    limit = min(100, max(1, int(limit)))
    if provider == "huggingface":
        params = {"search": query, "limit": limit}
        if not query:
            params.update(sort="downloads",direction=-1)
        if cursor:
            params["cursor"] = str(cursor)
        data, response = await _get(HF + "/api/models", params)
        return {"items": [_row(provider, r) for r in data], "next": _hf_cursor(response)}
    if provider == "modelscope":
        page = int(cursor or 1)
        doc, _ = await _get(MS + "/openapi/v1/models", {"search": query, "page_number": page, "page_size": limit})
        data = doc["data"]
        return {"items": [_row(provider, r) for r in data["models"]],
                "next": page + 1 if page * limit < data["total_count"] else None}
    raise ValueError("不支持此模型目录来源。")


async def _optional_config(url: str, params: dict | None = None) -> dict:
    try:
        doc, _ = await _get(url, params)
        return doc if isinstance(doc, dict) else {}
    except (httpx.HTTPError, TimeoutError, ValueError, OSError):
        return {}


async def detail(provider: str, repo: str, revision: str | None = None) -> dict:
    path = _repo(repo)
    if provider == "huggingface":
        url = f"{HF}/api/models/{path}" + (f"/revision/{quote(revision, safe='')}" if revision else "")
        data, _ = await _get(url, {"blobs": "true"})
        rev = data["sha"]
        files = [{"path": x["rfilename"], "bytes": x.get("size"), "sha256": (x.get("lfs") or {}).get("sha256"),
                  "format": _format(x["rfilename"]), "role":file_role(x["rfilename"],_format(x["rfilename"])), "url": f"{HF}/{path}/resolve/{quote(rev, safe='')}/{quote(x['rfilename'], safe='/')}"}
                 for x in data.get("siblings", [])]
        config = (await _optional_config(f"{HF}/{path}/resolve/{quote(rev, safe='')}/config.json")
                  if any(f["path"] == "config.json" for f in files) else {})
        return {**_row(provider, data), "revision": rev, "files": files,
                "nativeContext": _context(config, data.get("config"), data.get("gguf"))}
    if provider == "modelscope":
        api = f"{MS}/api/v1/models/{path}"
        if revision is None or not re.fullmatch(r"[0-9a-fA-F]{40}",revision):
            refs, _ = await _get(api + "/revisions")
            refmap = refs["Data"]["RevisionMap"]
            branches = refmap.get("Branches") or []
            tags = refmap.get("Tags") or []
            if revision is None:
                selected = next((b for b in branches if b["Revision"] == "master"), branches[0] if branches else None)
            else:
                selected = next((b for b in (*branches,*tags) if b["Revision"]==revision or b["Sha"]==revision),None)
            if not selected:
                raise ValueError("无法将该仓库版本解析到固定提交，请使用具体版本或提交链接。")
            revision = selected["Sha"]
        metadata, tree = await asyncio.gather(_get(f"{MS}/openapi/v1/models/{path}"),
            _get(api + "/repo/files", {"Revision": revision, "Recursive": "true"}))
        doc = metadata[0]["data"]
        files = [{"path": x["Path"], "bytes": x.get("Size"), "sha256": x.get("Sha256"),
                  "format": _format(x["Path"]), "role":file_role(x["Path"],_format(x["Path"])), "url": f"{MS}/models/{path}/resolve/{quote(revision, safe='')}/{quote(x['Path'], safe='/')}"}
                 for x in tree[0]["Data"]["Files"] if x.get("Type") == "blob"]
        config = (await _optional_config(f"{MS}/models/{path}/resolve/{quote(revision, safe='')}/config.json")
                  if any(f["path"] == "config.json" for f in files) else {})
        return {**_row(provider, doc), "revision": revision, "files": files, "nativeContext": _context(config)}
    raise ValueError("不支持此模型目录来源。")


def resolve_link(link: str) -> dict:
    url = urlsplit(link)
    parts = [unquote(p) for p in url.path.strip("/").split("/")]
    if url.hostname in ("huggingface.co", "www.huggingface.co"):
        provider = "huggingface"
    elif url.hostname in ("modelscope.cn", "www.modelscope.cn"):
        provider = "modelscope"
        if parts[:1] == ["models"]:
            parts = parts[1:]
    else:
        raise ValueError("不是 Hugging Face 或 ModelScope 的模型链接。")
    if len(parts) < 2:
        raise ValueError("请输入完整模型仓库链接。")
    result = {"provider": provider, "repo": "/".join(parts[:2])}
    if len(parts) >= 4 and parts[2] in ("resolve", "blob", "tree", "file", "files"):
        result["revision"] = parts[3]
        if len(parts) > 4:
            result["file"] = "/".join(parts[4:])
    return result
