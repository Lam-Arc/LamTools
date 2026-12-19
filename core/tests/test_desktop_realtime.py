import asyncio
import base64
import io
import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
import pytest

from lamtools_core.local_models import binding
from lamtools_core.local_models.realtime import Realtime, create_realtime_router


ID = "a" * 32
ORIGIN = {"Origin": "http://tauri.localhost"}


def jpeg(color):
    b = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(b, format="JPEG")
    return base64.b64encode(b.getvalue()).decode()


@pytest.fixture
def make(monkeypatch):
    endpoint = binding.LiveEndpoint("strata", "vision", "http://127.0.0.1:53219/v1",
                                    "sunday-tide-compact", "test-token", lambda: True)
    monkeypatch.setattr(binding, "_live", endpoint)
    return SimpleNamespace(endpoint=endpoint, active={"tide": True, "capability": "multimodal"})


async def until(predicate):
    for _ in range(60):
        if predicate():
            return
        await asyncio.sleep(.005)
    pytest.fail("worker did not reach the expected state")


@pytest.mark.asyncio
async def test_committed_fragment_arms_watch_while_speech_continues(make):
    subtitles, inspections = [], []
    service = Realtime(make, subtitle=subtitles.append)
    blocked = asyncio.Event()
    vision_started = asyncio.Event()

    async def model(_, __, content, ___):
        if isinstance(content, list):
            inspections.append(content[1]["image_url"]["url"])
            if len(inspections) == 1:
                vision_started.set()
                await blocked.wait()
                return "WAIT"
            return 'SHOW {"text":"A blue van has entered the foreground."}'
        if "blue van" in json.loads(content)["new_user_speech"]:
            return 'WATCH {"condition":"blue van is visible","instruction":"describe it"}'
        return "KEEP"

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start")
        await send("input", seq=0, text="Describe the blue van once it appears", speaking=True, frame=jpeg("red"))
        await asyncio.wait_for(vision_started.wait(), 1)
        assert (await send("status"))["watching"]
        await send("input", seq=1, text="I'm just thinking aloud", speaking=True, frame=jpeg("yellow"))
        await send("input", seq=2, text="and still speaking", speaking=True, frame=jpeg("blue"))
        blocked.set()
        await until(lambda: bool(subtitles))
        assert subtitles == ["A blue van has entered the foreground."]
        assert len(inspections) == 2 and inspections[-1].endswith(jpeg("blue"))
        info = await send("status")
        assert info["speaking"] is True and info["replyFrameSeq"] == 2
        assert info["firstStableAt"] <= info["watchArmedAt"] <= info["firstReplyAt"]
        assert not info["watching"]
        await send("input", seq=3, frame=jpeg("green"))
        await asyncio.sleep(.02)
        assert len(inspections) == 2
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_fragment_confirmation_cannot_queue_ahead_of_live_visual_result(make):
    subtitles, planned = [], []
    service = Realtime(make, subtitle=subtitles.append)

    async def model(_, __, content, ___):
        if isinstance(content, list):
            return 'SHOW {"text":"A grey animal with two long upright ears."}'
        message = json.loads(content)["new_user_speech"]
        planned.append(message)
        if message == "describe it when it appears":
            return 'WATCH {"condition":"The animal is clearly visible","instruction":"Describe visible features"}'
        if message == "a separate question":
            return 'SAY {"text":"Actual answer to the new question."}'
        return 'SAY {"text":"Okay, I will use subtitles."}'

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start")
        await send("input", seq=0, text="describe it when it appears", speaking=True)
        await until(lambda: service.session.watch is not None)
        await send("input", seq=1, text="with subtitles", speaking=True)
        await until(lambda: "with subtitles" in planned)
        assert subtitles == []
        await send("input", seq=2, frame=jpeg("blue"), speaking=True)
        await until(lambda: len(subtitles) == 1)
        assert (await send("status"))["replyFrameSeq"] == 2
        await send("input", seq=3, text="and now I am just thinking aloud", speaking=True)
        await until(lambda: "and now I am just thinking aloud" in planned)
        assert subtitles == ["A grey animal with two long upright ears."]
        await send("input", seq=4, text="a separate question", speaking=False)
        await until(lambda: len(subtitles) == 2)
        assert subtitles[-1] == "Actual answer to the new question."
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_commits_survive_unparseable_planner_output_during_continued_speech(make):
    service = Realtime(make, subtitle=lambda _: None)
    delivered = []

    async def model(_, __, content, ___):
        fragment = json.loads(content)["new_user_speech"]
        delivered.append(fragment)
        if len(delivered) < 3:
            return "I need to see more"  # not a valid action; must not consume the words
        return 'WATCH {"condition":"an ambulance arrives","instruction":"describe what is visible"}'

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start")
        for i, piece in enumerate(("看到", "救护车", "就描述它")):
            await send("input", seq=i, text=piece, speaking=True)
            await until(lambda: len(delivered) > i)
        await until(lambda: bool(service.session.watch))
        assert delivered == ["看到", "看到救护车", "看到救护车就描述它"]
        assert (await send("status"))["speaking"] is True
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_split_commit_and_stop_cancel_inflight(make):
    service = Realtime(make, subtitle=lambda _: pytest.fail("closed mode emitted an overlay"))
    entered = asyncio.Event()
    cancelled = asyncio.Event()
    fragments = []

    async def model(_, __, content, ___):
        msg = json.loads(content)["new_user_speech"]
        fragments.append(msg)
        if len(fragments) == 1:
            return "KEEP"
        entered.set()
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.set()

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    await send("start")
    await send("input", seq=0, text="看到")
    await until(lambda: bool(service.session and service.session.partial))
    await send("input", seq=1, text="救护车就说来了")
    await asyncio.wait_for(entered.wait(), 1)
    assert fragments[-1] == "看到救护车就说来了"
    assert (await send("stop"))["state"] == "stopped"
    assert cancelled.is_set() and service.session is None


def test_real_route_origin_and_managed_vision_required(make):
    service = Realtime(make, subtitle=lambda _: None)
    app = FastAPI()
    app.include_router(create_realtime_router(service), prefix="/api/core")
    body = {"action": "start", "id": ID}
    with TestClient(app, client=("127.0.0.1", 60001)) as api:
        path = "/api/core/realtime"
        assert api.post(path, json=body).status_code == 403
        assert api.post(path, json=body, headers={"Origin": "https://untrusted.example"}).status_code == 403
        make.active["capability"] = "text"
        assert api.post(path, json=body, headers=ORIGIN).status_code == 409
        make.active["capability"] = "multimodal"
        assert api.post(path, json=body, headers=ORIGIN).json()["state"] == "active"
        assert api.post(path, json={**body, "id": "b" * 32}, headers=ORIGIN).status_code == 409
        assert api.post(path, json={**body, "action": "input", "seq": 0, "frame": "not jpeg"}, headers=ORIGIN).status_code == 400
        assert api.post(path, json={**body, "action": "stop"}, headers=ORIGIN).json()["state"] == "stopped"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("SHOW: Grey fur and long ears.", ("show", "Grey fur and long ears.")),
        ('SHOW {"text":"Grey fur."}', ("show", "Grey fur.")),
        ("```text\nSHOW: Grey fur.\n```", ("show", "Grey fur.")),
        ("WAIT.", ("wait", None)),
        ("Grey fur.", ("format", None)),
        ("SHOW: first line\nunsolicited next line", ("format", None)),
        ("SHOW: [broken json]", ("format", None)),
    ],
)
def test_visual_protocol_accepts_explicit_decisions_only(message, expected):
    from lamtools_core.local_models.realtime import _vision_outcome

    assert _vision_outcome(message) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("retry_output", ["SHOW: The animal has long ears.", "not a valid decision either"])
async def test_bad_visual_format_retries_actual_image_once_even_when_it_stops_changing(make, retry_output):
    subtitles, frames = [], []
    service = Realtime(make, subtitle=subtitles.append)

    async def model(_, prompt, content, __):
        if not isinstance(content, list):
            return 'WATCH {"condition":"rabbit is visible","instruction":"Describe it"}'
        frames.append((prompt, content[1]["image_url"]["url"]))
        return "The image is ambiguous..." if len(frames) == 1 else retry_output

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start")
        still = jpeg("blue")
        await send("input", seq=0, text="Describe the rabbit when it is visible.", speaking=True, frame=still)
        await until(lambda: len(frames) >= 2)
        assert frames[0][0] != frames[1][0]
        assert frames[0][1] == frames[1][1]
        await send("input", seq=1, speaking=True, frame=still)
        await asyncio.sleep(.025)
        assert len(frames) == 2
        if retry_output.startswith("SHOW:"):
            assert subtitles == ["The animal has long ears."]
            assert (await send("status"))["replyFrameSeq"] == 0
        else:
            assert subtitles == []
            assert (await send("status"))["watching"] is True
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_stale_pre_instruction_frame_does_not_hold_visual_slot(make):
    import time
    captions, visual = [], []
    service = Realtime(make, subtitle=captions.append)

    async def infer(_, __, content, ___):
        if isinstance(content, list):
            visual.append(content[1]["image_url"]["url"])
            return "SHOW: The animal is now visible."
        return 'WATCH {"condition":"a visible animal","instruction":"describe it"}'

    service.infer = infer
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start")
        await send("input", seq=1, frame=jpeg("black"), capturedAt=int(time.time() * 1000) - 11000)
        await send("input", seq=2, text="Tell me when the animal appears", speaking=True)
        await until(lambda: bool(service.session.watch))
        assert visual == [] and service.session.frame is None
        assert (await send("status"))["watchRevision"] == 1
        await send("input", seq=3, frame=jpeg("blue"))
        await until(lambda: len(visual) == 1 and len(captions) == 1)
        assert visual[0].endswith(jpeg("blue"))
        assert (await send("status"))["replyFrameSeq"] == 3
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_existing_watch_only_changes_with_quoted_user_correction(make):
    planned, visual_conditions = [], []
    service = Realtime(make, subtitle=lambda _: None)

    async def infer(_, __, content, ___):
        if isinstance(content, list):
            visual_conditions.append(json.loads(content[0]["text"])["condition"])
            return "WAIT"
        t = json.loads(content)["new_user_speech"]
        planned.append(t)
        return {
            "Watch for a bus": 'WATCH {"condition":"bus","instruction":"describe it"}',
            "Use subtitles": 'WATCH {"condition":"different target silently inferred","instruction":"describe it"}',
            "Chatting about the weather": 'UPDATE {"condition":"animal","instruction":"describe it","evidence":"replace the target"}',
            "Switch to an ambulance": 'UPDATE {"condition":"ambulance","instruction":"describe it","evidence":"Switch to an ambulance"}',
            "Cancel that observation": 'CANCEL {"evidence":"Cancel that observation"}',
        }[t]

    service.infer = infer
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    texts = ["Watch for a bus", "Use subtitles", "Chatting about the weather",
             "Switch to an ambulance", "Cancel that observation"]
    try:
        await send("start")
        for i, t in enumerate(texts):
            await send("input", seq=i, text=t, frame=jpeg(["red","green","blue","orange","brown"][i]))
            await until(lambda: len(planned) == i + 1)
            await asyncio.sleep(0.02)
            watch = service.session.watch
            assert (watch[0] if watch else None) == ["bus","bus","bus","ambulance",None][i]
        assert visual_conditions == ["bus","bus","bus","ambulance"]
    finally:
        await service.close()

def test_production_route_requires_application_origin_and_valid_external_capture(make):
    from lamtools_core.local_models.realtime_opencode import OPENCODE_GO_URL

    app = FastAPI()
    requested = []
    def provider():
        requested.append(True)
        return SimpleNamespace(id="opencode-go", api_type="openai", base_url=OPENCODE_GO_URL,
                               api_key="non-sending-test-key")
    app.include_router(create_realtime_router(Realtime(make, external_provider=provider)))
    with TestClient(app, client=("127.0.0.1", 55555)) as client:
        body = {"action": "start", "id": ID, "source": "opencode-go", "monitor": [0, 0, 1920, 1080]}
        assert client.post("/realtime", headers={"Origin":"https://example.test"}, json=body).status_code == 403
        assert client.post("/realtime", headers=ORIGIN, json=body | {"monitor": None}).status_code == 400
        assert client.post("/realtime", headers=ORIGIN, json=body | {"monitor": [0,0,False,1080]}).status_code == 400
        assert requested == []
        started = client.post("/realtime", headers=ORIGIN, json=body)
        assert started.status_code == 200 and started.json()["source"] == "opencode-go"
        assert requested == [True]
        assert client.post("/realtime", headers=ORIGIN, json={"action":"stop","id":ID}).json()["state"] == "stopped"


@pytest.mark.asyncio
async def test_external_warm_uses_no_user_audio_or_frame(make):
    from lamtools_core.local_models.realtime_opencode import OPENCODE_GO_URL

    provider = lambda: SimpleNamespace(id="opencode-go", api_type="openai", base_url=OPENCODE_GO_URL,
                                        api_key="non-sending-test-key")
    effects = []
    service = Realtime(make, subtitle=effects.append, external_provider=provider)
    async def model(session, _system, content, _limit):
        assert session.monitor == (0,0,1920,1080)
        assert json.loads(content)["new_user_speech"] == ""
        assert json.loads(content)["existing_windows"] == {}
        return 'KEEP'
    service.infer = model
    try:
        state = await service.dispatch({"id": ID, "action": "start", "source": "opencode-go",
                                        "monitor": [0,0,1920,1080], "warm": True})
        assert not state["warmReady"]
        await until(lambda: service.session.telemetry["warmReady"])
        assert effects == []
    finally:
        await service.close()

@pytest.mark.asyncio
async def test_local_session_prewarms_without_speaking_or_browser_effects(make):
    subtitles = []
    service = Realtime(make, subtitle=subtitles.append)
    warm_requested = asyncio.Event()
    warm_finished = asyncio.Event()

    async def model(_session, _system, content, _limit):
        assert json.loads(content)["new_user_speech"] == ""
        warm_requested.set()
        await warm_finished.wait()
        return 'SAY {"text":"Should never be spoken"}'

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        assert (await send("start", warm=True))["warmReady"] is False
        await asyncio.wait_for(warm_requested.wait(), 1)
        assert (await send("status"))["warmReady"] is False
        warm_finished.set()
        for _ in range(60):
            if (await send("status"))["warmReady"]:
                break
            await asyncio.sleep(.005)
        else:
            pytest.fail("warm-up never became ready")
        assert not subtitles
    finally:
        await service.close()

@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["local", "opencode-go"])
async def test_native_desktop_can_queue_actions_while_speech_continues(make, source, monkeypatch):
    from lamtools_core.local_models.realtime_desktop import View, WindowChoice
    from lamtools_core.local_models.realtime_opencode import OPENCODE_GO_URL
    from lamtools_core.local_models import realtime_desktop as desktop
    monkeypatch.setattr(desktop, "visible_windows", lambda _: (
        WindowChoice("w1",1,2,"Unrelated confidential document","Widget",True),))
    provider = lambda: SimpleNamespace(id="opencode-go", api_type="openai", base_url=OPENCODE_GO_URL,
                                        api_key="non-sending-test-key")

    captions, effects = [], []
    began, release, classified = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class Desktop:
        def __init__(self, monitor):
            assert monitor == (0, 0, 1920, 1080)
            self.changed = False

        async def open(self, goal):
            self.goal = goal

        async def observe(self, live):
            assert live()
            name = self.goal.removeprefix("open ") if self.changed else "Desktop"
            return View(jpeg("red" if self.changed else "blue"), 64, 48, 2 if self.changed else 1,
                        name, bytes([self.changed]), 0, ("window:" + name,))

        async def launch_app_verified(self, name, live):
            assert live() and self.goal == "open " + name
            effects.append(self.goal)
            if name == "Calculator":
                began.set()
                await release.wait()
            return "verified", "已打开「" + name + "」。"

        async def act(self, view, action):
            pytest.fail("App launch must not drive the Start menu or keyboard")

        def release(self):
            pass

    service = Realtime(make, subtitle=captions.append, desktop_factory=Desktop, external_provider=provider)

    async def model(_session, _system, content, _limit):
        if isinstance(content, list):
            state = json.loads(content[0]["text"])
            if state["input_steps"]:
                return "DONE " + json.dumps({"result": state["authorized_goal"] + " verified",
                                             "evidence": "window:" + state["authorized_goal"]})
            return 'STEP {"action":"key","keys":["win"]}'
        state = json.loads(content)
        if source == "opencode-go":
            assert state["existing_windows"] == {}
        else:
            assert state["existing_windows"]["w1"]["minimized"] is True
        if "open Calculator" in state["new_user_speech"]:
            return 'APP {"evidence":"open Calculator"}'
        if "open Paint" in state["new_user_speech"]:
            assert state["current_goal"] == "open Calculator"
            classified.set()
            return 'APP {"evidence":"open Paint"}'
        return 'KEEP'

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        assert (await send("start", source=source, monitor=[0, 0, 1920, 1080]))["source"] == source
        await send("input", seq=0, text="open Calculator", speaking=True)
        await asyncio.wait_for(began.wait(), 1)
        assert not captions
        await send("input", seq=1, text="open Paint", speaking=True)
        await asyncio.wait_for(classified.wait(), 1)
        assert effects == ["open Calculator"] and not captions
        release.set()
        for _ in range(120):
            if len(captions) == 2:
                break
            await asyncio.sleep(.01)
        assert effects == ["open Calculator", "open Paint"]
        assert captions == ["已打开「Calculator」。", "已打开「Paint」。"]
        assert (await send("status"))["speaking"] is True
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_midutterance_acknowledgement_cannot_erase_native_action_fragments(make, monkeypatch):
    from lamtools_core.local_models import realtime_desktop as desktop
    monkeypatch.setattr(desktop, "visible_windows", lambda _: ())
    captions, planned, tasks = [], [], []
    service = Realtime(make, subtitle=captions.append)

    async def model(_, __, content, ___):
        state = json.loads(content)
        planned.append(state)
        if "search calculus" in state["new_user_speech"]:
            return 'ACT {"goal":"search calculus","evidence":"search calculus"}'
        return 'SAY {"text":"Sure, go on."}'

    def record_action(_, goal):
        tasks.append(goal)
        return True

    monkeypatch.setattr(service, "_enqueue", record_action)
    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))
    try:
        await send("start", monitor=[0, 0, 1920, 1080])
        await send("input", seq=0, text="please search ", speaking=True)
        await until(lambda: bool(planned))
        await send("input", seq=1, text="calculus", speaking=True)
        await until(lambda: bool(tasks))
        assert not captions
        assert [turn.goal for turn in tasks] == ["search calculus"]
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_aligned_speech_node_dedupes_and_queues_one_plan_per_boundary(make):
    service = Realtime(make, subtitle=lambda _: None)
    used, opening = [], asyncio.Event()

    async def model(_, __, content, ___):
        payload = json.loads(content)
        used.append((payload["new_user_speech"], payload.get("short_speech_pauses", [])))
        if len(used) == 1:
            await opening.wait()
        return "KEEP"

    service.infer = model
    send = lambda action, **kw: service.dispatch(dict(action=action, id=ID, **kw))

    def bundle(ms, text, offset):
        return dict(text=text, speaking=True,
                    speechNode=dict(turn=0, reason="aligned_pause", offset=offset, audio_ms=ms),
                    shortPauses=[dict(turn=0, audio_ms=ms, quiet_ms=320)])

    try:
        await send("start")
        await send("input", seq=0, **bundle(480, "please", 6))
        await until(lambda: len(used) == 1)
        await send("input", seq=1, **bundle(480, "repeated", 9))
        await send("input", seq=2, **bundle(960, "open", 10))
        await send("input", seq=3, text="this", speaking=False,
                   speechNode=dict(turn=0, reason="turn_end", offset=14))
        opening.set()
        await until(lambda: len(used) == 3)
        assert [t for t, _ in used] == ["please", "please open", "please open this"]
        assert [[x["audio_ms"] for x in m] for _, m in used] == [[480], [960], []]
        await send("input", seq=4, speaking=True)
        await send("input", seq=5, speaking=False)
        await asyncio.sleep(.04)
        assert len(used) == 3
    finally:
        await service.close()
