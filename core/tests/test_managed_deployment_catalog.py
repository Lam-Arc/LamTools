"""Upgrade and real loopback wire regressions for the managed deployment catalog."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

import pytest

from lamtools_core.app.http_agent_app import _register_model_operations
from lamtools_core.cli_commands.config import load_llm_config
from lamtools_core.config.model_store import ModelConfig, ModelStore
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore
from lamtools_core.direct.service import DirectCallService
from lamtools_core.llm import ChatMessage, LLMRequest
from lamtools_core.llm.http_client import CoreHttpLLMClient
from lamtools_core.local_models.binding import (
    MANAGED_PROVIDER_ID, LiveEndpoint, LocalModelUnavailableError, publish, revoke,
)

REF, MODEL = "tide-compact-v1", "demo"
ORIGINAL, ALIAS = "strata-demo", "strata-demo-2"


@asynccontextmanager
async def service(ref=REF, model=MODEL, reply="new engine"):
    seen = []
    secret = "isolated-fixture-key"
    owned = True

    async def serve(reader, writer):
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode()
            line, *headers = head.split("\r\n")
            fields = dict((k.lower(), v.strip()) for k, v in (row.split(":", 1) for row in headers if ":" in row))
            size = int(fields.get("content-length", 0))
            body = json.loads(await reader.readexactly(size)) if size else {}
            seen.append((line.split()[1], body.get("model"), fields.get("authorization") == f"Bearer {secret}"))
            if line.startswith("GET"):
                result, kind = json.dumps({"data": [{"id": model}]}), "application/json"
            elif body.get("stream"):
                frames = [
                    {"choices": [{"index": 0, "delta": {"content": reply}, "finish_reason": None}]},
                    {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                ]
                result, kind = "".join(f"data: {json.dumps(frame)}\n\n" for frame in frames) + "data: [DONE]\n\n", "text/event-stream"
            else:
                result, kind = json.dumps({
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
                }), "application/json"
            data = result.encode()
            writer.write(f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\nContent-Type: {kind}\r\nConnection: close\r\n\r\n".encode() + data)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    listener = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = listener.sockets[0].getsockname()[1]
    live = LiveEndpoint("strata", ref, f"http://127.0.0.1:{port}/v1", model, secret, lambda: owned, 60)
    publish(live)
    try:
        async with listener:
            yield live, seen
    finally:
        owned = False
        revoke(live)


def registration(live):
    return {
        "name": "Strata test", "base_url": live.base_url, "api_type": "openai-compatible",
        "extra": {"local_runtime": live.engine, "local_ref": live.ref, "adapter_profile_id": "openai-compatible"},
        "models": [{"model_id": live.model, "display_name": "Same visible name", "enabled": True}],
    }


def client(record):
    return CoreHttpLLMClient(
        config=load_llm_config(model_ref=record), adapter_profile={"protocol": "openai-chat"},
        thinking_enabled=False, thinking_budget=0, max_tokens=20, temperature=0.0,
    )


@pytest.mark.asyncio
async def test_managed_catalog_upgrade_restart_distinct_models_and_wire(isolated_config_root):
    providers, models = ProviderStore(), ModelStore()

    for pid, port, enabled, temperature in [(ORIGINAL, 62001, False, .4), (ALIAS, 62002, True, .8)]:
        providers.write(ProviderConfig(
            id=pid, name=pid, base_url=f"http://127.0.0.1:{port}/v1", api_type="openai-compatible",
            extra={"local_runtime": "strata", "local_ref": REF},
        ), scope="global", work_root=None)
        models.write(ModelConfig(
            id=pid + "-model", provider_id=pid, model_id=MODEL, display_name="Same visible name",
            enabled=enabled, temperature=temperature,
        ), scope="global", work_root=None)
    for pid, url, extra in [
        ("manual-loopback", "http://127.0.0.1:62003/v1", {}),
        ("manual-lan", "http://192.168.12.34:62004/v1", {}),
        ("external", "http://127.0.0.1:62005/v1", {"local_runtime": "external"}),
    ]:
        providers.write(ProviderConfig(id=pid, name=pid, base_url=url, api_type="openai-compatible",
                                       extra=extra), scope="global", work_root=None)
        models.write(ModelConfig(id=pid + "-model", provider_id=pid, model_id=MODEL), scope="global", work_root=None)

    ops = build_config_operation_catalog()
    _register_model_operations(ops)
    original, alias = (key + "-model" for key in (ORIGINAL, ALIAS))
    request = LLMRequest(messages=[ChatMessage(role="user", content="ping")])
    # Old session IDs resolve without any migration writes.
    original_client, alias_client = client(original), client(alias)
    assert load_llm_config(model_ref=alias).temperature == .8

    async def catalog():
        return {m["id"]: m for m in (await ops.execute("config.models.list", {})).payload["models"]}

    initial = await catalog()
    assert initial[original]["catalog_provider_id"] == MANAGED_PROVIDER_ID
    assert initial[alias]["catalog_alias_of"] == original and initial[original]["enabled"] is True
    assert all("catalog_provider_id" not in m for m in initial.values() if m["id"] not in (original, alias))
    assert (await ops.execute("config.providers.status", {})).payload["providers"][ORIGINAL]["state"] == "unreachable"
    with pytest.raises(LocalModelUnavailableError):
        await alias_client.complete(request)

    async with service(reply="first port") as (first, first_seen):
        first_url = first.base_url
        assert (await ops.execute("config.providers.status", {})).payload["providers"][ALIAS]["state"] == "ok"
        assert (await original_client.complete(request)).content == "first port"
        assert first_seen == [("/v1/chat/completions", MODEL, True)]
        saved = await ops.execute("config.provider.create", registration(first))
        assert saved.status == "ok", saved.payload
        assert saved.payload["provider"]["id"] == ORIGINAL
        assert saved.payload["models"][0]["id"] == original
        assert saved.payload["models"][0]["temperature"] == .4
        assert set(await catalog()) == set(initial)
    with pytest.raises(LocalModelUnavailableError):
        await original_client.complete(request)

    async with service(reply="fresh port") as (second, second_seen):
        assert second.base_url != first_url
        assert (await alias_client.complete(request)).content == "fresh port"
        events = [event async for event in original_client.stream(request)]
        assert "".join(event.content for event in events if event.kind == "content_delta") == "fresh port"
        assert any(event.kind == "finish" for event in events)
        probe = await ops.execute("config.providers.probe", {"provider_ids": [ALIAS], "force": True})
        assert probe.payload["providers"][ALIAS]["state"] == "ok"
        assert [row[0] for row in second_seen] == ["/v1/chat/completions", "/v1/chat/completions", "/v1/models"]
        # Re-adding even through first-run dedup marks must not fork a provider.
        saved = await ops.execute("config.provider.create", {**registration(second),
            "onboarding_request_id": "5912d7fb-a9c8-40af-b2a1-963c6e8f8f2f"})
        assert saved.payload["models"][0]["id"] == original
        assert set(await catalog()) == set(initial)
        assert load_llm_config(model_ref=alias).temperature == .8

    async with service(ref="other-managed-model") as (other, seen):
        # Same public API model ID from a genuinely different deployment remains distinct.
        new = await ops.execute("config.provider.create", registration(other))
        assert new.status == "ok", new.payload
        record = new.payload["models"][0]["id"]
        assert record not in initial and not (await catalog())[record].get("catalog_alias_of")
        with pytest.raises(LocalModelUnavailableError):
            await alias_client.complete(request)
        assert (await client(record).complete(request)).content == "new engine"
        assert seen == [("/v1/chat/completions", MODEL, True)]

    direct = DirectCallService(data_dir=isolated_config_root / "direct")
    visible = direct.catalog()["models"]
    assert {m["model_record_id"] for m in visible if m.get("catalog_provider_id")} == {original, record}
    update = await ops.execute("config.models.upsert", {"model_record_id": original, "model_id": MODEL,
        "provider_id": ORIGINAL, "display_name": "Same visible name", "temperature": .4, "enabled": False, "scope": "global"})
    assert update.status == "ok", update.payload
    after = await catalog()
    assert after[original]["enabled"] is False and after[alias]["enabled"] is False
    assert models.get_sync(alias).enabled is True, "keep the legacy record unchanged"
    assert {m["model_record_id"] for m in direct.catalog()["models"] if m.get("catalog_provider_id")} == {record}
    assert (await catalog())["manual-lan-model"]["provider_id"] == "manual-lan"
