"""Tests for the model usage ledger, pricing and provider connection status."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from lamtools_core.config.model_store import ModelConfig, ModelStore, normalize_pricing
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_probe import _state_for_status, load_cached_status, probe_provider, source_revision
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore
from lamtools_core.usage.ledger import read_usage, record_model_call


@pytest.fixture()
def usage_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "usage.db"
    monkeypatch.setenv("LAMTOOLS_CORE_USAGE_DB", str(path))
    try:
        yield path
    finally:
        from lamtools_core.usage import native
        if lib := native._library():
            lib.sunday_core_usage_close()


def _write_provider(config_root: Path, provider_id: str, *, name: str, api_key: str = "sk-test", extra: dict | None = None) -> None:
    store = ProviderStore()
    store.write(
        ProviderConfig(
            id=provider_id,
            name=name,
            api_type="openai",
            base_url="https://example.test/v1",
            api_key=api_key,
            extra=extra or {},
        ),
        scope="global",
        work_root=None,
    )


def _write_model(config_root: Path, record_id: str, provider_id: str, provider_name: str, *, pricing: dict | None = None) -> None:
    store = ModelStore()
    store.write(
        ModelConfig(
            id=record_id,
            model_id=f"{record_id}-upstream",
            display_name=record_id,
            provider_id=provider_id,
            provider=provider_name,
            context_window=128000,
            max_output_tokens=8192,
            capability="text",
            pricing=pricing or {},
        ),
        scope="global",
        work_root=None,
    )


def test_normalize_pricing_drops_invalid_values() -> None:
    assert normalize_pricing(None) == {}
    assert normalize_pricing({"input_per_1m": "0.5", "output_per_1m": -1}) == {"input_per_1m": 0.5}
    assert normalize_pricing({"input_per_1m": "abc", "currency": "usd"}) == {"currency": "USD"}
    assert normalize_pricing({"output_per_1m": float("nan")}) == {}


def test_model_pricing_roundtrips_through_jsonc(isolated_config_root: Path) -> None:
    _write_model(
        isolated_config_root, "deepseek-flash", "deepseek", "DeepSeek",
        pricing={"input_per_1m": 0.14, "output_per_1m": 0.28, "currency": "USD"},
    )
    model = ModelStore().get_sync("deepseek-flash", work_root=None)
    assert model is not None
    assert model.pricing["input_per_1m"] == pytest.approx(0.14)
    raw = json.loads(Path(model.source_path).read_text(encoding="utf-8"))
    assert raw["pricing"]["output_per_1m"] == pytest.approx(0.28)


def test_ledger_records_calls_and_aggregates(usage_db: Path) -> None:
    record_model_call(
        model_record_id="model-a", model_id="up-a", provider_id="p1", provider_name="P1",
        input_tokens=1000, output_tokens=500, cached_tokens=200,
    )
    record_model_call(
        model_record_id="model-a", model_id="up-a", provider_id="p1", provider_name="P1",
        input_tokens=2000, output_tokens=1000,
    )
    record_model_call(model_record_id="model-b", model_id="up-b", provider_id="p2", provider_name="P2")

    summary = read_usage(days=30)
    assert summary["totals"] == {
        "calls": 3, "input_tokens": 3000, "output_tokens": 1500,
        "cached_tokens": 200, "tokens": 4500,
    }
    by_model = {item["model_record_id"]: item for item in summary["by_model"]}
    assert by_model["model-a"]["calls"] == 2
    assert by_model["model-a"]["tokens"] == 4500
    assert by_model["model-b"]["calls"] == 1
    assert len(summary["series"]["model-a"]) == 14
    assert summary["tracking_since"]


def test_usage_rpc_applies_pricing_and_budget(isolated_config_root: Path, usage_db: Path) -> None:
    _write_provider(isolated_config_root, "p1", name="P1", extra={"monthly_budget_usd": 10})
    _write_model(
        isolated_config_root, "model-a", "p1", "P1",
        pricing={"input_per_1m": 1.0, "output_per_1m": 2.0},
    )
    record_model_call(
        model_record_id="model-a", model_id="up-a", provider_id="p1", provider_name="P1",
        input_tokens=1_000_000, output_tokens=500_000,
    )
    catalog = build_config_operation_catalog(work_root=None)

    async def run() -> dict:
        result = await catalog.execute("config.models.usage", {"range": "30d"})
        return result.payload

    payload = asyncio.run(run())
    assert payload["totals"]["cost"] == pytest.approx(2.0)
    assert payload["by_model"][0]["priced"] is True
    assert payload["by_model"][0]["cost"] == pytest.approx(2.0)
    provider = payload["by_provider"][0]
    assert provider["budget_usd"] == pytest.approx(10)
    assert provider["month_cost"] == pytest.approx(2.0)
    assert payload["daily"][-1]["tokens"] == 1_500_000


def test_provider_status_uses_cache_and_marks_missing_keys(isolated_config_root: Path) -> None:
    _write_provider(isolated_config_root, "p1", name="P1")
    _write_provider(isolated_config_root, "p2", name="P2", api_key="")
    revisions = {p.id: source_revision(p) for p in ProviderStore().list_sync()}
    cache = isolated_config_root.parent / "cache" / "provider_status.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({
        "providers": {
            "p1": {"state": "ok", "latency_ms": 123, "checked_at": "now", "model_count": 4, "source_revision": revisions["p1"]},
            "p2": {"state": "ok", "latency_ms": 50, "checked_at": "now"},
        }
    }), encoding="utf-8")
    assert load_cached_status()["providers"]["p1"]["state"] == "ok"

    catalog = build_config_operation_catalog(work_root=None)

    async def run() -> dict:
        result = await catalog.execute("config.providers.status", {})
        return result.payload

    payload = asyncio.run(run())
    assert payload["providers"]["p1"] == {
        "state": "ok", "detail": "", "latency_ms": 123, "http_status": 0,
        "model_count": 4, "checked_at": "now",
    }
    # A cached success cannot survive a removed key.
    assert payload["providers"]["p2"]["state"] == "missing_key"


def test_probe_provider_reports_local_states_without_network(isolated_config_root: Path) -> None:
    async def run() -> tuple[dict, dict]:
        missing = await probe_provider(ProviderConfig(id="x", name="X", base_url="https://example.test/v1", api_key=""))
        invalid = await probe_provider(ProviderConfig(id="y", name="Y", base_url="not-a-url", api_key="k"))
        return missing, invalid

    missing, invalid = asyncio.run(run())
    assert missing["state"] == "missing_key"
    assert invalid["state"] == "invalid"


def test_probe_state_mapping() -> None:
    assert _state_for_status(200) == "ok"
    assert _state_for_status(401) == "unauthorized"
    assert _state_for_status(404) == "no_model_list"
    assert _state_for_status(429) == "rate_limited"
    assert _state_for_status(500) == "error"

def test_model_create_keeps_zero_values_and_pricing(isolated_config_root: Path) -> None:
    _write_provider(isolated_config_root, "p1", name="P1")
    catalog = build_config_operation_catalog(work_root=None)

    async def run() -> dict:
        result = await catalog.execute("config.model.create", {
            "provider_id": "p1",
            "model_id": "zero-model",
            "display_name": "Zero Model",
            "temperature": 0,
            "thinking_supported": True,
            "thinking_budget": 0,
            "enabled": False,
            "pricing": {"input_per_1m": 0.2, "output_per_1m": 0.4, "currency": "usd"},
        })
        return result.payload

    asyncio.run(run())
    model = ModelStore().get_sync("p1-zero-model", work_root=None)
    assert model is not None
    assert model.temperature == 0
    assert model.thinking_budget == 0
    assert model.enabled is False
    assert model.pricing["input_per_1m"] == pytest.approx(0.2)
    assert model.pricing["currency"] == "USD"

    from lamtools_core.cli_commands.config import list_llm_model_configs

    listed = list_llm_model_configs()
    assert listed[0]["pricing"]["output_per_1m"] == pytest.approx(0.4)
    assert listed[0]["enabled"] is False



def test_native_writer_preserves_legacy_sqlite_format(usage_db: Path):
    from contextlib import closing
    import sqlite3
    from lamtools_core.usage import native
    if native._library() is None:
        pytest.skip("native usage writer not built")
    with closing(sqlite3.connect(usage_db)) as db:
        from lamtools_core.usage.ledger import _SCHEMA
        db.executescript(_SCHEMA)
    for available in (True, False):
        record_model_call(model_record_id="native-probe", model_id="model", provider_id="p",
                          provider_name="P", session_id="test", input_tokens=7,
                          output_tokens=3, cached_tokens=2, usage_available=available)
    with closing(sqlite3.connect(usage_db)) as db:
        totals = db.execute("SELECT COUNT(*),SUM(input_tokens),SUM(output_tokens),"
                            "SUM(cached_tokens),SUM(usage_available) FROM model_usage").fetchone()
    assert totals == (2, 14, 6, 4, 1)

def _usage_payload() -> dict:
    async def run():
        return (await build_config_operation_catalog(work_root=None).execute(
            "config.models.usage", {"range": "30d"},
        )).payload
    return asyncio.run(run())


def test_usage_does_not_attach_deleted_provider_to_same_name_replacement(isolated_config_root, usage_db):
    _write_provider(isolated_config_root, "new-id", name="Shared", extra={"monthly_budget_usd": 20})
    record_model_call(model_record_id="old-model", provider_id="old-id", provider_name="Shared", input_tokens=123)
    row = _usage_payload()["by_provider"][0]
    assert row["provider_id"] == "old-id"
    assert row["tokens"] == 123
    assert row["budget_usd"] is None


def test_usage_keeps_historical_providers_separate_when_model_record_rebound(isolated_config_root, usage_db):
    _write_provider(isolated_config_root, "a-id", name="Original", extra={"monthly_budget_usd": 10})
    _write_provider(isolated_config_root, "b-id", name="New", extra={"monthly_budget_usd": 20})
    _write_model(isolated_config_root, "same-record", "b-id", "New", pricing={"input_per_1m": 2})
    record_model_call(model_record_id="same-record", provider_id="a-id", provider_name="Original", input_tokens=1_000_000)
    record_model_call(model_record_id="same-record", provider_id="b-id", provider_name="New", input_tokens=2_000_000)
    payload = _usage_payload()
    by_provider = {row["provider_id"]: row for row in payload["by_provider"]}
    assert set(by_provider) == {"a-id", "b-id"}
    assert by_provider["a-id"]["tokens"] == by_provider["a-id"]["month_tokens"] == 1_000_000
    assert by_provider["b-id"]["tokens"] == by_provider["b-id"]["month_tokens"] == 2_000_000
    assert by_provider["a-id"]["unpriced_tokens"] == 1_000_000
    assert by_provider["b-id"]["month_cost"] == pytest.approx(4)
    assert payload["totals"]["cost"] == pytest.approx(4)
    assert payload["totals"]["unpriced_tokens"] == 1_000_000
    assert len(payload["by_model"]) == 1 and payload["by_model"][0]["tokens"] == 3_000_000


def test_usage_legacy_identity_only_resolves_unique_display_name(isolated_config_root, usage_db):
    _write_provider(isolated_config_root, "shared", name="Unrelated", extra={"monthly_budget_usd": 30})
    _write_provider(isolated_config_root, "a-id", name="Shared", extra={"monthly_budget_usd": 10})
    _write_provider(isolated_config_root, "b-id", name="shared", extra={"monthly_budget_usd": 20})
    _write_provider(isolated_config_root, "unique-id", name="Unique", extra={"monthly_budget_usd": 40})
    record_model_call(model_record_id="old-a", provider_name="Shared", input_tokens=100)
    record_model_call(model_record_id="old-b", provider_name="Unique", input_tokens=200)
    record_model_call(model_record_id="real-id", provider_id="shared", provider_name="Unrelated", input_tokens=300)
    rows = _usage_payload()["by_provider"]
    assert len(rows) == 5
    by_id = {row["provider_id"]: row for row in rows}
    assert by_id["a-id"]["tokens"] == by_id["b-id"]["tokens"] == 0
    assert by_id[""]["tokens"] == 100 and by_id[""]["budget_usd"] is None
    assert by_id["unique-id"]["tokens"] == 200 and by_id["unique-id"]["budget_usd"] == 40
    assert by_id["shared"]["tokens"] == 300 and by_id["shared"]["budget_usd"] == 30

def test_usage_provider_rename_and_unique_legacy_name_keep_one_identity(isolated_config_root, usage_db):
    _write_provider(isolated_config_root, "stable-id", name="New name", extra={"monthly_budget_usd": 99})
    _write_model(isolated_config_root, "stable-model", "stable-id", "New name",
                 pricing={"input_per_1m": 1})
    record_model_call(model_record_id="stable-model", provider_id="stable-id", provider_name="Old name", input_tokens=100_000)
    record_model_call(model_record_id="stable-model", provider_id="stable-id", provider_name="New name", input_tokens=200_000)
    record_model_call(model_record_id="stable-model", provider_name="new name", input_tokens=300_000)
    payload = _usage_payload()
    assert len(payload["by_model"]) == len(payload["by_provider"]) == 1
    row = payload["by_provider"][0]
    assert row["provider_id"] == "stable-id" and row["provider_name"] == "New name"
    assert row["calls"] == 3 and row["tokens"] == row["month_tokens"] == 600_000
    assert row["cost"] == row["month_cost"] == pytest.approx(0.6)
    assert row["budget_usd"] == 99

def test_monthly_budget_is_independent_of_selected_usage_range(isolated_config_root, usage_db, monkeypatch):
    from datetime import datetime, timezone
    from lamtools_core.usage import ledger
    class FixedDateTime(datetime):
        current = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        @classmethod
        def now(cls, tz=None):
            return cls.current if tz else cls.current.astimezone().replace(tzinfo=None)
    monkeypatch.setattr(ledger, "datetime", FixedDateTime)
    _write_provider(isolated_config_root, "existing", name="Existing", extra={"monthly_budget_usd": 10})
    _write_provider(isolated_config_root, "unused", name="Unused", extra={"monthly_budget_usd": 30})
    _write_model(isolated_config_root, "existing-model", "existing", "Existing", pricing={"input_per_1m": 1})
    record_model_call(model_record_id="existing-model", provider_id="existing", provider_name="Existing", input_tokens=2_000_000)
    FixedDateTime.current = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
    async def run():
        return (await build_config_operation_catalog(work_root=None).execute(
            "config.models.usage", {"range": "24h"},
        )).payload
    payload = asyncio.run(run())
    assert payload["totals"]["tokens"] == 0
    rows = {row["provider_id"]: row for row in payload["by_provider"]}
    assert rows["existing"]["tokens"] == 0 and rows["existing"]["month_tokens"] == 2_000_000
    assert rows["existing"]["month_cost"] == 2 and rows["existing"]["budget_usd"] == 10
    assert rows["unused"]["month_cost"] == 0 and rows["unused"]["budget_usd"] == 30


@pytest.mark.asyncio
async def test_stream_rebinding_preserves_late_usage_and_cross_year_budget(
    isolated_config_root, usage_db, monkeypatch,
):
    """Exercise the real config router, SSE parser, recorder, DB and usage RPC together."""
    from contextlib import asynccontextmanager
    from datetime import datetime
    import sqlite3
    import httpx
    from lamtools_core.app.http_agent_app import CoreConfigRoutingLLMClient
    from lamtools_core.llm import ChatMessage, LLMRequest
    from lamtools_core.llm.http_client import CoreHttpConnectionPool, CoreHttpLLMClient
    from lamtools_core.usage import ledger, native

    # Preserve the product's local-calendar rule, without changing the machine clock.
    class LocalClock(datetime):
        current = datetime(2026, 12, 29, 12).astimezone()
        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)

    monkeypatch.setattr(ledger, "datetime", LocalClock)
    monkeypatch.setattr(native, "record", lambda *args: False)
    monkeypatch.delenv("LAMTOOLS_LLM_RAW_RECORDING", raising=False)
    ledger._connect().close()
    _write_provider(isolated_config_root, "a-id", name="Shared", extra={"monthly_budget_usd": 10})
    _write_provider(isolated_config_root, "b-id", name="Shared", extra={"monthly_budget_usd": 20})
    _write_model(isolated_config_root, "record", "a-id", "Shared", pricing={"input_per_1m": 1})
    late_usage = asyncio.Event()
    a_text_seen = asyncio.Event()
    routes = []

    class Reply(httpx.AsyncByteStream):
        def __init__(self, provider):
            self.provider = provider

        async def __aiter__(self):
            yield b'data: {"choices":[{"delta":{"content":"ready"},"finish_reason":null}]}\n\n'
            if self.provider == "a-id":
                await asyncio.wait_for(late_usage.wait(), 5)
                yield b'data: {"choices":[],"usage":{"prompt_tokens":1000000,"completion_tokens":7}}\n\n'
            else:
                yield b'data: {"choices":[],"usage":{"prompt_tokens":2000000,"completion_tokens":11}}\n\n'
            yield b'data: [DONE]\n\n'

    @asynccontextmanager
    async def fake_http(self, endpoint):
        async def handler(request):
            assert json.loads(request.content)["stream"] is True
            routes.append(self.config.provider_id)
            return httpx.Response(200, stream=Reply(self.config.provider_id))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False) as client:
            yield client

    monkeypatch.setattr(CoreHttpLLMClient, "_http_client", fake_http)
    request = LLMRequest(messages=[ChatMessage("user", "test")],
                         metadata={"_runtime_session_id": "sunday-realtime:billing-regression"})

    async def collect(router, first=False):
        events = []
        async for event in router.stream(request):
            events.append(event)
            if first and event.kind == "content_delta":
                a_text_seen.set()
        assert events[-1].kind == "done"
        assert [event.content for event in events if event.kind == "content_delta"] == ["ready"]

    async with CoreHttpConnectionPool() as pool:
        router = CoreConfigRoutingLLMClient(default_model_ref="record", thinking_enabled=False, http_pool=pool)
        a = asyncio.create_task(collect(router, first=True))
        try:
            await asyncio.wait_for(a_text_seen.wait(), 5)
            assert not a.done()
            _write_model(isolated_config_root, "record", "b-id", "Shared", pricing={"input_per_1m": 2})
        finally:
            late_usage.set()
            await asyncio.wait_for(a, 5)
        await pool.drain_usage()
        LocalClock.current = datetime(2026, 12, 31, 23, 59, 59).astimezone()
        await asyncio.wait_for(collect(router), 5)
        await pool.drain_usage()

    assert routes == ["a-id", "b-id"]
    # Reopen the real SQLite file, and independently rebuild the config RPC.
    with sqlite3.connect(usage_db) as conn:
        assert conn.execute(
            "SELECT provider_id, day, calls, input_tokens, output_tokens FROM model_usage ORDER BY id"
        ).fetchall() == [
            ("a-id", "2026-12-29", 1, 1000000, 7),
            ("b-id", "2026-12-31", 1, 2000000, 11),
        ]

    async def query(range_):
        result = await build_config_operation_catalog(work_root=None).execute(
            "config.models.usage", {"range": range_},
        )
        return {row["provider_id"]: row for row in result.payload["by_provider"]}

    for range_ in ("24h", "7d", "all"):
        rows = await query(range_)
        assert rows["a-id"]["month_tokens"] == 1000007
        assert rows["b-id"]["month_tokens"] == 2000011
        assert rows["a-id"]["budget_usd"] == 10 and rows["b-id"]["budget_usd"] == 20
        assert rows["b-id"]["month_cost"] == pytest.approx(4)
        assert rows["a-id"]["tokens"] == (0 if range_ == "24h" else 1000007)
    LocalClock.current = datetime(2027, 1, 1, 0, 0, 0).astimezone()
    for range_ in ("24h", "all"):
        rows = await query(range_)
        assert rows["a-id"]["month_tokens"] == rows["b-id"]["month_tokens"] == 0
        assert rows["a-id"]["budget_usd"] == 10 and rows["b-id"]["budget_usd"] == 20
        assert rows["b-id"]["tokens"] == 2000011 and rows["b-id"]["month_cost"] == 0
