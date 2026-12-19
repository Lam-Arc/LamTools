import asyncio
import base64
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from lamtools_core.local_models.realtime import Realtime
from lamtools_core.local_models.realtime_opencode import (
    OPENCODE_GO_URL, OpenCodeLiveEndpoint, resolve_opencode_live,
)

ID = "e" * 32


def provider(**changes):
    return SimpleNamespace(**({"id": "opencode-go", "base_url": OPENCODE_GO_URL,
                               "api_type": "openai", "api_key": "fake-key"} | changes))


def test_external_endpoint_is_pinned_and_never_inferred_from_another_provider():
    assert resolve_opencode_live(provider()) == OpenCodeLiveEndpoint("fake-key")
    for p in [None, provider(base_url="https://example.org"), provider(api_key=""),
              provider(api_key="********"), provider(api_key="invalid Unicode密钥"),
              provider(id="other"), provider(api_type="anthropic")]:
        with pytest.raises(HTTPException):
            resolve_opencode_live(p)


@pytest.mark.asyncio
async def test_external_transport_sends_exact_frame_no_redirect_and_stable_session(monkeypatch):
    calls = []
    clients = []
    consumed_trailers = []
    origin_client = httpx.AsyncClient

    class StreamWithTrailer(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"reasoning_content":"not surfaced"}}]}\n\n'
            yield b'data: {"choices":[{"delta":{"content":"SHOW: yes"}}]}\n\n'
            yield b'data: [DONE]\n\n'
            consumed_trailers.append(True)

    async def handler(request):
        calls.append((str(request.url), dict(request.headers), json.loads(request.content)))
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=StreamWithTrailer())

    def client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        clients.append(origin_client(**kwargs, transport=httpx.MockTransport(handler)))
        return clients[-1]

    monkeypatch.setattr(httpx, "AsyncClient", client)
    resolves = []
    app = Realtime(SimpleNamespace(), subtitle=lambda _: None, external_provider=lambda: (
        resolves.append(True) or provider()))
    send = lambda action, **kw: app.dispatch(dict(action=action, id=ID, **kw))
    try:
        with pytest.raises(HTTPException):
            await send("start", source="arbitrary-endpoint")
        assert not resolves and app.session is None
        with pytest.raises(HTTPException, match="共享整个显示器"):
            await send("start", source="opencode-go")
        assert not resolves and not calls
        started = await send("start", source="opencode-go", monitor=[0, 0, 1920, 1080])
        assert started["source"] == "opencode-go"
        with pytest.raises(HTTPException):
            await send("start", source="local", monitor=[0, 0, 1920, 1080])
        with pytest.raises(HTTPException):
            await send("input", seq=1, source="local")
        frame_bytes = b"exact unmodified frame data"
        user = [{"type": "image_url", "image_url": {
            "url": "data:image/jpeg;base64," + base64.b64encode(frame_bytes).decode()}}]
        for _ in range(2):
            assert await app.infer(app.session, "system", user, 190) == "SHOW: yes"
        assert len(clients) == 1 and not clients[0].is_closed
        assert consumed_trailers == [True, True]
        for url, headers, body in calls:
            assert url == OPENCODE_GO_URL + "/chat/completions"
            assert headers["x-opencode-session"] == "ses_" + ID
            assert headers["authorization"] == "Bearer fake-key"
            assert body["model"] == "deepseek-v4.1-flash"
            assert body["thinking"] == {"type": "disabled"}
            assert body["max_tokens"] == 4096
            assert body["messages"][1]["content"] == user
            assert "tools" not in body
    finally:
        await app.close()
    assert len(clients) == 1 and clients[0].is_closed


@pytest.mark.asyncio
async def test_finished_plan_is_not_held_by_an_open_transport_tail(monkeypatch):
    entered_trailer = asyncio.Event()
    origin_client = httpx.AsyncClient

    class IndefiniteTrailer(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"KEEP"}}]}\n\n'
            yield b'data: [DONE]\n\n'
            entered_trailer.set()
            await asyncio.Event().wait()

    def handler(_request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              stream=IndefiniteTrailer())

    def client(**kwargs):
        return origin_client(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(httpx, "AsyncClient", client)
    app = Realtime(SimpleNamespace(), external_provider=provider)
    await app.dispatch({"action":"start", "id":ID, "source":"opencode-go", "monitor":[0,0,640,480]})
    try:
        assert await asyncio.wait_for(app.query(app.session, "planner", "words", 160), .5) == "KEEP"
        assert entered_trailer.is_set()
    finally:
        await app.close()


@pytest.mark.asyncio
async def test_default_start_remains_local_and_never_resolves_external():
    def unexpected():
        pytest.fail("local start must not resolve the network provider")

    app = Realtime(SimpleNamespace(endpoint=None, active={}), external_provider=unexpected)
    with pytest.raises(HTTPException, match="本地 Tide"):
        await app.dispatch({"id": ID, "action": "start"})
