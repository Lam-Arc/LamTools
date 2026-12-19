import asyncio
from types import SimpleNamespace

import pytest

from lamtools_core.local_models.realtime import Realtime
from lamtools_core.local_models.realtime_agent import RealtimeMainAgent
from lamtools_core.llm import LLMStreamEvent, LLMToolCall
from lamtools_core.runtime import RuntimeTaskRegistry

from lamtools_core.local_models import binding

ID = "f" * 32

@pytest.fixture
def make(monkeypatch):
    endpoint = binding.LiveEndpoint("strata", "vision", "http://127.0.0.1:53219/v1",
                                   "sunday-tide-compact", "test-token", lambda: True)
    monkeypatch.setattr(binding, "_live", endpoint)
    return SimpleNamespace(endpoint=endpoint, active={"tide": True, "capability": "multimodal"})

async def until(predicate):
    for _ in range(160):
        if predicate():
            return
        await asyncio.sleep(.005)
    pytest.fail("main Agent did not reach the expected step")


def node(seq, text, *, ending=False):
    return dict(seq=seq, text=text, speaking=not ending, speechNode=dict(
        turn=seq//10, offset=seq+1, reason="turn_end" if ending else "aligned_pause",
        **({} if ending else {"audio_ms": 320*(seq+1)}),
    ))


@pytest.mark.asyncio
@pytest.mark.parametrize("first_finishes", [False, True])
async def test_next_main_agent_request_takes_all_guidance_without_interrupting_current_output(make, first_finishes):
    calls, captions = [], []
    first_in_flight, release_first = asyncio.Event(), asyncio.Event()
    steering = RuntimeTaskRegistry()

    class Caller:
        async def complete(self, request):
            pytest.fail("unexpected non-streaming fallback")
        async def stream(self, request):
            calls.append([(msg.role, msg.content) for msg in request.messages])
            if len(calls) == 1:
                first_in_flight.set()
                await release_first.wait()
                if not first_finishes:
                    yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                        LLMToolCall(id="tool-1", name="realtime_screen", arguments={})
                    ])
                    return
                yield LLMStreamEvent(kind="content_delta", content="A reply")
            else:
                yield LLMStreamEvent(kind="content_delta", content="BC reply")
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    service = Realtime(make, subtitle=captions.append, main_agent_factory=lambda service, session:
                       RealtimeMainAgent(service, session, steering, client=Caller()))
    send = lambda cmd, **kw: service.dispatch(dict(action=cmd, id=ID, **kw))
    try:
        await send("start")
        assert (await send("input", **node(0, "confirmed A")))["speechReceipt"] == {"turn": 0, "offset": 1}
        await asyncio.wait_for(first_in_flight.wait(), 1)
        assert (await send("input", **node(1, "confirmed B")))["speechReceipt"] == {"turn": 0, "offset": 2}
        assert (await send("input", **node(2, "confirmed C", ending=True)))["speechReceipt"] == {"turn": 0, "offset": 3}
        assert "speechReceipt" not in await send("input", **node(2, "same IPC retry", ending=True))
        assert "speechReceipt" not in await send("status")
        assert len(calls) == 1 and captions == []
        release_first.set()
        await until(lambda: len(captions) == (2 if first_finishes else 1))
        assert len(calls) == 2
        incoming = [body for role, body in calls[1] if role == "user" and isinstance(body, str)]
        assert incoming[-2:] == ["confirmed B", "confirmed C"]
        assert incoming.count("confirmed B") == incoming.count("confirmed C") == 1
        assert captions[-1] == "BC reply"
        if first_finishes:
            assert captions[0] == "A reply"
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_saved_realtime_constraints_warm_and_run_with_new_history_for_each_session(make, isolated_config_root):
    from lamtools_core.config.realtime_preferences import REALTIME_NAMESPACE, realtime_constraints, validated_constraints
    from lamtools_core.config.settings_store import set_setting

    first_rules = "使用简洁句子。\n用用户当前的语言。"
    second_rules = "只说必要信息。"
    assert validated_constraints(first_rules) == first_rules
    assert validated_constraints("\0") is None and validated_constraints("字" * 2001) is None
    actual = []
    registry = RuntimeTaskRegistry()

    class Caller:
        async def complete(self, request):
            actual.append(("warm", request))

        async def stream(self, request):
            actual.append(("turn", request))
            yield LLMStreamEvent(kind="content_delta", content="收到")
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    service = Realtime(make, subtitle=lambda _text: None,
                       main_agent_factory=lambda service, session: RealtimeMainAgent(
                           service, session, registry, client=Caller(), constraints=realtime_constraints))
    try:
        for i, (saved, speech, id_) in enumerate(((first_rules, "first content", "a" * 32),
                                                   (second_rules, "second content", "b" * 32))):
            set_setting(REALTIME_NAMESPACE, {"constraints": saved})
            await service.dispatch(dict(action="start", id=id_, warm=True))
            await until(lambda: len(actual) == 2 * i + 1)
            await service.dispatch(dict(action="input", id=id_, **node(0, speech, ending=True)))
            await until(lambda: len(actual) == 2 * i + 2)
            warm, turn = actual[-2][1], actual[-1][1]
            assert warm.messages[0].content == turn.messages[0].content
            assert turn.messages[0].content.endswith(saved)
            assert "authorization checks above" in turn.messages[0].content
            assert [msg.content for msg in turn.messages if msg.role == "user"] == [speech]
            await service.dispatch(dict(action="stop", id=id_))
    finally:
        await service.close()

@pytest.mark.asyncio
async def test_settings_save_changes_next_tool_continuation_in_same_realtime_turn(make, isolated_config_root):
    from lamtools_core.config.operations import build_config_operation_catalog
    from lamtools_core.config.realtime_preferences import REALTIME_NAMESPACE, realtime_constraints

    catalog = build_config_operation_catalog()

    async def save(text):
        result = await catalog.execute("settings.update", {"namespace": REALTIME_NAMESPACE, "value": {"constraints": text}})
        assert result.status == "ok"

    await save("Original synthetic rules.")
    requests, captions = [], []
    first_started, release_first = asyncio.Event(), asyncio.Event()
    registry = RuntimeTaskRegistry()

    class Caller:
        async def stream(self, request):
            requests.append(request)
            if len(requests) == 1:
                first_started.set()
                await release_first.wait()
                yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                    LLMToolCall(id="screen-observation", name="realtime_screen", arguments={})
                ])
                return
            yield LLMStreamEvent(kind="content_delta", content="Test caption")
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    service = Realtime(make, subtitle=captions.append, main_agent_factory=lambda service, session:
                       RealtimeMainAgent(service, session, registry, client=Caller(), constraints=realtime_constraints))
    try:
        await service.dispatch(dict(action="start", id=ID))
        live_session = service.session
        await service.dispatch(dict(action="input", id=ID, **node(0, "Earlier synthetic user message", ending=True)))
        await asyncio.wait_for(first_started.wait(), 1)
        await save("Updated synthetic rules.")
        assert len(requests) == 1
        assert requests[0].messages[0].content.endswith("Original synthetic rules.")
        release_first.set()
        await until(lambda: len(captions) == 1)
        assert service.session is live_session
        assert len(requests) == 2
        next_messages = requests[1].messages
        assert next_messages[0].content.endswith("Updated synthetic rules.")
        assert "Original synthetic rules." not in next_messages[0].content
        assert any(msg.role == "tool" for msg in next_messages)
        assert any(msg.role == "user" and msg.content == "Earlier synthetic user message" for msg in next_messages)

        await save("")
        await service.dispatch(dict(action="input", id=ID, **node(10, "Another synthetic user message", ending=True)))
        await until(lambda: len(captions) == 2)
        assert service.session is live_session
        assert requests[2].messages[0].content == requests[0].messages[0].content.split("\n\nStanding user instructions", 1)[0]
        assert [m.content for m in requests[2].messages if m.role == "user"] == ["Earlier synthetic user message", "Another synthetic user message"]
    finally:
        await service.close()


def test_realtime_http_routes_confirmed_name_through_main_agent_tool(make):
    import time
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from lamtools_core.local_models.realtime import create_realtime_router

    requests, actions, captions = [], [], []
    class Caller:
        async def stream(self, request):
            requests.append(request)
            if len(requests)==1:
                assert any(tool["function"]["name"]=="realtime_desktop" for tool in request.tools)
                yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                    LLMToolCall(id="app-1", name="realtime_desktop", arguments={
                        "action":"launch_app", "evidence":"请启动系统的计算器应用",
                    }),
                ])
            else:
                assert any(msg.role=="tool" and "已打开「计算器」" in str(msg.content) for msg in request.messages)
                yield LLMStreamEvent(kind="content_delta", content="已打开计算器。")
                yield LLMStreamEvent(kind="done", finish_reason="stop")

    class Desktop:
        def __init__(self, monitor):
            assert monitor==(0,0,1920,1080)
        async def open(self, goal):
            actions.append(("start", goal))
        async def launch_app_verified(self, name, live):
            assert live()
            actions.append(("app", name))
            return "verified", "已打开「计算器」。"
        def release(self):
            actions.append(("release", None))

    steering = RuntimeTaskRegistry()
    service = Realtime(make, subtitle=captions.append, desktop_factory=Desktop,
                       main_agent_factory=lambda service, session:
                       RealtimeMainAgent(service, session, steering, client=Caller()))
    app = FastAPI()
    app.include_router(create_realtime_router(service), prefix="/api/core")
    with TestClient(app, client=("127.0.0.1", 60001)) as client:
        def req(action, **kw):
            return client.post("/api/core/realtime", headers={"Origin":"http://tauri.localhost"},
                               json=dict(action=action,id=ID,**kw))
        assert req("start", source="opencode-go", monitor=[0,0,1920,1080]).status_code==409
        assert req("start", monitor=[0,0,1920,1080]).status_code==200
        assert req("input", **node(0, "请启动系统的计算器应用")).status_code==200
        until = time.monotonic()+2
        while not captions and time.monotonic()<until:
            time.sleep(.005)
        assert captions == ["已打开计算器。"]
        assert actions == [("start","请启动系统的计算器应用"), ("app","计算器"), ("release",None)]
        assert req("stop").json()["state"] == "stopped"


def test_selected_normal_model_reaches_standard_opencode_transport_without_legacy_mode(tmp_path, monkeypatch):
    import json
    import time
    import httpx
    from fastapi.testclient import TestClient
    from lamtools_core.app.http_agent_app import create_core_agent_http_app

    monkeypatch.setenv("LAMTOOLS_HOME", str(tmp_path / ".lam"))
    monkeypatch.setenv("LAMTOOLS_CORE_CONFIG_ROOT", str(tmp_path / ".lam" / "core"))
    monkeypatch.setenv("SUNDAY_LOCAL_MODELS_TOKEN", "test-local-model-token")
    config = tmp_path / ".lam" / "core" / "config"
    for folder in ("models", "providers"):
        (config / folder).mkdir(parents=True, exist_ok=True)
    provider_path = config / "providers" / "opencode-go.jsonc"
    provider = {"id":"opencode-go","name":"OpenCode Go","api_key":"safe-fake-key",
                "base_url":"https://opencode.ai/inference/go/v1","api_type":"openai"}
    provider_path.write_text(json.dumps(provider), encoding="utf8")
    model = {"id":"vision-normal-selection","model_id":"deepseek-v4.1-flash","display_name":"Ordinary Vision",
             "provider":"OpenCode Go","provider_id":"opencode-go","capability":"multimodal","enabled":True}
    model_path = config / "models" / "vision-normal-selection.jsonc"
    model_path.write_text(json.dumps(model), encoding="utf8")
    disabled = dict(model, id="disabled-selection", enabled=False)
    (config / "models" / "disabled-selection.jsonc").write_text(json.dumps(disabled), encoding="utf8")
    sent = []
    original = httpx.AsyncClient
    def transport(request):
        body = json.loads(request.content)
        sent.append((request.url, request.headers.get("authorization"), request.headers.get("x-opencode-session"), body))
        if not body.get("stream"):
            return httpx.Response(200,json={"choices":[{"message":{"content":"WAIT"},"finish_reason":"stop"}]})
        return httpx.Response(200, headers={"content-type":"text/event-stream"},
                              content=b'data: {"choices":[{"delta":{"content":"WAIT"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs:original(**kwargs, transport=httpx.MockTransport(transport)))

    app = create_core_agent_http_app(core_db=tmp_path / "test.db", data_dir=tmp_path / "data",
                                    work_root=tmp_path / "project")
    with TestClient(app, client=("127.0.0.1", 50001)) as client:
        mon = [0,0,1920,1080]
        def call(action, **payload):
            return client.post("/api/core/realtime", headers={"origin":"http://tauri.localhost"},
                               json=dict(action=action,id=ID,**payload))
        assert call("model_options", modelRecords=["vision-normal-selection", "disabled-selection", "bad", "vision-normal-selection"]).json() == {
            "models": [{"id": "vision-normal-selection", "label": "Ordinary Vision", "external": True}],
        }
        assert call("model_options", modelRecords=["invalid "] ).status_code == 400
        assert call("model_options", modelRecords=["x"] * 101).status_code == 400
        assert sent == []  # discovery is read-only, without contacting the provider
        assert call("start", source="opencode-go",monitor=mon).status_code == 409
        assert call("start", modelRecord="disabled-selection",monitor=mon).status_code == 409
        assert call("start", modelRecord="vision-normal-selection").status_code == 400
        assert call("start", modelRecord="deepseek-v4.1-flash",monitor=mon).status_code == 409
        response = call("start", modelRecord="vision-normal-selection",monitor=mon,warm=True)
        assert response.status_code == 200
        assert response.json()["source"] == "opencode-go"
        assert response.json()["modelLabel"] == "Ordinary Vision"
        for _ in range(300):
            if call("status").json().get("warmReady") is True:
                break
            time.sleep(.01)
        assert call("status").json()["warmReady"] is True
        assert call("input", **node(0, "confirmed ordinary model")).status_code == 200
        for _ in range(300):
            if len(sent) == 2:
                break
            time.sleep(.01)
        assert len(sent) == 2
        url, key, session, body = sent[1]
        assert session and sent[0][2] == session and sent[0][3]["max_tokens"] == 12
        assert str(url) == "https://opencode.ai/inference/go/openai/v1/chat/completions"
        assert key == "Bearer safe-fake-key"
        assert body["model"] == "deepseek-v4.1-flash"
        assert body["max_tokens"] == 4096
        for payload in (sent[0][3], body):
            assert any(
                item["role"] == "system" and "For simple replies, use no more than 30 characters."
                in item["content"] for item in payload["messages"]
            )
        assert {"realtime_screen", "realtime_desktop"} == {tool["function"]["name"] for tool in body["tools"]}
        assert any(item["role"] == "user" and item["content"] == "confirmed ordinary model"
                   for item in body["messages"])
        assert call("start", modelRecord="disabled-selection",monitor=mon).status_code == 409

        from lamtools_core.config.operations import build_config_operation_catalog
        rule = "Add the synthetic marker exactly once."
        saved = asyncio.run(build_config_operation_catalog().execute("settings.update", {
            "namespace": "core.realtime", "value": {"constraints": rule},
        }))
        assert saved.status == "ok"
        assert call("input", **node(1, "after saving without restart", ending=True)).status_code == 200
        for _ in range(300):
            if len(sent) == 3:
                break
            time.sleep(.01)
        assert len(sent) == 3 and sent[2][2] == session
        updated = sent[2][3]["messages"]
        assert [m["role"] for m in updated if rule in m["content"]] == ["system"]
        assert any(m["content"] == "confirmed ordinary model" for m in updated if m["role"] == "user")
        assert all(rule not in m["content"] for m in body["messages"])

        # Mid-session redirection must not transmit later input to a changed provider address.
        provider_path.write_text(json.dumps(dict(provider, base_url="https://example.org/v1")), encoding="utf8")
        model_path.write_text(json.dumps(dict(model, model_id="changed-unexpectedly")), encoding="utf8")
        assert call("input", **node(10, "next approved fragment")).status_code == 200
        for _ in range(300):
            if call("status").json().get("replySeq", 0):
                break
            time.sleep(.01)
        assert len(sent) == 3
        assert call("status").json()["replySeq"] == 1
        assert call("stop").json()["state"] == "stopped"
