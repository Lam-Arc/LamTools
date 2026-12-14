"""Offline OpenCode Go image regressions at the actual desktop HTTP boundary."""
# (用合成图片验证历史兼容，沿用主线的请求地址和会话路由。)
from __future__ import annotations

import base64
import io
import json
from pathlib import Path

import httpx
from PIL import Image
import pytest

from lamtools_core.llm import ChatMessage, LLMRequest, LLMToolCall
from lamtools_core.llm import http_client
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from lamtools_core.llm.profiles import load_adapter_profiles_from_dirs, resolve_adapter_profile_from_profiles

MODEL = "deepseek-v4.1-flash"
BASE = "https://opencode.ai/inference/go/v1"
WIRE_FORMATS = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}


def picture(fmt="PNG", mime=None):
    buf = io.BytesIO()
    mode = "RGBA" if fmt in {"PNG", "GIF"} else "RGB"
    color = (19, 41, 213, 151) if mode == "RGBA" else (19, 41, 213)
    Image.new(mode, (7, 3), color).save(buf, format=fmt)
    return f"data:{mime or ('image/' + fmt.lower())};base64," + base64.b64encode(buf.getvalue()).decode()


def image(url):
    return {"type": "image_url", "image_url": {"url": url, "detail": "high"}}


def client(profiles, base=BASE, model=MODEL, capability="multimodal"):
    return CoreHttpLLMClient(
        config=LLMConfig(
            provider_id="fixture-provider", provider_name="OpenCode Go fixture",
            provider_api_type="openai", base_url=base, api_key="test-only",
            model_record_id="fixture-record", model_id=model, display_name="fixture",
            capability=capability,
        ),
        adapter_profile=resolve_adapter_profile_from_profiles(
            profiles, api_type="openai", base_url=base, model_id=model,
        ),
        thinking_enabled=False, thinking_budget=0, max_tokens=64, temperature=0,
    )


@pytest.fixture
def profiles():
    # Repository-bundled adapter specifications only; no installed preferences or user config.
    return load_adapter_profiles_from_dirs([Path(__file__).resolve().parents[1] / "config" / "llm_adapters"])


@pytest.fixture
def wire(monkeypatch):
    sent = []

    def receive(request):
        payload = json.loads(request.content)
        sent.append((request, payload))
        if request.url.host == "opencode.ai" and request.url.path.startswith("/inference/go/") and payload["model"] == MODEL:
            for idx, message in enumerate(payload["messages"]):
                content = message.get("content")
                if not isinstance(content, list):
                    continue
                images = [part for part in content if part.get("type") in {"image_url", "input_image"}]
                for image_index, part in enumerate(images):
                    url = part.get("image_url", {}).get("url", "") if isinstance(part.get("image_url"), dict) else ""
                    if isinstance(url, str) and url.startswith(("https://", "http://")):
                        continue
                    try:
                        head, data = url.split(",", 1)
                        assert part["type"] == "image_url"
                        with Image.open(io.BytesIO(base64.b64decode(data, validate=True))) as pic:
                            assert head == f"data:{WIRE_FORMATS[pic.format]};base64"
                            pic.load()
                    except (AssertionError, KeyError, ValueError, OSError):
                        return httpx.Response(400, json={"error": {"message": (
                            f"Upstream request failed: [invalid_request_error] .messages[{idx}].image[{image_index}]: "
                            "You have uploaded an unsupported image. Please make sure your image is valid and has one of the following formats: webp, png, jpeg"
                        )}})
        if payload.get("stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="data: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"index": 0, "message": {"content": "accepted"}, "finish_reason": "stop"}]})

    no_network = httpx.MockTransport(receive)
    monkeypatch.setattr(http_client, "httpx_client_kwargs", lambda _url: {"transport": no_network, "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *args: None)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    return sent


def request(*content):
    return LLMRequest(
        messages=[ChatMessage(role="user", content=entry) for entry in content],
        metadata={"_runtime_session_id": "fixture-session"},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_existing_history_unsupported_image_is_normalized_at_wire(profiles, wire, stream):
    original = picture("BMP")
    png = picture("PNG")
    history = request(*["earlier turn"] * 382, [{"type": "text", "text": "read this"}, image(original)], [image(png)])
    llm = client(profiles)
    if stream:
        assert [event.kind async for event in llm.stream(history)] == ["done"]
    else:
        assert (await llm.complete(history)).content == "accepted"
    outgoing, payload = wire[0]
    assert outgoing.url.path == "/inference/go/openai/v1/chat/completions"
    assert outgoing.headers["x-opencode-session"] == "fixture-session"
    assert payload["messages"][382]["content"][0]["text"] == "read this"
    normalized = payload["messages"][382]["content"][1]["image_url"]
    assert normalized["url"].startswith("data:image/png;base64,")
    assert normalized["detail"] == "high"
    assert payload["messages"][383]["content"] == [image(png)]
    assert history.messages[382].content[1] == image(original)


@pytest.mark.asyncio
async def test_real_png_jpeg_webp_keep_identical_wire_representation(profiles, wire):
    urls = [picture(fmt) for fmt in WIRE_FORMATS]
    urls += ["https://images.example.invalid/file.png"]
    llm = client(profiles)
    await llm.complete(request([image(url) for url in urls]))
    assert wire[0][1]["messages"][0]["content"] == [image(url) for url in urls]


@pytest.mark.asyncio
async def test_format_is_from_bytes_not_mime_and_legacy_inline_content_shape(profiles, wire):
    mislabeled = picture("JPEG", "image/png")
    llm = client(profiles)
    old = {"type": "input_image", "image_url": mislabeled, "detail": "low"}
    await llm.complete(request([old]))
    assert wire[0][1]["messages"][0]["content"] == [{
        "type": "image_url", "image_url": {"url": mislabeled.replace("image/png", "image/jpeg", 1), "detail": "low"},
    }]


@pytest.mark.asyncio
async def test_invalid_inline_image_is_reported_locally_without_sending_private_bytes(profiles, wire):
    secret_fixture = "genuine-test-only-invalid-data"
    corrupt = "data:image/png;base64," + base64.b64encode(secret_fixture.encode()).decode()
    with pytest.raises(ValueError, match=r"messages\[1\].*image\[0\]") as issue:
        await client(profiles).complete(request("earlier turn", [image(corrupt)]))
    assert corrupt not in str(issue.value)
    assert not wire


@pytest.mark.asyncio
async def test_unreadable_history_keeps_its_text_and_continues(profiles, wire):
    invalid = "data:image/png;base64," + base64.b64encode(b"non-picture fixture").decode()
    other = picture("WEBP")
    transcript = LLMRequest(messages=[
        ChatMessage(role="user", content=[{"type": "text", "text": "context to keep"}, image(invalid), image(other)]),
        ChatMessage(role="assistant", content="Previous model turn finished."),
        ChatMessage(role="user", content="Continue independently."),
        ChatMessage(role="system", content="Request-local notice after the new message."),
    ], metadata={"_runtime_session_id": "fixture-session"})
    response = await client(profiles).complete(transcript)
    assert response.content == "accepted"
    content = wire[0][1]["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "context to keep"}
    assert content[1]["type"] == "text"
    assert "历史图片不可读" in content[1]["text"]
    assert "messages[0].image[0]" in content[1]["text"]
    assert "不要根据该图片猜测" in content[1]["text"]
    assert content[2] == image(other)
    assert invalid not in str(wire[0][1])
    assert transcript.messages[0].content[1] == image(invalid)


@pytest.mark.asyncio
async def test_unreadable_new_picture_is_not_made_historical_by_a_tail_notice(profiles, wire):
    corrupt = "data:image/png;base64,%%%%"
    transcript = LLMRequest(messages=[
        ChatMessage(role="user", content="previous question"),
        ChatMessage(role="assistant", content="previous answer"),
        ChatMessage(role="user", content=[image(corrupt)]),
        ChatMessage(role="assistant", content="Reading the attachments.", tool_calls=[
            LLMToolCall(id="fixture-active", name="read_file"),
        ]),
        ChatMessage(role="tool", content="synthetic tool response", tool_call_id="fixture-active"),
        ChatMessage(role="system", content="Request-local notice after the new message."),
    ], metadata={"_runtime_session_id": "fixture-session"})
    with pytest.raises(ValueError, match=r"messages\[2\].image\[0\].*有效的 PNG"):
        await client(profiles).complete(transcript)
    assert not wire


@pytest.mark.asyncio
@pytest.mark.parametrize("fmt", ["BMP", "GIF", "AVIF"])
async def test_static_convertible_formats_keep_their_dimensions_and_pixels(profiles, wire, fmt):
    Image.init()
    if fmt not in Image.SAVE:
        pytest.skip(f"Pillow does not encode the {fmt} test fixture")
    original = picture(fmt)
    await client(profiles).complete(request([image(original)]))
    delivered = wire[0][1]["messages"][0]["content"][0]["image_url"]["url"]
    with Image.open(io.BytesIO(base64.b64decode(original.partition(",")[2]))) as before:
        with Image.open(io.BytesIO(base64.b64decode(delivered.partition(",")[2]))) as after:
            assert after.format == "PNG"
            assert after.size == before.size
            assert after.convert("RGBA").tobytes() == before.convert("RGBA").tobytes()


@pytest.mark.asyncio
async def test_truncated_jpeg_is_explicitly_rejected_instead_of_passing_on_magic(profiles, wire):
    original = picture("JPEG")
    body = base64.b64decode(original.partition(",")[2])
    corrupt = "data:image/jpeg;base64," + base64.b64encode(body[:-12]).decode()
    with pytest.raises(ValueError, match=r"messages\[0\].image\[0\].*损坏"):
        await client(profiles).complete(request([image(corrupt)]))
    assert not wire


@pytest.mark.asyncio
async def test_conversion_never_silently_flattens_an_animation(profiles, wire):
    buf = io.BytesIO()
    Image.new("RGB", (7, 3), "red").save(
        buf, format="GIF", save_all=True, append_images=[Image.new("RGB", (7, 3), "blue")],
    )
    animated = "data:image/gif;base64," + base64.b64encode(buf.getvalue()).decode()
    with pytest.raises(ValueError, match="多帧图片"):
        await client(profiles).complete(request([image(animated)]))
    assert not wire


@pytest.mark.asyncio
@pytest.mark.parametrize("setting, value", [("_MAX_IMAGE_BYTES", 20), ("_MAX_IMAGE_PIXELS", 20), ("_MAX_REWRITTEN_CHARS", 30)])
async def test_local_image_limits_do_not_send_the_input_or_transcoded_bytes(profiles, wire, monkeypatch, setting, value):
    from lamtools_core.llm import opencode_go_images as normalization
    monkeypatch.setattr(normalization, setting, value)
    with pytest.raises(ValueError, match=r"messages\[0\].image\[0\].*超过"):
        await client(profiles).complete(request([image(picture("BMP"))]))
    assert not wire


@pytest.mark.asyncio
@pytest.mark.parametrize("base, model", [
    ("https://gateway.example.invalid/v1", MODEL),
    ("https://opencode.ai/inference/v1", MODEL),
    (BASE, "separate-multimodal-model"),
])
async def test_model_and_route_scope_leave_other_wire_formats_unchanged(profiles, wire, base, model):
    bmp = picture("BMP")
    await client(profiles, base=base, model=model).complete(request([image(bmp)]))
    assert wire[0][1]["messages"][0]["content"] == [image(bmp)]


@pytest.mark.asyncio
async def test_text_capability_still_removes_images_before_route_normalization(profiles, wire):
    content = [{"type": "text", "text": "text model"}, image("data:image/png;base64,%%%%")]
    await client(profiles, capability="text").complete(request(content))
    assert wire[0][1]["messages"][0]["content"] == content[:1]


@pytest.mark.asyncio
async def test_preserves_message_order_tool_calls_and_results(profiles, wire):
    transcript = LLMRequest(messages=[
        ChatMessage(role="system", content="test system"),
        ChatMessage(role="user", content=[{"type": "text", "text": "description"}, image(picture("BMP"))]),
        ChatMessage(role="assistant", content="tool pending", tool_calls=[
            LLMToolCall(id="fixture-tool", name="read_file", arguments={"path": "fixture"}),
        ]),
        ChatMessage(role="tool", tool_call_id="fixture-tool", content="original tool result"),
    ], metadata={"_runtime_session_id": "fixture-session"})
    llm = client(profiles)
    expected = llm._assemble_request(llm._request_with_defaults(transcript), stream=False)["payload"]
    await llm.complete(transcript)
    actual = wire[0][1]
    assert [m["role"] for m in actual["messages"]] == ["system", "user", "assistant", "tool"]
    assert actual["messages"][1]["content"][0] == expected["messages"][1]["content"][0]
    assert actual["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert actual["messages"][:1] == expected["messages"][:1]
    assert actual["messages"][2:] == expected["messages"][2:]
    assert {k: v for k, v in actual.items() if k != "messages"} == {
        k: v for k, v in expected.items() if k != "messages"
    }


@pytest.mark.asyncio
async def test_go_repeated_send_does_not_edit_the_shared_image_or_other_route(profiles, wire):
    common = image(picture("BMP"))
    original = common["image_url"]["url"]
    history = request([common], [common])
    await client(profiles, base=BASE + "/").complete(history)
    await client(profiles, base="https://gateway.example.invalid/v1").complete(history)
    first, second = [payload["messages"] for _, payload in wire]
    for message in first:
        assert message["content"][0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert all(message["content"] == [image(original)] for message in second)
    assert common == image(original)


# (工具结果仍发字符串，图片在整组工具回执之后交给 Go Flash，不写回历史。)
def _tool_round(*results):
    return [
        ChatMessage(role="assistant", tool_calls=[
            LLMToolCall(id=call_id, name="read_file") for call_id, _ in results
        ]),
        *(ChatMessage(role="tool", tool_call_id=call_id, content=content) for call_id, content in results),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_go_tool_vision_real_read_file_reaches_http(profiles, wire, tmp_path, stream):
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit
    from lamtools_core.runtime import RuntimeState
    from lamtools_core.tool import ToolCall
    from lamtools_core.tool.workspace_files import WorkspaceReadOnlyTools

    png = picture()
    (tmp_path / "synthetic.png").write_bytes(base64.b64decode(png.partition(",")[2]))
    call = ToolCall(id="read-1", name="read_file", arguments={"path": "synthetic.png"})
    result = await WorkspaceReadOnlyTools(tmp_path).read_file(call)
    kit = CoreBaseAgentKit(work_root=tmp_path, config=CoreBaseAgentConfig(capability="multimodal"))
    receipt = await kit.format_tool_result_for_model(RuntimeState(session_id="fixture"), call, result)
    assert receipt.content[1]["image_url"]["url"] == png
    transcript = LLMRequest(metadata={"_runtime_session_id": "fixture"}, messages=[
        ChatMessage(role="user", content="Read synthetic.png"),
        ChatMessage(role="assistant", tool_calls=[LLMToolCall(id=call.id, name=call.name, arguments=call.arguments)]),
        receipt,
    ])
    llm = client(profiles)
    if stream:
        assert [event.kind async for event in llm.stream(transcript)] == ["done"]
    else:
        assert (await llm.complete(transcript)).content == "accepted"
    messages = wire[0][1]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "user"]
    assert messages[2] == {"role": "tool", "tool_call_id": call.id, "content": receipt.content[0]["text"]}
    assert messages[3]["content"][1:] == [receipt.content[1]]
    assert call.id in messages[3]["content"][0]["text"]
    assert png not in messages[2]["content"]
    assert len(transcript.messages) == 3 and receipt.content[1]["image_url"]["url"] == png


@pytest.mark.asyncio
async def test_go_tool_vision_parallel_calls_and_multiple_rounds_keep_provenance_and_order(profiles, wire):
    from copy import deepcopy
    from lamtools_core.llm.profiles import _openai_message_provider_state

    llm = client(profiles)
    first, second, third = picture("JPEG"), picture("WEBP"), picture("BMP")
    transcript = LLMRequest(metadata={"_runtime_session_id": "fixture"}, messages=[
        ChatMessage(role="user", content="compare"),
        *_tool_round(
            ("read-A", [{"type": "text", "text": "one"}, image(first), {"type": "output_text", "text": "two"}]),
            ("read-B", "no picture"),
            ("read-C", [image(second), {"type": "input_image", "image_url": third, "detail": "low"}]),
            ("read-D", [{"type": "input_text", "text": "last"}]),
        ),
        *_tool_round(("read-E", [image(first)])),
        ChatMessage(role="system", content="tail notice"),
    ])
    transcript.messages[6].provider_state = _openai_message_provider_state(
        {"reasoning_content": "fixture-continuation"}, llm.adapter_profile, model=MODEL,
    )
    before = deepcopy(transcript)
    await llm.complete(transcript)
    await llm.complete(transcript)
    messages = wire[0][1]["messages"]
    assert [m["role"] for m in messages] == [
        "user", "assistant", "tool", "tool", "tool", "tool", "user", "assistant", "tool", "user", "system",
    ]
    assert [(m["tool_call_id"], m["content"]) for m in messages if m["role"] == "tool"] == [
        ("read-A", "one\ntwo"), ("read-B", "no picture"), ("read-C", ""), ("read-D", "last"), ("read-E", ""),
    ]
    assert [call["id"] for call in messages[1]["tool_calls"]] == ["read-A", "read-B", "read-C", "read-D"]
    parts = messages[6]["content"]
    assert "read-A" in parts[0]["text"] and parts[1] == image(first)
    assert "read-C" in parts[2]["text"] and parts[3] == image(second)
    assert len(parts) == 5 and parts[4]["image_url"]["detail"] == "low"
    assert parts[4]["image_url"]["url"].startswith("data:image/png;base64,")
    assert messages[7]["reasoning_content"] == "fixture-continuation"
    assert "read-E" in messages[9]["content"][0]["text"] and messages[9]["content"][1:] == [image(first)]
    assert wire[1][1]["messages"] == messages and transcript == before


@pytest.mark.asyncio
@pytest.mark.parametrize("base,model,capability", [
    (BASE, MODEL, "text"),
    ("https://opencode.ai/inference/v1", MODEL, "multimodal"),
    ("https://gateway.example.invalid/v1", MODEL, "multimodal"),
    (BASE, "deepseek-other", "multimodal"),
])
async def test_go_tool_vision_does_not_change_text_or_other_deepseek_routes(profiles, wire, base, model, capability):
    transcript = LLMRequest(metadata={"_runtime_session_id": "fixture"}, messages=[
        ChatMessage(role="user", content="text"),
        *_tool_round(("read-A", [{"type": "text", "text": "unchanged"}, image(picture())])),
    ])
    await client(profiles, base=base, model=model, capability=capability).complete(transcript)
    messages = wire[0][1]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "tool"]
    assert messages[-1]["content"] == "unchanged"


@pytest.mark.asyncio
async def test_go_tool_vision_preserves_string_contract_with_a_legacy_profile(profiles, wire):
    llm = client(profiles)
    llm.adapter_profile["request"].pop("tool_content_as_text")
    png = image(picture())
    transcript = LLMRequest(metadata={"_runtime_session_id": "fixture"}, messages=[
        ChatMessage(role="user", content=[png]),
        *_tool_round(("text", [{"type": "text", "text": "plain result"}])),
        *_tool_round(("image", [png])),
    ])
    await llm.complete(transcript)
    messages = wire[0][1]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "tool", "assistant", "tool", "user"]
    assert messages[0]["content"] == [png] and messages[2]["content"] == "plain result"
    assert messages[4]["content"] == "" and messages[5]["content"][1:] == [png]


@pytest.mark.asyncio
async def test_go_tool_vision_corrupt_active_image_fails_locally_but_history_remains_readable(profiles, wire):
    broken = "data:image/png;base64,%%%%"
    transcript = LLMRequest(metadata={"_runtime_session_id": "fixture"}, messages=[
        ChatMessage(role="user", content="read"),
        *_tool_round(("read-bad", [image(broken)])),
    ])
    llm = client(profiles)
    with pytest.raises(ValueError, match=r"messages\[3\].*image\[0\]") as issue:
        await llm.complete(transcript)
    assert not wire and broken not in str(issue.value)
    transcript.messages += [ChatMessage(role="assistant", content="done"), ChatMessage(role="user", content="next")]
    await llm.complete(transcript)
    messages = wire[0][1]["messages"]
    assert "历史图片不可读" in messages[3]["content"][1]["text"]
    assert broken not in str(messages)
