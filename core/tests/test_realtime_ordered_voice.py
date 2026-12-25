from types import SimpleNamespace

from lamtools_core.overlay import text_presets


def test_realtime_replies_are_ready_before_current_audio_ends_without_timed_pages(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(text_presets, "time", SimpleNamespace(time=lambda: clock[0]))
    desktop = text_presets.DesktopText()
    owner = "voice"
    desktop.subtitle_voice(owner, True)
    for n in range(43):
        desktop.enqueue_realtime_reply(f"reply {n}: " + "full reply " * 80)

    state = desktop.subtitle_voice(owner, True)["realtime"]
    current, next_reply = state["items"]
    assert current["text"].startswith("reply 0") and next_reply["text"].startswith("reply 1")
    assert desktop.snapshot()["subtitle"]["pages"][0]["text"] == ("reply 42: " + "full reply " * 80).strip()
    assert not desktop.realtime_playback_event(owner, state["generation"], next_reply["playbackId"],
                                               "completed", 1000000)
    assert desktop.realtime_playback_event(owner, state["generation"], current["playbackId"],
                                          "cue", 1000000, text="Actual spoken clause.")
    assert desktop.snapshot()["subtitle"]["pages"][0]["text"] == ("reply 42: " + "full reply " * 80).strip()
    assert desktop.realtime_playback_event(owner, state["generation"], current["playbackId"],
                                          "completed", 1000000)
    after = desktop.subtitle_voice(owner, True)["realtime"]
    assert after["items"][0] == next_reply
    assert after["items"][1]["text"].startswith("reply 2")
    assert desktop.snapshot()["subtitle"]["pages"][0]["text"] == ("reply 42: " + "full reply " * 80).strip()

    for n in range(1, 43):
        state = desktop.subtitle_voice(owner, True)["realtime"]
        row = state["items"][0]
        assert row["text"] == ("reply %s: " % n + "full reply " * 80).strip()
        assert desktop.realtime_playback_event(owner, state["generation"], row["playbackId"],
                                              "completed", 1000000)
    assert desktop.subtitle_voice(owner, True)["realtime"]["items"] == []


def test_voice_detach_and_lease_loss_retain_unheard_replies(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(text_presets, "time", SimpleNamespace(time=lambda: clock[0]))
    desktop = text_presets.DesktopText()
    desktop.subtitle_voice("prior", True)
    desktop.enqueue_realtime_reply("Full uninterrupted reply")
    old = desktop.subtitle_voice("prior", True)["realtime"]
    item = old["items"][0]
    key = item["playbackId"]
    assert desktop.realtime_playback_event("prior", old["generation"], key,
                                          "cue", 1000000, text="Sounded clause")
    assert desktop.realtime_playback_event("prior", old["generation"], key, "detached", 1000000)
    assert desktop.snapshot()["subtitle"]["pages"][0]["text"] == "Full uninterrupted reply"
    assert not desktop.realtime_playback_event("prior", old["generation"], key, "completed", 1000000)
    assert desktop.subtitle_voice("prior", True)["realtime"]["items"] == [item]

    clock[0] += text_presets.SUBTITLE_VOICE_LEASE_SECONDS + 0.1
    recovered = desktop.subtitle_voice("replacement", True)["realtime"]
    assert recovered["items"] == [item]
    assert recovered["generation"] != old["generation"]
    assert not desktop.realtime_playback_event("prior", recovered["generation"], key, "completed", 1005000)


def test_latest_caption_has_no_length_or_reading_gate_and_clears_only_on_exit(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(text_presets, "time", SimpleNamespace(time=lambda: clock[0]))
    desktop = text_presets.DesktopText()
    desktop.enqueue_realtime_reply("first")
    first = desktop.snapshot()["subtitle"]
    clock[0] += 300
    assert desktop.snapshot()["subtitle"]["id"] == first["id"]
    long_text = "完整字幕" * 100
    desktop.enqueue_realtime_reply(long_text)
    latest = desktop.snapshot()["subtitle"]
    assert latest["id"] != first["id"]
    assert latest["pages"][0]["text"] == long_text
    assert latest["pages"][0]["starts_at"] == latest["pages"][0]["full_at"] == clock[0]
    assert latest["pages"][0]["realtime_latest"] is True
    desktop.clear_realtime_caption()
    assert desktop.snapshot()["subtitle"] is None
