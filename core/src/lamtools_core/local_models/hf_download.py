"""Anonymous public Hugging Face downloads with pinned file identity and a bounded transfer."""
# (只读公开元数据，下载由用户点击触发；固定地址和哈希，失败不覆盖任何原文件。)
from __future__ import annotations

import asyncio
import hashlib
import logging
from email.utils import parsedate_to_datetime
import math
import time
import json
import os
from pathlib import Path
import tempfile
from typing import Callable
from weakref import WeakValueDictionary

import httpx

from lamtools_core.config.network import httpx_client_kwargs
from lamtools_core.distribution import asset_client

from .file_verification import Verification, stamp_path, verify_file
from .hub import Model, destination
from .speech_download import fetch_pinned, partial_file, partial_size


_HOST = "huggingface.co"
_MIRROR = "hf-mirror.com"
_MODELSCOPE_HOST = "www.modelscope.cn"
_MODELSCOPE_REPO = "strata-engine/Qwen4-35B-A3B-Strata"
_MODELSCOPE_TARGETS = {_MODELSCOPE_HOST, "modelscope.cn", "cdn-lfs-cn-1.modelscope.cn"}
_TARGETS = {_HOST, "cdn-lfs.huggingface.co", "cdn-lfs.hf.co", "cdn-lfs-us-1.hf.co",
            "cdn-lfs-eu-1.hf.co", "cas-bridge.xethub.hf.co"}
_CHUNK = 1024 * 1024
_BACKOFF = (1, 3, 8)
_LOG = logging.getLogger(__name__)
_INVALID = "模型校验失败。请检查文件或更换模型目录，未覆盖已有文件。"
_SOURCE = "模型文件未下载，请检查网络或切换下载来源。"
Progress = Callable[[str, int], None]


def _client(url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(35, connect=10), follow_redirects=False,
                             headers={"Accept-Encoding": "identity"}, **httpx_client_kwargs(url))


def _base(mirror: bool) -> str:
    return "https://" + (_MIRROR if mirror else _HOST)


class Limited(ValueError):
    def __init__(self, reply: httpx.Response):
        super().__init__("下载来源正在限流，请稍后再试或切换来源。")
        after = reply.headers.get("retry-after", "")
        try:
            delay = int(after) if after.isdecimal() else parsedate_to_datetime(after).timestamp() - time.time()
        except (TypeError, OSError, OverflowError, ValueError):
            delay = 60
        self.delay = max(1, min(86400, math.ceil(delay)))


class Sources:
    """A per-desktop cooldown prevents a filter change from retrying a throttled provider."""
    def __init__(self):
        self.until: dict[bool, float] = {}
        self.checked: dict[tuple[bool, str, str, str, int, str], float] = {}

    def pause(self, mirror: bool, seconds: int) -> None:
        self.until[mirror] = max(self.until.get(mirror, 0), time.monotonic() + seconds)

    def wait(self, mirror: bool) -> int:
        return max(0, math.ceil(self.until.get(mirror, 0) - time.monotonic()))

    async def status(self, mirror: bool, model: Model) -> str:
        if self.wait(mirror):
            return "limited"
        # A digest identifies bytes, not availability of a particular source.
        key = mirror, model.repo, model.revision, model.filename, model.size, model.digest
        if self.checked.get(key, 0) > time.monotonic():
            return "online"
        result = await probe(mirror, model, self)
        if result == "online":
            self.checked[key] = time.monotonic() + 60
        return result


async def probe(mirror: bool, model: Model, sources: Sources | None = None) -> str:
    """Check only the selected public revision, without sending local paths or device details."""
    url = f"{_base(mirror)}/api/models/{model.repo}/revision/{model.revision}?blobs=true"
    try:
        async with asyncio.timeout(5), _client(url) as client, client.stream("GET", url) as reply:
            if reply.status_code in (401, 403):
                return "denied"
            if reply.status_code == 429:
                if sources is not None:
                    sources.pause(mirror, Limited(reply).delay)
                return "limited"
            if reply.status_code != 200:
                return "offline"
            body = bytearray()
            async for block in reply.aiter_bytes(16 * 1024):
                body.extend(block)
                if len(body) > 256 * 1024:
                    return "offline"
            doc = json.loads(body)
            if not isinstance(doc, dict) or doc.get("id") != model.repo:
                return "offline"
            if doc.get("private") or doc.get("gated"):
                return "denied"
            if doc.get("sha") == model.revision and isinstance(doc.get("siblings"), list):
                for entry in doc["siblings"]:
                    if not isinstance(entry, dict) or entry.get("rfilename") != model.filename:
                        continue
                    lfs = entry.get("lfs")
                    if (entry.get("size") == model.size and isinstance(lfs, dict)
                            and lfs.get("sha256") == model.digest):
                        return "online"
            return "mismatch"
    except (ValueError, OSError, TimeoutError, httpx.HTTPError):
        pass
    return "offline"


def _modelscope_origin(model: Model, revision: str) -> str:
    if (model.repo != _MODELSCOPE_REPO or len(revision) != 40
            or any(c not in "0123456789abcdef" for c in revision)):
        raise ValueError("ModelScope 仅支持当前固定版本的官方 Qwen4 模型。")
    return f"https://{_MODELSCOPE_HOST}/models/{model.repo}/resolve/{revision}/{model.filename}"


async def probe_modelscope(model: Model, revision: str) -> bool:
    _modelscope_origin(model, revision)
    url = f"https://{_MODELSCOPE_HOST}/api/v1/models/{model.repo}/repo/files?Revision={revision}&Recursive=true"
    try:
        async with asyncio.timeout(8), _client(url) as client, client.stream("GET", url) as reply:
            if reply.status_code != 200:
                return False
            body = bytearray()
            async for block in reply.aiter_bytes(16 * 1024):
                body.extend(block)
                if len(body) > 256 * 1024:
                    return False
            doc = json.loads(body)
            if not isinstance(doc, dict) or doc.get("Success") is not True or not isinstance(doc.get("Data"), dict):
                return False
            files = doc["Data"].get("Files")
            return isinstance(files, list) and any(
                isinstance(f, dict) and f.get("Path") == model.filename and f.get("Size") == model.size
                and f.get("Sha256") == model.digest for f in files
            )
    except (ValueError, OSError, TimeoutError, httpx.HTTPError):
        return False


def _allowed(url: httpx.URL, mirror: bool) -> bool:
    return (url.scheme == "https" and url.port in (None, 443) and not url.userinfo
            and (url.host in _TARGETS or (mirror and url.host == _MIRROR)
                 or url.host.endswith(".aws.cdn.hf.co")))


def _validate(reply: httpx.Response, total: int, start: int) -> None:
    if reply.status_code in (401, 403):
        raise ValueError("此来源拒绝访问，请更换来源。不会自动登录或付费。")
    if reply.status_code == 429:
        raise Limited(reply)
    if reply.status_code == 408 or 500 <= reply.status_code < 600:
        reply.raise_for_status()
    if start:
        if reply.status_code != 206 or reply.headers.get("content-range") != f"bytes {start}-{total - 1}/{total}":
            raise ValueError("下载中断且来源不支持断点续传，请重试。")
    elif reply.status_code != 200:
        raise ValueError(_SOURCE)
    length = reply.headers.get("content-length")
    if ((length is not None and length != str(total - start))
            or reply.headers.get("content-encoding", "identity").lower() != "identity"):
        raise ValueError(_INVALID)


async def _download(part: Path, model: Model, mirror: bool, progress: Progress, *,
                    wait_on_limit: bool = False, modelscope_revision: str | None = None,
                    resume: bool = False, on_bytes=None) -> None:
    use_modelscope = modelscope_revision is not None
    if use_modelscope and mirror:
        raise ValueError("一次下载只能选择一个来源。")
    origin = (_modelscope_origin(model, modelscope_revision) if use_modelscope
              else f"{_base(mirror)}/{model.repo}/resolve/{model.revision}/{model.filename}")
    digest = hashlib.sha256()
    received = 0
    if resume and partial_size(part, model.size):
        def seed():
            count = 0
            with part.open("rb") as existing:
                while chunk := existing.read(_CHUNK):
                    count += len(chunk)
                    if count > model.size:
                        raise ValueError(_INVALID)
                    digest.update(chunk)
            return count
        received = await asyncio.to_thread(seed)
        if received == model.size:
            if digest.hexdigest() == model.digest:
                progress("hf_download", 100)
                return
            # A completed but invalid private partial was never published.
            # This explicit retry can start clean under the same queue GID.
            received = 0
            digest = hashlib.sha256()
    progress("hf_download", received * 100 // model.size)
    if on_bytes is not None:
        on_bytes(received)
    delays = _BACKOFF if wait_on_limit else (1, 2)
    with part.open("r+b" if received else "wb") as output:
        output.seek(received)
        for attempt in range(len(delays) + 1):
            exhausted = attempt == len(delays)
            url = origin
            headers = {"Range": f"bytes={received}-"} if received else {}
            try:
                async with asset_client(timeout=httpx.Timeout(35, connect=10)) as client:
                    for _ in range(5):
                        client.cookies.clear()
                        async with client.stream("GET", url, headers=headers) as reply:
                            if reply.is_redirect and reply.next_request:
                                target = reply.next_request.url
                                permitted = (target.scheme == "https" and target.port in (None, 443)
                                             and not target.userinfo and target.host in _MODELSCOPE_TARGETS
                                             if use_modelscope else _allowed(target, mirror))
                                if not permitted:
                                    raise ValueError("模型下载地址不受信任，已停止。")
                                url = str(target)
                                continue
                            if resume and received and reply.status_code == 200 and "content-range" not in reply.headers:
                                # Preserve the previous payload until a full valid
                                # response has actually been accepted by the same policy.
                                _validate(reply, model.size, 0)
                                output.seek(0)
                                output.truncate(0)
                                received = 0
                                digest = hashlib.sha256()
                            _validate(reply, model.size, received)
                            async for chunk in reply.aiter_bytes(_CHUNK):
                                if received + len(chunk) > model.size:
                                    raise ValueError(_INVALID)
                                await asyncio.to_thread(output.write, chunk)
                                digest.update(chunk)
                                received += len(chunk)
                                progress("hf_download", received * 100 // model.size)
                                if on_bytes is not None:
                                    on_bytes(received)
                            if received != model.size or digest.hexdigest() != model.digest:
                                raise ValueError(_INVALID)
                            return
                    raise ValueError("模型下载重定向过多。")
            except Limited as exc:
                if exhausted or not wait_on_limit:
                    raise
                # Honour the server's Retry-After (or the standard fallback).
                # Sleeping stays cancellable and preserves the streamed prefix.
                delay = exc.delay
                _LOG.warning("Model source rate-limited at %s; waiting %ds", httpx.URL(origin).host, delay)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if exhausted or not wait_on_limit or (status != 408 and not 500 <= status < 600):
                    raise ValueError(f"{_SOURCE}（HTTP {status}）") from exc
                delay = delays[attempt]
                _LOG.warning("Model source temporary HTTP %d at %s; waiting %ds", status, exc.request.url.host, delay)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                if exhausted:
                    raise ValueError(_SOURCE) from exc
                delay = delays[attempt]
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                raise ValueError(_SOURCE) from exc
            await asyncio.sleep(delay)


async def _check(file: Path, model: Model, progress: Progress) -> None:
    if not file.is_file() or file.stat().st_size != model.size:
        raise ValueError(_INVALID)
    digest = hashlib.sha256()
    progress("hf_check", 0)
    with file.open("rb") as reader:
        while chunk := await asyncio.to_thread(reader.read, _CHUNK):
            digest.update(chunk)
            progress("hf_check", reader.tell() * 100 // model.size)
    if digest.hexdigest() != model.digest:
        raise ValueError(_INVALID)


async def acquire(weights: Path, model: Model, mirror: bool, progress: Progress, *,
                  wait_on_limit: bool = False, modelscope_revision: str | None = None,
                  verification: Verification | None = None, manager=None, on_progress=None, on_task=None) -> Path:
    file = destination(weights, model)
    if file.exists():
        if verification is None:
            await _check(file, model, progress)
        else:
            await verify_file(file, progress, verification=verification, pin=model)
        return file
    if manager is not None:
        root = weights
        def restore_progress(bytes_done: int):
            progress("hf_download", min(99, bytes_done * 100 // model.size))
            if on_progress is not None:
                on_progress(bytes_done)

        run = model_body(root, model, mirror, modelscope_revision, wait_on_limit)

        identity = ("modelscope:" + modelscope_revision if modelscope_revision else
                    ("hf-mirror:" if mirror else "hf:") + model.revision)
        # Key identifies the immutable official repository asset. The source
        # route is supplied by the caller's existing registered resolver.
        spec = {"source":"model","kind":"hf-model","key":f"{model.repo}/{model.filename}:{model.digest}",
                "title":model.name,"destination":str(file.absolute()),"sha256":model.digest,
                "expected_bytes":model.size,"max_bytes":model.size,"origin_route":identity,"storage":str(root.absolute())}
        result = await manager.transfer(spec, run, on_progress=restore_progress, on_task=on_task)
        if verification is not None:
            current = stamp_path(result)
            if current.size == model.size:
                verification.remember(result, current, model.digest)
        progress("hf_download", 100)
        return result
    file.parent.mkdir(parents=True, exist_ok=True)
    if file != destination(weights, model):
        raise ValueError(_INVALID)
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False, suffix=".part") as stream:
        part = Path(stream.name)
    try:
        if modelscope_revision is not None:
            await _download(part, model, mirror, progress, wait_on_limit=wait_on_limit,
                            modelscope_revision=modelscope_revision)
        elif wait_on_limit:
            await _download(part, model, mirror, progress, wait_on_limit=True)
        else:
            await _download(part, model, mirror, progress)
        if file != destination(weights, model) or file.exists():
            raise ValueError(_INVALID)
        before = stamp_path(part) if verification is not None else None
        if os.name == "nt":
            part.rename(file)  # Windows rename refuses to overwrite an existing destination.
        else:
            os.link(part, file)
        if verification is not None:
            if before is not None and before.size == model.size:
                verification.receipt_after_rename(file, before, model.digest)
            if file not in verification.checked:
                await verify_file(file, progress, verification=verification, pin=model)
        return file
    finally:
        part.unlink(missing_ok=True)


# A Reading install and Workshop prepare can ask for exactly the same bytes.
# Lock until atomic publication, not merely the duration of the HTTP request.
_speech_transfers = WeakValueDictionary()


async def acquire_speech(weights: Path, model: Model, mirror: bool, progress: Progress, *, transfer=None) -> Path:
    file = destination(weights, model)
    identity = asyncio.get_running_loop(), file
    lock = _speech_transfers.setdefault(identity, asyncio.Lock())
    async with lock:
        if file.exists():
            try:
                await _check(file, model, progress)
            except ValueError:
                # Re-verify a distinct partial before repairing the managed
                # destination. Never truncate existing weights on a failed transfer.
                pass
            else:
                return file
        file.parent.mkdir(parents=True, exist_ok=True)
        part = partial_file(weights, model.digest, model.size)
        origin = f"{_base(mirror)}/{model.repo}/resolve/{model.revision}/{model.filename}"
        def report(n):
            progress("hf_download", n * 100 // model.size)
            if transfer:
                transfer(n, model.size)

        async with asset_client(timeout=httpx.Timeout(35, connect=10)) as client:
            await fetch_pinned(client, origin, part, model.size, model.digest,
                               lambda url: _allowed(url, mirror), report, chunk_size=_CHUNK)
        if file != destination(weights, model):
            raise ValueError(_INVALID)
        part.replace(file)
        return file


def model_body(root: Path, model: Model, mirror: bool, modelscope_revision: str | None,
               wait_on_limit: bool = True):
    async def run(report):
        file = destination(root, model)
        part = partial_file(root, model.digest, model.size)
        await _download(part, model, mirror, lambda *_: None, wait_on_limit=wait_on_limit,
                        modelscope_revision=modelscope_revision, resume=True, on_bytes=report)
        if file != destination(root, model):
            raise ValueError(_INVALID)
        file.parent.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            part.rename(file)
        else:
            os.link(part, file)
            part.unlink()
        return file
    return run
