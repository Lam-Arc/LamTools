from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

import lamtools_core.cli as cli_module
from lamtools_core.cli import CoreHttpLLMClient, LLMConfig
from lamtools_core.llm import (
    HISTORICAL_TAIL_SYSTEM_MESSAGE_MARKER,
    TAIL_SYSTEM_MESSAGE_MARKER,
    ChatMessage,
    LLMRequest,
    REASONING_LEVELS,
    normalize_reasoning_level,
    reasoning_level_from_legacy,
)
from lamtools_core.llm.profiles import (
    apply_thinking_payload,
    build_profiled_anthropic_request,
    build_profiled_gemini_request,
    build_profiled_openai_request,
    build_profiled_responses_request,
    declared_reasoning_levels,
    load_adapter_profiles_from_dirs,
    load_jsonc,
    normalize_gemini_response_with_profile,
    normalize_gemini_stream_event,
    normalize_anthropic_response_with_profile,
    normalize_response_with_profile,
    normalize_responses_response_with_profile,
    normalize_stream_chunk_with_profile,
    reasoning_off_supported,
    resolve_adapter_profile_from_profiles,
    update_provider_stream_state,
    finalize_provider_stream_state,
)


def test_load_jsonc_preserves_comment_like_text(tmp_path):
    path = Path(tmp_path) / "profile.jsonc"
    path.write_text(
        r'''
        {
          "id": "sample",
          "url": "https://example.com//v1",
          /* block comment */
          "text": "not /* a comment */",
        }
        ''',
        encoding="utf-8",
    )

    assert load_jsonc(path) == {
        "id": "sample",
        "url": "https://example.com//v1",
        "text": "not /* a comment */",
    }


def test_resolve_profile_from_extra_and_apply_thinking_payload(tmp_path):
    profile_dir = tmp_path / "profiles"
    profile_dir.mkdir()
    (profile_dir / "custom-gateway.jsonc").write_text(
        """
        {
          "id": "custom-gateway",
          "request": {
            "thinking": {
              "when_enabled": {
                "custom_thinking": {
                  "budget": "$thinking_budget"
                }
              }
            }
          }
        }
        """,
        encoding="utf-8",
    )
    profiles = load_adapter_profiles_from_dirs([profile_dir])

    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://example.invalid/v1",
        provider_extra={"adapter_profile": "custom-gateway"},
    )
    payload: dict[str, object] = {}
    apply_thinking_payload(payload, profile=profile, thinking_budget=4321)

    assert profile["id"] == "custom-gateway"
    assert payload == {"custom_thinking": {"budget": 4321}}


def test_model_reasoning_override_refines_selected_profile():
    profiles = {
        "base": {
            "id": "base",
            "protocol": "openai-chat-completions",
            "reasoning": {"off_supported": True},
        }
    }
    resolved = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_extra={
            "adapter_profile_id": "base",
            "reasoning": {"off_supported": False},
        },
    )

    assert resolved["reasoning"]["off_supported"] is False


def test_explicit_profile_precedence_is_model_then_provider_then_matcher():
    profiles = {
        "model-explicit": {"id": "model-explicit", "protocol": "openai-chat-completions"},
        "provider-explicit": {"id": "provider-explicit", "protocol": "openai-chat-completions"},
        "matched": {
            "id": "matched",
            "protocol": "openai-chat-completions",
            "match_model": ["qwen"],
        },
        "openai-compatible": {"id": "openai-compatible", "protocol": "openai-chat-completions"},
    }
    provider = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_id="qwen-max",
        provider_extra={"adapter_profile_id": "provider-explicit"},
    )
    model = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_id="qwen-max",
        provider_extra={"adapter_profile_id": "provider-explicit"},
        model_extra={"adapter_profile_id": "model-explicit"},
    )
    matched = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_id="qwen-max",
    )

    assert provider["id"] == "provider-explicit"
    assert model["id"] == "model-explicit"
    assert matched["id"] == "matched"


def test_provider_override_merges_before_model_override():
    profiles = {
        "base": {
            "id": "base",
            "protocol": "openai-chat-completions",
            "request": {"body": {"shared": "profile", "profile_only": True}},
        }
    }
    resolved = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        provider_extra={
            "adapter_profile_id": "base",
            "adapter_profile_override": {"request": {"body": {"shared": "provider", "provider_only": True}}},
        },
        model_extra={
            "adapter_profile_override": {"request": {"body": {"shared": "model", "model_only": True}}},
        },
    )
    payload = build_profiled_openai_request(_text_request("upstream/model"), resolved)["payload"]

    assert payload["shared"] == "model"
    assert payload["profile_only"] is True
    assert payload["provider_only"] is True
    assert payload["model_only"] is True


def test_stream_chunk_uses_profile_paths():
    profile = {
        "stream_response": {
            "reasoning_delta": "data.reason",
            "content_delta": "data.text",
            "finish_reason": "data.done",
            "usage": "data.usage",
        }
    }

    thinking = normalize_stream_chunk_with_profile({"data": {"reason": "inspect"}}, profile)
    content = normalize_stream_chunk_with_profile({"data": {"text": "answer"}}, profile)
    done = normalize_stream_chunk_with_profile(
        {"data": {"done": "stop", "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}}},
        profile,
    )

    assert thinking is not None
    assert thinking.kind == "thinking_delta"
    assert thinking.content == "inspect"
    assert content is not None
    assert content.kind == "content_delta"
    assert content.content == "answer"
    assert done is not None
    assert done.kind == "finish"
    assert done.finish_reason == "stop"
    assert done.usage is not None
    assert done.usage.total_tokens == 7


def test_stream_chunk_tool_call_delta_not_dropped_when_finish_reason_present():
    """A terminal chunk that carries BOTH the final tool_call arguments
    fragment AND finish_reason must yield a tool_call_delta event, not a
    done event.  Otherwise the last arguments fragment is silently lost
    and the tool-call JSON ends up truncated.

    Regression test for the bug that caused sub_agent calls to fail with
    ``arguments_parse_error`` when the provider (e.g. xfyun/GLM) sent the
    last arguments fragment alongside ``finish_reason=tool_calls``.
    """
    profile = {}  # empty profile → all defaults (choices.0.delta.tool_calls etc.)

    chunk = {
        "choices": [
            {
                "index": 0,
                "delta": {
                    "tool_calls": [
                        {
                            "index": 0,
                            "function": {"arguments": '"key": "value"}'},
                        }
                    ]
                },
                "finish_reason": "tool_calls",
            }
        ]
    }
    event = normalize_stream_chunk_with_profile(chunk, profile)

    assert event is not None
    assert event.kind == "tool_call_delta"
    assert event.metadata["tool_calls_delta"] == chunk["choices"][0]["delta"]["tool_calls"]


def test_stream_chunk_pure_finish_reason_yields_finish():
    """A finish reason ends generation but not the provider transport."""
    profile = {}

    chunk = {
        "choices": [
            {"index": 0, "delta": {}, "finish_reason": "stop"}
        ]
    }
    event = normalize_stream_chunk_with_profile(chunk, profile)

    assert event is not None
    assert event.kind == "finish"
    assert event.finish_reason == "stop"
    assert event.metadata["finish_reason"] == "stop"


def test_stream_chunk_preserves_usage_on_finish_event():
    event = normalize_stream_chunk_with_profile(
        {
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        },
        {},
    )

    assert event is not None
    assert event.kind == "finish"
    assert event.usage is not None
    assert event.usage.prompt_tokens == 100
    assert event.usage.completion_tokens == 20


def test_stream_chunk_keeps_finish_reason_on_terminal_content_and_tool_deltas():
    content = normalize_stream_chunk_with_profile(
        {
            "choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}],
        },
        {},
    )
    tool = normalize_stream_chunk_with_profile(
        {
            "choices": [{
                "delta": {"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]},
                "finish_reason": "tool_calls",
            }],
        },
        {},
    )

    assert content is not None
    assert content.kind == "content_delta"
    assert content.finish_reason == "stop"
    assert tool is not None
    assert tool.kind == "tool_call_delta"
    assert tool.finish_reason == "tool_calls"


def test_stream_chunk_keeps_inline_usage_on_terminal_content_delta():
    event = normalize_stream_chunk_with_profile(
        {
            "choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        },
        {},
    )

    assert event is not None
    assert event.kind == "content_delta"
    assert event.finish_reason == "stop"
    assert event.usage is not None
    assert event.usage.total_tokens == 120


def test_non_stream_response_uses_profile_paths():
    profile = {
        "non_stream_response": {
            "content": "data.message.text",
            "reasoning": "data.message.reason",
            "tool_calls": "data.message.calls",
            "finish_reason": "data.finish",
            "usage": "data.tokens",
        }
    }
    response = {
        "data": {
            "message": {
                "text": "answer",
                "reason": "inspect",
                "calls": [{"id": "call-1", "function": {"name": "read_file"}}],
            },
            "finish": "tool_calls",
            "tokens": {"prompt_tokens": 5, "completion_tokens": 6, "total_tokens": 11},
        }
    }

    normalized = normalize_response_with_profile(response, profile)

    assert normalized == {
        "content": "answer",
        "thinking": "inspect",
        "tool_calls": [{"id": "call-1", "function": {"name": "read_file"}}],
        "finish_reason": "tool_calls",
        "usage": {"prompt_tokens": 5, "completion_tokens": 6, "total_tokens": 11},
    }


def test_build_profiled_openai_request_applies_endpoint_body_thinking_and_stream():
    profile = {
        "endpoint": "custom/chat",
        "request": {
            "body": {
                "custom_mode": "coding",
                "budget": "$thinking_budget",
            },
            "thinking": {
                "when_enabled": {
                    "custom_thinking": {
                        "budget": "$thinking_budget",
                    }
                }
            },
            "unsupported_fields": ["temperature"],
        },
    }

    assembled = build_profiled_openai_request(
        LLMRequest(
            messages=[ChatMessage(role="user", content="hello")],
            model="model-1",
            temperature=0.7,
            max_tokens=100,
        ),
        profile,
        stream=True,
        thinking_enabled=True,
        thinking_budget=2048,
    )

    assert assembled["endpoint"] == "/custom/chat"
    assert assembled["payload"] == {
        "model": "model-1",
        "messages": [{"role": "user", "content": "hello"}],
        "max_tokens": 100,
        "stream": True,
        "stream_options": {"include_usage": True},
        "custom_mode": "coding",
        "budget": 2048,
        "custom_thinking": {"budget": 2048},
    }


def test_anthropic_request_and_response_use_profile_paths():
    profile = {
        "endpoint": "messages",
        "request": {
            "thinking": {
                "when_enabled": {
                    "thinking": {
                        "type": "enabled",
                        "budget_tokens": "$thinking_budget",
                    }
                }
            }
        },
        "non_stream_response": {
            "content_blocks": "data.blocks",
            "usage": "data.usage",
        },
    }

    assembled = build_profiled_anthropic_request(
        [
            {"role": "system", "content": "system one"},
            {"role": "system", "content": "system two"},
            {"role": "user", "content": "hello"},
        ],
        profile,
        model="claude-test",
        max_tokens=100,
        temperature=0.2,
        thinking_enabled=True,
        thinking_budget=4096,
    )

    assert assembled["endpoint"] == "/messages"
    assert assembled["payload"] == {
        "model": "claude-test",
        "messages": [{"role": "user", "content": "hello"}],
        # Manual Anthropic thinking requires budget_tokens < max_tokens; the
        # builder expands an undersized legacy output ceiling to keep this
        # request valid.
        "max_tokens": 4097,
        "temperature": 0.2,
        "system": "system one\nsystem two",
        "thinking": {"type": "enabled", "budget_tokens": 4096},
    }

    normalized = normalize_anthropic_response_with_profile(
        {
            "data": {
                "blocks": [
                    {"type": "thinking", "thinking": "inspect"},
                    {"type": "text", "text": "answer"},
                ],
                "usage": {"input_tokens": 7, "output_tokens": 8},
            },
            "stop_reason": "end_turn",
        },
        profile,
    )

    assert normalized == {
        "content": "answer",
        "thinking": "inspect",
        "usage": {"prompt_tokens": 7, "completion_tokens": 8, "total_tokens": 15},
        "finish_reason": "end_turn",
        "provider_state": {
            "protocol": "anthropic-messages",
            "profile_id": "",
            "content_blocks": [
                {"type": "thinking", "thinking": "inspect"},
                {"type": "text", "text": "answer"},
            ],
        },
    }


def test_anthropic_request_converts_openai_image_url_content_blocks():
    assembled = build_profiled_anthropic_request(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "describe"},
                    {
                        "type": "image_url",
                        "image_url": {"url": "data:image/png;base64,AA==", "detail": "auto"},
                    },
                ],
            }
        ],
        {},
        model="claude-test",
        max_tokens=100,
        temperature=0.2,
    )

    assert assembled["payload"]["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "describe"},
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": "AA==",
                    },
                },
            ],
        }
    ]


def _builtin_profiles() -> dict[str, dict[str, object]]:
    profile_dir = Path(__file__).resolve().parents[1] / "config" / "llm_adapters"
    return load_adapter_profiles_from_dirs([profile_dir])


def _text_request(model: str) -> LLMRequest:
    return LLMRequest(
        messages=[
            ChatMessage(role="system", content="system"),
            ChatMessage(role="user", content="hello"),
        ],
        model=model,
        temperature=0.2,
        max_tokens=100,
    )


def test_sub_agent_late_context_stays_at_provider_history_tail():
    late_context = "[Request-local sub-agent context]\nname: reviewer\nsummary: current"
    request = LLMRequest(
        messages=[
            ChatMessage(role="system", content="stable system"),
            ChatMessage(role="user", content="durable task"),
            ChatMessage(role="assistant", content="durable answer"),
            ChatMessage(role="user", content=late_context),
        ],
        model="test-model",
        temperature=0.2,
        max_tokens=100,
    )

    openai = build_profiled_openai_request(
        request,
        {"id": "openai", "protocol": "openai-chat-completions"},
    )["payload"]
    assert openai["messages"][-1] == {"role": "user", "content": late_context}

    responses = build_profiled_responses_request(
        request,
        {"id": "responses", "protocol": "openai-responses"},
    )["payload"]
    assert responses["input"][-1]["role"] == "user"
    assert responses["input"][-1]["content"][-1]["text"] == late_context

    anthropic = build_profiled_anthropic_request(
        [message.to_dict() for message in request.messages],
        {"id": "anthropic", "protocol": "anthropic-messages"},
        model=request.model,
        max_tokens=100,
        temperature=0.2,
    )["payload"]
    assert anthropic["messages"][-1] == {"role": "user", "content": late_context}
    assert late_context not in anthropic["system"]

    gemini = build_profiled_gemini_request(
        request,
        {"id": "gemini", "protocol": "gemini-generative-language"},
    )["payload"]
    assert gemini["contents"][-1] == {"role": "user", "parts": [{"text": late_context}]}
    assert late_context not in json.dumps(gemini.get("systemInstruction", {}), ensure_ascii=False)


def test_member_wake_tail_roles_and_provider_fallbacks_preserve_normal_systems():
    wake = "子代理 worker 已完成。"
    request = LLMRequest(
        messages=[
            ChatMessage(role="system", content="stable system"),
            ChatMessage(role="user", content="durable task"),
            ChatMessage(role="system", content="ordinary system"),
            ChatMessage(role="assistant", content="durable answer"),
            ChatMessage(
                role="system",
                content=wake,
                metadata={"origin": "member_wake", TAIL_SYSTEM_MESSAGE_MARKER: True},
            ),
        ],
        model="test-model",
        temperature=0.2,
        max_tokens=100,
    )

    openai = build_profiled_openai_request(
        request,
        {"id": "openai", "protocol": "openai-chat-completions"},
    )["payload"]
    assert [message["role"] for message in openai["messages"]] == [
        "system", "user", "system", "assistant", "system",
    ]
    assert openai["messages"][-1]["content"] == wake

    responses = build_profiled_responses_request(
        request,
        {"id": "responses", "protocol": "openai-responses"},
    )["payload"]
    assert [item["role"] for item in responses["input"] if item.get("type") == "message"] == [
        "developer", "user", "developer", "assistant", "developer",
    ]
    assert responses["input"][-1]["role"] == "developer"
    assert responses["input"][-1]["content"][-1]["text"] == wake

    anthropic = build_profiled_anthropic_request(
        [message.to_dict() for message in request.messages],
        {"id": "anthropic", "protocol": "anthropic-messages"},
        model=request.model,
        max_tokens=100,
        temperature=0.2,
    )["payload"]
    assert anthropic["system"] == "stable system\nordinary system"
    assert [message["role"] for message in anthropic["messages"]] == [
        "user", "assistant", "user",
    ]
    assert anthropic["messages"][-1] == {
        "role": "user",
        "content": wake,
    }
    assert wake not in anthropic["system"]

    gemini = build_profiled_gemini_request(
        request,
        {"id": "gemini", "protocol": "gemini-generative-language"},
    )["payload"]
    assert gemini["systemInstruction"] == {
        "parts": [{"text": "stable system"}, {"text": "ordinary system"}],
    }
    assert [content["role"] for content in gemini["contents"]] == [
        "user", "model", "user",
    ]
    assert gemini["contents"][-1] == {
        "role": "user",
        "parts": [{"text": wake}],
    }
    assert wake not in json.dumps(gemini["systemInstruction"], ensure_ascii=False)


def test_historical_member_wake_stays_in_provider_order_and_native_user_history():
    old_wake = "旧唤醒"
    current_wake = "当前唤醒"
    request = LLMRequest(
        messages=[
            ChatMessage(role="system", content="stable system"),
            ChatMessage(
                role="system",
                content=old_wake,
                metadata={
                    "origin": "member_wake",
                    "turn_id": "turn-old",
                    TAIL_SYSTEM_MESSAGE_MARKER: True,
                    HISTORICAL_TAIL_SYSTEM_MESSAGE_MARKER: True,
                },
            ),
            ChatMessage(role="user", content="durable task"),
            ChatMessage(
                role="system",
                content=current_wake,
                metadata={
                    "origin": "member_wake",
                    "turn_id": "turn-current",
                    TAIL_SYSTEM_MESSAGE_MARKER: True,
                },
            ),
        ],
        model="test-model",
        temperature=0.2,
        max_tokens=100,
    )

    openai = build_profiled_openai_request(
        request,
        {"id": "openai", "protocol": "openai-chat-completions"},
    )["payload"]
    assert [message["role"] for message in openai["messages"]] == [
        "system", "system", "user", "system",
    ]
    assert [message["content"] for message in openai["messages"]] == [
        "stable system", old_wake, "durable task", current_wake,
    ]

    responses = build_profiled_responses_request(
        request,
        {"id": "responses", "protocol": "openai-responses"},
    )["payload"]
    response_messages = [item for item in responses["input"] if item.get("type") == "message"]
    assert [item["role"] for item in response_messages] == [
        "developer", "developer", "user", "developer",
    ]
    assert [item["content"][-1]["text"] for item in response_messages] == [
        "stable system", old_wake, "durable task", current_wake,
    ]

    anthropic = build_profiled_anthropic_request(
        [message.to_dict() for message in request.messages],
        {"id": "anthropic", "protocol": "anthropic-messages"},
        model=request.model,
        max_tokens=100,
        temperature=0.2,
    )["payload"]
    assert anthropic["system"] == "stable system"
    assert [message["role"] for message in anthropic["messages"]] == ["user", "user", "user"]
    assert [message["content"] for message in anthropic["messages"]] == [
        old_wake, "durable task", current_wake,
    ]
    assert old_wake not in anthropic["system"]

    gemini = build_profiled_gemini_request(
        request,
        {"id": "gemini", "protocol": "gemini-generative-language"},
    )["payload"]
    assert gemini["systemInstruction"] == {
        "parts": [{"text": "stable system"}],
    }
    assert [content["role"] for content in gemini["contents"]] == ["user", "user", "user"]
    assert [content["parts"][0]["text"] for content in gemini["contents"]] == [
        old_wake, "durable task", current_wake,
    ]
    assert old_wake not in json.dumps(gemini["systemInstruction"], ensure_ascii=False)


def test_reasoning_levels_normalize_to_six_canonical_values_and_keep_aliases():
    assert REASONING_LEVELS == ("off", "light", "medium", "high", "xhigh", "max")
    assert normalize_reasoning_level("minimal") == "light"
    assert normalize_reasoning_level("medium") == "medium"
    assert normalize_reasoning_level("xh") == "xhigh"
    assert normalize_reasoning_level("ultra") == "max"
    assert normalize_reasoning_level("unknown", "xhigh") == "xhigh"
    assert reasoning_level_from_legacy(reasoning_effort="xh") == "xhigh"
    assert reasoning_level_from_legacy(thinking_enabled=True) == "high"


def test_builtin_adapter_profiles_define_medium_and_xhigh_presets():
    profiles = _builtin_profiles()
    expected = set(REASONING_LEVELS)
    for profile_id, profile in profiles.items():
        presets = ((profile.get("request") or {}).get("reasoning") or {}).get("presets")
        if isinstance(presets, dict):
            assert set(presets) == expected, profile_id


def test_declared_reasoning_levels_stay_inside_each_profile_presets():
    """A ladder may only offer grades the model can actually tell apart.

    Guard for the fixed-six-level defect: two selectable levels that resolve to
    the same provider payload (or a level the profile never defined, or an
    ``off`` the adapter cannot honor) must never both reach the UI.
    """
    declared_somewhere = 0
    for profile_id, profile in _builtin_profiles().items():
        ladder = declared_reasoning_levels(profile)
        if not ladder:
            continue
        declared_somewhere += 1
        presets = ((profile.get("request") or {}).get("reasoning") or {}).get("presets")
        assert isinstance(presets, dict), profile_id
        payloads = []
        for item in ladder:
            assert item["value"] in presets, (profile_id, item)
            if item["value"] == "off":
                assert reasoning_off_supported(profile), profile_id
            payloads.append(json.dumps(presets[item["value"]], sort_keys=True))
        assert len({item["value"] for item in ladder}) == len(ladder), profile_id
        assert len(set(payloads)) == len(payloads), profile_id
    assert declared_somewhere > 0


def test_declared_reasoning_levels_reject_unknown_ids_and_an_unhonorable_off():
    assert declared_reasoning_levels(
        {
            "reasoning": {
                "off_supported": False,
                "levels": [
                    "off",
                    "light",
                    "nonsense",
                    {"id": "max", "label": "最高"},
                    "low",
                    {"value": "medium", "name": "中"},
                ],
            }
        }
    ) == [
        {"value": "light", "label": ""},
        {"value": "max", "label": "最高"},
        {"value": "medium", "label": "中"},
    ]
    # No declaration at all keeps the product ladder rather than inventing one.
    assert declared_reasoning_levels({"reasoning": {}}) == []
    assert declared_reasoning_levels({}) == []


def test_a_model_declaration_replaces_the_profile_ladder():
    profiles = _builtin_profiles()
    merged = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_id="glm-4.6",
        model_extra={"reasoning": {"levels": [{"id": "light", "label": "低"}]}},
    )
    assert declared_reasoning_levels(merged) == [{"value": "light", "label": "低"}]
    assert declared_reasoning_levels(profiles["glm"]) != [{"value": "light", "label": "低"}]


@pytest.mark.parametrize("capability", ["multimodal", "text"])
def test_deepseek_chat_sends_tool_results_as_strings(capability):
    profiles = _builtin_profiles()
    model = "deepseek-v4.1-flash"
    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://opencode.ai/inference/go/v1",
        model_id=model,
    )
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
    text = [{"type": "text", "text": "first"}, {"type": "text", "text": "second"}]
    request = LLMRequest(
        model=model,
        messages=[
            ChatMessage(role="user", content=[text[0], image]),
            ChatMessage(role="tool", tool_call_id="live", content=[*text, image]),
            ChatMessage(role="tool", tool_call_id="replayed", content=text),
            ChatMessage(role="tool", tool_call_id="plain", content="unchanged"),
            ChatMessage(role="tool", tool_call_id="image-only", content=[image]),
        ],
    )

    messages = build_profiled_openai_request(
        request, profile, stream=True, capability=capability
    )["payload"]["messages"]

    assert messages[0]["content"] == ([text[0], image] if capability == "multimodal" else [text[0]])
    assert messages[1:] == [
        {"role": "tool", "tool_call_id": "live", "content": "first\nsecond"},
        {"role": "tool", "tool_call_id": "replayed", "content": "first\nsecond"},
        {"role": "tool", "tool_call_id": "plain", "content": "unchanged"},
        {"role": "tool", "tool_call_id": "image-only", "content": ""},
    ]
    assert request.messages[1].content == [*text, image]
    generic_messages = build_profiled_openai_request(
        request, profiles["openai-chat"], capability="multimodal"
    )["payload"]["messages"]
    assert generic_messages[1]["content"] == [*text, image]


def test_deepseek_reasoning_mapping_is_off_low_high_high_max():
    profile = _builtin_profiles()["deepseek-chat"]
    expected = {
        "off": ("disabled", None),
        "light": ("enabled", "low"),
        "medium": ("enabled", "high"),
        "high": ("enabled", "high"),
        "xhigh": ("enabled", "high"),
        "max": ("enabled", "max"),
    }
    for level, (thinking_type, effort) in expected.items():
        payload = build_profiled_openai_request(
            _text_request("deepseek-chat"),
            profile,
            reasoning_level=level,
        )["payload"]
        assert payload["thinking"]["type"] == thinking_type
        if effort is None:
            assert "reasoning_effort" not in payload
        else:
            assert payload["reasoning_effort"] == effort


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gpt-5", {"reasoning_effort": "medium"}),
        ("deepseek-chat", {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}),
        ("glm-5", {"thinking": {"type": "enabled"}, "reasoning_effort": "high"}),
        ("kimi-k2", {"reasoning_effort": "high"}),
        ("qwen3", {"enable_thinking": True, "reasoning_effort": "medium"}),
        ("grok-4", {"reasoning_effort": "medium"}),
    ],
)
def test_builtin_openai_compatible_profiles_emit_final_reasoning_json(model, expected):
    profiles = _builtin_profiles()
    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_id=model,
    )

    assembled = build_profiled_openai_request(
        _text_request(model),
        profile,
        reasoning_level="high",
    )

    payload = assembled["payload"]
    assert {key: payload.get(key) for key in expected} == expected
    assert "reasoning" not in payload


def test_builtin_openai_and_responses_off_have_no_reasoning_field():
    profiles = _builtin_profiles()

    openai_profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="openai",
        base_url="https://gateway.example/v1",
        model_id="gpt-5",
    )
    openai_payload = build_profiled_openai_request(
        _text_request("gpt-5"),
        openai_profile,
        reasoning_level="off",
    )["payload"]
    assert "reasoning_effort" not in openai_payload
    assert "thinking" not in openai_payload

    responses_profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="responses",
        base_url="https://gateway.example/v1",
        model_id="gpt-5",
    )
    responses_payload = build_profiled_responses_request(
        _text_request("gpt-5"),
        responses_profile,
        reasoning_level="off",
    )["payload"]
    assert "reasoning" not in responses_payload
    assert "reasoning_effort" not in responses_payload


def test_builtin_responses_profile_uses_nested_reasoning_effort():
    profiles = _builtin_profiles()
    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="responses",
        base_url="https://gateway.example/v1",
        model_id="gpt-5",
    )

    assembled = build_profiled_responses_request(
        _text_request("gpt-5"),
        profile,
        reasoning_level="high",
    )

    assert assembled["endpoint"] == "/responses"
    assert assembled["payload"]["reasoning"] == {"effort": "medium"}
    assert "messages" not in assembled["payload"]
    assert assembled["payload"]["input"][0]["role"] == "developer"


def test_builtin_anthropic_profiles_emit_budget_or_adaptive_reasoning_json():
    profiles = _builtin_profiles()
    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="anthropic",
        base_url="https://api.anthropic.example",
        model_id="claude-3-5-sonnet",
    )
    assembled = build_profiled_anthropic_request(
        [message.to_dict() for message in _text_request("claude-3-5-sonnet").messages],
        profile,
        model="claude-3-5-sonnet",
        max_tokens=100,
        temperature=0.2,
        reasoning_level="high",
        thinking_budget=10000,
    )
    assert assembled["payload"]["thinking"] == {
        "type": "enabled",
        "budget_tokens": 8192,
    }

    adaptive = build_profiled_anthropic_request(
        [message.to_dict() for message in _text_request("claude-opus-4").messages],
        profiles["anthropic-adaptive"],
        model="claude-opus-4",
        max_tokens=100,
        temperature=0.2,
        reasoning_level="max",
    )
    assert adaptive["payload"]["thinking"] == {"type": "adaptive"}
    assert adaptive["payload"]["output_config"] == {"effort": "max"}

    disabled = build_profiled_anthropic_request(
        [message.to_dict() for message in _text_request("claude-3-5-sonnet").messages],
        profile,
        model="claude-3-5-sonnet",
        max_tokens=100,
        temperature=0.2,
        reasoning_level="off",
    )
    assert "thinking" not in disabled["payload"]


def test_anthropic_manual_thinking_is_valid_and_drops_sampling_controls():
    profiles = _builtin_profiles()
    profile = profiles["anthropic-messages"]

    assembled = build_profiled_anthropic_request(
        [message.to_dict() for message in _text_request("claude-haiku-4-5").messages],
        profile,
        model="claude-haiku-4-5",
        max_tokens=100,
        temperature=0.2,
        top_p=0.8,
        reasoning_level="light",
        thinking_budget=512,
    )

    assert assembled["payload"]["thinking"] == {
        "type": "enabled",
        "budget_tokens": 1024,
    }
    assert assembled["payload"]["max_tokens"] == 1025
    assert "temperature" not in assembled["payload"]
    assert "top_p" not in assembled["payload"]


def test_anthropic_model_generation_profiles_are_not_overbroad():
    profiles = _builtin_profiles()

    def resolve(model: str) -> str:
        return resolve_adapter_profile_from_profiles(
            profiles,
            api_type="anthropic",
            base_url="https://api.codex666ai.com",
            model_id=model,
        )["id"]

    assert resolve("claude-opus-4-6") == "anthropic-adaptive"
    assert resolve("claude-sonnet-5") == "anthropic-adaptive"
    assert resolve("claude-opus-5-thinking") == "anthropic-always-on"
    assert resolve("claude-haiku-4-5") == "anthropic-messages"

    adaptive_off = build_profiled_anthropic_request(
        [message.to_dict() for message in _text_request("claude-opus-4-6").messages],
        profiles["anthropic-adaptive"],
        model="claude-opus-4-6",
        max_tokens=100,
        temperature=0.2,
        reasoning_level="off",
    )["payload"]
    assert "thinking" not in adaptive_off
    assert "temperature" not in adaptive_off


def test_builtin_gemini_profiles_separate_25_flash_3_and_non_reasoning_models():
    profiles = _builtin_profiles()

    flash = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="gemini",
        base_url="https://generativelanguage.googleapis.com",
        model_id="gemini-2.5-flash",
    )
    flash_high = build_profiled_gemini_request(
        _text_request("gemini-2.5-flash"), flash, reasoning_level="high"
    )["payload"]
    flash_off = build_profiled_gemini_request(
        _text_request("gemini-2.5-flash"), flash, reasoning_level="off"
    )["payload"]
    assert flash["id"] == "gemini-25-flash"
    assert flash_high["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 8192}
    assert flash_off["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}

    flash3 = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="gemini",
        base_url="https://generativelanguage.googleapis.com",
        model_id="gemini-3-flash-preview",
    )
    flash3_payload = build_profiled_gemini_request(
        _text_request("gemini-3-flash-preview"), flash3, reasoning_level="light"
    )["payload"]
    assert flash3["id"] == "gemini-3-flash"
    assert flash3_payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}

    non_reasoning = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="gemini",
        base_url="https://generativelanguage.googleapis.com",
        model_id="gemini-2.0-flash",
    )
    non_reasoning_payload = build_profiled_gemini_request(
        _text_request("gemini-2.0-flash"), non_reasoning, reasoning_level="max"
    )["payload"]
    assert non_reasoning["id"] == "gemini-non-reasoning"
    assert "thinkingConfig" not in non_reasoning_payload.get("generationConfig", {})


def test_builtin_gemini_profile_uses_native_contents_and_thinking_config():
    profiles = _builtin_profiles()
    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="gemini",
        base_url="https://generativelanguage.googleapis.com",
        model_id="gemini-2.5-pro",
    )
    assembled = build_profiled_gemini_request(
        _text_request("gemini-2.5-pro"),
        profile,
        reasoning_level="high",
    )

    assert assembled["endpoint"] == "/v1beta/models/gemini-2.5-pro:generateContent"
    assert assembled["payload"]["systemInstruction"] == {"parts": [{"text": "system"}]}
    assert assembled["payload"]["contents"] == [
        {"role": "user", "parts": [{"text": "hello"}]},
    ]
    assert assembled["payload"]["generationConfig"]["thinkingConfig"] == {
        "thinkingBudget": 8192,
    }
    assert "reasoning_effort" not in assembled["payload"]


def test_media_profile_never_injects_reasoning_fields():
    profiles = _builtin_profiles()
    profile = resolve_adapter_profile_from_profiles(
        profiles,
        api_type="gemini",
        base_url="https://generativelanguage.googleapis.com",
        model_id="gemini-3-pro-image",
    )
    assembled = build_profiled_gemini_request(
        _text_request("gemini-3-pro-image"),
        profile,
        thinking_enabled=True,
        reasoning_effort="high",
    )

    payload = assembled["payload"]
    assert profile["id"] == "gemini-media"
    assert "reasoning_effort" not in payload
    assert "reasoning" not in payload
    assert "thinking" not in payload
    assert "enable_thinking" not in payload
    assert "thinkingConfig" not in payload.get("generationConfig", {})


def test_gemini_empty_usage_metadata_is_absent():
    response = normalize_gemini_response_with_profile(
        {"candidates": [], "usageMetadata": {}},
        {},
    )
    assert response["usage"] is None
    assert normalize_gemini_stream_event({"usageMetadata": {}}, {}) is None


def test_legacy_profile_honors_reasoning_level_and_explicit_off():
    profile = {
        "request": {
            "thinking": {
                "when_enabled": {
                    "thinking": {"type": "enabled", "budget_tokens": "$thinking_budget"},
                },
            },
        },
    }

    high: dict[str, object] = {}
    apply_thinking_payload(
        high,
        profile=profile,
        thinking_budget=4321,
        reasoning_level="high",
    )
    assert high == {"thinking": {"type": "enabled", "budget_tokens": 4321}}

    off: dict[str, object] = {}
    apply_thinking_payload(
        off,
        profile=profile,
        thinking_budget=4321,
        reasoning_level="off",
    )
    assert off == {}


def test_client_forces_reasoning_off_when_model_does_not_support_thinking():
    config = LLMConfig(
        provider_name="gateway",
        provider_id="gateway",
        provider_api_type="openai",
        base_url="https://gateway.example/v1",
        api_key="secret",
        model_record_id="plain-model",
        model_id="plain-model",
        display_name="Plain model",
        thinking_supported=False,
    )
    client = CoreHttpLLMClient(
        config=config,
        adapter_profile=_builtin_profiles()["openai-chat"],
        thinking_enabled=True,
        thinking_budget=10000,
        reasoning_level="high",
        max_tokens=100,
        temperature=0.2,
    )

    assembled = client._assemble_request(_text_request("plain-model"), stream=False)

    assert client.reasoning_level == "off"
    assert "reasoning_effort" not in assembled["payload"]
    assert "thinking" not in assembled["payload"]


def test_always_on_profile_reports_off_as_unsupported():
    assert reasoning_off_supported(_builtin_profiles()["glm"]) is False
    assert reasoning_off_supported(_builtin_profiles()["kimi"]) is False
    assert reasoning_off_supported(_builtin_profiles()["always-on"]) is False


def test_openai_provider_state_round_trips_only_for_the_same_model_and_profile():
    profile = {"id": "deepseek-chat", "protocol": "openai-chat-completions"}
    state = {
        "protocol": "openai-chat-completions",
        "profile_id": "deepseek-chat",
        "model": "deepseek-chat",
        "message_fields": {"reasoning_content": "opaque reasoning"},
    }
    request = LLMRequest(
        model="deepseek-chat",
        messages=[
            ChatMessage(role="user", content="continue"),
            ChatMessage(role="assistant", content="tool next", provider_state=state),
        ],
    )

    replayed = build_profiled_openai_request(request, profile)["payload"]["messages"]
    assert replayed[1]["reasoning_content"] == "opaque reasoning"

    wrong_model = build_profiled_openai_request(
        LLMRequest(model="other-model", messages=request.messages),
        profile,
    )["payload"]["messages"]
    assert "reasoning_content" not in wrong_model[1]


def test_anthropic_provider_state_and_tool_results_round_trip():
    profile = {"id": "anthropic-messages", "protocol": "anthropic-messages"}
    state = {
        "protocol": "anthropic-messages",
        "profile_id": "anthropic-messages",
        "model": "claude-test",
        "content_blocks": [
            {"type": "thinking", "thinking": "opaque", "signature": "sig"},
            {"type": "text", "text": "calling tools"},
            {"type": "tool_use", "id": "tool-1", "name": "one", "input": {"a": 1}},
            {"type": "tool_use", "id": "tool-2", "name": "two", "input": {"b": 2}},
        ],
    }
    payload = build_profiled_anthropic_request(
        [
            {"role": "user", "content": "run both"},
            {"role": "assistant", "content": "calling tools", "provider_state": state},
            {"role": "tool", "tool_call_id": "tool-1", "content": "one result"},
            {"role": "tool", "tool_call_id": "tool-2", "content": "two result"},
        ],
        profile,
        model="claude-test",
        max_tokens=100,
        temperature=0.2,
    )["payload"]

    assert payload["messages"][1] == {
        "role": "assistant",
        "content": state["content_blocks"],
    }
    assert payload["messages"][2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "tool-1", "content": "one result"},
            {"type": "tool_result", "tool_use_id": "tool-2", "content": "two result"},
        ],
    }
    assert "provider_state" not in str(payload)


def test_responses_provider_state_replaces_synthesized_assistant_items():
    profile = {"id": "openai-responses", "protocol": "openai-responses"}
    output = [
        {"type": "reasoning", "id": "reason-1", "summary": [{"type": "summary_text", "text": "opaque"}]},
        {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "call"}]},
        {"type": "function_call", "id": "fc-1", "call_id": "fc-1", "name": "lookup", "arguments": "{}"},
    ]
    state = {
        "protocol": "openai-responses",
        "profile_id": "openai-responses",
        "model": "gpt-5",
        "output": output,
    }
    request = LLMRequest(
        model="gpt-5",
        messages=[
            ChatMessage(role="user", content="lookup"),
            ChatMessage(role="assistant", content="call", provider_state=state),
            ChatMessage(role="tool", tool_call_id="fc-1", content="found"),
        ],
    )

    payload = build_profiled_responses_request(request, profile)["payload"]
    assert payload["input"] == [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "lookup"}]},
        *output,
        {"type": "function_call_output", "call_id": "fc-1", "output": "found"},
    ]


def test_gemini_provider_state_restores_thought_signature_and_function_call():
    profile = {"id": "gemini", "protocol": "gemini-generative-language"}
    native_content = {
        "role": "model",
        "parts": [
            {"thought": True, "text": "opaque", "thoughtSignature": "sig"},
            {"functionCall": {"name": "lookup", "args": {"q": "x"}}, "thoughtSignature": "sig"},
        ],
    }
    request = LLMRequest(
        model="gemini-3-flash-preview",
        messages=[
            ChatMessage(role="user", content="lookup"),
            ChatMessage(
                role="assistant",
                content="calling",
                provider_state={
                    "protocol": "gemini-generative-language",
                    "profile_id": "gemini",
                    "model": "gemini-3-flash-preview",
                    "content": native_content,
                },
            ),
            ChatMessage(role="tool", name="lookup", content="result"),
        ],
    )

    payload = build_profiled_gemini_request(request, profile)["payload"]
    assert payload["contents"][1] == native_content


def test_provider_state_is_extracted_from_non_stream_responses():
    openai = normalize_response_with_profile(
        {"choices": [{"message": {"content": "ok", "reasoning_content": "opaque"}}]},
        {"id": "deepseek-chat"},
        model="deepseek-chat",
    )
    assert openai["provider_state"]["message_fields"] == {"reasoning_content": "opaque"}

    responses = normalize_responses_response_with_profile(
        {"output": [{"type": "reasoning", "id": "r1", "summary": []}]},
        {"id": "openai-responses"},
        model="gpt-5",
    )
    assert responses["provider_state"]["output"][0]["id"] == "r1"

    gemini = normalize_gemini_response_with_profile(
        {
            "candidates": [{
                "content": {"role": "model", "parts": [{"thought": True, "text": "opaque", "thoughtSignature": "sig"}]},
            }],
        },
        {"id": "gemini"},
        model="gemini-3-flash-preview",
    )
    assert gemini["provider_state"]["content"]["parts"][0]["thoughtSignature"] == "sig"


def test_stream_provider_state_accumulates_and_hides_text_only_snapshots():
    profile = {"id": "anthropic-messages"}
    state = update_provider_stream_state(
        None,
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "a"}},
        profile=profile,
        protocol="anthropic-messages",
        model="claude-test",
    )
    state = update_provider_stream_state(
        state,
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        profile=profile,
        protocol="anthropic-messages",
        model="claude-test",
    )
    assert finalize_provider_stream_state(state)["content_blocks"][0]["signature"] == "sig"

    text_only = update_provider_stream_state(
        None,
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "answer"}},
        profile=profile,
        protocol="anthropic-messages",
        model="claude-test",
    )
    assert finalize_provider_stream_state(text_only) is None


def _http_client_for_test(*, model: str = "deepseek-chat") -> CoreHttpLLMClient:
    profiles = _builtin_profiles()
    return CoreHttpLLMClient(
        config=LLMConfig(
            provider_name="gateway",
            provider_id="gateway",
            provider_api_type="openai",
            base_url="https://gateway.example/v1",
            api_key="secret",
            model_record_id=model,
            model_id=model,
            display_name=model,
            thinking_supported=True,
            thinking_budget=10000,
        ),
        adapter_profile=profiles["deepseek-chat"],
        thinking_enabled=False,
        thinking_budget=10000,
        reasoning_level="off",
        max_tokens=100,
        temperature=0.2,
    )


@pytest.mark.asyncio
async def test_core_http_llm_client_complete_sends_profile_payload_and_keeps_provider_state(monkeypatch):
    requests: list[dict[str, object]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [{
                    "message": {
                        "content": "answer",
                        "reasoning_content": "opaque",
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
            },
        )

    real_async_client = cli_module.httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(cli_module.httpx, "AsyncClient", client_factory)
    client = _http_client_for_test()

    response = await client.complete(_text_request("deepseek-chat"))

    assert requests[0]["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in requests[0]
    assert response.content == "answer"
    assert response.thinking == "opaque"
    assert response.usage is not None and response.usage.total_tokens == 5
    assert response.provider_state == {
        "protocol": "openai-chat-completions",
        "profile_id": "deepseek-chat",
        "model": "deepseek-chat",
        "message_fields": {"reasoning_content": "opaque"},
    }


@pytest.mark.asyncio
async def test_core_http_llm_client_stream_accumulates_state_and_emits_done_after_done_marker(monkeypatch):
    requests: list[dict[str, object]] = []
    sse = "\n".join([
        'data:{"choices":[{"delta":{"reasoning_content":"think"}}]}',
        'data: {"choices":[{"delta":{"content":"answer"}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
        'data: {"choices":[],"usage":{"prompt_tokens":4,"completion_tokens":3,"total_tokens":7}}',
        "data:[DONE]",
        "",
    ])

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse.encode("utf-8"),
        )

    real_async_client = cli_module.httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(cli_module.httpx, "AsyncClient", client_factory)
    client = _http_client_for_test()

    events = [event async for event in client.stream(_text_request("deepseek-chat"))]

    assert [event.kind for event in events] == [
        "thinking_delta",
        "content_delta",
        "finish",
        "usage",
        "done",
    ]
    assert requests[0]["stream"] is True
    assert events[-1].provider_state["message_fields"] == {"reasoning_content": "think"}
    assert events[-1].provider_state["model"] == "deepseek-chat"
    assert events[3].usage is not None and events[3].usage.total_tokens == 7


@pytest.mark.asyncio
async def test_core_http_llm_client_accepts_command_code_reasoning_field(monkeypatch):
    sse = "\n".join([
        'data: {"choices":[{"delta":{"content":"","reasoning":"think"}}]}',
        'data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}]}',
        "data: [DONE]",
        "",
    ])

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream"},
            content=sse.encode("utf-8"),
        )

    real_async_client = cli_module.httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(cli_module.httpx, "AsyncClient", client_factory)
    events = [event async for event in _http_client_for_test().stream(_text_request("deepseek-chat"))]

    assert [event.kind for event in events] == ["thinking_delta", "content_delta", "done"]
    assert events[0].content == "think"
    assert events[-1].provider_state["message_fields"] == {"reasoning": "think"}


def test_normalize_openai_response_accepts_command_code_reasoning_field():
    normalized = normalize_response_with_profile(
        {"choices": [{"message": {"content": "answer", "reasoning": "think"}}]},
        {"id": "openai-chat"},
        model="command-code-model",
    )

    assert normalized["thinking"] == "think"
    assert normalized["provider_state"]["message_fields"] == {"reasoning": "think"}


@pytest.mark.asyncio
async def test_core_http_llm_client_does_not_replay_provider_state_after_model_switch(monkeypatch):
    requests: list[dict[str, object]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    real_async_client = cli_module.httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(cli_module.httpx, "AsyncClient", client_factory)
    client = _http_client_for_test()
    state = {
        "protocol": "openai-chat-completions",
        "profile_id": "deepseek-chat",
        "model": "deepseek-chat",
        "message_fields": {"reasoning_content": "must-not-leak"},
    }
    request = LLMRequest(
        model="other-model",
        messages=[
            ChatMessage(role="user", content="continue"),
            ChatMessage(role="assistant", content="previous", provider_state=state),
        ],
    )

    await client.complete(request)

    assert "reasoning_content" not in requests[0]["messages"][1]
