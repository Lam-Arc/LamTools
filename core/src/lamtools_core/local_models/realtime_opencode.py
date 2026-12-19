"""Explicit per-session OpenCode Go transport for desktop realtime."""
from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import HTTPException

from ..config.provider_store import (
    MASKED_API_KEY, ApiKeyValidationError, ProviderConfig, ProviderStore,
    validate_api_key_text,
)

OPENCODE_GO_URL = "https://opencode.ai/inference/go/v1"
OPENCODE_REALTIME_OUTPUT_TOKENS = 4096


@dataclass(frozen=True)
class OpenCodeLiveEndpoint:
    key: str = field(repr=False)
    base_url: str = OPENCODE_GO_URL
    model: str = "deepseek-v4.1-flash"
    max_output_tokens: int = OPENCODE_REALTIME_OUTPUT_TOKENS


def configured_opencode_provider() -> ProviderConfig | None:
    return ProviderStore().get_sync("opencode-go")


def resolve_opencode_live(provider: ProviderConfig | None) -> OpenCodeLiveEndpoint:
    # user:“然后 to interact，换成外部 API，尝试实时链路”+(仅走已配置且验证过的视觉线路。)
    # Never send the selected screen or the saved key to a substituted URL.
    if (provider is None or provider.id != "opencode-go" or provider.api_type != "openai"
            or provider.base_url.rstrip("/") != OPENCODE_GO_URL):
        raise HTTPException(409, "请先在设置中配置官方 OpenCode Go 连接。")
    try:
        key = validate_api_key_text(provider.api_key)
    except ApiKeyValidationError:
        raise HTTPException(409, "OpenCode Go 密钥格式有误，请在设置中检查。") from None
    if not key or key == MASKED_API_KEY:
        raise HTTPException(409, "OpenCode Go 缺少密钥，请在设置中配置。")
    return OpenCodeLiveEndpoint(key)
