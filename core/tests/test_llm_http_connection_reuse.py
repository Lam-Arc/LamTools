"""Exercise the actual HTTP/1.1 connection pool, not a mocked transport."""
from __future__ import annotations

import asyncio
import json
from contextlib import aclosing, asynccontextmanager

import httpx
import pytest

from lamtools_core.app import http_agent_app
from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm import http_client as wire
from lamtools_core.kernel.errors import LLMProviderError


def _sse(payload):
    return b"data: " + json.dumps(payload).encode() + b"\n\n"


class LocalProvider:
    def __init__(self):
        self.connections = 0
        self.requests = []
        self.active = set()
        self.open_stream = asyncio.Event()
        self.stream_closed = asyncio.Event()

    async def serve(self, reader, writer):
        self.connections += 1
        connection = self.connections
        self.active.add(connection)
        try:
            while True:
                raw = await reader.readuntil(b"\r\n\r\n")
                headers = dict(
                    (key.strip().lower(), value.strip()) for key, value in
                    (line.split(b":", 1) for line in raw.split(b"\r\n")[1:-2])
                )
                payload = json.loads(await reader.readexactly(int(headers[b"content-length"])))
                mode = payload["messages"][-1]["content"]
                self.requests.append((connection, headers, payload))
                if mode == "broken":
                    writer.write(b"HTTP/1.1 200 OK\r\ncontent-length: 100\r\n\r\n{")
                    await writer.drain()
                    return
                if mode == "error":
                    body = b'{"error":{"message":"test overload"}}'
                    writer.write(b"HTTP/1.1 503 Service Unavailable\r\ncontent-length: "
                                 + str(len(body)).encode() + b"\r\n\r\n" + body)
                    await writer.drain()
                    continue
                if not payload.get("stream"):
                    body = json.dumps({"choices": [{"message": {"content": "ready"}}]}).encode()
                    writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nset-cookie: ignored=1\r\n"
                                 b"content-length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                    await writer.drain()
                    continue
                writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\n"
                             b"transfer-encoding: chunked\r\n\r\n")
                if mode == "tool":
                    delta = {"tool_calls": [{"index": 0, "id": "call_test", "type": "function",
                                            "function": {"name": "answer", "arguments": "{}"}}]}
                else:
                    delta = {"content": "ready"}
                chunk = _sse({"choices": [{"delta": delta, "finish_reason": None}]})
                writer.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
                await writer.drain()
                if mode == "cancel":
                    self.open_stream.set()
                    await reader.read()  # Must reach EOF when this HTTP response is cancelled.
                    self.stream_closed.set()
                    return
                tail = b"data: [DONE]\n\n"
                writer.write(f"{len(tail):x}\r\n".encode() + tail + b"\r\n")
                await writer.drain()
                if mode == "stalled-tail":
                    self.open_stream.set()
                    await reader.read()
                    self.stream_closed.set()
                    return
                await asyncio.sleep(0.005)  # Logical [DONE] isn't the HTTP chunk terminator.
                writer.write(b"0\r\n\r\n")
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            self.active.discard(connection)
            writer.close()
            try:
                await writer.wait_closed()
            except ConnectionError:
                pass


@asynccontextmanager
async def _provider(monkeypatch):
    monkeypatch.delenv("LAMTOOLS_LLM_RAW_RECORDING", raising=False)
    monkeypatch.setattr(wire.CoreHttpLLMClient, "_record_usage", lambda *args: None)
    fake = LocalProvider()
    async with await asyncio.start_server(fake.serve, "127.0.0.1", 0) as server:
        config = wire.LLMConfig(
            provider_name="Test", provider_id="test", provider_api_type="openai",
            base_url=f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1",
            api_key="fake-key", model_record_id="fake-ref", model_id="fake-model",
            display_name="Test", max_output_tokens=128,
        )
        monkeypatch.setattr(http_agent_app, "load_llm_config", lambda **kwargs: config)
        yield fake


def _request(mode="normal", *, messages=None, tools=None):
    return LLMRequest(messages=messages or [ChatMessage("user", mode)], tools=tools,
                      max_tokens=64, temperature=0)


async def _events(router, request):
    async with aclosing(router.stream(request)) as stream:
        events = []
        async for event in stream:
            events.append(event)
            if event.kind == "done":  # Kernel stops at the logical terminator.
                break
    return events


async def test_router_reuses_real_socket_across_complete_stream_tool_loops(monkeypatch):
    async with _provider(monkeypatch) as server:
        async with wire.CoreHttpConnectionPool() as pool:
            router = http_agent_app.CoreConfigRoutingLLMClient(default_model_ref="fake-ref", http_pool=pool)
            selected = router.with_runtime_options(thinking_enabled=False).with_pinned_model(
                "fake-ref", lambda config: config,
            )
            tool = {"type": "function", "function": {
                "name": "answer", "parameters": {"type": "object", "properties": {}},
            }}
            assert (await router.complete(_request())).content == "ready"
            first = await _events(selected, _request("tool", tools=[tool]))
            assert [event.kind for event in first] == ["tool_call_delta", "done"]
            history = [ChatMessage("user", "tool"),
                       ChatMessage("assistant", "", tool_calls=[
                           wire.LLMToolCall(id="call_test", name="answer", arguments="{}")
                       ]),
                       ChatMessage("tool", "ready", name="answer", tool_call_id="call_test")]
            follow = await _events(selected, _request(messages=history, tools=[tool]))
            assert [event.kind for event in follow] == ["content_delta", "done"]
            assert server.connections == 1
            assert server.requests[-1][2]["messages"][-1]["tool_call_id"] == "call_test"
            assert all(row[1][b"authorization"] == b"Bearer fake-key" for row in server.requests)
            assert all(b"cookie" not in row[1] for row in server.requests)
        async with asyncio.timeout(2):
            while server.active:
                await asyncio.sleep(0.005)


async def test_per_request_baseline_keeps_separate_real_sockets(monkeypatch):
    async with _provider(monkeypatch) as server:
        router = http_agent_app.CoreConfigRoutingLLMClient(default_model_ref="fake-ref")
        assert (await router.complete(_request())).content == "ready"
        assert (await _events(router, _request()))[-1].kind == "done"
        assert (await _events(router, _request()))[-1].kind == "done"
        assert server.connections == 3


async def test_cancel_and_close_an_early_stream_release_socket(monkeypatch):
    async with _provider(monkeypatch) as server, wire.CoreHttpConnectionPool() as pool:
        router = http_agent_app.CoreConfigRoutingLLMClient(default_model_ref="fake-ref", http_pool=pool)
        stream = router.stream(_request("cancel"))
        async with aclosing(stream):
            assert (await anext(stream)).kind == "content_delta"
            await asyncio.wait_for(server.open_stream.wait(), 2)
            pending = asyncio.create_task(anext(stream))
            await asyncio.sleep(0)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        await asyncio.wait_for(server.stream_closed.wait(), 2)
        assert (await router.complete(_request())).content == "ready"
        assert server.connections == 2
        server.open_stream.clear()
        server.stream_closed.clear()
        async with aclosing(router.stream(_request("cancel"))) as early:
            assert (await anext(early)).kind == "content_delta"
        await asyncio.wait_for(server.stream_closed.wait(), 2)
        assert (await router.complete(_request())).content == "ready"
        assert server.connections == 3


async def test_errors_and_stalled_tail_do_not_break_next_request(monkeypatch):
    async with _provider(monkeypatch) as server, wire.CoreHttpConnectionPool() as pool:
        router = http_agent_app.CoreConfigRoutingLLMClient(default_model_ref="fake-ref", http_pool=pool)
        with pytest.raises(LLMProviderError) as error:
            await _events(router, _request("error"))
        assert error.value.status_code == 503
        assert (await router.complete(_request())).content == "ready"
        assert server.connections == 1  # The error body was fully consumed.
        with pytest.raises(httpx.RemoteProtocolError):
            await router.complete(_request("broken"))
        assert (await router.complete(_request())).content == "ready"
        assert (await asyncio.wait_for(_events(router, _request("stalled-tail")), 1))[-1].kind == "done"
        await asyncio.wait_for(server.stream_closed.wait(), 2)
        assert (await router.complete(_request())).content == "ready"
        assert [row[0] for row in server.requests] == [1, 1, 1, 2, 2, 3]


def test_pool_uses_one_asyncio_loop_at_a_time_and_restarts_clean(monkeypatch):
    pool = wire.CoreHttpConnectionPool()
    owned = []

    async def run():
        async with pool:
            async with pool.borrow("http://127.0.0.1:1") as client:
                owned.append(client)
                assert not client.is_closed
                with pytest.raises(RuntimeError, match="owning event loop"):
                    await asyncio.to_thread(asyncio.run, borrow_on_other_loop())
            assert not client.is_closed
        assert client.is_closed

    async def borrow_on_other_loop():
        async with pool.borrow("http://127.0.0.1:1"):
            pass

    asyncio.run(run())
    asyncio.run(run())
    assert owned[0] is not owned[1]



async def test_pool_does_not_freeze_network_route_or_custom_tls(monkeypatch):
    real_client = httpx.AsyncClient
    created = []
    route = {"trust_env": False}

    def factory(**kwargs):
        created.append(kwargs)
        return real_client(transport=httpx.MockTransport(lambda _: httpx.Response(200)))

    monkeypatch.setattr(wire.httpx, "AsyncClient", factory)
    monkeypatch.setattr(wire, "httpx_client_kwargs", lambda _: dict(route))
    async with wire.CoreHttpConnectionPool() as pool:
        async with pool.borrow("https://one.example") as direct:
            async with pool.borrow("https://two.example") as compatible:
                assert compatible is direct
        route["proxy"] = "http://proxy.example"
        async with pool.borrow("https://one.example") as proxied:
            assert proxied is not direct
        route["verify"] = "custom.pem"
        async with pool.borrow("https://one.example") as custom_first:
            pass
        async with pool.borrow("https://one.example") as custom_next:
            assert custom_first.is_closed and custom_next is not custom_first
        assert custom_next.is_closed
        assert not direct.is_closed and not proxied.is_closed
        assert [options.get("proxy") for options in created] == [None, route["proxy"], route["proxy"], route["proxy"]]
    assert direct.is_closed and proxied.is_closed


async def test_exceptional_lifespan_closes_reusable_transport():
    pool = wire.CoreHttpConnectionPool()
    with pytest.raises(ValueError, match="test failure"):
        async with pool:
            async with pool.borrow("http://127.0.0.1:1") as client:
                pass
            raise ValueError("test failure")
    assert client.is_closed
