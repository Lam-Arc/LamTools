"""Acceptance of the protagonist's existing shell, against a real isolated Core.

The model is deterministic; the shell process, HTTP service, persistence, and
conversation loop are not mocked. No real credentials or data are used.
"""
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time

import pytest
import requests
import uvicorn
from websockets.sync.client import connect

from lamtools_core.app.http_agent_app import create_core_agent_http_app
from lamtools_core.cli import CoreHttpLLMClient
from lamtools_core.llm import LLMStreamEvent, LLMToolCall
def _write_jsonc_config(root):
    for folder, name, data in (
        ("providers", "provider-1", {"id":"provider-1","name":"Fixture","api_type":"openai",
           "base_url":"http://127.0.0.1:1/v1","api_key":"fixture-only"}),
        ("models", "model-record", {"model_id":"model-record","display_name":"Fixture \u4e2d\u6587\u6a21\u578b",
           "provider":"Fixture","provider_id":"provider-1","context_window":128000,"max_output_tokens":4096}),
    ):
        path = root / folder / (name + ".jsonc")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows host Shell acceptance")
def test_protagonist_shell_uses_own_configured_core(tmp_path, monkeypatch, isolated_config_root):
    _write_jsonc_config(isolated_config_root)
    monkeypatch.setenv("LAMTOOLS_COMMAND_SHELL", "powershell")
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path / "projects"))
    monkeypatch.delenv("SUNDAY_API_MANIFEST", raising=False)
    (tmp_path / "projects").mkdir()
    # This script runs in the ordinary Agent shell child. The parent does not
    # inject its API key, base URL, manifest path or authorization arguments.
    script = tmp_path / "entry_check.py"
    script.write_text(r"""
import json, os, pathlib, urllib.request
manifest = json.loads(pathlib.Path(os.environ["SUNDAY_API_MANIFEST"]).read_text())
key = pathlib.Path(manifest["key_file"]).read_text().strip()
base = manifest["capability_base_url"]
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
def call(op, body):
    req = urllib.request.Request(base + "/operations/" + op,
          data=json.dumps(body).encode(), headers={"Authorization":"Bearer "+key, "Content-Type":"application/json"})
    with opener.open(req, timeout=10) as resp:
        return json.load(resp)
call("config.preferences.get", {"namespace":"core.assistantDisplay"})
result = call("config.preferences.update", {"namespace":"core.assistantDisplay","value":{"name":"Fixture Sunday"}})
assert result["value"]["name"] == "Fixture Sunday"
assert call("config.preferences.update", {"namespace":"core.language","value":{"locale":"en"}})["value"]["locale"] == "en"
for namespace, patch in {
    "core.sendBehavior": {"mode":"queue"},
    "core.keepAwake": {"display_while_working":False},
    "core.memoryResume": {"enabled":True,"threshold_gb":8},
    "core.realtime": {"subtitle_backdrop":False},
}.items():
    result = call("config.preferences.update", {"namespace":namespace,"value":patch})
    assert all(result["value"].get(k) == v for k,v in patch.items())
assert call("config.models.list", {})
project = call("project.create", {"name":"Entry QA","work_root":str(pathlib.Path(__file__).parent/"projects"/"entry")})
assert project["project"]["name"] == "Entry QA"
session = project["session"]["id"]
receipt = call("conversation.submit", {"thread_id":session,"text":"fixture worker task","client_message_id":"entry-worker"})
assert receipt["turn_id"]
print("ENTRY_SHELL_OK")
""", encoding="utf-8")
    command = f"& '{sys.executable}' '{script}'"
    calls = []
    worker_seen = threading.Event()

    async def scripted_stream(self, request):
        calls.append(request)
        messages = str(request.messages)
        if "fixture worker task" in messages and "fixture protagonist task" not in messages:
            worker_seen.set()
            yield LLMStreamEvent(kind="content_delta", content="fixture worker done")
        elif "ENTRY_SHELL_OK" in messages:
            yield LLMStreamEvent(kind="content_delta", content="fixture protagonist done")
        elif len([r for r in calls if "fixture protagonist task" in str(r.messages)]) == 1:
            call = LLMToolCall(id="entry-shell", name="run_command", arguments={"command": command})
            yield LLMStreamEvent(kind="done", tool_calls=[call])
            return
        else:
            yield LLMStreamEvent(kind="content_delta", content="fixture shell result missing")
        yield LLMStreamEvent(kind="done")

    monkeypatch.setattr(CoreHttpLLMClient, "stream", scripted_stream)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    monkeypatch.setenv("SUNDAY_CORE_PORT", str(sock.getsockname()[1]))
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
           data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
    thread.start()
    http = requests.Session()
    http.trust_env = False
    try:
        deadline = time.monotonic()+25
        while not server.started and thread.is_alive() and time.monotonic()<deadline:
            time.sleep(.025)
        assert server.started
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def operation(name, body):
            r=http.post(url+"/api/sunday/v1/operations/"+name, headers=auth, json=body, timeout=10)
            assert r.status_code == 200, r.text
            return r.json()
        # PowerShell 5.1 must decode the HTTP JSON as UTF-8 and the real
        # command wrapper must emit UTF-8. Both are independently necessary.
        import subprocess
        from lamtools_core.tool.command_runner import _powershell_argv
        manifest = Path(os.environ["SUNDAY_API_MANIFEST"])
        assert manifest.exists()
        script = (
            f"$m = Get-Content -LiteralPath '{manifest}' -Raw | ConvertFrom-Json; "
            '$h = @{ Authorization = "Bearer " + (Get-Content -LiteralPath $m.key_file -Raw).Trim() }; '
            '(Invoke-RestMethod ($m.capability_base_url + "/operations/config.models.list") '
            '-Headers $h -Method Post -ContentType "application/json" -Body "{}").models[0].display_name'
        )
        result = subprocess.run(_powershell_argv(script), capture_output=True, timeout=15)
        assert result.returncode == 0
        assert result.stdout.decode("utf-8").strip() == "Fixture \u4e2d\u6587\u6a21\u578b"
        home = operation("conversation.protagonist", {})["thread_id"]
        with connect(url.replace("http:", "ws:")+"/api/core/app-server", open_timeout=10) as ws:
            seen_namespaces = set()
            approved = False
            def send(serial, method, params):
                ws.send(json.dumps({"id":serial,"method":method,"params":params}))
            def receive():
                return json.loads(ws.recv(timeout=10))
            def rpc(serial, method, params):
                send(serial, method, params)
                while True:
                    message = receive()
                    if message.get("id") == serial:
                        assert "error" not in message, message
                        return message["result"]
            rpc(1,"initialize",{"clientInfo":{"name":"entry-acceptance"}})
            rpc(2,"initialized",{})
            rpc(3,"thread/resume",{"thread_id":home})
            send(4,"turn/start",{"thread_id":home,"client_message_id":"entry-home",
                    "active_mode":"work","input":[{"type":"text","text":"fixture protagonist task"}]})
            deadline = time.monotonic()+45
            while time.monotonic()<deadline:
                try:
                    event = receive()
                except TimeoutError:
                    continue
                params = event.get("params",{})
                if event.get("method") == "settings/changed":
                    seen_namespaces.add(params.get("namespace"))
                if event.get("method") == "core/runItem":
                    payload = params.get("payload",{}).get("payload",{})
                    # The tested command references a temp file outside the
                    # protagonist workspace. Approve through the existing UI
                    # RPC, not by weakening default permission rules.
                    if payload.get("type") == "serverRequest" and payload.get("tool_call_id") == "entry-shell" and not approved:
                        send(5,"approval/respond",{"thread_id":home,"request_id":payload["request_id"],"decision":"approve"})
                        approved = True
                if event.get("id") in (4,5):
                    assert "error" not in event, event
                if (any("ENTRY_SHELL_OK" in str(r.messages) for r in calls) and worker_seen.is_set()
                   and seen_namespaces >= {"core.assistantDisplay","core.language","core.sendBehavior","core.keepAwake","core.memoryResume","core.realtime"}):
                    break
            else:
                results = [str(m.content)[-1500:] for r in calls for m in r.messages if m.role == "tool"]
                pytest.fail(f"shell result, worker or WS update missing; approval={approved}, namespaces={seen_namespaces}, model requests={len(calls)}, tool outputs={results[-2:]}")
        assert operation("config.preferences.get", {"namespace":"core.assistantDisplay"})["value"]["name"] == "Fixture Sunday"
        assert operation("config.preferences.get", {"namespace":"core.language"})["value"]["locale"] == "en"
        project = next(p for p in operation("project.list", {})["projects"] if p["name"] == "Entry QA")
        sessions = operation("project.sessions.list", {"project_id":project["id"]})["sessions"]
        assert len(sessions) == 1
        worker = sessions[0]["id"]
        deadline = time.monotonic()+10
        while time.monotonic()<deadline:
            if all(not operation("conversation.status", {"thread_id":thread_id}).get("active_turn_id") for thread_id in (home,worker)):
                break
            time.sleep(.05)
        else:
            pytest.fail("Protagonist and delegated project must both finish")
        rows = http.get(url+"/api/core/sessions",timeout=10).json()
        statuses = {row["id"]:row["status"] for row in rows}
        assert statuses[home] == "completed" and statuses[worker] == "completed"
        assert all(name in str(calls[0].messages) for name in ("sunday-configuration","sunday-projects","sunday-models","sunday-network","sunday-stt","sunday-tts"))
        tool_names = {tool.get("function", {}).get("name") for tool in calls[0].tools if isinstance(tool, dict)}
        assert {"run_command", "library", "library_files", "library_files_move", "library_note_save",
                "goal", "arrange", "plugin_list", "plugin_deps", "plugin_install",
                "plugin_config", "plugin_config_save"} <= tool_names
        prompt = str(calls[0].messages)
        for summary in ("Paired-device transfers and advanced Library management",
                        "Advanced automation administration for editing",
                        "Advanced plugin lifecycle administration",
                        "Advanced Study UI/state operations for navigation"):
            assert summary in prompt, summary
        # The independent public API still advertises the full set, including
        # ordinary operations available as the native tools above.
        advertised = http.get(url+"/api/sunday/v1/capabilities", headers=auth, timeout=10).json()
        names = {row["name"] for row in advertised["operations"]}
        assert {"goal.create", "arrange.create", "plugin.list", "libraryfs.search",
                "libraryfs.collection.list", "libraryfs.notes.read"} <= names
        assert worker_seen.is_set()
        assert operation("conversation.protagonist", {})["thread_id"] == home
    finally:
        http.close()
        server.should_exit = True
        thread.join(timeout=20)
        sock.close()
    assert not thread.is_alive()

def test_fresh_profile_does_not_automatically_configure_provider(tmp_path, monkeypatch, isolated_config_root):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path/"projects"))
    (tmp_path/"projects").mkdir()
    upstream_calls = []
    async def unexpected_stream(self, request):
        upstream_calls.append(request)
        yield LLMStreamEvent(kind="done")
    monkeypatch.setattr(CoreHttpLLMClient, "stream", unexpected_stream)
    app = create_core_agent_http_app(core_db=tmp_path/"core.db",
               data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        result = client.get("/v1/models", headers=auth)
        assert result.status_code == 200
        assert result.json()["data"] == []
        assert client.post("/api/core/quick/ask",json={"text":"hello"}).status_code == 422
        assert not upstream_calls

def test_isolated_desktop_status_is_not_ready_or_enabled_by_assumption(tmp_path, monkeypatch, isolated_config_root):
    """Actual DesktopModels/Reader/Dictation status, not stubbed readiness."""
    from fastapi.testclient import TestClient
    _write_jsonc_config(isolated_config_root)
    monkeypatch.setenv("LAMTOOLS_MEMORY_DREAMING", "0")
    monkeypatch.setenv("LAMTOOLS_PROJECTS_ROOT", str(tmp_path/"projects"))
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_TOKEN", "isolated-test-only")
    monkeypatch.delenv("SUNDAY_LOCAL_MODELS_DIR", raising=False)
    (tmp_path/"projects").mkdir()
    # Easy Net is mandatory when its controller is built. Make the fresh
    # fixture explicitly offline so no system proxy or accelerator is started.
    state = tmp_path / "data" / "plugins" / "easynet" / "data"
    state.mkdir(parents=True)
    (state / "state.json").write_text(json.dumps({
        "revision": 0, "local_enabled": False,
        "settings": {"mode": "local", "_easynet_local_enabled": False},
        "transactions": [], "downloads": [],
    }), encoding="utf-8")
    app = create_core_agent_http_app(model_id="model-record", core_db=tmp_path/"core.db",
               data_dir=tmp_path/"data", work_root=tmp_path/"workspace")
    with TestClient(app) as client:
        auth = {"Authorization": "Bearer " + app.state.sunday_api_key.read()}
        def query(name, expected=200):
            result = client.post("/api/sunday/v1/operations/"+name,headers=auth,json={})
            assert result.status_code == expected, (name, result.status_code)
            return result.json()
        assert len(query("config.models.list")["models"]) == 1
        assert query("models.library_status")["library"] == []
        assert query("stt.status")["ready"] == []
        assert query("tts.status")["ready"] is False
        # Missing generated assets are a genuine unavailable operation. With
        # a real built controller, the same fixture must remain direct/offline.
        result = client.post("/api/sunday/v1/operations/easynet.status", headers=auth, json={})
        assert result.status_code in (200, 404)
        if result.status_code == 200:
            status = result.json()
            assert status["routes"]["proxy"] is False
            assert status["routes"]["automatic"] == "direct"
            assert status["routes"]["accelerator_endpoint"] == 0
