"""Usage persistence stays attached to each model call without blocking the owner."""
from __future__ import annotations

import asyncio
from contextlib import aclosing, asynccontextmanager
import sqlite3
import threading

import httpx
import pytest

from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.http_client import CoreHttpConnectionPool, CoreHttpLLMClient, LLMConfig
from lamtools_core.usage import ledger, recorder


@pytest.fixture
def client_and_db(tmp_path, monkeypatch):
    from lamtools_core.usage import native
    monkeypatch.setattr(native, "record", lambda *args: False)
    path = tmp_path / "usage.db"
    monkeypatch.setenv("LAMTOOLS_CORE_USAGE_DB", str(path))
    monkeypatch.delenv("LAMTOOLS_LLM_RAW_RECORDING", raising=False)
    conn = ledger._connect()
    conn.close()

    @asynccontextmanager
    async def mock_http(_self, _endpoint):
        def handler(request):
            import json
            if json.loads(request.content).get("stream", False):
                return httpx.Response(200, content=(
                    b'data: {"choices":[{"delta":{"content":"ready"},"finish_reason":null}]}\n\n'
                    b'data: {"choices":[],"usage":{"prompt_tokens":7,"completion_tokens":3}}\n\n'
                    b'data: [DONE]\n\n'
                ))
            return httpx.Response(200, json={
                "choices": [{"message": {"content": "ready"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            })
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False) as client:
            yield client

    monkeypatch.setattr(CoreHttpLLMClient, "_http_client", mock_http)
    client = CoreHttpLLMClient(config=LLMConfig(
        provider_name="probe", provider_id="probe", provider_api_type="openai",
        base_url="http://127.0.0.1:1/v1", api_key="test",
        model_record_id="probe", model_id="probe", display_name="probe",
    ), adapter_profile={"protocol": "openai-chat-completions"}, thinking_enabled=False,
        thinking_budget=0, max_tokens=64, temperature=0)
    return client, path


def _ledger_row(path):
    with sqlite3.connect(path) as connection:
        return connection.execute(
            "SELECT COUNT(*),SUM(input_tokens),SUM(output_tokens) FROM model_usage"
        ).fetchone()


async def _call(client, mode):
    request = LLMRequest(messages=[ChatMessage("user", "test")])
    if mode == "stream":
        events = [event async for event in client.stream(request)]
        assert events[-1].kind == "done"
    else:
        reply = await client.complete(request)
        assert reply.content == "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["stream", "complete"])
async def test_usage_waits_for_real_locked_db_off_owner_loop(client_and_db, monkeypatch, mode):
    client, path = client_and_db
    ready, release = threading.Event(), threading.Event()
    def lock():
        with sqlite3.connect(path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            ready.set()
            release.wait(1.5)  # Bounded even if the owner loop regresses.
            connection.rollback()
    writer = threading.Thread(target=lock)
    writer.start()
    assert await asyncio.to_thread(ready.wait, 2)
    original = recorder.record_llm_call
    entered = threading.Event()
    threads = []
    def tracked(*args, **kwargs):
        threads.append(threading.get_ident())
        entered.set()
        original(*args, **kwargs)
    monkeypatch.setattr(recorder, "record_llm_call", tracked)
    owner = threading.get_ident()
    task = asyncio.create_task(_call(client, mode))
    try:
        assert await asyncio.to_thread(entered.wait, 3)
        await asyncio.sleep(.02)  # Real owner-loop heartbeat while SQLite waits.
        assert not task.done(), "owner loop did not resume while the ledger write was pending"
        assert len(threads) == 1 and threads[0] != owner
        assert _ledger_row(path)[0] == 0
    finally:
        release.set()
        await asyncio.to_thread(writer.join)
        await task
    assert _ledger_row(path) == (1, 7, 3)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["stream", "complete"])
async def test_usage_cancel_drains_and_preserves_cancellation(client_and_db, monkeypatch, mode):
    client, path = client_and_db
    entered, release = threading.Event(), threading.Event()
    original = recorder.record_llm_call
    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(2)
        original(*args, **kwargs)
    monkeypatch.setattr(recorder, "record_llm_call", delayed)
    task = asyncio.create_task(_call(client, mode))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        await asyncio.sleep(.01)
        task.cancel()
        await asyncio.sleep(.01)
        assert not task.done()
        assert _ledger_row(path)[0] == 0
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert _ledger_row(path) == (1, 7, 3)


@pytest.mark.asyncio
async def test_terminal_event_has_usage_durable_before_close(client_and_db):
    client, path = client_and_db
    request = LLMRequest(messages=[ChatMessage("user", "test")])
    got_done = False
    async with aclosing(client.stream(request)) as stream:
        async for event in stream:
            if event.kind == "done":
                assert _ledger_row(path) == (1, 7, 3)
                got_done = True
                break
    assert got_done and _ledger_row(path) == (1, 7, 3)


@pytest.mark.asyncio
async def test_usage_write_failure_is_logged_and_does_not_break_call(client_and_db, monkeypatch, caplog):
    client, path = client_and_db
    def fail():
        raise sqlite3.OperationalError("synthetic ledger failure")
    monkeypatch.setattr(ledger, "_connect", fail)
    await _call(client, "stream")
    assert "failed to record model usage for probe" in caplog.text
    assert _ledger_row(path)[0] == 0



@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["stream", "complete"])
async def test_executor_rejection_preserves_usage_write(client_and_db, monkeypatch, caplog, mode):
    client, path = client_and_db
    submissions = []
    def reject(*args):
        submissions.append(args)
        raise RuntimeError("Executor shutdown has been called")
    monkeypatch.setattr(asyncio.get_running_loop(), "run_in_executor", reject)
    await _call(client, mode)
    assert len(submissions) == 1
    assert _ledger_row(path) == (1, 7, 3)
    assert "usage executor unavailable" in caplog.text



@pytest.mark.asyncio
async def test_usage_recorder_exception_is_logged_and_nonfatal(client_and_db, monkeypatch, caplog):
    client, path = client_and_db
    def fail(*args, **kwargs):
        raise RuntimeError("synthetic recorder failure")
    monkeypatch.setattr(recorder, "record_llm_call", fail)
    await _call(client, "stream")
    assert "failed to record LLM usage" in caplog.text
    assert _ledger_row(path)[0] == 0


def test_usage_is_drained_during_asyncio_shutdown(client_and_db, monkeypatch):
    client, path = client_and_db
    original = recorder.record_llm_call
    entered, release = threading.Event(), threading.Event()
    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(2)
        original(*args, **kwargs)
    monkeypatch.setattr(recorder, "record_llm_call", delayed)
    async def main():
        task = asyncio.create_task(_call(client, "stream"))
        assert await asyncio.to_thread(entered.wait, 2)
        threading.Timer(.05, release.set).start()
        return task  # asyncio.run cancels the active call while shutting down.
    task = asyncio.run(main())
    assert task.cancelled()
    assert _ledger_row(path) == (1, 7, 3)


@pytest.mark.asyncio
async def test_realtime_terminal_does_not_wait_for_ledger_and_pool_drains(client_and_db, monkeypatch):
    client, path = client_and_db
    entered, release = threading.Event(), threading.Event()
    original = recorder.record_llm_call
    def delayed(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        original(*args, **kwargs)
    monkeypatch.setattr(recorder, "record_llm_call", delayed)
    async with CoreHttpConnectionPool() as pool:
        client._http_pool = pool
        request = LLMRequest(messages=[ChatMessage("user", "test")],
                             metadata={"_runtime_session_id": "sunday-realtime:test"})
        try:
            events = await asyncio.wait_for(_collect(client, request), timeout=1)
            assert events[-1].kind == "done"
            assert await asyncio.to_thread(entered.wait, 1)
            assert _ledger_row(path)[0] == 0
            drain = asyncio.create_task(pool.drain_usage())
            await asyncio.sleep(.02)
            assert not drain.done()
        finally:
            release.set()
        await drain
        assert _ledger_row(path) == (1, 7, 3)


async def _collect(client, request):
    return [event async for event in client.stream(request)]
