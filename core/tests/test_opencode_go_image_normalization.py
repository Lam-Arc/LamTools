"""Offline OpenCode Go image regressions at the actual desktop HTTP boundary."""
# user:“然后在主线继续开发”+(用合成图片验证历史兼容，沿用主线的请求地址和会话路由。)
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


async def _captured_explorer_result(monkeypatch, tmp_path, *, corrupt=False, view_tool=False):
    """Actual Windows tool; only Win32 pixels/window info and isolated session are fixtures."""
    from lamtools_core.computer_use import session, win32
    from lamtools_core.computer_use import capture
    from lamtools_core.tool import ToolCall, ToolContext
    from lamtools_core.tool.default_toolbox import build_core_toolbox

    active = session.Session(task_id="offline-explorer", goal="Read a synthetic Explorer window")
    monkeypatch.setattr(session, "current", lambda: None if view_tool else active)
    hwnd = 555
    info = win32.WindowInfo(
        hwnd=hwnd, title="Fixture Explorer", class_name="CabinetWClass", pid=999999,
        x=-50, y=31, width=1920, height=960, z=0, minimized=False, elevated=False,
    )
    monkeypatch.setattr(win32, "window_info", lambda requested: info if requested == hwnd else None)
    monkeypatch.setattr(win32, "foreground_window", lambda: hwnd)
    generated = Image.effect_noise((480, 240), 25).resize(
        (info.width, info.height), Image.Resampling.NEAREST
    ).convert("RGBA")
    pixels = generated.tobytes("raw", "BGRA")
    windows_captured = []

    def capture_window(requested):
        windows_captured.append(requested)
        return info.width, info.height, pixels

    monkeypatch.setattr(win32, "capture_window", capture_window)
    if corrupt:
        # Existing image compatibility rules must classify invalid bytes at
        # model dispatch, not silently omit the newly captured image.
        monkeypatch.setattr(capture, "encode_png", lambda *_a, **_k: (b"fixture corrupt png", 1700, 850))
    toolbox = build_core_toolbox(work_root=tmp_path, loaded_skill_roots=[], data_dir=tmp_path)
    call = ToolCall(
        id="capture-explorer", name="computer_use",
        arguments={"action": "screenshot", "target": "window", "window_id": hwnd, "max_width": 1700},
    )
    if view_tool:
        call = ToolCall(id="capture-explorer-view", name="desktop_view", arguments={})
    result = await toolbox.execute(call, ToolContext(session_id="view-test", work_root=str(tmp_path)))
    assert result.status == "ok", result.error
    assert windows_captured == [hwnd]
    assert result.artifacts[0].kind == "image"
    assert result.metadata["origin"] == [-50, 31]
    assert result.metadata["screen_width"] == 1920
    assert result.metadata["scale_x"] == round(1920 / result.metadata["image_width"], 4)
    if view_tool:
        assert result.metadata["view_id"] in result.content
        assert active.last_frame is None
    else:
        assert active.last_frame is not None
        assert result.metadata["image_width"] == active.last_frame.image_width == 1700
    return toolbox, call, result


def _tool_image_request(call, receipt, *, historical=False):
    messages = [
        ChatMessage(role="user", content="Screenshot or read the offline test image."),
        ChatMessage(role="assistant", tool_calls=[
            LLMToolCall(id=call.id, name=call.name, arguments=call.arguments),
        ]),
        receipt,
    ]
    if historical:
        messages += [
            ChatMessage(role="assistant", content="Previous reply completed."),
            ChatMessage(role="user", content="Continue without the old image."),
        ]
    return LLMRequest(messages=messages, metadata={"_runtime_session_id": "offline-explorer"})


@pytest.mark.asyncio
@pytest.mark.parametrize("capability", ["multimodal", "text", "unknown", ""])
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("view_tool", [False, True])
async def test_explorer_auto_image_and_read_file_share_model_delivery(profiles, wire, tmp_path, monkeypatch, capability, stream, view_tool):
    import hashlib
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit
    from lamtools_core.runtime import RuntimeState
    from lamtools_core.tool import ToolCall

    box, screen_call, screenshot = await _captured_explorer_result(monkeypatch, tmp_path, view_tool=view_tool)
    rel = screenshot.metadata["path"]
    saved = (tmp_path / rel).read_bytes()
    sha = "sha256:" + hashlib.sha256(saved).hexdigest()
    assert screenshot.metadata["file_hash"] == sha
    kit = CoreBaseAgentKit(work_root=tmp_path, config=CoreBaseAgentConfig(capability=capability))
    state = RuntimeState(session_id="offline-explorer")
    screen_receipt = await kit.format_tool_result_for_model(state, screen_call, screenshot)
    assert screen_receipt.metadata["image_ref"] == {"path": rel, "mime": "image/png", "sha256": sha}
    async def send(application_call, receipt):
        llm = client(profiles, capability=capability)
        outgoing = _tool_image_request(application_call, receipt)
        if stream:
            assert [event.kind async for event in llm.stream(outgoing)] == ["done"]
        else:
            assert (await llm.complete(outgoing)).content == "accepted"

    await send(screen_call, screen_receipt)
    # The screenshot alone already went through transport before any read tool.
    msg = wire[0][1]["messages"]
    assert msg[1]["tool_calls"][0]["function"]["name"] == ("desktop_view" if view_tool else "computer_use")

    read_call = ToolCall(id="read-same-file", name="read_file", arguments={"path": rel})
    file_result = await box.execute(read_call)
    assert file_result.status == "ok"
    assert file_result.artifacts[0].kind == "file_read"
    for k in ("path", "image_data_url", "file_hash"):
        assert screenshot.artifacts[0].metadata[k] == file_result.artifacts[0].metadata[k]
    assert screenshot.model_image_data_url == file_result.model_image_data_url
    assert base64.b64decode(screenshot.model_image_data_url.partition(",")[2]) == saved
    preview_url = screenshot.artifacts[0].metadata["image_data_url"]
    if preview_url == screenshot.model_image_data_url:
        # At native integer zoom the generated PNG can already be smaller
        # than a lossy preview. Shared delivery intentionally keeps it.
        assert view_tool
    else:
        with Image.open(io.BytesIO(base64.b64decode(preview_url.partition(",")[2]))) as preview:
            assert max(preview.size) == 1600

    read_receipt = await kit.format_tool_result_for_model(state, read_call, file_result)
    assert read_receipt.metadata["image_ref"] == screen_receipt.metadata["image_ref"]
    from lamtools_core.runtime.payload_policy import persistable_message
    for receipt in (screen_receipt, read_receipt):
        stored = persistable_message(receipt.to_dict())
        assert stored["metadata"]["image_ref"] == screen_receipt.metadata["image_ref"]
        assert "base64," not in str(stored)
    await send(read_call, read_receipt)
    comparison = wire[1][1]["messages"]
    if capability == "multimodal":
        assert [m["role"] for m in msg] == [m["role"] for m in comparison] == ["user", "assistant", "tool", "user"]
        assert msg[-1]["content"][1:] == comparison[-1]["content"][1:] == [
            {"type": "image_url", "image_url": {"url": screenshot.model_image_data_url, "detail": "auto"}},
        ]
        assert screen_call.id in msg[-1]["content"][0]["text"]
        assert screenshot.model_image_data_url not in msg[2]["content"]
    else:
        assert [m["role"] for m in msg] == [m["role"] for m in comparison] == ["user", "assistant", "tool"]
        assert rel in msg[2]["content"]
        assert "base64," not in str(msg)
        assert "base64," not in str(comparison)


@pytest.mark.asyncio
@pytest.mark.parametrize("view_tool", [False, True])
async def test_explorer_corrupt_image_follows_go_latest_and_history_rules(profiles, wire, tmp_path, monkeypatch, view_tool):
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit
    from lamtools_core.runtime import RuntimeState
    from lamtools_core.tool import ToolCall

    box, screen_call, screenshot = await _captured_explorer_result(monkeypatch, tmp_path, corrupt=True, view_tool=view_tool)
    read_call = ToolCall(id="read-corrupt", name="read_file", arguments={"path": screenshot.metadata["path"]})
    file_result = await box.execute(read_call)
    kit = CoreBaseAgentKit(work_root=tmp_path, config=CoreBaseAgentConfig(capability="multimodal"))
    state = RuntimeState(session_id="offline-explorer")
    for call, result in [(screen_call, screenshot), (read_call, file_result)]:
        receipt = await kit.format_tool_result_for_model(state, call, result)
        before = len(wire)
        with pytest.raises(ValueError, match=r"messages\[3\].image\[0\]"):
            await client(profiles).complete(_tool_image_request(call, receipt))
        assert len(wire) == before
        await client(profiles).complete(_tool_image_request(call, receipt, historical=True))
        old = wire[-1][1]["messages"]
        assert "历史图片不可读" in old[3]["content"][1]["text"]
        assert result.metadata["path"] in old[2]["content"]
        assert "base64," not in str(old)
        assert old[4]["content"] == "Previous reply completed."


@pytest.mark.asyncio
@pytest.mark.parametrize("capability", ["multimodal", "text", "unknown"])
async def test_drawn_view_receipt_automatically_uses_shared_wire(profiles, wire, tmp_path, monkeypatch, capability):
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit
    from lamtools_core.computer_use import observations, win32
    from lamtools_core.runtime import RuntimeState
    from lamtools_core.tool import ToolCall

    box, _, first = await _captured_explorer_result(monkeypatch, tmp_path, view_tool=True)
    view_id = first.metadata["view_id"]
    scoped_view = observations.lookup_view(view_id, session_id="view-test", work_root=tmp_path)
    import io
    from PIL import Image
    layer = io.BytesIO()
    Image.new("RGBA", (scoped_view.image_width, scoped_view.image_height), (210, 150, 80, 128)).save(layer, format="PNG")
    def forbidden(*args, **kwargs):
        pytest.fail("a composed receipt must never re-capture the desktop or window")
    monkeypatch.setattr(win32, "capture_window", forbidden)
    monkeypatch.setattr(win32, "capture_rect", forbidden)
    call = ToolCall("canvas-call", "desktop_canvas", {"view_id": view_id})
    drawn = await observations.compose_drawn_view_tool(call, view_id, session_id="view-test", work_root=tmp_path,
                                                       layer=layer.getvalue(), current=lambda: True)
    assert drawn.status == "ok", drawn.error
    assert drawn.model_image_data_url != first.model_image_data_url
    assert drawn.metadata["image_width"] == first.metadata["image_width"]
    assert drawn.metadata["image_height"] == first.metadata["image_height"]
    kit = CoreBaseAgentKit(work_root=tmp_path, config=CoreBaseAgentConfig(capability=capability))
    state = RuntimeState(session_id="view-test")
    receipt = await kit.format_tool_result_for_model(state, call, drawn)
    await client(profiles, capability=capability).complete(_tool_image_request(call, receipt))
    sent = wire[-1][1]["messages"]
    assert sent[1]["tool_calls"][0]["function"]["name"] == "desktop_canvas"
    assert drawn.metadata["path"] in sent[2]["content"]
    assert "base64," not in sent[2]["content"]
    if capability == "multimodal":
        assert sent[-1]["content"][1]["image_url"]["url"] == drawn.model_image_data_url
    else:
        assert len(sent) == 3 and "base64," not in str(sent)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", ["normal", "rogue-tool", "empty-stream", "failed", "free", "combo", "explicit-final", "continue"])
async def test_kernel_sends_verified_final_window_receipt_as_a_toolless_go_request(
    profiles, tmp_path, monkeypatch, scenario,
):
    from lamtools_core.app.base_agent import CoreBaseAgentConfig, CoreBaseAgentKit
    from lamtools_core.event import CollectingEventSink
    from lamtools_core.kernel import CoreLoopKernel, LoopPolicy
    from lamtools_core.runtime import InMemoryRuntimeStateStore, RuntimeState, RuntimeTurnInput
    from lamtools_core.tool import ToolResult

    fake_view = "view-" + "a" * 32
    proof = picture("PNG")
    original = picture("JPEG")
    trace = []
    executions = []
    final = scenario in {"normal", "rogue-tool", "empty-stream", "explicit-final"}
    canvas_args = {"svg": "<circle/>"}
    if scenario != "free":
        canvas_args["view_id"] = fake_view
    if scenario == "explicit-final":
        canvas_args["finish"] = True
    if scenario == "continue":
        canvas_args["finish"] = False

    def function(id, name, arguments):
        return {"id": id, "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)}}

    def upstream(request):
        payload = json.loads(request.content)
        trace.append(payload)
        round_number = len(trace)
        if round_number == 1:
            calls = [function("observation", "desktop_view", {})]
            if scenario in {"combo", "explicit-final"}:
                calls.append(function("extra-display", "desktop_subtitle", {"text": "tool sibling"}))
            delta = {"tool_calls": [{"index": i, **entry} for i, entry in enumerate(calls)]}
        elif round_number == 2:
            delta = {"tool_calls": [{"index": 0, **function("draw", "desktop_canvas", canvas_args)}]}
        elif round_number == 3 and scenario == "empty-stream":
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, text="data: [DONE]\n\n")
        elif round_number == 3 and scenario == "rogue-tool":
            delta = {"tool_calls": [{"index": 0, **function("rogue", "desktop_canvas", canvas_args)}]}
        else:
            delta = {"content": "Model final visible" if round_number == 3 else "Next turn normal"}
        if round_number > 4:
            pytest.fail("unexpected extra provider round")
        reason = "tool_calls" if "tool_calls" in delta else "stop"
        frame = {"choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
        if payload.get("stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text=f"data: {json.dumps(frame)}\n\ndata: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"index": 0, "message": delta, "finish_reason": reason}]})

    kit = CoreBaseAgentKit(
        work_root=tmp_path, config=CoreBaseAgentConfig(capability="multimodal", model_id=MODEL,
                                                      approval_policy="auto_approve"),
    )

    async def execute(_state, call):
        executions.append(call.name)
        if call.name == "desktop_view":
            return ToolResult(call.id, call.name, content="observed", model_image_data_url=original,
                              metadata={"view_id": fake_view})
        if call.name == "desktop_canvas":
            if scenario == "failed":
                return ToolResult(call.id, call.name, status="failed", error="paint failed")
            if scenario == "free":
                return ToolResult(call.id, call.name, content="free")
            return ToolResult(call.id, call.name, content="proof", model_image_data_url=proof,
                              metadata={"composition_source": "original_view+svg_layer", "composited_result": True, "source_view_id": fake_view})
        return ToolResult(call.id, call.name, content="subtitle shown")

    transport = httpx.MockTransport(upstream)
    monkeypatch.setattr(http_client, "httpx_client_kwargs",
                        lambda _: {"transport": transport, "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *args: None)
    monkeypatch.setattr(kit, "execute_tool", execute)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    events = CollectingEventSink()
    kernel = CoreLoopKernel(kit=kit, llm_client=client(profiles), state_store=InMemoryRuntimeStateStore(),
                            event_sink=events, policy=LoopPolicy())
    result = await kernel.run(RuntimeTurnInput(user_message="Read and mark",
                                                state=RuntimeState(session_id="window-final-" + scenario), turn_id="part1"))

    assert len(trace) == 3
    assert result.decision == "done"
    assert result.message == ("标注已提交，合成结果图已回传。" if scenario in {"rogue-tool", "empty-stream"} else "Model final visible")
    assert not any("rogue" == event.payload.get("tool_call_id") for event in events.events)
    assert executions.count("desktop_canvas") == 1
    assert bool(trace[0].get("tools")) and trace[0]["tools"] == trace[1]["tools"]
    if final:
        assert not trace[2].get("tools") and "tool_choice" not in trace[2]
        urls = [part["image_url"]["url"] for row in trace[2]["messages"]
                if isinstance(row.get("content"), list) for part in row["content"]
                if part.get("type") == "image_url"]
        assert urls == [original, proof]
    else:
        assert trace[2]["tools"] == trace[1]["tools"]

    # Same conversation and tool freeze epoch: a new turn must be ordinary
    # again even while the prior real receipt is still in persistent history.
    next_turn = await kernel.run(RuntimeTurnInput(user_message="A different task", state=result.state, turn_id="next"))
    assert next_turn.message == "Next turn normal"
    assert trace[3]["tools"] == trace[0]["tools"]
