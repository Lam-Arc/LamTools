from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from lamtools_core.config.model_store import ModelConfig, ModelStore
from lamtools_core.config.operations import build_config_operation_catalog
from lamtools_core.config.provider_store import ProviderConfig, ProviderStore
from lamtools_core.usage import ledger


def test_usage_rpc_uses_one_snapshot_during_concurrent_model_completion(tmp_path, isolated_config_root, monkeypatch):
    """A completed call during aggregation must appear everywhere or on the next refresh."""
    path = tmp_path / "usage.db"
    monkeypatch.setenv("LAMTOOLS_CORE_USAGE_DB", str(path))
    ProviderStore().write(ProviderConfig(id="p", name="P", api_type="openai",
        base_url="https://example.test/v1", api_key="test", extra={"monthly_budget_usd": 10}),
        scope="global", work_root=None)
    ModelStore().write(ModelConfig(id="m", model_id="up", display_name="Model",
        provider_id="p", provider="P", context_window=128000, max_output_tokens=4096,
        pricing={"input_per_1m": 1.0}), scope="global", work_root=None)
    # Seed with the same standalone ledger format used by both native and
    # Python writers. No real model call or user usage database is involved.
    connect = ledger._connect
    now = datetime(2026, 12, 29, 12).astimezone()

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    monkeypatch.setattr(ledger, "datetime", FrozenDateTime)

    def insert(tokens):
        with closing(sqlite3.connect(path, timeout=2)) as writer, writer:
            writer.execute(
                "INSERT INTO model_usage (ts, day, model_record_id, model_id, provider_id, provider_name, input_tokens) "
                "VALUES (?, ?, 'm', 'up', 'p', 'P', ?)",
                (now.isoformat(timespec="seconds"), now.date().isoformat(), tokens),
            )

    connect().close()
    insert(1_000_000)
    injected = []
    errors = []

    def traced_connect(*args, **kwargs):
        reader = connect(*args, **kwargs)

        def after_totals(sql):
            if injected or errors or "GROUP BY model_record_id, provider_id, provider_name" not in sql:
                return
            try:
                insert(2_000_000)
                injected.append(True)
            except Exception as exc:
                errors.append(exc)

        reader.set_trace_callback(after_totals)
        return reader

    monkeypatch.setattr(ledger, "_connect", traced_connect)
    catalog = build_config_operation_catalog(work_root=None)

    async def refresh():
        result = await catalog.execute("config.models.usage", {"range": "all"})
        assert result.status == "ok"
        return result.payload

    first = asyncio.run(refresh())
    assert injected == [True] and not errors
    assert first["totals"]["tokens"] == 1_000_000
    assert first["totals"]["cost"] == pytest.approx(1)
    assert first["by_provider"][0]["month_tokens"] == 1_000_000
    assert first["by_provider"][0]["month_cost"] == pytest.approx(1)
    assert sum(first["series"]["m"]) == 1_000_000

    second = asyncio.run(refresh())
    assert second["totals"]["tokens"] == 3_000_000
    assert second["totals"]["cost"] == pytest.approx(3)
    assert second["by_provider"][0]["month_tokens"] == 3_000_000
    assert second["by_provider"][0]["month_cost"] == pytest.approx(3)
    assert sum(second["series"]["m"]) == 3_000_000
