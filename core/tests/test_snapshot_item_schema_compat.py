"""Snapshot-item schema compatibility before any Python-only turn can start.

The current schema version is already used by databases created before
item_type was introduced. Rust's optional native hotpath can mask that omission
on desktop; Python-only mobile has to work without it.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lamtools_core.app.core_db import CORE_SCHEMA_VERSION
from lamtools_core.app.http_agent_app import (
    CoreConfigRoutingLLMClient,
    create_core_agent_http_app,
)
from lamtools_core.app.rust_db import RustCoreDb
from lamtools_core.llm import LLMStreamEvent
def _write_jsonc_config(config_root: Path) -> None:
    providers, models = config_root / "providers", config_root / "models"
    providers.mkdir(parents=True, exist_ok=True)
    models.mkdir(parents=True, exist_ok=True)
    (providers / "provider-1.jsonc").write_text(json.dumps({
        "id": "provider-1", "name": "Provider", "api_type": "openai",
        "base_url": "https://example.test/v1", "api_key": "fixture",
    }), encoding="utf-8")
    (models / "model-record.jsonc").write_text(json.dumps({
        "model_id": "model-record", "display_name": "Model Name", "provider": "Provider",
        "provider_id": "provider-1", "context_window": 128000, "max_output_tokens": 4096,
    }), encoding="utf-8")


def _receive_rpc_response(ws, request_id: int):
    while True:
        message = ws.receive_json()
        if message.get("id") == request_id:
            return message


def _initialize_websocket(ws):
    ws.send_json({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "migration-qa"}}})
    assert _receive_rpc_response(ws, 1)["result"]["protocolVersion"] == "core.app_server.v1"
    ws.send_json({"id": 2, "method": "initialized", "params": {}})
    assert _receive_rpc_response(ws, 2)["result"] == {"ok": True}



def _schema(path: Path):
    with sqlite3.connect(path) as db:
        return (
            db.execute("SELECT value FROM core_db_metadata WHERE key='schema_version'").fetchone()[0],
            {r[1]: r[2] for r in db.execute("PRAGMA table_info(core_thread_snapshot_items)")},
            {r[1] for r in db.execute("PRAGMA index_list(core_thread_snapshot_items)")},
        )


def _items(path: Path, thread_id: str):
    # Raw bytes of existing row JSON/seq/timestamps must not be rewritten.
    with sqlite3.connect(path) as db:
        return db.execute(
            "SELECT item_id,seq,item_json,updated_at FROM core_thread_snapshot_items "
            "WHERE thread_id=? ORDER BY seq,item_id", (thread_id,)
        ).fetchall()


def _turn(path: Path, tmp_path: Path, suffix: str):
    app = create_core_agent_http_app(
        model_id="model-record",
        core_db=path,
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
    )
    thread_id = "migration-thread-" + suffix
    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as ws:
            _initialize_websocket(ws)
            ws.send_json({
                "id": 3, "method": "turn/start",
                "params": {
                    "thread_id": thread_id, "client_message_id": thread_id + ":message",
                    "input": [{"type": "text", "text": "hello"}],
                },
            })
            started = _receive_rpc_response(ws, 3)
            assert "error" not in started, started
            assert started["result"]["runtime_start"]["thread_id"] == thread_id
            for request_id in range(10, 110):
                ws.send_json({"id": request_id, "method": "thread/read", "params": {"thread_id": thread_id}})
                reply = _receive_rpc_response(ws, request_id)
                assert "error" not in reply, reply
                status = reply["result"]["snapshot"].get("status")
                if status == "completed" and not app.state.core_agent_runtime_task_registry.is_running(thread_id):
                    break
                assert status not in {"failed", "cancelled"}, reply
                time.sleep(0.05)
            else:
                pytest.fail("Turn did not complete after migration")
    with sqlite3.connect(path) as db:
        types = {r[0] for r in db.execute(
            "SELECT item_type FROM core_thread_snapshot_items WHERE thread_id=?", (thread_id,)
        )}
    assert "agentMessage" in types


@pytest.mark.parametrize("old_shape", ["missing-v3", "missing-v2", "rust-column", "healthy"])
def test_snapshot_item_schema_is_ready_for_first_real_turn(
    tmp_path: Path, monkeypatch, isolated_config_root: Path, old_shape: str
) -> None:
    _write_jsonc_config(isolated_config_root)

    async def stream(self, request):
        yield LLMStreamEvent(kind="content_delta", content="migration reply")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreConfigRoutingLLMClient, "stream", stream)
    # Force Python-only persistence for the release's Android case, even if
    # this test machine happens to have a Rust DB DLL installed.
    monkeypatch.setattr(RustCoreDb, "try_open", classmethod(lambda cls, path: None))
    path = tmp_path / "core.db"
    index = "idx_core_snapshot_items_thread_type_seq"

    # Fresh database plus a real prior turn, not a hand-constructed fake table.
    _turn(path, tmp_path, "before")
    old_rows = _items(path, "migration-thread-before")
    assert old_rows
    assert _schema(path)[0] == str(CORE_SCHEMA_VERSION)

    with sqlite3.connect(path) as db:
        if old_shape != "healthy":
            db.execute(f"DROP INDEX {index}")
        if old_shape.startswith("missing"):
            db.execute("ALTER TABLE core_thread_snapshot_items DROP COLUMN item_type")
        if old_shape == "missing-v2":
            db.execute("UPDATE core_db_metadata SET value='2' WHERE key='schema_version'")
        if old_shape == "rust-column":
            db.execute("ALTER TABLE core_thread_snapshot_items DROP COLUMN item_type")
            db.execute("ALTER TABLE core_thread_snapshot_items ADD COLUMN item_type TEXT")
    before_migration = _schema(path)
    if old_shape.startswith("missing"):
        assert "item_type" not in before_migration[1]

    # Exact UI RPC entry: old schema must be repaired before first send.
    _turn(path, tmp_path, "after")
    after_migration = _schema(path)
    assert after_migration[0] == str(CORE_SCHEMA_VERSION)
    assert "item_type" in after_migration[1]
    assert index in after_migration[2]
    assert _items(path, "migration-thread-before") == old_rows

    # A later launch is idempotent and still allows a normal send.
    _turn(path, tmp_path, "restart")
    assert _schema(path) == after_migration
    assert _items(path, "migration-thread-before") == old_rows
