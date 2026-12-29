"""Disconnect during the sync reader's real SQLite query."""
import asyncio
import threading
import weakref

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.app import http_agent_app
from lamtools_core.app.sync_store import CoreSyncJournal
from lamtools_core.runtime import power
from test_core_http_agent_app import (
    _write_jsonc_config, _initialize_websocket, _receive_rpc_response,
)


def test_disconnect_drains_live_sync_reader_db_cleanup(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    # Exercise the SQLAlchemy fallback even on hosts with a Rust DB DLL.
    monkeypatch.setattr(CoreSyncJournal, "_active_rust_db", lambda self, db=None: None)
    monkeypatch.setattr(http_agent_app, "warm_command_shell", lambda: None)
    monkeypatch.setattr(power, "apply_keep_awake", lambda: None)
    # Keep the actual SQL query/checked-out connection, then simulate a slow
    # driver cleanup at the exact point where a client can disconnect.
    entered = threading.Event()
    returned = threading.Event()
    target_session = None
    original_execute = AsyncSession.execute
    original_close = AsyncSession.close

    async def slow_execute(self, *args, **kwargs):
        nonlocal target_session
        result = await original_execute(self, *args, **kwargs)
        task = asyncio.current_task()
        if target_session is None and task is not None and task.get_coro().__qualname__ == "CoreLiveConnection._hub_reader":
            assert self.in_transaction(), "the sync read must hold an actual database connection"
            target_session = weakref.ref(self)
            entered.set()
            await asyncio.Future()
        return result

    async def slow_close(self):
        if target_session is not None and self is target_session():
            await asyncio.sleep(0.15)
            await original_close(self)
            returned.set()
        else:
            await original_close(self)

    monkeypatch.setattr(AsyncSession, "execute", slow_execute)
    monkeypatch.setattr(AsyncSession, "close", slow_close)
    app = create_core_agent_http_app(
        model_id="model-record", core_db=tmp_path / "core.db",
        data_dir=tmp_path / "data", work_root=tmp_path / "workspace",
    )
    with TestClient(app) as client:
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({"id": 3, "method": "thread/start", "params": {"thread_id": "disconnect-thread", "title": "QA"}})
            assert "result" in _receive_rpc_response(websocket, 3)
            assert entered.wait(5), "real sync reader did not enter its SQLite read"
        assert returned.is_set(), "disconnect returned before the checked-out DB session finished cleanup"
        # The same server remains usable and the committed session survives.
        assert client.get("/api/core/sessions/disconnect-thread").status_code == 200
        with client.websocket_connect("/api/core/app-server") as websocket:
            _initialize_websocket(websocket)
            websocket.send_json({"id": 4, "method": "thread/resume", "params": {"thread_id": "disconnect-thread"}})
            assert _receive_rpc_response(websocket, 4)["result"]["thread"]["id"] == "disconnect-thread"
