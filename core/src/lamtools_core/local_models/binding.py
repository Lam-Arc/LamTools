"""A keyless local service is not a keyless cloud provider.

(模型保存为正常配置；托管进程密钥只驻内存，停止后不把聊天发给占了旧端口的别的程序。)
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Callable


class LocalModelUnavailableError(ValueError):
    """A missing or unowned managed endpoint requires an explicit restart."""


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


_live: LiveEndpoint | None = None


def publish(endpoint: LiveEndpoint) -> None:
    global _live
    _live = endpoint


def revoke(endpoint: LiveEndpoint | None) -> None:
    global _live
    if endpoint is _live:
        _live = None


def is_local(url: str, extra: Any) -> bool:
    if not isinstance(extra, dict) or extra.get("local_runtime") not in ("external", "llama", "strata"):
        return False
    match = re.fullmatch(r"http://127[.]0[.]0[.]1:([1-9][0-9]{3,4})/v1", url)
    return bool(match and 1024 <= int(match[1]) <= 65535)


def has_first_reply_budget() -> bool:
    endpoint = _live
    return bool(endpoint and endpoint.first_reply_seconds)


def first_reply_seconds(url: str, extra: Any, model: str) -> int | None:
    endpoint = _live
    if (not endpoint or not endpoint.first_reply_seconds or not endpoint.ref
            or not is_local(url, extra) or endpoint.engine != extra["local_runtime"]
            or endpoint.ref != extra.get("local_ref") or endpoint.base_url != url
            or not model or endpoint.model != model or not endpoint.owned()):
        return None
    return endpoint.first_reply_seconds


def local_key(url: str, extra: dict, model: str = "") -> str:
    if not is_local(url, extra):
        raise LocalModelUnavailableError("本地模型仅可连接这台电脑。")
    if extra["local_runtime"] == "external":
        return ""
    endpoint = _live
    if (not endpoint or not endpoint.ref or endpoint.ref != extra.get("local_ref")
            or endpoint.engine != extra["local_runtime"] or endpoint.base_url != url
            or (model and endpoint.model != model) or not endpoint.owned()):
        raise LocalModelUnavailableError("本地模型未启动或已切换，请到「模型与供应商 → 本地模型」启动对应模型。")
    return endpoint.key
