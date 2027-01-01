"""HTTP model client shared by desktop runtime and command-line execution."""
from __future__ import annotations

import asyncio
import copy
from contextvars import copy_context
import hashlib
import inspect
import json
import re
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any
from urllib.parse import urlsplit

import httpx

from lamtools_core.config.network import httpx_client_kwargs
from lamtools_core.llm import ChatMessage, LLMRequest, LLMResponse, LLMStreamEvent, LLMToolCall, normalize_usage
from lamtools_core.llm.forensics import recorded_request, record_id, drain_recording
from lamtools_core.llm.helpers import parse_tool_call_arguments, _tool_call_argument_metadata
from lamtools_core.llm.reasoning import reasoning_level_from_legacy
from lamtools_core.llm.session_affinity import provider_session_affinity
from lamtools_core.llm.request_extensions import prepare_current
from lamtools_voice import realtime_latency as _qa
from lamtools_core.llm.profiles import (
    PROVIDER_ROUTE_SCOPE_KEY,
    build_profiled_anthropic_request,
    build_profiled_gemini_request,
    build_profiled_openai_request,
    build_profiled_responses_request,
    normalize_anthropic_response_with_profile,
    normalize_gemini_response_with_profile,
    normalize_gemini_stream_events,
    normalize_response_with_profile,
    normalize_responses_response_with_profile,
    normalize_responses_stream_event,
    normalize_stream_chunk_events_with_profile,
    normalize_stream_chunk_with_profile,
    finalize_provider_stream_state,
    update_provider_stream_state,
)

# user:“审查后端大文件并拆分”+(按职责独立维护实现，原模块保留导入入口以兼容现有调用。)

_logger = logging.getLogger(__name__)
_OPENCODE_GO_BASE_URL = "https://opencode.ai/inference/go/v1"


# user:“让Astra ultra去做模型协议适配，覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(协议与鉴权分离，Vertex 与 Azure 可显式选择凭据头。)
def provider_auth_scheme(protocol: str, declared_auth: object = "") -> str:
    auth = str(declared_auth or protocol).strip().lower()
    if auth in {"bearer", "authorization"}:
        return "Bearer"
    if auth in {"api-key", "azure-api-key"}:
        return "api-key"
    if protocol in {"gemini", "gemini-generative-language"} or auth in {"gemini", "google-api-key", "x-goog-api-key"}:
        return "x-goog-api-key"
    if auth in {"anthropic", "anthropic-messages", "x-api-key"}:
        return "x-api-key"
    return "Bearer"


def provider_auth_headers(auth: str, api_key: str, *, protocol: str, anthropic_version: str = "2023-06-01") -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}"} if auth == "Bearer" else {auth: api_key}
    if protocol == "anthropic-messages" or auth == "x-api-key":
        headers["anthropic-version"] = anthropic_version
    return headers


@dataclass(frozen=True)
class LLMConfig:
    provider_name: str
    provider_id: str
    provider_api_type: str
    base_url: str
    api_key: str
    model_record_id: str
    model_id: str
    display_name: str
    context_window: int = 0
    max_output_tokens: int = 4096
    temperature: float = 0.2
    thinking_supported: bool = False
    thinking_budget: int = 10000
    reasoning_effort: str = ""
    capability: str = ""  # "text" | "multimodal" | "" (resolved at request time)
    provider_extra: dict[str, Any] = field(default_factory=dict)
    model_extra: dict[str, Any] = field(default_factory=dict)
    notes: str = ""


def _messages_with_model_notes(
    messages: list[ChatMessage],
    notes: str,
) -> list[ChatMessage]:
    """Return a non-mutating request message list with model notes in system context."""

    normalized = str(notes or "").strip()
    if not normalized:
        return messages

    note_block = f"Current model notes: {normalized}"
    system_index = next(
        (index for index, message in enumerate(messages) if message.role == "system"),
        None,
    )
    if system_index is None:
        return [ChatMessage(role="system", content=note_block), *messages]

    system_message = messages[system_index]
    content = system_message.content
    if isinstance(content, str):
        if note_block in content:
            return messages
        separator = "" if not content or content.endswith("\n") else "\n"
        merged_content: str | list[dict[str, Any]] = f"{content}{separator}{note_block}"
    else:
        if any(
            isinstance(part, dict)
            and isinstance(part.get("text"), str)
            and note_block in part["text"]
            for part in content
        ):
            return messages
        merged_content = [*content, {"type": "text", "text": note_block}]

    updated = list(messages)
    updated[system_index] = replace(system_message, content=merged_content)
    return updated


def _normalize_managed_llama_system_prefix(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # user:“任何地方都不要出错”+(llama.cpp 按 GGUF 的真实聊天模板渲染，
    # 许多模板只允许开头有一条 system；只规范发送副本，不修改会话历史、工具结果或云端协议。)
    systems=[message for message in messages if message.get("role")=="system"]
    if not systems or len(systems)==1 and messages[0].get("role")=="system":
        return messages
    content=[message.get("content") or "" for message in systems]
    if all(isinstance(block,str) for block in content):
        merged="\n\n".join(content)
    else:
        parts=[]
        for index,block in enumerate(content):
            if index:parts.append({"type":"text","text":"\n\n"})
            if isinstance(block,list):parts.extend(block)
            else:parts.append({"type":"text","text":str(block)})
        if all(isinstance(part,dict) and part.get("type") in ("text","input_text","output_text") and isinstance(part.get("text"),str) for part in parts):
            merged="".join(part["text"] for part in parts)
        else:
            merged=parts
    return [{**systems[0],"content":merged},*(message for message in messages if message.get("role")!="system")]


def _parse_retry_after(value: object) -> float | None:
    """Parse a Retry-After header (seconds or HTTP-date) into seconds."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass
    try:
        from email.utils import parsedate_to_datetime
        import datetime

        when = parsedate_to_datetime(str(value))
        now = datetime.datetime.now(when.tzinfo)
        return max(0.0, (when - now).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


def _http_provider_error(
    status_code: int,
    text: str,
    headers: object,
    *,
    provider_name: str = "",
    base_url: str = "",
    model: str = "",
    auth_scheme: str = "",
) -> Exception:
    """Build a structured provider error so retry classification can key on
    the status code instead of message text (audit 10 S2: 401/403/400 were
    classified "retryable" and retried ~10 times).

    The message also names the provider / address / model that failed: a bare
    ``LLM API error 403`` left the user guessing which of several providers
    was rejecting them (the upstream body alone carries no local identity).
    """
    from lamtools_core.kernel.errors import LLMProviderError, RateLimitError

    who = " ".join(
        part
        for part in (
            f"provider={provider_name}" if provider_name else "",
            f"base_url={base_url}" if base_url else "",
            f"model={model}" if model else "",
            f"auth={auth_scheme}" if auth_scheme else "",
        )
        if part
    )
    message = f"LLM API error {status_code}"
    if who:
        message = f"{message} ({who})"
    message = f"{message}: {text[:300]}"
    if status_code in (401, 403):
        message = (
            f"{message} — 该供应商的密钥/协议可能与该地址不匹配，请检查认证方式"
            "（例如该地址需要 Anthropic 的 x-api-key，却按 OpenAI 的 Bearer 发送）"
        )
    if status_code == 429:
        retry_after = _parse_retry_after(getattr(headers, "get", lambda _k: None)("retry-after"))
        return RateLimitError(message, retry_after=retry_after)
    return LLMProviderError(message, status_code=status_code)


def _normalize_anthropic_stream_event(
    event: dict[str, Any],
    profile: dict[str, Any],
) -> LLMStreamEvent | None:
    """Normalize Anthropic SSE data events into Core stream events."""
    del profile
    event_type = str(event.get("type") or "")
    if event_type == "error":
        error = event.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        return LLMStreamEvent(kind="error", error=str(message or "Unknown error"), raw=event)

    if event_type == "content_block_start":
        block = event.get("content_block") if isinstance(event.get("content_block"), dict) else {}
        if block.get("type") == "tool_use":
            return LLMStreamEvent(
                kind="tool_call_delta",
                raw=event,
                metadata={"tool_calls_delta": [{
                    "index": int(event.get("index") or 0),
                    "id": str(block.get("id") or ""),
                    "type": "function",
                    "function": {"name": str(block.get("name") or "")},
                }]},
            )
        return None

    if event_type == "content_block_delta":
        delta = event.get("delta") if isinstance(event.get("delta"), dict) else {}
        delta_type = str(delta.get("type") or "")
        if delta_type == "thinking_delta":
            content = delta.get("thinking") or ""
            return LLMStreamEvent(kind="thinking_delta", content=str(content), raw=event) if content else None
        if delta_type == "signature_delta":
            # The signature is opaque provider state required on the next
            # Anthropic request; it is not user-visible reasoning text.
            return None
        if delta_type == "text_delta":
            content = delta.get("text") or ""
            return LLMStreamEvent(kind="content_delta", content=str(content), raw=event) if content else None
        if delta_type == "input_json_delta":
            partial = str(delta.get("partial_json") or "")
            if not partial:
                return None
            return LLMStreamEvent(
                kind="tool_call_delta",
                raw=event,
                metadata={"tool_calls_delta": [{
                    "index": int(event.get("index") or 0),
                    "function": {"arguments": partial},
                }]},
            )
        return None

    if event_type == "message_delta":
        usage = normalize_usage(event.get("usage"))
        delta = event.get("delta") if isinstance(event.get("delta"), dict) else {}
        stop_reason = str(delta.get("stop_reason") or "")
        if stop_reason or usage is not None:
            return LLMStreamEvent(
                kind="finish",
                finish_reason=stop_reason or "stop",
                usage=usage,
                raw=event,
            )
    if event_type == "message_start":
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        usage = normalize_usage(message.get("usage"))
        return LLMStreamEvent(kind="usage", usage=usage, raw=event) if usage is not None else None
    return None


def _scoped_provider_profile(config: LLMConfig, profile: dict[str, Any]) -> dict[str, Any]:
    """Bind opaque continuation without persisting credentials or raw URLs."""
    scope_profile = copy.deepcopy({key: value for key, value in profile.items() if key != PROVIDER_ROUTE_SCOPE_KEY})
    try:
        endpoint = urlsplit(config.base_url.strip())
        origin = (
            endpoint.scheme.lower(), (endpoint.hostname or "").lower(),
            endpoint.port or (443 if endpoint.scheme.lower() == "https" else 80),
            endpoint.path.rstrip("/"),
        )
    except ValueError:
        origin = ("", "", 0, "")

    def serializable(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: serializable(child) for key, child in value.items()
                if str(key).casefold() not in {
                    "api_key", "access_token", "key", "secret", "headers", "password",
                }
            }
        if isinstance(value, (list, tuple)):
            return [serializable(item) for item in value]
        return value

    binding = {
        "provider": config.provider_id or config.provider_name,
        "origin": origin,
        "api_type": config.provider_api_type,
        "record": config.model_record_id,
        "upstream_model": config.model_id,
        "profile_shape": serializable(scope_profile),
    }
    payload = json.dumps(binding, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    scope_profile[PROVIDER_ROUTE_SCOPE_KEY] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return scope_profile



@asynccontextmanager
async def _one_request_http_client(options: dict[str, Any]):
    async with httpx.AsyncClient(timeout=httpx.Timeout(360.0, connect=30.0), **options) as client:
        yield client


@dataclass
class _HttpPoolEntry:
    client: httpx.AsyncClient
    active: int = 0


class CoreHttpConnectionPool:
    """Own the reusable HTTP transports for one Core app lifespan / event loop."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._closing = False
        self._entries: dict[tuple, _HttpPoolEntry] = {}
        self._usage_writes: set[asyncio.Future] = set()
        self._usage_draining = False

    def defer_realtime_usage(self, write: asyncio.Future) -> bool:
        # Keep the realtime critical path independent of disk latency, with
        # bounded outstanding writes and a strong lifetime owner. At capacity
        # the caller waits rather than dropping accounting.
        if self._closing or self._usage_draining or len(self._usage_writes) >= 16:
            return False
        self._usage_writes.add(write)
        def completed(future):
            self._usage_writes.discard(future)
            if not future.cancelled() and (error := future.exception()) is not None:
                _logger.error("deferred usage write failed: %s", error)
        write.add_done_callback(completed)
        return True

    async def drain_usage(self) -> None:
        self._usage_draining = True
        while self._usage_writes:
            await asyncio.gather(*(asyncio.shield(write) for write in tuple(self._usage_writes)),
                                 return_exceptions=True)

    async def __aenter__(self) -> "CoreHttpConnectionPool":
        if self._loop is not None:
            raise RuntimeError("Core HTTP connection pool is already open")
        self._loop = asyncio.get_running_loop()
        self._usage_draining = False
        return self

    async def __aexit__(self, *_exc) -> None:
        if self._loop is not asyncio.get_running_loop():
            raise RuntimeError("Core HTTP connection pool must close on its owning event loop")
        self._closing = True
        entries, self._entries = self._entries, {}
        try:
            await self.drain_usage()
            # Try to close every transport, even when one fails.
            results = await asyncio.gather(
                *(entry.client.aclose() for entry in entries.values()), return_exceptions=True,
            )
            for result in results:
                if isinstance(result, BaseException):
                    raise result
        finally:
            self._loop = None
            self._closing = False

    @asynccontextmanager
    async def borrow(self, endpoint: str):
        if self._loop is not asyncio.get_running_loop():
            raise RuntimeError("Core HTTP connection pool must be used on its owning event loop")
        if self._closing:
            raise RuntimeError("Core HTTP connection pool is closing")
        options = httpx_client_kwargs(endpoint)
        verify = options.get("verify", True)
        if verify is not True:
            # A custom CA file can be replaced in place. Re-read it on the
            # next call as before, rather than preserving stale TLS trust.
            async with _one_request_http_client(options) as client:
                yield client
            return

        # HTTPX pools connections by origin. Separate direct and configured
        # proxy transports without freezing the per-request network settings.
        key = tuple(sorted(options.items()))
        entry = self._entries.pop(key, None)
        idle_key = None
        if entry is None:
            if len(self._entries) >= 4:
                idle_key = next((k for k, item in self._entries.items() if not item.active), None)
                if idle_key is None:
                    async with _one_request_http_client(options) as client:
                        yield client
                    return
            # The old per-request clients never sent cookies from an earlier
            # model request. Keep that behavior even between concurrent runs.
            entry = _HttpPoolEntry(httpx.AsyncClient(
                timeout=httpx.Timeout(360.0, connect=30.0),
                limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0),
                cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=())),
                **options,
            ))
        evicted = self._entries.pop(idle_key) if idle_key is not None else None
        self._entries[key] = entry
        entry.active += 1
        try:
            if evicted is not None:
                await evicted.client.aclose()
            yield entry.client
        finally:
            entry.active -= 1


async def _finish_terminal_response(response: httpx.Response, lines, *, pooled: bool) -> None:
    if record_id(response) is not None:
        await drain_recording(response)
    elif pooled:
        # An SSE terminator can precede the last HTTP chunk. Give the
        # HTTP layer a bounded chance to reach EOF and release a usable
        # socket; a stalled/broken post-terminal tail must not fail the call.
        try:
            async with asyncio.timeout(0.05):
                remaining = 65536
                async for line in lines:
                    remaining -= len(line) + 1
                    if remaining <= 0:
                        break
        except (TimeoutError, httpx.HTTPError):
            pass


class CoreHttpLLMClient:
    # user:“接口完善与文档更新”+(SDK可以在派发前核实该客户端确实接通扩展字段与HTTP接收边界)。
    supports_request_extensions = True
    def __init__(
        self,
        *,
        config: LLMConfig,
        adapter_profile: dict[str, Any],
        thinking_enabled: bool,
        thinking_budget: int,
        reasoning_effort: str = "",
        reasoning_level: str = "",
        max_tokens: int,
        temperature: float,
        http_pool: CoreHttpConnectionPool | None = None,
    ) -> None:
        self.config = config
        self._http_pool = http_pool
        self.adapter_profile = _scoped_provider_profile(config, adapter_profile)
        self.thinking_enabled = bool(thinking_enabled) and bool(config.thinking_supported)
        self.thinking_budget = thinking_budget
        self.reasoning_effort = reasoning_effort
        self.reasoning_level = (
            reasoning_level_from_legacy(
                reasoning_level=reasoning_level,
                thinking_enabled=self.thinking_enabled,
                reasoning_effort=reasoning_effort,
                fallback="high" if self.thinking_enabled else "off",
            )
            if config.thinking_supported
            else "off"
        )
        self.max_tokens = max_tokens
        self.temperature = temperature

    def _http_client(self, endpoint: str):
        if self._http_pool is not None:
            return self._http_pool.borrow(endpoint)
        return _one_request_http_client(httpx_client_kwargs(endpoint))

    async def complete(self, request: LLMRequest) -> LLMResponse:
        prepared = self._request_with_defaults(request)
        assembled = await self._assemble_for_wire(prepared, stream=False)
        # user:“宿主能力补齐和接口完善与文档更新”+(扩展读取最终序列化base body，接收必须发生在HTTP2xx响应头后、响应体解析前)。
        extensions = await prepare_current(assembled["payload"], prepared.metadata)
        if extensions is not None:
            assembled["payload"].update(extensions.fields_for_wire())
        route = self._managed_route(prepared)
        endpoint = self._request_url(assembled["endpoint"], base_url=route.base_url if route else None)
        qa_headers, qa_extra = _qa.transport_fields(prepared, bool(self.config.provider_extra.get("local_runtime")))
        async with self._http_client(endpoint) as client:
            async with recorded_request(
                client, "POST", endpoint, stream=True, context=self._forensic_context(prepared),
                json=assembled["payload"], headers={**self._wire_headers(prepared, route), **qa_headers}, **qa_extra,
            ) as response:
                if qa_extra:
                    _qa.stamp("core", "response_headers", wire=prepared.metadata["_qa_realtime_wire"],
                              http_status=response.status_code)
                if 200 <= response.status_code < 300 and extensions is not None:
                    await extensions.accept()
                await response.aread()
        if response.status_code >= 400:
            raise self._provider_error(response.status_code, response.text[:300], response)
        await self._notify_request_sent(prepared)
        normalized = self._normalize_response(response.json(), model=prepared.model)
        if normalized.get("error"):
            await self._persist_usage(prepared, normalize_usage(normalized.get("usage")))
            raise self._provider_error(502, str(normalized["error"]), response)
        result = LLMResponse(
            content=str(normalized.get("content") or ""),
            thinking=str(normalized.get("thinking") or ""),
            tool_calls=_llm_tool_calls_from_raw(normalized.get("tool_calls")),
            usage=normalize_usage(normalized.get("usage")),
            finish_reason=str(normalized.get("finish_reason") or "stop"),
            raw=None,
            metadata={"cache_diagnostic_route": {**self._cache_diagnostic_route(), "forensic_record_id": record_id(response)}},
            provider_state=normalized.get("provider_state"),
        )
        await self._persist_usage(prepared, result.usage)
        return result

    async def stream(self, request: LLMRequest):
        prepared = self._request_with_defaults(request)
        assembled = await self._assemble_for_wire(prepared, stream=True)
        extensions = await prepare_current(assembled["payload"], prepared.metadata)
        if extensions is not None:
            assembled["payload"].update(extensions.fields_for_wire())
        provider_state: Any = None
        protocol = self._protocol()
        route = self._managed_route(prepared)
        endpoint = self._request_url(assembled["endpoint"], base_url=route.base_url if route else None)
        qa_headers, qa_extra = _qa.transport_fields(prepared, bool(self.config.provider_extra.get("local_runtime")))
        async with self._http_client(endpoint) as client:
            async with recorded_request(
                client, "POST", endpoint, stream=True, context=self._forensic_context(prepared),
                json=assembled["payload"],
                headers={**self._wire_headers(prepared, route), **qa_headers}, **qa_extra,
            ) as response:
                if qa_extra:
                    _qa.stamp("core", "response_headers", wire=prepared.metadata["_qa_realtime_wire"],
                              http_status=response.status_code)
                if 200 <= response.status_code < 300 and extensions is not None:
                    await extensions.accept()
                if response.status_code >= 400:
                    text = await response.aread()
                    raise self._provider_error(
                        response.status_code,
                        text.decode("utf-8", errors="replace")[:300],
                        response,
                    )
                # user:“请求发送成功到收到首字，使用样式 2”+(2xx 响应头已到，
                # 请求体确实发出并被供应商接收；从这里到第一条 SSE 数据之间
                # 才是供应商自己的首字延迟)。
                await self._notify_request_sent(prepared)
                route = {**self._cache_diagnostic_route(), "forensic_record_id": record_id(response)}
                terminal_event = None
                last_finish_reason = None
                last_usage = None
                recorded = False
                gemini_tool_index = 0

                async def flush_usage() -> None:
                    # One ledger row per model call: record on the terminal
                    # frame (or when the stream ends) so a retry never counts
                    # the same response twice.
                    nonlocal recorded, last_usage
                    if recorded:
                        return
                    recorded = True
                    await self._persist_usage(prepared, last_usage)

                lines = response.aiter_lines()
                async for line in lines:
                    if not line or not line.startswith("data:"):
                        continue
                    # SSE permits either ``data:value`` or ``data: value``;
                    # strip at most the single optional separator space.
                    data = line[5:]
                    if data.startswith(" "):
                        data = data[1:]
                    if data == "[DONE]":
                        terminal_event = LLMStreamEvent(
                            kind="done",
                            metadata={
                                "finish_reason": last_finish_reason or "stop",
                                "cache_diagnostic_route": route,
                            },
                            provider_state=finalize_provider_stream_state(provider_state),
                        )
                        await _finish_terminal_response(response, lines, pooled=self._http_pool is not None)
                        if qa_extra:
                            _qa.stamp("core", "terminal_tail_drained", wire=prepared.metadata["_qa_realtime_wire"])
                        await flush_usage()
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    provider_state = update_provider_stream_state(
                        provider_state,
                        chunk,
                        profile=self.adapter_profile,
                        protocol=protocol,
                        model=prepared.model,
                    )
                    # 一个 chunk 可以同时带思考、正文和工具增量：逐个交出，不能只取一个。
                    stream_closed = False
                    for event in self._normalize_stream_events(chunk, gemini_tool_index=gemini_tool_index):
                        if protocol in {"gemini", "gemini-generative-language"} and event.kind == "tool_call_delta":
                            gemini_tool_index += len(event.metadata["tool_calls_delta"])
                        if event.usage is not None:
                            last_usage = event.usage
                        if event.finish_reason:
                            last_finish_reason = event.finish_reason
                        metadata = dict(event.metadata) if isinstance(event.metadata, dict) else {}
                        if event.kind in {"usage", "finish", "done"} or event.usage is not None:
                            metadata["cache_diagnostic_route"] = route
                        event = replace(
                            event,
                            metadata=metadata,
                            provider_state=copy.deepcopy(provider_state),
                        )
                        if event.kind == "error" and protocol in {"openai-responses", "responses"}:
                            # Persist reported usage before handing control to a
                            # consumer that may close immediately on failure.
                            await flush_usage()
                            yield event
                            return
                        if event.kind == "done" and (self._http_pool is not None or record_id(response) is not None):
                            terminal_event = event
                            await _finish_terminal_response(response, lines, pooled=self._http_pool is not None)
                            if qa_extra:
                                _qa.stamp("core", "terminal_tail_drained", wire=prepared.metadata["_qa_realtime_wire"])
                            await flush_usage()
                            stream_closed = True
                            break
                        yield event
                    if stream_closed:
                        break
                await flush_usage()
        if qa_extra:
            _qa.stamp("core", "stream_context_exited", wire=prepared.metadata["_qa_realtime_wire"])
        if terminal_event is not None:
            yield terminal_event

    async def _persist_usage(self, request: LLMRequest, usage: Any) -> None:
        # SQLite opens, locks and commits on a synchronous connection. Keep
        # those waits away from the owner loop. Realtime may hand the write
        # to its app-lifetime owner; other calls keep the durable-before-done contract.
        loop = asyncio.get_running_loop()
        context = copy_context()
        wire = request.metadata.get("_qa_realtime_wire")

        def record():
            if wire:
                _qa.stamp("core", "usage_worker_started", wire=wire)
            token = _qa.wire_id.set(wire or "")
            try:
                self._record_usage(request, usage)
            finally:
                _qa.wire_id.reset(token)
                if wire:
                    _qa.stamp("core", "usage_worker_finished", wire=wire)

        if wire:
            _qa.stamp("core", "usage_submitted", wire=wire)
        try:
            write = loop.run_in_executor(None, context.run, record)
        except RuntimeError:
            # Shutdown can reject a submission before it starts. Retain the
            # former synchronous, best-effort write in that exceptional case
            # rather than dropping usage or failing an otherwise valid call.
            _logger.warning("usage executor unavailable; recording synchronously", exc_info=True)
            self._record_usage(request, usage)
            return
        session_id = str(request.metadata.get("_runtime_session_id") or "")
        if (session_id.startswith("sunday-realtime:") and self._http_pool is not None
                and self._http_pool.defer_realtime_usage(write)):
            if wire:
                _qa.stamp("core", "usage_deferred", wire=wire)
            return
        try:
            await asyncio.shield(write)
            if wire:
                _qa.stamp("core", "usage_wait_finished", wire=wire)
        except asyncio.CancelledError:
            # The executor may already own a commit. Drain even on repeated
            # cancellation; then propagate the original cancellation. Using
            # an executor future (not another Task) also lets shutdown cancel
            # active calls without cancelling the write's waiter itself.
            while not write.done():
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not write.cancelled():
                write.exception()
            raise

    def _record_usage(self, request: LLMRequest, usage: Any) -> None:
        """Best-effort usage ledger write; bookkeeping never breaks a call."""
        metadata = request.metadata if isinstance(request.metadata, dict) else {}
        try:
            from lamtools_core.usage.recorder import record_llm_call

            record_llm_call(
                self.config,
                usage,
                session_id=str(metadata.get("_runtime_session_id") or ""),
            )
        except Exception:  # noqa: BLE001 - usage recording is best-effort
            _logger.warning("failed to record LLM usage", exc_info=True)

    def _forensic_context(self, request: LLMRequest) -> dict[str, Any]:
        metadata = request.metadata
        return {
            "session_id": metadata.get("_runtime_session_id"),
            "run_id": metadata.get("_runtime_run_id"),
            "step": metadata.get("_runtime_step"),
            "retry_index": metadata.get("_forensic_retry_index", 0),
            "model": request.model, "provider": self.config.provider_name,
            "protocol": self._protocol(),
        }

    def _protocol(self) -> str:
        protocol = str(self.adapter_profile.get("protocol") or "").strip().lower()
        if protocol:
            return protocol
        return "anthropic-messages" if self.config.provider_api_type.strip().lower() == "anthropic" else "openai-chat-completions"

    def _cache_diagnostic_route(self) -> dict[str, Any]:
        return {
            "provider": str(self.config.provider_name or ""),
            "protocol": self._protocol(),
            "model": str(self.config.model_id or ""),
            "endpoint_host": str(urlsplit(self.config.base_url).hostname or ""),
            "session_affinity_header": self._uses_opencode_session_header(),
        }

    def _assemble_request(self, request: LLMRequest, *, stream: bool) -> dict[str, Any]:
        protocol = self._protocol()
        kwargs = {
            "stream": stream,
            "thinking_enabled": self.thinking_enabled,
            "thinking_budget": self.thinking_budget,
            "reasoning_effort": self.reasoning_effort,
            "reasoning_level": self.reasoning_level,
            "capability": self.config.capability,
        }
        if protocol == "anthropic-messages":
            return build_profiled_anthropic_request(
                [message.to_dict() for message in request.messages],
                self.adapter_profile,
                model=request.model,
                max_tokens=int(request.max_tokens or self.max_tokens),
                temperature=float(request.temperature if request.temperature is not None else self.temperature),
                stream=stream,
                top_p=request.top_p,
                tools=request.tools,
                tool_choice=request.tool_choice,
                thinking_enabled=self.thinking_enabled,
                thinking_budget=self.thinking_budget,
                reasoning_level=self.reasoning_level,
                capability=self.config.capability,
            )
        if protocol in {"gemini", "gemini-generative-language"}:
            return build_profiled_gemini_request(request, self.adapter_profile, **kwargs)
        if protocol in {"openai-responses", "responses"}:
            return build_profiled_responses_request(request, self.adapter_profile, **kwargs)
        assembled=build_profiled_openai_request(request,self.adapter_profile,**kwargs)
        from lamtools_core.local_models.binding import managed_identity
        identity=managed_identity(self.config.base_url,self.config.provider_extra)
        if identity is not None and identity[0]=="llama":
            payload=assembled["payload"]
            if isinstance(payload.get("messages"),list):
                payload["messages"]=_normalize_managed_llama_system_prefix(payload["messages"])
            # The engine's template receives the existing thinking choice.
            # Templates without this variable simply ignore it.
            template_kwargs=payload.setdefault("chat_template_kwargs",{})
            if isinstance(template_kwargs,dict):
                template_kwargs.setdefault("enable_thinking",self.thinking_enabled)
        return assembled

    async def _assemble_for_wire(self, request: LLMRequest, *, stream: bool) -> dict[str, Any]:
        # user:“然后在主线继续开发”+(仅在 Go Flash 的发送副本处理历史图片，不改会话、地址或其他模型。)
        assembled = self._assemble_request(request, stream=stream)
        payload = assembled["payload"]
        if (
            self.config.base_url.rstrip("/") == _OPENCODE_GO_BASE_URL
            and self._protocol() == "openai-chat-completions"
            and str(payload.get("model", "")).strip().casefold() == "deepseek-v4.1-flash"
        ):
            messages = payload.get("messages")
            if isinstance(messages, list) and any(
                isinstance(item, dict) and isinstance(item.get("content"), list)
                for item in messages
            ):
                from lamtools_core.llm.opencode_go_images import normalize_opencode_go_images

                await asyncio.to_thread(normalize_opencode_go_images, messages)
                # Opt-in QA only: inspect the wire-bound image objects without mutating payload.
                from lamtools_voice import realtime_latency as grid_qa
                grid_qa.note_grid_wire(request.metadata.get("_qa_realtime_wire"), messages)
        return assembled

    def _normalize_response(self, response: dict[str, Any], *, model: str = "") -> dict[str, Any]:
        protocol = self._protocol()
        if protocol == "anthropic-messages":
            return normalize_anthropic_response_with_profile(response, self.adapter_profile, model=model)
        if protocol in {"gemini", "gemini-generative-language"}:
            return normalize_gemini_response_with_profile(response, self.adapter_profile, model=model)
        if protocol in {"openai-responses", "responses"}:
            return normalize_responses_response_with_profile(response, self.adapter_profile, model=model)
        return normalize_response_with_profile(response, self.adapter_profile, model=model)

    def _normalize_stream_events(self, chunk: dict[str, Any], *, gemini_tool_index: int = 0) -> list[LLMStreamEvent]:
        """Normalize one wire chunk into every event it carries.

        user:“有时会丢失回复开头的部分信息”+(OpenAI 兼容网关会把思考尾部与第一段正文、
        或把整段旁白与 tool_call 合并进同一个 chunk；只要每块只交出一个事件，同一块里的
        正文就会被丢掉。这里一律交出整块的全部事件，其他协议仍是一块一个事件)。
        """
        protocol = self._protocol()
        if protocol == "anthropic-messages":
            event = _normalize_anthropic_stream_event(chunk, self.adapter_profile)
            return [event] if event is not None else []
        if protocol in {"gemini", "gemini-generative-language"}:
            return normalize_gemini_stream_events(chunk, self.adapter_profile, tool_index_start=gemini_tool_index)
        if protocol in {"openai-responses", "responses"}:
            event = normalize_responses_stream_event(chunk, self.adapter_profile)
            return [event] if event is not None else []
        return normalize_stream_chunk_events_with_profile(chunk, self.adapter_profile)

    def _normalize_stream_event(self, chunk: dict[str, Any]) -> LLMStreamEvent | None:
        events = self._normalize_stream_events(chunk)
        return events[0] if events else None

    def _request_with_defaults(self, request: LLMRequest) -> LLMRequest:
        return LLMRequest(
            messages=_messages_with_model_notes(request.messages, self.config.notes),
            model=request.model or self.config.model_id,
            temperature=request.temperature if request.temperature is not None else self.temperature,
            max_tokens=request.max_tokens if request.max_tokens is not None else self.max_tokens,
            top_p=request.top_p,
            tools=request.tools,
            tool_choice=request.tool_choice,
            parallel_tool_calls=request.parallel_tool_calls,
            response_format=request.response_format,
            timeout=request.timeout,
            metadata=dict(request.metadata),
            # The sent-notification belongs to the caller's bookkeeping, not to
            # the wire payload; carry it across the defaults rewrite.
            on_request_sent=request.on_request_sent,
        )

    @staticmethod
    async def _notify_request_sent(request: LLMRequest) -> None:
        """Call the kernel's "request accepted by the provider" hook once.

        Hook failures are observational only: a broken progress callback must
        never fail or retry an otherwise healthy model call.
        """
        callback = request.on_request_sent
        if callback is None:
            return
        try:
            result = callback()
            if inspect.isawaitable(result):
                await result
        except Exception:  # noqa: BLE001 — progress notification is best effort
            _logger.warning("model request-sent hook failed", exc_info=True)

    # user:“包括 opencode go 和 zen”+(使用已解析的模型协议选择 OpenCode 推理路径与鉴权。)
    def _uses_opencode_inference_api(self) -> bool:
        return self.config.base_url.rstrip("/") in {
            "https://opencode.ai/inference/v1",
            _OPENCODE_GO_BASE_URL,
        }

    def _request_url(self, path: str, *, base_url: str | None = None) -> str:
        base_url = (base_url or self.config.base_url).rstrip("/")
        if self._uses_opencode_inference_api():
            service = {
                "anthropic-messages": "/anthropic/v1",
                "gemini": "/google",
                "gemini-generative-language": "/google",
            }.get(self._protocol(), "/openai/v1")
            if service == "/anthropic/v1":
                path = path.removeprefix("/anthropic").removeprefix("/v1/")
                path = "/" + path.lstrip("/")
            base_url = base_url.removesuffix("/v1") + service
        elif (
            self._protocol() in {"gemini", "gemini-generative-language"}
            and path.startswith("/v1beta/models/")
            and re.search(r"/v1(?:(?:alpha|beta)[0-9]*)?$", urlsplit(base_url).path)
        ):
            # Custom Gemini proxy roots may already contain their API version.
            path = path.removeprefix("/v1beta")
        return base_url + path

    def _auth_scheme(self) -> str:
        """Name the auth header shape used for this provider.

        OpenCode uses Bearer tokens across its API families. Direct Gemini
        and Anthropic providers use their protocol's API key header.
        Surfacing the chosen scheme in an error makes a provider configured
        against the wrong protocol (a 401/403 whose body says "authentication
        failed") diagnosable instead of opaque.
        """
        if self._uses_opencode_inference_api():
            return "Bearer"
        return provider_auth_scheme(self._protocol(), self.adapter_profile.get("auth"))

    def _uses_opencode_session_header(self) -> bool:
        """OpenCode inference endpoints use a stable session for routing/cache affinity."""
        provider_name = str(self.config.provider_name or "").strip().casefold()
        parsed = urlsplit(self.config.base_url)
        host = str(parsed.hostname or "").casefold()
        path = str(parsed.path or "").rstrip("/").casefold()
        return provider_name.startswith("opencode") or (
            host == "opencode.ai"
            and (path.startswith("/inference/") or path.startswith("/zen/"))
        )

    def _managed_route(self, request: LLMRequest | None):
        from lamtools_core.local_models.binding import managed_endpoint, managed_identity
        url, extra = self.config.base_url, self.config.provider_extra
        if managed_identity(url, extra):
            return managed_endpoint(url, extra, (request.model if request else "") or self.config.model_id)
        return None

    def _wire_headers(self, request: LLMRequest, route) -> dict[str, str]:
        if route is not None:
            from lamtools_core.local_models.binding import LocalModelUnavailableError, is_published
            if not is_published(route):
                raise LocalModelUnavailableError("本地部署在请求发出前已切换，请重试。")
        # Keep subclasses' additional ownership checks (e.g. realtime) on the wire path.
        return self._headers(request)

    def _headers(self, request: LLMRequest | None = None) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        # (每次发送重验模型和进程归属；停机后绝不复用旧端口或回退到云端。)
        if self.config.provider_extra.get("local_runtime"):
            from lamtools_core.local_models.binding import local_key
            route = self._managed_route(request)
            key = route.key if route is not None else local_key(
                self.config.base_url, self.config.provider_extra,
                (request.model if request else "") or self.config.model_id,
            )
            if key:
                headers["Authorization"] = f"Bearer {key}"
            return headers
        protocol = self._protocol()
        auth = self._auth_scheme()
        headers.update(provider_auth_headers(
            auth, self._validate_api_key(), protocol=protocol,
            anthropic_version=str(self.adapter_profile.get("anthropic_version") or "2023-06-01"),
        ))
        if self.adapter_profile.get("transport") == "sap-responses":
            group = str(self.adapter_profile.get("resource_group") or "")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", group):
                raise ValueError("SAP AI Resource Group is required")
            headers["AI-Resource-Group"] = group
        if protocol == "anthropic-messages" and self.adapter_profile.get("transport") == "vertex-anthropic":
            headers.pop("anthropic-version", None)
        if self._uses_opencode_session_header():
            metadata = request.metadata if request is not None and isinstance(request.metadata, dict) else {}
            runtime_session_id = ""
            for key in ("_runtime_session_id", "session_id", "thread_id"):
                value = metadata.get(key)
                if isinstance(value, str) and value.strip():
                    runtime_session_id = value.strip()
                    break
            # user:“子代理和主代理用一个 id”+(OpenCode 按会话做路由与提示词缓存亲和；
            # 子会话沿用父会话 id，避免主/子代理被分到不同缓存桶。)
            session_id = provider_session_affinity(runtime_session_id, metadata)
            if not session_id:
                raise ValueError(
                    "OpenCode API requests require a stable conversation session ID "
                    "in request metadata (_runtime_session_id, session_id, thread_id, "
                    "or parent_session_id)."
                )
            headers["x-opencode-session"] = session_id
        return headers

    def _validate_api_key(self) -> str:
        """Return the api key, or fail locally with a clear identity.

        A key carrying non-ASCII characters (typically a Chinese label pasted
        along with it) cannot be encoded into an HTTP header. Without this
        check the failure surfaces as a bare ``'ascii' codec can't encode``
        with no provider/model, which reads like a transient network problem.
        """
        from lamtools_core.config.provider_store import ApiKeyValidationError, validate_api_key_text

        try:
            return validate_api_key_text(self.config.api_key)
        except ApiKeyValidationError as exc:
            raise ApiKeyValidationError(
                f"{exc} — provider={self.config.provider_name} "
                f"model={self.config.model_id}"
            ) from exc

    def _provider_error(self, status_code: int, text: str, response: object) -> Exception:
        return _http_provider_error(
            status_code,
            text,
            getattr(response, "headers", None) or {},
            provider_name=self.config.provider_name,
            base_url=self.config.base_url,
            model=self.config.model_id,
            auth_scheme=self._auth_scheme(),
        )


def _llm_tool_calls_from_raw(raw_tool_calls: Any) -> list[LLMToolCall]:
    calls: list[LLMToolCall] = []
    if not isinstance(raw_tool_calls, list):
        return calls
    for item in raw_tool_calls:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else {}
        args: Any = fn.get("arguments")
        if args is None:
            args = "{}"
        elif not isinstance(args, (str, dict)):
            # Non-object JSON must not become an apparently valid empty call.
            args = json.dumps(args, ensure_ascii=False)
        calls.append(
            LLMToolCall(
                id=str(item.get("id") or uuid.uuid4().hex),
                name=str(fn.get("name") or ""),
                arguments=parse_tool_call_arguments(args),
                raw=item,
                # Same parse evidence as streamed tool calls. The existing
                # kernel guard rejects bad arguments before tool dispatch.
                metadata=_tool_call_argument_metadata(args),
            )
        )
    return calls
