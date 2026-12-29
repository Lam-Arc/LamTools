"""调用台的进阶能力：流式文本、任务型视频、参考图与错误提示。

user:“该做的你都做一下 把它给打磨成熟”
+(能用之后最影响日常的是：文本要边生成边看见、视频要能等任务完成、图片要能带参考图、
失败要说清楚是密钥还是限流。)

全部离线：文本用假客户端，媒体用 httpx MockTransport。
"""
from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

import httpx
import pytest

from lamtools_core.llm import LLMStreamEvent, LLMUsage


def _write_provider(root: Path, provider_id: str, name: str, *, base_url: str) -> None:
    path = root / "providers" / f"{provider_id}.jsonc"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"id": provider_id, "name": name, "api_type": "openai", "base_url": base_url}
    data["api_" + "key"] = "test-key"
    path.write_text(json.dumps(data), encoding="utf-8")


def _write_model(root: Path, record_id: str, *, model_id: str, output_type: str) -> None:
    path = root / "models" / f"{record_id}.jsonc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "id": record_id,
        "model_id": model_id,
        "display_name": model_id.upper(),
        "provider": "OpenAI",
        "provider_id": "openai",
        "output_type": output_type,
        "capability": "text",
        "enabled": True,
    }), encoding="utf-8")


class StreamingClient:
    def __init__(self, *, fail: bool = False, content: tuple[str, ...] = ("你", "好")) -> None:
        self.fail = fail
        self.content = content
        self.complete_calls = 0

    async def stream(self, request):
        if self.fail:
            raise RuntimeError("stream not supported")
        for piece in self.content:
            yield LLMStreamEvent(kind="content_delta", content=piece)
            await asyncio.sleep(0)
        yield LLMStreamEvent(
            kind="finish",
            finish_reason="stop",
            usage=LLMUsage(prompt_tokens=3, completion_tokens=4, total_tokens=7),
        )
        yield LLMStreamEvent(kind="done")

    async def complete(self, request):
        self.complete_calls += 1
        from lamtools_core.llm import LLMResponse

        return LLMResponse(
            content="回退结果",
            usage=LLMUsage(total_tokens=5),
            finish_reason="stop",
        )


@pytest.fixture
def advanced_root(tmp_path, isolated_config_root):
    from lamtools_core.cli import configure_model_store_context

    configure_model_store_context(work_root=None, store=None)
    _write_provider(isolated_config_root, "openai", "OpenAI", base_url="https://api.example.com/v1")
    _write_model(isolated_config_root, "text-model", model_id="gpt-test", output_type="text")
    _write_model(isolated_config_root, "image-model", model_id="img-test", output_type="image")
    _write_model(isolated_config_root, "video-model", model_id="vid-test", output_type="video")
    return tmp_path / "data", tmp_path / "work"


def _service(roots, *, client=None, transport: httpx.AsyncBaseTransport | None = None):
    from lamtools_core.direct import DirectCallService, DirectExecutor

    data_dir, work_root = roots
    executor = DirectExecutor(
        llm_client_factory=(lambda target: client) if client is not None else None,
        http_client_factory=(
            (lambda: httpx.AsyncClient(transport=transport)) if transport is not None else None
        ),
    )
    return DirectCallService(data_dir=data_dir, work_root=str(work_root), executor=executor)


@pytest.mark.asyncio
async def test_text_stream_writes_content_while_running(advanced_root):
    client = StreamingClient()
    service = _service(advanced_root, client=client)

    record = await service.submit({"model_ref": "text-model", "prompts": ["讲两句"]})
    # 流式写入是逐步落盘的：等待任务跑完之前就能读到部分文本。
    for _ in range(50):
        await asyncio.sleep(0.01)
        current = service.get(record.id)
        if current and current.results and current.results[0].text:
            break
    assert current is not None
    assert current.results[0].text

    await service.wait(record.id)
    final = service.get(record.id)
    assert final is not None
    assert final.results[0].text == "你好"
    assert final.results[0].usage["total_tokens"] == 7
    assert client.complete_calls == 0


@pytest.mark.asyncio
async def test_text_stream_falls_back_to_complete(advanced_root):
    client = StreamingClient(fail=True)
    service = _service(advanced_root, client=client)

    record = await service.submit({"model_ref": "text-model", "prompts": ["讲两句"]})
    await service.wait(record.id)

    stored = service.get(record.id)
    assert stored is not None
    assert stored.status == "completed"
    assert stored.results[0].text == "回退结果"
    assert client.complete_calls == 1


@pytest.mark.asyncio
async def test_video_polls_until_task_completes(advanced_root):
    polls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"id": "job-1", "status": "processing"})
        if request.url.path.endswith("/videos/generations/job-1"):
            polls["count"] += 1
            if polls["count"] < 2:
                return httpx.Response(200, json={"status": "processing"})
            return httpx.Response(200, json={
                "status": "completed",
                "data": [{"url": "https://cdn.example.com/out.mp4"}],
            })
        if request.url.host == "cdn.example.com":
            return httpx.Response(200, content=b"\x00\x00\x00\x18ftypmp42", headers={"content-type": "video/mp4"})
        return httpx.Response(404)

    service = _service(advanced_root, transport=httpx.MockTransport(handler))

    record = await service.submit({
        "model_ref": "video-model",
        "prompts": ["一只猫在跳舞"],
        "params": {"poll_interval": 0.01, "poll_attempts": 5},
    })
    await service.wait(record.id)

    stored = service.get(record.id)
    assert stored is not None
    assert stored.status == "completed", stored.error
    files = stored.results[0].files
    assert len(files) == 1
    assert Path(files[0]["path"]).is_file()
    assert files[0]["mime_type"] == "video/mp4"


@pytest.mark.asyncio
@pytest.mark.parametrize("reference_kind", ["url", "data", "local"])
async def test_image_edit_uses_reference_urls(advanced_root, monkeypatch, reference_kind):
    seen = {"gets": 0, "posts": 0}
    raw = b"\x89PNG\r\n\x1a\nref"
    real_client = httpx.AsyncClient

    def asset_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.host == "ref.example.com"
        assert "authorization" not in request.headers
        assert "x-api-key" not in request.headers
        seen["gets"] += 1
        return httpx.Response(200, content=raw, headers={"content-type": "image/png"})

    def isolated_client(*args, **kwargs):
        if "transport" not in kwargs:
            assert kwargs.get("follow_redirects") is False
            kwargs.pop("proxy", None)
            kwargs["transport"] = httpx.MockTransport(asset_handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", isolated_client)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.host == "api.example.com"
        assert request.url.path.endswith("/images/edits")
        assert request.headers["authorization"] == "Bearer test-key"
        assert request.headers["content-type"].startswith("multipart/form-data")
        assert b"watercolor" in request.content
        assert raw in request.content
        seen["posts"] += 1
        return httpx.Response(200, json={
            "data": [{"b64_json": base64.b64encode(b"\x89PNG\r\n\x1a\nout").decode()}],
        })

    if reference_kind == "url":
        reference = "https://ref.example.com/a.png"
    elif reference_kind == "data":
        reference = "data:image/png;base64," + base64.b64encode(raw).decode()
    else:
        work_root = advanced_root[1]
        work_root.mkdir(parents=True, exist_ok=True)
        (work_root / "a.png").write_bytes(raw)
        reference = "a.png"
    service = _service(advanced_root, transport=httpx.MockTransport(handler))
    record = await service.submit({
        "model_ref": "image-model",
        "prompts": ["watercolor"],
        "params": {"reference_urls": [reference]},
    })
    await service.wait(record.id)
    stored = service.get(record.id)
    assert stored is not None
    assert stored.status == "completed", stored.results[0].error
    assert seen["gets"] == (1 if reference_kind == "url" else 0)
    assert seen["posts"] == 1
    assert Path(stored.results[0].files[0]["path"]).read_bytes().endswith(b"out")


@pytest.mark.asyncio
@pytest.mark.parametrize("reference", ["../outside.png", "https://user:pass@ref.example.com/a.png"])
async def test_image_edit_rejects_unsafe_reference(advanced_root, monkeypatch, reference):
    work_root = advanced_root[1]
    work_root.mkdir(parents=True, exist_ok=True)
    (work_root.parent / "outside.png").write_bytes(b"outside")
    calls = []
    real_client = httpx.AsyncClient

    def handler(request):
        calls.append(request.url)
        return httpx.Response(500)

    def isolated_client(*args, **kwargs):
        kwargs.pop("proxy", None)
        kwargs.setdefault("transport", httpx.MockTransport(handler))
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", isolated_client)
    service = _service(advanced_root, transport=httpx.MockTransport(handler))
    record = await service.submit({
        "model_ref": "image-model", "prompts": ["watercolor"],
        "params": {"reference_urls": [reference]},
    })
    await service.wait(record.id)
    stored = service.get(record.id)
    assert stored.status == "failed"
    assert not calls
    assert stored.results[0].error
    assert "positional argument" not in stored.results[0].error


@pytest.mark.asyncio
async def test_media_auth_error_is_explained(advanced_root):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    service = _service(advanced_root, transport=httpx.MockTransport(handler))

    record = await service.submit({"model_ref": "image-model", "prompts": ["一只猫"]})
    await service.wait(record.id)

    stored = service.get(record.id)
    assert stored is not None
    message = stored.results[0].error
    assert "401" in message
    assert "密钥" in message or "鉴权" in message


@pytest.mark.asyncio
async def test_all_failed_results_mark_the_call_failed(advanced_root):
    class AlwaysFail:
        async def complete(self, request):
            raise RuntimeError("供应商返回 500")

    service = _service(advanced_root, client=AlwaysFail())
    record = await service.submit({"model_ref": "text-model", "prompts": ["一", "二"]})
    await service.wait(record.id)

    stored = service.get(record.id)
    assert stored is not None
    assert stored.status == "failed"
    assert all(item.status == "error" for item in stored.results)


@pytest.mark.asyncio
async def test_stream_request_carries_a_stable_session_id(advanced_root):
    client = StreamingClient()
    seen: list[dict] = []

    original_stream = client.stream

    async def capture(request):
        seen.append(dict(request.metadata or {}))
        async for event in original_stream(request):
            yield event

    client.stream = capture  # type: ignore[method-assign]
    service = _service(advanced_root, client=client)

    record = await service.submit({"model_ref": "text-model", "prompts": ["你好"]})
    await service.wait(record.id)

    assert seen and str(seen[0].get("_runtime_session_id", "")).startswith("direct:")

@pytest.mark.asyncio
@pytest.mark.parametrize("ending,expected", [
    ("truncated", "failed"),
    ("empty", "failed"),
    ("finish", "completed"),
    ("done", "completed"),
])
async def test_direct_text_http_stream_requires_terminal(advanced_root, monkeypatch, ending, expected):
    from lamtools_core.llm.http_client import CoreHttpLLMClient

    bodies = []
    def handler(request):
        bodies.append(json.loads(request.content))
        if not bodies[-1].get("stream"):
            return httpx.Response(500, json={"error": "unexpected second request"})
        events = []
        if ending != "empty":
            events.append('data: {"choices":[{"index":0,"delta":{"content":"partial"}}]}')
        if ending == "finish":
            events.append('data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}')
        elif ending == "done":
            events.append("data: [DONE]")
        return httpx.Response(200, text="\n\n".join(events) + "\n\n",
                              headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(CoreHttpLLMClient, "_http_client", lambda self, endpoint:
                        httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    service = _service(advanced_root)
    record = await service.submit({"model_ref": "text-model", "prompts": ["test"]})
    await service.wait(record.id)
    stored = service.get(record.id)
    assert len(bodies) == 1
    assert stored.status == expected
    assert stored.results[0].text == ("" if ending == "empty" else "partial")
    if expected == "failed":
        assert stored.results[0].status == "error"
        assert stored.results[0].error
    else:
        assert stored.results[0].status == "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_local,asset_local,custom_poll", [
    (False, False, False),
    (False, True, True),
    (True, False, True),
])
async def test_direct_media_egress_uses_actual_destination(
    advanced_root, isolated_config_root, monkeypatch, provider_local, asset_local, custom_poll
):
    from lamtools_core.config.network import NETWORK_NAMESPACE
    from lamtools_core.config.settings_store import set_setting

    proxy = "http://127.0.0.1:7890"
    set_setting(NETWORK_NAMESPACE, {"proxy": proxy, "no_proxy": "poll.example.com"})
    provider = "http://127.0.0.1:8101/v1" if provider_local else "https://api.example.com/v1"
    _write_provider(isolated_config_root, "openai", "OpenAI", base_url=provider)
    asset = "http://127.0.0.1:8102/result.mp4" if asset_local else "https://cdn.example.com/result.mp4"
    poll = "https://poll.example.com/jobs/{id}"
    seen = []
    real_client = httpx.AsyncClient

    def client(*args, **kwargs):
        actual_proxy = kwargs.pop("proxy", None)
        assert kwargs.get("trust_env") is False
        def handler(request):
            seen.append((request.method, request.url.host, actual_proxy))
            if request.method == "POST":
                return httpx.Response(200, json={"id": "job", "status": "processing"})
            if str(request.url) == asset:
                assert "authorization" not in request.headers
                return httpx.Response(200, content=b"video", headers={"content-type": "video/mp4"})
            return httpx.Response(200, json={"status": "completed", "data": [{"url": asset}]})
        return real_client(*args, **kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client)
    service = _service(advanced_root)
    params = {"poll_attempts": 1}
    if custom_poll:
        params["poll_url"] = poll
    record = await service.submit({"model_ref": "video-model", "prompts": ["test"], "params": params})
    await service.wait(record.id)
    stored = service.get(record.id)
    assert stored.status == "completed", stored.results[0].error
    provider_host = "127.0.0.1" if provider_local else "api.example.com"
    provider_proxy = None if provider_local else proxy
    assert seen == [
        ("POST", provider_host, provider_proxy),
        ("GET", "poll.example.com" if custom_poll else provider_host, None if custom_poll else provider_proxy),
        ("GET", "127.0.0.1" if asset_local else "cdn.example.com", None if asset_local else proxy),
    ]
    assert Path(stored.results[0].files[0]["path"]).read_bytes() == b"video"


@pytest.mark.asyncio
async def test_direct_audio_egress_uses_provider(advanced_root, isolated_config_root, monkeypatch):
    from lamtools_core.config.network import NETWORK_NAMESPACE
    from lamtools_core.config.settings_store import set_setting
    proxy = "http://127.0.0.1:7890"
    set_setting(NETWORK_NAMESPACE, {"proxy": proxy})
    _write_model(isolated_config_root, "audio-model", model_id="audio-test", output_type="audio")
    real_client = httpx.AsyncClient
    seen = []
    def client(*args, **kwargs):
        seen.append(kwargs.pop("proxy", None))
        return real_client(*args, **kwargs, transport=httpx.MockTransport(
            lambda r: httpx.Response(200, content=b"audio", headers={"content-type": "audio/mpeg"})))
    monkeypatch.setattr(httpx, "AsyncClient", client)
    service = _service(advanced_root)
    record = await service.submit({"model_ref": "audio-model", "prompts": ["test"]})
    await service.wait(record.id)
    stored = service.get(record.id)
    assert stored.status == "completed", stored.results[0].error
    assert seen == [proxy]


@pytest.mark.asyncio
async def test_direct_video_uses_real_local_proxy(advanced_root, isolated_config_root):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from lamtools_core.config.network import NETWORK_NAMESPACE
    from lamtools_core.config.settings_store import set_setting

    seen = []
    class Proxy(BaseHTTPRequestHandler):
        def reply(self, body, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen.append(("POST", self.path, self.headers.get("Authorization")))
            body = json.dumps({"data": [{"url": "http://cdn.invalid/result.mp4"}]}).encode()
            self.reply(body, "application/json")

        def do_GET(self):
            seen.append(("GET", self.path, self.headers.get("Authorization")))
            self.reply(b"video-fixture", "video/mp4")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            set_setting(NETWORK_NAMESPACE, {"proxy": f"http://127.0.0.1:{server.server_port}"})
            _write_provider(isolated_config_root, "openai", "OpenAI", base_url="http://provider.invalid/v1")
            service = _service(advanced_root)
            record = await service.submit({"model_ref": "video-model", "prompts": ["test"]})
            await service.wait(record.id)
            stored = service.get(record.id)
            assert stored.status == "completed", stored.results[0].error
            assert Path(stored.results[0].files[0]["path"]).read_bytes() == b"video-fixture"
            assert seen == [
                ("POST", "http://provider.invalid/v1/videos/generations", "Bearer test-key"),
                ("GET", "http://cdn.invalid/result.mp4", None),
            ]
        finally:
            server.shutdown()
            thread.join(timeout=5)
