"""A keyless local service is not a keyless cloud provider.

(模型保存为正常配置；托管进程密钥只驻内存，停止后不把聊天发给占了旧端口的别的程序。)
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable

from .job import OwnerStatus


class LocalModelUnavailableError(ValueError):
    """A missing or unverified managed endpoint cannot receive model requests."""


@dataclass(frozen=True)
class LiveEndpoint:
    engine: str
    ref: str
    base_url: str
    model: str
    key: str
    owned: Callable[[], bool]
    # Only an owned managed backend can advertise a cold prefill allowance.
    first_reply_seconds: int | None = None
    context_window: int = 0
    output_budget: int = 0
    owner_status: Callable[[], OwnerStatus] | None = None
    # Capability reported by this verified runtime, not its saved model label.
    capability: str | None = None

    def observe_owner(self) -> OwnerStatus:
        if self.owner_status is not None:
            return self.owner_status()
        return OwnerStatus("owned", "job_member") if self.owned() else OwnerStatus("unknown", "owner_unverified")


_live: LiveEndpoint | None = None


def publish(endpoint: LiveEndpoint) -> None:
    global _live
    _live = endpoint


def revoke(endpoint: LiveEndpoint | None) -> None:
    global _live
    if endpoint is _live:
        _live = None


def is_published(endpoint: LiveEndpoint) -> bool:
    return _live is endpoint


def is_local(url: str, extra: Any) -> bool:
    if not isinstance(extra, dict) or extra.get("local_runtime") not in ("external", "llama", "strata"):
        return False
    match = re.fullmatch(r"http://127[.]0[.]0[.]1:([1-9][0-9]{3,4})/v1", url)
    return bool(match and 1024 <= int(match[1]) <= 65535)


MANAGED_PROVIDER_ID = "sunday:managed-local"


def managed_identity(url: str, extra: Any) -> tuple[str, str] | None:
    """Stable identity of a deployment registered by the built-in manager."""
    if not is_local(url, extra) or extra["local_runtime"] == "external":
        return None
    ref = extra.get("local_ref")
    return (extra["local_runtime"], ref) if isinstance(ref, str) and ref.strip() else None


OWNER_MESSAGES = {
    "not_listening": "本地模型进程仍在管理中，服务端口暂未监听。请稍后重试，或到「本地部署」停止并重启。",
    "unknown": "暂时无法确认本地模型服务状态。为避免发到其他程序，本次未连接；请稍后重试。",
    "foreign": "本地模型端口已由其他程序占用，本次未连接。请到「本地部署」停止后重新启动。",
}


def _require_owned(endpoint: LiveEndpoint) -> None:
    state = endpoint.observe_owner().state
    if state != "owned":
        raise LocalModelUnavailableError(OWNER_MESSAGES[state])


def managed_endpoint(url: str, extra: Any, model: str = "") -> LiveEndpoint:
    """Resolve by deployment, never by the port saved by an earlier process."""
    identity = managed_identity(url, extra)
    endpoint = _live
    if (identity is None or endpoint is None or identity != (endpoint.engine, endpoint.ref)
            or (model and endpoint.model != model)):
        raise LocalModelUnavailableError("本地模型未启动或已切换，请到「模型与供应商 → 本地部署」启动对应模型。")
    _require_owned(endpoint)
    return endpoint


def managed_model_capability(url: str, extra: Any, model: str) -> str | None:
    """Prefer the current owned deployment over stale saved model metadata."""
    if not model or _live is None or _live.capability not in ("text", "multimodal"):
        return None
    try:
        return managed_endpoint(url, extra, model).capability
    except LocalModelUnavailableError:
        return None


def has_active_gguf_context() -> bool:
    return bool(_live is not None and _live.engine == "llama" and _live.context_window)


def managed_model_limits(url: str, extra: Any, model: str) -> tuple[int, int] | None:
    # GGUF only: Strata/Tide and third-party local servers keep their contracts.
    if not model or _live is None or _live.engine != "llama" or not _live.context_window:
        return None
    try:
        endpoint = managed_endpoint(url, extra, model)
    except LocalModelUnavailableError:
        return None
    return endpoint.context_window, endpoint.output_budget


def managed_provider_order(provider_id: str) -> tuple[int, str, str]:
    # Keep original short IDs ahead of the legacy -2/-3 forks created on port changes.
    return (len(provider_id), provider_id.casefold(), provider_id)


def has_first_reply_budget() -> bool:
    endpoint = _live
    return bool(endpoint and endpoint.first_reply_seconds)


def first_reply_seconds(url: str, extra: Any, model: str) -> int | None:
    if not model:
        return None
    try:
        return managed_endpoint(url, extra, model).first_reply_seconds
    except LocalModelUnavailableError:
        return None


def local_key(url: str, extra: dict, model: str = "") -> str:
    if not is_local(url, extra):
        raise LocalModelUnavailableError("本地模型仅可连接这台电脑。")
    if extra["local_runtime"] == "external":
        return ""
    endpoint = _live
    if (not endpoint or not endpoint.ref or endpoint.ref != extra.get("local_ref")
            or endpoint.engine != extra["local_runtime"] or endpoint.base_url != url
            or (model and endpoint.model != model)):
        raise LocalModelUnavailableError("本地模型未启动或已切换，请到「模型与供应商 → 本地模型」启动对应模型。")
    _require_owned(endpoint)
    return endpoint.key
