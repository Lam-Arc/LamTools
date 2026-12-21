"""Actual audio end and the length-based reading floor jointly close captions."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lamtools_core.http.routes import create_core_router
from lamtools_core.overlay import text_presets


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(text_presets.time, "time", lambda: now[0])
    return now


def pages(store):
    return store.snapshot()["subtitle"]["pages"]


def test_late_audio_end_keeps_last_page_and_next_subtitle_waits(clock):
    store = text_presets.DesktopText()
    store.subtitle("先读第一页。\n短尾页。", playback_id="voice-long")
    first, last = pages(store)
    alpha = last["full_at"] + text_presets.subtitle_read_seconds(last["text"])
    assert first["ends_at"] == pytest.approx(last["starts_at"])
    assert first["fade_at"] - first["full_at"] == pytest.approx(3.6)
    store.subtitle("下一条，不抢先。")
    clock[0] = alpha + 30
    assert [page["text"] for page in pages(store)] == ["短尾页。"]
    assert pages(store)[0]["fade_at"] > clock[0]
    audible_end = clock[0] + .5
    clock[0] = audible_end + .01
    assert store.subtitle_playback_ended("voice-long", "completed", round(audible_end*1000))
    last, next_page = pages(store)
    assert last["fade_at"] == pytest.approx(audible_end, abs=.001)
    assert next_page["starts_at"] == pytest.approx(audible_end + text_presets.SUBTITLE_FADE_SECONDS, abs=.001)
    assert next_page["full_at"] - next_page["starts_at"] > .52


def test_early_audio_end_preserves_full_text_reading_floor(clock):
    store = text_presets.DesktopText()
    store.subtitle("需要读完，不提前收。", playback_id="voice-short")
    before = pages(store)[0]
    boundary = before["full_at"] + text_presets.subtitle_read_seconds(before["text"])
    clock[0] += 1
    assert store.subtitle_playback_ended("voice-short", "completed", 101_000)
    assert pages(store)[0]["fade_at"] == pytest.approx(boundary)
    clock[0] = boundary + text_presets.SUBTITLE_FADE_SECONDS + .01
    assert store.snapshot()["subtitle"] is None


def test_cancel_releases_only_matching_caption_and_does_not_truncate_reading(clock):
    store = text_presets.DesktopText()
    store.subtitle("第一条。", playback_id="before-turn")
    store.subtitle("第二条。", playback_id="new-turn")
    assert not store.subtitle_playback_ended("other-device", "completed", 100_000)
    clock[0] += 1
    assert store.subtitle_playback_ended("before-turn", "cancelled", 101_000)
    released, held = pages(store)
    assert released["fade_at"] == pytest.approx(released["full_at"] + 3.6)
    clock[0] += 2
    assert store.subtitle_playback_ended("before-turn", "completed", 103_000)
    assert pages(store) == [released, held]
    clock[0] = held["full_at"] + 5
    assert [row["text"] for row in pages(store)] == ["第二条。"]
    assert pages(store)[0]["fade_at"] > clock[0]


def test_bind_retry_is_idempotent_without_replacing_text(clock):
    store = text_presets.DesktopText()
    first = store.subtitle("原稿。", playback_id="same-playback")
    clock[0] += .2
    assert store.subtitle("原稿。", playback_id="same-playback") == first
    with pytest.raises(ValueError):
        store.subtitle("错误稿。", playback_id="same-playback")
    assert [row["text"] for row in pages(store)] == ["原稿。"]


def test_local_playback_bridge_and_native_poll_share_the_same_clock(clock, monkeypatch):
    store = text_presets.DesktopText()
    monkeypatch.setattr(text_presets, "TEXT_PRESETS", store)
    app = FastAPI()
    app.include_router(create_core_router(), prefix="/api/core")
    path = "/api/core/overlay/presets"
    event = path + "/subtitle-playback"
    show = {"action": "show", "playbackId": "actual-player", "text": "桌面显示。"}
    client = TestClient(app, client=("127.0.0.1", 56001))
    nonlocal_client = TestClient(app, client=("192.0.2.3", 56001))
    assert nonlocal_client.post(event, json=show).status_code == 403
    assert client.post(event, json={**show, "ttl": 1}).status_code == 400
    assert client.post(event, json=show).status_code == 200
    clock[0] += 8
    row = client.get(path).json()["subtitle"]
    assert row is not None and row["pages"][0]["fade_at"] > clock[0]
    end = {"action": "ended", "playbackId": "actual-player", "reason": "completed", "at": 108_000}
    assert client.post(event, json={**end, "reason": "generated"}).status_code == 400
    assert client.post(event, json={**end, "playbackId": "old-audio"}).json()["accepted"] is False
    assert client.post(event, json=end).json()["accepted"] is True
    row = client.get(path).json()["subtitle"]
    assert row["pages"][0]["fade_at"] == 108
    clock[0] = 108.5
    assert client.get(path).json()["subtitle"] is None


@pytest.mark.parametrize("reason", ["completed", "cancelled"])
def test_realtime_opt_in_reports_only_first_terminal_reason(clock, caplog, monkeypatch, reason):
    caplog.set_level("INFO", logger=text_presets.__name__)
    store = text_presets.DesktopText()
    store.subtitle("private caption", playback_id="private-id")
    clock[0] += 1
    assert store.subtitle_playback_ended("private-id", "completed", 101_000)
    assert not [line for line in caplog.messages if "subtitle.playback_ended" in line]

    monkeypatch.setenv("SUNDAY_REALTIME_TELEMETRY", "1")
    store.subtitle("test caption", playback_id="test-id")
    clock[0] += 1
    assert not store.subtitle_playback_ended("unknown-id", reason, 102_000)
    assert store.subtitle_playback_ended("test-id", reason, 102_000)
    duplicate = "completed" if reason == "cancelled" else "cancelled"
    assert store.subtitle_playback_ended("test-id", duplicate, 102_000)
    assert [line for line in caplog.messages if "subtitle.playback_ended" in line] == [
        f"subtitle.playback_ended reason={reason} elapsed_ms=1000"
    ]

def test_realtime_shortcut_preserves_ordinary_subtitles_and_turns_the_visible_text_page(clock):
    from lamtools_core.local_models.binding import LiveEndpoint
    from lamtools_core.local_models.realtime import Conversation, Realtime, create_realtime_router

    store = text_presets.DesktopText()
    service = Realtime(None, speech_control=store.control_realtime_voice,
                       speech_stopped=store.realtime_voice_stopped)
    endpoint = LiveEndpoint("fixture", "local", "http://127.0.0.1:19017/v1", "fixture", "", lambda: True)
    service.session = Conversation("a" * 32, endpoint)
    app = FastAPI()
    app.include_router(create_realtime_router(service), prefix="/api/core")
    driver = TestClient(app, client=("127.0.0.1", 60001), headers={"Origin": "http://tauri.localhost"})

    def skip(id_="a" * 32):
        return driver.post("/api/core/realtime", json={"id": id_, "action": "speech", "command": "skip"})

    store.subtitle("普通会话的字幕。")
    store.enqueue_realtime_reply("实时第一页。\n实时第二页。")
    clock[0] = pages(store)[0]["starts_at"] + .3
    assert skip().status_code == 200
    assert pages(store)[0]["text"] == "普通会话的字幕。"
    clock[0] = pages(store)[0]["ends_at"] + .3
    assert pages(store)[0]["text"] == "实时第一页。"
    assert skip("b" * 32).status_code == 409
    assert pages(store)[0]["text"] == "实时第一页。"
    assert skip().status_code == 200
    assert pages(store)[0]["text"] == "实时第二页。"
    assert pages(store)[0]["starts_at"] == pytest.approx(clock[0])
    assert skip().status_code == 200
    assert store.snapshot()["subtitle"] is None
    assert skip().status_code == 200
    assert service.session is not None


def test_realtime_shortcut_uses_the_existing_ordered_voice_queue(clock):
    store = text_presets.DesktopText()
    client = "reader"
    store.subtitle_voice(client, True)
    store.enqueue_realtime_reply("第一段正在朗读。")
    store.enqueue_realtime_reply("下一段继续朗读。")
    before = store.subtitle_voice(client, True)["realtime"]
    first, second = before["items"]
    assert store.realtime_playback_event(client, before["generation"], first["playbackId"], "cue",
                                        round(clock[0] * 1000), text=first["text"])
    assert store.control_realtime_voice("skip") is True
    after = store.subtitle_voice(client, True)["realtime"]
    assert after["generation"] > before["generation"]
    assert after["items"] == [second]
    assert not store.realtime_playback_event(client, before["generation"], first["playbackId"], "completed",
                                             round(clock[0] * 1000))
    assert store.control_realtime_voice("skip") is True
    assert store.subtitle_voice(client, True)["realtime"]["items"] == []
    assert not store.control_realtime_voice("skip")

def test_turning_tts_off_advances_text_without_discarding_buffered_audio(clock):
    store = text_presets.DesktopText()
    client = "reader"
    store.subtitle_voice(client, True)
    store.enqueue_realtime_reply("待播报的一段。")
    cached = store.subtitle_voice(client, True)["realtime"]["items"]
    store.subtitle_voice(client, False)
    store.enqueue_realtime_reply("无声第一页。\n无声第二页。")
    clock[0] = pages(store)[0]["starts_at"] + .2
    assert store.control_realtime_voice("skip")
    assert pages(store)[0]["text"] == "无声第二页。"
    assert store.subtitle_voice(client, True)["realtime"]["items"] == cached
