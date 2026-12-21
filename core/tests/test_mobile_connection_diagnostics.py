import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.app.api_access import CoreApiAccessMiddleware, CoreApiAccessPolicy
from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.app.mobile_connection_diagnostics import create_mobile_diagnostics_router


def test_mobile_connection_diagnostics_persist_across_restart_and_deduplicate(tmp_path):
    def client():
        app = FastAPI()
        app.add_middleware(CoreApiAccessMiddleware, policy=CoreApiAccessPolicy())
        app.include_router(create_mobile_diagnostics_router(tmp_path), prefix="/api/core")
        return TestClient(app, client=("127.0.0.1", 9000))

    def entry(number):
        return {"id": number, "at": "2026-11-28T18:01:00.000Z", "event": "socket_closed", "close_code": 1006}

    path = "/api/core/diagnostics/mobile-connection"
    stream = "0" * 32
    assert client().post(path, json={"stream": stream, "entries": [entry(1), entry(2)]}).json() == {"cursor": 2}
    assert client().post(path, json={"stream": stream, "entries": [entry(2), entry(3)]}).json() == {"cursor": 3}
    assert client().post(path, json={"stream": stream, "entries": []}).json() == {"cursor": 3}
    stored = json.loads((tmp_path / "mobile-connection-diagnostics" / f"{stream}.json").read_text())
    assert stored["entries"] == [entry(1), entry(2), entry(3)]

    invalid = {"stream": stream, "entries": [{**entry(4), "close_reason": "private"}]}
    assert client().post(path, json=invalid).status_code == 422
    assert client().post(path, json={"stream": "../secret", "entries": []}).status_code == 422
    assert client().post(path, content=b" " * 20_000).status_code == 413
    assert client().post(path, json={"stream": "1" * 32, "entries": []}).json() == {"cursor": 0}


def test_mobile_connection_diagnostics_inherits_core_network_access_policy(tmp_path):
    app = create_core_agent_http_app(
        core_db=tmp_path / "core.db",
        data_dir=tmp_path / "core-data",
        work_root=tmp_path / "workspace",
        access_policy=CoreApiAccessPolicy(),
    )
    path = "/api/core/diagnostics/mobile-connection"
    payload = {"stream": "0" * 32, "entries": []}
    assert TestClient(app, client=("192.0.2.1", 9000)).post(path, json=payload).status_code == 403
    assert TestClient(app, client=("127.0.0.1", 9000)).post(path, json=payload).json() == {"cursor": 0}

    payload["entries"] = [{"id": 1, "at": 1796032800000, "event": "state", "state": "connected", "route": "direct"}]
    assert TestClient(app, client=("127.0.0.1", 9000)).post(path, json=payload).json() == {"cursor": 1}
    saved = json.loads((tmp_path / "core-data" / "mobile-connection-diagnostics" / ("0" * 32 + ".json")).read_text())
    assert saved["entries"][0]["at"].endswith(".000Z")
    assert saved["entries"][0]["route"] == "direct"
