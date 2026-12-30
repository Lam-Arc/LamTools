"""Owned Easy Net subscription job. URLs and response bodies never enter status."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from dataclasses import asdict, dataclass, field
import re
import ssl
import time
import uuid

import httpx

BODY_LIMIT = 2 * 1024 * 1024
MAX_REDIRECTS = 8


def httpx_client_kwargs(url):
    # Resolve only while executing the task. Importing the plugin lifecycle
    # must not eagerly initialize Core's provider/operation modules.
    from lamtools_core.config.network import httpx_client_kwargs as select
    return select(url)


def alternative_proxy(url):
    from lamtools_core.config.network import httpx_route_candidates
    options = httpx_route_candidates(url, system_alternative=True)
    return options[1] if len(options) == 2 else None


class ImportFailure(Exception):
    def __init__(self, code, message, *, retryable=False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class Progress:
    id: str
    state: str = "running"
    stage: str = "select_route"
    received_bytes: int = 0
    total_bytes: int | None = None
    error: dict | None = None
    saved: bool = False
    running: bool = False
    can_cancel: bool = True
    can_retry: bool = False
    started_at_ms: int = field(default_factory=lambda: time.time_ns() // 1_000_000)
    attempt: int = 1
    recovery: str | None = None
    continued_from: int = 0
    resume_supported: bool = False


def subscription_url(value: str) -> httpx.URL:
    try:
        target = httpx.URL(value)
        valid = target.scheme == "https" and target.host and not target.userinfo
    except httpx.InvalidURL:
        valid = False
    if not valid:
        raise ImportFailure("invalid_url", "订阅需要有效的 HTTPS 地址。")
    return target


def request_error(error):
    if isinstance(error, httpx.ProxyError):
        return ImportFailure("proxy", "代理无法连接订阅服务，请检查当前代理线路。", retryable=True)
    chain = error
    while chain is not None:
        if isinstance(chain, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(chain):
            return ImportFailure("tls", "订阅服务安全连接验证失败，请检查系统时间和证书。")
        chain = chain.__cause__
    if isinstance(error, (httpx.ConnectTimeout, httpx.ReadTimeout, TimeoutError)):
        return ImportFailure("timeout", "订阅下载超时，请检查当前线路后重试。", retryable=True)
    if isinstance(error, httpx.ConnectError):
        return ImportFailure("connection", "无法连接订阅服务，请检查当前线路。", retryable=True)
    return ImportFailure("transfer", "订阅传输中断，请重试。", retryable=True)


def _declared_length(response: httpx.Response) -> int | None:
    raw = response.headers.get("content-length", "")
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 13 else None


def _strong_etag(response: httpx.Response) -> str | None:
    value = response.headers.get("etag", "")
    return value if re.fullmatch(r'"[!#-~]{1,256}"', value) else None


@dataclass
class PartialBody:
    url: httpx.URL | None = None
    total: int | None = None
    tag: str | None = None
    data: bytearray = field(default_factory=bytearray)

    def headers(self, url: httpx.URL) -> dict[str, str]:
        headers = {"Accept-Encoding": "identity"}
        if self.url == url and self.tag and self.total and 0 < len(self.data) < self.total:
            headers["Range"] = f"bytes={len(self.data)}-"
            headers["If-Range"] = self.tag
        return headers

    def reset(self, p: Progress) -> None:
        self.url = None
        self.total = None
        self.tag = None
        self.data.clear()
        p.total_bytes = None
        p.received_bytes = 0
        p.continued_from = 0
        p.resume_supported = False


async def fetch_subscription(source: str, p: Progress) -> str:
    body = PartialBody()

    async def attempt():
        url = subscription_url(source)
        for _ in range(MAX_REDIRECTS + 1):
            p.stage = "select_route"
            # A final attempt may switch only between configured proxies under
            # Auto. Keep explicit settings and never silently try direct.
            options = (alternative_proxy(str(url)) if p.attempt == 3 else None) or httpx_client_kwargs(str(url))
            p.stage = "connecting"
            headers = body.headers(url)
            async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=8.0),
                                         follow_redirects=False, **options) as client:
                async with client.stream("GET", url, headers=headers) as response:
                    if response.is_redirect and response.next_request:
                        url = subscription_url(str(response.next_request.url))
                        continue
                    code = response.status_code
                    identity = response.headers.get("content-encoding", "identity").lower() == "identity"
                    length = _declared_length(response) if identity else None
                    tag = _strong_etag(response)
                    if code in (412, 416) and "Range" in headers:
                        body.reset(p)
                        raise ImportFailure("range_rejected", "订阅内容已变化，正在重新获取。", retryable=True)
                    if not 200 <= code < 300:
                        raise ImportFailure("http", f"订阅服务返回 HTTP {code}。",
                                            retryable=code in {408, 429} or code >= 500)
                    if code == 206:
                        # A resume is safe only for the same representation and
                        # an exactly aligned suffix. Never append any other body.
                        offset = len(body.data)
                        bounds = re.fullmatch(r"bytes ([0-9]{1,12})-([0-9]{1,12})/([0-9]{1,12})",
                                              response.headers.get("content-range", ""))
                        expected = (offset, body.total - 1, body.total) if body.total else None
                        if ("Range" not in headers or not identity or tag != body.tag or not bounds
                                or tuple(map(int, bounds.groups())) != expected
                                or (length is not None and length != body.total - offset)):
                            body.reset(p)
                            raise ImportFailure("range_rejected", "订阅端未提供可验证的续传范围，请重试。", retryable=True)
                        p.recovery = "resume"
                        p.continued_from = offset
                    else:
                        # A 200 response to If-Range is a *whole new body* or a
                        # host that ignores Range. The old bytes cannot be kept.
                        if body.data:
                            p.recovery = "restart"
                        body.reset(p)
                        body.url = url
                        body.total = length
                        if identity and length and tag and response.headers.get("accept-ranges", "").lower().strip() == "bytes":
                            body.tag = tag
                    if body.total is not None and body.total > BODY_LIMIT:
                        raise ImportFailure("too_large", "订阅文件超过 2 MB。")
                    p.total_bytes = body.total
                    p.resume_supported = bool(body.tag)
                    p.stage = "receiving"
                    async for chunk in response.aiter_bytes():
                        if len(body.data) + len(chunk) > BODY_LIMIT:
                            raise ImportFailure("too_large", "订阅文件超过 2 MB。")
                        body.data.extend(chunk)
                        p.received_bytes = len(body.data)
                    if body.total is not None and len(body.data) != body.total:
                        raise ImportFailure("incomplete", "订阅正文未收完整，请重试。", retryable=True)
                    if not body.data:
                        raise ImportFailure("empty", "订阅服务返回了空文件。")
                    try:
                        return body.data.decode("utf-8-sig")
                    except UnicodeError:
                        raise ImportFailure("encoding", "订阅不是 UTF-8 配置。") from None
        raise ImportFailure("redirects", "订阅跳转过多。")

    try:
        async with asyncio.timeout(55):
            for i in range(3):
                p.attempt = i + 1
                try:
                    return await attempt()
                except httpx.HTTPError as error:
                    problem = request_error(error)
                except ImportFailure as error:
                    problem = error
                # Keep retry count bounded. A partial body without a strong
                # validator is discarded, not a reason to abandon the job.
                # An explicit HTTP rate/authorization response is not retried.
                if i == 2 or not problem.retryable or problem.code == "http":
                    raise problem
                if body.data and "Range" not in body.headers(body.url):
                    body.reset(p)
                    p.recovery = "restart"
                await asyncio.sleep(0.5)
    except TimeoutError as error:
        raise request_error(error) from None
    raise AssertionError("unreachable")


class SubscriptionJobs:
    def __init__(self, call, prepare_engine):
        self.call = call
        self.prepare_engine = prepare_engine
        self.progress: Progress | None = None
        self.task: asyncio.Task | None = None

    def _view(self):
        return {"job": asdict(self.progress) if self.progress else None}

    def start(self, params, *, choice=None, restart=False):
        if self.task is not None and not self.task.done():
            return self._view()
        self.progress = Progress(uuid.uuid4().hex)
        self.task = asyncio.create_task(self._run(self.progress, params, choice, restart))
        return self._view()

    async def control(self, params):
        action = params.get("action", "status")
        p = self.progress
        if params.get("id") and (p is None or params["id"] != p.id):
            return {"job": None}
        if action == "status":
            return self._view()
        if action == "cancel":
            if p and p.state == "running" and p.can_cancel and self.task:
                p.state = "cancelled"
                p.can_cancel = False
                self.task.cancel()
                with suppress(asyncio.CancelledError):
                    await self.task
            return self._view()
        if action == "retry" and p and p.state == "failed" and p.can_retry:
            return self.start({}, restart=True)
        raise ValueError("当前没有可重试的订阅操作。")

    async def stop(self):
        if not self.progress or not self.task or self.task.done():
            return
        if self.progress.can_cancel:
            await self.control({"action": "cancel"})
        elif asyncio.current_task() is not self.task:
            # A protected save/switch already in progress should settle before
            # closing the controller pipe during normal application shutdown.
            with suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(self.task), 30)

    async def _read_rpc(self, method, params):
        # A form cancellation must not close the single Rust pipe while its
        # already-sent validation/source command is still returning.
        pending = asyncio.create_task(self.call(method, params))
        try:
            return await asyncio.shield(pending)
        except asyncio.CancelledError:
            with suppress(Exception):
                await pending
            raise

    async def _run(self, p, params, choice, restart):
        try:
            if restart:
                p.saved = True
                p.stage = "starting"
                await self.prepare_engine()
                p.can_cancel = False
                await self.call("proxy.start", {})
                p.running = True
            else:
                source = params.get("subscription")
                if choice:
                    source = (await self._read_rpc("proxy.subscription_source", {"id": choice}))["source"]
                if source is not None:
                    if not isinstance(source, str):
                        raise ImportFailure("invalid_url", "订阅地址无效。")
                    content = await fetch_subscription(source.strip(), p)
                else:
                    content = params.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise ImportFailure("empty", "配置内容为空。")
                p.stage = "validating"
                await self._read_rpc("proxy.validate_profile", {"content": content})
                await self.prepare_engine()
                p.can_cancel = False
                p.stage = "saving"
                await self.call("proxy.prepare_profile", {"content": content})
                p.stage = "starting"
                result = await self.call("proxy.commit_profile", {"subscription": source or ""})
                p.saved = bool(result.get("saved"))
                p.running = bool(result.get("running"))
                if result.get("error"):
                    raise ImportFailure("start", result["error"], retryable=p.saved)
            p.state = "succeeded"
            p.stage = "done"
        except asyncio.CancelledError:
            p.state = "cancelled"
            raise
        except ImportFailure as error:
            p.state = "failed"
            p.error = {"code": error.code, "message": str(error), "stage": p.stage,
                       "retryable": error.retryable}
            p.can_retry = p.saved and not p.running
        except Exception:
            # RPC errors can originate in YAML or engine subprocesses. Never
            # expose their raw exception, response content, or subscription URL.
            p.state = "failed"
            p.error = {"code": "config_or_engine", "message": (
                "配置或线路启动失败，请检查配置及内核。"
                if p.stage in {"validating", "starting"} else "订阅操作失败，请重试。"
            ), "stage": p.stage, "retryable": True}
            p.can_retry = p.saved and not p.running
        finally:
            p.can_cancel = False
