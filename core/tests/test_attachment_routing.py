"""Synthetic attachment routing through Sunday's upload, model and file-tool boundaries."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from lamtools_core.app.core_db import open_core_app_db
from lamtools_core.app.default_agent import CoreAgentPaths, CoreAgentSpec, create_core_agent_operations
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.app.live_member import DefaultCoreLiveMemberHooks
from lamtools_core.attachment import AttachmentRecord, CoreAttachmentStore, build_capability_aware_attachment_input
from lamtools_core.kernel.loop import CoreLoopKernel
from lamtools_core.llm import http_client
from lamtools_core.llm.http_client import CoreHttpLLMClient, LLMConfig
from lamtools_core.llm.profiles import load_adapter_profiles_from_dirs, resolve_adapter_profile_from_profiles
from lamtools_core.runtime import InMemoryRuntimeStateStore, RuntimeTurnInput
from lamtools_core.tool.sub_agent_runner import KernelSubAgentRunner


# user:“按情况直接将附件内容交给agent还是给地址让agent自己处理，比如图片，可以直传”+(合成图片必须能还原像素，文档按原工具读取。)
def picture(fmt="PNG", color=(14, 19, 207)):
    out = io.BytesIO()
    Image.new("RGB", (13, 7), color).save(out, format=fmt)
    return out.getvalue()


def record(path, data, *, mime="image/png", session="s"):
    path.write_bytes(data)
    return AttachmentRecord(id=path.stem, filename=path.name, storage_path=str(path),
                            session_id=session, size=len(data), mime_type=mime, preview_type="image")


def pixels(part):
    url = part["image_url"]["url"]
    head, body = url.split(",", 1)
    data = base64.b64decode(body, validate=True)
    with Image.open(io.BytesIO(data)) as image:
        assert head == "data:image/" + image.format.lower() + ";base64"
        assert image.size == (13, 7)
        return image.getpixel((6, 3)), data


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_only_current_verified_image_is_native_and_uses_real_format(tmp_path, fmt):
    raw = picture(fmt)
    current = record(tmp_path / "current.png", raw)
    previous = record(tmp_path / "old.png", picture())
    text, blocks, _ = build_capability_aware_attachment_input([previous, current], [current.id], "multimodal")
    assert "[历史附件]" in text and "current.png" in text
    assert len(blocks) == 1 and pixels(blocks[0])[1] == raw
    assert "base64" not in text
    for capability in ("text", "", "unknown"):
        text, blocks, _ = build_capability_aware_attachment_input([current], [current.id], capability)
        assert not blocks and Path(current.storage_path).as_posix() in text and "read_file" in text


def test_unsafe_and_oversize_images_stay_references_and_do_not_eat_valid_budget(tmp_path, monkeypatch):
    from lamtools_core.attachment import service

    raw = picture()
    corrupt = bytearray(raw)
    corrupt[corrupt.index(b"IDAT") + 5] ^= 1
    changed = record(tmp_path / "changed.png", raw)
    changed.metadata.update({"sha256": "0" * 64, "managed": False})
    oversized = record(tmp_path / "big.png", raw + b"x" * 250)
    animated = io.BytesIO()
    Image.new("RGB", (4, 4)).save(animated, format="PNG", save_all=True,
                                  append_images=[Image.new("RGB", (4, 4), "red")])
    items = [changed, oversized, record(tmp_path / "corrupt.png", corrupt),
             record(tmp_path / "vector.svg", b"<svg/>", mime="image/svg+xml"),
             record(tmp_path / "animated.png", animated.getvalue()),
             record(tmp_path / "one.png", raw), record(tmp_path / "two.png", raw)]
    monkeypatch.setattr(service, "MAX_INLINE_IMAGE_BYTES", len(raw) + 200)
    monkeypatch.setattr(service, "MAX_INLINE_TOTAL_BYTES", len(raw) * 2 - 1)
    original_open = Path.open

    def guard(path, *args, **kwargs):
        assert path != Path(oversized.storage_path), "reject by size before reading"
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guard)
    text, blocks, _ = build_capability_aware_attachment_input(items, [r.id for r in items], "multimodal")
    assert len(blocks) == 1 and pixels(blocks[0])[1] == raw
    assert all(Path(r.storage_path).as_posix() in text for r in items)
    assert "已变化" in text and "校验" in text and "仅地址" in text
    monkeypatch.setattr(service, "MAX_INLINE_TOTAL_BYTES", 1024)
    assert not build_capability_aware_attachment_input([items[4]], ["animated"], "multimodal")[1]
    monkeypatch.setattr(service, "MAX_INLINE_IMAGES", 1)
    assert len(build_capability_aware_attachment_input(items[-2:], ["one", "two"], "multimodal")[1]) == 1
    monkeypatch.setattr(service, "MAX_INLINE_IMAGE_PIXELS", 13 * 7 - 1)
    assert not build_capability_aware_attachment_input([items[-1]], ["two"], "multimodal")[1]


def project_model(root, name="fixture", capability="multimodal"):
    models = root / ".lam" / "config" / "models"
    models.mkdir(parents=True, exist_ok=True)
    (models / f"{name}.jsonc").write_text(json.dumps({
        "model_id": name, "provider": "test", "capability": capability, "is_default": False,
    }), encoding="utf-8")


@pytest.mark.asyncio
async def test_subagent_uses_own_model_and_only_parent_attachment_ids(tmp_path):
    project_model(tmp_path)
    image = record(tmp_path / "own.png", picture())
    foreign = record(tmp_path / "other.png", picture(), session="other")

    async def lookup(key):
        return {r.id: r for r in [image, foreign]}[key]

    runner = KernelSubAgentRunner(work_root=tmp_path, llm_client=None, session_prefix="s",
                                  attachment_service=SimpleNamespace(get=lookup))
    ids = [image.id, image.id, foreign.id, "missing"]
    content = await runner._fetch_attachment_content("inspect", ids, model_id="fixture")
    assert len(content) == 2 and pixels(content[1])[0] == (14, 19, 207)
    assert "other.png" not in str(content) and "inspect" in content[0]["text"]
    only_text = await runner._fetch_attachment_content("inspect", [image.id], model_id="unknown")
    assert isinstance(only_text, str) and "own.png" in only_text and "base64" not in only_text


@pytest.mark.asyncio
async def test_hook_context_does_not_flatten_image_or_expose_base64():
    seen = []

    async def run(event):
        seen.append(event.user_message)
        return SimpleNamespace(status_message="", additional_context="hint")

    kernel = SimpleNamespace(hook_engine=SimpleNamespace(run=run))
    state = SimpleNamespace(session_id="s", run_id="r")
    image = {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}}
    original = [{"type": "text", "text": "look"}, image]
    result = await CoreLoopKernel._apply_user_prompt_submit_hook(kernel, state, RuntimeTurnInput(), original)
    assert seen == ["look"] and isinstance(result, list) and image in result
    assert "hint" in str(result) and "hint" not in str(original)


@pytest.mark.asyncio
async def test_active_guidance_keeps_ids_in_events_and_full_pixels_for_next_request(tmp_path):
    from lamtools_core.attachment.service import build_attachment_user_content
    from lamtools_core.runtime import RuntimeState

    pic = record(tmp_path / "guide.png", picture())

    async def lookup(_):
        return pic

    async def resolve(text, ids):
        return await build_attachment_user_content(
            text, ids, session_id="s", attachment_service=SimpleNamespace(get=lookup), capability="multimodal")

    async def checkpoint(_):
        pass

    events = []

    async def emit(event):
        events.append(event)

    frozen = {"content": "also look", "metadata": {"guidance_id": "g1", "attachment_ids": ["guide"]}}
    turn = RuntimeTurnInput(guidance_source=lambda: [frozen], guidance_attachments=resolve)
    state = RuntimeState(session_id="s", run_id="r", turn_count=5)
    kernel = SimpleNamespace(event_sink=SimpleNamespace(emit=emit), _save_checkpoint=checkpoint)
    guidance = await CoreLoopKernel._collect_guidance(kernel, turn)
    history = []
    await CoreLoopKernel._apply_guidance(kernel, state, history, 5, guidance)
    assert pixels(history[0].content[1])[0] == (14, 19, 207)
    assert history[0].metadata["added_at_step"] == 5
    assert "base64" not in str(frozen) and "base64" not in str(events[0].payload)


def offline_provider(monkeypatch, sent):
    model, base = "deepseek-v4.1-flash", "https://opencode.ai/inference/go/v1"
    profiles = load_adapter_profiles_from_dirs([Path(__file__).parents[1] / "config" / "llm_adapters"])

    def receive(request):
        assert request.url.path == "/inference/go/openai/v1/chat/completions"
        packet = json.loads(request.content)
        sent.append(packet["messages"])
        assert packet["stream"]
        if len(sent) == 1:
            # Read the exact address visible to the model via the normal tool gate,
            # without supplying an out-of-workspace grant to the test.
            index = next(m["content"][0]["text"] for m in sent[0] if m["role"] == "user")
            target = next(line.split(" | ")[2] for line in index.splitlines() if "note.txt" in line)
            tool = {"index": 0, "id": "inspect_note", "type": "function",
                    "function": {"name": "read_file", "arguments": json.dumps({"path": target})}}
            chunk = {"choices": [{"index": 0, "delta": {"tool_calls": [tool]}, "finish_reason": "tool_calls"}]}
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(
            'data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        ))

    monkeypatch.setattr(http_client, "httpx_client_kwargs",
                        lambda _: {"transport": httpx.MockTransport(receive), "trust_env": False})
    monkeypatch.setattr(CoreHttpLLMClient, "_record_usage", lambda *args: None)
    monkeypatch.setenv("LAMTOOLS_LLM_RAW_RECORDING", "0")
    return CoreHttpLLMClient(
        config=LLMConfig(provider_id="fixture", provider_name="OpenCode Go fixture", provider_api_type="openai",
                         base_url=base, api_key="test-only", model_record_id="fixture", model_id=model,
                         display_name="fixture", capability="multimodal"),
        adapter_profile=resolve_adapter_profile_from_profiles(profiles, api_type="openai", base_url=base, model_id=model),
        thinking_enabled=False, thinking_budget=0, max_tokens=64, temperature=0,
    )


@pytest.mark.asyncio
async def test_upload_reference_live_turn_file_tool_and_replay(tmp_path, monkeypatch):
    root, data, db = tmp_path / "project", tmp_path / "data", tmp_path / "core.db"
    root.mkdir()
    original = root / "原件.png"
    original.write_bytes(picture(color=(24, 50, 128)))
    note = b"reference body not for auto-upload"
    # No user's installed plugins or auxiliary processes participate in this transport test.
    monkeypatch.setattr("lamtools_core.app.http_agent_app.bundled_plugins_dir", lambda: tmp_path / "plugins")
    app = create_core_agent_http_app(core_db=db, work_root=root, data_dir=data)
    with TestClient(app) as client:
        def upload(name, raw, mime, session="s"):
            response = client.post(f"/api/core/sessions/{session}/attachments", files={"file": (name, raw, mime)})
            assert response.status_code == 200, response.text
            return response.json()

        pic = upload("p.png", picture(), "image/png")
        doc = upload("note.txt", note, "text/plain")
        invalid = upload("bad.png", b"not an image", "image/png")
        other = upload("secret.png", picture(), "image/png", session="other")
        ref = client.post("/api/core/sessions/s/attachments/reference", json={"path": str(original)}).json()
        assert all(a.get("artifact_id") for a in (pic, doc, ref, invalid))

    project_model(root, name="deepseek-v4.1-flash")
    handle = await open_core_app_db(db)
    try:
        store = CoreAttachmentStore(handle.session_factory, data)
        sent = []
        state = InMemoryRuntimeStateStore()
        catalog = create_core_agent_operations(
            spec=CoreAgentSpec(default_model="deepseek-v4.1-flash"),
            paths=CoreAgentPaths(data_dir=data, work_root=root), runtime_state_store=state,
            model_provider=offline_provider(monkeypatch, sent), attachment_service=store,
        )

        async def turn(message, *attachments):
            before = len(sent)
            prepared = await DefaultCoreLiveMemberHooks().prepare_turn_input(
                thread_id="s", params={"work_root": str(root)}, input_items=[
                    {"type": "text", "text": message},
                    *[{"type": "attachment", "attachment_id": a["id"]} for a in attachments],
                ])
            result = await catalog.execute("turn.start", {
                "thread_id": "s", "message": prepared.runtime_text, **prepared.runtime_extras})
            assert result.status == "ok", result.payload.get("error")
            return [m["content"] for m in sent[before] if m["role"] == "user"]

        users = await turn("compare photos", pic, doc, invalid, ref, other)
        content = users[-1]
        assert [pixels(part)[0] for part in content if part["type"] == "image_url"] == [(14, 19, 207), (24, 50, 128)]
        index = content[0]["text"]
        assert "compare photos" in index and "bad.png" in index and "secret.png" not in index
        assert note.decode() not in index and Path(doc["path"]).as_posix() in index
        assert len(sent) == 2
        assert any(m["role"] == "tool" and note.decode() in str(m["content"]) for m in sent[1])
        history = await state.get_history("s")
        assert "data:image/" not in str(history) and "compare photos" in str(history)
        users = await turn("follow up")
        assert "compare photos" in str(users) and pic["id"] in str(users) and "follow up" in str(users)
        assert "data:image/" not in str(users)
        users = await turn("", pic)
        assert pixels(users[-1][1])[0] == (14, 19, 207)
    finally:
        await handle.engine.dispose()
