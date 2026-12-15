"""A two-turn capability check, not an autonomous task and never a desktop command."""
# (真实检查发出工具调用、收到结果和正确使用结果；模型列表不是能力证明。)
from __future__ import annotations

import json
import secrets

from lamtools_core.llm import ChatMessage, LLMRequest
from .binding import LiveEndpoint


async def roundtrip(complete) -> bool:
    """The one allowed function only returns a fresh in-memory sample, not user data."""
    tools = [{"type": "function", "function": {
        "name": "sunday_sample",
        "description": "Return the sample code for a given row.",
        "parameters": {"type": "object", "properties": {"row": {"type": "string", "enum": ["A17"]}},
                       "required": ["row"], "additionalProperties": False},
    }}]
    prompt = ChatMessage("user", "Call sunday_sample for row A17. After receiving its result, output just the code.")
    response = await complete(LLMRequest(messages=[prompt], tools=tools, max_tokens=192, temperature=0))
    if len(response.tool_calls) != 1:
        return False
    call = response.tool_calls[0]
    if call.name != "sunday_sample" or not call.id:
        return False
    try:
        args = json.loads(call.arguments) if isinstance(call.arguments, str) else call.arguments
    except ValueError:
        return False
    if args != {"row": "A17"}:
        return False
    answer = secrets.token_hex(4).upper()
    messages = [
        prompt, ChatMessage("assistant", response.content, tool_calls=[call], provider_state=response.provider_state),
        ChatMessage("tool", json.dumps({"code": answer}), name=call.name, tool_call_id=call.id),
    ]
    final = await complete(LLMRequest(messages=messages, tools=tools, max_tokens=128, temperature=0))
    return not final.tool_calls and final.content.strip().strip('"\x60') == answer


async def verify_tools(endpoint: LiveEndpoint) -> bool:
    from lamtools_core.cli_commands.config import _resolve_adapter_profile
    from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig

    config = LLMConfig(
        provider_id="sunday_local_check", provider_name=endpoint.engine, provider_api_type="openai-compatible",
        base_url=endpoint.base_url, api_key="", model_record_id=endpoint.ref, model_id=endpoint.model,
        display_name=endpoint.model, capability="text",
        provider_extra={"adapter_profile_id": "openai-compatible", "local_runtime": endpoint.engine,
                        "local_ref": endpoint.ref},
    )
    client = CoreHttpLLMClient(config=config, adapter_profile=_resolve_adapter_profile(config, ()),
                               thinking_enabled=False, thinking_budget=0, max_tokens=192, temperature=0)
    return await roundtrip(client.complete)
