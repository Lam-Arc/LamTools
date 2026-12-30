"""Provider connectivity probe.

The models page shows a live connection state per provider. Probing is an
explicit, bounded HTTP request (never a background poll) and the last result is
cached on disk so reopening the page does not hammer every provider.

State vocabulary (the UI maps one label per state):

* ``ok``             — reachable and the key was accepted
* ``no_model_list``  — the gateway has no supported /models endpoint
* ``rate_limited``   — reachable, temporarily throttled
* ``unauthorized``   — key rejected
* ``missing_key``    — no key configured yet
* ``unreachable``    — network/DNS/timeout
* ``error``          — other HTTP failure
* ``invalid``        — no usable base URL
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from .network import httpx_client_kwargs
from .provider_store import provider_file_revision

CACHE_FILENAME = "provider_status.json"
CACHE_TTL_SECONDS = 600
PROBE_TIMEOUT_SECONDS = 8.0
PROBE_CONCURRENCY = 4
_MAX_SAME_ORIGIN_REDIRECTS = 2


def cache_path() -> Path:
    from lamtools_core.config.root import core_config_root

    return core_config_root() / "cache" / CACHE_FILENAME


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def load_cached_status() -> dict[str, Any]:
    path = cache_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"providers": {}, "updated_at": ""}
    providers = data.get("providers") if isinstance(data, dict) else {}
    return {
        "providers": providers if isinstance(providers, dict) else {},
        "updated_at": str(data.get("updated_at") or "") if isinstance(data, dict) else "",
    }


def save_cached_status(providers: dict[str, Any]) -> None:
    path = cache_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"providers": providers, "updated_at": _now_iso()}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        # A read-only install still gets live results for this session.
        pass


def _models_url(base_url: str) -> str:
    parsed = urlsplit(base_url.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise ValueError("Invalid provider base URL")
    path = parsed.path.rstrip("/")
    if not path.endswith("/models"):
        path += "/models"
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def _origin(url: httpx.URL) -> tuple[str, str, int | None]:
    return url.scheme, url.host, url.port


async def _get_models(client: httpx.AsyncClient, url: str, headers: dict[str, str]) -> httpx.Response:
    response = await client.get(url, headers=headers)
    for _ in range(_MAX_SAME_ORIGIN_REDIRECTS):
        target = response.next_request
        # Refuse cross-origin redirects for all key types, including custom
        # headers that the HTTP client does not necessarily strip.
        if (
            target is None or _origin(target.url) != _origin(response.request.url)
            or target.url.username or target.url.password
        ):
            break
        response = await client.send(target)
    return response


# user:“让Astra ultra去做模型协议适配，覆盖市面上已知的所有provider，可参考opencode有多少个供应商”+(连通性检查使用与推理相同的认证，已知无兼容模型列表时不发误导请求。)
def _probe_route(provider: Any, base_url: str, api_key: str) -> tuple[str | None, dict[str, str]]:
    from lamtools_core.llm.http_client import provider_auth_headers, provider_auth_scheme

    raw = getattr(provider, "adapter_profile_override", None)
    override = raw if isinstance(raw, dict) else {}
    api_type = str(getattr(provider, "api_type", "") or "").strip().lower()
    protocol = str(override.get("protocol") or (
        "anthropic-messages" if api_type == "anthropic" else api_type
    )).strip().lower()
    default_url = _models_url(base_url)
    if override.get("transport") in ("watsonx-chat", "sap-responses"):
        return None, {}
    parsed = urlsplit(base_url)
    host = parsed.hostname or ""
    path = parsed.path.rstrip("/")
    if (re.fullmatch(r"(?:[a-z0-9-]+-)?aiplatform[.]googleapis[.]com", host)
            and re.fullmatch(r"/v[0-9]+(?:beta[0-9]+)?/projects/[^/]+/locations/[^/]+/publishers/(?:google|anthropic)", path)):
        return None, {}
    if re.fullmatch(r"bedrock-runtime[.][a-z0-9-]+[.]amazonaws[.]com(?:[.]cn)?", host) and path == "/openai/v1":
        return None, {}
    if host == "generativelanguage.googleapis.com":
        protocol = "gemini-generative-language"
    # Match the version prefix chosen by the custom native protocol form.
    if protocol in {"gemini", "gemini-generative-language"} and not override.get("endpoint"):
        if not re.search(r"/v1(?:(?:alpha|beta)[0-9]*)?$", path):
            default_url = _models_url(urlunsplit(parsed._replace(path=path + "/v1beta")))
    elif protocol == "anthropic-messages" and override.get("endpoint") == "/v1/messages":
        default_url = _models_url(urlunsplit(parsed._replace(path=path + "/v1")))
    auth = provider_auth_scheme(protocol, override.get("auth"))
    if host == "opencode.ai" and (path.startswith("/inference/") or path.startswith("/zen/")):
        auth = "Bearer"
    headers = {"Accept": "application/json", "User-Agent": "Sunday/1.0 (+provider-probe)"}
    headers.update(provider_auth_headers(auth, api_key, protocol=protocol,
                   anthropic_version=str(override.get("anthropic_version") or "2023-06-01")))
    return default_url, headers


def _state_for_status(status_code: int) -> str:
    if 200 <= status_code < 300:
        return "ok"
    if status_code in (401, 403):
        return "unauthorized"
    if status_code in (404, 405):
        return "no_model_list"
    if status_code == 429:
        return "rate_limited"
    return "error"


async def probe_provider(provider: Any) -> dict[str, Any]:
    """Probe one ProviderConfig and return its status record."""
    base_url = str(getattr(provider, "base_url", "") or "").strip()
    api_key = str(getattr(provider, "api_key", "") or "").strip()
    checked_at = _now_iso()
    started = time.perf_counter()

    def record(
        state: str, detail: str = "", *, reason: str = "", status: int = 0, model_count: int = 0,
    ) -> dict[str, Any]:
        return {
            "state": state,
            "detail": detail,
            "reason": reason,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "http_status": status,
            "model_count": model_count,
            "checked_at": checked_at,
        }

    # (本地实际探测只对当前托管进程出示临时密钥，外部本机服务不发送虚构密钥。)
    local = getattr(provider, "extra", {}) or {}
    endpoint = None
    if local.get("local_runtime"):
        from lamtools_core.local_models.binding import is_published, local_key, managed_endpoint, managed_identity
        try:
            endpoint = managed_endpoint(base_url, local) if managed_identity(base_url, local) else None
            if endpoint is not None:
                base_url, api_key = endpoint.base_url, endpoint.key
            else:
                api_key = local_key(base_url, local)
        except ValueError as exc:
            return record("unreachable", str(exc))
    try:
        models_url, headers = _probe_route(provider, base_url, api_key)
    except ValueError:
        return record("invalid", "接口地址必须是有效且不含凭据的 HTTP(S) 地址")
    if not api_key:
        if local.get("local_runtime") != "external":
            return record("missing_key", "尚未配置 API Key")
        headers = {"Accept": "application/json"}
    if models_url is None:
        return record("no_model_list", "此接口不支持列表探测，请手动填写模型 ID；尚未验证连接", reason="unsupported_list")

    # user:“这个bug一起修”+(首启检查走与聊天共享的代理、免代理及证书设置。)
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(PROBE_TIMEOUT_SECONDS, connect=5.0),
                follow_redirects=False,
                **httpx_client_kwargs(models_url),
            ) as client:
                if endpoint is not None and (not is_published(endpoint) or not endpoint.owned()):
                    return record("unreachable", "本地部署已停止或切换，请重试。")
                response = await _get_models(client, models_url, headers)
    except (TimeoutError, httpx.TimeoutException):
        return record("unreachable", "连接超时", reason="timeout")
    except httpx.ProxyError:
        return record("unreachable", "代理连接失败", reason="proxy")
    except httpx.InvalidURL:
        return record("invalid", "接口地址无效")
    except (ImportError, OSError, ValueError):
        return record("unreachable", "无法应用代理或证书设置", reason="network_configuration")
    except httpx.HTTPError:
        return record("unreachable", "无法连接服务", reason="connect")

    status = response.status_code
    state = _state_for_status(status)
    if status == 204:
        state = "no_model_list"
    if state == "ok":
        try:
            payload = response.json()
        except ValueError:
            payload = None
        items = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(payload, dict) and not isinstance(items, list):
            items = payload.get("models")
        if isinstance(items, list):
            return record("ok", status=status, model_count=len(items))
        return record("error", "服务地址返回的不是模型列表", reason="unexpected_response", status=status)
    if state == "unauthorized":
        return record(state, "API Key 被拒绝", status=status)
    if state == "no_model_list":
        return record(state, "服务可达，但未提供模型列表，尚未验证聊天", status=status)
    if state == "rate_limited":
        return record(state, "请求被限流", status=status)
    if 300 <= status < 400:
        return record(state, "服务地址发生重定向", reason="redirect", status=status)
    # Avoid surfacing upstream pages or exceptions, which can contain credentials.
    return record(state, f"服务返回 HTTP {status}", status=status)


def source_revision(provider: Any) -> list[Any] | None:
    """Identity captured when the provider configuration was parsed."""
    revision = getattr(provider, "source_file_revision", None)
    return list(revision) if revision is not None else None


def _current_revision(provider: Any) -> list[Any] | None:
    revision = provider_file_revision(getattr(provider, "source_path", ""))
    return list(revision) if revision is not None else None


def _record_for_revision(revision: list[Any] | None, record: Any) -> dict[str, Any]:
    if revision is None or not isinstance(record, dict) or record.get("source_revision") != revision:
        return {}
    return record


def matching_status(provider: Any, record: Any) -> dict[str, Any]:
    revision = source_revision(provider)
    if revision != _current_revision(provider):
        return {}
    return _record_for_revision(revision, record)


def _public_record(record: dict[str, Any]) -> dict[str, Any]:
    # Local config paths are internal cache metadata, not part of the RPC.
    return {key: value for key, value in record.items() if key != "source_revision"}


async def probe_providers(
    providers: list[Any], *, force: bool = False,
    refresh_providers: Callable[[], list[Any]] | None = None,
) -> dict[str, Any]:
    """Probe providers, reusing fresh results only for the probed configuration."""
    cached = load_cached_status()["providers"]
    now = time.time()
    results: dict[str, Any] = {}
    pending: list[tuple[Any, list[Any] | None]] = []
    for provider in providers:
        revision = source_revision(provider)
        record = cached.get(provider.id)
        if getattr(provider, "source_path", "") and (revision is None or revision != _current_revision(provider)):
            results[provider.id] = {"state": "unknown"}
            continue
        if (
            not force
            and not (getattr(provider, "extra", {}) or {}).get("local_runtime")
            and revision is not None
            and isinstance(record, dict)
            and record.get("source_revision") == revision
            and record.get("checked_at_epoch")
            and now - float(record["checked_at_epoch"]) < CACHE_TTL_SECONDS
        ):
            results[provider.id] = {**record, "cached": True}
        else:
            pending.append((provider, revision))

    semaphore = asyncio.Semaphore(PROBE_CONCURRENCY)

    async def run(provider: Any, revision: list[Any] | None) -> tuple[Any, list[Any] | None, dict[str, Any]]:
        async with semaphore:
            record = await probe_provider(provider)
        record["checked_at_epoch"] = now
        return provider, revision, record

    if pending:
        completed = await asyncio.gather(*(run(provider, revision) for provider, revision in pending))
        # Reload rather than overwriting newer probes with the pre-await snapshot.
        merged = load_cached_status()["providers"]
        # The effective file can also change when a project override is added
        # or removed without touching the old file. Re-read this request's scope.
        current_providers = {p.id: p for p in refresh_providers()} if refresh_providers is not None else None

        def effective_revision(provider: Any) -> list[Any] | None:
            current = provider if current_providers is None else current_providers.get(provider.id)
            revision = _current_revision(current)
            if current_providers is not None and source_revision(current) != revision:
                return None
            return revision

        for provider, revision, record in completed:
            latest = merged.get(provider.id)
            current = effective_revision(provider)
            if current != revision:
                # Configuration was edited during this request. Never report or
                # persist the old connection result over the replacement.
                results[provider.id] = _record_for_revision(current, latest) or {"state": "unknown"}
                continue
            if revision is not None:
                record["source_revision"] = revision
                if isinstance(latest, dict) and float(latest.get("checked_at_epoch") or 0) > now:
                    if latest.get("source_revision") == revision:
                        record = latest
                else:
                    merged[provider.id] = record
            results[provider.id] = record
        save_cached_status(merged)
        # Cached rows in the same batch also waited for pending probes; a
        # provider may have been edited while those other calls were in flight.
        for provider in providers:
            record = results[provider.id]
            if record.get("cached"):
                revision = effective_revision(provider)
                if not _record_for_revision(revision, record):
                    results[provider.id] = _record_for_revision(revision, merged.get(provider.id)) or {"state": "unknown"}

    return {"providers": {key: _public_record(record) for key, record in results.items()}, "updated_at": _now_iso()}


__all__ = [
    "PROBE_TIMEOUT_SECONDS",
    "cache_path",
    "load_cached_status",
    "probe_provider",
    "probe_providers",
    "save_cached_status",
]
