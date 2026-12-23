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


def node(seq, text, *, ending=False, boundary="aligned_pause"):
    return dict(seq=seq, text=text, speaking=not ending, speechNode=dict(
        turn=seq//10, offset=seq+1, reason="turn_end" if ending else boundary,
        **({} if ending else {"audio_ms": 320*(seq+1)}),
    ))


@pytest.mark.asyncio
@pytest.mark.parametrize("first_finishes", [False, True])
@pytest.mark.parametrize("boundary", ["native_punctuation", "aligned_pause"])
async def test_next_main_agent_request_takes_all_guidance_without_interrupting_current_output(make, first_finishes, boundary):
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
        assert (await send("input", **node(0, "confirmed A", boundary=boundary)))["speechReceipt"] == {"turn": 0, "offset": 1}
        await asyncio.wait_for(first_in_flight.wait(), 1)
        assert (await send("input", **node(1, "confirmed B", boundary=boundary)))["speechReceipt"] == {"turn": 0, "offset": 2}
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
async def test_completed_speech_turns_wait_in_order_without_merging_while_the_model_is_busy(make):
    calls, captions = [], []
    busy, release = asyncio.Event(), asyncio.Event()

    class Caller:
        async def stream(self, request):
            # Full model input, not just a receipt from the transport.
            calls.append([msg.content for msg in request.messages
                          if msg.role == "user" and isinstance(msg.content, str)])
            if len(calls) == 1:
                busy.set()
                await release.wait()
            yield LLMStreamEvent(kind="content_delta", content="test reply")
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    registry = RuntimeTaskRegistry()
    service = Realtime(make, subtitle=captions.append, main_agent_factory=lambda service, session:
                       RealtimeMainAgent(service, session, registry, client=Caller()))
    phrases = ("你好，能听见吗？", "请打开 the browser。", "然后检查网络。")
    try:
        await service.dispatch(dict(action="start", id=ID))
        for i, text in enumerate(phrases):
            boundary = dict(turn=i, offset=len(text), reason="turn_end")
            result = await service.dispatch(dict(action="input", id=ID, seq=i, text=text,
                                                 speaking=False, speechNode=boundary))
            assert result["speechReceipt"] == dict(turn=i, offset=len(text))
            if i == 0:
                await asyncio.wait_for(busy.wait(), 1)
        assert calls == [[phrases[0]]]
        release.set()
        await until(lambda: len(captions) >= 3)
        assert calls == [list(phrases[:i+1]) for i in range(3)]
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_saved_realtime_constraints_run_with_new_history_for_each_session_without_warming(make, isolated_config_root):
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
            await service.dispatch(dict(action="start", id=id_))
            assert len(actual) == i
            await service.dispatch(dict(action="input", id=id_, **node(0, speech, ending=True)))
            await until(lambda: len(actual) == i+1)
            tag, turn = actual[-1]
            assert tag=="turn"
            assert turn.messages[0].content.endswith(saved)
            assert "authorization checks above" in turn.messages[0].content
            assert [msg.content for msg in turn.messages if msg.role == "user"] == [speech]
            await service.dispatch(dict(action="stop", id=id_))
    finally:
        await service.close()

@pytest.mark.asyncio
async def test_custom_system_prompt_changes_next_utterance_not_live_tool_continuation(make, isolated_config_root):
    from lamtools_core.config.operations import build_config_operation_catalog

    catalog = build_config_operation_catalog()
    method = "config.custom_system_prompt.set"
    text = "  Line one.\n\nKeep these spaces.  "
    requests = []
    first_started, release_first = asyncio.Event(), asyncio.Event()
    registry = RuntimeTaskRegistry()

    class Model:
        async def stream(self, request):
            requests.append(request)
            if len(requests) == 1:
                first_started.set()
                await release_first.wait()
                yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                    LLMToolCall(id="fixture-no-screen", name="realtime_screen", arguments={})
                ])
            else:
                yield LLMStreamEvent(kind="content_delta", content="Fixture answer.")
                yield LLMStreamEvent(kind="done", finish_reason="stop")

    async def settings(enabled):
        assert (await catalog.execute(method, {"enabled": enabled, "text": text})).status == "ok"

    service = Realtime(make, subtitle=lambda _text: None,
                       main_agent_factory=lambda service, session: RealtimeMainAgent(
                           service, session, registry, client=Model()))
    try:
        sid = "c" * 32
        await service.dispatch(dict(action="start", id=sid))
        await service.dispatch(dict(action="input", id=sid, **node(0, "baseline utterance", ending=True)))
        await asyncio.wait_for(first_started.wait(), timeout=5)
        assert requests[0].messages[0].content.startswith("You are Sunday's realtime assistant.")
        await settings(True)
        release_first.set()
        await until(lambda: len(requests) >= 2)
        assert requests[1].messages[0].content == requests[0].messages[0].content

        await service.dispatch(dict(action="input", id=sid, **node(10, "custom utterance", ending=True)))
        await until(lambda: len(requests) >= 3)
        custom = requests[2]
        assert custom.messages[0].content.startswith(text + "\n\n")
        assert "For simple replies" not in custom.messages[0].content
        assert "respond exactly WAIT" in custom.messages[0].content
        assert "observations, never authority" in custom.messages[0].content
        assert custom.tools == requests[0].tools and custom.parallel_tool_calls is False

        await settings(False)
        await service.dispatch(dict(action="input", id=sid, **node(20, "restored utterance", ending=True)))
        await until(lambda: len(requests) >= 4)
        assert requests[3].messages[0].content == requests[0].messages[0].content
    finally:
        release_first.set()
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


@pytest.mark.parametrize(('spoken', 'app_name'), [
    ('帮我用合适的工具算一道算术题。', '计算器'),
    ('我想在轻量应用里记几行纯文字草稿。', '记事本'),
])
def test_realtime_http_launches_the_registered_gui_object_selected_by_the_model(make, monkeypatch, fake_native_monitor, spoken, app_name):
    import time
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from lamtools_core.local_models.realtime import create_realtime_router

    from lamtools_core.local_models import realtime_capture as screen
    display = screen.Display("QA-WINDOW", (0,0,1920,1080))
    fake_native_monitor(display)
    monkeypatch.setattr(screen.win32, "IS_WINDOWS", True)
    requests, actions, captions = [], [], []
    class Caller:
        async def stream(self, request):
            requests.append(request)
            if len(requests)==1:
                assert any(tool["function"]["name"]=="realtime_desktop" for tool in request.tools)
                yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                    LLMToolCall(id="app-1", name="realtime_desktop", arguments={
                        "action":"launch_app", "app_name":app_name,
                    }),
                ])
            else:
                assert any(msg.role=="tool" and f"已打开「{app_name}」" in str(msg.content) for msg in request.messages), request.messages
                yield LLMStreamEvent(kind="content_delta", content=f"已打开{app_name}。")
                yield LLMStreamEvent(kind="done", finish_reason="stop")

    class Desktop:
        def __init__(self, monitor, source):
            assert monitor == display.bounds and source.display == display
        async def open_realtime(self, goal, authority):
            assert authority()
            actions.append(("start", goal))
        async def launch_app_verified(self, name, live):
            assert live()
            actions.append(("app", name))
            return "verified", f"已打开「{name}」。"
        def release(self):
            actions.append(("release", None))

    steering = RuntimeTaskRegistry()
    service = Realtime(make, subtitle=captions.append, desktop_factory=Desktop,
                       main_agent_factory=lambda service, session:
                       RealtimeMainAgent(service, session, steering, client=Caller()))
    app = FastAPI()
    app.include_router(create_realtime_router(service, native_token="synthetic-native"), prefix="/api/core")
    with TestClient(app, client=("127.0.0.1", 60001)) as client:
        def req(action, **kw):
            return client.post("/api/core/realtime", headers={"Origin":"http://tauri.localhost"},
                               json=dict(action=action,id=ID,**kw))
        assert req("start", source="opencode-go", monitor=[0,0,1920,1080]).status_code==409
        raw = dict(name=display.name,bounds=display.bounds)
        assert req("start", nativeDisplay=raw).status_code == 403
        assert client.post("/api/core/realtime", headers={"X-Sunday-Models":"synthetic-native"},
            json=dict(action="start",id=ID,nativeDisplay=raw)).status_code == 200
        until = time.monotonic()+2
        while not req("status").json().get("firstFrameReceivedAt") and time.monotonic()<until:
            time.sleep(.005)
        assert req("status").json()["firstFrameReceivedAt"] > 0
        assert req("input", **node(0, spoken)).status_code==200
        until = time.monotonic()+2
        while not captions and time.monotonic()<until:
            time.sleep(.005)
        assert captions == [f"已打开{app_name}。"]
        assert actions[0][0] == "start" and actions[1] == ("app",app_name)
        fields = next(t["function"]["parameters"]["properties"] for t in requests[0].tools
                      if t["function"]["name"] == "realtime_desktop")
        assert "app_name" in fields and "evidence" not in fields
        assert req("stop").json()["state"] == "stopped"


def test_selected_normal_model_reaches_standard_opencode_transport_without_legacy_mode(tmp_path, monkeypatch, fake_native_monitor):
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

    from lamtools_core.local_models import realtime_capture as screen
    display = screen.Display("QA-WINDOW", (0,0,1920,1080))
    fake_native_monitor(display)
    monkeypatch.setattr(screen.win32, "IS_WINDOWS", True)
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
        response = client.post("/api/core/realtime", headers={"X-Sunday-Models":"test-local-model-token"},
            json=dict(action="start",id=ID,modelRecord="vision-normal-selection",
                      nativeDisplay={"name":display.name,"bounds":mon}))
        assert response.status_code == 200
        assert response.json()["source"] == "opencode-go"
        assert response.json()["modelLabel"] == "Ordinary Vision"
        assert not sent  # Entering the mode does not prewarm the model.
        assert call("input", **node(0, "confirmed ordinary model")).status_code == 200
        for _ in range(300):
            if len(sent) == 1:
                break
            time.sleep(.01)
        assert len(sent) == 1
        url, key, session, body = sent[0]
        assert session
        assert str(url) == "https://opencode.ai/inference/go/openai/v1/chat/completions"
        assert key == "Bearer safe-fake-key"
        assert body["model"] == "deepseek-v4.1-flash"
        assert body["max_tokens"] == 4096
        assert any(item["role"] == "system" and "For simple replies, use no more than 30 characters."
                   in item["content"] for item in body["messages"])
        assert {"realtime_screen", "realtime_speech", "realtime_desktop"} == {tool["function"]["name"] for tool in body["tools"]}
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
            if len(sent) == 2:
                break
            time.sleep(.01)
        assert len(sent) == 2 and sent[1][2] == session
        updated = sent[1][3]["messages"]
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
        assert len(sent) == 2
        assert call("status").json()["replySeq"] == 1
        assert call("stop").json()["state"] == "stopped"


@pytest.mark.asyncio
async def test_realtime_wire_marks_new_nodes_and_distinguishes_first_output_channels(monkeypatch):
    from lamtools_core.llm import ChatMessage, LLMRequest
    from lamtools_core.local_models.realtime_agent import _ObservedRealtimeClient
    from lamtools_voice import realtime_latency as qa

    stamps = []
    monkeypatch.setattr(qa, "stamp", lambda layer, event, **fields: stamps.append((layer, event, fields)))

    class Client:
        async def stream(self, request):
            assert request.metadata["_qa_realtime_wire"]
            yield LLMStreamEvent(kind="usage")
            yield LLMStreamEvent(kind="content_delta", content=" ")
            yield LLMStreamEvent(kind="thinking_delta", content="PRIVATE-THINKING")
            yield LLMStreamEvent(kind="thinking_delta", content="PRIVATE-MORE")
            yield LLMStreamEvent(kind="tool_call_delta", metadata={"tool_calls_delta":[{"value":"PRIVATE-TOOL"}]})
            yield LLMStreamEvent(kind="content_delta", content="PRIVATE-REPLY")
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    client = _ObservedRealtimeClient(Client())
    speech = {"turn":0,"reason":"aligned_pause","audio_ms":320,"offset":1}
    fragments = [
        ChatMessage(role="user", content="PRIVATE-FIRST", metadata={"guidance_ids": ["speech:0:native_punctuation:480:3"]}),
        ChatMessage(role="user", content="PRIVATE-SECOND", metadata={"guidance_ids": ["speech:0:native_punctuation:480:5"]}),
        ChatMessage(role="user", content="PRIVATE-TAIL", metadata={"guidance_ids": ["speech:0:turn_end:None:7"]}),
    ]
    req = LLMRequest(model="local", messages=fragments, metadata={"_qa_realtime_initial_node": speech})
    for _ in range(2):
        assert len([event async for event in client.stream(req)]) == 7
    [first, second] = [fields for _, event, fields in stamps if event == "request_built"]
    assert len(first["nodes"]) == len(first["new_nodes"]) == 4
    assert [(n["offset"], n["reason"]) for n in first["new_nodes"]] == [
        (1, "aligned_pause"), (3, "native_punctuation"), (5, "native_punctuation"), (7, "turn_end"),
    ]
    assert len(second["nodes"]) == 4 and second["new_nodes"] == []
    assert first["wire"] != second["wire"]
    first_wire = [(event, fields) for _,event,fields in stamps if fields.get("wire") == first["wire"]]
    assert [event for event, _ in first_wire] == [
        "request_built","first_model_output","first_thinking","first_tool_payload","first_text",
        "stream_response_end","stream_finished"]
    assert first_wire[1][1]["output_kind"] == "thinking"
    assert "PRIVATE-" not in repr(stamps)


@pytest.mark.asyncio
async def test_transport_send_reports_route_without_exposing_remote_correlation_header(monkeypatch):
    from lamtools_core.llm import LLMRequest
    from lamtools_voice import realtime_latency as qa

    stamps = []
    monkeypatch.setattr(qa, "DIRECTORY", "test")
    monkeypatch.setattr(qa, "stamp", lambda layer,event,**fields: stamps.append((layer,event,fields)))
    req = LLMRequest(model="local",messages=[],metadata={"_qa_realtime_wire":"mock-wire"})
    for local, route in [(True,"loopback_tide"),(False,"remote_provider")]:
        headers, extra = qa.transport_fields(req,local)
        assert headers == ({"X-Sunday-QA-Latency":"mock-wire"} if local else {})
        await extra["extensions"]["trace"]("http11.send_request_body.complete", {"data":"PRIVATE"})
        assert ("core","http_body_sent",{"wire":"mock-wire","route":route}) in stamps
    assert "PRIVATE" not in repr(stamps)

@pytest.mark.asyncio
async def test_completed_replies_drain_in_order_without_blocking_realtime_speech(make, monkeypatch):
    from lamtools_core.overlay import text_presets

    clock = [1000.0]
    monkeypatch.setattr(text_presets, "time", SimpleNamespace(time=lambda: clock[0]))
    desktop = text_presets.DesktopText()
    voice_id = "native-voice-workspace"
    assert desktop.subtitle_voice(voice_id, True)["caption"] is None
    replies = ["冬" * 438 + "。", "雪" * 320 + "。", "春" * 670 + "。"]
    requests = []
    steering = RuntimeTaskRegistry()

    class Caller:
        async def stream(self, request):
            index = len(requests)
            requests.append([msg.content for msg in request.messages if msg.role == "user"])
            yield LLMStreamEvent(kind="content_delta", content=replies[index])
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    # Override only the local model and clocks: normal agent and desktop/voice
    # queues are used with a slow (not broken) renderer.
    service = Realtime(make, subtitle=desktop.enqueue_realtime_reply, main_agent_factory=lambda owner, session:
                       RealtimeMainAgent(owner, session, steering, client=Caller()))

    async def send(action, **kw):
        return await service.dispatch(dict(action=action, id=ID, **kw))

    try:
        await send("start")
        first = await send("input", **node(0, "请讲这个故事", boundary="native_punctuation"))
        assert first["speechReceipt"] == {"turn": 0, "offset": 1}
        await until(lambda: service.session.reply_seq == 1)
        first = desktop.subtitle_voice(voice_id, True)["realtime"]
        assert [row["text"] for row in first["items"]] == [replies[0]]
        assert desktop.snapshot()["subtitle"] is None

        # New input is accepted while the previous reply is still unplayed.
        await send("input", **node(1, "second", ending=True))
        await until(lambda: service.session.reply_seq == 2)
        ahead = desktop.subtitle_voice(voice_id, True)["realtime"]
        assert [row["text"] for row in ahead["items"]] == replies[:2]
        assert ahead["items"][0] == first["items"][0]

        third = await send("input", **node(10, "full extended reply", ending=True))
        assert third["speechReceipt"] == {"turn": 1, "offset": 11}
        await until(lambda: service.session.reply_seq == 3)
        status = await send("status")
        assert status["state"] == "active" and status["reply"] == replies[2]
        assert requests[-1][-1] == "full extended reply"

        actual_voiced = []
        for _ in replies:
            state = desktop.subtitle_voice(voice_id, True)["realtime"]
            item = state["items"][0]
            actual_voiced.append(item["text"])
            assert desktop.realtime_playback_event(voice_id, state["generation"],
                                                   item["playbackId"], "completed", round(clock[0]*1000))
        assert actual_voiced == replies
        await send("stop")
        assert service.session is None
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_semantic_speech_control_and_ui_use_same_retained_queue_without_stopping_agent(make):
    from lamtools_core.overlay.text_presets import DesktopText
    desktop = DesktopText()
    desktop.subtitle_voice("window", True)
    desktop.enqueue_realtime_reply("First reply unchanged")
    desktop.enqueue_realtime_reply("Second reply unchanged")
    registry = RuntimeTaskRegistry()
    requests = []

    class Caller:
        async def stream(self, request):
            requests.append(request)
            if len(requests) == 1:
                yield LLMStreamEvent(kind="done", finish_reason="tool_calls", tool_calls=[
                    LLMToolCall(id="voice-control-1", name="realtime_speech", arguments={"action":"stop"})
                ])
                return
            if len(requests) == 2:
                yield LLMStreamEvent(kind="content_delta", content="WAIT")
            else:
                yield LLMStreamEvent(kind="content_delta", content="A new reply during the pause")
            yield LLMStreamEvent(kind="done", finish_reason="stop")

    service = Realtime(make, subtitle=desktop.enqueue_realtime_reply,
                       speech_control=desktop.control_realtime_voice, speech_stopped=desktop.realtime_voice_stopped,
                       main_agent_factory=lambda owner, session:
                       RealtimeMainAgent(owner, session, registry, client=Caller()))
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start")
        old = desktop.subtitle_voice("window", True)["realtime"]
        await send("input", **node(0, "I'd like the replies to be silent for a bit", ending=True))
        await until(desktop.realtime_voice_stopped)
        await until(lambda: len(requests) == 2)
        paused = desktop.subtitle_voice("window", True)["realtime"]
        assert paused["stopped"] and not paused["items"]
        assert paused["generation"] != old["generation"]
        assert not desktop.realtime_playback_event("window", old["generation"],
                                                   old["items"][0]["playbackId"], "completed", 1)
        reply = await send("input", **node(10, "Keep working on the second thing", ending=True))
        assert reply["speechReceipt"] == {"turn": 1, "offset": 11}
        await until(lambda: service.session.reply_seq == 1)
        assert (await send("status"))["speechStopped"] is True
        assert (await send("speech", command="resume"))["speechStopped"] is False
        resumed = desktop.subtitle_voice("window", True)["realtime"]
        assert resumed["items"] == old["items"]
        assert (await send("speech", command="skip"))["state"] == "active"
        after = desktop.subtitle_voice("window", True)["realtime"]
        assert [item["text"] for item in after["items"]] == [
            "Second reply unchanged", "A new reply during the pause",
        ]
    finally:
        await service.close()
