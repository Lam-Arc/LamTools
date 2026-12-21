
"""Native subtitle time is independent of drawing and of a paused voice player."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.http.routes import create_core_router
from lamtools_core.overlay import text_presets as presets


@pytest.fixture
def clock(monkeypatch):
    now = [100.]
    monkeypatch.setattr(presets.time, "time", lambda: now[0])
    return now


def event(store, kind, session="mic-window", **fields):
    return store.subtitle_listening({"kind": kind, "session": session, **fields})


def state(store):
    return store.snapshot()["subtitle"]


def test_not_visible_or_fading_caption_does_not_pause_an_unlinked_player(clock):
    store = presets.DesktopText()
    assert not event(store, "start")["accepted"]
    store.subtitle("静默字幕。")
    assert not event(store, "start")["accepted"]
    clock[0] = state(store)["pages"][0]["fade_at"] + .08
    assert not event(store, "start")["accepted"]


def test_first_page_supplies_actual_playback_and_never_ages_while_mic_active(clock):
    store = presets.DesktopText()
    store.subtitle("先读这一页。\n还有一页。", playback_id="actual-playback")
    store.subtitle("不要错切到下一条。")
    initial = state(store)["pages"][0]
    clock[0] = initial["starts_at"] + .45
    frozen = clock[0]
    assert event(store, "start") == {"accepted": True, "playbackId": "actual-playback"}
    assert event(store, "start")["accepted"]
    assert not event(store, "start", "stray")["accepted"]
    assert not event(store, "end", "old", reason="completed", text="不要提前收")["accepted"]
    for t in (frozen+2, frozen+5, frozen+8, frozen+10):
        clock[0]=t
        assert event(store,"frame",levels=[.1,.65,.31,.13,.21,.54,0],text="实际听到的转写")["accepted"]
        held=state(store)
        assert held["listening"]["frozen_at"]==frozen and held["listening"]["text"]=="实际听到的转写"
        assert held["expires_at"]>clock[0]
        assert held["pages"]==[initial]
    end=clock[0]
    assert event(store,"end",reason="completed",text="实际听到的最终转写")["accepted"]
    assert state(store)["listening"]["ended_at"]==end
    clock[0] = end+presets.LISTEN_FINISH_SECONDS-.01
    assert "listening" in state(store)
    clock[0] += .02
    resumed=state(store)
    assert "listening" not in resumed
    assert resumed["pages"][0]["fade_at"] == pytest.approx(initial["fade_at"]+(end-frozen)+presets.LISTEN_FINISH_SECONDS)
    assert resumed["pages"][1]["text"]=="还有一页。"
    assert event(store, "end", reason="completed",text="重复事件")["accepted"]
    assert not event(store, "start")["accepted"]


def test_last_page_waits_for_resumed_audio_and_saved_reading_time(clock):
    store=presets.DesktopText()
    store.subtitle("等恢复播放。",playback_id="actual")
    initial=state(store)["pages"][0]
    clock[0]=initial["full_at"]+.5
    assert event(store,"start")["playbackId"]=="actual"
    for _ in range(3):
        clock[0]+=2
        event(store,"frame")
    assert state(store)["pages"][0]["awaiting_playback"]
    event(store,"end",reason="completed",text="这一句说完了")
    clock[0]+=3
    assert "listening" not in state(store)
    assert state(store)["pages"][0]["awaiting_playback"]
    finish=clock[0]+2
    clock[0]=finish
    assert store.subtitle_playback_ended("actual","completed",round(finish*1000))
    assert state(store)["pages"][0]["fade_at"]==pytest.approx(finish,abs=.001)
    clock[0]+=.24
    assert state(store) is None


def test_no_audio_or_lost_frames_leave_no_fake_completion_and_release(clock):
    store=presets.DesktopText()
    store.subtitle("本来就没有音频。")
    clock[0]+=1.04
    assert event(store,"start")=={"accepted":True,"playbackId":None}
    event(store,"end",reason="completed",text="")
    assert state(store)["listening"]["reason"]=="cancelled"
    clock[0]+=.25
    assert "listening" not in state(store)
    assert event(store,"start","new-mic")["accepted"]
    clock[0]+=presets.LISTEN_IDLE_SECONDS+.03
    assert state(store)["listening"]["reason"]=="cancelled"
    clock[0]+=.25
    assert "listening" not in state(store)


def test_web_api_is_local_and_shares_the_native_snapshots(clock, monkeypatch):
    store=presets.DesktopText()
    monkeypatch.setattr(presets,"TEXT_PRESETS",store)
    app=FastAPI()
    app.include_router(create_core_router(),prefix="/api/core")
    query="/api/core/overlay/presets"
    path=query+"/subtitle-listening"
    local=TestClient(app,client=("127.0.0.1",60001))
    remote=TestClient(app,client=("192.0.2.5",60001))
    body={"kind":"start","session":"test"}
    assert remote.post(path,json=body).status_code==403
    assert local.post(path,json={**body,"other":True}).status_code==400
    assert local.post(path,content="{}",headers={"Content-Type":"text/plain"}).status_code==415
    store.subtitle("一条已显示的字幕。")
    clock[0]+=2
    assert local.post(path,json=body).json()=={"accepted":True,"playbackId":None}
    assert local.post(path,json={**body,"kind":"frame","levels":[1e307]}).status_code==400
    assert local.post(path,json={**body,"kind":"frame","levels":[.1,.4],"text":"集中<对话>"}).json()=={"accepted":True}
    assert local.get(query).json()["subtitle"]["listening"]["text"]=="集中<对话>"


def test_speech_is_explicit_and_speaker_claim_is_at_most_one_webview(clock):
    store=presets.DesktopText()
    store.subtitle("普通的字幕不会自动发声。")
    assert store.subtitle_voice("our-window",True)=={"caption":None}
    clock[0]+=2
    assert store.subtitle_voice("our-window",True)=={"caption":None}
    store.subtitle("仅在明确启用时朗读。")
    clock[0]=state(store)["pages"][-1]["starts_at"]+.10
    assert store.subtitle_voice("other-window",True)=={"caption":None}
    expected=store.subtitle_voice("our-window",True)["caption"]
    assert expected and expected["text"]=="仅在明确启用时朗读。"
    assert store.subtitle_voice("our-window",True)["caption"]==expected
    assert state(store)["pages"][0]["awaiting_playback"]
    assert event(store,"start")["playbackId"]==expected["playbackId"]
    assert not store.subtitle_voice("other-window",False)["caption"]
    assert store.subtitle_voice("our-window",True)["caption"]==expected
    store.subtitle_voice("our-window",False)
    assert store.subtitle_voice("another",True)["caption"] is None
    assert "awaiting_playback" not in state(store)["pages"][0]


def test_closed_speaking_webview_cannot_keep_subtitle_forever(clock):
    store=presets.DesktopText()
    store.subtitle_voice("window",True)
    store.subtitle("窗口关闭前的字幕。")
    clock[0]+=6
    assert state(store) is None
    assert store.subtitle_voice("new-window",True)=={"caption":None}


def test_realtime_voice_cue_is_not_held_by_pending_action(clock, monkeypatch):
    from types import SimpleNamespace

    store = presets.DesktopText()
    monkeypatch.setattr(presets, "TEXT_PRESETS", store)
    app = FastAPI()
    app.state.local_realtime = SimpleNamespace(session=SimpleNamespace(
        error=None, monitor=True, telemetry={"speaking": True},
        main_agent=SimpleNamespace(running=True, pending=True)))
    app.include_router(create_core_router(), prefix="/api/core")
    local = TestClient(app, client=("127.0.0.1", 60001))
    path = "/api/core/overlay/presets/subtitle-voice"
    poll = lambda: local.post(path, json={"client": "our-window", "enabled": True}).json()
    assert poll() == {"caption": None}
    store.subtitle("Opened the window.")
    clock[0] += .9
    assert poll()["caption"]["text"] == "Opened the window."


@pytest.mark.parametrize("reason", ["completed", "cancelled"])
def test_live_waveform_does_not_freeze_or_hold_completed_caption(clock, reason):
    store = presets.DesktopText()
    store.subtitle_voice("window", True)
    start = {"kind": "start", "session": "live-mic"}
    assert store.subtitle_listening(start, allow_unbound=True) == {"accepted": True, "playbackId": None}
    assert state(store)["pages"] == []
    assert event(store, "frame", "live-mic", levels=[.4, .02, .8], text="Consider a winter morning.")["accepted"]
    store.subtitle("The library is open.")
    expected = clock[0] + .85
    clock[0] += .9
    visible = state(store)
    assert visible["listening"]["realtime"]
    assert visible["pages"][0]["starts_at"] == pytest.approx(expected)
    cue = store.subtitle_voice("window", True)["caption"]
    assert cue["text"] == "The library is open."
    assert store.subtitle_playback_ended(cue["playbackId"], reason, round(clock[0] * 1000))
    assert not state(store)["pages"][0].get("awaiting_playback")
    clock[0] += 2
    assert event(store, "frame", "live-mic", levels=[.3], text="Still speaking.")["accepted"]
    clock[0] = visible["pages"][0]["ends_at"] + .2
    assert event(store, "frame", "live-mic", levels=[.3], text="Still speaking.")["accepted"]
    assert not state(store)["pages"]
    assert state(store)["listening"]["text"] == "Still speaking."


def test_realtime_listening_and_share_badge_follow_live_session(clock, monkeypatch):
    from types import SimpleNamespace

    store = presets.DesktopText()
    monkeypatch.setattr(presets, "TEXT_PRESETS", store)
    app = FastAPI()
    app.include_router(create_core_router(), prefix="/api/core")
    client = TestClient(app, client=("127.0.0.1", 60001))
    base = "/api/core/overlay/presets"
    start = {"kind": "start", "session": "test"}
    live = {**start, "source": "realtime"}
    assert not client.post(base + "/subtitle-listening", json=live).json()["accepted"]
    assert "realtime_sharing" not in client.get(base).json()
    session = SimpleNamespace(error=None, telemetry={}, monitor=(-1920, 0, 1920, 1080), frame=None)
    app.state.local_realtime = SimpleNamespace(session=session)
    assert "realtime_sharing" not in client.get(base).json()
    assert not client.post(base + "/subtitle-listening", json=start).json()["accepted"]
    assert client.post(base + "/subtitle-listening", json=live).json() == {"accepted": True, "playbackId": None}
    assert client.post(base + "/subtitle-listening", json={**live, "kind": "frame"}).status_code == 400
    live_overlay = client.get(base).json()
    assert live_overlay["subtitle"]["pages"] == []
    # A previous observation may drop the cached frame; the actual capture is still active.
    session.telemetry["firstFrameReceivedAt"] = 1000
    assert session.frame is None
    assert client.get(base).json()["realtime_sharing"]["monitor"] == {
        "x": -1920, "y": 0, "width": 1920, "height": 1080,
    }
    session.error = "connection lost"
    assert "realtime_sharing" not in client.get(base).json()
    app.state.local_realtime.session = None
    assert "realtime_sharing" not in client.get(base).json()


def test_realtime_intro_is_local_and_ready_requires_the_live_session(clock, monkeypatch):
    from types import SimpleNamespace

    store = presets.DesktopText()
    monkeypatch.setattr(presets, "TEXT_PRESETS", store)
    app = FastAPI()
    app.include_router(create_core_router(), prefix="/api/core")
    client = TestClient(app, client=("127.0.0.1", 60001))
    base = "/api/core/overlay/presets"
    endpoint = base + "/realtime-intro"
    identifier = "e" * 32
    start = {"kind": "start", "session": identifier, "locale": "en"}
    ready = {**start, "kind": "ready", "locale": "ja"}
    assert client.post(endpoint, json=start).json()["accepted"]
    assert "ready_at" not in client.get(base).json()["realtime_intro"]
    assert "realtime_sharing" not in client.get(base).json()
    assert not client.post(endpoint, json=ready).json()["accepted"]
    app.state.local_realtime = SimpleNamespace(session=SimpleNamespace(id=identifier, error=None, telemetry={}, monitor=None))
    session = app.state.local_realtime.session
    assert not client.post(endpoint, json={**ready, "session": "d" * 32}).json()["accepted"]
    session.error = "audio startup failed"
    assert not client.post(endpoint, json=ready).json()["accepted"]
    session.error = None
    assert not client.post(endpoint, json=ready).json()["accepted"]
    session.telemetry["firstFrameReceivedAt"] = 1000
    assert client.post(endpoint, json=ready).json()["accepted"]
    result = client.get(base).json()
    assert result["subtitle"] is None  # A courtesy greeting is visual only, never a TTS/Agent subtitle.
    assert result["realtime_intro"]["locale"] == "ja"
    clock[0] += 1
    assert client.post(endpoint, json=ready).json()["accepted"]
    assert client.get(base).json()["realtime_intro"]["ready_at"] == result["realtime_intro"]["ready_at"]
    assert not client.post(endpoint, json={"kind": "cancel", "session": "d" * 32}).json()["accepted"]
    assert client.post(endpoint, json={"kind": "cancel", "session": identifier}).json()["accepted"]
    assert "realtime_intro" not in client.get(base).json()
    assert client.post(endpoint, json={**start, "locale": "other"}).status_code == 400
    assert client.post(endpoint, json=start).json()["accepted"]
    clock[0] += 91
    assert "realtime_intro" not in client.get(base).json()


def test_only_live_realtime_receipts_update_the_tail_and_expire_without_replay(clock):
    store = presets.DesktopText()
    assert store.subtitle_listening({"kind": "start", "session": "live"}, allow_unbound=True)["accepted"]
    assert event(store, "frame", "live", text="first pending")["accepted"]
    assert not event(store, "submit", "old", submitted="not shown", text="")["accepted"]
    clock[0] += .08
    assert event(store, "submit", "live", submitted="first", text="pending")["accepted"]
    snap = state(store)["listening"]
    assert snap["text"] == "pending"
    assert snap["submitted"] == [{"id": 1, "text": "first"}]
    assert state(store)["listening"]["submitted"] == snap["submitted"]
    assert event(store, "end", "live", reason="completed", text="pending")["accepted"]
    clock[0] += .06
    assert event(store, "submit", "live", submitted="pending", text="")["accepted"]
    assert state(store)["listening"]["text"] == ""
    assert state(store)["listening"]["submitted"][-1] == {"id": 2, "text": "pending"}
    clock[0] += presets.LISTEN_SUBMISSION_NOTICE_SECONDS + .01
    assert state(store)["listening"]["submitted"] == []


def test_ordinary_dictation_ignores_submission_event(clock):
    store = presets.DesktopText()
    store.subtitle("A normal subtitle")
    clock[0] += 1.2
    assert event(store, "start", "ordinary")["accepted"]
    assert not event(store, "submit", "ordinary", submitted="Ignore", text="")["accepted"]
    assert "submitted" not in state(store)["listening"]

def test_realtime_divider_ends_with_its_session_not_with_the_intro(clock, monkeypatch):
    from types import SimpleNamespace

    from lamtools_core.local_models.realtime import Conversation

    monkeypatch.setattr(presets, "TEXT_PRESETS", presets.DesktopText())
    app = FastAPI()
    app.include_router(create_core_router(), prefix="/api/core")
    realtime = SimpleNamespace(session=None)
    app.state.local_realtime = realtime
    client = TestClient(app, client=("127.0.0.1", 60001))
    base = "/api/core/overlay/presets"

    def intro(kind, session):
        payload = {"kind": kind, "session": session}
        if kind != "cancel":
            payload["locale"] = "zh-CN"
        return client.post(base + "/realtime-intro", json=payload).json()["accepted"]

    def divider():
        return bool(client.get(base).json().get("realtime_sharing", {}).get("subtitle_divider"))

    def startup(session):
        assert intro("start", session.id)
        assert not divider()
        assert not intro("ready", session.id)
        session.telemetry["firstFrameReceivedAt"] = 1
        assert not divider()  # A grabbed screen is not a ready microphone.
        assert intro("ready", session.id)
        assert divider()

    first = realtime.session = Conversation("e" * 32, None)
    startup(first)
    clock[0] += 4
    result = client.get(base).json()
    assert "realtime_intro" not in result
    assert result["subtitle"] is None  # Don't put a visual spacer in the subtitle/TTS queue.
    assert divider()
    assert intro("cancel", first.id)   # Normal exit, long after the intro expired.
    assert not divider()

    next_run = realtime.session = Conversation("d" * 32, None)
    startup(next_run)
    assert not intro("cancel", first.id)
    assert divider()                   # A delayed old exit cannot remove a fresh indicator.
    next_run.error = "capture ended"
    assert not divider()
    realtime.session = None            # Backend close/hard loss, without a UI cancellation.
    assert not divider()


def test_realtime_subtitle_backdrop_follows_saved_preference_only_when_ready(clock, monkeypatch, isolated_config_root):
    from types import SimpleNamespace

    from lamtools_core.config.realtime_preferences import REALTIME_NAMESPACE
    from lamtools_core.config.settings_store import set_setting

    monkeypatch.setattr(presets, "TEXT_PRESETS", presets.DesktopText())
    app = FastAPI()
    app.include_router(create_core_router(), prefix="/api/core")
    client = TestClient(app, client=("127.0.0.1", 60001))
    url = "/api/core/overlay/presets"
    active = SimpleNamespace(
        id="fixture", error=None, telemetry={"firstFrameReceivedAt": 1000},
        monitor=None, subtitle_divider_ready=False,
    )
    app.state.local_realtime = SimpleNamespace(session=active)
    set_setting(REALTIME_NAMESPACE, {"subtitle_backdrop": True})
    assert "subtitle_backdrop" not in client.get(url).json()["realtime_sharing"]
    active.subtitle_divider_ready = True
    assert client.get(url).json()["realtime_sharing"]["subtitle_backdrop"] is True
    set_setting(REALTIME_NAMESPACE, {"subtitle_backdrop": False})
    assert client.get(url).json()["realtime_sharing"]["subtitle_backdrop"] is False
    app.state.local_realtime.session = None
    assert "realtime_sharing" not in client.get(url).json()
